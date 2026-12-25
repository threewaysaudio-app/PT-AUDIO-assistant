from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

SUPPORTED_AUDIO_EXTS = {".wav", ".aif", ".aiff", ".flac"}


def subtype_to_bit_depth(subtype: str) -> str:
    s = (subtype or "").upper()
    if "PCM_16" in s:
        return "16-bit"
    if "PCM_24" in s:
        return "24-bit"
    if "PCM_32" in s:
        return "32-bit int"
    if "FLOAT" in s:
        return "32-bit float"
    if "DOUBLE" in s:
        return "64-bit float"
    return subtype or "unknown"


def load_audio(path: str | Path) -> tuple[np.ndarray, int, str]:
    """Load audio file as float64 2D array shaped [samples, channels]."""
    p = Path(path)
    info = sf.info(str(p))
    data, sr = sf.read(str(p), dtype="float64", always_2d=True)
    return data, int(sr), subtype_to_bit_depth(info.subtype)


def save_wav(
    path: str | Path,
    samples: np.ndarray,
    sample_rate: int,
    bit_depth: int = 24,
) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, np.newaxis]
    subtype = {16: "PCM_16", 24: "PCM_24", 32: "FLOAT"}.get(bit_depth, "PCM_24")
    sf.write(str(p), arr, int(sample_rate), subtype=subtype, format="WAV")
    return p


