import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import SvgChart from '../components/SvgChart';
import { Card, Err, Kpi, Page, Sel, Seg } from '../components/ui';
import { big, cls, nf, ts } from '../format';
import { useLoad, useStored } from '../hooks';

export function useUnderlyings() {
  return useLoad(() => api.get('/fno/underlyings'), []);
}

export function UnderlyingPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const u = useUnderlyings();
  return (
    <label className="f">
      Underlying
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <optgroup label="Indices">
          {(u.data?.indices || [value]).map((x: string) => (
            <option key={x}>{x}</option>
          ))}
        </optgroup>
        <optgroup label="Stocks">
          {(u.data?.stocks || []).map((x: string) => (
            <option key={x}>{x}</option>
          ))}
        </optgroup>
      </select>
    </label>
  );
}

export default function OptionChain() {
  const [und, setUnd] = useStored('oc.und', 'NIFTY');
  const [expiry, setExpiry] = useState('');
  const [view, setView] = useStored<'oi' | 'greeks'>('oc.view', 'oi');
  const [range, setRange] = useStored('oc.range', 12);
  const [chartStrike, setChartStrike] = useState(0);
  const { data: d, error } = useLoad(() => api.get('/fno/chain', { underlying: und, expiry }), [und, expiry], 5000);
  const atm = useLoad(() => (d?.expiry ? api.get('/fno/atm-chart', { underlying: und, expiry: d.expiry, strike: chartStrike || undefined }) : Promise.resolve(null)), [und, d?.expiry, chartStrike], 60000);
  useEffect(() => setExpiry(''), [und]);
  const rows = useMemo(() => {
    if (!d?.rows) return [];
    const i = d.rows.findIndex((r: any) => r.strike === d.atm_strike);
    return d.rows.slice(Math.max(0, i - range), i + range + 1);
  }, [d, range]);
  const maxOi = Math.max(1, ...rows.map((r: any) => Math.max(r.ce_oi, r.pe_oi)));
  const bar = (v: number, color: string, right?: boolean) => (
    <div style={{ position: 'relative' }}>
      <div className="bar-h" style={{ position: 'absolute', [right ? 'left' : 'right']: 0, top: 4, width: `${(v / maxOi) * 100}%`, background: color, opacity: 0.35 }} />
      <span style={{ position: 'relative' }}>{big(v)}</span>
    </div>
  );
  const chg = (a: number, b: number) => {
    const x = a - b;
    return <span className={cls(x)}>{x > 0 ? '+' : ''}{big(x)}</span>;
  };
  return (
    <Page title="Option Chain" sub={d ? `spot ${nf(d.spot)} · lot ${d.lot} · auto-refresh 5s` : ''}>
      <div className="toolbar">
        <UnderlyingPicker value={und} onChange={setUnd} />
        <Sel label="Expiry" value={d?.expiry || ''} onChange={setExpiry} options={d?.expiries || []} />
        <label className="f">
          Strikes ± ATM
          <input type="number" value={range} onChange={(e) => setRange(Number(e.target.value))} />
        </label>
        <label className="f">
          View
          <Seg value={view} onChange={setView} options={[['oi', 'OI / volume'], ['greeks', 'IV & Greeks']]} />
        </label>
      </div>
      <Err msg={error || d?.error} />
      {d?.rows && (
        <>
          <div className="grid g6" style={{ marginBottom: 12 }}>
            <Kpi label="PCR (OI)" value={nf(d.pcr, 3)} sub={`volume ${nf(d.pcr_volume, 3)} · ΔOI ${nf(d.pcr_change, 3)}`} />
            <Kpi label="Max pain" value={nf(d.max_pain, 0)} sub={`spot ${nf(d.spot)}`} />
            <Kpi label="ATM straddle" value={nf(d.straddle)} sub={`IV ${nf(d.atm_iv)}% · ±${nf(d.expected_move_pct)}%`} />
            <Kpi label="Expected range" value={`${nf(d.range_low, 0)}–${nf(d.range_high, 0)}`} sub="spot ± straddle" />
            <Kpi label="Resistance (max CE OI)" value={nf(d.resistance, 0)} cls="down" sub={`max CE add ${nf(d.max_ce_add, 0)}`} />
            <Kpi label="Support (max PE OI)" value={nf(d.support, 0)} cls="up" sub={`max PE add ${nf(d.max_pe_add, 0)}`} />
          </div>
          <div className="tbl-wrap" style={{ maxHeight: '62vh' }}>
            <table className="t">
              <thead>
                {view === 'oi' ? (
                  <tr>
                    <th className="r">CE OI</th>
                    <th className="r">ΔOI</th>
                    <th className="r">Volume</th>
                    <th className="r">IV</th>
                    <th className="r">LTP</th>
                    <th className="center">Strike</th>
                    <th className="r">LTP</th>
                    <th className="r">IV</th>
                    <th className="r">Volume</th>
                    <th className="r">ΔOI</th>
                    <th className="r">PE OI</th>
                  </tr>
                ) : (
                  <tr>
                    <th className="r">CE Δ</th>
                    <th className="r">Γ</th>
                    <th className="r">Θ</th>
                    <th className="r">Vega</th>
                    <th className="r">Bid/Ask</th>
                    <th className="center">Strike</th>
                    <th className="r">Bid/Ask</th>
                    <th className="r">Vega</th>
                    <th className="r">Θ</th>
                    <th className="r">Γ</th>
                    <th className="r">PE Δ</th>
                  </tr>
                )}
              </thead>
              <tbody>
                {rows.map((r: any) => {
                  const itmC = r.strike < d.spot;
                  const isAtm = r.strike === d.atm_strike;
                  const ce = { background: itmC ? 'rgba(245,158,11,.07)' : undefined };
                  const pe = { background: !itmC ? 'rgba(245,158,11,.07)' : undefined };
                  const sk = (
                    <td className="center mono" style={{ background: isAtm ? '#0e7490' : '#13203a', fontWeight: 700, cursor: 'pointer' }} onClick={() => setChartStrike(r.strike)} title="Show straddle chart">
                      {nf(r.strike, 0)}
                      {r.strike === d.max_pain ? ' ◆' : ''}
                    </td>
                  );
                  return view === 'oi' ? (
                    <tr key={r.strike}>
                      <td className="r num" style={ce}>{bar(r.ce_oi, '#f43f5e')}</td>
                      <td className="r num" style={ce}>{chg(r.ce_oi, r.ce_prev_oi)}</td>
                      <td className="r num" style={ce}>{big(r.ce_volume)}</td>
                      <td className="r num" style={ce}>{nf(r.ce_iv, 1)}</td>
                      <td className="r num" style={ce}><b>{nf(r.ce_ltp)}</b></td>
                      {sk}
                      <td className="r num" style={pe}><b>{nf(r.pe_ltp)}</b></td>
                      <td className="r num" style={pe}>{nf(r.pe_iv, 1)}</td>
                      <td className="r num" style={pe}>{big(r.pe_volume)}</td>
                      <td className="r num" style={pe}>{chg(r.pe_oi, r.pe_prev_oi)}</td>
                      <td className="r num" style={pe}>{bar(r.pe_oi, '#22c55e', true)}</td>
                    </tr>
                  ) : (
                    <tr key={r.strike}>
                      <td className="r num" style={ce}>{nf(r.ce_delta, 3)}</td>
                      <td className="r num" style={ce}>{nf(r.ce_gamma, 4)}</td>
                      <td className="r num" style={ce}>{nf(r.ce_theta)}</td>
                      <td className="r num" style={ce}>{nf(r.ce_vega)}</td>
                      <td className="r num" style={ce}>{nf(r.ce_bid)} / {nf(r.ce_ask)}</td>
                      {sk}
                      <td className="r num" style={pe}>{nf(r.pe_bid)} / {nf(r.pe_ask)}</td>
                      <td className="r num" style={pe}>{nf(r.pe_vega)}</td>
                      <td className="r num" style={pe}>{nf(r.pe_theta)}</td>
                      <td className="r num" style={pe}>{nf(r.pe_gamma, 4)}</td>
                      <td className="r num" style={pe}>{nf(r.pe_delta, 3)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="grid g2" style={{ marginTop: 12 }}>
            <Card title="Open interest by strike" sub="red = calls, green = puts">
              <SvgChart xs={rows.map((r: any) => r.strike)} bars={[{ name: 'CE OI', ys: rows.map((r: any) => r.ce_oi), color: '#f43f5e' }, { name: 'PE OI', ys: rows.map((r: any) => r.pe_oi), color: '#22c55e' }]} vlines={[{ x: d.spot, color: '#22d3ee', label: 'spot' }]} yfmt={big} height={260} />
            </Card>
            <Card title="Max-pain curve" sub={`minimum at ${nf(d.max_pain, 0)}`}>
              <SvgChart xs={d.pain_curve.map((p: any) => p.strike)} lines={[{ name: 'Writer payout', ys: d.pain_curve.map((p: any) => p.pain), color: '#f59e0b' }]} vlines={[{ x: d.max_pain, color: '#f59e0b', label: 'max pain' }, { x: d.spot, color: '#22d3ee', label: 'spot' }]} yfmt={big} height={260} zeroLine={false} />
            </Card>
          </div>
          <Card title={`Straddle premium (CE+PE) — strike ${nf(atm.data?.strike, 0)}`} sub="intraday, with 20-bar SMA · click a strike to change">
            {atm.data?.series?.length ? (
              <SvgChart
                xs={atm.data.series.map((p: any) => p.time)}
                lines={[
                  { name: 'CE+PE', ys: atm.data.series.map((p: any) => p.value), color: '#22d3ee' },
                  { name: 'SMA 20', ys: atm.data.series.map((p: any) => p.sma), color: '#f59e0b', dashed: true },
                ]}
                xfmt={(x) => ts(x).slice(11)}
                yfmt={(y) => nf(y, 1)}
                zeroLine={false}
                height={240}
              />
            ) : (
              <div className="muted small">{atm.data?.note || atm.data?.error || 'Loading…'}</div>
            )}
          </Card>
        </>
      )}
    </Page>
  );
}
