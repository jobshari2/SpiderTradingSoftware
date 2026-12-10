export class ApiError extends Error {}

async function handle(r: Response) {
  let body: any = null;
  try {
    body = await r.json();
  } catch {
    throw new ApiError(`HTTP ${r.status}`);
  }
  if (!r.ok || (body && typeof body === 'object' && body.error && Object.keys(body).length === 1)) {
    throw new ApiError(body?.error || `HTTP ${r.status}`);
  }
  return body;
}

export function qs(params: Record<string, any> = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  const s = p.toString();
  return s ? '?' + s : '';
}

export const api = {
  get: <T = any>(path: string, params?: Record<string, any>): Promise<T> => fetch('/api' + path + qs(params)).then(handle),
  post: <T = any>(path: string, body: any = {}): Promise<T> =>
    fetch('/api' + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(handle),
  del: <T = any>(path: string, params?: Record<string, any>): Promise<T> => fetch('/api' + path + qs(params), { method: 'DELETE' }).then(handle),
};

// ---------- shared types ----------
export type Operand = { ind?: string; params?: (number | string)[]; output?: string; tf?: string; shift?: number; value?: number; label?: string };
export type Condition = { left: Operand; op: string; right?: Operand; within?: number };
export type RuleSet = { logic: 'AND' | 'OR'; conditions: Condition[] };
export type IndicatorSpec = { name: string; label: string; params: { name: string; default: number; label: string }[]; outputs: string[]; pane: 'overlay' | 'sub' };
export type Candle = { time: number; open: number; high: number; low: number; close: number; volume?: number };
