from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Connection / PTSL
# ---------------------------------------------------------------------------

PTSLMode = Literal["auto", "live", "mock"]
TrackCategory = Literal[
    "DRUMS",
    "BASS",
    "GUITARS",
    "KEYS_SYNTH",
    "FX",
    "VOCALS_LEAD",
    "VOCALS_BGV",
    "REFERENCE",
    "OTHER",
]

CATEGORY_ORDER: list[TrackCategory] = [
    "DRUMS",
    "BASS",
    "GUITARS",
    "KEYS_SYNTH",
    "FX",
    "VOCALS_LEAD",
    "VOCALS_BGV",
    "REFERENCE",
    "OTHER",
]

# Pro Tools standard 24-color palette approximations (safe 1-based color indices)
CATEGORY_COLOR_INDEX: dict[str, int] = {
    "DRUMS": 1,        # Crimson / Red
    "BASS": 18,        # Deep Blue / Purple-free Cobalt
    "GUITARS": 5,      # Warm Amber / Orange
    "KEYS_SYNTH": 8,   # Gold / Yellow
    "FX": 11,          # Teal / Cyan
    "VOCALS_LEAD": 13, # Emerald / Green
    "VOCALS_BGV": 15,  # Seafoam
    "REFERENCE": 21,   # Slate Gray
    "OTHER": 20,       # Neutral
}

REVISION_COLOR_INDEX: dict[str, int] = {
    "VOCAL": 13,
    "DRUMS": 1,
    "BASS": 18,
    "INSTRUMENT": 5,
    "MIX_BALANCE": 8,
    "EDIT_FIX": 3,
    "GENERAL": 11,
}


class TrackInfo(BaseModel):
    name: str
    track_type: str = "AudioTrack"
    track_format: str = "Stereo"
    track_id: str = ""
    index: int = 0
    color: str = ""
    parent_folder_name: str = ""
    is_muted: bool = False
    is_soloed: bool = False
    is_hidden: bool = False
    is_inactive: bool = False
    is_record_enabled: bool = False
    is_frozen: bool = False
    contains_clips: bool = True
    contains_automation: bool = False


class MemoryLocationInfo(BaseModel):
    number: int
    name: str
    start_time: str
    end_time: str = ""
    time_properties: str = "Marker"
    comments: str = ""
    color_index: Optional[int] = None
    reference: str = "Absolute"


class SessionInfo(BaseModel):
    name: str = "No Session Open"
    path: str = ""
    sample_rate: int = 48000
    bit_depth: str = "24-bit"
    audio_format: str = "WAVE"
    length: str = "00:00:00:00"
    start_time: str = "00:00:00:00"
    transport_state: str = "TS_TransportStopped"
    timeline_in: str = "00:00:00:00"
    timeline_out: str = "00:00:00:00"
    main_counter_format: str = "TLType_MinSecs"
    monitor_output_path: str = "Main Out 1-2"
    track_count: int = 0
    marker_count: int = 0


class ConnectionStatus(BaseModel):
    mode: PTSLMode
    active_backend: Literal["live", "mock"]
    connected: bool
    host: str
    port: int
    ptsl_version: str = ""
    session: SessionInfo = Field(default_factory=SessionInfo)
    error: Optional[str] = None
    notes: str = ""


class ConnectionConfigRequest(BaseModel):
    mode: PTSLMode
    host: str = "127.0.0.1"
    port: int = 31416


class ProbeCheckItem(BaseModel):
    command: str
    ok: bool
    latency_ms: float
    value: Any = None
    error: Optional[str] = None
    diagnosis: Optional[str] = None


