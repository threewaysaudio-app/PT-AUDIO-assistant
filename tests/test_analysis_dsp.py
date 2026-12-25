from __future__ import annotations

from pt_audio_assistant.dsp.artifacts import scan_artifacts
from pt_audio_assistant.dsp.masking import compare_mix_vs_reference, detect_frequency_masking
from pt_audio_assistant.dsp.structure import detect_song_sections


def test_song_structure_detects_sections_and_bpm(demo_pack):
    _, files = demo_pack
    res = detect_song_sections(files["Rough_Mix.wav"])
    assert len(res.sections) >= 3
    assert 70.0 <= res.estimated_bpm <= 170.0
    assert res.sections[0].start_sec == 0.0
    assert res.sections[-1].end_sec <= res.duration_sec + 0.05


def test_artifact_scanner_detects_click_sibilance_and_plosive(demo_pack):
    _, files = demo_pack
    vox_scan = scan_artifacts(files["Lead_Vox.wav"], "Lead_Vox")
    types = {f.artifact_type for f in vox_scan.findings}
    assert "CLICK_POP" in types
    assert "SIBILANCE" in types
    assert "PLOSIVE" in types

    bass_scan = scan_artifacts(files["Bass_808_Hot.wav"], "Bass_808")
    assert any(f.artifact_type == "CLIPPING" for f in bass_scan.findings)


def test_reference_compare_and_masking(demo_pack):
    _, files = demo_pack
    cmp = compare_mix_vs_reference(files["Rough_Mix.wav"], files["Reference_Track.wav"])
    assert len(cmp.bands) == 6
    assert len(cmp.suggestions) >= 1

    mask = detect_frequency_masking(files["Lead_Vox.wav"], files["Guitars_Stereo.wav"])
    assert len(mask.clashes) == 6
    assert mask.clashes[0].overlap_score >= mask.clashes[-1].overlap_score
