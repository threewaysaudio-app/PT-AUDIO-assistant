from __future__ import annotations

import json

from pt_audio_assistant.ai.nl_copilot import execute_plan, plan_command
from pt_audio_assistant.ptsl import live_adapter as live_mod
from pt_audio_assistant.ptsl.live_adapter import (
    LivePTSLAdapter,
    _detect_timeline_location_type,
    _proto_to_dict,
    _resolve_export_mix_source,
)
from pt_audio_assistant.services.revision_service import capture_mix_snapshot
from pt_audio_assistant.services.session_store import StudioStore, compute_snapshot_diff


def test_live_adapter_graceful_offline_probe():
    # No Pro Tools running in cloud Linux VM -> probe must return structured FAIL report without crashing
    live = LivePTSLAdapter(host="127.0.0.1", port=39999)
    report = live.probe()
    assert report.backend == "live"
    assert report.failed == len(report.checks)
    assert all(c.diagnosis for c in report.checks)


def test_copilot_dry_run_and_execute(mock_ptsl):
    plan = plan_command("Hide and inactive empty tracks", mock_ptsl)
    assert len(plan.actions) == 1
    assert plan.actions[0].action_type == "hide_inactive"
    # Dry-run MUST NOT mutate Pro Tools before execute
    before = {t.name: t for t in mock_ptsl.get_track_list()}
    assert before["Audio_14"].is_hidden is False

    res = execute_plan(plan.plan_id, mock_ptsl)
    assert res.executed == 1 and res.failed == 0
    after = {t.name: t for t in mock_ptsl.get_track_list()}
    assert after["Audio_14"].is_hidden is True
    assert after["Audio_14"].is_inactive is True

    # Undo restores state
    mock_ptsl.undo(1)
    mock_ptsl.undo(1)
    restored = {t.name: t for t in mock_ptsl.get_track_list()}
    assert restored["Audio_14"].is_hidden is False


def test_snapshot_diff_tracks_and_markers(mock_ptsl, tmp_path):
    store = StudioStore(tmp_path / "snap.db")
    snap_a = capture_mix_snapshot(mock_ptsl, store, label="Song", version_tag="v1")
    mock_ptsl.set_track_mute(["VX_BGV_L"], True)
    mock_ptsl.create_memory_location("Fix snare", "0:05.000", number=99, color_index=1)
    snap_b = capture_mix_snapshot(mock_ptsl, store, label="Song", version_tag="v2")

    diff = compute_snapshot_diff(snap_a, snap_b)
    assert any(c["track"] == "VX_BGV_L" for c in diff.track_state_changes)
    assert any(m["number"] == 99 for m in diff.added_markers)


def test_detect_timeline_location_type():
    from ptsl import PTSL_pb2

    assert _detect_timeline_location_type("0", PTSL_pb2) == PTSL_pb2.TLType_Samples
    assert _detect_timeline_location_type("192000", PTSL_pb2) == PTSL_pb2.TLType_Samples
    assert _detect_timeline_location_type("00:00:01:00", PTSL_pb2) == PTSL_pb2.TLType_TimeCode
    assert _detect_timeline_location_type("00:00:01:00.00", PTSL_pb2) == PTSL_pb2.TLType_TimeCode
    assert _detect_timeline_location_type("1|1|000", PTSL_pb2) == PTSL_pb2.TLType_BarsBeats
    assert _detect_timeline_location_type("0:04.000", PTSL_pb2) == PTSL_pb2.TLType_MinSecs


def test_proto_to_dict_serializable():
    from ptsl import PTSL_pb2

    resp = PTSL_pb2.UndoResponseBody(
        operations=[
            PTSL_pb2.UndoHistoryOperation(
                time="2026-12-26T00:36:47+0700",
                operation="Edit Memory Location",
            )
        ]
    )
    converted = _proto_to_dict(resp)
    assert isinstance(converted, dict)
    assert json.loads(json.dumps(converted))["operations"][0]["operation"] == "Edit Memory Location"
    assert _proto_to_dict({"a": 1}) == {"a": 1}
    assert _proto_to_dict(None) == {}


def test_resolve_export_mix_source_prefers_valid_source(monkeypatch):
    from ptsl import PTSL_pb2

    class _FakeEngine:
        def __init__(self, monitor_path: str):
            self._monitor_path = monitor_path

        def get_monitor_output_path(self) -> str:
            return self._monitor_path

    def _query_both(_engine, source_type: int) -> list[str]:
        if source_type == PTSL_pb2.EMSType_PhysicalOut:
            return ["FIREFACE OUT"]
        if source_type == PTSL_pb2.EMSType_Output:
            return ["OUT"]
        return []

    monkeypatch.setattr(live_mod, "_query_export_mix_sources", _query_both)

    # Logical Output preferred over multi-channel PhysicalOut
    src1 = _resolve_export_mix_source(_FakeEngine("FIREFACE OUT"), PTSL_pb2)
    assert src1.source_type == PTSL_pb2.EMSType_Output
    assert src1.name == "OUT"

    # Matching monitor output name inside Output list wins over outputs[0]
    def _query_multi_out(_engine, source_type: int) -> list[str]:
        if source_type == PTSL_pb2.EMSType_PhysicalOut:
            return ["FIREFACE OUT"]
        if source_type == PTSL_pb2.EMSType_Output:
            return ["Main Out 1-2", "Alt Out"]
        return []

    monkeypatch.setattr(live_mod, "_query_export_mix_sources", _query_multi_out)
    src2 = _resolve_export_mix_source(_FakeEngine("Alt Out"), PTSL_pb2)
    assert src2.source_type == PTSL_pb2.EMSType_Output
    assert src2.name == "Alt Out"

    # Falls back to PhysicalOut when no logical Output exists
    def _query_phys_only(_engine, source_type: int) -> list[str]:
        if source_type == PTSL_pb2.EMSType_PhysicalOut:
            return ["FIREFACE OUT"]
        return []

    monkeypatch.setattr(live_mod, "_query_export_mix_sources", _query_phys_only)
    src3 = _resolve_export_mix_source(_FakeEngine("FIREFACE OUT"), PTSL_pb2)
    assert src3.source_type == PTSL_pb2.EMSType_PhysicalOut
    assert src3.name == "FIREFACE OUT"
