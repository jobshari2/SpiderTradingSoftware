import { useEffect, useRef, useState } from 'react';
import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  IChartApi,
  ISeriesApi,
  LineSeries,
  LineStyle,
  UTCTimestamp,
} from 'lightweight-charts';
import { nf, ts } from '../format';

export type Ind = { name: string; label?: string; pane: 'overlay' | 'sub'; params?: any[]; series: { output: string; data: { time: number; value: number }[] }[] };
export type Marker = { time: number; position: 'aboveBar' | 'belowBar' | 'inBar'; color: string; shape: 'arrowUp' | 'arrowDown' | 'circle' | 'square'; text?: string };
export type PLine = { price: number; color: string; title?: string; style?: 'solid' | 'dashed' | 'dotted'; width?: number };
export type Seg = { p1: { time: number; price: number }; p2: { time: number; price: number }; color: string; width?: number; style?: 'solid' | 'dashed' | 'dotted' };
export type Poly = { points: { time: number; value: number; color?: string }[]; color: string; width?: number; style?: 'solid' | 'dashed' | 'dotted' };

const tsShort = (x: number) => {
  const s = ts(x);
  return s.endsWith(' 00:00') ? s.slice(0, 10) : s;
};
const PALETTE = ['#22d3ee', '#f59e0b', '#a78bfa', '#f472b6', '#34d399', '#60a5fa', '#fb7185', '#facc15', '#c084fc'];
const ls = (s?: string) => (s === 'dashed' ? LineStyle.Dashed : s === 'dotted' ? LineStyle.Dotted : LineStyle.Solid);

