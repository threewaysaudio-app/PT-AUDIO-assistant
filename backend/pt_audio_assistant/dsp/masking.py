from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from scipy import signal

from pt_audio_assistant.dsp.ingest_audit import measure_integrated_lufs
from pt_audio_assistant.dsp.wav_io import db_from_linear, load_audio
from pt_audio_assistant.models import (
    BandComparison,
    MaskingClash,
    MaskingResponse,
    ReferenceCompareResponse,
)
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec

FREQ_BANDS: list[tuple[str, float, float]] = [
    ("Sub", 20.0, 60.0),
    ("Low", 60.0, 200.0),
    ("Low-Mid", 200.0, 600.0),
    ("Mid", 600.0, 2000.0),
    ("High-Mid", 2000.0, 6000.0),
    ("Air", 6000.0, 20000.0),
]


def _band_profile(samples: np.ndarray, sr: int) -> tuple[dict[str, float], dict[str, float]]:
    if samples.shape[1] == 1:
        st = np.repeat(samples, 2, axis=1)
    else:
        st = samples[:, :2]
    mid = 0.5 * (st[:, 0] + st[:, 1])
    side = 0.5 * (st[:, 0] - st[:, 1])

    nperseg = min(8192, max(256, len(mid)))
    freqs, psd_m = signal.welch(mid, fs=sr, nperseg=nperseg)
    _, psd_s = signal.welch(side, fs=sr, nperseg=nperseg)

    total_m = float(np.sum(psd_m)) + 1e-18
    band_db: dict[str, float] = {}
    band_width: dict[str, float] = {}

    for name, lo, hi in FREQ_BANDS:
        hi_clamped = min(hi, sr / 2.0 - 1.0)
        mask = (freqs >= lo) & (freqs < hi_clamped)
        em = float(np.sum(psd_m[mask]))
        es = float(np.sum(psd_s[mask]))
        # Normalized relative spectral balance in dB
        band_db[name] = round(10.0 * np.log10(max(em / total_m, 1e-12)), 2)
        band_width[name] = round(float(np.clip(es / max(em + es, 1e-12), 0.0, 1.0)), 3)

    return band_db, band_width


def compare_mix_vs_reference(
    mix_path: str | Path,
    ref_path: str | Path,
    llm_summary: Optional[str] = None,
) -> ReferenceCompareResponse:
    mix, mix_sr, _ = load_audio(mix_path)
    ref, ref_sr, _ = load_audio(ref_path)

    mix_lufs = measure_integrated_lufs(mix, mix_sr)
    ref_lufs = measure_integrated_lufs(ref, ref_sr)

    mix_crest = db_from_linear(float(np.max(np.abs(mix)))) - db_from_linear(float(np.sqrt(np.mean(mix ** 2))))
    ref_crest = db_from_linear(float(np.max(np.abs(ref)))) - db_from_linear(float(np.sqrt(np.mean(ref ** 2))))

    mix_b, mix_w = _band_profile(mix, mix_sr)
    ref_b, ref_w = _band_profile(ref, ref_sr)

    bands: list[BandComparison] = []
    suggestions: list[str] = []

    for name, lo, hi in FREQ_BANDS:
        delta = round(mix_b[name] - ref_b[name], 2)
        bands.append(
            BandComparison(
                band=name,
                freq_range=f"{int(lo)}-{int(hi)} Hz",
                mix_db=mix_b[name],
                ref_db=ref_b[name],
                delta_db=delta,
                mix_width=mix_w[name],
                ref_width=ref_w[name],
            )
        )
        if delta > 2.5:
            suggestions.append(f"{name} ({int(lo)}-{int(hi)} Hz) is {delta:+.1f} dB louder than reference — consider gentle cut/control.")
        elif delta < -2.5:
            suggestions.append(f"{name} ({int(lo)}-{int(hi)} Hz) is {delta:+.1f} dB quieter than reference — check presence/balance.")

    if mix_crest - ref_crest > 3.5:
        suggestions.append("Mix is noticeably more dynamic than reference; bus glue or mastering limiting may close the gap.")
    elif ref_crest - mix_crest > 3.5:
        suggestions.append("Mix is more compressed than reference; back off bus compression to retain punch.")

    if not suggestions:
        suggestions.append("Tonal balance sits close to the reference track across all 6 bands.")

    return ReferenceCompareResponse(
        mix_path=str(mix_path),
        ref_path=str(ref_path),
        mix_lufs=round(mix_lufs, 2),
        ref_lufs=round(ref_lufs, 2),
        lufs_delta=round(mix_lufs - ref_lufs, 2),
        mix_crest_db=round(mix_crest, 2),
        ref_crest_db=round(ref_crest, 2),
        bands=bands,
        suggestions=suggestions,
        llm_summary=llm_summary,
    )


