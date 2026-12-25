from __future__ import annotations

import csv
import io
import re
from typing import Literal, Optional

from pt_audio_assistant.ai import ollama_client
from pt_audio_assistant.models import REVISION_COLOR_INDEX, RevisionItem
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec

# Matches 0:42, 01:15, 1.20 (in music chat context), 01:02:03, optional range 1:15-1:20
TIME_RANGE_RE = re.compile(
    r"(?:menit\s+|at\s+|@\s*)?"
    r"(?P<start>(?:\d{1,2}:)?\d{1,2}[:.]\d{2})"
    r"(?:\s*(?:-|–|—|to|sd|sampai)\s*(?P<end>(?:\d{1,2}:)?\d{1,2}[:.]\d{2}))?",
    re.I,
)

# Indonesian spoken word numbers for common timestamps like "menit satu dua puluh"
SPOKEN_MIN_RE = re.compile(
    r"menit\s+(satu|dua|tiga|empat|lima|\d)\s+(?:detik\s+)?(lima\s+belas|tiga\s+puluh|empat\s+puluh\s+lima|dua\s+puluh|sepuluh|\d{1,2})",
    re.I,
)

WORD_NUM = {
    "satu": 1,
    "dua": 2,
    "tiga": 3,
    "empat": 4,
    "lima": 5,
    "sepuluh": 10,
    "lima belas": 15,
    "dua puluh": 20,
    "tiga puluh": 30,
    "empat puluh lima": 45,
}

CATEGORY_KEYWORDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(klik|click|pop|clip|noise|hiss|kresek|glitch|plosive|sibilan|ss+|edit|fade)\b", re.I), "EDIT_FIX"),
    (re.compile(r"\b(vokal|vocal|vox|lv|bgv|adlib|lirik|nyanyi|suara|backing|harmony)\b", re.I), "VOCAL"),
    (re.compile(r"\b(drum|kick|snare|hat|hi-?hat|tom|cymbal|clap|perc|kendang|punch)\b", re.I), "DRUMS"),
    (re.compile(r"\b(bass|808|sub|low\s*end|boom)\b", re.I), "BASS"),
    (re.compile(r"\b(gitar|guitar|gtr|piano|keys|rhodes|synth|pad|string|brass|suling)\b", re.I), "INSTRUMENT"),
    (re.compile(r"\b(gede|kecil|louder|quieter|balance|tenggelam|keras|reverb|delay|wide|stereo|bright|gelap|muddy|pan)\b", re.I), "MIX_BALANCE"),
]


