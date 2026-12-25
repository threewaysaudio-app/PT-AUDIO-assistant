import { useState } from 'react';
import { Command, Play, Terminal, X } from 'lucide-react';
import { apiFetch } from '../api';
import type { CopilotPlan } from '../types';

interface Props {
  open: boolean;
  onClose: () => void;
  onExecuted: (message: string, ok: boolean) => void;
}

export function CopilotModal({ open, onClose, onExecuted }: Props) {
  const [prompt, setPrompt] = useState('');
  const [useLlm, setUseLlm] = useState(false);
  const [plan, setPlan] = useState<CopilotPlan | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!open) return null;

  async function runDryPlan() {
    if (!prompt.trim()) return;
    setBusy(true);
    setErr(null);
    setLogs([]);
    try {
      const p = await apiFetch<CopilotPlan>('/api/ai/copilot/plan', {
        method: 'POST',
        body: JSON.stringify({ prompt, use_llm: useLlm }),
      });
      setPlan(p);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function confirmExecute() {
    if (!plan) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await apiFetch<{ executed: number; failed: number; logs: string[] }>(
        '/api/ai/copilot/execute',
        { method: 'POST', body: JSON.stringify({ plan_id: plan.plan_id }) },
      );
      setLogs(res.logs);
      onExecuted(`Executed ${res.executed} command(s) in Pro Tools`, res.failed === 0);
      if (res.failed === 0) {
        setPlan(null);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Pro Tools AI Co-Pilot">
      <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
        <div className="bay-header" style={{ padding: '14px 18px', borderBottom: '1px solid var(--hairline)', marginBottom: 0 }}>
          <div className="bay-title">
            <Command size={16} color="var(--amber)" />
            Natural-Language Co-Pilot (Dry-Run Guard)
          </div>
          <button id="copilot-close-btn" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          <div className="row" style={{ marginBottom: 10 }}>
            <input
              id="copilot-input"
              className="input row-grow"
              placeholder='Try: "Solo drums and bass", "Hide empty tracks", "Mute bgv", "Loop Chorus 1"'
              value={prompt}
              autoFocus
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void runDryPlan();
              }}
            />
            <button id="copilot-plan-btn" className="btn btn-primary" onClick={() => void runDryPlan()} disabled={busy || !prompt.trim()}>
              <Terminal size={14} /> Preview Plan
            </button>
          </div>

          <div className="row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
            <label className="check-label">
              <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
              Use local Ollama LLM fallback
            </label>
            <div className="row" style={{ gap: 6 }}>
              {['Solo drums and bass', 'Hide empty tracks', 'Mute bgv', 'Loop Chorus 1'].map((ex) => (
                <button key={ex} className="btn btn-sm btn-ghost" onClick={() => setPrompt(ex)}>
                  {ex}
                </button>
              ))}
            </div>
          </div>

          {err && <div className="notice err">{err}</div>}

          {plan && (
            <div className="bay" style={{ marginBottom: 12, background: 'var(--bg-input)' }}>
              <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
                <strong style={{ fontSize: 13 }}>{plan.summary}</strong>
                <span className="badge badge-info">{plan.planner_tier}</span>
              </div>
              {plan.warnings.map((w, i) => (
                <div key={i} className="notice warn" style={{ marginBottom: 8 }}>{w}</div>
              ))}
              {plan.actions.map((a, i) => (
                <div key={i} className="diff-item">
                  <span className="badge badge-warn" style={{ marginRight: 8 }}>{a.action_type}</span>
                  {a.description}
                </div>
              ))}
              {plan.actions.length > 0 && (
                <div className="row" style={{ marginTop: 12, justifyContent: 'flex-end' }}>
                  <button className="btn btn-sm" onClick={() => setPlan(null)}>Cancel</button>
                  <button id="copilot-execute-btn" className="btn btn-primary btn-sm" onClick={() => void confirmExecute()} disabled={busy}>
                    <Play size={13} /> Execute in Pro Tools
                  </button>
                </div>
              )}
            </div>
          )}

          {logs.length > 0 && (
            <div className="code-block">{logs.join('\n')}</div>
          )}
        </div>
      </div>
    </div>
  );
}
