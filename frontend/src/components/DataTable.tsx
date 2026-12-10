import { ReactNode, useMemo, useState } from 'react';
import { cls, downloadCsv, nf, pct } from '../format';

export type Col<T = any> = {
  key: string;
  label?: string;
  fmt?: 'num' | 'num0' | 'pct' | 'chg' | 'big' | 'text';
  render?: (row: T) => ReactNode;
  align?: 'r' | 'l';
  sort?: (row: T) => any;
  title?: string;
};

function cell(c: Col, r: any) {
  if (c.render) return c.render(r);
  const v = r[c.key];
  switch (c.fmt) {
    case 'num':
      return nf(v);
    case 'num0':
      return nf(v, 0);
    case 'pct':
      return <span className={cls(v)}>{pct(v)}</span>;
    case 'chg':
      return <span className={cls(v)}>{nf(v)}</span>;
    case 'big':
      return v === null || v === undefined ? '–' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 });
    default:
      return v === null || v === undefined || v === '' ? '–' : String(v);
  }
}

export default function DataTable<T = any>({
  rows,
  cols,
  onRow,
  selected,
  height,
  csv,
  empty = 'No rows',
  defaultSort,
  rowKey,
}: {
  rows: T[];
  cols: Col<T>[];
  onRow?: (r: T) => void;
  selected?: (r: T) => boolean;
  height?: 'short' | 'tall';
  csv?: string;
  empty?: string;
  defaultSort?: { key: string; dir: 1 | -1 };
  rowKey?: (r: T, i: number) => string;
}) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(defaultSort || null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const c = cols.find((x) => x.key === sort.key);
    const get = c?.sort || ((r: any) => r[sort.key]);
    return [...rows].sort((a, b) => {
      const x = get(a);
      const y = get(b);
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x > y ? 1 : -1) * sort.dir;
    });
  }, [rows, sort, cols]);
  return (
    <div>
      {csv && rows.length > 0 && (
        <div className="row" style={{ justifyContent: 'flex-end', marginBottom: 4 }}>
          <span className="muted small">{rows.length} rows</span>
          <button className="sm ghost" onClick={() => downloadCsv(csv, rows as any[])}>
            ⤓ CSV
          </button>
        </div>
      )}
      <div className={'tbl-wrap ' + (height || '')}>
        <table className="t">
          <thead>
            <tr>
              {cols.map((c) => {
                const isNum = c.align === 'r' || (c.fmt && c.fmt !== 'text');
                return (
                  <th
                    key={c.key}
                    className={isNum ? 'r' : ''}
                    title={c.title}
                    onClick={() => setSort((s) => (s && s.key === c.key ? { key: c.key, dir: (s.dir * -1) as 1 | -1 } : { key: c.key, dir: isNum ? -1 : 1 }))}
                  >
                    {c.label ?? c.key}
                    {sort?.key === c.key ? (sort.dir > 0 ? ' ▲' : ' ▼') : ''}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sorted.length === 0 && (
              <tr>
                <td colSpan={cols.length} className="muted center" style={{ padding: 16 }}>
                  {empty}
                </td>
              </tr>
            )}
            {sorted.map((r: any, i) => (
              <tr key={rowKey ? rowKey(r, i) : i} onClick={() => onRow?.(r)} style={{ cursor: onRow ? 'pointer' : undefined }} className={selected?.(r) ? 'sel' : ''}>
                {cols.map((c) => {
                  const isNum = c.align === 'r' || (c.fmt && c.fmt !== 'text');
                  return (
                    <td key={c.key} className={(isNum ? 'r num' : '') + (c.align === 'l' ? '' : '')}>
                      {cell(c, r)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
