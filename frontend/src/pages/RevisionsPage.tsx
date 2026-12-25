import { useEffect, useState } from 'react';
import {
  Camera,
  CheckCircle2,
  Copy,
  GitCompare,
  MessageSquare,
  Navigation,
  RotateCcw,
  Send,
  Sliders,
  Trash2,
} from 'lucide-react';
import { apiFetch } from '../api';
import type { MixSnapshot, RevisionItem, SnapshotDiff, SoloPreset } from '../types';

interface Props {
  onNotify: (msg: string, ok?: boolean) => void;
  onRefreshSession: () => void;
}

const SAMPLE_WA = `Bro revisi Mix v1 ya:
0:02 vokal agak tenggelam
0:04 snare kurang punch, 0:06 gitar kiri ada klik kecil
0:09 chorus terakhir pengen lebih gede`;

export function RevisionsPage({ onNotify, onRefreshSession }: Props) {
  const [rawText, setRawText] = useState(SAMPLE_WA);
  const [sessionLabel, setSessionLabel] = useState('Mix v1');
  const [useLlm, setUseLlm] = useState(false);
  const [items, setItems] = useState<RevisionItem[]>([]);
  const [reply, setReply] = useState('');
  const [replyLang, setReplyLang] = useState<'id' | 'en'>('id');

  const [presets, setPresets] = useState<SoloPreset[]>([]);
  const [snapshots, setSnapshots] = useState<MixSnapshot[]>([]);
  const [snapLabel, setSnapLabel] = useState('Demo Mix');
  const [snapVer, setSnapVer] = useState('v1');
  const [snapNotes, setSnapNotes] = useState('');
  const [diffFrom, setDiffFrom] = useState<number | ''>('');
  const [diffTo, setDiffTo] = useState<number | ''>('');
  const [diff, setDiff] = useState<SnapshotDiff | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void loadAll();
  }, []);

  async function loadAll() {
    try {
      const [revRes, preRes, snapRes] = await Promise.all([
        apiFetch<{ items: RevisionItem[] }>('/api/revisions'),
        apiFetch<{ presets: SoloPreset[] }>('/api/revisions/presets/solo'),
        apiFetch<{ snapshots: MixSnapshot[] }>('/api/revisions/snapshots'),
      ]);
      setItems(revRes.items);
      setPresets(preRes.presets);
      setSnapshots(snapRes.snapshots);
      if (snapRes.snapshots.length >= 2) {
        setDiffTo(snapRes.snapshots[0].id);
        setDiffFrom(snapRes.snapshots[1].id);
      }
    } catch {
      // ignore initial offline error
    }
  }

  async function parseNotes() {
    if (!rawText.trim()) return;
    setBusy(true);
    try {
      const res = await apiFetch<{ items: RevisionItem[]; count: number }>('/api/revisions/parse', {
        method: 'POST',
        body: JSON.stringify({ raw_text: rawText, session_label: sessionLabel, use_llm: useLlm, save_to_db: true }),
      });
      await loadAll();
      onNotify(`Parsed ${res.count} revision note(s)`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function pushMarkers() {
    setBusy(true);
    try {
      const res = await apiFetch<{ count: number }>('/api/revisions/push-markers', {
        method: 'POST',
        body: JSON.stringify({}),
      });
      await loadAll();
      onRefreshSession();
      onNotify(`Injected ${res.count} colored marker(s) into Pro Tools`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function toggleDone(item: RevisionItem) {
    if (!item.id) return;
    try {
      const updated = await apiFetch<RevisionItem>(`/api/revisions/${item.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ done: !item.done }),
      });
      setItems((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    }
  }

  async function jump(item: RevisionItem) {
    if (!item.id) return;
    try {
      const res = await apiFetch<{ jumped_to: string }>(`/api/revisions/${item.id}/jump`, {
        method: 'POST',
        body: JSON.stringify({ auto_play: false }),
      });
      onRefreshSession();
      onNotify(`Pro Tools located to ${res.jumped_to}`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    }
  }

  async function removeItem(id?: number | null) {
    if (!id) return;
    await apiFetch(`/api/revisions/${id}`, { method: 'DELETE' });
    setItems((prev) => prev.filter((x) => x.id !== id));
  }

  async function generateReply() {
    setBusy(true);
    try {
      const res = await apiFetch<{ reply: string }>('/api/revisions/reply', {
        method: 'POST',
        body: JSON.stringify({ session_label: sessionLabel, mix_version: 'v2', language: replyLang, use_llm: useLlm }),
      });
      setReply(res.reply);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function applyPreset(id: string) {
    try {
      const res = await apiFetch<{ preset: string; matched_tracks: string[] }>(`/api/revisions/presets/solo/${id}/apply`, {
        method: 'POST',
      });
      onRefreshSession();
      onNotify(`Applied "${res.preset}" (${res.matched_tracks.length} track(s))`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    }
  }

  async function resetDeck() {
    await apiFetch('/api/revisions/presets/reset', { method: 'POST' });
    onRefreshSession();
    onNotify('Reset solos & unmuted mix tracks');
  }

  async function createSnapshot() {
    setBusy(true);
    try {
      const snap = await apiFetch<MixSnapshot>('/api/revisions/snapshots', {
        method: 'POST',
        body: JSON.stringify({ label: snapLabel, version_tag: snapVer, notes: snapNotes }),
      });
      setSnapNotes('');
      await loadAll();
      setSnapVer((v) => {
        const m = /^v(\d+)$/i.exec(v.trim());
        return m ? `v${Number(m[1]) + 1}` : v;
      });
      onNotify(`Saved snapshot "${snap.label} (${snap.version_tag})"`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runDiff() {
    if (!diffFrom || !diffTo) return;
    try {
      const d = await apiFetch<SnapshotDiff>(`/api/revisions/snapshots/diff?from_id=${diffFrom}&to_id=${diffTo}`);
      setDiff(d);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    }
  }

  const doneCount = items.filter((i) => i.done).length;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Client Revisions, A/B Deck & Snapshots</h1>
          <p>Turn messy WhatsApp/email/CSV notes into color-coded Pro Tools markers, audition references, and diff session versions.</p>
        </div>
        <div className="badge badge-info">{doneCount} / {items.length} Done</div>
      </div>

      <div className="grid-2">
        {/* Paste & Parse */}
        <section className="bay">
          <div className="bay-header">
            <h2 className="bay-title"><MessageSquare size={15} color="var(--amber)" /> Paste Client Notes (WA / Email / CSV)</h2>
            <input
              className="input mono"
              style={{ width: 110, padding: '4px 8px', fontSize: 12 }}
              value={sessionLabel}
              onChange={(e) => setSessionLabel(e.target.value)}
            />
          </div>
          <textarea
            id="revision-paste-input"
            className="textarea"
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            placeholder="0:42 vokal kecil, 1:15 snare kurang punch..."
          />
          <div className="row" style={{ justifyContent: 'space-between', marginTop: 10 }}>
            <label className="check-label">
              <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
              Use Ollama LLM parser fallback
            </label>
            <div className="row">
              <button id="parse-revisions-btn" className="btn btn-primary btn-sm" onClick={() => void parseNotes()} disabled={busy}>
                Parse & Add Notes
              </button>
            </div>
          </div>
        </section>

        {/* Client Reply Generator */}
        <section className="bay">
          <div className="bay-header">
            <h2 className="bay-title"><Copy size={15} color="var(--amber)" /> Auto Client Reply</h2>
            <div className="row">
              <select className="select" style={{ width: 100, padding: '4px 6px', fontSize: 12 }} value={replyLang} onChange={(e) => setReplyLang(e.target.value as 'id' | 'en')}>
                <option value="id">Indonesia</option>
                <option value="en">English</option>
              </select>
              <button id="gen-reply-btn" className="btn btn-sm" onClick={() => void generateReply()} disabled={busy}>
                Generate Reply
              </button>
            </div>
          </div>
          <textarea
            id="client-reply-output"
            className="textarea"
            value={reply}
            readOnly
            placeholder="Mark revision items done and click Generate Reply..."
          />
          {reply && (
            <div className="row" style={{ justifyContent: 'flex-end', marginTop: 10 }}>
              <button
                className="btn btn-sm"
                onClick={() => {
                  void navigator.clipboard.writeText(reply);
                  onNotify('Copied client reply to clipboard');
                }}
              >
                <Copy size={13} /> Copy
              </button>
            </div>
          )}
        </section>
      </div>

      {/* Interactive Revision Checklist */}
      <section className="bay">
        <div className="bay-header">
          <div>
            <h2 className="bay-title"><CheckCircle2 size={15} color="var(--emerald)" /> Interactive Revision Checklist</h2>
            <p className="bay-desc">Click Jump to locate Pro Tools directly to the revision marker.</p>
          </div>
          <button id="push-rev-markers-btn" className="btn btn-emerald btn-sm" onClick={() => void pushMarkers()} disabled={busy || items.length === 0}>
            <Send size={13} /> Push Markers to PT
          </button>
        </div>

        {items.length === 0 ? (
          <div className="empty-state">No revisions parsed yet. Paste a WhatsApp or email message above to start.</div>
        ) : (
          <div className="rev-list">
            {items.map((item) => (
              <div key={item.id ?? `${item.timestamp_str}-${item.note}`} className={`rev-item ${item.done ? 'done' : ''}`}>
                <input
                  type="checkbox"
                  checked={item.done}
                  onChange={() => void toggleDone(item)}
                  style={{ accentColor: 'var(--emerald)', width: 16, height: 16, cursor: 'pointer' }}
                />
                <span className="rev-tc">{item.timestamp_str}</span>
                <span className={`badge ${item.category === 'EDIT_FIX' ? 'badge-err' : item.category === 'VOCAL' ? 'badge-ok' : 'badge-warn'}`}>
                  {item.category}
                </span>
                <span className="rev-note">{item.note}</span>
                {item.marker_number != null && <span className="badge badge-info">#{item.marker_number}</span>}
                <button className="btn btn-sm" onClick={() => void jump(item)}>
                  <Navigation size={12} /> Jump
                </button>
                <button className="btn btn-sm btn-ghost btn-icon" onClick={() => void removeItem(item.id)} aria-label="Delete revision">
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* iPad-Ready A/B & Solo Deck */}
      <section className="bay">
        <div className="bay-header">
          <div>
            <h2 className="bay-title"><Sliders size={15} color="var(--amber)" /> A/B & Solo-Group Touch Deck</h2>
            <p className="bay-desc">Oversized studio pads optimized for iPad or touchscreen control on LAN.</p>
          </div>
          <button className="btn btn-sm" onClick={() => void resetDeck()}>
            <RotateCcw size={13} /> Reset Mix
          </button>
        </div>
        <div className="pad-grid">
          {presets.map((p) => (
            <button key={p.id} className="pad-btn" onClick={() => void applyPreset(p.id)}>
              <strong>{p.label}</strong>
              <span>{p.mode.replace('_', ' ')}</span>
            </button>
          ))}
        </div>
      </section>

      {/* Mix Snapshots & Visual Diff */}
      <section className="bay">
        <div className="bay-header">
          <div>
            <h2 className="bay-title"><Camera size={15} color="var(--amber)" /> Mix Snapshots & Session Diff</h2>
            <p className="bay-desc">Capture session track states & markers to compare changes across mix versions.</p>
          </div>
        </div>
        <div className="row" style={{ marginBottom: 14 }}>
          <input className="input" style={{ width: 180 }} value={snapLabel} onChange={(e) => setSnapLabel(e.target.value)} placeholder="Label" />
          <input className="input mono" style={{ width: 85 }} value={snapVer} onChange={(e) => setSnapVer(e.target.value)} placeholder="v1" />
          <input className="input row-grow" value={snapNotes} onChange={(e) => setSnapNotes(e.target.value)} placeholder="Optional notes (e.g., boosted vocal 1 dB)" />
          <button id="create-snapshot-btn" className="btn btn-primary btn-sm" onClick={() => void createSnapshot()} disabled={busy}>
            <Camera size={13} /> Save Snapshot
          </button>
        </div>

        {snapshots.length > 0 && (
          <div className="row" style={{ marginBottom: 12 }}>
            <select className="select" style={{ width: 220 }} value={diffFrom} onChange={(e) => setDiffFrom(Number(e.target.value))}>
              <option value="">From snapshot...</option>
              {snapshots.map((s) => (
                <option key={s.id} value={s.id}>{s.label} ({s.version_tag}) — {s.tracks.length} trk</option>
              ))}
            </select>
            <select className="select" style={{ width: 220 }} value={diffTo} onChange={(e) => setDiffTo(Number(e.target.value))}>
              <option value="">To snapshot...</option>
              {snapshots.map((s) => (
                <option key={s.id} value={s.id}>{s.label} ({s.version_tag}) — {s.tracks.length} trk</option>
              ))}
            </select>
            <button id="diff-snapshots-btn" className="btn btn-sm" onClick={() => void runDiff()} disabled={!diffFrom || !diffTo}>
              <GitCompare size={13} /> Compare Diff
            </button>
          </div>
        )}

        {diff && (
          <div>
            <div className="notice">
              Diffing <strong>{diff.from_label}</strong> → <strong>{diff.to_label}</strong>
            </div>
            {diff.added_tracks.map((t) => <div key={`a-${t}`} className="diff-item diff-add">+ Track added: {t}</div>)}
            {diff.removed_tracks.map((t) => <div key={`r-${t}`} className="diff-item diff-rem">− Track removed: {t}</div>)}
            {diff.track_state_changes.map((c) => (
              <div key={`c-${c.track}`} className="diff-item diff-mod">
                ~ {c.track}: {Object.entries(c.changes).map(([k, v]) => `${k} ${v.from}→${v.to}`).join(', ')}
              </div>
            ))}
            {diff.added_markers.map((m) => <div key={`ma-${m.number}`} className="diff-item diff-add">+ Marker #{m.number} {m.name} @ {m.start_time}</div>)}
            {diff.removed_markers.map((m) => <div key={`mr-${m.number}`} className="diff-item diff-rem">− Marker #{m.number} {m.name}</div>)}
            {diff.added_tracks.length === 0 && diff.removed_tracks.length === 0 && diff.track_state_changes.length === 0 && diff.added_markers.length === 0 && diff.removed_markers.length === 0 && (
              <div className="notice ok">Snapshots are identical.</div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
