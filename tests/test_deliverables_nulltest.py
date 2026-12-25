from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from pt_audio_assistant.dsp.deliverables_qc import (
    analyze_qc_file,
    render_qc_html_report,
    run_stems_null_test,
)
from pt_audio_assistant.dsp.ingest_audit import measure_integrated_lufs
from pt_audio_assistant.dsp.wav_io import save_wav


def test_lufs_calibrated_sine_wave():
    # A 1 kHz stereo sine wave at -18 dBFS RMS (0 dB K-weighting ≈ +0.7 dB shelf impact)
    sr = 48000
    t = np.arange(sr * 3, dtype=np.float64) / sr
    amp = 10.0 ** (-18.0 / 20.0) * math.sqrt(2.0)  # RMS = -18 dBFS
    sig = amp * np.sin(2.0 * np.pi * 1000.0 * t)
    stereo = np.column_stack([sig, sig])
    lufs = measure_integrated_lufs(stereo, sr)
    # ITU-R BS.1770-4 stereo 1kHz sine should read close to -14.3 to -15.5 LUFS (+3 dB stereo sum, -0.691 offset, shelf ~+0.8)
    assert -16.2 <= lufs <= -13.5

    # Verify dynamic sample-rate handling gives consistent reading at 44.1 kHz
    t44 = np.arange(44100 * 3, dtype=np.float64) / 44100
    sig44 = amp * np.sin(2.0 * np.pi * 1000.0 * t44)
    lufs44 = measure_integrated_lufs(np.column_stack([sig44, sig44]), 44100)
    assert abs(lufs - lufs44) < 0.25


def test_stems_null_test_pass_and_missing_stem_fail(tmp_path: Path):
    sr = 48000
    n = sr * 6
    t = np.arange(n, dtype=np.float64) / sr
    drums = 0.2 * np.sin(2.0 * np.pi * 80.0 * t)[:, np.newaxis]
    bass = 0.15 * np.sin(2.0 * np.pi * 55.0 * t)[:, np.newaxis]
    # Vocal burst ONLY between 3.5s and 4.5s to verify hotspot timestamp accuracy
    env = np.zeros(n, dtype=np.float64)
    env[int(3.5 * sr) : int(4.5 * sr)] = 1.0
    vox = (0.28 * np.sin(2.0 * np.pi * 440.0 * t) * env)[:, np.newaxis]

    full_mix = np.repeat(drums + bass + vox, 2, axis=1)
    p_mix = save_wav(tmp_path / "full.wav", full_mix, sr, 24)
    p_dr = save_wav(tmp_path / "drums.wav", np.repeat(drums, 2, axis=1), sr, 24)
    p_bs = save_wav(tmp_path / "bass.wav", np.repeat(bass, 2, axis=1), sr, 24)
    p_vx = save_wav(tmp_path / "vox.wav", np.repeat(vox, 2, axis=1), sr, 24)

    ok_res = run_stems_null_test(p_mix, [p_dr, p_bs, p_vx])
    assert ok_res.verdict == "PASS"
    assert ok_res.residual_rms_db < -90.0

    # Omit vocal stem -> must FAIL and localize around 3.5s!
    fail_res = run_stems_null_test(p_mix, [p_dr, p_bs])
    assert fail_res.verdict == "FAIL"
    assert fail_res.residual_peak_db > -20.0
    assert 3.0 <= fail_res.hotspots[0].start_sec <= 4.5

    qc = analyze_qc_file(p_mix, label="Full Mix")
    assert qc.headroom_ok is True
    report = render_qc_html_report([qc], fail_res, tmp_path / "QC.html")
    assert report.is_file()
    assert "FAIL" in report.read_text(encoding="utf-8")