export default function PriceChart({
  candles,
  line,
  indicators = [],
  markers = [],
  priceLines = [],
  segments = [],
  polylines = [],
  height = 520,
  volume = true,
  fitKey,
  realTimes,
  title,
}: {
  candles?: { time: number; open: number; high: number; low: number; close: number; volume?: number }[];
  line?: { time: number; value: number; color?: string }[];
  indicators?: Ind[];
  markers?: Marker[];
  priceLines?: PLine[];
  segments?: Seg[];
  polylines?: Poly[];
  height?: number;
  volume?: boolean;
  fitKey?: string;
  realTimes?: Record<number, number>;
  title?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const main = useRef<ISeriesApi<any> | null>(null);
  const vol = useRef<ISeriesApi<any> | null>(null);
  const extra = useRef<ISeriesApi<any>[]>([]);
  const plines = useRef<any[]>([]);
  const mk = useRef<any>(null);
  const lastFit = useRef<string | undefined>(undefined);
  const [legend, setLegend] = useState<any>(null);
  const isLine = !!line;

  // create / destroy
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: '#0b1424' }, textColor: '#8a99b3', fontSize: 11, panes: { separatorColor: '#1e2b45', separatorHoverColor: '#22d3ee33' } },
      grid: { vertLines: { color: '#111c30' }, horzLines: { color: '#111c30' } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#1e2b45', rightOffset: 6 },
      rightPriceScale: { borderColor: '#1e2b45' },
      crosshair: { mode: CrosshairMode.Normal },
    });
    chart.current = c;
    if (isLine) {
      main.current = c.addSeries(LineSeries, { color: '#22d3ee', lineWidth: 2, priceLineVisible: false });
    } else {
      main.current = c.addSeries(CandlestickSeries, { upColor: '#22c55e', downColor: '#f43f5e', borderVisible: false, wickUpColor: '#22c55e', wickDownColor: '#f43f5e' });
    }
    vol.current = c.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
    c.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    mk.current = createSeriesMarkers(main.current, []);
    c.subscribeCrosshairMove((p) => {
      if (!p.time || !main.current) {
        setLegend(null);
        return;
      }
      const d: any = p.seriesData.get(main.current);
      if (!d) return setLegend(null);
      const v: any = vol.current ? p.seriesData.get(vol.current) : null;
      setLegend({ t: p.time as number, ...d, vol: v?.value });
    });
    return () => {
      c.remove();
      chart.current = null;
      main.current = null;
      extra.current = [];
      plines.current = [];
    };
  }, [isLine]);

  // data
  useEffect(() => {
    const c = chart.current;
    if (!c || !main.current) return;
    if (isLine) {
      main.current.setData((line || []).map((p) => ({ time: p.time as UTCTimestamp, value: p.value, color: p.color })));
    } else {
      main.current.setData((candles || []).map((k) => ({ time: k.time as UTCTimestamp, open: k.open, high: k.high, low: k.low, close: k.close })));
    }
    const vd = !isLine && volume ? (candles || []).filter((k) => k.volume) : [];
    vol.current?.setData(vd.map((k) => ({ time: k.time as UTCTimestamp, value: k.volume!, color: k.close >= k.open ? '#22c55e44' : '#f43f5e44' })));

    // clear previous extras
    for (const s of extra.current) {
      try {
        c.removeSeries(s);
      } catch {
        /* already gone */
      }
    }
    extra.current = [];
    for (const pl of plines.current) {
      try {
        main.current.removePriceLine(pl);
      } catch {
        /* ignore */
      }
    }
    plines.current = [];
    try {
      while (c.panes().length > 1) c.removePane(c.panes().length - 1);
    } catch {
      /* ignore */
    }

    // indicators
    let pane = 0;
    let ci = 0;
    for (const ind of indicators) {
      const p = ind.pane === 'sub' ? ++pane : 0;
      ind.series.forEach((s, j) => {
        if (!s.data.length) return;
        const color = PALETTE[ci++ % PALETTE.length];
        const isHist = s.output === 'hist';
        const ser = isHist
          ? c.addSeries(HistogramSeries, { color, priceLineVisible: false, lastValueVisible: true, title: `${ind.name}${j ? '.' + s.output : ''}` }, p)
          : c.addSeries(LineSeries, { color, lineWidth: ind.name === 'SUPERTREND' || ind.name === 'PSAR' ? 1 : 2, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false, title: `${ind.name}${ind.params?.length ? '(' + ind.params.join(',') + ')' : ''}${s.output !== 'value' ? '.' + s.output : ''}`, lineStyle: ind.name === 'PSAR' ? LineStyle.Dotted : LineStyle.Solid }, p);
        if (ind.name === 'SUPERTREND' && s.output === 'direction') return c.removeSeries(ser);
        ser.setData(s.data.map((d) => (isHist ? { time: d.time as UTCTimestamp, value: d.value, color: d.value >= 0 ? '#22c55e88' : '#f43f5e88' } : { time: d.time as UTCTimestamp, value: d.value })));
        extra.current.push(ser);
      });
    }
    try {
      const panes = c.panes();
      if (panes.length > 1) {
        panes[0].setStretchFactor(3);
        for (let i = 1; i < panes.length; i++) panes[i].setStretchFactor(1);
      }
    } catch {
      /* ignore */
    }

    // segments / polylines (on the main pane)
    const addLine = (pts: { time: number; value: number; color?: string }[], color: string, width = 1, style?: string) => {
      const clean = [...pts].sort((a, b) => a.time - b.time).filter((p, i, a) => i === 0 || p.time > a[i - 1].time);
      if (clean.length < 2) return;
      const ser = c.addSeries(LineSeries, { color, lineWidth: width as any, lineStyle: ls(style), priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, pointMarkersVisible: false });
      ser.setData(clean.map((p) => ({ time: p.time as UTCTimestamp, value: p.value, ...(p.color ? { color: p.color } : {}) })));
      extra.current.push(ser);
    };
    for (const s of segments) addLine([{ time: s.p1.time, value: s.p1.price }, { time: s.p2.time, value: s.p2.price }], s.color, s.width || 1, s.style);
    for (const p of polylines) addLine(p.points, p.color, p.width || 1, p.style);

    for (const pl of priceLines) {
      plines.current.push(main.current.createPriceLine({ price: pl.price, color: pl.color, lineWidth: (pl.width || 1) as any, lineStyle: ls(pl.style || 'dashed'), axisLabelVisible: true, title: pl.title || '' }));
    }
    mk.current?.setMarkers([...markers].sort((a, b) => a.time - b.time).map((m) => ({ ...m, time: m.time as UTCTimestamp })));

    if (fitKey !== lastFit.current) {
      lastFit.current = fitKey;
      c.timeScale().fitContent();
    }
  }, [candles, line, indicators, markers, priceLines, segments, polylines, volume, fitKey, isLine]);

  const last = candles?.length ? candles[candles.length - 1] : null;
  const lg = legend || (last ? { t: last.time, ...last, vol: last.volume } : null);
  const rt = lg && realTimes ? realTimes[lg.t] : null;
  return (
    <div className="chart-box" style={{ height }}>
      <div className="chart-legend">
        {title && <b>{title} </b>}
        {lg && lg.open !== undefined && (
          <span className="mono">
            <span className="muted">{tsShort(rt || lg.t)}</span> O <b>{nf(lg.open)}</b> H <b>{nf(lg.high)}</b> L <b>{nf(lg.low)}</b> C{' '}
            <b className={lg.close >= lg.open ? 'up' : 'down'}>{nf(lg.close)}</b>
            {lg.vol ? <span className="muted"> V {Number(lg.vol).toLocaleString('en-IN')}</span> : null}
          </span>
        )}
        {lg && lg.value !== undefined && (
          <span className="mono">
            <span className="muted">{tsShort(rt || lg.t)}</span> <b>{nf(lg.value)}</b>
          </span>
        )}
      </div>
      <div ref={box} style={{ position: 'absolute', inset: 0 }} />
    </div>
  );
}

/** Simple time-series line chart (equity curves, comparisons). */
export function SeriesChart({ series, height = 280, fitKey }: { series: { name: string; data: { time: number; value: number }[]; color?: string }[]; height?: number; fitKey?: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: '#0b1424' }, textColor: '#8a99b3', fontSize: 11 },
      grid: { vertLines: { color: '#111c30' }, horzLines: { color: '#111c30' } },
      timeScale: { timeVisible: true, borderColor: '#1e2b45' },
      rightPriceScale: { borderColor: '#1e2b45' },
    });
    series.forEach((s, i) => {
      const data = s.data.filter((p, j, a) => j === 0 || p.time > a[j - 1].time);
      const ser = c.addSeries(LineSeries, { color: s.color || PALETTE[i % PALETTE.length], lineWidth: 2, title: s.name, priceLineVisible: false });
      ser.setData(data.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    });
    c.timeScale().fitContent();
    return () => c.remove();
  }, [series, fitKey]);
  return <div className="chart-box" style={{ height }} ref={box} />;
}
