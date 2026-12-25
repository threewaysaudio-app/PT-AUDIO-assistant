from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pt_audio_assistant.config import settings
from pt_audio_assistant.dsp.ingest_audit import audit_folder, prepare_stems
from pt_audio_assistant.dsp.structure import detect_song_sections
from pt_audio_assistant.dsp.wav_io import generate_demo_multitrack_pack
from pt_audio_assistant.models import (
    DetoxApplyRequest,
    IngestAuditRequest,
    IngestAuditResponse,
    PrepareStemsRequest,
    PushToPTRequest,
    SongSection,
    StructureResponse,
)
from pt_audio_assistant.ptsl.factory import ptsl_manager
from pt_audio_assistant.services.prep_service import (
    apply_ptx_detox,
    inspect_ptx_detox,
    push_prepped_stems_to_pt,
    push_section_markers,
)

router = APIRouter(prefix="/api/ingest", tags=["ingest"])


def _get_store():
    from pt_audio_assistant.api.app import get_store

    return get_store()


class StructureRequest(BaseModel):
    audio_path: str
    bpm_hint: float | None = None


class PushSectionsRequest(BaseModel):
    sections: list[SongSection]


@router.post("/demo-pack")
def create_demo_pack():
    settings.ensure_dirs()
    out_dir = settings.data_dir / "demo_multitracks"
    files = generate_demo_multitrack_pack(out_dir)
    return {"folder_path": str(out_dir), "files": files, "count": len(files)}


@router.post("/audit", response_model=IngestAuditResponse)
def run_audit(req: IngestAuditRequest) -> IngestAuditResponse:
    try:
        custom_rules = _get_store().list_alias_rules()
        return audit_folder(
            req.folder_path,
            target_rms_dbfs=req.target_rms_dbfs,
            target_peak_dbfs=req.target_peak_dbfs,
            custom_rules=custom_rules,
            use_audio_ml=req.use_audio_ml,
            use_llm=req.use_llm,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/prepare")
def run_prepare(req: PrepareStemsRequest):
    try:
        settings.ensure_dirs()
        results = prepare_stems(req, default_output_dir=settings.data_dir / "prepped_stems")
        return {"stems": [r.model_dump() for r in results], "output_dir": str(req.output_dir or settings.data_dir / "prepped_stems")}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/push-to-pt")
def push_to_pt(req: PushToPTRequest):
    try:
        return push_prepped_stems_to_pt(ptsl_manager.get_adapter(), req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/detox")
def get_detox_candidates():
    try:
        cands = inspect_ptx_detox(ptsl_manager.get_adapter())
        return {"candidates": [c.model_dump() for c in cands]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/detox/apply")
def run_detox_apply(req: DetoxApplyRequest):
    try:
        return apply_ptx_detox(
            ptsl_manager.get_adapter(),
            req.track_names,
            hide=req.hide,
            make_inactive=req.make_inactive,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/structure", response_model=StructureResponse)
def analyze_structure(req: StructureRequest) -> StructureResponse:
    try:
        return detect_song_sections(req.audio_path, bpm_hint=req.bpm_hint)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/structure/push")
def push_structure(req: PushSectionsRequest):
    try:
        created = push_section_markers(ptsl_manager.get_adapter(), req.sections)
        return {"ok": True, "markers": created}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
