from __future__ import annotations

from pt_audio_assistant.ai.lyric_search import find_explicit_words, parse_timed_lyrics, search_lyrics
from pt_audio_assistant.ai.revision_parser import generate_client_reply, parse_revision_notes


def test_parse_indonesian_whatsapp_revisions():
    msg = """Bro revisi v1 ya:
    - 0:42 vokal agak tenggelam
    - 1:15 snare kurang punch, 2:03 gitar kiri ada klik
    - menit satu dua puluh bass kepanjangan
    - 2:45-2:52 chorus terakhir pengen lebih gede"""
    items = parse_revision_notes(msg, session_label="Song v1")
    assert len(items) == 5
    secs = [i.seconds for i in items]
    assert secs == sorted(secs)
    assert 42.0 in secs
    assert 80.0 in secs  # "menit satu dua puluh"
    by_sec = {i.seconds: i for i in items}
    assert by_sec[42.0].category == "VOCAL"
    assert by_sec[75.0].category == "DRUMS"
    assert by_sec[123.0].category == "EDIT_FIX"
    assert by_sec[165.0].end_timestamp_str == "2:52.000"


def test_parse_frameio_csv_and_generate_reply():
    csv_text = "Timecode,Comment\n00:18,Lead vocal too quiet\n01:02,Snare needs crack\n"
    items = parse_revision_notes(csv_text, session_label="CSV")
    assert len(items) == 2
    items[0] = items[0].model_copy(update={"done": True})
    reply_id = generate_client_reply(items, mix_version="v2", language="id")
    assert "0:18" in reply_id and "(done)" in reply_id
    reply_en = generate_client_reply(items, mix_version="v2", language="en")
    assert "Still pending" in reply_en


def test_lyric_lrc_search_and_explicit_finder():
    lrc = "[00:02.00] Waktu terus berjalan\n[00:06.00] Damn ini terlalu keras"
    words = parse_timed_lyrics(lrc)
    hits = search_lyrics(words, "terus berjalan")
    assert len(hits) == 1
    assert hits[0].start_sec >= 2.0
    exp = find_explicit_words(words)
    assert len(exp) == 1
    assert "damn" in exp[0].snippet.lower()
