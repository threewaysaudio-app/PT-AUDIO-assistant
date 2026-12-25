from __future__ import annotations

from pt_audio_assistant.dsp.classifier import classify_audit_files, classify_tier1_name
from pt_audio_assistant.dsp.ingest_audit import audit_folder
from pt_audio_assistant.models import CustomAliasRule, StemAuditFile


def test_tier1_western_and_indonesian_aliases():
    custom = [CustomAliasRule(pattern="ketipung", category="DRUMS", canonical_prefix="DR_")]
    assert classify_tier1_name("Ketipung_Dangdut.wav", custom)[0] == "DRUMS"
    assert classify_tier1_name("Kendang_Intro.wav", [])[0] == "DRUMS"
    assert classify_tier1_name("Suling_Melodi.wav", [])[0] == "KEYS_SYNTH"
    assert classify_tier1_name("Vokal_Utama_Take2.wav", [])[0] == "VOCALS_LEAD"
    assert classify_tier1_name("BGV_Chorus_L.wav", [])[0] == "VOCALS_BGV"
    assert classify_tier1_name("808_Spinz.wav", [])[0] == "BASS"
    assert classify_tier1_name("Audio_01.wav", []) is None


def test_tier2_classifies_generic_audio_01_pad(demo_pack):
    folder, files = demo_pack
    res = audit_folder(folder, use_audio_ml=True, use_llm=False)
    by_name = {f.filename: f for f in res.files}
    audio01 = by_name["Audio_01.wav"]
    assert audio01.classification_tier == "audio_ml"
    assert audio01.category in ("KEYS_SYNTH", "GUITARS")
    assert audio01.classification_confidence >= 0.6

    # Verify canonical sort puts DRUMS before VOCALS_LEAD
    cats = [f.category for f in res.files]
    assert cats.index("DRUMS") < cats.index("VOCALS_LEAD")
