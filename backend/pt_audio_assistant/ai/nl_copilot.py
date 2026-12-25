from __future__ import annotations

import re
import uuid
from typing import Any

from pt_audio_assistant.ai import ollama_client
from pt_audio_assistant.models import (
    CopilotExecutionResult,
    CopilotPlan,
    MemoryLocationInfo,
    PlannedAction,
    TrackInfo,
)
from pt_audio_assistant.ptsl.adapter import PTSLAdapter, format_seconds_to_minsec

# In-memory plan cache for mandatory Dry-Run -> Execute confirmation flow
_PLAN_CACHE: dict[str, CopilotPlan] = {}

GROUP_TOKENS: dict[str, list[str]] = {
    "vocal": ["vx_", "vox", "vocal", "vokal", "bgv", "adlib"],
    "vokal": ["vx_", "vox", "vocal", "vokal", "bgv", "adlib"],
    "bgv": ["bgv", "backing", "harm", "adlib"],
    "backing": ["bgv", "backing", "harm", "adlib"],
    "lead": ["vx_lead", "lead_vox", "lead"],
    "drum": ["dr_", "kick", "snare", "hat", "oh", "room", "perc", "kendang"],
    "drums": ["dr_", "kick", "snare", "hat", "oh", "room", "perc", "kendang"],
    "bass": ["bs_", "bass", "808", "sub"],
    "guitar": ["gt_", "gtr", "guitar", "gitar"],
    "gitar": ["gt_", "gtr", "guitar", "gitar"],
    "keys": ["ky_", "key", "piano", "rhodes", "synth", "pad"],
    "synth": ["ky_", "synth", "pad", "arp"],
    "fx": ["fx_", "sfx", "riser", "sweep"],
    "empty": [],
    "kosong": [],
}


def _match_tracks(tracks: list[TrackInfo], target_phrase: str) -> list[str]:
    low = target_phrase.lower()
    if "kosong" in low or "empty" in low:
        return [t.name for t in tracks if t.track_type == "AudioTrack" and not t.contains_clips]

    matched: list[str] = []
    for t in tracks:
        tl = t.name.lower()
        if tl in low:
            matched.append(t.name)
            continue
        for key, patterns in GROUP_TOKENS.items():
            if key in low and patterns and any(p in tl for p in patterns):
                if t.name not in matched:
                    matched.append(t.name)
    return matched


def _find_marker(markers: list[MemoryLocationInfo], query: str) -> MemoryLocationInfo | None:
    ql = query.lower().strip()
    for m in markers:
        if m.name.lower() == ql:
            return m
    for m in markers:
        if ql in m.name.lower():
            return m
    return None


