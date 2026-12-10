import { useMemo, useState } from 'react';
import { nf } from '../format';

type LineDef = { name: string; ys: (number | null)[]; color: string; dashed?: boolean; fillZero?: boolean };
type BarDef = { name: string; ys: number[]; color: string };

/** Lightweight SVG chart with a numeric x axis: lines and/or grouped bars, hover read-out. */
export default function SvgChart({
  xs,
  lines = [],
  bars = [],
  height = 300,
  vlines = [],
  xfmt = (x: number) => nf(x, 0),
  yfmt = (y: number) => nf(y, 0),
  zeroLine = true,
}: {
  xs: number[];
  lines?: LineDef[];
  bars?: BarDef[];
  height?: number;
  vlines?: { x: number; color: string; label?: string }[];
  xfmt?: (x: number) => string;
  yfmt?: (y: number) => string;
  zeroLine?: boolean;
}) {
  const W = 1000;
  const H = height;
  const pad = { l: 64, r: 16, t: 14, b: 26 };
  const [hover, setHover] = useState<number | null>(null);
  const { x0, x1, y0, y1 } = useMemo(() => {
    const all: number[] = [];
    lines.forEach((l) => l.ys.forEach((y) => y !== null && Number.isFinite(y) && all.push(y as number)));
    bars.forEach((b) => b.ys.forEach((y) => Number.isFinite(y) && all.push(y)));
    if (zeroLine || bars.length) all.push(0);
    let lo = Math.min(...all);
    let hi = Math.max(...all);
    if (!Number.isFinite(lo)) {
      lo = 0;
      hi = 1;
    }
    if (lo === hi) hi = lo + 1;
    const m = (hi - lo) * 0.06;
    return { x0: Math.min(...xs), x1: Math.max(...xs), y0: lo - m, y1: hi + m };
  }, [xs, lines, bars, zeroLine]);
  if (!xs.length) return <div className="muted">No data</div>;
  const sx = (x: number) => pad.l + ((x - x0) / (x1 - x0 || 1)) * (W - pad.l - pad.r);
  const sy = (y: number) => pad.t + (1 - (y - y0) / (y1 - y0)) * (H - pad.t - pad.b);
  const ticksY = Array.from({ length: 5 }, (_, i) => y0 + ((y1 - y0) * i) / 4);
  const ticksX = Array.from({ length: 7 }, (_, i) => x0 + ((x1 - x0) * i) / 6);
  const bw = bars.length ? Math.max(1, ((W - pad.l - pad.r) / xs.length) * 0.8) / bars.length : 0;
  return (
    <div style={{ position: 'relative' }}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ width: '100%', height, background: '#0b1424', borderRadius: 6, border: '1px solid #1e2b45' }}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * W;
          let best = 0;
          let bd = Infinity;
          xs.forEach((x, i) => {
            const d = Math.abs(sx(x) - px);
            if (d < bd) {
              bd = d;
              best = i;
            }
          });
          setHover(best);
        }}
        onMouseLeave={() => setHover(null)}
      >
        {ticksY.map((y, i) => (
          <g key={i}>
            <line x1={pad.l} x2={W - pad.r} y1={sy(y)} y2={sy(y)} stroke="#132038" />
            <text x={pad.l - 6} y={sy(y) + 4} fill="#8191a9" fontSize="11" textAnchor="end">
              {yfmt(y)}
            </text>
          </g>
        ))}
        {ticksX.map((x, i) => (
          <text key={i} x={sx(x)} y={H - 8} fill="#8191a9" fontSize="11" textAnchor="middle">
            {xfmt(x)}
          </text>
        ))}
        {zeroLine && y0 < 0 && y1 > 0 && <line x1={pad.l} x2={W - pad.r} y1={sy(0)} y2={sy(0)} stroke="#475569" strokeDasharray="4 3" />}
        {bars.map((b, bi) =>
          b.ys.map((y, i) => (
            <rect key={bi + '-' + i} x={sx(xs[i]) - (bw * bars.length) / 2 + bi * bw} width={bw} y={Math.min(sy(0), sy(y))} height={Math.abs(sy(y) - sy(0))} fill={b.color} opacity={0.85} />
          )),
        )}
        {lines.map((l, li) => {
          const pts = l.ys.map((y, i) => (y === null || !Number.isFinite(y) ? null : `${sx(xs[i])},${sy(y as number)}`)).filter(Boolean);
          return (
            <g key={li}>
              {l.fillZero && (
                <>
                  <clipPath id={`cpos${li}`}>
                    <rect x={0} y={0} width={W} height={sy(0)} />
                  </clipPath>
                  <clipPath id={`cneg${li}`}>
                    <rect x={0} y={sy(0)} width={W} height={H} />
                  </clipPath>
                  <polygon points={`${sx(xs[0])},${sy(0)} ${pts.join(' ')} ${sx(xs[xs.length - 1])},${sy(0)}`} fill="#22c55e33" clipPath={`url(#cpos${li})`} />
                  <polygon points={`${sx(xs[0])},${sy(0)} ${pts.join(' ')} ${sx(xs[xs.length - 1])},${sy(0)}`} fill="#f43f5e33" clipPath={`url(#cneg${li})`} />
                </>
              )}
              <polyline points={pts.join(' ')} fill="none" stroke={l.color} strokeWidth={2} strokeDasharray={l.dashed ? '6 4' : undefined} />
            </g>
          );
        })}
        {vlines.map((v, i) => (
          <g key={i}>
            <line x1={sx(v.x)} x2={sx(v.x)} y1={pad.t} y2={H - pad.b} stroke={v.color} strokeDasharray="3 3" />
            {v.label && (
              <text x={sx(v.x) + 4} y={pad.t + 12 + (i % 3) * 13} fill={v.color} fontSize="11">
                {v.label}
              </text>
            )}
          </g>
        ))}
        {hover !== null && <line x1={sx(xs[hover])} x2={sx(xs[hover])} y1={pad.t} y2={H - pad.b} stroke="#64748b" />}
      </svg>
      {hover !== null && (
        <div style={{ position: 'absolute', top: 8, right: 12, background: '#0f1a2ee8', border: '1px solid #1e2b45', borderRadius: 6, padding: '4px 8px', fontSize: 12 }} className="mono">
          <div>
            <span className="muted">x</span> {xfmt(xs[hover])}
          </div>
          {lines.map((l) => (
            <div key={l.name} style={{ color: l.color }}>
              {l.name}: {l.ys[hover] === null ? '–' : yfmt(l.ys[hover] as number)}
            </div>
          ))}
          {bars.map((b) => (
            <div key={b.name} style={{ color: b.color }}>
              {b.name}: {yfmt(b.ys[hover])}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
