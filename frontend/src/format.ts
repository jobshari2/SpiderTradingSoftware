export const nf = (v: any, d = 2) => {
  if (v === null || v === undefined || v === '' || Number.isNaN(v)) return '–';
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return n.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
};
export const pct = (v: any, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? '–' : `${Number(v) > 0 ? '+' : ''}${nf(v, d)}%`);
export const cls = (v: any) => (v === null || v === undefined ? '' : Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : '');
export const big = (v: any) => {
  if (v === null || v === undefined) return '–';
  const n = Number(v);
  const a = Math.abs(n);
  if (a >= 1e7) return (n / 1e7).toFixed(2) + ' Cr';
  if (a >= 1e5) return (n / 1e5).toFixed(2) + ' L';
  if (a >= 1e3) return (n / 1e3).toFixed(1) + ' K';
  return n.toFixed(0);
};
export const ts = (sec: number) => {
  const d = new Date(sec * 1000);
  return d.toISOString().replace('T', ' ').slice(0, 16);
};
export const tsDate = (sec: number) => new Date(sec * 1000).toISOString().slice(0, 10);
/** Background colour for a value in [-1, 1] (red → transparent → green). */
export const heat = (x: number) => {
  const v = Math.max(-1, Math.min(1, x));
  return v >= 0 ? `rgba(34,197,94,${0.12 + v * 0.55})` : `rgba(244,63,94,${0.12 + -v * 0.55})`;
};
export const biasBadge = (b: string) => (b === 'bull' ? 'green' : b === 'bear' ? 'red' : 'blue');
export const today = () => new Date().toISOString().slice(0, 10);
export const daysAgo = (n: number) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
export function downloadCsv(name: string, rows: any[], cols?: string[]) {
  if (!rows.length) return;
  const keys = cols || Object.keys(rows[0]).filter((k) => typeof rows[0][k] !== 'object');
  const esc = (v: any) => (v === null || v === undefined ? '' : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const csv = [keys.join(','), ...rows.map((r) => keys.map((k) => esc(r[k])).join(','))].join('\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
  a.download = name + '.csv';
  a.click();
}
