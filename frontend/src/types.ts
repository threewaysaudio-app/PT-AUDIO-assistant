export type PageId = 'ingest' | 'revisions' | 'deliverables' | 'ai-lab' | 'diagnostics';

export interface SessionInfo {
  name: string;
  path: string;
  sample_rate: number;
  bit_depth: string;
  audio_format: string;
  length: string;
  start_time: string;
  transport_state: string;
  timeline_in: string;
  timeline_out: string;
  main_counter_format: string;
  monitor_output_path: string;
  track_count: number;
  marker_count: number;
}

export interface ConnectionStatus {
  mode: 'auto' | 'live' | 'mock';
  active_backend: 'live' | 'mock';
  connected: boolean;
  host: string;
  port: number;
  ptsl_version: string;
  session: SessionInfo;
  error?: string | null;
  notes: string;
}

export interface ProbeCheckItem {
  command: string;
  ok: boolean;
  latency_ms: number;
  value: unknown;
  error?: string | null;
  diagnosis?: string | null;
}

export interface ProbeReport {
  backend: 'live' | 'mock';
  host: string;
  port: number;
  timestamp: string;
  ptsl_version: string;
  passed: number;
  failed: number;
  checks: ProbeCheckItem[];
}

export interface StemAuditFile {
  filename: string;
  path: string;
  channels: number;
  sample_rate: number;
  bit_depth: string;
  duration_sec: number;
  peak_dbfs: number;
  true_peak_dbtp: number;
  rms_dbfs: number;
  lufs: number;
  dc_offset: number;
  clip_count: number;
  is_silent: boolean;
  is_dual_mono: boolean;
  lr_correlation?: number | null;
  lr_diff_db?: number | null;
  recommended_gain_db: number;
  flags: string[];
  category: string;
  suggested_name: string;
  color_index: number;
  classification_tier: 'rule' | 'audio_ml' | 'local_llm';
  classification_confidence: number;
  classification_reason: string;
  sort_order: number;
}

export interface PhasePairResult {
  pair_label: string;
  file_a: string;
  file_b: string;
  correlation: number;
  status: 'OK' | 'WARN' | 'INVERTED';
  recommendation: string;
}

export interface IngestAuditResponse {
  folder_path: string;
  file_count: number;
  dominant_sample_rate: number;
  dominant_duration_sec: number;
  sample_rate_mismatches: string[];
  duration_mismatches: string[];
  dual_mono_count: number;
  clipping_count: number;
  silent_count: number;
  phase_pairs: PhasePairResult[];
  files: StemAuditFile[];
}

export interface PreparedStemResult {
  source_filename: string;
  output_path: string;
  target_name: string;
  channels_before: number;
  channels_after: number;
  applied_gain_db: number;
  polarity_flipped: boolean;
  dc_removed: boolean;
  skipped: boolean;
  reason: string;
}

export interface DetoxCandidate {
  track_name: string;
  track_type: string;
  reasons: string[];
  selected: boolean;
}

export interface SongSection {
  number: number;
  label: string;
  start_sec: number;
  end_sec: number;
  start_tc: string;
  end_tc: string;
  color_index: number;
  energy_norm: number;
}

export interface StructureResponse {
  audio_path: string;
  engine: 'allin1' | 'dsp_novelty';
  estimated_bpm: number;
  duration_sec: number;
  sections: SongSection[];
}

export interface RevisionItem {
  id?: number | null;
  session_label: string;
  timestamp_str: string;
  seconds: number;
  end_timestamp_str?: string | null;
  note: string;
  category: string;
  color_index: number;
  parser_tier: 'regex' | 'local_llm' | 'manual';
  done: boolean;
  marker_number?: number | null;
}

export interface SoloPreset {
  id: string;
  label: string;
  mode: 'ab_reference' | 'solo_group' | 'mute_group';
  track_patterns: string[];
  description: string;
}