def plan_command(
    prompt: str,
    adapter: PTSLAdapter,
    *,
    use_llm: bool = False,
) -> CopilotPlan:
    """
    Parse an Indonesian or English studio command into a Dry-Run ActionPlan
    WITHOUT mutating Pro Tools until execute_plan() is confirmed.
    """
    raw = (prompt or "").strip()
    low = raw.lower()
    tracks = adapter.get_track_list()
    markers = adapter.get_memory_locations()
    actions: list[PlannedAction] = []
    warnings: list[str] = []
    tier = "rule"

    # Play / Stop
    if re.search(r"^\s*(play|stop|pause|putar|berhenti)\s*$", low):
        actions.append(PlannedAction(action_type="toggle_play", description="Toggle Pro Tools transport Play/Stop"))

    # Undo / Redo
    elif re.search(r"\b(undo|batal)\b", low):
        actions.append(PlannedAction(action_type="undo", description="Undo last Pro Tools operation", params={"depth": 1}))
    elif re.search(r"\bredo\b", low):
        actions.append(PlannedAction(action_type="redo", description="Redo last undone operation", params={"depth": 1}))

    # Hide & Inactive empty tracks
    elif ("hide" in low or "sembunyikan" in low or "inactive" in low or "nonaktif" in low) and (
        "empty" in low or "kosong" in low
    ):
        empty = [t.name for t in tracks if t.track_type == "AudioTrack" and not t.contains_clips]
        if empty:
            actions.append(
                PlannedAction(
                    action_type="hide_inactive",
                    description=f"Hide & make inactive {len(empty)} empty track(s): {', '.join(empty)}",
                    params={"track_names": empty, "hide": True, "inactive": True},
                )
            )
        else:
            warnings.append("No empty audio tracks found in the current session.")

    # Mute / Unmute
    elif re.search(r"\b(unmute|buka\s+mute)\b", low):
        names = _match_tracks(tracks, low)
        if names:
            actions.append(
                PlannedAction(
                    action_type="set_mute",
                    description=f"Unmute {len(names)} track(s): {', '.join(names)}",
                    params={"track_names": names, "muted": False},
                )
            )
    elif re.search(r"\bmute\b", low):
        names = _match_tracks(tracks, low)
        if names:
            actions.append(
                PlannedAction(
                    action_type="set_mute",
                    description=f"Mute {len(names)} track(s): {', '.join(names)}",
                    params={"track_names": names, "muted": True},
                )
            )

    # Solo / Unsolo
    elif re.search(r"\bunsolo\b", low):
        names = _match_tracks(tracks, low) or [t.name for t in tracks if t.is_soloed]
        if names:
            actions.append(
                PlannedAction(
                    action_type="set_solo",
                    description=f"Unsolo {len(names)} track(s): {', '.join(names)}",
                    params={"track_names": names, "soloed": False},
                )
            )
    elif re.search(r"\bsolo\b", low):
        names = _match_tracks(tracks, low)
        if names:
            actions.append(
                PlannedAction(
                    action_type="set_solo",
                    description=f"Solo {len(names)} track(s): {', '.join(names)}",
                    params={"track_names": names, "soloed": True},
                )
            )

    # Set loop / timeline selection on marker section (e.g., "loop chorus 1")
    loop_match = re.search(r"\b(?:loop|seleksi|select)\s+(?:di\s+|at\s+|section\s+)?(.+)$", low)
    if loop_match and not actions:
        target = loop_match.group(1).strip()
        m = _find_marker(markers, target)
        if m:
            actions.append(
                PlannedAction(
                    action_type="set_selection",
                    description=f"Set timeline selection to marker '{m.name}' ({m.start_time} – {m.end_time or m.start_time})",
                    params={"in_time": m.start_time, "out_time": m.end_time or m.start_time},
                )
            )

    # Create marker (e.g., "marker 1:20 Cek snare")
    mk_match = re.search(r"\b(?:marker|tandai)\s+(?:di\s+|at\s+)?(\d{1,2}:\d{2}(?:\.\d+)?)\s*(.*)$", raw, re.I)
    if mk_match and not actions:
        tc_raw = mk_match.group(1)
        sec_parts = tc_raw.split(":")
        sec = int(sec_parts[0]) * 60 + float(sec_parts[1])
        lbl = mk_match.group(2).strip() or "Note"
        actions.append(
            PlannedAction(
                action_type="create_marker",
                description=f"Create marker '{lbl}' at {format_seconds_to_minsec(sec)}",
                params={"name": lbl, "start_time": format_seconds_to_minsec(sec), "color_index": 5},
            )
        )

    # Locate / Jump to marker
    jump_match = re.search(r"\b(?:jump|lompat|goto|go to|ke|locate)\s+(?:ke\s+|to\s+|marker\s+)?(.+)$", low)
    if jump_match and not actions:
        m = _find_marker(markers, jump_match.group(1))
        if m:
            actions.append(
                PlannedAction(
                    action_type="select_marker",
                    description=f"Jump playhead to marker #{m.number} '{m.name}' ({m.start_time})",
                    params={"number": m.number},
                )
            )

    # Optional Ollama LLM fallback when deterministic parser found nothing
    if not actions and use_llm:
        track_names = [t.name for t in tracks]
        marker_names = [f"#{m.number}:{m.name}@{m.start_time}" for m in markers]
        llm_plan = ollama_client.generate_json(
            f"Convert this Pro Tools command into JSON actions. "
            f"Available tracks: {track_names}. Markers: {marker_names}. "
            'Return {"summary":"...","actions":[{"action_type":"set_mute|set_solo|hide_inactive|select_marker|set_selection|create_marker|toggle_play|undo|redo","description":"...","params":{}}]}. '
            f"Command: {raw}"
        )
        if llm_plan and isinstance(llm_plan.get("actions"), list):
            for a in llm_plan["actions"]:
                actions.append(
                    PlannedAction(
                        action_type=str(a.get("action_type", "")),
                        description=str(a.get("description", "")),
                        params=dict(a.get("params") or {}),
                    )
                )
            tier = "local_llm"

    if not actions and not warnings:
        warnings.append(
            "Could not match command automatically. Try e.g.: "
            "'Solo drums and bass', 'Hide and inactive empty tracks', 'Mute bgv', 'Loop Chorus 1', or 'Marker 1:20 Cek vokal'."
        )

    summary = (
        f"Dry-run ready: {len(actions)} action(s) planned via {tier}."
        if actions
        else "No executable Pro Tools actions matched."
    )
    plan = CopilotPlan(
        plan_id=str(uuid.uuid4())[:8],
        prompt=raw,
        planner_tier=tier,  # type: ignore[arg-type]
        summary=summary,
        actions=actions,
        warnings=warnings,
        reversible=True,
    )
    _PLAN_CACHE[plan.plan_id] = plan
    return plan


def execute_plan(plan_id: str, adapter: PTSLAdapter) -> CopilotExecutionResult:
    plan = _PLAN_CACHE.get(plan_id)
    if not plan:
        return CopilotExecutionResult(
            plan_id=plan_id,
            executed=0,
            failed=1,
            logs=[f"Plan '{plan_id}' not found or expired."],
            undo_available=False,
        )

    logs: list[str] = []
    executed = 0
    failed = 0

    for action in plan.actions:
        p: dict[str, Any] = action.params
        try:
            t = action.action_type
            if t == "set_mute":
                adapter.set_track_mute(list(p["track_names"]), bool(p["muted"]))
            elif t == "set_solo":
                adapter.set_track_solo(list(p["track_names"]), bool(p["soloed"]))
            elif t == "hide_inactive":
                names = list(p["track_names"])
                if p.get("hide", True):
                    adapter.set_track_hidden(names, True)
                if p.get("inactive", True):
                    adapter.set_track_inactive(names, True)
            elif t == "select_marker":
                adapter.select_memory_location(int(p["number"]))
            elif t == "set_selection":
                adapter.set_timeline_selection(str(p["in_time"]), str(p.get("out_time") or p["in_time"]))
            elif t == "create_marker":
                adapter.create_memory_location(
                    str(p["name"]),
                    str(p["start_time"]),
                    color_index=p.get("color_index"),
                )
            elif t == "toggle_play":
                adapter.toggle_play()
            elif t == "undo":
                adapter.undo(int(p.get("depth", 1)))
            elif t == "redo":
                adapter.redo(int(p.get("depth", 1)))
            else:
                raise ValueError(f"Unsupported action_type: {t}")
            executed += 1
            logs.append(f"OK: {action.description}")
        except Exception as exc:
            failed += 1
            logs.append(f"ERR: {action.description} — {exc}")

    return CopilotExecutionResult(
        plan_id=plan_id,
        executed=executed,
        failed=failed,
        logs=logs,
        undo_available=executed > 0,
    )
