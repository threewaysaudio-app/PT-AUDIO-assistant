import { useEffect, useState } from 'react';
import {
  Activity,
  FolderOpen,
  Scissors,
  Send,
  Sparkles,
  Trash2,
  Wand2,
} from 'lucide-react';
import { apiFetch, CATEGORIES, flagBadgeClass } from '../api';
import type {
  DetoxCandidate,
  IngestAuditResponse,
  PreparedStemResult,
  StructureResponse,
} from '../types';

interface Props {
  demoDir: string;
  onNotify: (msg: string, ok?: boolean) => void;
  onRefreshSession: () => void;
}

export function IngestPrepPage({ demoDir, onNotify, onRefreshSession }: Props) {
  const [folderPath, setFolderPath] = useState(demoDir);
  const [audit, setAudit] = useState<IngestAuditResponse | null>(null);
  const [prepped, setPrepped] = useState<PreparedStemResult[]>([]);
  const [useAudioMl, setUseAudioMl] = useState(true);
  const [useLlm, setUseLlm] = useState(false);
  const [convertDualMono, setConvertDualMono] = useState(true);
  const [skipSilent, setSkipSilent] = useState(true);
  const [applyGain, setApplyGain] = useState(true);
  const [flipInverted, setFlipInverted] = useState(true);
  const [targetRms, setTargetRms] = useState(-18);
  const [targetPeak, setTargetPeak] = useState(-12);

  const [detox, setDetox] = useState<DetoxCandidate[]>([]);
  const [detoxSelected, setDetoxSelected] = useState<Record<string, boolean>>({});
  const [structurePath, setStructurePath] = useState('');
  const [structure, setStructure] = useState<StructureResponse | null>(null);

  const [busy, setBusy] = useState(false);
  const [edits, setEdits] = useState<Record<string, { target_name: string; category: string }>>({});

  useEffect(() => {
    if (!folderPath && demoDir) setFolderPath(demoDir);
  }, [demoDir, folderPath]);

  useEffect(() => {
    void loadDetox();
  }, []);

  async function loadDetox() {
    try {
      const res = await apiFetch<{ candidates: DetoxCandidate[] }>('/api/ingest/detox');
      setDetox(res.candidates);
      const sel: Record<string, boolean> = {};
      res.candidates.forEach((c) => {
        sel[c.track_name] = c.selected;
      });
      setDetoxSelected(sel);
    } catch {
      // ignore if disconnected
    }
  }

  async function generateDemoAndAudit() {
    setBusy(true);
    try {
      const demo = await apiFetch<{ folder_path: string; count: number }>('/api/ingest/demo-pack', {
        method: 'POST',
      });
      setFolderPath(demo.folder_path);
      const roughPath = `${demo.folder_path}/Rough_Mix.wav`;
      setStructurePath(roughPath);
      const res = await apiFetch<IngestAuditResponse>('/api/ingest/audit', {
        method: 'POST',
        body: JSON.stringify({
          folder_path: demo.folder_path,
          target_rms_dbfs: targetRms,
          target_peak_dbfs: targetPeak,
          use_audio_ml: useAudioMl,
          use_llm: useLlm,
        }),
      });
      setAudit(res);
      setPrepped([]);
      const map: Record<string, { target_name: string; category: string }> = {};
      res.files.forEach((f) => {
        map[f.filename] = { target_name: f.suggested_name, category: f.category };
      });
      setEdits(map);
      onNotify(`Generated ${demo.count} demo WAVs & completed forensic audit`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runAudit() {
    if (!folderPath.trim()) return;
    setBusy(true);
    try {
      const res = await apiFetch<IngestAuditResponse>('/api/ingest/audit', {
        method: 'POST',
        body: JSON.stringify({
          folder_path: folderPath,
          target_rms_dbfs: targetRms,
          target_peak_dbfs: targetPeak,
          use_audio_ml: useAudioMl,
          use_llm: useLlm,
        }),
      });
      setAudit(res);
      setPrepped([]);
      const map: Record<string, { target_name: string; category: string }> = {};
      res.files.forEach((f) => {
        map[f.filename] = { target_name: f.suggested_name, category: f.category };
      });
      setEdits(map);
      if (!structurePath) {
        const rough = res.files.find((f) => f.filename.toLowerCase().includes('rough'));
        if (rough) setStructurePath(rough.path);
      }
      onNotify(`Audited ${res.file_count} audio files`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runPrepare() {
    if (!audit) return;
    setBusy(true);
    try {
      const inverted = new Set(audit.phase_pairs.filter((p) => p.status === 'INVERTED').map((p) => p.file_b));
      const tracks = audit.files.map((f) => ({
        source_path: f.path,
        filename: f.filename,
        target_name: edits[f.filename]?.target_name || f.suggested_name,
        category: edits[f.filename]?.category || f.category,
        color_index: f.color_index,
        convert_to_mono: convertDualMono && f.is_dual_mono,
        flip_polarity: flipInverted && inverted.has(f.filename),
        skip: skipSilent && f.is_silent,
        gain_db: applyGain ? f.recommended_gain_db : 0,
      }));
      const res = await apiFetch<{ stems: PreparedStemResult[]; output_dir: string }>('/api/ingest/prepare', {
        method: 'POST',
        body: JSON.stringify({
          folder_path: audit.folder_path,
          convert_dual_mono: convertDualMono,
          skip_silent: skipSilent,
          remove_dc: true,
          apply_gain_staging: applyGain,
          flip_inverted_pairs: flipInverted,
          target_rms_dbfs: targetRms,
          target_peak_dbfs: targetPeak,
          tracks,
        }),
      });
      setPrepped(res.stems);
      const activeCount = res.stems.filter((s) => !s.skipped).length;
      onNotify(`Prepared ${activeCount} clean WAV stems in ${res.output_dir}`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function pushToPT() {
    if (prepped.length === 0) return;
    setBusy(true);
    try {
      const res = await apiFetch<{ imported: number; logs: string[] }>('/api/ingest/push-to-pt', {
        method: 'POST',
        body: JSON.stringify({ create_new_session: false, stems: prepped }),
      });
      onNotify(`Imported ${res.imported} stems into Pro Tools`);
      onRefreshSession();
      void loadDetox();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function applyDetox() {
    const names = Object.entries(detoxSelected)
      .filter(([, v]) => v)
      .map(([k]) => k);
    if (!names.length) return;
    setBusy(true);
    try {
      const res = await apiFetch<{ updated: number }>('/api/ingest/detox/apply', {
        method: 'POST',
        body: JSON.stringify({ track_names: names, hide: true, make_inactive: true }),
      });
      onNotify(`Hidden & inactivated ${res.updated} track(s)`);
      onRefreshSession();
      await loadDetox();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function analyzeStructure() {
    if (!structurePath.trim()) return;
    setBusy(true);
    try {
      const res = await apiFetch<StructureResponse>('/api/ingest/structure', {
        method: 'POST',
        body: JSON.stringify({ audio_path: structurePath }),
      });
      setStructure(res);
      onNotify(`Detected ${res.sections.length} song sections (~${res.estimated_bpm} BPM)`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function pushSections() {
    if (!structure) return;
    setBusy(true);
    try {
      const res = await apiFetch<{ markers: unknown[] }>('/api/ingest/structure/push', {
        method: 'POST',
        body: JSON.stringify({ sections: structure.sections }),
      });
      onNotify(`Injected ${res.markers.length} song-section markers into Pro Tools`);
      onRefreshSession();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Smart Ingest & Forensic Audit</h1>
          <p>Audit raw client stems for dual-mono, clipping, silence, and phase cancellation before importing into Pro Tools.</p>
        </div>
        <button id="demo-pack-btn" className="btn btn-primary" onClick={() => void generateDemoAndAudit()} disabled={busy}>
          <Sparkles size={15} /> Generate Demo Multitracks & Audit
        </button>
      </div>

      {/* Folder Input */}
      <section className="bay">
        <div className="row">
          <div className="field row-grow">
            <label htmlFor="ingest-folder-input">Client Stems Folder Path</label>
            <input
              id="ingest-folder-input"
              className="input mono"
              value={folderPath}
              onChange={(e) => setFolderPath(e.target.value)}
              placeholder="/path/to/client_stems or C:\Sessions\Stems"
            />
          </div>
          <div className="field" style={{ width: 105 }}>
            <label htmlFor="target-rms">Target RMS</label>
            <input
              id="target-rms"
              className="input mono"
              type="number"
              value={targetRms}
              onChange={(e) => setTargetRms(Number(e.target.value))}
            />
          </div>
          <div className="field" style={{ width: 105 }}>
            <label htmlFor="target-peak">Peak Ceiling</label>
            <input
              id="target-peak"
              className="input mono"
              type="number"
              value={targetPeak}
              onChange={(e) => setTargetPeak(Number(e.target.value))}
            />
          </div>
          <div style={{ alignSelf: 'flex-end' }}>
            <button id="run-audit-btn" className="btn" onClick={() => void runAudit()} disabled={busy || !folderPath.trim()}>
              <FolderOpen size={15} /> Run Audit
            </button>
          </div>
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <label className="check-label">
            <input type="checkbox" checked={useAudioMl} onChange={(e) => setUseAudioMl(e.target.checked)} />
            Tier 2 Local Audio DSP Classifier (for generic filenames like Audio_01.wav)
          </label>
          <label className="check-label">
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
            Tier 3 Ollama LLM Fallback (optional)
          </label>
        </div>
      </section>

      {/* Audit Metrics & Table */}
      {audit && (
        <>
          <div className="metric-row">
            <div className="metric">
              <div className="metric-label">Files Scanned</div>
              <div className="metric-val">{audit.file_count}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Dominant Format</div>
              <div className="metric-val">{(audit.dominant_sample_rate / 1000).toFixed(1)} kHz</div>
            </div>
            <div className="metric">
              <div className="metric-label">Dual-Mono</div>
              <div className={`metric-val ${audit.dual_mono_count > 0 ? 'warn' : 'ok'}`}>{audit.dual_mono_count}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Clipping</div>
              <div className={`metric-val ${audit.clipping_count > 0 ? 'err' : 'ok'}`}>{audit.clipping_count}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Silent Tracks</div>
              <div className={`metric-val ${audit.silent_count > 0 ? 'warn' : 'ok'}`}>{audit.silent_count}</div>
            </div>
          </div>

          {audit.phase_pairs.length > 0 && (
            <section className="bay">
              <div className="bay-header">
                <h2 className="bay-title"><Activity size={15} color="var(--amber)" /> Multi-Mic Phase Pair Check</h2>
              </div>
              {audit.phase_pairs.map((p) => (
                <div key={p.pair_label} className={`notice ${p.status === 'INVERTED' ? 'err' : p.status === 'WARN' ? 'warn' : 'ok'}`}>
                  <strong>{p.pair_label}</strong> ({p.file_a} vs {p.file_b}) — correlation{' '}
                  <span className="mono">{p.correlation >= 0 ? '+' : ''}{p.correlation.toFixed(3)}</span> · {p.recommendation}
                </div>
              ))}
            </section>
          )}

          <section className="bay">
            <div className="bay-header">
              <div>
                <h2 className="bay-title">Forensic Audit & Hybrid 3-Tier Track Classifier</h2>
                <p className="bay-desc">Review flags, adjust target names/categories, then render non-destructive prepped WAV copies.</p>
              </div>
              <div className="row">
                <button id="prepare-stems-btn" className="btn btn-primary btn-sm" onClick={() => void runPrepare()} disabled={busy}>
                  <Wand2 size={14} /> Prepare Clean WAVs
                </button>
                <button id="push-pt-btn" className="btn btn-emerald btn-sm" onClick={() => void pushToPT()} disabled={busy || prepped.length === 0}>
                  <Send size={14} /> Push to Pro Tools
                </button>
              </div>
            </div>

            <div className="row" style={{ marginBottom: 12 }}>
              <label className="check-label"><input type="checkbox" checked={convertDualMono} onChange={(e) => setConvertDualMono(e.target.checked)} /> Auto Dual-Mono → Mono</label>
              <label className="check-label"><input type="checkbox" checked={skipSilent} onChange={(e) => setSkipSilent(e.target.checked)} /> Skip Silent</label>
              <label className="check-label"><input type="checkbox" checked={applyGain} onChange={(e) => setApplyGain(e.target.checked)} /> Gain-Stage Prep</label>
              <label className="check-label"><input type="checkbox" checked={flipInverted} onChange={(e) => setFlipInverted(e.target.checked)} /> Auto Flip Inverted Phase</label>
            </div>

            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Source File</th>
                    <th>Format</th>
                    <th>Peak / RMS</th>
                    <th>Gain</th>
                    <th>Flags</th>
                    <th>Category</th>
                    <th>Target Name</th>
                    <th>Tier</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.files.map((f) => {
                    const pct = Math.max(0, Math.min(100, ((f.peak_dbfs + 60) / 60) * 100));
                    const meterColor = f.peak_dbfs >= -0.1 ? 'var(--crimson)' : f.peak_dbfs > -6 ? 'var(--amber)' : 'var(--emerald)';
                    return (
                      <tr key={f.filename}>
                        <td className="mono" style={{ fontSize: 12 }}>{f.filename}</td>
                        <td className="mono" style={{ whiteSpace: 'nowrap', fontSize: 11.5 }}>
                          {f.channels}ch · {(f.sample_rate / 1000).toFixed(1)}k
                        </td>
                        <td>
                          <div className="mono" style={{ fontSize: 11.5 }}>
                            {f.peak_dbfs.toFixed(1)} / {f.rms_dbfs.toFixed(1)} dB
                          </div>
                          <div className="meter-track" style={{ marginTop: 3 }}>
                            <div className="meter-fill" style={{ width: `${pct}%`, background: meterColor }} />
                          </div>
                        </td>
                        <td className="mono" style={{ fontSize: 11.5, color: f.recommended_gain_db < 0 ? 'var(--amber)' : 'var(--text-secondary)' }}>
                          {f.recommended_gain_db >= 0 ? '+' : ''}{f.recommended_gain_db.toFixed(1)} dB
                        </td>
                        <td>
                          <div className="row" style={{ gap: 4 }}>
                            {f.flags.length === 0 ? (
                              <span className="badge badge-ok">OK</span>
                            ) : (
                              f.flags.map((fl) => (
                                <span key={fl} className={`badge ${flagBadgeClass(fl)}`}>{fl}</span>
                              ))
                            )}
                          </div>
                        </td>
                        <td>
                          <select
                            className="select"
                            style={{ padding: '4px 6px', fontSize: 11.5, minWidth: 115 }}
                            value={edits[f.filename]?.category || f.category}
                            onChange={(e) =>
                              setEdits((prev) => ({
                                ...prev,
                                [f.filename]: { target_name: prev[f.filename]?.target_name || f.suggested_name, category: e.target.value },
                              }))
                            }
                          >
                            {CATEGORIES.map((c) => (
                              <option key={c} value={c}>{c}</option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <input
                            className="input mono"
                            style={{ padding: '4px 7px', fontSize: 11.5, minWidth: 145 }}
                            value={edits[f.filename]?.target_name || f.suggested_name}
                            onChange={(e) =>
                              setEdits((prev) => ({
                                ...prev,
                                [f.filename]: { target_name: e.target.value, category: prev[f.filename]?.category || f.category },
                              }))
                            }
                          />
                        </td>
                        <td>
                          <span
                            className={`badge ${f.classification_tier === 'audio_ml' ? 'badge-info' : f.classification_tier === 'local_llm' ? 'badge-warn' : ''}`}
                            title={f.classification_reason}
                          >
                            {f.classification_tier}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {prepped.length > 0 && (
              <div className="notice ok" style={{ marginTop: 12, marginBottom: 0 }}>
                Ready to push: {prepped.filter((s) => !s.skipped).length} prepared WAV(s) rendered
                ({prepped.filter((s) => s.channels_before === 2 && s.channels_after === 1).length} dual-mono converted to mono,{' '}
                {prepped.filter((s) => s.polarity_flipped).length} polarity flipped,{' '}
                {prepped.filter((s) => s.skipped).length} silent skipped).
              </div>
            )}
          </section>
        </>
      )}

      {/* Bottom split: .ptx De-Tox & Auto Song Sections */}
      <div className="grid-2">
        <section className="bay">
          <div className="bay-header">
            <div>
              <h2 className="bay-title"><Trash2 size={15} color="var(--amber)" /> Client .ptx De-Tox</h2>
              <p className="bay-desc">Hide & deactivate empty or muted scratch tracks safely (non-destructive).</p>
            </div>
            <button className="btn btn-sm" onClick={() => void loadDetox()}>Rescan</button>
          </div>
          {detox.length === 0 ? (
            <div className="empty-state">Session looks clean — no empty or scratch tracks found.</div>
          ) : (
            <>
              <div className="rev-list" style={{ marginBottom: 12 }}>
                {detox.map((c) => (
                  <label key={c.track_name} className="rev-item" style={{ cursor: 'pointer' }}>
                    <div className="row">
                      <input
                        type="checkbox"
                        checked={Boolean(detoxSelected[c.track_name])}
                        onChange={(e) => setDetoxSelected((prev) => ({ ...prev, [c.track_name]: e.target.checked }))}
                        style={{ accentColor: 'var(--amber)' }}
                      />
                      <span className="mono" style={{ fontWeight: 600 }}>{c.track_name}</span>
                    </div>
                    <span className="badge badge-warn">{c.reasons.join(' · ')}</span>
                  </label>
                ))}
              </div>
              <button id="detox-apply-btn" className="btn btn-sm btn-primary" onClick={() => void applyDetox()} disabled={busy}>
                Hide & Make Inactive Selected
              </button>
            </>
          )}
        </section>

        <section className="bay">
          <div className="bay-header">
            <div>
              <h2 className="bay-title"><Scissors size={15} color="var(--amber)" /> Auto Song-Section Markers</h2>
              <p className="bay-desc">Estimate BPM & segment Intro/Verse/Chorus/Bridge directly into Pro Tools markers.</p>
            </div>
          </div>
          <div className="row" style={{ marginBottom: 12 }}>
            <input
              id="structure-path-input"
              className="input mono row-grow"
              value={structurePath}
              onChange={(e) => setStructurePath(e.target.value)}
              placeholder="/path/to/Rough_Mix.wav"
            />
            <button id="analyze-structure-btn" className="btn btn-sm" onClick={() => void analyzeStructure()} disabled={busy || !structurePath.trim()}>
              Analyze
            </button>
          </div>
          {structure && (
            <>
              <div className="notice info" style={{ color: 'var(--cobalt)' }}>
                Engine: <strong>{structure.engine}</strong> · Est. BPM: <strong className="mono">{structure.estimated_bpm}</strong> ·{' '}
                {structure.sections.length} sections
              </div>
              <div className="rev-list" style={{ marginBottom: 12 }}>
                {structure.sections.map((s) => (
                  <div key={s.number} className="rev-item" style={{ padding: '7px 10px' }}>
                    <span className="rev-tc">{s.start_tc}</span>
                    <strong style={{ flex: 1, fontSize: 12.5 }}>{s.label}</strong>
                    <div className="meter-track">
                      <div className="meter-fill" style={{ width: `${Math.round(s.energy_norm * 100)}%`, background: 'var(--amber)' }} />
                    </div>
                  </div>
                ))}
              </div>
              <button id="push-sections-btn" className="btn btn-sm btn-emerald" onClick={() => void pushSections()} disabled={busy}>
                <Send size={13} /> Inject Markers into PT
              </button>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