def _parse_tc_token(token: str) -> float:
    norm = token.replace(".", ":")
    parts = [int(p) for p in norm.split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return float(parts[0])


def _classify_note(note: str) -> str:
    for rx, cat in CATEGORY_KEYWORDS:
        if rx.search(note):
            return cat
    return "GENERAL"


def _parse_csv_notes(raw_text: str, session_label: str) -> list[RevisionItem]:
    reader = csv.DictReader(io.StringIO(raw_text.strip()))
    if not reader.fieldnames:
        return []
    fields = {f.lower().strip(): f for f in reader.fieldnames}
    tc_key = next((fields[k] for k in fields if "time" in k or "tc" in k), None)
    note_key = next((fields[k] for k in fields if "comment" in k or "note" in k or "text" in k or "revisi" in k), None)
    if not tc_key or not note_key:
        return []
    items: list[RevisionItem] = []
    for row in reader:
        tc_val = (row.get(tc_key) or "").strip()
        note_val = (row.get(note_key) or "").strip()
        if not tc_val or not note_val:
            continue
        m = TIME_RANGE_RE.search(tc_val)
        if not m:
            continue
        sec = _parse_tc_token(m.group("start"))
        end_sec = _parse_tc_token(m.group("end")) if m.group("end") else None
        cat = _classify_note(note_val)
        items.append(
            RevisionItem(
                session_label=session_label,
                timestamp_str=format_seconds_to_minsec(sec),
                seconds=sec,
                end_timestamp_str=format_seconds_to_minsec(end_sec) if end_sec is not None else None,
                note=note_val,
                category=cat,  # type: ignore[arg-type]
                color_index=REVISION_COLOR_INDEX.get(cat, 11),
                parser_tier="regex",
            )
        )
    return items


def parse_revision_notes(
    raw_text: str,
    *,
    session_label: str = "Mix v1",
    use_llm: bool = False,
) -> list[RevisionItem]:
    """
    Hybrid parser extracting timestamped mixing revision items from messy WhatsApp,
    email, or Frame.io CSV notes (Indonesian + English).
    """
    text = (raw_text or "").strip()
    if not text:
        return []

    # 1. Optional Ollama LLM parser when requested for conversational prose
    if use_llm:
        data = ollama_client.generate_json(
            "Extract all music mixing revision notes from the text below into JSON: "
            '{"items":[{"seconds": 42, "end_seconds": null, "note": "Lead vocal louder", '
            '"category": "VOCAL|DRUMS|BASS|INSTRUMENT|MIX_BALANCE|EDIT_FIX|GENERAL"}]}. '
            f"Text:\n{text}"
        )
        if data and isinstance(data.get("items"), list) and data["items"]:
            llm_items: list[RevisionItem] = []
            for entry in data["items"]:
                try:
                    sec = float(entry["seconds"])
                    end_s = entry.get("end_seconds")
                    note = str(entry["note"]).strip()
                    cat = str(entry.get("category", "GENERAL")).upper()
                    if cat not in REVISION_COLOR_INDEX:
                        cat = _classify_note(note)
                    llm_items.append(
                        RevisionItem(
                            session_label=session_label,
                            timestamp_str=format_seconds_to_minsec(sec),
                            seconds=sec,
                            end_timestamp_str=format_seconds_to_minsec(float(end_s)) if end_s is not None else None,
                            note=note,
                            category=cat,  # type: ignore[arg-type]
                            color_index=REVISION_COLOR_INDEX.get(cat, 11),
                            parser_tier="local_llm",
                        )
                    )
                except Exception:
                    continue
            if llm_items:
                llm_items.sort(key=lambda x: x.seconds)
                return llm_items

    # 2. CSV detection (e.g., Frame.io / Google Sheets export)
    if "," in text.splitlines()[0] and any(
        k in text.splitlines()[0].lower() for k in ("timecode", "time", "comment", "note", "revisi")
    ):
        csv_items = _parse_csv_notes(text, session_label)
        if csv_items:
            csv_items.sort(key=lambda x: x.seconds)
            return csv_items

    # 3. Deterministic regex parser across lines AND inline comma-separated WhatsApp messages
    items: list[RevisionItem] = []
    # Split lines first; within a single line allow multiple timestamps like "0:42 vokal kecil, 1:15 snare punch"
    for raw_line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]+|\d+[.)](?!\d))\s*", "", raw_line).strip()
        if not line:
            continue

        # Convert spoken Indonesian "menit satu dua puluh" into 1:20
        def _repl_spoken(match: re.Match[str]) -> str:
            m_raw = match.group(1).lower().strip()
            s_raw = re.sub(r"\s+", " ", match.group(2).lower().strip())
            m_val = WORD_NUM.get(m_raw, int(m_raw) if m_raw.isdigit() else 0)
            s_val = WORD_NUM.get(s_raw, int(s_raw) if s_raw.isdigit() else 0)
            return f"{m_val}:{s_val:02d}"

        line = SPOKEN_MIN_RE.sub(_repl_spoken, line)
        matches = list(TIME_RANGE_RE.finditer(line))
        if not matches:
            continue

        for idx, m in enumerate(matches):
            start_token = m.group("start")
            end_token = m.group("end")
            # Avoid matching plain decimal numbers like "2.5 dB" unless preceded/followed by time context
            if "." in start_token and len(start_token.split(".")[-1]) != 2:
                continue
            sec = _parse_tc_token(start_token)
            end_sec = _parse_tc_token(end_token) if end_token else None

            seg_start = m.end()
            seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
            note = line[seg_start:seg_end].strip(" ,;:-–—•\t")
            if not note:
                # Try text immediately before the timestamp (e.g., "vokal tenggelam di 0:42")
                prev_end = matches[idx - 1].end() if idx > 0 else 0
                note = line[prev_end : m.start()].strip(" ,;:-–—•\t")
            note = re.sub(r"^(?:di|pada|sekitar|masuk|sama|terus)\s+", "", note, flags=re.I).strip()
            note = re.sub(r"\s+(?:sama|terus|lalu|dan|di|pada|sekitar)$", "", note, flags=re.I).strip()
            if not note:
                continue

            cat = _classify_note(note)
            items.append(
                RevisionItem(
                    session_label=session_label,
                    timestamp_str=format_seconds_to_minsec(sec),
                    seconds=sec,
                    end_timestamp_str=format_seconds_to_minsec(end_sec) if end_sec is not None else None,
                    note=note[0].upper() + note[1:],
                    category=cat,  # type: ignore[arg-type]
                    color_index=REVISION_COLOR_INDEX.get(cat, 11),
                    parser_tier="regex",
                )
            )

    items.sort(key=lambda x: x.seconds)
    return items


def generate_client_reply(
    items: list[RevisionItem],
    *,
    mix_version: str = "v2",
    language: Literal["id", "en"] = "id",
    use_llm: bool = False,
) -> str:
    done_items = [i for i in items if i.done]
    pending_items = [i for i in items if not i.done]

    if use_llm and items:
        bullet_txt = "\n".join(
            f"- [{ 'DONE' if i.done else 'PENDING' }] {i.timestamp_str}: {i.note}" for i in items
        )
        lang_hint = "Bahasa Indonesia santai profesional" if language == "id" else "concise professional English"
        llm_reply = ollama_client.generate_text(
            f"Write a short studio client reply in {lang_hint} delivering Mix {mix_version}. "
            f"List completed items clearly and mention any pending items:\n{bullet_txt}"
        )
        if llm_reply:
            return llm_reply

    if language == "id":
        lines = [f"Halo, ini update Mix {mix_version} ya. Berikut catatan revisi yang sudah dikerjakan:"]
        for i in done_items:
            lines.append(f"✅ {i.timestamp_str} — {i.note} (done)")
        if pending_items:
            lines.append("")
            lines.append("Masih dalam pengecekan:")
            for i in pending_items:
                lines.append(f"⏳ {i.timestamp_str} — {i.note}")
        lines.append("")
        lines.append("Silakan dicek dulu, kabari kalau sudah oke atau masih ada penyesuaian.")
        return "\n".join(lines)

    lines = [f"Hi! Here is Mix {mix_version}. Summary of completed revisions:"]
    for i in done_items:
        lines.append(f"✅ {i.timestamp_str} — {i.note} (done)")
    if pending_items:
        lines.append("")
        lines.append("Still pending:")
        for i in pending_items:
            lines.append(f"⏳ {i.timestamp_str} — {i.note}")
    lines.append("")
    lines.append("Please give it a listen and let me know if anything else needs tweaking.")
    return "\n".join(lines)
