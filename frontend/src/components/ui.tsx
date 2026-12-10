import { ReactNode, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { useGroups } from '../hooks';

export function Page({ title, sub, actions, children }: { title: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <div className="page-head">
        <h1>{title}</h1>
        {sub && <span className="sub">{sub}</span>}
        <span className="spacer" />
        {actions}
      </div>
      {children}
    </div>
  );
}

export function Card({ title, sub, right, children, style }: { title?: ReactNode; sub?: ReactNode; right?: ReactNode; children: ReactNode; style?: React.CSSProperties }) {
  return (
    <div className="card" style={style}>
      {title && (
        <h3>
          {title}
          {sub && <span className="sub">{sub}</span>}
          <span className="spacer" />
          {right}
        </h3>
      )}
      {children}
    </div>
  );
}

export function Err({ msg }: { msg?: string | null }) {
  return msg ? <div className="err">{msg}</div> : null;
}

export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="tabs">
      {tabs.map(([k, l]) => (
        <button key={k} className={value === k ? 'on' : ''} onClick={() => onChange(k)}>
          {l}
        </button>
      ))}
    </div>
  );
}

export function Seg<T extends string | number>({ options, value, onChange }: { options: [T, string][]; value: T; onChange: (v: T) => void }) {
  return (
    <span className="seg">
      {options.map(([k, l]) => (
        <button key={String(k)} className={value === k ? 'on' : ''} onClick={() => onChange(k)}>
          {l}
        </button>
      ))}
    </span>
  );
}

export function GroupSelect({ value, onChange, allowEmpty, label = 'Group' }: { value: string; onChange: (v: string) => void; allowEmpty?: boolean; label?: string }) {
  const g = useGroups();
  return (
    <label className="f">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {allowEmpty && <option value="">All</option>}
        {(g?.groups || [{ name: value, count: 0, custom: false }]).map((x) => (
          <option key={x.name} value={x.name}>
            {x.name} {x.count ? `(${x.count})` : ''}
          </option>
        ))}
        {g?.sectors?.map((s) => (
          <option key={'s' + s} value={s}>
            Sector: {s}
          </option>
        ))}
      </select>
    </label>
  );
}

export const TFS: [string, string][] = [
  ['1m', '1m'],
  ['3m', '3m'],
  ['5m', '5m'],
  ['10m', '10m'],
  ['15m', '15m'],
  ['25m', '25m'],
  ['30m', '30m'],
  ['60m', '60m'],
  ['75m', '75m'],
  ['125m', '125m'],
  ['D', 'Daily'],
  ['W', 'Weekly'],
  ['M', 'Monthly'],
];

export function TfSelect({ value, onChange, intradayOnly, label = 'Timeframe' }: { value: string; onChange: (v: string) => void; intradayOnly?: boolean; label?: string }) {
  return (
    <label className="f">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {TFS.filter(([k]) => !intradayOnly || k.endsWith('m')).map(([k, l]) => (
          <option key={k} value={k}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

export function SymbolSearch({ onPick, placeholder = 'Search symbol…', autoNav }: { onPick?: (s: string) => void; placeholder?: string; autoNav?: boolean }) {
  const [q, setQ] = useState('');
  const [res, setRes] = useState<any[]>([]);
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const nav = useNavigate();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!q) {
      setRes([]);
      return;
    }
    const t = setTimeout(() => api.get('/search', { q, limit: 15 }).then((d) => setRes(d.results)).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    const h = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, []);
  const pick = (s: string) => {
    setQ('');
    setOpen(false);
    if (onPick) onPick(s);
    if (autoNav) nav('/chart?symbol=' + encodeURIComponent(s));
  };
  return (
    <div className="search" ref={box}>
      <input
        value={q}
        placeholder={placeholder}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setHi(0);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') setHi((h) => Math.min(h + 1, res.length - 1));
          if (e.key === 'ArrowUp') setHi((h) => Math.max(h - 1, 0));
          if (e.key === 'Enter') {
            if (res[hi]) pick(res[hi].symbol);
            else if (q.trim()) pick(q.trim().toUpperCase());
          }
          if (e.key === 'Escape') setOpen(false);
        }}
      />
      {open && res.length > 0 && (
        <div className="dd">
          {res.map((r, i) => (
            <div key={r.symbol} className={i === hi ? 'on' : ''} onMouseDown={() => pick(r.symbol)}>
              <span>
                <b>{r.symbol}</b> <span className="muted small">{r.name}</span>
              </span>
              <span className="badge">{r.type}{r.fno ? ' · F&O' : ''}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SymLink({ s }: { s: string }) {
  const nav = useNavigate();
  return (
    <a
      href={'/chart?symbol=' + encodeURIComponent(s)}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        nav('/chart?symbol=' + encodeURIComponent(s));
      }}
    >
      {s}
    </a>
  );
}

export function Kpi({ label, value, sub, cls }: { label: string; value: ReactNode; sub?: ReactNode; cls?: string }) {
  return (
    <div className="kpi">
      <div className="l">{label}</div>
      <div className={'v ' + (cls || '')}>{value}</div>
      {sub && <div className="s muted">{sub}</div>}
    </div>
  );
}

export function Num({ label, value, onChange, step, width, min }: { label: string; value: number; onChange: (v: number) => void; step?: number; width?: number; min?: number }) {
  return (
    <label className="f">
      {label}
      <input type="number" value={Number.isFinite(value) ? value : ''} step={step ?? 'any'} min={min} style={width ? { width } : undefined} onChange={(e) => onChange(e.target.value === '' ? NaN : Number(e.target.value))} />
    </label>
  );
}

export function Txt({ label, value, onChange, width, placeholder }: { label: string; value: string; onChange: (v: string) => void; width?: number; placeholder?: string }) {
  return (
    <label className="f">
      {label}
      <input value={value} placeholder={placeholder} style={width ? { width } : undefined} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export function Sel({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: (string | [string, string])[] }) {
  return (
    <label className="f">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => {
          const [k, l] = Array.isArray(o) ? o : [o, o];
          return (
            <option key={k} value={k}>
              {l}
            </option>
          );
        })}
      </select>
    </label>
  );
}
