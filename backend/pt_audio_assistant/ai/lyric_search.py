from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

from pt_audio_assistant.ai.manager import ai_manager
from pt_audio_assistant.models import LyricMatch, LyricWord
from pt_audio_assistant.ptsl.adapter import format_seconds_to_minsec

DEFAULT_EXPLICIT_WORDS = {
    # English common radio-edit words
    "fuck", "fucking", "fucked", "shit", "bitch", "asshole", "motherfucker", "dick", "nigga", "damn",
    # Indonesian common explicit/profanity words
    "anjing", "bangsat", "kontol", "memek", "jancok", "bajingan", "tai", "goblok",
}


def _mark_explicit(word: str, extra: set[str]) -> bool:
    clean = re.sub(r"[^a-zA-Z0-9]", "", word).lower()
    return clean in DEFAULT_EXPLICIT_WORDS or clean in extra


def transcribe_with_whisper(
    audio_path: str | Path,
    *,
    model_size: str = "base",
    language: str | None = None,
) -> list[LyricWord]:
    """Lazy-load faster-whisper only when explicitly requested by the user."""
    if importlib.util.find_spec("faster_whisper") is None:
        raise RuntimeError(
            'faster-whisper is not installed. Run `pip install -e ".[ai]"` '
            "or import timed .srt / .lrc lyrics instead."
        )
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    ai_manager.register_loaded("faster_whisper", model)
    try:
        segments, _ = model.transcribe(
            str(audio_path),
            language=language,
            word_timestamps=True,
        )
        words: list[LyricWord] = []
        for seg in segments:
            for w in getattr(seg, "words", []) or []:
                token = str(w.word).strip()
                if not token:
                    continue
                s = float(w.start)
                e = float(w.end)
                words.append(
                    LyricWord(
                        word=token,
                        start_sec=round(s, 3),
                        end_sec=round(e, 3),
                        timestamp=format_seconds_to_minsec(s),
                        is_explicit=_mark_explicit(token, set()),
                    )
                )
        return words
    finally:
        # Automatically unload heavy weights so Pro Tools keeps full RAM
        ai_manager.unload_all()


def parse_timed_lyrics(raw_text: str, extra_explicit: set[str] | None = None) -> list[LyricWord]:
    """Parse LRC, SRT, or JSON word list without needing Whisper installed."""
    extra = {w.lower().strip() for w in (extra_explicit or set())}
    text = (raw_text or "").strip()
    if not text:
        return []

    if text.startswith("[") and text.endswith("]"):
        try:
            data = json.loads(text)
            if isinstance(data, list) and data and isinstance(data[0], dict) and "word" in data[0]:
                out = []
                for entry in data:
                    s = float(entry.get("start_sec", entry.get("start", 0.0)))
                    e = float(entry.get("end_sec", entry.get("end", s + 0.4)))
                    w = str(entry["word"]).strip()
                    out.append(
                        LyricWord(
                            word=w,
                            start_sec=round(s, 3),
                            end_sec=round(e, 3),
                            timestamp=format_seconds_to_minsec(s),
                            is_explicit=_mark_explicit(w, extra),
                        )
                    )
                return out
        except Exception:
            pass

    words: list[LyricWord] = []
    # LRC format: [00:12.50] lyric line
    lrc_re = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]\s*(.+)")
    lrc_matches = list(lrc_re.finditer(text))
    if lrc_matches:
        for i, m in enumerate(lrc_matches):
            mm, ss = int(m.group(1)), int(m.group(2))
            ms_str = m.group(3) or "0"
            frac = float(f"0.{ms_str}")
            start = mm * 60 + ss + frac
            next_start = start + 3.0
            if i + 1 < len(lrc_matches):
                nm, ns = int(lrc_matches[i + 1].group(1)), int(lrc_matches[i + 1].group(2))
                nf = float(f"0.{lrc_matches[i + 1].group(3) or '0'}")
                next_start = max(start + 0.5, nm * 60 + ns + nf)
            tokens = m.group(4).split()
            step = (next_start - start) / max(1, len(tokens))
            for j, tok in enumerate(tokens):
                ws = start + j * step
                we = ws + step
                words.append(
                    LyricWord(
                        word=tok,
                        start_sec=round(ws, 3),
                        end_sec=round(we, 3),
                        timestamp=format_seconds_to_minsec(ws),
                        is_explicit=_mark_explicit(tok, extra),
                    )
                )
        return words

    # SRT format fallback
    srt_re = re.compile(
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*\n([^\n]+)",
        re.M,
    )
    for m in srt_re.finditer(text):
        s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000.0
        e = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8)) / 1000.0
        tokens = m.group(9).split()
        step = max(0.1, (e - s) / max(1, len(tokens)))
        for j, tok in enumerate(tokens):
            ws = s + j * step
            words.append(
                LyricWord(
                    word=tok,
                    start_sec=round(ws, 3),
                    end_sec=round(ws + step, 3),
                    timestamp=format_seconds_to_minsec(ws),
                    is_explicit=_mark_explicit(tok, extra),
                )
            )
    return words


def search_lyrics(words: list[LyricWord], query: str) -> list[LyricMatch]:
    q_tokens = [re.sub(r"[^a-zA-Z0-9]", "", t).lower() for t in query.split() if t.strip()]
    if not q_tokens or not words:
        return []
    clean_words = [re.sub(r"[^a-zA-Z0-9]", "", w.word).lower() for w in words]
    matches: list[LyricMatch] = []
    span = len(q_tokens)
    for i in range(0, len(words) - span + 1):
        if clean_words[i : i + span] == q_tokens:
            lo = max(0, i - 2)
            hi = min(len(words), i + span + 2)
            snippet = " ".join(w.word for w in words[lo:hi])
            matches.append(
                LyricMatch(
                    snippet=snippet,
                    timestamp=words[i].timestamp,
                    start_sec=words[i].start_sec,
                    end_sec=words[i + span - 1].end_sec,
                    is_explicit=any(w.is_explicit for w in words[i : i + span]),
                )
            )
    return matches


def find_explicit_words(words: list[LyricWord]) -> list[LyricMatch]:
    return [
        LyricMatch(
            snippet=f"EXPLICIT: {w.word}",
            timestamp=w.timestamp,
            start_sec=w.start_sec,
            end_sec=w.end_sec,
            is_explicit=True,
        )
        for w in words
        if w.is_explicit
    ]
