export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const CATEGORIES = [
  'DRUMS',
  'BASS',
  'GUITARS',
  'KEYS_SYNTH',
  'FX',
  'VOCALS_LEAD',
  'VOCALS_BGV',
  'REFERENCE',
  'OTHER',
] as const;

export function flagBadgeClass(flag: string): string {
  if (flag === 'CLIPPING' || flag === 'PHASE_INV' || flag === 'SR_MISMATCH') return 'badge-err';
  if (flag === 'DUAL_MONO' || flag === 'LEN_MISMATCH' || flag === 'DC_OFFSET') return 'badge-warn';
  if (flag === 'SILENT') return 'badge-info';
  return '';
}
