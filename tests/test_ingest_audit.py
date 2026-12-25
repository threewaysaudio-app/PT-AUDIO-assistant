from __future__ import annotations

from pathlib import Path

import numpy as np

from pt_audio_assistant.dsp.ingest_audit import audit_folder, prepare_stems
from pt_audio_assistant.dsp.wav_io import load_audio
from pt_audio_assistant.models import PrepareStemsRequest


def test_audit_detects_dual_mono_clipping_silent_and_phase_inversion(demo_pack):
    folder, _ = demo_pack
    res = audit_folder(folder)
    assert res.file_count >= 10
    assert res.dominant_sample_rate == 48000
    assert res.dual_mono_count >= 1
    assert res.clipping_count >= 1
    assert res.silent_count >= 1

    by_name = {f.filename: f for f in res.files}
    assert by_name["Kick_Stereo_DualMono.wav"].is_dual_mono is True
    assert "DUAL_MONO" in by_name["Kick_Stereo_DualMono.wav"].flags
    assert "CLIPPING" in by_name["Bass_808_Hot.wav"].flags
    assert by_name["FX_Empty.wav"].is_silent is True
    assert "SILENT" in by_name["FX_Empty.wav"].flags

    snare_pairs = [p for p in res.phase_pairs if "Snare" in p.pair_label]
    assert snare_pairs, "Expected Snare Top / Bot phase pair detection"
    assert snare_pairs[0].status == "INVERTED"
    assert snare_pairs[0].correlation < -0.8


def test_prepare_stems_converts_dual_mono_flips_phase_and_gain_stages(demo_pack, tmp_path: Path):
    folder, _ = demo_pack
    out_dir = tmp_path / "prepped"
    results = prepare_stems(
        PrepareStemsRequest(
            folder_path=str(folder),
            output_dir=str(out_dir),
            convert_dual_mono=True,
            skip_silent=True,
            apply_gain_staging=True,
            flip_inverted_pairs=True,
            target_rms_dbfs=-18.0,
            target_peak_dbfs=-12.0,
        ),
        default_output_dir=out_dir,
    )
    by_src = {r.source_filename: r for r in results}

    kick = by_src["Kick_Stereo_DualMono.wav"]
    assert kick.channels_before == 2
    assert kick.channels_after == 1
    assert Path(kick.output_path).is_file()
    loaded_kick, _, _ = load_audio(kick.output_path)
    assert loaded_kick.shape[1] == 1

    snare_bot = by_src["Snare_Bot_Inverted.wav"]
    assert snare_bot.polarity_flipped is True

    fx = by_src["FX_Empty.wav"]
    assert fx.skipped is True

    bass = by_src["Bass_808_Hot.wav"]
    assert bass.applied_gain_db < 0.0
    loaded_bass, _, _ = load_audio(bass.output_path)
    assert float(np.max(np.abs(loaded_bass))) <= 0.99