def detect_frequency_masking(
    stem_a_path: str | Path,
    stem_b_path: str | Path,
    name_a: Optional[str] = None,
    name_b: Optional[str] = None,
) -> MaskingResponse:
    pa, pb = Path(stem_a_path), Path(stem_b_path)
    da, sra, _ = load_audio(pa)
    db, srb, _ = load_audio(pb)
    sr = sra
    ma = np.mean(da, axis=1)
    mb = np.mean(db, axis=1)
    min_len = min(len(ma), len(mb))
    ma, mb = ma[:min_len], mb[:min_len]
    if sra != srb:
        # Simple fallback note via resampling not needed for matching session SR
        mb = signal.resample(mb, len(ma))

    nperseg = min(2048, max(256, min_len // 4))
    noverlap = nperseg // 2
    freqs, times, za = signal.stft(ma, fs=sr, nperseg=nperseg, noverlap=noverlap)
    _, _, zb = signal.stft(mb, fs=sr, nperseg=nperseg, noverlap=noverlap)

    maga = np.abs(za)
    magb = np.abs(zb)

    label_a = name_a or pa.stem
    label_b = name_b or pb.stem
    clashes: list[MaskingClash] = []

    for name, lo, hi in FREQ_BANDS:
        hi_c = min(hi, sr / 2.0 - 1.0)
        mask = (freqs >= lo) & (freqs < hi_c)
        if not np.any(mask):
            continue
        ea = np.sum(maga[mask, :] ** 2, axis=0)
        eb = np.sum(magb[mask, :] ** 2, axis=0)
        denom = float(np.sqrt(np.sum(ea ** 2) * np.sum(eb ** 2))) + 1e-18
        overlap_score = float(np.clip(np.sum(ea * eb) / denom, 0.0, 1.0))

        # Worst clash time frame
        joint = np.sqrt(ea * eb)
        worst_idx = int(np.argmax(joint))
        worst_sec = float(times[worst_idx]) if worst_idx < len(times) else 0.0

        # Scale overlap relative to band energy presence
        band_weight = float(
            np.sqrt((np.mean(ea) / (np.mean(np.sum(maga ** 2, axis=0)) + 1e-18)) * (np.mean(eb) / (np.mean(np.sum(magb ** 2, axis=0)) + 1e-18)))
        )
        weighted_score = round(min(1.0, overlap_score * (0.4 + 2.5 * band_weight)), 3)

        if weighted_score >= 0.60:
            severity = "HIGH"
            suggestion = f"Carve 1.5–3 dB dynamically from {label_b} in {int(lo)}-{int(hi)} Hz around {format_seconds_to_minsec(worst_sec)} to unmask {label_a}."
        elif weighted_score >= 0.35:
            severity = "MODERATE"
            suggestion = f"Monitor overlap between {label_a} and {label_b} in {int(lo)}-{int(hi)} Hz; try mid/side EQ or slight panning."
        else:
            severity = "LOW"
            suggestion = f"Minimal masking between {label_a} and {label_b} in {int(lo)}-{int(hi)} Hz."

        clashes.append(
            MaskingClash(
                band=name,
                freq_range=f"{int(lo)}-{int(hi)} Hz",
                overlap_score=weighted_score,
                worst_timestamp=format_seconds_to_minsec(worst_sec),
                worst_sec=round(worst_sec, 3),
                severity=severity,
                suggestion=suggestion,
            )
        )

    clashes.sort(key=lambda c: c.overlap_score, reverse=True)
    return MaskingResponse(stem_a=label_a, stem_b=label_b, clashes=clashes)
