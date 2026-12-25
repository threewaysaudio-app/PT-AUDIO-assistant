from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Optional

import numpy as np
from scipy import signal

from pt_audio_assistant.dsp.wav_io import db_from_linear, list_audio_files, load_audio, save_wav
from pt_audio_assistant.models import (
    IngestAuditResponse,
    PhasePairResult,
    PreparedStemResult,
    PrepareStemsRequest,
    StemAuditFile,
    TrackPlanItem,
)


def _k_weighting_sos(sr: int) -> np.ndarray:
    """
    Derive ITU-R BS.1770-4 K-weighting biquad coefficients dynamically for any sample rate
    using the standard analog prototype and bilinear transform.
    """
    # Stage 1: pre-filter high shelf (+4 dB gain, Q=1/sqrt(2), f0=1681.97 Hz)
    f0 = 1681.974450955533
    g_db = 3.999843853973347
    q1 = 0.7071752369554196
    k = math.tan(math.pi * f0 / sr)
    vh = 10.0 ** (g_db / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q1 + k * k
    b0 = (vh + vb * k / q1 + k * k) / a0
    b1 = 2.0 * (k * k - vh) / a0
    b2 = (vh - vb * k / q1 + k * k) / a0
    a1 = 2.0 * (k * k - 1.0) / a0
    a2 = (1.0 - k / q1 + k * k) / a0
    stage1 = np.array([b0, b1, b2, 1.0, a1, a2], dtype=np.float64)

    # Stage 2: RLB high-pass weighting (~38.13 Hz, Q=0.5003)
    f0_hp = 38.13547087602444
    q2 = 0.5003270373238773
    k2 = math.tan(math.pi * f0_hp / sr)
    a0_2 = 1.0 + k2 / q2 + k2 * k2
    b0_2 = 1.0 / a0_2
    b1_2 = -2.0 / a0_2
    b2_2 = 1.0 / a0_2
    a1_2 = 2.0 * (k2 * k2 - 1.0) / a0_2
    a2_2 = (1.0 - k2 / q2 + k2 * k2) / a0_2
    stage2 = np.array([b0_2, b1_2, b2_2, 1.0, a1_2, a2_2], dtype=np.float64)

    return np.vstack([stage1, stage2])


def measure_integrated_lufs(samples: np.ndarray, sr: int) -> float:
    """Measure ITU-R BS.1770-4 integrated loudness in LUFS (LKFS)."""
    if samples.size == 0 or samples.shape[0] < max(1, int(0.05 * sr)):
        return -120.0

    sos = _k_weighting_sos(sr)
    filtered = signal.sosfilt(sos, samples, axis=0)
    # Channel weights: 1.0 for L/R/C (up to 3), 1.41 for surrounds
    ch = filtered.shape[1]
    weights = np.ones(ch, dtype=np.float64)
    if ch >= 5:
        weights[3] = 1.41
        weights[4] = 1.41

    block_len = int(0.4 * sr)
    hop_len = max(1, int(0.1 * sr))
    n = filtered.shape[0]

    if n < block_len:
        ms = np.sum(weights * np.mean(filtered ** 2, axis=0))
        if ms <= 0.0:
            return -120.0
        return float(max(-120.0, -0.691 + 10.0 * math.log10(ms)))

    powers: list[float] = []
    for start in range(0, n - block_len + 1, hop_len):
        blk = filtered[start : start + block_len]
        ms = float(np.sum(weights * np.mean(blk ** 2, axis=0)))
        powers.append(ms)

    p_arr = np.asarray(powers, dtype=np.float64)
    l_arr = -0.691 + 10.0 * np.log10(np.maximum(p_arr, 1e-18))

    # Absolute gate (-70 LKFS)
    abs_mask = l_arr >= -70.0
    if not np.any(abs_mask):
        return -120.0
    abs_mean = float(np.mean(p_arr[abs_mask]))
    rel_gate = -0.691 + 10.0 * math.log10(max(abs_mean, 1e-18)) - 10.0

    # Relative gate (-10 LU)
    rel_mask = abs_mask & (l_arr >= rel_gate)
    if not np.any(rel_mask):
        return float(max(-120.0, -0.691 + 10.0 * math.log10(max(abs_mean, 1e-18))))
    gated_mean = float(np.mean(p_arr[rel_mask]))
    return float(max(-120.0, -0.691 + 10.0 * math.log10(max(gated_mean, 1e-18))))


def measure_true_peak_dbtp(samples: np.ndarray, oversample: int = 4) -> float:
    """Measure 4x oversampled True Peak in dBTP using polyphase resampling."""
    if samples.size == 0:
        return -120.0
    raw_peak = float(np.max(np.abs(samples)))
    if raw_peak <= 1e-10:
        return -120.0
    # Chunk long files to keep memory tiny
    chunk = 262144
    max_tp = raw_peak
    for start in range(0, samples.shape[0], chunk):
        seg = samples[start : start + chunk]
        if seg.shape[0] < 16:
            continue
        up = signal.resample_poly(seg, oversample, 1, axis=0)
        tp = float(np.max(np.abs(up)))
        if tp > max_tp:
            max_tp = tp
    return db_from_linear(max_tp)


def detect_dual_mono(samples: np.ndarray) -> tuple[bool, Optional[float], Optional[float]]:
    """
    Detect false-stereo (dual-mono) files where L and R channels are effectively identical.
    Returns (is_dual_mono, lr_correlation, lr_diff_db_relative_to_sum).
    """
    if samples.shape[1] != 2:
        return False, None, None
    left = samples[:, 0]
    right = samples[:, 1]
    l_rms = float(np.sqrt(np.mean(left ** 2)))
    r_rms = float(np.sqrt(np.mean(right ** 2)))
    if l_rms < 1e-7 and r_rms < 1e-7:
        return False, None, None  # pure silence is flagged as silent, not dual-mono
    if l_rms < 1e-7 or r_rms < 1e-7:
        return False, 0.0, 0.0
    corr = float(np.corrcoef(left, right)[0, 1])
    if math.isnan(corr):
        corr = 0.0
    diff_rms = float(np.sqrt(np.mean((left - right) ** 2)))
    sum_rms = float(np.sqrt(np.mean((0.5 * (left + right)) ** 2)))
    diff_db = db_from_linear(diff_rms / max(sum_rms, 1e-12))
    is_dm = corr > 0.9995 and diff_db < -60.0
    return is_dm, round(corr, 6), round(diff_db, 2)


def _match_phase_pairs(files: list[Path]) -> list[PhasePairResult]:
    """Automatically detect common multi-mic mixing pairs and check polarity correlation."""
    pair_specs = [
        ("Snare Top / Bot", ("snare", "snr"), ("top", "up"), ("bot", "bottom", "down", "under")),
        ("Kick In / Out", ("kick", "kik", "bd"), ("in", "inside"), ("out", "outside", "sub")),
        ("Bass DI / Amp", ("bass", "bs_"), ("di",), ("amp", "mic", "cab")),
    ]
    results: list[PhasePairResult] = []
    used_pairs: set[tuple[str, str]] = set()

    for label, root_keys, a_keys, b_keys in pair_specs:
        cand_a: Optional[Path] = None
        cand_b: Optional[Path] = None
        for p in files:
            low = p.stem.lower()
            if not any(rk in low for rk in root_keys):
                continue
            tokens = set(low.replace("-", "_").replace(" ", "_").split("_"))
            if cand_a is None and (tokens & set(a_keys)):
                cand_a = p
            elif cand_b is None and (tokens & set(b_keys)):
                cand_b = p
        if cand_a and cand_b and (cand_a.name, cand_b.name) not in used_pairs:
            used_pairs.add((cand_a.name, cand_b.name))
            da, sra, _ = load_audio(cand_a)
            db, srb, _ = load_audio(cand_b)
            if sra != srb:
                continue
            ma = np.mean(da, axis=1)
            mb = np.mean(db, axis=1)
            min_len = min(len(ma), len(mb))
            if min_len < 64:
                continue
            ma, mb = ma[:min_len], mb[:min_len]
            if np.std(ma) < 1e-7 or np.std(mb) < 1e-7:
                continue
            corr = float(np.corrcoef(ma, mb)[0, 1])
            if math.isnan(corr):
                continue
            if corr < -0.15:
                status = "INVERTED"
                rec = f"Flip polarity (Ø) on {cand_b.name} — strong cancellation detected."
            elif corr < 0.25:
                status = "WARN"
                rec = f"Low phase coherence ({corr:+.2f}); check time alignment between mics."
            else:
                status = "OK"
                rec = "Phase relationship looks healthy."
            results.append(
                PhasePairResult(
                    pair_label=label,
                    file_a=cand_a.name,
                    file_b=cand_b.name,
                    correlation=round(corr, 4),
                    status=status,
                    recommendation=rec,
                )
            )
    return results


def audit_folder(
    folder_path: str | Path,
    *,
    target_rms_dbfs: float = -18.0,
    target_peak_dbfs: float = -12.0,
    custom_rules=None,
    use_audio_ml: bool = True,
    use_llm: bool = False,
) -> IngestAuditResponse:
    """Perform a full forensic audio audit + Hybrid 3-Tier track classification on a folder."""
    from pt_audio_assistant.dsp.classifier import classify_audit_files

    files = list_audio_files(folder_path)
    audited: list[StemAuditFile] = []

    for fp in files:
        samples, sr, bit_depth = load_audio(fp)
        n_frames, n_ch = samples.shape
        dur = n_frames / float(sr) if sr else 0.0
        peak_lin = float(np.max(np.abs(samples))) if samples.size else 0.0
        rms_lin = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
        peak_db = db_from_linear(peak_lin)
        rms_db = db_from_linear(rms_lin)
        true_peak_db = measure_true_peak_dbtp(samples)
        lufs = measure_integrated_lufs(samples, sr)
        dc_offset = float(np.mean(samples)) if samples.size else 0.0
        clip_count = int(np.sum(np.abs(samples) >= 0.999))
        is_silent = peak_db < -65.0
        is_dm, lr_corr, lr_diff = detect_dual_mono(samples)

        flags: list[str] = []
        if is_silent:
            flags.append("SILENT")
        if is_dm:
            flags.append("DUAL_MONO")
        if clip_count > 0 or true_peak_db >= -0.05:
            flags.append("CLIPPING")
        if abs(dc_offset) > 0.005:
            flags.append("DC_OFFSET")

        if is_silent:
            rec_gain = 0.0
        else:
            gain_for_rms = target_rms_dbfs - rms_db
            gain_for_peak = target_peak_dbfs - peak_db
            # Never recommend boosting into clipping; limit upward gain gently
            rec_gain = round(float(np.clip(min(gain_for_rms, gain_for_peak), -24.0, 12.0)), 2)

        audited.append(
            StemAuditFile(
                filename=fp.name,
                path=str(fp),
                channels=n_ch,
                sample_rate=sr,
                bit_depth=bit_depth,
                duration_sec=round(dur, 3),
                peak_dbfs=round(peak_db, 2),
                true_peak_dbtp=round(true_peak_db, 2),
                rms_dbfs=round(rms_db, 2),
                lufs=round(lufs, 2),
                dc_offset=round(dc_offset, 6),
                clip_count=clip_count,
                is_silent=is_silent,
                is_dual_mono=is_dm,
                lr_correlation=lr_corr,
                lr_diff_db=lr_diff,
                recommended_gain_db=rec_gain,
                flags=flags,
            )
        )

    dominant_sr = Counter(f.sample_rate for f in audited).most_common(1)[0][0] if audited else 48000
    dominant_dur = (
        Counter(round(f.duration_sec, 1) for f in audited).most_common(1)[0][0]
        if audited
        else 0.0
    )

    sr_mismatches = [f.filename for f in audited if f.sample_rate != dominant_sr]
    dur_mismatches = [
        f.filename for f in audited if abs(f.duration_sec - dominant_dur) > 0.25
    ]
    for f in audited:
        if f.filename in sr_mismatches:
            f.flags.append("SR_MISMATCH")
        if f.filename in dur_mismatches:
            f.flags.append("LEN_MISMATCH")

    phase_pairs = _match_phase_pairs(files)
    inverted_files = {p.file_b for p in phase_pairs if p.status == "INVERTED"}
    for f in audited:
        if f.filename in inverted_files:
            f.flags.append("PHASE_INV")

    audited = classify_audit_files(
        audited,
        custom_rules=custom_rules or [],
        use_audio_ml=use_audio_ml,
        use_llm=use_llm,
    )

    return IngestAuditResponse(
        folder_path=str(Path(folder_path)),
        file_count=len(audited),
        dominant_sample_rate=dominant_sr,
        dominant_duration_sec=round(dominant_dur, 3),
        sample_rate_mismatches=sr_mismatches,
        duration_mismatches=dur_mismatches,
        dual_mono_count=sum(1 for f in audited if f.is_dual_mono),
        clipping_count=sum(1 for f in audited if "CLIPPING" in f.flags),
        silent_count=sum(1 for f in audited if f.is_silent),
        phase_pairs=phase_pairs,
        files=audited,
    )


def prepare_stems(req: PrepareStemsRequest, default_output_dir: Path) -> list[PreparedStemResult]:
    """Write non-destructive prepped WAV copies (mono conversion, DC removal, gain staging, polarity)."""
    out_dir = Path(req.output_dir) if req.output_dir else default_output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    audit = audit_folder(
        req.folder_path,
        target_rms_dbfs=req.target_rms_dbfs,
        target_peak_dbfs=req.target_peak_dbfs,
        use_audio_ml=True,
        use_llm=False,
    )
    audit_map = {f.filename: f for f in audit.files}
    inverted_names = {p.file_b for p in audit.phase_pairs if p.status == "INVERTED"}

    plan_by_name: dict[str, TrackPlanItem] = (
        {t.filename: t for t in req.tracks} if req.tracks else {}
    )

    results: list[PreparedStemResult] = []
    for f in audit.files:
        plan = plan_by_name.get(f.filename)
        target_name = plan.target_name if plan else f.suggested_name
        skip = (plan.skip if plan else False) or (req.skip_silent and f.is_silent)
        if skip:
            results.append(
                PreparedStemResult(
                    source_filename=f.filename,
                    output_path="",
                    target_name=target_name,
                    channels_before=f.channels,
                    channels_after=f.channels,
                    applied_gain_db=0.0,
                    polarity_flipped=False,
                    dc_removed=False,
                    skipped=True,
                    reason="Silent / skipped by prep plan",
                )
            )
            continue

        samples, sr, _ = load_audio(f.path)
        ch_before = samples.shape[1]

        dc_removed = False
        if req.remove_dc and abs(float(np.mean(samples))) > 1e-5:
            samples = samples - np.mean(samples, axis=0, keepdims=True)
            dc_removed = True

        convert_mono = (
            plan.convert_to_mono if plan is not None else (req.convert_dual_mono and f.is_dual_mono)
        )
        if convert_mono and samples.shape[1] == 2:
            samples = (0.5 * (samples[:, 0] + samples[:, 1]))[:, np.newaxis]

        flip_pol = (
            plan.flip_polarity
            if plan is not None
            else (req.flip_inverted_pairs and f.filename in inverted_names)
        )
        if flip_pol:
            samples = -samples

        gain_db = (
            plan.gain_db
            if plan is not None and plan.gain_db != 0.0
            else (f.recommended_gain_db if req.apply_gain_staging else 0.0)
        )
        if gain_db != 0.0:
            samples = samples * (10.0 ** (gain_db / 20.0))

        # Safety ceiling to keep WAVs strictly below full scale
        peak = float(np.max(np.abs(samples)))
        if peak > 0.99:
            samples = samples * (0.99 / peak)

        safe_stem = "".join(c if c.isalnum() or c in "_- " else "_" for c in target_name).strip()
        if not safe_stem:
            safe_stem = Path(f.filename).stem
        out_path = save_wav(out_dir / f"{safe_stem}.wav", samples, sr, bit_depth=24)

        results.append(
            PreparedStemResult(
                source_filename=f.filename,
                output_path=str(out_path),
                target_name=safe_stem,
                channels_before=ch_before,
                channels_after=samples.shape[1],
                applied_gain_db=round(gain_db, 2),
                polarity_flipped=flip_pol,
                dc_removed=dc_removed,
                skipped=False,
            )
        )

    return results