def convert_to_mp3(
    wav_path: str | Path,
    mp3_path: str | Path,
    bitrate: str = "320k",
) -> tuple[bool, Optional[str], str]:
    """Convert WAV to MP3 using ffmpeg if installed. Returns (ok, out_path, note)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False, None, "ffmpeg not installed; skipped MP3 preview."
    src = Path(wav_path)
    dst = Path(mp3_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(src),
                "-vn",
                "-ar",
                "48000",
                "-b:a",
                bitrate,
                str(dst),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        if res.returncode != 0:
            return False, None, f"ffmpeg failed: {res.stderr.strip()[:200]}"
        return True, str(dst), "ok"
    except Exception as exc:
        return False, None, str(exc)


def list_audio_files(folder_path: str | Path) -> list[Path]:
    folder = Path(folder_path)
    if not folder.is_dir():
        raise FileNotFoundError(f"Audio folder not found: {folder}")
    return sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS
    )


def db_from_linear(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0:
        return floor_db
    return float(max(floor_db, 20.0 * np.log10(val)))


def generate_demo_multitrack_pack(output_dir: str | Path) -> dict[str, str]:
    """
    Generate a realistic 48kHz/24-bit 12-second demo multitrack pack exercising:
      - True Dual-Mono false stereo file (Kick_Stereo_DualMono.wav)
      - Phase-inverted drum pair (Snare_Top.wav vs Snare_Bot_Inverted.wav)
      - Hot clipped bass (Bass_808_Hot.wav)
      - Unrecognized generic filename with harmonic pad (Audio_01.wav)
      - Silent/empty stem (FX_Empty.wav)
      - Lead vocal with deliberate click, sibilance, and plosive artifacts
      - Distinct musical sections (Intro 0-2s, Verse 2-4s, Chorus 4-6.5s, Bridge 6.5-8.5s, Chorus2 8.5-10.5s, Outro 10.5-12s)
      - Rough_Mix.wav and Reference_Track.wav
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    sr = 48000
    dur = 12.0
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(42)

    bpm = 120.0
    beat_sec = 60.0 / bpm  # 0.5 s

    # Section amplitude envelopes for clear structural novelty
    def env_range(start: float, end: float, fade: float = 0.08) -> np.ndarray:
        e = np.zeros(n, dtype=np.float64)
        i0, i1 = int(start * sr), int(end * sr)
        f = max(1, int(fade * sr))
        e[i0:i1] = 1.0
        if i1 - i0 > 2 * f:
            e[i0 : i0 + f] = np.linspace(0.0, 1.0, f)
            e[i1 - f : i1] = np.linspace(1.0, 0.0, f)
        return e

    e_drums = env_range(2.0, 6.5) + env_range(8.5, 10.8)
    e_bass = env_range(2.0, 6.5) + env_range(8.5, 11.2)
    e_pad = env_range(0.0, 12.0, 0.25) * (
        0.35 + 0.65 * (env_range(4.0, 6.5) + env_range(8.5, 10.5))
    )
    e_vox = env_range(2.0, 6.4) + 0.6 * env_range(6.6, 8.4) + env_range(8.6, 10.5)
    e_gtr = 0.45 * env_range(0.0, 4.0) + 1.0 * env_range(4.0, 6.5) + 0.35 * env_range(6.5, 8.5) + 1.0 * env_range(8.5, 10.5)

    # 1. Kick (false stereo: identical L and R)
    kick = np.zeros(n, dtype=np.float64)
    beat_times = np.arange(0.0, dur, beat_sec)
    for bt in beat_times:
        idx = int(bt * sr)
        klen = int(0.24 * sr)
        if idx + klen > n:
            continue
        kt = np.arange(klen, dtype=np.float64) / sr
        freq_sweep = 48.0 + 110.0 * np.exp(-kt * 28.0)
        phase = 2.0 * np.pi * np.cumsum(freq_sweep) / sr
        kick[idx : idx + klen] += 0.48 * np.sin(phase) * np.exp(-kt * 11.0)
    kick *= e_drums
    kick_dual_mono = np.column_stack([kick, kick])

    # 2. Snare Top & Snare Bottom (deliberately inverted polarity for phase detection!)
    snare = np.zeros(n, dtype=np.float64)
    for i, bt in enumerate(beat_times):
        if i % 2 == 1:
            idx = int(bt * sr)
            slen = int(0.20 * sr)
            if idx + slen > n:
                continue
            st = np.arange(slen, dtype=np.float64) / sr
            body = 0.25 * np.sin(2.0 * np.pi * 195.0 * st) * np.exp(-st * 18.0)
            noise = 0.22 * rng.standard_normal(slen) * np.exp(-st * 22.0)
            snare[idx : idx + slen] += body + noise
    snare *= e_drums
    snare_top = snare[:, np.newaxis]
    snare_bot_inv = (-0.92 * snare)[:, np.newaxis]  # Strong negative correlation (~ -1.0)

    # 3. Bass 808 (deliberately clipped hot >= 0 dBFS!)
    bass_notes = [55.0, 55.0, 65.41, 73.42]
    bass_freq = np.zeros(n, dtype=np.float64)
    for i in range(n):
        bar_idx = int((t[i] // 2.0)) % len(bass_notes)
        bass_freq[i] = bass_notes[bar_idx]
    bass_phase = 2.0 * np.pi * np.cumsum(bass_freq) / sr
    bass_raw = (
        1.22 * np.sin(bass_phase) + 0.30 * np.sin(2.0 * bass_phase)
    ) * e_bass
    bass_hot = np.clip(bass_raw, -1.0, 1.0)[:, np.newaxis]

    # 4. Stereo Guitars (wide chordal strum)
    gtr_l = np.zeros(n, dtype=np.float64)
    gtr_r = np.zeros(n, dtype=np.float64)
    chord_freqs = [220.0, 261.63, 329.63, 440.0]
    for ci, f in enumerate(chord_freqs):
        sig_l = 0.065 * np.sin(2.0 * np.pi * f * t + ci * 0.4)
        sig_r = 0.065 * np.sin(2.0 * np.pi * (f * 1.003) * t + ci * 1.1)
        gtr_l += sig_l
        gtr_r += sig_r
    gtr_env = e_gtr * (0.55 + 0.45 * np.maximum(0.0, np.sin(2.0 * np.pi * 2.0 * t)))
    # Add mid-range harmonic presence to demonstrate masking against vocals
    gtr_l += 0.04 * np.sin(2.0 * np.pi * 2400.0 * t) * e_gtr
    gtr_r += 0.04 * np.sin(2.0 * np.pi * 2520.0 * t + 0.9) * e_gtr
    gtr_stereo = np.column_stack([gtr_l * gtr_env, gtr_r * gtr_env])

    # 5. Generic filename Audio_01.wav -> warm sustained harmonic pad (tests Tier 2 audio classifier)
    pad_l = (
        0.09 * np.sin(2.0 * np.pi * 220.0 * t)
        + 0.07 * np.sin(2.0 * np.pi * 330.0 * t + 0.3)
        + 0.06 * np.sin(2.0 * np.pi * 440.0 * t + 0.7)
    ) * e_pad
    pad_r = (
        0.09 * np.sin(2.0 * np.pi * 220.8 * t + 0.5)
        + 0.07 * np.sin(2.0 * np.pi * 331.2 * t + 1.0)
        + 0.06 * np.sin(2.0 * np.pi * 441.5 * t + 1.3)
    ) * e_pad
    audio_01_pad = np.column_stack([pad_l, pad_r])

    # 6. Lead Vocal with formant-ish phrase + deliberate click, sibilance, plosive
    vox_f0 = 310.0 + 35.0 * np.sin(2.0 * np.pi * 0.75 * t)
    vp = 2.0 * np.pi * np.cumsum(vox_f0) / sr
    vox = (
        0.14 * np.sin(vp)
        + 0.09 * np.sin(2.0 * np.pi * np.cumsum(vox_f0 * 2.0) / sr)
        + 0.06 * np.sin(2.0 * np.pi * np.cumsum(vox_f0 * 3.0) / sr)
        + 0.045 * np.sin(2.0 * np.pi * 2450.0 * t)
    ) * e_vox * (0.4 + 0.6 * np.abs(np.sin(2.0 * np.pi * 1.4 * t)))
    # Inject digital click at 2.80 s
    click_idx = int(2.80 * sr)
    vox[click_idx : click_idx + 4] += np.array([0.85, -0.75, 0.55, -0.25])
    # Inject sibilance burst (7 kHz band) at 4.50 s
    sib_i0, sib_i1 = int(4.50 * sr), int(4.68 * sr)
    sib_t = np.arange(sib_i1 - sib_i0, dtype=np.float64) / sr
    vox[sib_i0:sib_i1] += 0.36 * np.sin(2.0 * np.pi * 7100.0 * sib_t) * np.hanning(len(sib_t))
    # Inject plosive thump (65 Hz burst) at 5.70 s
    pl_i0, pl_i1 = int(5.70 * sr), int(5.82 * sr)
    pl_t = np.arange(pl_i1 - pl_i0, dtype=np.float64) / sr
    vox[pl_i0:pl_i1] += 0.55 * np.sin(2.0 * np.pi * 68.0 * pl_t) * np.hanning(len(pl_t))
    lead_vox = vox[:, np.newaxis]

    # 7. Backing vocals (stereo pair)
    bgv_l = 0.08 * np.sin(2.0 * np.pi * 440.0 * t + 0.2) * env_range(4.0, 6.4) + 0.08 * np.sin(2.0 * np.pi * 440.0 * t) * env_range(8.6, 10.5)
    bgv_r = 0.08 * np.sin(2.0 * np.pi * 554.37 * t + 0.8) * env_range(4.0, 6.4) + 0.08 * np.sin(2.0 * np.pi * 554.37 * t) * env_range(8.6, 10.5)
    bgv = np.column_stack([bgv_l, bgv_r])

    # 8. Silent FX track
    fx_empty = np.zeros((n, 2), dtype=np.float64)

    # Write individual stems
    created: dict[str, str] = {}
    files_to_write = {
        "Kick_Stereo_DualMono.wav": kick_dual_mono,
        "Snare_Top.wav": snare_top,
        "Snare_Bot_Inverted.wav": snare_bot_inv,
        "Bass_808_Hot.wav": bass_hot,
        "Guitars_Stereo.wav": gtr_stereo,
        "Audio_01.wav": audio_01_pad,
        "Lead_Vox.wav": lead_vox,
        "BGV_Stereo.wav": bgv,
        "FX_Empty.wav": fx_empty,
    }
    for fname, arr in files_to_write.items():
        p = save_wav(out / fname, arr, sample_rate=sr, bit_depth=24)
        created[fname] = str(p)

    # Create Rough_Mix.wav (sum of non-clipped safe elements) & Reference_Track.wav (slightly brighter/louder)
    def _to_st(a: np.ndarray) -> np.ndarray:
        return np.repeat(a, 2, axis=1) if a.shape[1] == 1 else a

    rough = (
        0.5 * kick_dual_mono
        + 0.4 * _to_st(snare_top)
        + 0.25 * _to_st(bass_hot)
        + 0.55 * gtr_stereo
        + 0.45 * audio_01_pad
        + 0.7 * _to_st(lead_vox)
        + 0.5 * bgv
    )
    rough = np.clip(rough * 0.65, -0.95, 0.95)
    save_wav(out / "Rough_Mix.wav", rough, sample_rate=sr, bit_depth=24)
    created["Rough_Mix.wav"] = str(out / "Rough_Mix.wav")

    air = 0.03 * rng.standard_normal((n, 2)) * (0.2 + 0.8 * e_drums[:, np.newaxis])
    ref = np.clip(rough * 1.25 + 0.12 * kick_dual_mono + air, -0.96, 0.96)
    save_wav(out / "Reference_Track.wav", ref, sample_rate=sr, bit_depth=24)
    created["Reference_Track.wav"] = str(out / "Reference_Track.wav")

    return created