class ProbeReport(BaseModel):
    backend: Literal["live", "mock"]
    host: str
    port: int
    timestamp: str = Field(default_factory=utc_now_iso)
    ptsl_version: str = ""
    passed: int = 0
    failed: int = 0
    checks: list[ProbeCheckItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Module 1: Smart Ingest, Forensic Audit, Classifier, De-Tox, Structure
# ---------------------------------------------------------------------------


class StemAuditFile(BaseModel):
    filename: str
    path: str
    channels: int
    sample_rate: int
    bit_depth: str
    duration_sec: float
    peak_dbfs: float
    true_peak_dbtp: float
    rms_dbfs: float
    lufs: float
    dc_offset: float
    clip_count: int
    is_silent: bool
    is_dual_mono: bool
    lr_correlation: Optional[float] = None
    lr_diff_db: Optional[float] = None
    recommended_gain_db: float
    flags: list[str] = Field(default_factory=list)
    # Classification fields attached during audit
    category: TrackCategory = "OTHER"
    suggested_name: str = ""
    color_index: int = 20
    classification_tier: Literal["rule", "audio_ml", "local_llm"] = "rule"
    classification_confidence: float = 0.0
    classification_reason: str = ""
    sort_order: int = 999


class PhasePairResult(BaseModel):
    pair_label: str
    file_a: str
    file_b: str
    correlation: float
    status: Literal["OK", "WARN", "INVERTED"]
    recommendation: str


class IngestAuditRequest(BaseModel):
    folder_path: str
    target_rms_dbfs: float = -18.0
    target_peak_dbfs: float = -12.0
    use_audio_ml: bool = True
    use_llm: bool = False


class IngestAuditResponse(BaseModel):
    folder_path: str
    file_count: int
    dominant_sample_rate: int
    dominant_duration_sec: float
    sample_rate_mismatches: list[str] = Field(default_factory=list)
    duration_mismatches: list[str] = Field(default_factory=list)
    dual_mono_count: int = 0
    clipping_count: int = 0
    silent_count: int = 0
    phase_pairs: list[PhasePairResult] = Field(default_factory=list)
    files: list[StemAuditFile] = Field(default_factory=list)


class TrackPlanItem(BaseModel):
    source_path: str
    filename: str
    target_name: str
    category: TrackCategory
    color_index: int = 20
    convert_to_mono: bool = False
    flip_polarity: bool = False
    skip: bool = False
    gain_db: float = 0.0


class PrepareStemsRequest(BaseModel):
    folder_path: str
    output_dir: Optional[str] = None
    convert_dual_mono: bool = True
    skip_silent: bool = True
    remove_dc: bool = True
    apply_gain_staging: bool = True
    flip_inverted_pairs: bool = False
    target_rms_dbfs: float = -18.0
    target_peak_dbfs: float = -12.0
    tracks: Optional[list[TrackPlanItem]] = None


class PreparedStemResult(BaseModel):
    source_filename: str
    output_path: str
    target_name: str
    channels_before: int
    channels_after: int
    applied_gain_db: float
    polarity_flipped: bool
    dc_removed: bool
    skipped: bool = False
    reason: str = ""


class PushToPTRequest(BaseModel):
    create_new_session: bool = False
    session_name: str = ""
    session_dir: str = ""
    sample_rate: int = 48000
    bit_depth: int = 24
    template_ptx_path: Optional[str] = None
    stems: list[PreparedStemResult] = Field(default_factory=list)


class DetoxCandidate(BaseModel):
    track_name: str
    track_type: str
    reasons: list[str]
    selected: bool = True


class DetoxApplyRequest(BaseModel):
    track_names: list[str]
    hide: bool = True
    make_inactive: bool = True


class SongSection(BaseModel):
    number: int
    label: str
    start_sec: float
    end_sec: float
    start_tc: str
    end_tc: str
    color_index: int
    energy_norm: float


class StructureResponse(BaseModel):
    audio_path: str
    engine: Literal["allin1", "dsp_novelty"]
    estimated_bpm: float
    duration_sec: float
    sections: list[SongSection] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Module 2: Client Revisions, A/B Deck, Mix Snapshots & Visual Diff
# ---------------------------------------------------------------------------


class RevisionItem(BaseModel):
    id: Optional[int] = None
    session_label: str = "Mix v1"
    timestamp_str: str
    seconds: float
    end_timestamp_str: Optional[str] = None
    note: str
    category: Literal[
        "VOCAL",
        "DRUMS",
        "BASS",
        "INSTRUMENT",
        "MIX_BALANCE",
        "EDIT_FIX",
        "GENERAL",
    ] = "GENERAL"
    color_index: int = 11
    parser_tier: Literal["regex", "local_llm", "manual"] = "regex"
    done: bool = False
    marker_number: Optional[int] = None


class RevisionParseRequest(BaseModel):
    raw_text: str
    session_label: str = "Mix v1"
    use_llm: bool = False
    save_to_db: bool = True


class RevisionReplyRequest(BaseModel):
    session_label: str = "Mix v1"
    mix_version: str = "v2"
    language: Literal["id", "en"] = "id"
    use_llm: bool = False


class SoloPreset(BaseModel):
    id: str
    label: str
    mode: Literal["ab_reference", "solo_group", "mute_group"]
    track_patterns: list[str]
    description: str = ""


class MixSnapshot(BaseModel):
    id: Optional[int] = None
    label: str
    version_tag: str
    ptx_path: str = ""
    notes: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    tracks: list[TrackInfo] = Field(default_factory=list)
    markers: list[MemoryLocationInfo] = Field(default_factory=list)


class SnapshotDiff(BaseModel):
    from_label: str
    to_label: str
    added_tracks: list[str] = Field(default_factory=list)
    removed_tracks: list[str] = Field(default_factory=list)
    track_state_changes: list[dict[str, Any]] = Field(default_factory=list)
    added_markers: list[dict[str, Any]] = Field(default_factory=list)
    removed_markers: list[dict[str, Any]] = Field(default_factory=list)
    changed_markers: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Module 3: Deliverables Matrix, Stems Null Test & Pre-Mastering QC
# ---------------------------------------------------------------------------


class DeliverableSpec(BaseModel):
    id: str
    label: str
    suffix: str
    mode: Literal["full", "mute_patterns", "solo_patterns"]
    patterns: list[str] = Field(default_factory=list)
    is_stem: bool = False
    enabled: bool = True


class DeliverablesRunRequest(BaseModel):
    artist: str = "Artist"
    song_title: str = "Song"
    version_tag: str = "v1"
    sample_rate: int = 48000
    bit_depth: int = 24
    start_marker: str = "START"
    end_marker: str = "END"
    output_dir: Optional[str] = None
    source_stems_dir: Optional[str] = None
    generate_mp3_preview: bool = True
    run_null_test: bool = True
    deliverables: list[DeliverableSpec]


class QCFileReport(BaseModel):
    label: str
    filename: str
    path: str
    sample_rate: int
    bit_depth: str
    channels: int
    duration_sec: float
    integrated_lufs: float
    true_peak_dbtp: float
    sample_peak_dbfs: float
    rms_dbfs: float
    crest_factor_db: float
    clip_count: int
    head_silence_sec: float
    tail_silence_sec: float
    headroom_ok: bool
    warnings: list[str] = Field(default_factory=list)
    mp3_preview_path: Optional[str] = None


class NullTestWindow(BaseModel):
    start_sec: float
    end_sec: float
    timestamp: str
    residual_peak_db: float
    residual_rms_db: float


class NullTestResult(BaseModel):
    full_mix_path: str
    stem_paths: list[str]
    verdict: Literal["PASS", "WARN", "FAIL"]
    residual_peak_db: float
    residual_rms_db: float
    worst_timestamp: str
    worst_window_peak_db: float
    hotspots: list[NullTestWindow] = Field(default_factory=list)
    explanation: str


class DeliverablesRunResponse(BaseModel):
    output_dir: str
    exported_files: list[QCFileReport] = Field(default_factory=list)
    null_test: Optional[NullTestResult] = None
    html_report_path: str = ""
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Module 4: Local AI Lab & NL Co-Pilot
# ---------------------------------------------------------------------------


class LocalAIEngineStatus(BaseModel):
    name: str
    installed: bool
    running: bool
    loaded: bool = False
    detail: str = ""
    install_hint: str = ""


class LyricWord(BaseModel):
    word: str
    start_sec: float
    end_sec: float
    timestamp: str
    is_explicit: bool = False


class LyricMatch(BaseModel):
    snippet: str
    timestamp: str
    start_sec: float
    end_sec: float
    is_explicit: bool = False


class BandComparison(BaseModel):
    band: str
    freq_range: str
    mix_db: float
    ref_db: float
    delta_db: float
    mix_width: float
    ref_width: float


class ReferenceCompareResponse(BaseModel):
    mix_path: str
    ref_path: str
    mix_lufs: float
    ref_lufs: float
    lufs_delta: float
    mix_crest_db: float
    ref_crest_db: float
    bands: list[BandComparison]
    suggestions: list[str]
    llm_summary: Optional[str] = None


class MaskingClash(BaseModel):
    band: str
    freq_range: str
    overlap_score: float
    worst_timestamp: str
    worst_sec: float
    severity: Literal["LOW", "MODERATE", "HIGH"]
    suggestion: str


class MaskingResponse(BaseModel):
    stem_a: str
    stem_b: str
    clashes: list[MaskingClash]


class ArtifactFinding(BaseModel):
    artifact_type: Literal["CLICK_POP", "CLIPPING", "SIBILANCE", "PLOSIVE", "PITCH_DRIFT"]
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    start_sec: float
    timestamp: str
    metric_value: float
    description: str


class ArtifactScanResponse(BaseModel):
    audio_path: str
    track_name: str
    findings: list[ArtifactFinding]


class PlannedAction(BaseModel):
    action_type: str
    description: str
    params: dict[str, Any] = Field(default_factory=dict)


class CopilotPlan(BaseModel):
    plan_id: str
    prompt: str
    planner_tier: Literal["rule", "local_llm"]
    summary: str
    actions: list[PlannedAction]
    warnings: list[str] = Field(default_factory=list)
    reversible: bool = True


class CopilotExecutionResult(BaseModel):
    plan_id: str
    executed: int
    failed: int
    logs: list[str]
    undo_available: bool = True


class CustomAliasRule(BaseModel):
    id: Optional[int] = None
    pattern: str
    category: TrackCategory
    canonical_prefix: str
    notes: str = ""
