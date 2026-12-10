import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import PriceChart, { Ind, Marker, PLine, Poly, Seg } from '../components/PriceChart';
import { Card, Err, Page, Sel, SymbolSearch, TfSelect } from '../components/ui';
import { biasBadge, cls, nf, pct, tsDate } from '../format';
import { useIndicators, useStored } from '../hooks';

const TYPES: [string, string][] = [
  ['candles', 'Candles'],
  ['heikin', 'Heikin-Ashi'],
  ['renko', 'Renko'],
  ['linebreak', 'Line break'],
  ['kagi', 'Kagi'],
  ['pnf', 'Point & Figure'],
  ['darvas', 'Darvas boxes'],
];
const OVERLAYS: [string, string][] = [
  ['trendlines', 'Auto trendlines'],
  ['sr', 'Auto S/R'],
  ['zones', 'Supply/Demand'],
  ['patterns', 'Chart & harmonic patterns'],
  ['zigzag', 'Zig-zag'],
  ['candles', 'Candle patterns'],
  ['numerical', 'Numerical turns'],
  ['pivots', 'Pivots + CPR'],
];

function PnF({ cols, box }: { cols: any[]; box: number }) {
  if (!cols.length) return <div className="muted">No columns</div>;
  const hi = Math.max(...cols.map((c) => c.high));
  const lo = Math.min(...cols.map((c) => c.low));
  const rows = Math.min(80, Math.round((hi - lo) / box) + 1);
  const levels = Array.from({ length: rows }, (_, i) => hi - i * box);
  return (
    <div style={{ overflow: 'auto', maxHeight: 560, border: '1px solid var(--border)', borderRadius: 6, padding: 6, background: '#0b1424' }}>
      <table className="pnf" style={{ borderCollapse: 'collapse' }}>
        <tbody>
          {levels.map((lv) => (
            <tr key={lv}>
              <td className="muted" style={{ paddingRight: 6, textAlign: 'right' }}>
                {nf(lv)}
              </td>
              {cols.map((c, j) => {
                const on = lv <= c.high + 1e-6 && lv >= c.low - 1e-6;
                return (
                  <td key={j} style={{ width: 12, textAlign: 'center', color: c.type === 'X' ? 'var(--green)' : 'var(--red)' }}>
                    {on ? c.type : ''}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Charts() {
  const [sp, setSp] = useSearchParams();
  const symbol = (sp.get('symbol') || 'NIFTY').toUpperCase();
  const [tf, setTf] = useStored('chart.tf', 'D');
  const [type, setType] = useStored('chart.type', 'candles');
  const [boxPct, setBoxPct] = useState(0);
  const [reversal, setReversal] = useState(3);
  const [lines, setLines] = useState(3);
  const [kagiPct, setKagiPct] = useState(1);
  const [inds, setInds] = useStored<{ name: string; params: number[] }[]>('chart.inds', [
    { name: 'EMA', params: [20] },
    { name: 'EMA', params: [50] },
  ]);
  const [ovl, setOvl] = useStored<string[]>('chart.ovl', ['trendlines', 'sr']);
  const [addName, setAddName] = useState('RSI');
  const cat = useIndicators();
  const [data, setData] = useState<any>(null);
  const [indData, setIndData] = useState<Ind[]>([]);
  const [ov, setOv] = useState<any>({});
  const [err, setErr] = useState('');
  const [tick, setTick] = useState(0);
  const intraday = tf.endsWith('m');

  useEffect(() => {
    const t = setInterval(() => !document.hidden && setTick((x) => x + 1), intraday ? 5000 : 30000);
    return () => clearInterval(t);
  }, [intraday]);

  useEffect(() => {
    let alive = true;
    const p: any = { symbol, tf, lookback: intraday ? 600 : 400, type };
    if (type === 'renko' || type === 'pnf') p.box_pct = boxPct || 0;
    if (type === 'pnf') p.reversal = reversal;
    if (type === 'linebreak') p.lines = lines;
    if (type === 'kagi') p.kagi_pct = kagiPct;
    api
      .get('/chart', p)
      .then((d) => {
        if (!alive) return;
        setData(d);
        setErr(d.error || '');
      })
      .catch((e) => alive && setErr(e.message));
    if (type === 'candles' || type === 'heikin' || type === 'darvas') {
      api
        .post('/chart/indicators', { symbol, tf, lookback: p.lookback, indicators: inds })
        .then((d) => alive && setIndData(d.indicators))
        .catch(() => {});
      if (ovl.length)
        api
          .get('/chart/overlays', { symbol, tf, lookback: p.lookback, items: ovl.join(',') })
          .then((d) => alive && setOv(d))
          .catch(() => {});
      else setOv({});
    } else {
      setIndData([]);
      setOv({});
    }
    return () => {
      alive = false;
    };
  }, [symbol, tf, type, boxPct, reversal, lines, kagiPct, JSON.stringify(inds), ovl.join(','), tick]);

  const { markers, priceLines, segments, polylines } = useMemo(() => {
    const markers: Marker[] = [];
    const priceLines: PLine[] = [];
    const segments: Seg[] = [];
    const polylines: Poly[] = [];
    const lastClose = data?.candles?.length ? data.candles[data.candles.length - 1].close : 0;
    const near = (px: number, pctAway: number) => !lastClose || Math.abs(px / lastClose - 1) * 100 <= pctAway;
    for (const t of (ov.trendlines || []).filter((t: any) => near(t.current, 10))) {
      const color = t.kind === 'support' ? '#22c55e' : '#f43f5e';
      segments.push({ p1: t.p1, p2: t.end, color, width: 2, style: t.status === 'broken' ? 'dotted' : 'solid' });
    }
    const srNear = [...(ov.sr || [])].sort((a: any, b: any) => Math.abs(a.distance_pct) - Math.abs(b.distance_pct)).slice(0, 6);
    for (const s of srNear) priceLines.push({ price: s.price, color: s.kind === 'support' ? '#16a34a' : '#e11d48', title: `${s.kind === 'support' ? 'S' : 'R'} ×${s.touches}`, style: 'dotted' });
    for (const z of ov.zones || []) {
      const color = z.kind === 'demand' ? '#22c55eaa' : '#f43f5eaa';
      segments.push({ p1: { time: z.start, price: z.top }, p2: { time: z.end, price: z.top }, color, width: 1 });
      segments.push({ p1: { time: z.start, price: z.bottom }, p2: { time: z.end, price: z.bottom }, color, width: 1 });
    }
    for (const p of ov.patterns || []) {
      const color = p.bias === 'bull' ? '#22d3ee' : p.bias === 'bear' ? '#f59e0b' : '#a78bfa';
      if (p.points?.length > 1) polylines.push({ points: p.points.map((x: any) => ({ time: x.time, value: x.price })), color, width: 2 });
      if (p.upper) segments.push({ p1: p.upper[0], p2: p.upper[1], color, style: 'dashed' });
      if (p.lower) segments.push({ p1: p.lower[0], p2: p.lower[1], color, style: 'dashed' });
      if (p.points?.length) markers.push({ time: p.points[p.points.length - 1].time, position: p.bias === 'bear' ? 'aboveBar' : 'belowBar', color, shape: 'square', text: p.pattern });
      if (p.target) priceLines.push({ price: p.target, color, title: `${p.pattern} tgt`, style: 'dotted' });
    }
    if (ov.zigzag?.length) polylines.push({ points: ov.zigzag, color: '#94a3b8', width: 1, style: 'dashed' });
    for (const c of ov.candles || []) markers.push({ time: c.time, position: c.bias === 'bear' ? 'aboveBar' : 'belowBar', color: c.bias === 'bull' ? '#22c55e' : c.bias === 'bear' ? '#f43f5e' : '#94a3b8', shape: c.bias === 'bear' ? 'arrowDown' : 'arrowUp', text: c.pattern.replace(/_/g, ' ').toLowerCase() });
    for (const n of ov.numerical || []) markers.push({ time: n.time, position: n.bias === 'bear' ? 'aboveBar' : 'belowBar', color: '#facc15', shape: 'circle', text: '.' + n.ending.split('.')[1] });
    if (ov.pivots?.levels) {
      const lv = ov.pivots.next_levels || ov.pivots.levels;
      for (const [k, v] of Object.entries(lv)) priceLines.push({ price: v as number, color: k === 'P' ? '#f59e0b' : k === 'TC' || k === 'BC' ? '#a78bfa' : k.startsWith('R') ? '#fb7185' : '#4ade80', title: k, style: 'dashed' });
    }
    if (data?.boxes) {
      for (const b of data.boxes) {
        const color = b.status === 'breakout' ? '#22c55e' : b.status === 'breakdown' ? '#f43f5e' : '#22d3ee';
        segments.push({ p1: { time: b.start, price: b.top }, p2: { time: b.end, price: b.top }, color, width: 2 });
        segments.push({ p1: { time: b.start, price: b.bottom }, p2: { time: b.end, price: b.bottom }, color, width: 2 });
      }
    }
    return { markers, priceLines, segments, polylines };
  }, [ov, data]);

  const synthetic = data?.synthetic;
  const candles = type === 'renko' || type === 'linebreak' ? data?.bars : data?.candles;
  const realTimes = useMemo(() => {
    const m: Record<number, number> = {};
    (data?.bars || data?.line || []).forEach((b: any) => b.real_time && (m[b.time] = b.real_time));
    return m;
  }, [data]);
  const kagiLine = useMemo(() => {
    if (type !== 'kagi' || !data?.line) return undefined;
    return data.line.map((p: any, i: number) => ({ time: p.time, value: p.value, color: i === 0 ? '#22c55e' : data.segments[i - 1]?.yang ? '#22c55e' : '#f43f5e' }));
  }, [data, type]);
  const q = data?.quote;
  const specs = cat?.indicators || [];

  return (
    <Page
      title={`${symbol}`}
      sub={
        q ? (
          <span>
            {data?.name} · <b className="mono">{nf(q.ltp)}</b> <span className={cls(q.chg_pct)}>{pct(q.chg_pct)}</span> · O {nf(q.open)} H {nf(q.high)} L {nf(q.low)}
          </span>
        ) : (
          data?.name
        )
      }
      actions={<SymbolSearch onPick={(s) => setSp({ symbol: s })} placeholder="Change symbol…" />}
    >
      <div className="toolbar">
        <TfSelect value={tf} onChange={setTf} />
        <Sel label="Chart type" value={type} onChange={setType} options={TYPES} />
        {(type === 'renko' || type === 'pnf') && (
          <label className="f">
            Box % (0 = ATR)
            <input type="number" step="0.1" value={boxPct} onChange={(e) => setBoxPct(Number(e.target.value))} />
          </label>
        )}
        {type === 'pnf' && (
          <label className="f">
            Reversal boxes
            <input type="number" value={reversal} onChange={(e) => setReversal(Number(e.target.value))} />
          </label>
        )}
        {type === 'linebreak' && (
          <label className="f">
            Lines
            <input type="number" value={lines} onChange={(e) => setLines(Number(e.target.value))} />
          </label>
        )}
        {type === 'kagi' && (
          <label className="f">
            Reversal %
            <input type="number" step="0.1" value={kagiPct} onChange={(e) => setKagiPct(Number(e.target.value))} />
          </label>
        )}
        <span className="spacer" />
        {(type === 'candles' || type === 'heikin' || type === 'darvas') && (
          <>
            <label className="f">
              Add indicator
              <span className="row">
                <select value={addName} onChange={(e) => setAddName(e.target.value)}>
                  {specs
                    .filter((s) => s.name !== 'PRICE')
                    .map((s) => (
                      <option key={s.name} value={s.name}>
                        {s.label}
                      </option>
                    ))}
                </select>
                <button
                  onClick={() => {
                    const sp = specs.find((s) => s.name === addName);
                    setInds([...inds, { name: addName, params: sp ? sp.params.map((p: any) => p.default) : [] }]);
                  }}
                >
                  Add
                </button>
              </span>
            </label>
          </>
        )}
      </div>
      {(type === 'candles' || type === 'heikin' || type === 'darvas') && (
        <div className="row" style={{ marginBottom: 8 }}>
          <div className="chips">
            {inds.map((i, k) => {
              const sp = specs.find((s) => s.name === i.name);
              return (
                <span className="chip" key={k}>
                  {i.name}
                  {sp?.params.map((p: any, j: number) => (
                    <input
                      key={j}
                      type="number"
                      title={p.label}
                      style={{ width: 46, padding: '0 3px' }}
                      value={i.params[j] ?? p.default}
                      onChange={(e) => setInds(inds.map((x, m) => (m === k ? { ...x, params: x.params.map((v, n) => (n === j ? Number(e.target.value) : v)) } : x)))}
                    />
                  ))}
                  <button onClick={() => setInds(inds.filter((_, m) => m !== k))}>✕</button>
                </span>
              );
            })}
          </div>
          <span className="spacer" />
          {OVERLAYS.map(([k, l]) => (
            <label key={k} className="row small">
              <input type="checkbox" checked={ovl.includes(k)} onChange={(e) => setOvl(e.target.checked ? [...ovl, k] : ovl.filter((x) => x !== k))} />
              {l}
            </label>
          ))}
        </div>
      )}
      <Err msg={err} />
      {type === 'pnf' ? (
        <Card title="Point & Figure" sub={`box ${nf(data?.box)} · ${data?.reversal}-box reversal`} right={data?.signal && <span className="badge amber">{data.signal}</span>}>
          <PnF cols={data?.columns || []} box={data?.box || 1} />
        </Card>
      ) : (
        <PriceChart
          candles={type === 'kagi' ? undefined : candles}
          line={kagiLine}
          indicators={indData}
          markers={markers}
          priceLines={priceLines}
          segments={segments}
          polylines={polylines}
          volume={!synthetic}
          height={620}
          fitKey={`${symbol}|${tf}|${type}`}
          realTimes={synthetic ? realTimes : undefined}
          title={synthetic ? `${TYPES.find((t) => t[0] === type)?.[1]}${data?.box ? ` — box ${nf(data.box)}` : type === 'kagi' ? ` — ${data?.reversal_pct}% reversal` : type === 'linebreak' ? ` — ${lines} lines` : ''}` : undefined}
        />
      )}
      {type === 'kagi' && data?.signal && <div className="note">Kagi signal: {data.signal} (green = yang / thick line, red = yin / thin line)</div>}
      {synthetic && <div className="muted small" style={{ marginTop: 4 }}>Price-based chart: bars are evenly spaced; the legend shows the real date each formed.</div>}
      {(ov.patterns?.length || ov.zones?.length || ov.sr?.length || ov.pivots?.levels) && (
        <div className="grid g3" style={{ marginTop: 12 }}>
          {ov.patterns?.length > 0 && (
            <Card title="Patterns found">
              {ov.patterns.map((p: any, i: number) => (
                <div key={i} className="row small" style={{ marginBottom: 4 }}>
                  <span className={'badge ' + biasBadge(p.bias)}>{p.pattern}</span> {p.status} · level {nf(p.level)} {p.target ? `· target ${nf(p.target)}` : ''}
                </div>
              ))}
            </Card>
          )}
          {ov.sr?.length > 0 && (
            <Card title="Support / resistance">
              {ov.sr.map((s: any, i: number) => (
                <div key={i} className="row small">
                  <span className={s.kind === 'support' ? 'up' : 'down'}>{s.kind}</span> <b className="mono">{nf(s.price)}</b> · {s.touches} touches · {pct(s.distance_pct)} away
                </div>
              ))}
            </Card>
          )}
          {ov.zones?.length > 0 && (
            <Card title="Supply / demand zones">
              {ov.zones.map((z: any, i: number) => (
                <div key={i} className="row small">
                  <span className={z.kind === 'demand' ? 'up' : 'down'}>{z.kind}</span> {nf(z.bottom)} – {nf(z.top)} · {z.pattern} · {z.status} · {tsDate(z.start)}
                </div>
              ))}
            </Card>
          )}
          {ov.pivots?.levels && (
            <Card title="Pivots (next session)" sub={`from ${ov.pivots.next_based_on}`}>
              <div className="small">
                CPR {nf(ov.pivots.cpr?.bc)} – {nf(ov.pivots.cpr?.tc)} · width {nf(ov.pivots.cpr?.width_pct, 3)}% · {ov.pivots.cpr?.type}
              </div>
            </Card>
          )}
        </div>
      )}
    </Page>
  );
}
