import { useEffect, useState } from 'react';
import {
  AudioLines,
  BrainCircuit,
  Cpu,
  Search,
  Send,
  Waves,
  Zap,
} from 'lucide-react';
import { apiFetch } from '../api';
import type {
  ArtifactFinding,
  LocalAIEngineStatus,
  LyricMatch,
  LyricWord,
  MaskingResponse,
  ReferenceCompareResponse,
} from '../types';

interface Props {
  demoDir: string;
  onNotify: (msg: string, ok?: boolean) => void;
  onRefreshSession: () => void;
}

type TabId = 'lyrics' | 'masking' | 'artifacts' | 'separate';

const SAMPLE_LRC = `[00:01.00] Waktu terus berjalan pelan di malam ini
[00:05.00] Semua suara jadi satu di chorus yang tinggi
[00:09.00] Damn ini terlalu keras untuk radio edit`;

export function LocalAiLabPage({ demoDir, onNotify, onRefreshSession }: Props) {
  const [tab, setTab] = useState<TabId>('lyrics');
  const [engines, setEngines] = useState<LocalAIEngineStatus[]>([]);

  // Lyrics
  const [lrcInput, setLrcInput] = useState(SAMPLE_LRC);
  const [words, setWords] = useState<LyricWord[]>([]);
  const [explicit, setExplicit] = useState<LyricMatch[]>([]);
  const [query, setQuery] = useState('suara');
  const [matches, setMatches] = useState<LyricMatch[]>([]);

  // Reference & Masking
  const [mixPath, setMixPath] = useState(`${demoDir}/Rough_Mix.wav`);
  const [refPath, setRefPath] = useState(`${demoDir}/Reference_Track.wav`);
  const [refResult, setRefResult] = useState<ReferenceCompareResponse | null>(null);
  const [stemA, setStemA] = useState(`${demoDir}/Lead_Vox.wav`);
  const [stemB, setStemB] = useState(`${demoDir}/Guitars_Stereo.wav`);
  const [maskResult, setMaskResult] = useState<MaskingResponse | null>(null);

  // Artifacts
  const [artPath, setArtPath] = useState(`${demoDir}/Lead_Vox.wav`);
  const [findings, setFindings] = useState<ArtifactFinding[]>([]);

  // Stem Separator
  const [sepPath, setSepPath] = useState(`${demoDir}/Rough_Mix.wav`);
  const [sepMessage, setSepMessage] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void loadStatus();
  }, []);

  useEffect(() => {
    if (demoDir && mixPath.startsWith('/')) {
      setMixPath(`${demoDir}/Rough_Mix.wav`);
      setRefPath(`${demoDir}/Reference_Track.wav`);
      setStemA(`${demoDir}/Lead_Vox.wav`);
      setStemB(`${demoDir}/Guitars_Stereo.wav`);
      setArtPath(`${demoDir}/Lead_Vox.wav`);
      setSepPath(`${demoDir}/Rough_Mix.wav`);
    }
  }, [demoDir]);

  async function loadStatus() {
    try {
      const res = await apiFetch<{ engines: LocalAIEngineStatus[] }>('/api/ai/status');
      setEngines(res.engines);
    } catch {
      // ignore
    }
  }

  async function unloadAll() {
    await apiFetch('/api/ai/unload', { method: 'POST' });
    onNotify('Unloaded local AI models from memory');
    await loadStatus();
  }

  async function importLyrics() {
    const res = await apiFetch<{ words: LyricWord[]; explicit: LyricMatch[] }>('/api/ai/lyrics/import', {
      method: 'POST',
      body: JSON.stringify({ raw_text: lrcInput }),
    });
    setWords(res.words);
    setExplicit(res.explicit);
    onNotify(`Indexed ${res.words.length} timed lyric words (${res.explicit.length} explicit)`);
  }

  async function runLyricSearch() {
    const res = await apiFetch<{ matches: LyricMatch[] }>('/api/ai/lyrics/search', {
      method: 'POST',
      body: JSON.stringify({ words, query }),
    });
    setMatches(res.matches);
  }

  async function pushLyricMarkers(target: LyricMatch[], prefix: string) {
    const res = await apiFetch<{ markers: unknown[] }>('/api/ai/lyrics/push-markers', {
      method: 'POST',
      body: JSON.stringify({ matches: target, prefix }),
    });
    onRefreshSession();
    onNotify(`Injected ${res.markers.length} ${prefix} marker(s) into Pro Tools`);
  }

  async function runRefCompare() {
    setBusy(true);
    try {
      const res = await apiFetch<ReferenceCompareResponse>('/api/ai/reference-compare', {
        method: 'POST',
        body: JSON.stringify({ mix_path: mixPath, ref_path: refPath, use_llm: false }),
      });
      setRefResult(res);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runMasking() {
    setBusy(true);
    try {
      const res = await apiFetch<MaskingResponse>('/api/ai/masking', {
        method: 'POST',
        body: JSON.stringify({ stem_a_path: stemA, stem_b_path: stemB }),
      });
      setMaskResult(res);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runArtifactScan() {
    setBusy(true);
    try {
      const res = await apiFetch<{ findings: ArtifactFinding[] }>('/api/ai/artifacts', {
        method: 'POST',
        body: JSON.stringify({ audio_path: artPath }),
      });
      setFindings(res.findings);
      onNotify(`Found ${res.findings.length} artifact(s)`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function pushArtifactMarkers() {
    if (!findings.length) return;
    const trackName = artPath.split(/[\\/]/).pop()?.replace(/\.[^.]+$/, '') || 'Track';
    const res = await apiFetch<{ markers: unknown[] }>('/api/ai/artifacts/push-markers', {
      method: 'POST',
      body: JSON.stringify({ track_name: trackName, findings }),
    });
    onRefreshSession();
    onNotify(`Pushed ${res.markers.length} FIX marker(s) to Pro Tools`);
  }

  async function runSeparate() {
    setBusy(true);
    try {
      const res = await apiFetch<{ ok: boolean; message: string; stems: string[] }>('/api/ai/separate', {
        method: 'POST',
        body: JSON.stringify({ audio_path: sepPath, model_name: 'htdemucs', import_to_pt: false }),
      });
      setSepMessage(res.message);
      onNotify(res.message, res.ok);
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
          <h1>Local AI Lab</h1>
          <p>100% offline studio intelligence — lazy-loaded on demand so Pro Tools keeps full CPU and RAM headroom.</p>
        </div>
        <button className="btn btn-sm" onClick={() => void unloadAll()}>
          <Cpu size={14} /> Unload AI Memory
        </button>
      </div>

      {/* Engine Status Strip */}
      <section className="bay" style={{ padding: '12px 16px' }}>
        <div className="row" style={{ gap: 10 }}>
          {engines.map((e) => (
            <div key={e.name} className="row" style={{ gap: 6, background: 'var(--bg-input)', padding: '6px 10px', borderRadius: 6, border: '1px solid var(--hairline)' }}>
              <span className={`telemetry-dot ${e.running ? 'live' : 'mock'}`} />
              <span style={{ fontSize: 12, fontWeight: 500 }}>{e.name}</span>
              <span className={`badge ${e.installed ? 'badge-ok' : ''}`}>{e.installed ? 'READY' : 'OPT'}</span>
            </div>
          ))}
        </div>
      </section>

      <div className="subtabs">
        <button className={`subtab ${tab === 'lyrics' ? 'active' : ''}`} onClick={() => setTab('lyrics')}>
          <Search size={13} style={{ marginRight: 6, verticalAlign: -2 }} /> Lyrics & Explicit
        </button>
        <button className={`subtab ${tab === 'masking' ? 'active' : ''}`} onClick={() => setTab('masking')}>
          <Waves size={13} style={{ marginRight: 6, verticalAlign: -2 }} /> Reference & Masking
        </button>
        <button className={`subtab ${tab === 'artifacts' ? 'active' : ''}`} onClick={() => setTab('artifacts')}>
          <Zap size={13} style={{ marginRight: 6, verticalAlign: -2 }} /> Artifact Scanner
        </button>
        <button className={`subtab ${tab === 'separate' ? 'active' : ''}`} onClick={() => setTab('separate')}>
          <AudioLines size={13} style={{ marginRight: 6, verticalAlign: -2 }} /> Stem Separator
        </button>
      </div>

      {tab === 'lyrics' && (
        <section className="bay">
          <div className="bay-header">
            <div>
              <h2 className="bay-title"><BrainCircuit size={15} color="var(--amber)" /> Lyric-to-Timeline Search & Explicit Finder</h2>
              <p className="bay-desc">Import timed .LRC/.SRT lyrics out-of-the-box, or use optional Faster-Whisper local transcription.</p>
            </div>
          </div>
          <textarea className="textarea mono" value={lrcInput} onChange={(e) => setLrcInput(e.target.value)} />
          <div className="row" style={{ marginTop: 10, marginBottom: 14 }}>
            <button id="index-lyrics-btn" className="btn btn-primary btn-sm" onClick={() => void importLyrics()}>Index Lyrics</button>
            <input className="input" style={{ width: 220 }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search lyric phrase..." />
            <button className="btn btn-sm" onClick={() => void runLyricSearch()} disabled={words.length === 0}>Search</button>
            {explicit.length > 0 && (
              <button className="btn btn-danger btn-sm" onClick={() => void pushLyricMarkers(explicit, 'CLEAN')}>
                <Send size={12} /> Push {explicit.length} Explicit Marker(s)
              </button>
            )}
          </div>
          {matches.map((m, i) => (
            <div key={i} className="rev-item" style={{ marginBottom: 6 }}>
              <span className="rev-tc">{m.timestamp}</span>
              <span className="rev-note">{m.snippet}</span>
              <button className="btn btn-sm" onClick={() => void pushLyricMarkers([m], 'LYRIC')}>Mark in PT</button>
            </div>
          ))}
        </section>
      )}

      {tab === 'masking' && (
        <div className="grid-2">
          <section className="bay">
            <h2 className="bay-title" style={{ marginBottom: 12 }}>6-Band Reference Track Comparison</h2>
            <div className="field" style={{ marginBottom: 8 }}>
              <label>Your Mix WAV</label>
              <input className="input mono" value={mixPath} onChange={(e) => setMixPath(e.target.value)} />
            </div>
            <div className="field" style={{ marginBottom: 12 }}>
              <label>Reference WAV</label>
              <input className="input mono" value={refPath} onChange={(e) => setRefPath(e.target.value)} />
            </div>
            <button className="btn btn-primary btn-sm" onClick={() => void runRefCompare()} disabled={busy}>Compare Tonal Balance</button>

            {refResult && (
              <div style={{ marginTop: 14 }}>
                <div className="notice">
                  LUFS Δ <strong className="mono">{refResult.lufs_delta >= 0 ? '+' : ''}{refResult.lufs_delta.toFixed(1)}</strong> ·
                  Crest Mix <strong className="mono">{refResult.mix_crest_db.toFixed(1)} dB</strong> vs Ref <strong className="mono">{refResult.ref_crest_db.toFixed(1)} dB</strong>
                </div>
                {refResult.bands.map((b) => {
                  const pct = Math.max(4, Math.min(100, 50 + b.delta_db * 6));
                  return (
                    <div key={b.band} style={{ marginBottom: 8 }}>
                      <div className="row" style={{ justifyContent: 'space-between', fontSize: 12 }}>
                        <span>{b.band} <span style={{ color: 'var(--text-muted)' }}>({b.freq_range})</span></span>
                        <span className="mono" style={{ color: Math.abs(b.delta_db) > 2.5 ? 'var(--amber)' : 'var(--emerald)' }}>
                          {b.delta_db >= 0 ? '+' : ''}{b.delta_db.toFixed(1)} dB
                        </span>
                      </div>
                      <div className="meter-track" style={{ width: '100%', height: 7, marginTop: 3 }}>
                        <div className="meter-fill" style={{ width: `${pct}%`, background: Math.abs(b.delta_db) > 2.5 ? 'var(--amber)' : 'var(--emerald)' }} />
                      </div>
                    </div>
                  );
                })}
                {refResult.suggestions.map((s, i) => (
                  <div key={i} className="diff-item">{s}</div>
                ))}
              </div>
            )}
          </section>

          <section className="bay">
            <h2 className="bay-title" style={{ marginBottom: 12 }}>Frequency Masking Clash Detector</h2>
            <div className="field" style={{ marginBottom: 8 }}>
              <label>Priority Stem (e.g., Lead Vox / Kick)</label>
              <input className="input mono" value={stemA} onChange={(e) => setStemA(e.target.value)} />
            </div>
            <div className="field" style={{ marginBottom: 12 }}>
              <label>Competing Stem (e.g., Guitars / Bass)</label>
              <input className="input mono" value={stemB} onChange={(e) => setStemB(e.target.value)} />
            </div>
            <button className="btn btn-primary btn-sm" onClick={() => void runMasking()} disabled={busy}>Detect Clashes</button>

            {maskResult && (
              <div style={{ marginTop: 14 }}>
                {maskResult.clashes.map((c) => (
                  <div key={c.band} className="rev-item" style={{ marginBottom: 8 }}>
                    <span className={`badge ${c.severity === 'HIGH' ? 'badge-err' : c.severity === 'MODERATE' ? 'badge-warn' : 'badge-ok'}`}>
                      {c.severity}
                    </span>
                    <div style={{ flex: 1 }}>
                      <strong style={{ fontSize: 12.5 }}>{c.band} ({c.freq_range})</strong> — score <span className="mono">{c.overlap_score.toFixed(2)}</span> @ <span className="mono">{c.worst_timestamp}</span>
                      <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 2 }}>{c.suggestion}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {tab === 'artifacts' && (
        <section className="bay">
          <div className="bay-header">
            <div>
              <h2 className="bay-title"><Zap size={15} color="var(--amber)" /> Audio Artifact Scanner → Auto FIX Markers</h2>
              <p className="bay-desc">Detects digital clicks/pops, clipping, excessive sibilance (5–9 kHz), and plosive thumps (20–120 Hz).</p>
            </div>
            {findings.length > 0 && (
              <button className="btn btn-emerald btn-sm" onClick={() => void pushArtifactMarkers()}>
                <Send size={13} /> Push {findings.length} FIX Marker(s)
              </button>
            )}
          </div>
          <div className="row" style={{ marginBottom: 14 }}>
            <input className="input mono row-grow" value={artPath} onChange={(e) => setArtPath(e.target.value)} />
            <button id="scan-artifacts-btn" className="btn btn-primary btn-sm" onClick={() => void runArtifactScan()} disabled={busy}>Scan Track</button>
          </div>
          {findings.map((f, i) => (
            <div key={i} className="rev-item" style={{ marginBottom: 6 }}>
              <span className="rev-tc">{f.timestamp}</span>
              <span className={`badge ${f.severity === 'HIGH' ? 'badge-err' : 'badge-warn'}`}>{f.artifact_type}</span>
              <span className="rev-note">{f.description}</span>
            </div>
          ))}
        </section>
      )}

      {tab === 'separate' && (
        <section className="bay">
          <h2 className="bay-title" style={{ marginBottom: 8 }}>Emergency Local Stem Separator (Demucs)</h2>
          <p className="bay-desc" style={{ marginBottom: 12 }}>
            Split a 2-track beat or stereo drum bus in an isolated subprocess so RAM/VRAM is released right after completion.
          </p>
          <div className="row" style={{ marginBottom: 12 }}>
            <input className="input mono row-grow" value={sepPath} onChange={(e) => setSepPath(e.target.value)} />
            <button className="btn btn-primary btn-sm" onClick={() => void runSeparate()} disabled={busy}>Run Separation</button>
          </div>
          {sepMessage && <div className="notice">{sepMessage}</div>}
        </section>
      )}
    </div>
  );
}
