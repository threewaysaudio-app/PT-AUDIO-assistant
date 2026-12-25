import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Command,
  FolderSearch,
  Layers,
  MessageSquare,
  Play,
  Radio,
  Redo2,
  Save,
  Sparkles,
  Square,
  Undo2,
} from 'lucide-react';
import { apiFetch } from './api';
import { CopilotModal } from './components/CopilotModal';
import { DiagnosticsPage } from './pages/DiagnosticsPage';
import { DeliverablesPage } from './pages/DeliverablesPage';
import { IngestPrepPage } from './pages/IngestPrepPage';
import { LocalAiLabPage } from './pages/LocalAiLabPage';
import { RevisionsPage } from './pages/RevisionsPage';
import type { ConnectionStatus, PageId } from './types';

export default function App() {
  const [page, setPage] = useState<PageId>('ingest');
  const [status, setStatus] = useState<ConnectionStatus | null>(null);
  const [demoDir, setDemoDir] = useState('');
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);

  const notify = useCallback((msg: string, ok = true) => {
    setToast({ msg, ok });
    window.setTimeout(() => {
      setToast((curr) => (curr?.msg === msg ? null : curr));
    }, 3600);
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const s = await apiFetch<ConnectionStatus>('/api/connection/status');
      setStatus(s);
    } catch {
      // backend still booting
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
    void apiFetch<{ demo_dir: string }>('/api/connection/network')
      .then((n) => setDemoDir(n.demo_dir))
      .catch(() => undefined);
  }, [refreshStatus]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCopilotOpen((o) => !o);
      } else if (e.key === 'Escape') {
        setCopilotOpen(false);
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  async function togglePlay() {
    try {
      await apiFetch('/api/connection/transport/play', { method: 'POST' });
      await refreshStatus();
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), false);
    }
  }

  async function saveSession() {
    try {
      await apiFetch('/api/connection/session/save', { method: 'POST' });
      notify('Session saved');
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), false);
    }
  }

  async function undoRedo(action: 'undo' | 'redo') {
    try {
      await apiFetch(`/api/connection/session/${action}`, { method: 'POST' });
      await refreshStatus();
      notify(`${action.toUpperCase()} executed`);
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), false);
    }
  }

  const isPlaying = status?.session?.transport_state === 'TS_TransportPlaying';
  const dotClass = !status?.connected ? 'off' : status.active_backend === 'live' ? 'live' : 'mock';

  const navItems: Array<{ id: PageId; label: string; icon: typeof FolderSearch }> = [
    { id: 'ingest', label: 'Ingest & Prep', icon: FolderSearch },
    { id: 'revisions', label: 'Revisions & A/B', icon: MessageSquare },
    { id: 'deliverables', label: 'Deliverables & QC', icon: Layers },
    { id: 'ai-lab', label: 'Local AI Lab', icon: Sparkles },
    { id: 'diagnostics', label: 'PTSL Diagnostics', icon: Activity },
  ];

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark"><Radio size={15} /></div>
          <div className="brand-text">
            <span className="brand-name">PT Audio Assistant</span>
            <span className="brand-sub">Music Mixing Edition</span>
          </div>
        </div>

        <div className="telemetry-strip">
          <span className={`telemetry-dot ${dotClass}`} />
          <span className="telemetry-item mono">
            <strong>{status ? (status.active_backend === 'live' ? 'LIVE' : 'MOCK') : '...'}</strong>
          </span>
          <span className="telemetry-sep" />
          <span className="telemetry-item">
            <strong>{status?.session.name || 'No Session'}</strong>
          </span>
          <span className="telemetry-sep" />
          <span className="telemetry-item mono">
            {status ? `${(status.session.sample_rate / 1000).toFixed(1)}kHz / ${status.session.bit_depth}` : '--'}
          </span>
          <span className="telemetry-sep" />
          <span className="telemetry-item mono">
            {status?.session.track_count ?? 0} trk · {status?.session.marker_count ?? 0} mkr
          </span>
          <span className="telemetry-sep" />
          <span className="telemetry-item mono" style={{ color: 'var(--amber)' }}>
            {status?.session.timeline_in || '0:00.000'}
          </span>
        </div>

        <div className="topbar-actions">
          <button id="transport-play-btn" className="btn btn-sm btn-icon" onClick={() => void togglePlay()} title="Play / Stop" aria-label="Play or Stop">
            {isPlaying ? <Square size={14} fill="currentColor" color="var(--emerald)" /> : <Play size={14} />}
          </button>
          <button className="btn btn-sm btn-icon" onClick={() => void saveSession()} title="Save Session" aria-label="Save Session">
            <Save size={14} />
          </button>
          <button className="btn btn-sm btn-icon" onClick={() => void undoRedo('undo')} title="Undo" aria-label="Undo">
            <Undo2 size={14} />
          </button>
          <button className="btn btn-sm btn-icon" onClick={() => void undoRedo('redo')} title="Redo" aria-label="Redo">
            <Redo2 size={14} />
          </button>
          <button id="open-copilot-btn" className="btn btn-sm" onClick={() => setCopilotOpen(true)}>
            <Command size={13} /> AI Bar <span className="kbd">⌘K</span>
          </button>
        </div>
      </header>

      <aside className="sidebar">
        <div className="nav-section-label">Mixing Workflow</div>
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              id={`nav-${item.id}`}
              className={`nav-btn ${page === item.id ? 'active' : ''}`}
              onClick={() => setPage(item.id)}
            >
              <Icon size={16} />
              <span>{item.label}</span>
            </button>
          );
        })}

        <div className="sidebar-footer">
          <strong>PTSL Target</strong>
          Pro Tools 2026.11 via <span className="mono">py-ptsl</span>
          <br />
          <span className="mono">{status?.host || '127.0.0.1'}:{status?.port || 31416}</span>
        </div>
      </aside>

      <main className="workspace">
        {page === 'ingest' && (
          <IngestPrepPage demoDir={demoDir} onNotify={notify} onRefreshSession={() => void refreshStatus()} />
        )}
        {page === 'revisions' && (
          <RevisionsPage onNotify={notify} onRefreshSession={() => void refreshStatus()} />
        )}
        {page === 'deliverables' && <DeliverablesPage demoDir={demoDir} onNotify={notify} />}
        {page === 'ai-lab' && (
          <LocalAiLabPage demoDir={demoDir} onNotify={notify} onRefreshSession={() => void refreshStatus()} />
        )}
        {page === 'diagnostics' && (
          <DiagnosticsPage status={status} onStatusChanged={() => void refreshStatus()} onNotify={notify} />
        )}
      </main>

      <CopilotModal
        open={copilotOpen}
        onClose={() => setCopilotOpen(false)}
        onExecuted={(msg, ok) => {
          notify(msg, ok);
          void refreshStatus();
        }}
      />

      {toast && (
        <div className={`toast ${toast.ok ? 'ok' : 'err'}`} role="status">
          {toast.msg}
        </div>
      )}
    </div>
  );
}
