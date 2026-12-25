from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Optional

import numpy as np

from pt_audio_assistant.dsp.wav_io import load_audio
from pt_audio_assistant.models import SongSection, StructureResponse
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec

SECTION_COLORS = {
    "Intro": 11,
    "Verse 1": 13,
    "Verse 2": 13,
    "Chorus 1": 5,
    "Chorus 2": 5,
    "Bridge": 8,
    "Outro": 21,
}


def _estimate_bpm_from_envelope(env: np.ndarray, hop_sec: float) -> float:
    """Estimate BPM via autocorrelation of the onset strength envelope."""
    if env.size < 20:
        return 120.0
    onset = np.maximum(0.0, np.diff(env))
    if np.std(onset) < 1e-8:
        return 120.0
    onset = onset - np.mean(onset)
    ac = np.correlate(onset, onset, mode="full")[len(onset) - 1 :]
    min_lag = max(1, int((60.0 / 180.0) / hop_sec))
    max_lag = min(len(ac) - 1, int((60.0 / 70.0) / hop_sec))
    if max_lag <= min_lag:
        return 120.0
    lag = min_lag + int(np.argmax(ac[min_lag : max_lag + 1]))
    bpm = 60.0 / (lag * hop_sec)
    while bpm < 80.0:
        bpm *= 2.0
    while bpm > 165.0:
        bpm /= 2.0
    return round(float(bpm), 1)


def _label_sections(energies: list[float]) -> list[str]:
    if len(energies) == 1:
        return ["Verse 1"]
    peak_e = max(energies) if energies else 1.0
    labels: list[str] = []
    verse_idx = 0
    chorus_idx = 0
    for i, e in enumerate(energies):
        norm = e / max(peak_e, 1e-9)
        if i == 0:
            labels.append("Intro")
        elif i == len(energies) - 1 and norm < 0.72:
            labels.append("Outro")
        elif norm >= 0.80:
            chorus_idx += 1
            labels.append(f"Chorus {chorus_idx}")
        elif i >= len(energies) // 2 and i < len(energies) - 1 and chorus_idx >= 1 and norm < 0.65:
            labels.append("Bridge")
        else:
            verse_idx += 1
            labels.append(f"Verse {verse_idx}")
    return labels


def detect_song_sections(
    audio_path: str | Path,
    *,
    bpm_hint: Optional[float] = None,
) -> StructureResponse:
    """
    Detect musical sections (Intro/Verse/Chorus/Bridge/Outro) and BPM.
    Uses `allin1` if installed locally; otherwise runs fast native DSP novelty segmentation.
    """
    p = Path(audio_path)
    if not p.is_file():
        raise FileNotFoundError(f"Audio file not found: {p}")

    samples, sr, _ = load_audio(p)
    mono = np.mean(samples, axis=1)
    dur = len(mono) / float(sr) if sr else 0.0

    # Optional hook for allin1 when installed on studio GPU/CPU
    engine = "dsp_novelty"
    if importlib.util.find_spec("allin1") is not None:
        try:
            import allin1  # type: ignore

            res = allin1.analyze(str(p))
            sections: list[SongSection] = []
            for idx, seg in enumerate(getattr(res, "segments", []), start=1):
                lbl = str(seg.label).title()
                sections.append(
                    SongSection(
                        number=idx,
                        label=lbl,
                        start_sec=round(float(seg.start), 3),
                        end_sec=round(float(seg.end), 3),
                        start_tc=format_seconds_to_minsec(float(seg.start)),
                        end_tc=format_seconds_to_minsec(float(seg.end)),
                        color_index=SECTION_COLORS.get(lbl, 11),
                        energy_norm=0.8,
                    )
                )
            if sections:
                return StructureResponse(
                    audio_path=str(p),
                    engine="allin1",
                    estimated_bpm=float(getattr(res, "bpm", bpm_hint or 120.0)),
                    duration_sec=round(dur, 3),
                    sections=sections,
                )
        except Exception:
            engine = "dsp_novelty"

    # Native DSP RMS + spectral-difference novelty segmentation
    hop_sec = 0.05
    hop = max(1, int(hop_sec * sr))
    n_frames = len(mono) // hop
    if n_frames < 8:
        return StructureResponse(
            audio_path=str(p),
            engine=engine,
            estimated_bpm=bpm_hint or 120.0,
            duration_sec=round(dur, 3),
            sections=[
                SongSection(
                    number=1,
                    label="Intro",
                    start_sec=0.0,
                    end_sec=round(dur, 3),
                    start_tc=format_seconds_to_minsec(0.0),
                    end_tc=format_seconds_to_minsec(dur),
                    color_index=11,
                    energy_norm=1.0,
                )
            ],
        )

    frames = mono[: n_frames * hop].reshape(n_frames, hop)
    rms_env = np.sqrt(np.mean(frames ** 2, axis=1))
    est_bpm = bpm_hint if bpm_hint else _estimate_bpm_from_envelope(rms_env, hop_sec)

    # Smooth energy curve over ~0.5 s for section boundaries
    win = max(3, int(0.5 / hop_sec))
    kernel = np.ones(win, dtype=np.float64) / win
    smooth = np.convolve(rms_env, kernel, mode="same")

    # Compute local contrast novelty between adjacent windows
    ctx = max(6, int(min(1.5, dur / 8.0) / hop_sec))
    novelty = np.zeros(n_frames, dtype=np.float64)
    for i in range(ctx, n_frames - ctx):
        left = float(np.mean(smooth[i - ctx : i]))
        right = float(np.mean(smooth[i : i + ctx]))
        novelty[i] = abs(right - left)

    min_sep = max(10, int(max(1.5, dur / 7.0) / hop_sec))
    boundaries = [0]
    thr = float(np.mean(novelty) + 0.6 * np.std(novelty))
    for i in range(ctx, n_frames - ctx):
        if novelty[i] >= thr and novelty[i] == float(np.max(novelty[max(0, i - min_sep // 2) : min(n_frames, i + min_sep // 2 + 1)])):
            if i - boundaries[-1] >= min_sep:
                boundaries.append(i)
    boundaries.append(n_frames)

    # If signal was too uniform, subdivide evenly into sensible musical sections
    if len(boundaries) <= 2 and dur >= 6.0:
        n_parts = 4 if dur < 20.0 else 6
        boundaries = [int(round(i * n_frames / n_parts)) for i in range(n_parts + 1)]

    seg_energies = [
        float(np.mean(rms_env[boundaries[i] : boundaries[i + 1]]))
        for i in range(len(boundaries) - 1)
    ]
    peak_e = max(seg_energies) if seg_energies else 1.0
    labels = _label_sections(seg_energies)

    sections = []
    for idx, lbl in enumerate(labels):
        s_sec = boundaries[idx] * hop_sec
        e_sec = min(dur, boundaries[idx + 1] * hop_sec)
        sections.append(
            SongSection(
                number=idx + 1,
                label=lbl,
                start_sec=round(s_sec, 3),
                end_sec=round(e_sec, 3),
                start_tc=format_seconds_to_minsec(s_sec),
                end_tc=format_seconds_to_minsec(e_sec),
                color_index=SECTION_COLORS.get(lbl, 11),
                energy_norm=round(seg_energies[idx] / max(peak_e, 1e-9), 3),
            )
        )

    return StructureResponse(
        audio_path=str(p),
        engine=engine,
        estimated_bpm=est_bpm,
        duration_sec=round(dur, 3),
        sections=sections,
    )
