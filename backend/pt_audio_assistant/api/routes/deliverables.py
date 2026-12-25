from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pt_audio_assistant.config import settings
from pt_audio_assistant.dsp.deliverables_qc import (
    analyze_qc_file,
    is_registered_report,
    run_stems_null_test,
)
from pt_audio_assistant.models import (
    DeliverablesRunRequest,
    DeliverablesRunResponse,
    DeliverableSpec,
    NullTestResult,
)
from pt_audio_assistant.ptsl.factory import ptsl_manager
from pt_audio_assistant.services.delivery_service import run_deliverables_batch

router = APIRouter(prefix="/api/deliverables", tags=["deliverables"])


def _get_store():
    from pt_audio_assistant.api.app import get_store

    return get_store()


class NullTestRequest(BaseModel):
    full_mix_path: str
    stem_paths: list[str]


class QCFileRequest(BaseModel):
    file_path: str
    label: str = ""
    generate_mp3: bool = False


@router.get("/presets")
def get_presets():
    return {"deliverables": [d.model_dump() for d in _get_store().get_deliverable_presets()]}


@router.put("/presets")
def save_presets(presets: list[DeliverableSpec]):
    _get_store().save_deliverable_presets(presets)
    return {"ok": True, "count": len(presets)}


@router.post("/run", response_model=DeliverablesRunResponse)
def run_batch(req: DeliverablesRunRequest) -> DeliverablesRunResponse:
    try:
        settings.ensure_dirs()
        return run_deliverables_batch(
            ptsl_manager.get_adapter(),
            req,
            default_output_dir=settings.data_dir / "deliverables",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/null-test", response_model=NullTestResult)
def run_null_test(req: NullTestRequest) -> NullTestResult:
    try:
        return run_stems_null_test(req.full_mix_path, req.stem_paths)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/qc-file")
def qc_single_file(req: QCFileRequest):
    try:
        return analyze_qc_file(req.file_path, label=req.label, generate_mp3=req.generate_mp3).model_dump()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/report")
def download_report(path: str):
    p = Path(path).resolve()
    data_root = settings.data_dir.resolve()
    in_data_dir = p.is_relative_to(data_root)
    if p.suffix.lower() != ".html" or not (in_data_dir or is_registered_report(p)):
        raise HTTPException(status_code=403, detail="Access denied: report path is not allowed")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="HTML QC report not found")
    return FileResponse(str(p), media_type="text/html", filename=p.name)
