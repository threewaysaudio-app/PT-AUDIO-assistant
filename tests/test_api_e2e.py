from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from pt_audio_assistant.api.app import create_app


def test_api_end_to_end_workflows(tmp_path: Path, mock_ptsl):
    app = create_app(db_path=tmp_path / "api_test.db")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    status = client.get("/api/connection/status").json()
    assert status["active_backend"] == "mock"
    assert status["connected"] is True

    probe = client.post("/api/connection/probe").json()
    assert probe["failed"] == 0

    # Generate demo pack & audit
    demo = client.post("/api/ingest/demo-pack").json()
    audit = client.post("/api/ingest/audit", json={"folder_path": demo["folder_path"]}).json()
    assert audit["dual_mono_count"] >= 1
    assert audit["clipping_count"] >= 1

    # Structure
    struct = client.post(
        "/api/ingest/structure",
        json={"audio_path": demo["files"]["Rough_Mix.wav"]},
    ).json()
    assert len(struct["sections"]) >= 3

    # De-Tox
    detox = client.get("/api/ingest/detox").json()
    assert any(c["track_name"] == "Audio_14" for c in detox["candidates"])

    # Revision parse -> push markers -> reply
    parsed = client.post(
        "/api/revisions/parse",
        json={"raw_text": "0:02 vokal tenggelam\n0:05 snare klik", "session_label": "API v1"},
    ).json()
    assert parsed["count"] == 2
    pushed = client.post("/api/revisions/push-markers", json={"session_label": "API v1"}).json()
    assert pushed["count"] == 2
    reply = client.post("/api/revisions/reply", json={"session_label": "API v1", "language": "id"}).json()
    assert "Mix v2" in reply["reply"]

    # Deliverables matrix run + QC report download
    presets = client.get("/api/deliverables/presets").json()["deliverables"]
    selected = [p for p in presets if p["id"] in ("full_mix", "instrumental", "stem_drums")]
    run_res = client.post(
        "/api/deliverables/run",
        json={
            "artist": "TestArtist",
            "song_title": "TestSong",
            "version_tag": "v1",
            "output_dir": str(tmp_path / "out_deliv"),
            "source_stems_dir": demo["folder_path"],
            "generate_mp3_preview": False,
            "run_null_test": True,
            "deliverables": selected,
        },
    ).json()
    assert len(run_res["exported_files"]) == 3
    assert run_res["null_test"] is not None
    report_resp = client.get("/api/deliverables/report", params={"path": run_res["html_report_path"]})
    assert report_resp.status_code == 200
    assert "QC Report" in report_resp.text
    assert "Automated Stems Null Test" in report_resp.text

    unregistered = tmp_path / "secret.html"
    unregistered.write_text("<html><body>private</body></html>", encoding="utf-8")
    denied_resp = client.get("/api/deliverables/report", params={"path": str(unregistered)})
    assert denied_resp.status_code in (403, 404)

    # Local AI status & Copilot
    ai_stat = client.get("/api/ai/status").json()
    assert len(ai_stat["engines"]) >= 4
    plan = client.post("/api/ai/copilot/plan", json={"prompt": "Solo drums and bass"}).json()
    assert len(plan["actions"]) == 1
    exec_res = client.post("/api/ai/copilot/execute", json={"plan_id": plan["plan_id"]}).json()
    assert exec_res["executed"] == 1
