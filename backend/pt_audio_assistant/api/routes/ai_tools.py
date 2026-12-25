from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pt_audio_assistant.ai import ollama_client
from pt_audio_assistant.ai.lyric_search import (
    find_explicit_words,
    parse_timed_lyrics,
    search_lyrics,
    transcribe_with_whisper,
)
from pt_audio_assistant.ai.manager import ai_manager
from pt_audio_assistant.ai.nl_copilot import execute_plan, plan_command
from pt_audio_assistant.ai.stem_separator import separate_stems_subprocess
from pt_audio_assistant.config import settings
from pt_audio_assistant.dsp.artifacts import scan_artifacts
from pt_audio_assistant.dsp.masking import compare_mix_vs_reference, detect_frequency_masking
from pt_audio_assistant.models import (
    ArtifactFinding,
    CopilotExecutionResult,
    CopilotPlan,
    LyricMatch,
    LyricWord,
    MaskingResponse,
    ReferenceCompareResponse,
)
from pt_audio_assistant.ptsl.factory import ptsl_manager

router = APIRouter(prefix="/api/ai", tags=["ai"])


class LyricTranscribeRequest(BaseModel):
    audio_path: str
    model_size: str = "base"
    language: str | None = None


class LyricImportRequest(BaseModel):
    raw_text: str
    extra_explicit: list[str] = []


class LyricSearchRequest(BaseModel):
    words: list[LyricWord]
    query: str


class LyricPushMarkersRequest(BaseModel):
    matches: list[LyricMatch]
    prefix: str = "LYRIC"


class ReferenceCompareRequest(BaseModel):
    mix_path: str
    ref_path: str
    use_llm: bool = False


class MaskingRequest(BaseModel):
    stem_a_path: str
    stem_b_path: str
    name_a: str | None = None
    name_b: str | None = None


class ArtifactScanRequest(BaseModel):
    audio_path: str
    track_name: str | None = None


class PushArtifactsRequest(BaseModel):
    track_name: str
    findings: list[ArtifactFinding]


class SeparateRequest(BaseModel):
    audio_path: str
    model_name: str = "htdemucs"
    import_to_pt: bool = False


class CopilotPlanRequest(BaseModel):
    prompt: str
    use_llm: bool = False


class CopilotExecuteRequest(BaseModel):
    plan_id: str


@router.get("/status")
def get_ai_status():
    return {"engines": [e.model_dump() for e in ai_manager.probe_all()]}


@router.post("/unload")
def unload_models():
    released = ai_manager.unload_all()
    return {"ok": True, "released": released}


@router.post("/lyrics/transcribe")
def lyric_transcribe(req: LyricTranscribeRequest):
    try:
        words = transcribe_with_whisper(
            req.audio_path, model_size=req.model_size, language=req.language
        )
        return {"words": [w.model_dump() for w in words], "explicit": [m.model_dump() for m in find_explicit_words(words)]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/lyrics/import")
def lyric_import(req: LyricImportRequest):
    words = parse_timed_lyrics(req.raw_text, extra_explicit=set(req.extra_explicit))
    return {"words": [w.model_dump() for w in words], "explicit": [m.model_dump() for m in find_explicit_words(words)]}


@router.post("/lyrics/search")
def lyric_search_route(req: LyricSearchRequest):
    matches = search_lyrics(req.words, req.query)
    return {"matches": [m.model_dump() for m in matches]}


@router.post("/lyrics/push-markers")
def lyric_push_markers(req: LyricPushMarkersRequest):
    adapter = ptsl_manager.get_adapter()
    existing = {m.number for m in adapter.get_memory_locations()}
    next_num = max(existing, default=0) + 1
    created = []
    for match in req.matches:
        color = 3 if match.is_explicit else 13
        loc = adapter.create_memory_location(
            name=f"[{req.prefix}] {match.snippet[:36]}",
            start_time=match.timestamp,
            number=next_num,
            comments=match.snippet,
            color_index=color,
        )
        created.append(loc.model_dump())
        next_num += 1
    return {"ok": True, "markers": created}


@router.post("/reference-compare", response_model=ReferenceCompareResponse)
def ref_compare(req: ReferenceCompareRequest) -> ReferenceCompareResponse:
    try:
        result = compare_mix_vs_reference(req.mix_path, req.ref_path)
        if req.use_llm:
            summary = ollama_client.generate_text(
                f"Summarize this mixing reference comparison in 3 short bullet points:\n"
                f"LUFS delta: {result.lufs_delta:+.1f}. "
                f"Suggestions: {result.suggestions}"
            )
            result = result.model_copy(update={"llm_summary": summary})
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/masking", response_model=MaskingResponse)
def masking_route(req: MaskingRequest) -> MaskingResponse:
    try:
        return detect_frequency_masking(req.stem_a_path, req.stem_b_path, req.name_a, req.name_b)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/artifacts")
def artifact_scan(req: ArtifactScanRequest):
    try:
        return scan_artifacts(req.audio_path, req.track_name).model_dump()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/artifacts/push-markers")
def push_artifact_markers(req: PushArtifactsRequest):
    adapter = ptsl_manager.get_adapter()
    existing = {m.number for m in adapter.get_memory_locations()}
    next_num = max(existing, default=0) + 1
    created = []
    for f in req.findings:
        loc = adapter.create_memory_location(
            name=f"[FIX:{f.artifact_type}] {req.track_name[:20]}",
            start_time=f.timestamp,
            number=next_num,
            comments=f.description,
            color_index=1 if f.severity == "HIGH" else 5,
        )
        created.append(loc.model_dump())
        next_num += 1
    return {"ok": True, "markers": created}


@router.post("/separate")
def separate_route(req: SeparateRequest):
    settings.ensure_dirs()
    try:
        res = separate_stems_subprocess(
            req.audio_path,
            settings.data_dir / "separated",
            model_name=req.model_name,
        )
        if res.get("ok") and req.import_to_pt and res.get("stems"):
            ptsl_manager.get_adapter().import_audio(res["stems"], timecode="0:00.000")
            res["imported_to_pt"] = True
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/copilot/plan", response_model=CopilotPlan)
def copilot_plan(req: CopilotPlanRequest) -> CopilotPlan:
    return plan_command(req.prompt, ptsl_manager.get_adapter(), use_llm=req.use_llm)


@router.post("/copilot/execute", response_model=CopilotExecutionResult)
def copilot_execute(req: CopilotExecuteRequest) -> CopilotExecutionResult:
    return execute_plan(req.plan_id, ptsl_manager.get_adapter())
