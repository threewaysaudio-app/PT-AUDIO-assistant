import { useEffect, useState } from 'react';
import { Download, Layers, Play, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../api';
import type { DeliverableSpec, DeliverablesRunResponse } from '../types';

interface Props {
  demoDir: string;
  onNotify: (msg: string, ok?: boolean) => void;
}

export function DeliverablesPage({ demoDir, onNotify }: Props) {
  const [artist, setArtist] = useState('ThreeWays');
  const [songTitle, setSongTitle] = useState('Demo Track');
  const [versionTag, setVersionTag] = useState('v1');
  const [sampleRate, setSampleRate] = useState(48000);
  const [bitDepth, setBitDepth] = useState(24);
  const [sourceStemsDir, setSourceStemsDir] = useState(demoDir);
  const [runNullTest, setRunNullTest] = useState(true);
  const [genMp3, setGenMp3] = useState(true);
  const [specs, setSpecs] = useState<DeliverableSpec[]>([]);
  const [result, setResult] = useState<DeliverablesRunResponse | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void apiFetch<{ deliverables: DeliverableSpec[] }>('/api/deliverables/presets')
      .then((res) => setSpecs(res.deliverables))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!sourceStemsDir && demoDir) setSourceStemsDir(demoDir);
  }, [demoDir, sourceStemsDir]);

  function toggleSpec(id: string) {
    setSpecs((prev) => prev.map((s) => (s.id === id ? { ...s, enabled: !s.enabled } : s)));
  }

  async function runBatch() {
    setBusy(true);
    try {
      const res = await apiFetch<DeliverablesRunResponse>('/api/deliverables/run', {
        method: 'POST',
        body: JSON.stringify({
          artist,
          song_title: songTitle,
          version_tag: versionTag,
          sample_rate: sampleRate,
          bit_depth: bitDepth,
          start_marker: 'START',
          end_marker: 'END',
          source_stems_dir: sourceStemsDir || null,
          generate_mp3_preview: genMp3,
          run_null_test: runNullTest,
          deliverables: specs,
        }),
      });
      setResult(res);
      onNotify(`Exported ${res.exported_files.length} deliverable(s) & ran QC`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  const nt = result?.null_test;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Deliverables Matrix, Null Test & QC</h1>
          <p>Batch bounce alt mixes & stems, sum stems to phase-invert against Full Mix, and generate mastering QC reports.</p>
        </div>
        <button id="run-deliverables-btn" className="btn btn-primary" onClick={() => void runBatch()} disabled={busy || specs.length === 0}>
          <Play size={14} /> Run Batch Export & QC
        </button>
      </div>

      <section className="bay">
        <div className="grid-4" style={{ marginBottom: 14 }}>
          <div className="field">
            <label htmlFor="deliv-artist">Artist</label>
            <input id="deliv-artist" className="input" value={artist} onChange={(e) => setArtist(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="deliv-title">Song Title</label>
            <input id="deliv-title" className="input" value={songTitle} onChange={(e) => setSongTitle(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="deliv-ver">Version</label>
            <input id="deliv-ver" className="input mono" value={versionTag} onChange={(e) => setVersionTag(e.target.value)} />
          </div>
          <div className="row" style={{ gap: 8 }}>
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="deliv-sr">Rate</label>
              <select id="deliv-sr" className="select mono" value={sampleRate} onChange={(e) => setSampleRate(Number(e.target.value))}>
                <option value={44100}>44.1k</option>
                <option value={48000}>48k</option>
                <option value={96000}>96k</option>
              </select>
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="deliv-bd">Depth</label>
              <select id="deliv-bd" className="select mono" value={bitDepth} onChange={(e) => setBitDepth(Number(e.target.value))}>
                <option value={16}>16b</option>
                <option value={24}>24b</option>
                <option value={32}>32f</option>
              </select>
            </div>
          </div>
        </div>

        <div className="field" style={{ marginBottom: 12 }}>
          <label htmlFor="deliv-mock-src">Optional Source Stems Folder (for Mock Simulator WAV Rendering)</label>
          <input id="deliv-mock-src" className="input mono" value={sourceStemsDir} onChange={(e) => setSourceStemsDir(e.target.value)} placeholder="Leave empty in Live Pro Tools mode" />
        </div>

        <div className="row" style={{ marginBottom: 14 }}>
          <label className="check-label"><input type="checkbox" checked={runNullTest} onChange={(e) => setRunNullTest(e.target.checked)} /> Run Automated Stems Null Test</label>
          <label className="check-label"><input type="checkbox" checked={genMp3} onChange={(e) => setGenMp3(e.target.checked)} /> Generate MP3 320k preview (requires FFmpeg)</label>
        </div>

        <div className="bay-title" style={{ marginBottom: 10 }}><Layers size={14} color="var(--amber)" /> Export Matrix</div>
        <div className="grid-3">
          {specs.map((s) => (
            <label key={s.id} className="rev-item" style={{ cursor: 'pointer', padding: '9px 12px' }}>
              <div className="row" style={{ gap: 8 }}>
                <input type="checkbox" checked={s.enabled} onChange={() => toggleSpec(s.id)} style={{ accentColor: 'var(--amber)' }} />
                <span style={{ fontSize: 12.5, fontWeight: 500 }}>{s.label}</span>
              </div>
              <span className={`badge ${s.is_stem ? 'badge-info' : ''}`}>{s.is_stem ? 'STEM' : 'MIX'}</span>
            </label>
          ))}
        </div>
      </section>

      {result && (
        <>
          {nt && (
            <section className="bay">
              <div className="bay-header">
                <h2 className="bay-title">
                  <ShieldCheck size={16} color={nt.verdict === 'PASS' ? 'var(--emerald)' : nt.verdict === 'WARN' ? 'var(--amber)' : 'var(--crimson)'} />
                  Automated Stems Null Test
                </h2>
                <span className={`badge ${nt.verdict === 'PASS' ? 'badge-ok' : nt.verdict === 'WARN' ? 'badge-warn' : 'badge-err'}`}>
                  {nt.verdict}
                </span>
              </div>
              <div className="metric-row">
                <div className="metric">
                  <div className="metric-label">Residual RMS</div>
                  <div className={`metric-val ${nt.verdict === 'PASS' ? 'ok' : nt.verdict === 'WARN' ? 'warn' : 'err'}`}>
                    {nt.residual_rms_db.toFixed(1)} dB
                  </div>
                </div>
                <div className="metric">
                  <div className="metric-label">Residual Peak</div>
                  <div className="metric-val">{nt.residual_peak_db.toFixed(1)} dB</div>
                </div>
                <div className="metric">
                  <div className="metric-label">Worst Window</div>
                  <div className="metric-val">{nt.worst_timestamp}</div>
                </div>
                <div className="metric">
                  <div className="metric-label">Stems Summed</div>
                  <div className="metric-val">{nt.stem_paths.length}</div>
                </div>
              </div>
              <div className={`notice ${nt.verdict === 'PASS' ? 'ok' : nt.verdict === 'WARN' ? 'warn' : 'err'}`}>
                {nt.explanation}
              </div>
            </section>
          )}

          <section className="bay">
            <div className="bay-header">
              <div>
                <h2 className="bay-title">Pre-Mastering QC Report</h2>
                <p className="bay-desc mono" style={{ fontSize: 11.5 }}>{result.output_dir}</p>
              </div>
              <a
                className="btn btn-sm"
                href={`/api/deliverables/report?path=${encodeURIComponent(result.html_report_path)}`}
                target="_blank"
                rel="noreferrer"
                style={{ textDecoration: 'none' }}
              >
                <Download size={13} /> Open HTML Report
              </a>
            </div>
            {result.warnings.map((w, i) => (
              <div key={i} className="notice warn">{w}</div>
            ))}
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Deliverable</th>
                    <th>Format</th>
                    <th>LUFS</th>
                    <th>True Peak</th>
                    <th>Crest</th>
                    <th>Silence H/T</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {result.exported_files.map((r) => (
                    <tr key={r.filename}>
                      <td>
                        <div style={{ fontWeight: 500 }}>{r.label}</div>
                        <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>{r.filename}</div>
                      </td>
                      <td className="mono" style={{ fontSize: 11.5 }}>{(r.sample_rate / 1000).toFixed(1)}k / {r.bit_depth}</td>
                      <td className="mono">{r.integrated_lufs.toFixed(2)}</td>
                      <td className="mono" style={{ color: r.true_peak_dbtp > -1 ? 'var(--amber)' : 'var(--emerald)' }}>
                        {r.true_peak_dbtp.toFixed(2)} dBTP
                      </td>
                      <td className="mono">{r.crest_factor_db.toFixed(1)} dB</td>
                      <td className="mono">{r.head_silence_sec.toFixed(2)}s / {r.tail_silence_sec.toFixed(2)}s</td>
                      <td>
                        <span className={`badge ${r.headroom_ok ? 'badge-ok' : 'badge-warn'}`}>
                          {r.headroom_ok ? 'OK' : 'CHECK'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
