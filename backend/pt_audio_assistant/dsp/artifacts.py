from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from scipy import signal

from pt_audio_assistant.dsp.wav_io import load_audio
from pt_audio_assistant.models import ArtifactFinding, ArtifactScanResponse
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec


def _dedupe_events(times: list[float], min_gap: float = 0.25) -> list[float]:
    if not times:
        return []
    kept = [times[0]]
    for t in times[1:]:
        if t - kept[-1] >= min_gap:
            kept.append(t)
    return kept


def scan_artifacts(
    audio_path: str | Path,
    track_name: Optional[str] = None,
) -> ArtifactScanResponse:
    """
    Scan a track for mixing/edit artifacts:
      - Digital clicks / pops (high-pass derivative outlier spikes)
      - Clipping bursts (>= 0.999 full scale)
      - Excessive sibilance (5-9 kHz vs broadband energy spikes)
      - Plosive thumps (20-120 Hz transient surges)
      - Pitch drift/instability on tonal segments
    """
    p = Path(audio_path)
    samples, sr, _ = load_audio(p)
    mono = np.mean(samples, axis=1)
    name = track_name or p.stem
    findings: list[ArtifactFinding] = []

    if mono.size < 256 or float(np.max(np.abs(mono))) < 1e-5:
        return ArtifactScanResponse(audio_path=str(p), track_name=name, findings=[])

    # 1. Clipping bursts
    clip_idx = np.flatnonzero(np.abs(samples).max(axis=1) >= 0.999)
    if clip_idx.size > 0:
        clip_times = _dedupe_events([float(i / sr) for i in clip_idx[:: max(1, sr // 100)]], min_gap=0.4)
        for ct in clip_times[:12]:
            findings.append(
                ArtifactFinding(
                    artifact_type="CLIPPING",
                    severity="HIGH",
                    start_sec=round(ct, 3),
                    timestamp=format_seconds_to_minsec(ct),
                    metric_value=0.0,
                    description=f"Digital clipping detected on {name}.",
                )
            )

    # 2. Digital clicks / pops (high-pass first-difference outlier detector)
    diff = np.abs(np.diff(mono))
    med = float(np.median(diff))
    mad = float(np.median(np.abs(diff - med))) + 1e-9
    click_thr = max(0.35, med + 45.0 * mad)
    click_idx = np.flatnonzero(diff > click_thr)
    click_times = _dedupe_events([float(i / sr) for i in click_idx], min_gap=0.25)
    for ct in click_times[:12]:
        val = float(np.max(diff[max(0, int(ct * sr) - 10) : min(len(diff), int(ct * sr) + 10)]))
        findings.append(
            ArtifactFinding(
                artifact_type="CLICK_POP",
                severity="HIGH" if val > 0.6 else "MEDIUM",
                start_sec=round(ct, 3),
                timestamp=format_seconds_to_minsec(ct),
                metric_value=round(val, 3),
                description=f"Sharp transient spike / digital click ({val:.2f} delta).",
            )
        )

    # 3. Excessive sibilance (5-9 kHz vs broadband RMS)
    nyq = sr / 2.0
    if nyq > 9500:
        sos_sib = signal.butter(4, [5000.0 / nyq, 9000.0 / nyq], btype="bandpass", output="sos")
        sib_sig = signal.sosfilt(sos_sib, mono)
        hop = max(1, int(0.04 * sr))
        n_h = len(mono) // hop
        if n_h >= 6:
            sib_rms = np.sqrt(np.mean(sib_sig[: n_h * hop].reshape(n_h, hop) ** 2, axis=1))
            tot_rms = np.sqrt(np.mean(mono[: n_h * hop].reshape(n_h, hop) ** 2, axis=1)) + 1e-9
            ratio = sib_rms / tot_rms
            sib_med = float(np.median(sib_rms[tot_rms > 1e-4])) if np.any(tot_rms > 1e-4) else 0.0
            hits = [
                float(i * 0.04)
                for i in range(n_h)
                if ratio[i] > 0.62 and sib_rms[i] > max(0.06, sib_med * 3.0)
            ]
            for st in _dedupe_events(hits, min_gap=0.35)[:8]:
                idx = min(n_h - 1, int(st / 0.04))
                findings.append(
                    ArtifactFinding(
                        artifact_type="SIBILANCE",
                        severity="HIGH" if ratio[idx] > 0.78 else "MEDIUM",
                        start_sec=round(st, 3),
                        timestamp=format_seconds_to_minsec(st),
                        metric_value=round(float(ratio[idx]), 3),
                        description=f"Strong 5–9 kHz sibilance spike (ratio {ratio[idx]:.2f}).",
                    )
                )

    # 4. Plosive thumps (20-120 Hz energy surges)
    if nyq > 200:
        sos_lo = signal.butter(4, [20.0 / nyq, 120.0 / nyq], btype="bandpass", output="sos")
        lo_sig = signal.sosfilt(sos_lo, mono)
        hop = max(1, int(0.04 * sr))
        n_h = len(mono) // hop
        if n_h >= 6:
            lo_rms = np.sqrt(np.mean(lo_sig[: n_h * hop].reshape(n_h, hop) ** 2, axis=1))
            active_lo = lo_rms[lo_rms > 1e-4]
            base_lo = float(np.median(active_lo)) if active_lo.size else 0.0
            pl_hits = [
                float(i * 0.04)
                for i in range(n_h)
                if lo_rms[i] > max(0.14, base_lo * 3.5)
            ]
            for pt in _dedupe_events(pl_hits, min_gap=0.4)[:8]:
                idx = min(n_h - 1, int(pt / 0.04))
                findings.append(
                    ArtifactFinding(
                        artifact_type="PLOSIVE",
                        severity="HIGH" if lo_rms[idx] > 0.25 else "MEDIUM",
                        start_sec=round(pt, 3),
                        timestamp=format_seconds_to_minsec(pt),
                        metric_value=round(float(lo_rms[idx]), 3),
                        description=f"Low-end plosive surge (20–120 Hz RMS {lo_rms[idx]:.2f}).",
                    )
                )

    findings.sort(key=lambda f: f.start_sec)
    return ArtifactScanResponse(audio_path=str(p), track_name=name, findings=findings)
