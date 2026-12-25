from __future__ import annotations

from pathlib import Path
from typing import Optional

from pt_audio_assistant.models import (
    DetoxCandidate,
    PreparedStemResult,
    PushToPTRequest,
    SongSection,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter


def push_prepped_stems_to_pt(
    adapter: PTSLAdapter,
    req: PushToPTRequest,
) -> dict:
    logs: list[str] = []
    if req.create_new_session:
        if not req.session_name or not req.session_dir:
            raise ValueError("session_name and session_dir are required when create_new_session is true.")
        adapter.create_session(
            name=req.session_name,
            path=req.session_dir,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
        logs.append(f"Created session '{req.session_name}' ({req.sample_rate} Hz / {req.bit_depth}-bit).")

    active_stems: list[PreparedStemResult] = [s for s in req.stems if not s.skipped and s.output_path]
    if active_stems:
        paths = [s.output_path for s in active_stems]
        adapter.import_audio(paths, timecode="0:00.000")
        logs.append(f"Imported {len(paths)} prepared audio stem(s) into Pro Tools.")

        # Ensure track names match studio target naming cleanly
        existing_names = {t.name for t in adapter.get_track_list()}
        for stem in active_stems:
            raw_stem = Path(stem.output_path).stem
            if raw_stem != stem.target_name and raw_stem in existing_names:
                try:
                    adapter.rename_track(raw_stem, stem.target_name)
                    logs.append(f"Renamed track '{raw_stem}' -> '{stem.target_name}'.")
                except Exception as exc:
                    logs.append(f"Rename skipped for '{raw_stem}': {exc}")

    if req.template_ptx_path:
        adapter.import_session_data(req.template_ptx_path)
        logs.append(f"Imported mix bus/aux template from '{Path(req.template_ptx_path).name}'.")

    return {"ok": True, "imported": len(active_stems), "logs": logs}


def inspect_ptx_detox(adapter: PTSLAdapter) -> list[DetoxCandidate]:
    """Scan open Pro Tools session for empty, muted, or inactive candidate tracks."""
    candidates: list[DetoxCandidate] = []
    for t in adapter.get_track_list():
        if t.track_type not in ("AudioTrack", "Midi", "Instrument"):
            continue
        reasons: list[str] = []
        if not t.contains_clips:
            reasons.append("No clips on timeline")
        if t.is_muted:
            reasons.append("Currently muted")
        if "scratch" in t.name.lower() or "unused" in t.name.lower() or "old" in t.name.lower():
            reasons.append("Scratch/old naming pattern")
        if reasons and not (t.is_hidden and t.is_inactive):
            candidates.append(
                DetoxCandidate(
                    track_name=t.name,
                    track_type=t.track_type,
                    reasons=reasons,
                    selected=("No clips on timeline" in reasons),
                )
            )
    return candidates


def apply_ptx_detox(
    adapter: PTSLAdapter,
    track_names: list[str],
    *,
    hide: bool = True,
    make_inactive: bool = True,
) -> dict:
    if not track_names:
        return {"ok": True, "updated": 0, "logs": ["No tracks selected for De-Tox."]}
    logs: list[str] = []
    if hide:
        adapter.set_track_hidden(track_names, True)
        logs.append(f"Hidden {len(track_names)} track(s): {', '.join(track_names)}")
    if make_inactive:
        adapter.set_track_inactive(track_names, True)
        logs.append(f"Set inactive {len(track_names)} track(s): {', '.join(track_names)}")
    return {"ok": True, "updated": len(track_names), "logs": logs}


def push_section_markers(
    adapter: PTSLAdapter,
    sections: list[SongSection],
) -> list[dict]:
    created = []
    existing_nums = {m.number for m in adapter.get_memory_locations()}
    next_num = max(existing_nums, default=0) + 1
    for s in sections:
        loc = adapter.create_memory_location(
            name=s.label,
            start_time=s.start_tc,
            end_time=s.end_tc,
            number=next_num,
            comments=f"Auto section ({s.start_sec:.1f}s–{s.end_sec:.1f}s)",
            color_index=s.color_index,
        )
        created.append(loc.model_dump())
        next_num += 1
    return created
