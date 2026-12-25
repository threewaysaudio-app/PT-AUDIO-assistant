from __future__ import annotations

import socket

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pt_audio_assistant.models import (
    ConnectionConfigRequest,
    ConnectionStatus,
    CustomAliasRule,
    ProbeReport,
)
from pt_audio_assistant.ptsl.factory import ptsl_manager

router = APIRouter(prefix="/api/connection", tags=["connection"])


def _get_store():
    from pt_audio_assistant.api.app import get_store

    return get_store()


class TransportResponse(BaseModel):
    transport_state: str


@router.get("/status", response_model=ConnectionStatus)
def get_status() -> ConnectionStatus:
    return ptsl_manager.status()


@router.post("/config", response_model=ConnectionStatus)
def update_config(req: ConnectionConfigRequest) -> ConnectionStatus:
    return ptsl_manager.configure(req.mode, req.host, req.port)


@router.post("/probe", response_model=ProbeReport)
def run_probe() -> ProbeReport:
    return ptsl_manager.get_adapter().probe()


@router.get("/tracks")
def list_tracks():
    try:
        return {"tracks": [t.model_dump() for t in ptsl_manager.get_adapter().get_track_list()]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/markers")
def list_markers():
    try:
        return {"markers": [m.model_dump() for m in ptsl_manager.get_adapter().get_memory_locations()]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/transport/play", response_model=TransportResponse)
def toggle_play() -> TransportResponse:
    try:
        return TransportResponse(transport_state=ptsl_manager.get_adapter().toggle_play())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/session/save")
def save_session():
    try:
        ptsl_manager.get_adapter().save_session()
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/session/undo")
def undo_action():
    try:
        return {"ok": True, "result": ptsl_manager.get_adapter().undo(1)}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/session/redo")
def redo_action():
    try:
        return {"ok": True, "result": ptsl_manager.get_adapter().redo(1)}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/network")
def get_network_info():
    from pt_audio_assistant.config import settings

    lan_ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass
    return {
        "local_url": f"http://127.0.0.1:{settings.server_port}",
        "lan_url": f"http://{lan_ip}:{settings.server_port}",
        "lan_ip": lan_ip,
        "port": settings.server_port,
        "demo_dir": str(settings.data_dir / "demo_multitracks"),
    }


@router.get("/aliases")
def list_aliases():
    return {"rules": [r.model_dump() for r in _get_store().list_alias_rules()]}


@router.post("/aliases", response_model=CustomAliasRule)
def upsert_alias(rule: CustomAliasRule) -> CustomAliasRule:
    return _get_store().upsert_alias_rule(rule)


@router.delete("/aliases/{rule_id}")
def delete_alias(rule_id: int):
    ok = _get_store().delete_alias_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alias rule not found")
    return {"ok": True}