export interface MixSnapshot {
  id: number;
  label: string;
  version_tag: string;
  ptx_path: string;
  notes: string;
  created_at: string;
  tracks: Array<{ name: string; is_muted: boolean; is_soloed: boolean; is_hidden: boolean; is_inactive: boolean }>;
  markers: Array<{ number: number; name: string; start_time: string }>;
}

export interface SnapshotDiff {
  from_label: string;
  to_label: string;
  added_tracks: string[];
  removed_tracks: string[];
  track_state_changes: Array<{ track: string; changes: Record<string, { from: boolean; to: boolean }> }>;
  added_markers: Array<{ number: number; name: string; start_time: string }>;
  removed_markers: Array<{ number: number; name: string; start_time: string }>;
  changed_markers: Array<{ number: number; name: string; changes: Record<string, { from: string; to: string }> }>;
}

export interface DeliverableSpec {
  id: string;
  label: string;
  suffix: string;
  mode: 'full' | 'mute_patterns' | 'solo_patterns';
  patterns: string[];
  is_stem: boolean;
  enabled: boolean;
}

export interface QCFileReport {
  label: string;
  filename: string;
  path: string;
  sample_rate: number;
  bit_depth: string;
  channels: number;
  duration_sec: number;
  integrated_lufs: number;
  true_peak_dbtp: number;
  sample_peak_dbfs: number;
  rms_dbfs: number;
  crest_factor_db: number;
  clip_count: number;
  head_silence_sec: number;
  tail_silence_sec: number;
  headroom_ok: boolean;
  warnings: string[];
  mp3_preview_path?: string | null;
}

export interface NullTestResult {
  full_mix_path: string;
  stem_paths: string[];
  verdict: 'PASS' | 'WARN' | 'FAIL';
  residual_peak_db: number;
  residual_rms_db: number;
  worst_timestamp: string;
  worst_window_peak_db: number;
  hotspots: Array<{ start_sec: number; end_sec: number; timestamp: string; residual_peak_db: number; residual_rms_db: number }>;
  explanation: string;
}

export interface DeliverablesRunResponse {
  output_dir: string;
  exported_files: QCFileReport[];
  null_test?: NullTestResult | null;
  html_report_path: string;
  warnings: string[];
}

export interface LocalAIEngineStatus {
  name: string;
  installed: boolean;
  running: boolean;
  loaded: boolean;
  detail: string;
  install_hint: string;
}

export interface LyricWord {
  word: string;
  start_sec: number;
  end_sec: number;
  timestamp: string;
  is_explicit: boolean;
}

export interface LyricMatch {
  snippet: string;
  timestamp: string;
  start_sec: number;
  end_sec: number;
  is_explicit: boolean;
}

export interface ReferenceCompareResponse {
  mix_path: string;
  ref_path: string;
  mix_lufs: number;
  ref_lufs: number;
  lufs_delta: number;
  mix_crest_db: number;
  ref_crest_db: number;
  bands: Array<{
    band: string;
    freq_range: string;
    mix_db: number;
    ref_db: number;
    delta_db: number;
    mix_width: number;
    ref_width: number;
  }>;
  suggestions: string[];
  llm_summary?: string | null;
}

export interface MaskingResponse {
  stem_a: string;
  stem_b: string;
  clashes: Array<{
    band: string;
    freq_range: string;
    overlap_score: number;
    worst_timestamp: string;
    worst_sec: number;
    severity: 'LOW' | 'MODERATE' | 'HIGH';
    suggestion: string;
  }>;
}

export interface ArtifactFinding {
  artifact_type: string;
  severity: 'LOW' | 'MEDIUM' | 'HIGH';
  start_sec: number;
  timestamp: string;
  metric_value: number;
  description: string;
}

export interface CopilotPlan {
  plan_id: string;
  prompt: string;
  planner_tier: 'rule' | 'local_llm';
  summary: string;
  actions: Array<{ action_type: string; description: string; params: Record<string, unknown> }>;
  warnings: string[];
  reversible: boolean;
}

export interface CustomAliasRule {
  id?: number;
  pattern: string;
  category: string;
  canonical_prefix: string;
  notes: string;
}
