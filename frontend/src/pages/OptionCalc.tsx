import { useEffect, useState } from 'react';
import { api } from '../api';
import SvgChart from '../components/SvgChart';
import { Card, Err, Kpi, Num, Page, Sel } from '../components/ui';
import { nf } from '../format';
import { useStored } from '../hooks';

export default function OptionCalc() {
  const [p, setP] = useStored<any>('calc.p', { spot: 26000, strike: 26000, kind: 'CE', days: 7, volatility: 12, rate: 6.5, dividend: 0, market_price: '' });
  const [r, setR] = useState<any>(null);
  const [err, setErr] = useState('');
  const set = (k: string) => (v: any) => setP({ ...p, [k]: v });
  useEffect(() => {
    const t = setTimeout(() => {
      api
        .post('/fno/bs', { ...p, market_price: p.market_price || undefined })
        .then((d) => (setR(d), setErr('')))
        .catch((e) => setErr(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [JSON.stringify(p)]);
  const loadSpot = async () => {
    try {
      const d = await api.get('/quotes', { symbols: 'NIFTY' });
      const s = d.quotes.NIFTY?.ltp;
      if (s) setP({ ...p, spot: s, strike: Math.round(s / 50) * 50 });
    } catch {
      /* ignore */
    }
  };
  return (
    <Page title="Option Calculator" sub="Black-Scholes price & Greeks, or implied volatility from a market premium">
      <Card>
        <div className="toolbar">
          <Num label="Spot" value={p.spot} onChange={set('spot')} />
          <Num label="Strike" value={p.strike} onChange={set('strike')} />
          <Sel label="Type" value={p.kind} onChange={set('kind')} options={[['CE', 'Call (CE)'], ['PE', 'Put (PE)']]} />
          <Num label="Days to expiry" value={p.days} onChange={set('days')} step={0.25} />
          <Num label="Volatility %" value={p.volatility} onChange={set('volatility')} step={0.5} />
          <Num label="Interest %" value={p.rate} onChange={set('rate')} step={0.25} />
          <Num label="Dividend yield %" value={p.dividend} onChange={set('dividend')} step={0.25} />
          <label className="f">
            Market premium → IV
            <input type="number" step="any" value={p.market_price} placeholder="optional" onChange={(e) => set('market_price')(e.target.value)} />
          </label>
          <button onClick={loadSpot}>Use NIFTY spot</button>
        </div>
      </Card>
      <Err msg={err} />
      {r && (
        <>
          <div className="grid g6" style={{ marginBottom: 12 }}>
            <Kpi label={`${r.kind} theoretical price`} value={nf(r.price)} sub={`σ ${nf(r.sigma)}% · ${nf(r.T_days)} days`} />
            <Kpi label="Implied volatility" value={r.implied_vol ? nf(r.implied_vol) + '%' : '–'} sub={p.market_price ? (r.implied_vol ? 'solved from premium' : 'premium below intrinsic') : 'enter a market premium'} />
            <Kpi label="Delta" value={nf(r.delta, 4)} sub={`${r.other.kind} ${nf(r.other.delta, 4)}`} />
            <Kpi label="Gamma" value={nf(r.gamma, 6)} />
            <Kpi label="Theta / day" value={nf(r.theta, 3)} sub={`${r.other.kind} ${nf(r.other.theta, 3)}`} />
            <Kpi label="Vega / 1% · Rho" value={`${nf(r.vega, 3)} · ${nf(r.rho, 3)}`} />
          </div>
          <div className="grid g2">
            <Card title={`${r.kind} value vs spot`} sub="today (theoretical) and at expiry (intrinsic)">
              <SvgChart
                xs={r.curve.map((c: any) => c.spot)}
                lines={[
                  { name: 'Today', ys: r.curve.map((c: any) => c.value), color: '#22d3ee' },
                  { name: 'Expiry', ys: r.curve.map((c: any) => c.expiry), color: '#f59e0b', dashed: true },
                ]}
                vlines={[{ x: p.strike, color: '#a78bfa', label: 'strike' }, { x: p.spot, color: '#64748b', label: 'spot' }]}
                height={260}
                yfmt={(y) => nf(y, 0)}
              />
            </Card>
            <Card title="Delta vs spot">
              <SvgChart xs={r.curve.map((c: any) => c.spot)} lines={[{ name: 'Delta', ys: r.curve.map((c: any) => c.delta), color: '#34d399' }]} vlines={[{ x: p.strike, color: '#a78bfa' }]} height={260} yfmt={(y) => nf(y, 2)} />
            </Card>
          </div>
          <Card title="Put-call parity">
            <div className="small">
              C − P = <b className="mono">{nf(r.parity_check)}</b> · S·e<sup>−qT</sup> − K·e<sup>−rT</sup> = <b className="mono">{nf(r.parity_theory)}</b> · {r.other.kind} price <b className="mono">{nf(r.other.price)}</b>
            </div>
          </Card>
        </>
      )}
    </Page>
  );
}
