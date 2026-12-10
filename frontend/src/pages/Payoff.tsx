import { useEffect, useState } from 'react';
import { api } from '../api';
import SvgChart from '../components/SvgChart';
import { Card, Err, Kpi, Num, Page, Sel } from '../components/ui';
import { cls, nf } from '../format';
import { useLoad, useStored } from '../hooks';
import { UnderlyingPicker } from './OptionChain';

type Leg = { kind: string; strike: number; side: string; lots: number; lot_size: number; expiry: string; premium: number; iv: number };

const TPL_LABEL: Record<string, string> = {
  long_straddle: 'Long straddle',
  short_straddle: 'Short straddle',
  long_strangle: 'Long strangle',
  short_strangle: 'Short strangle',
  bull_call_spread: 'Bull call spread',
  bear_put_spread: 'Bear put spread',
  bull_put_spread: 'Bull put spread',
  bear_call_spread: 'Bear call spread',
  iron_condor: 'Iron condor',
  iron_butterfly: 'Iron butterfly',
  call_butterfly: 'Call butterfly',
  call_ratio_spread: 'Call ratio spread',
};

export default function Payoff() {
  const [und, setUnd] = useStored('po.und', 'NIFTY');
  const [legs, setLegs] = useStored<Leg[]>('po.legs', []);
  const [spot, setSpot] = useStored('po.spot', 0);
  const [width, setWidth] = useState(2);
  const [lots, setLots] = useState(1);
  const [tpl, setTpl] = useState('iron_condor');
  const [days, setDays] = useState(0);
  const [rangePct, setRangePct] = useState(8);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState('');
  const [name, setName] = useState('');
  const exps = useLoad(() => api.get('/fno/expiries', { underlying: und }), [und]);
  const saved = useLoad(() => api.get('/fno/positions'), []);
  const [expiry, setExpiry] = useState('');
  useEffect(() => setExpiry(exps.data?.expiries?.[0] || ''), [exps.data]);

  const build = async () => {
    try {
      const d = await api.get('/fno/template', { underlying: und, name: tpl, expiry, width, lots });
      setLegs(d.legs.map((l: any) => ({ kind: l.kind, strike: l.strike, side: l.side, lots: l.lots, lot_size: l.lot_size, expiry: l.expiry, premium: l.premium, iv: l.iv })));
      setSpot(d.spot);
      // fit the x-range to the strikes: ~3x the farthest strike distance, between 1.5% and 15%
      const far = Math.max(0, ...d.legs.map((l: any) => Math.abs(l.strike / d.spot - 1) * 100));
      setRangePct(Math.min(15, Math.max(1.5, Math.round(far * 3 * 10) / 10)));
      setErr('');
    } catch (e: any) {
      setErr(e.message);
    }
  };
  useEffect(() => {
    if (!legs.length || !spot) {
      setRes(null);
      return;
    }
    const t = setTimeout(() => {
      api
        .post('/fno/payoff', { legs, spot, days_forward: days, range_pct: rangePct })
        .then((d) => (d.error ? setErr(d.error) : (setRes(d), setErr(''))))
        .catch((e) => setErr(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [JSON.stringify(legs), spot, days, rangePct]);
  const setLeg = (i: number, k: keyof Leg, v: any) => setLegs(legs.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const addLeg = () => setLegs([...legs, { kind: 'CE', strike: Math.round((spot || 26000) / 50) * 50, side: 'BUY', lots: 1, lot_size: legs[0]?.lot_size || 65, expiry: expiry, premium: 100, iv: 12 }]);
  return (
    <Page title="Strategy Payoff" sub="Multi-leg options & futures payoff at expiry, today (T+0) and on a target date, with Greeks and probability of profit">
      <Card title="Build from template">
        <div className="toolbar">
          <UnderlyingPicker value={und} onChange={setUnd} />
          <Sel label="Expiry" value={expiry} onChange={setExpiry} options={exps.data?.expiries || []} />
          <Sel label="Strategy" value={tpl} onChange={setTpl} options={Object.entries(TPL_LABEL)} />
          <Num label="Width (strikes)" value={width} onChange={setWidth} min={1} />
          <Num label="Lots" value={lots} onChange={setLots} min={1} />
          <button className="primary" onClick={build}>
            Load legs from live chain
          </button>
          <span className="spacer" />
          <Num label="Spot" value={spot} onChange={setSpot} />
        </div>
      </Card>
      <Err msg={err} />
      <Card title="Legs" right={<button className="sm" onClick={addLeg}>+ Add leg</button>}>
        <div className="tbl-wrap tall">
          <table className="t">
            <thead>
              <tr>
                <th>Side</th>
                <th>Type</th>
                <th>Strike</th>
                <th>Expiry</th>
                <th>Lots</th>
                <th>Lot size</th>
                <th>Entry premium</th>
                <th>IV %</th>
                <th className="r">Value now</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {legs.map((l, i) => (
                <tr key={i}>
                  <td>
                    <select value={l.side} onChange={(e) => setLeg(i, 'side', e.target.value)} style={{ color: l.side === 'BUY' ? 'var(--green)' : 'var(--red)' }}>
                      <option>BUY</option>
                      <option>SELL</option>
                    </select>
                  </td>
                  <td>
                    <select value={l.kind} onChange={(e) => setLeg(i, 'kind', e.target.value)}>
                      <option>CE</option>
                      <option>PE</option>
                      <option>FUT</option>
                    </select>
                  </td>
                  <td>
                    <input type="number" value={l.strike} disabled={l.kind === 'FUT'} onChange={(e) => setLeg(i, 'strike', Number(e.target.value))} />
                  </td>
                  <td>
                    <select value={l.expiry} onChange={(e) => setLeg(i, 'expiry', e.target.value)}>
                      {(exps.data?.expiries || [l.expiry]).map((x: string) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input type="number" style={{ width: 60 }} value={l.lots} onChange={(e) => setLeg(i, 'lots', Number(e.target.value))} />
                  </td>
                  <td>
                    <input type="number" style={{ width: 70 }} value={l.lot_size} onChange={(e) => setLeg(i, 'lot_size', Number(e.target.value))} />
                  </td>
                  <td>
                    <input type="number" step="any" value={l.premium} onChange={(e) => setLeg(i, 'premium', Number(e.target.value))} />
                  </td>
                  <td>
                    <input type="number" step="any" style={{ width: 70 }} value={l.iv} disabled={l.kind === 'FUT'} onChange={(e) => setLeg(i, 'iv', Number(e.target.value))} />
                  </td>
                  <td className="r num">{nf(res?.legs?.[i]?.value_now)}</td>
                  <td>
                    <button className="sm ghost" onClick={() => setLegs(legs.filter((_, j) => j !== i))}>
                      ✕
                    </button>
                  </td>
                </tr>
              ))}
              {!legs.length && (
                <tr>
                  <td colSpan={10} className="muted center" style={{ padding: 14 }}>
                    Load a template from the live option chain or add legs manually.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <input placeholder="Save position as…" value={name} onChange={(e) => setName(e.target.value)} />
          <button disabled={!name || !legs.length} onClick={async () => (await api.post('/fno/positions', { name, underlying: und, legs, spot }), setName(''), saved.reload())}>
            Save
          </button>
          {(saved.data?.positions || []).map((p: any) => (
            <span className="chip" key={p.id}>
              <a href="#" onClick={(e) => (e.preventDefault(), setLegs(p.legs), setSpot(p.spot), p.underlying && setUnd(p.underlying))}>
                {p.name}
              </a>
              <button onClick={async () => (await api.del('/fno/positions/' + p.id), saved.reload())}>✕</button>
            </span>
          ))}
        </div>
      </Card>
      {res && (
        <>
          <div className="grid g6" style={{ marginBottom: 12 }}>
            <Kpi label="Max profit" value={typeof res.max_profit === 'string' ? res.max_profit : nf(res.max_profit, 0)} cls="up" />
            <Kpi label="Max loss" value={typeof res.max_loss === 'string' ? res.max_loss : nf(res.max_loss, 0)} cls="down" />
            <Kpi label="Breakevens" value={res.breakevens.map((b: number) => nf(b, 0)).join(' / ') || '–'} />
            <Kpi label="Net premium" value={nf(res.net_premium, 0)} cls={cls(res.net_premium)} sub={res.net_premium >= 0 ? 'credit received' : 'debit paid'} />
            <Kpi label="Prob. of profit" value={res.pop !== null ? res.pop + '%' : '–'} sub="lognormal at leg IVs" />
            <Kpi label="Position Greeks" value={`Δ ${nf(res.greeks.delta, 1)}`} sub={`Γ ${nf(res.greeks.gamma, 3)} · Θ ${nf(res.greeks.theta, 0)}/day · V ${nf(res.greeks.vega, 0)}`} />
          </div>
          <Card
            title="Payoff diagram"
            right={
              <span className="row">
                <Num label="Target: days forward" value={days} onChange={setDays} min={0} />
                <Num label="Range ± %" value={rangePct} onChange={setRangePct} />
              </span>
            }
          >
            <SvgChart
              xs={res.grid}
              lines={[
                { name: 'At expiry', ys: res.expiry_pnl, color: '#22d3ee', fillZero: true },
                { name: 'Today (T+0)', ys: res.t0_pnl, color: '#f59e0b', dashed: true },
                ...(days ? [{ name: `T+${days}`, ys: res.target_pnl, color: '#a78bfa', dashed: true }] : []),
              ]}
              vlines={[{ x: spot, color: '#94a3b8', label: 'spot' }, ...res.breakevens.map((b: number) => ({ x: b, color: '#64748b', label: 'BE' }))]}
              height={380}
            />
          </Card>
        </>
      )}
    </Page>
  );
}
