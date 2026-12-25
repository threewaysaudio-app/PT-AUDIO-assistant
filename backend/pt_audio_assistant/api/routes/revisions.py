from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pt_audio_assistant.ai.revision_parser import generate_client_reply, parse_revision_notes
from pt_audio_assistant.models import RevisionItem, RevisionParseRequest, RevisionReplyRequest
from pt_audio_assistant.ptsl.factory import ptsl_manager
from pt_audio_assistant.services.revision_service import (
    apply_solo_preset,
    capture_mix_snapshot,
    jump_to_revision,
    push_revisions_as_markers,
    reset_mix_mutes_solos,
)
from pt_audio_assistant.services.session_store import compute_snapshot_diff

router = APIRouter(prefix="/api/revisions", tags=["revisions"])


def _get_store():
    from pt_audio_assistant.api.app import get_store

    return get_store()


class RevisionUpdateRequest(BaseModel):
    done: Optional[bool] = None
    note: Optional[str] = None


class JumpRequest(BaseModel):
    auto_play: bool = False


class SnapshotCreateRequest(BaseModel):
    label: str = "Mix Snapshot"
    version_tag: str = "v1"
    notes: str = ""
    save_copy_dir: Optional[str] = None


class PushMarkersRequest(BaseModel):
    session_label: Optional[str] = None
    ids: Optional[list[int]] = None


@router.get("")
def list_revisions(session_label: Optional[str] = None):
    return {"items": [r.model_dump() for r in _get_store().list_revisions(session_label)]}


@router.post("/parse")
def parse_revisions(req: RevisionParseRequest):
    items = parse_revision_notes(
        req.raw_text,
        session_label=req.session_label,
        use_llm=req.use_llm,
    )
    if req.save_to_db and items:
        items = _get_store().add_revisions(items)
    return {"items": [i.model_dump() for i in items], "count": len(items)}


@router.patch("/{rev_id}", response_model=RevisionItem)
def update_revision(rev_id: int, req: RevisionUpdateRequest) -> RevisionItem:
    item = _get_store().update_revision(rev_id, done=req.done, note=req.note)
    if not item:
        raise HTTPException(status_code=404, detail="Revision item not found")
    return item


@router.delete("/{rev_id}")
def delete_revision(rev_id: int):
    if not _get_store().delete_revision(rev_id):
        raise HTTPException(status_code=404, detail="Revision item not found")
    return {"ok": True}


@router.delete("")
def clear_revisions(session_label: Optional[str] = None):
    count = _get_store().clear_revisions(session_label)
    return {"ok": True, "deleted": count}


@router.post("/push-markers")
def push_markers(req: PushMarkersRequest):
    store = _get_store()
    all_items = store.list_revisions(req.session_label)
    if req.ids:
        id_set = set(req.ids)
        targets = [i for i in all_items if i.id in id_set]
    else:
        targets = all_items
    if not targets:
        return {"ok": True, "items": [], "count": 0}
    updated = push_revisions_as_markers(ptsl_manager.get_adapter(), store, targets)
    return {"ok": True, "items": [u.model_dump() for u in updated], "count": len(updated)}


@router.post("/{rev_id}/jump")
def jump_revision(rev_id: int, req: JumpRequest = JumpRequest()):
    item = _get_store().get_revision(rev_id)
    if not item:
        raise HTTPException(status_code=404, detail="Revision item not found")
    try:
        return jump_to_revision(ptsl_manager.get_adapter(), item, auto_play=req.auto_play)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/reply")
def build_reply(req: RevisionReplyRequest):
    items = _get_store().list_revisions(req.session_label)
    text = generate_client_reply(
        items,
        mix_version=req.mix_version,
        language=req.language,
        use_llm=req.use_llm,
    )
    return {"reply": text, "done_count": sum(1 for i in items if i.done), "total": len(items)}


@router.get("/presets/solo")
def list_solo_presets():
    return {"presets": [p.model_dump() for p in _get_store().get_solo_presets()]}


@router.post("/presets/solo/{preset_id}/apply")
def run_solo_preset(preset_id: str):
    presets = {p.id: p for p in _get_store().get_solo_presets()}
    preset = presets.get(preset_id)
    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")
    try:
        return apply_solo_preset(ptsl_manager.get_adapter(), preset)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/presets/reset")
def reset_mutes_solos():
    try:
        return reset_mix_mutes_solos(ptsl_manager.get_adapter())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/snapshots")
def list_snapshots():
    return {"snapshots": [s.model_dump() for s in _get_store().list_snapshots()]}


@router.post("/snapshots")
def create_snapshot(req: SnapshotCreateRequest):
    try:
        snap = capture_mix_snapshot(
            ptsl_manager.get_adapter(),
            _get_store(),
            label=req.label,
            version_tag=req.version_tag,
            notes=req.notes,
            save_copy_dir=req.save_copy_dir,
        )
        return snap.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/snapshots/diff")
def diff_snapshots(from_id: int, to_id: int):
    store = _get_store()
    snap_a = store.get_snapshot(from_id)
    snap_b = store.get_snapshot(to_id)
    if not snap_a or not snap_b:
        raise HTTPException(status_code=404, detail="One or both snapshots were not found")
    return compute_snapshot_diff(snap_a, snap_b).model_dump()
