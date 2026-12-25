import { useEffect, useState } from 'react';
import { Copy, Plus, Radio, Trash2, Wifi } from 'lucide-react';
import { apiFetch, CATEGORIES } from '../api';
import type { ConnectionStatus, CustomAliasRule, ProbeReport } from '../types';

interface Props {
  status: ConnectionStatus | null;
  onStatusChanged: () => void;
  onNotify: (msg: string, ok?: boolean) => void;
}

export function DiagnosticsPage({ status, onStatusChanged, onNotify }: Props) {
  const [mode, setMode] = useState<'auto' | 'live' | 'mock'>(status?.mode || 'auto');
  const [host, setHost] = useState(status?.host || '127.0.0.1');
  const [port, setPort] = useState(status?.port || 31416);
  const [probe, setProbe] = useState<ProbeReport | null>(null);
  const [lanUrl, setLanUrl] = useState('');
  const [aliases, setAliases] = useState<CustomAliasRule[]>([]);
  const [newPat, setNewPat] = useState('');
  const [newCat, setNewCat] = useState('DRUMS');
  const [newPrefix, setNewPrefix] = useState('DR_');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void apiFetch<{ lan_url: string }>('/api/connection/network')
      .then((n) => setLanUrl(n.lan_url))
      .catch(() => undefined);
    void loadAliases();
  }, []);

  async function loadAliases() {
    const res = await apiFetch<{ rules: CustomAliasRule[] }>('/api/connection/aliases');
    setAliases(res.rules);
  }

  async function saveConfig() {
    setBusy(true);
    try {
      await apiFetch('/api/connection/config', {
        method: 'POST',
        body: JSON.stringify({ mode, host, port }),
      });
      onStatusChanged();
      onNotify(`Switched PTSL mode to ${mode.toUpperCase()}`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function runProbe() {
    setBusy(true);
    try {
      const r = await apiFetch<ProbeReport>('/api/connection/probe', { method: 'POST' });
      setProbe(r);
      onNotify(`Probe complete: ${r.passed} passed, ${r.failed} failed`, r.failed === 0);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : String(e), false);
    } finally {
      setBusy(false);
    }
  }

  async function addAlias() {
    if (!newPat.trim()) return;
    await apiFetch('/api/connection/aliases', {
      method: 'POST',
      body: JSON.stringify({ pattern: newPat, category: newCat, canonical_prefix: newPrefix, notes: '' }),
    });
    setNewPat('');
    await loadAliases();
    onNotify(`Saved custom alias "${newPat}"`);
  }

  async function deleteAlias(id?: number) {
    if (!id) return;
    await apiFetch(`/api/connection/aliases/${id}`, { method: 'DELETE' });
    await loadAliases();
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>PTSL 2026.11 Diagnostics & Settings</h1>
          <p>Verify live Pro Tools gRPC connectivity via py-ptsl (no Avid SDK license required) and manage studio aliases.</p>
        </div>
        <button id="diag-probe-btn" className="btn btn-primary" onClick={() => void runProbe()} disabled={busy}>
          <Radio size={15} /> Run Live PTSL Probe
        </button>
      </div>

      <div className="grid-2">
        <section className="bay">
          <h2 className="bay-title" style={{ marginBottom: 12 }}>Pro Tools PTSL Connection</h2>
          <div className="grid-3" style={{ marginBottom: 12 }}>
            <div className="field">
              <label>Mode</label>
              <select className="select" value={mode} onChange={(e) => setMode(e.target.value as 'auto' | 'live' | 'mock')}>
                <option value="auto">Auto (Live → Mock)</option>
                <option value="live">Live Only</option>
                <option value="mock">Mock Simulator</option>
              </select>
            </div>
            <div className="field">
              <label>Host</label>
              <input className="input mono" value={host} onChange={(e) => setHost(e.target.value)} />
            </div>
            <div className="field">
              <label>Port</label>
              <input className="input mono" type="number" value={port} onChange={(e) => setPort(Number(e.target.value))} />
            </div>
          </div>
          <button className="btn btn-sm" onClick={() => void saveConfig()} disabled={busy}>Apply Connection Settings</button>
          {status?.notes && <div className="notice" style={{ marginTop: 12, marginBottom: 0 }}>{status.notes}</div>}
        </section>

        <section className="bay">
          <h2 className="bay-title" style={{ marginBottom: 10 }}><Wifi size={15} color="var(--emerald)" /> Studio iPad / LAN Access</h2>
          <p className="bay-desc" style={{ marginBottom: 10 }}>
            Open this URL on an iPad or phone connected to the same studio Wi-Fi to use the A/B deck and revision checklist remotely.
          </p>
          <div className="row">
            <input className="input mono row-grow" readOnly value={lanUrl || 'http://127.0.0.1:8765'} />
            <button
              className="btn btn-sm"
              onClick={() => {
                void navigator.clipboard.writeText(lanUrl);
                onNotify('Copied LAN URL');
              }}
            >
              <Copy size={13} /> Copy
            </button>
          </div>
        </section>
      </div>

      {probe && (
        <section className="bay">
          <div className="bay-header">
            <h2 className="bay-title">Probe Report — {probe.backend.toUpperCase()} ({probe.ptsl_version || 'n/a'})</h2>
            <button
              className="btn btn-sm"
              onClick={() => {
                void navigator.clipboard.writeText(JSON.stringify(probe, null, 2));
                onNotify('Copied probe JSON log');
              }}
            >
              <Copy size={13} /> Copy JSON Log
            </button>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Command</th>
                  <th>Status</th>
                  <th>Latency</th>
                  <th>Result / Diagnosis</th>
                </tr>
              </thead>
              <tbody>
                {probe.checks.map((c) => (
                  <tr key={c.command}>
                    <td className="mono">{c.command}</td>
                    <td><span className={`badge ${c.ok ? 'badge-ok' : 'badge-err'}`}>{c.ok ? 'PASS' : 'FAIL'}</span></td>
                    <td className="mono">{c.latency_ms.toFixed(2)} ms</td>
                    <td style={{ fontSize: 12 }}>
                      {c.ok ? <span className="mono">{JSON.stringify(c.value)}</span> : <span style={{ color: 'var(--crimson)' }}>{c.error} — {c.diagnosis}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="bay">
        <div className="bay-header">
          <div>
            <h2 className="bay-title">Custom Track Classification Dictionary</h2>
            <p className="bay-desc">Add Indonesian or studio-specific aliases (e.g., kendang, suling, reff vox) for Tier 1 matching.</p>
          </div>
        </div>
        <div className="row" style={{ marginBottom: 12 }}>
          <input className="input" style={{ width: 180 }} value={newPat} onChange={(e) => setNewPat(e.target.value)} placeholder="Alias keyword (e.g. ketipung)" />
          <select className="select" style={{ width: 150 }} value={newCat} onChange={(e) => setNewCat(e.target.value)}>
            {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <input className="input mono" style={{ width: 95 }} value={newPrefix} onChange={(e) => setNewPrefix(e.target.value)} placeholder="DR_" />
          <button className="btn btn-primary btn-sm" onClick={() => void addAlias()}><Plus size={13} /> Add Alias</button>
        </div>
        {aliases.length === 0 ? (
          <div className="empty-state">No custom aliases saved yet (built-in Western + Indonesian dictionary is always active).</div>
        ) : (
          <div className="rev-list">
            {aliases.map((r) => (
              <div key={r.id} className="rev-item" style={{ padding: '7px 12px' }}>
                <span className="mono" style={{ fontWeight: 600 }}>{r.pattern}</span>
                <span className="badge badge-info">{r.category}</span>
                <span className="mono" style={{ color: 'var(--text-muted)', flex: 1 }}>{r.canonical_prefix}</span>
                <button className="btn btn-sm btn-ghost btn-icon" onClick={() => void deleteAlias(r.id)} aria-label="Delete alias">
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
