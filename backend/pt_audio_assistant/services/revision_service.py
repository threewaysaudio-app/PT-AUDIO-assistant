from __future__ import annotations

from pathlib import Path
from typing import Optional

from pt_audio_assistant.models import (
    MixSnapshot,
    RevisionItem,
    SoloPreset,
    TrackInfo,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter
from pt_audio_assistant.services.session_store import StudioStore


def push_revisions_as_markers(
    adapter: PTSLAdapter,
    store: StudioStore,
    revisions: list[RevisionItem],
) -> list[RevisionItem]:
    existing_nums = {m.number for m in adapter.get_memory_locations()}
    next_num = max(existing_nums, default=0) + 1
    updated: list[RevisionItem] = []

    for item in revisions:
        tag = f"[REV:{item.category}] {item.note[:38]}"
        loc = adapter.create_memory_location(
            name=tag,
            start_time=item.timestamp_str,
            end_time=item.end_timestamp_str or "",
            number=item.marker_number or next_num,
            comments=item.note,
            color_index=item.color_index,
        )
        if item.marker_number is None:
            next_num = max(next_num + 1, loc.number + 1)
        if item.id is not None:
            saved = store.update_revision(item.id, marker_number=loc.number)
            updated.append(saved or item.model_copy(update={"marker_number": loc.number}))
        else:
            updated.append(item.model_copy(update={"marker_number": loc.number}))
    return updated


def jump_to_revision(
    adapter: PTSLAdapter,
    item: RevisionItem,
    *,
    auto_play: bool = False,
) -> dict:
    if item.marker_number is not None:
        try:
            adapter.select_memory_location(item.marker_number)
        except Exception:
            adapter.set_timeline_selection(item.timestamp_str, item.end_timestamp_str or item.timestamp_str)
    else:
        adapter.set_timeline_selection(item.timestamp_str, item.end_timestamp_str or item.timestamp_str)

    transport = None
    if auto_play:
        transport = adapter.toggle_play()
    return {
        "ok": True,
        "jumped_to": item.timestamp_str,
        "marker_number": item.marker_number,
        "transport_state": transport,
    }


def _match_track_patterns(tracks: list[TrackInfo], patterns: list[str]) -> list[str]:
    low_pats = [p.lower() for p in patterns]
    return [
        t.name
        for t in tracks
        if t.track_type == "AudioTrack" and any(p in t.name.lower() for p in low_pats)
    ]


def apply_solo_preset(adapter: PTSLAdapter, preset: SoloPreset) -> dict:
    tracks = adapter.get_track_list()
    audio_names = [t.name for t in tracks if t.track_type == "AudioTrack"]
    matched = _match_track_patterns(tracks, preset.track_patterns)

    if preset.mode == "ab_reference":
        # Mute all non-reference tracks, unmute & solo matching reference
        non_ref = [n for n in audio_names if n not in matched]
        adapter.set_track_solo(audio_names, False)
        adapter.set_track_mute(non_ref, True)
        if matched:
            adapter.set_track_mute(matched, False)
            adapter.set_track_solo(matched, True)
        return {"ok": True, "preset": preset.label, "matched_tracks": matched}

    if preset.mode == "solo_group":
        adapter.set_track_solo(audio_names, False)
        if matched:
            adapter.set_track_mute(matched, False)
            adapter.set_track_solo(matched, True)
        return {"ok": True, "preset": preset.label, "matched_tracks": matched}

    # mute_group
    adapter.set_track_solo(audio_names, False)
    adapter.set_track_mute(audio_names, False)
    if matched:
        adapter.set_track_mute(matched, True)
    return {"ok": True, "preset": preset.label, "matched_tracks": matched}


def reset_mix_mutes_solos(adapter: PTSLAdapter) -> dict:
    tracks = adapter.get_track_list()
    audio_names = [t.name for t in tracks if t.track_type == "AudioTrack"]
    ref_names = [
        t.name
        for t in tracks
        if t.track_type == "AudioTrack"
        and any(k in t.name.lower() for k in ("rough", "ref_", "reference"))
    ]
    non_ref = [n for n in audio_names if n not in ref_names]
    adapter.set_track_solo(audio_names, False)
    adapter.set_track_mute(non_ref, False)
    if ref_names:
        adapter.set_track_mute(ref_names, True)
    return {"ok": True, "unmuted": len(non_ref), "refs_muted": ref_names}


def capture_mix_snapshot(
    adapter: PTSLAdapter,
    store: StudioStore,
    *,
    label: str,
    version_tag: str,
    notes: str = "",
    save_copy_dir: Optional[str] = None,
) -> MixSnapshot:
    info = adapter.get_session_info()
    ptx_path = info.path
    if save_copy_dir:
        safe_name = f"{label}_{version_tag}".replace(" ", "_")
        adapter.save_session_as(save_copy_dir, safe_name)
        ptx_path = str(Path(save_copy_dir) / f"{safe_name}.ptx")

    snap = MixSnapshot(
        label=label,
        version_tag=version_tag,
        ptx_path=ptx_path,
        notes=notes,
        tracks=adapter.get_track_list(),
        markers=adapter.get_memory_locations(),
    )
    return store.save_snapshot(snap)
