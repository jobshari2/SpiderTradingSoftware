import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import PriceChart, { PLine } from '../components/PriceChart';
import { Card, Err, GroupSelect, Page, Sel } from '../components/ui';
import { cls, nf, pct } from '../format';
import { useLoad, useStored } from '../hooks';

export default function Replay() {
  const days = useLoad(() => api.get('/replay/days'), []);
  const [day, setDay] = useState('');
  const [group, setGroup] = useStored('rp.group', 'NIFTY 50');
  const [formula, setFormula] = useStored('rp.formula', 'close>phigh and qty>pavgqty*0.5');
  const [snap, setSnap] = useState<any>(null);
  const [sym, setSym] = useState('');
  const [tf, setTf] = useState('1');
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const inflight = useRef(false);

  const start = async () => {
    setBusy(true);
    setErr('');
    setPlaying(false);
    try {
      const s = await api.post('/replay/start', { date: day || days.data?.days?.[0], group, formula });
      setSym(s.symbols[0]);
      const s2 = await api.post(`/replay/${s.id}/step`, { n: 0, symbol: s.symbols[0], tf: Number(tf) });
      setSnap({ ...s2, symbols: s.symbols });
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  const step = async (n: number) => {
    if (!snap || inflight.current) return;
    inflight.current = true;
    try {
      const s = await api.post(`/replay/${snap.id}/step`, { n, symbol: sym, tf: Number(tf) });
      setSnap((p: any) => ({ ...s, symbols: p.symbols }));
      if (s.done) setPlaying(false);
    } catch (e: any) {
      setErr(e.message);
      setPlaying(false);
    } finally {
      inflight.current = false;
    }
  };
  const seek = async (t: string) => {
    if (!snap) return;
    const s = await api.post(`/replay/${snap.id}/seek`, { time: t, symbol: sym, tf: Number(tf) }).catch((e) => (setErr(e.message), null));
    if (s) setSnap((p: any) => ({ ...s, symbols: p.symbols }));
  };
  useEffect(() => {
    if (snap) step(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sym, tf]);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => step(speed), 700);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, speed, snap?.id, sym, tf]);

  const chart = snap?.chart;
  const lines: PLine[] = useMemo(
    () =>
      chart
        ? [
            chart.pdh && { price: chart.pdh, color: '#22c55e', title: 'PDH' },
            chart.pdl && { price: chart.pdl, color: '#f43f5e', title: 'PDL' },
            chart.pclose && { price: chart.pclose, color: '#94a3b8', title: 'PC', style: 'dotted' },
          ].filter(Boolean)
        : [],
    [chart?.pdh, chart?.pdl, chart?.pclose],
  );
  const vwapInd = useMemo(() => (chart ? [{ name: 'VWAP', pane: 'overlay' as const, series: [{ output: 'value', data: chart.vwap.filter((_: any, i: number) => i % Number(tf) === 0 || i === chart.vwap.length - 1) }] }] : []), [chart, tf]);

  return (
    <Page title="Action Replay" sub="Replay any past session minute-by-minute with live scanners and events — practice without risk">
      <Card>
        <div className="toolbar">
          <label className="f">
            Session date
            <select value={day} onChange={(e) => setDay(e.target.value)}>
              {(days.data?.days || []).map((d: string) => (
                <option key={d}>{d}</option>
              ))}
            </select>
          </label>
          <GroupSelect value={group} onChange={setGroup} />
          <label className="f" style={{ flex: 1, minWidth: 260 }}>
            Scanner formula (evaluated every replayed minute)
            <input value={formula} onChange={(e) => setFormula(e.target.value)} className="mono" />
          </label>
          <button className="primary" onClick={start} disabled={busy}>
            {busy ? 'Loading session…' : snap ? '↺ Restart' : '▶ Load session'}
          </button>
        </div>
        <Err msg={err} />
        {snap && (
          <div className="row">
            <button onClick={() => setPlaying(!playing)} className="primary">
              {playing ? '❚❚ Pause' : '▶ Play'}
            </button>
            <button onClick={() => step(1)}>+1m</button>
            <button onClick={() => step(5)}>+5m</button>
            <button onClick={() => step(15)}>+15m</button>
            <Sel label="Speed" value={String(speed)} onChange={(v) => setSpeed(Number(v))} options={[['1', '1 min/tick'], ['3', '3 min/tick'], ['5', '5 min/tick'], ['15', '15 min/tick']]} />
            <label className="f">
              Jump to
              <input type="time" min="09:15" max="15:29" onChange={(e) => e.target.value && seek(e.target.value)} />
            </label>
            <span className="badge blue mono" style={{ fontSize: 15 }}>
              {snap.date} {snap.time}
            </span>
            <input type="range" min={0} max={374} value={snap.cursor} style={{ flex: 1 }} onChange={(e) => step(Number(e.target.value) - snap.cursor)} />
          </div>
        )}
      </Card>
      {snap && (
        <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 380px' }}>
          <div>
            <div className="toolbar">
              <Sel label="Chart" value={sym} onChange={setSym} options={snap.symbols || []} />
              <Sel label="Candle" value={tf} onChange={setTf} options={[['1', '1 min'], ['3', '3 min'], ['5', '5 min'], ['15', '15 min']]} />
            </div>
            {chart && <PriceChart candles={chart.candles} indicators={vwapInd} priceLines={lines} height={430} fitKey={snap.id + sym + tf} title={sym} />}
            <Card title="Market watch" sub="as of replay time" style={{ marginTop: 12 }}>
              <DataTable
                rows={snap.rows}
                onRow={(r: any) => setSym(r.symbol)}
                selected={(r: any) => r.symbol === sym}
                defaultSort={{ key: 'chg_pct', dir: -1 }}
                cols={[
                  { key: 'symbol', label: 'Symbol' },
                  { key: 'ltp', label: 'LTP', fmt: 'num' },
                  { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
                  { key: 'high', label: 'High', fmt: 'num' },
                  { key: 'low', label: 'Low', fmt: 'num' },
                  { key: 'vwap', label: 'VWAP', fmt: 'num' },
                  { key: 'volume', label: 'Volume', fmt: 'big' },
                  { key: 'hit', label: 'Scanner hit', render: (r: any) => (r.hit ? <span className="badge green">{r.hit}</span> : '') },
                ]}
              />
            </Card>
          </div>
          <div>
            <Card title={`Scanner hits (${snap.hits.length})`} sub={snap.formula}>
              <div className="tbl-wrap short">
                <table className="t">
                  <tbody>
                    {snap.hits.map((h: any, i: number) => (
                      <tr key={i} onClick={() => setSym(h.symbol)} style={{ cursor: 'pointer' }}>
                        <td className="mono">{h.time}</td>
                        <td>{h.symbol}</td>
                        <td className="r num">{nf(h.price)}</td>
                        <td className={'r num ' + cls(h.chg_pct)}>{pct(h.chg_pct)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card title={`Events (${snap.events.length})`}>
              <div className="tbl-wrap" style={{ maxHeight: 420 }}>
                <table className="t">
                  <tbody>
                    {snap.events.map((e: any, i: number) => (
                      <tr key={i} onClick={() => setSym(e.symbol)} style={{ cursor: 'pointer' }}>
                        <td className="mono">{e.time}</td>
                        <td>{e.symbol}</td>
                        <td>
                          <span className={'badge ' + (/HIGH|PDH|RISE/.test(e.type) ? 'green' : /LOW|PDL|FALL/.test(e.type) ? 'red' : 'blue')}>{e.type.replace(/_/g, ' ').toLowerCase()}</span>
                        </td>
                        <td className="small muted">{e.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </div>
      )}
    </Page>
  );
}
