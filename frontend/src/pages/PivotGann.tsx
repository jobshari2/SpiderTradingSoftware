import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Num, Page, Sel, Seg, SymbolSearch, SymLink, Tabs } from '../components/ui';
import { nf } from '../format';
import { useAction, useLoad, useStored } from '../hooks';

const ORDER = ['R4', 'R3', 'R2', 'R1', 'TC', 'P', 'BC', 'S1', 'S2', 'S3', 'S4'];

function Levels({ lv, ltp }: { lv: Record<string, number>; ltp?: number }) {
  const keys = ORDER.filter((k) => lv?.[k] !== undefined);
  return (
    <table className="t">
      <tbody>
        {keys.map((k) => (
          <tr key={k} style={{ background: ltp && Math.abs(lv[k] - ltp) / ltp < 0.003 ? 'rgba(245,158,11,.15)' : undefined }}>
            <td className={k.startsWith('R') ? 'down' : k.startsWith('S') ? 'up' : 'warn'}>{k}</td>
            <td className="r num">{nf(lv[k])}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function PivotGann() {
  const [tab, setTab] = useState('pivots');
  const [symbol, setSymbol] = useStored('pg.sym', 'NIFTY');
  const [kind, setKind] = useStored('pg.kind', 'classic');
  const [period, setPeriod] = useStored('pg.period', 'D');
  const [price, setPrice] = useState(0);
  const pv = useLoad(() => (tab === 'pivots' ? api.get('/tools/pivots', { symbol, kind, period }) : Promise.resolve(null)), [tab, symbol, kind, period]);
  const gann = useLoad(() => (tab === 'gann' ? api.get('/tools/gann', price ? { price } : { symbol }) : Promise.resolve(null)), [tab, symbol, price]);
  const [group, setGroup] = useStored('pg.group', 'F&O STOCKS');
  const [mode, setMode] = useStored('pg.mode', 'narrow_cpr');
  const [cprMax, setCprMax] = useStored('pg.cpr', 0.25);
  const [near, setNear] = useStored('pg.near', 0.3);
  const scan = useAction(() => api.post('/scan/pivots', { group, mode, kind, cpr_max: cprMax, near_pct: near }));
  return (
    <Page title="Pivot points & Gann" sub="Classic / Fibonacci / Camarilla / Woodie pivots with CPR, a pivot scanner, and Gann square-of-9 levels" actions={tab !== 'scan' && <SymbolSearch onPick={(s) => (setSymbol(s), setPrice(0))} placeholder={`Symbol: ${symbol}`} />}>
      <Tabs tabs={[['pivots', 'Pivot calculator'], ['scan', 'Pivot / CPR scanner'], ['gann', 'Gann square of 9']]} value={tab} onChange={setTab} />
      {tab === 'pivots' && (
        <>
          <div className="toolbar">
            <Sel label="Method" value={kind} onChange={setKind} options={['classic', 'fibonacci', 'camarilla', 'woodie']} />
            <label className="f">
              Period
              <Seg value={period} onChange={setPeriod} options={[['D', 'Daily'], ['W', 'Weekly'], ['M', 'Monthly']]} />
            </label>
          </div>
          <Err msg={pv.error} />
          {pv.data?.levels && (
            <div className="grid g3">
              <Card title={`${symbol} — ${period === 'D' ? 'session' : period === 'W' ? 'week' : 'month'} after ${pv.data.based_on}`} sub={`from the ${pv.data.based_on} bar`}>
                <Levels lv={pv.data.levels} ltp={pv.data.current_close} />
              </Card>
              <Card title={`${period === 'D' ? 'Session' : period === 'W' ? 'Week' : 'Month'} after ${pv.data.next_based_on}`} sub={`from the latest bar (${pv.data.next_based_on}) — use these for the next ${period === 'D' ? 'session' : 'period'} once it is complete`}>
                <Levels lv={pv.data.next_levels} ltp={pv.data.current_close} />
              </Card>
              <Card title="Central pivot range">
                <div className="small">
                  TC <b className="mono">{nf(pv.data.cpr.tc)}</b> · P <b className="mono">{nf(pv.data.cpr.pivot)}</b> · BC <b className="mono">{nf(pv.data.cpr.bc)}</b>
                </div>
                <div className="small" style={{ marginTop: 4 }}>
                  Width <b>{nf(pv.data.cpr.width_pct, 3)}%</b> → <span className="badge amber">{pv.data.cpr.type}</span>
                </div>
                <div className="muted small" style={{ marginTop: 6 }}>Narrow CPR (&lt;0.25%) often precedes a trending day; wide CPR a range day. Last close {nf(pv.data.current_close)}.</div>
                <hr className="sep" />
                <div className="small muted">All methods (current period):</div>
                <table className="t">
                  <thead>
                    <tr>
                      <th></th>
                      {Object.keys(pv.data.all).map((k) => (
                        <th key={k} className="r">
                          {k.slice(0, 4)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {ORDER.filter((k) => !['TC', 'BC'].includes(k)).map((k) => (
                      <tr key={k}>
                        <td>{k}</td>
                        {Object.values(pv.data.all).map((lv: any, i) => (
                          <td key={i} className="r num">
                            {lv?.[k] !== undefined ? nf(lv[k], 1) : ''}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </div>
          )}
        </>
      )}
      {tab === 'scan' && (
        <>
          <Card>
            <div className="toolbar">
              <GroupSelect value={group} onChange={setGroup} />
              <Sel label="Scan" value={mode} onChange={setMode} options={[['narrow_cpr', 'Narrow CPR'], ['near_level', 'Price near a pivot level'], ['all', 'All (table)']]} />
              <Sel label="Method" value={kind} onChange={setKind} options={['classic', 'fibonacci', 'camarilla', 'woodie']} />
              {mode === 'narrow_cpr' && <Num label="CPR width % <" value={cprMax} onChange={setCprMax} step={0.05} />}
              {mode === 'near_level' && <Num label="Within %" value={near} onChange={setNear} step={0.05} />}
              <span className="spacer" />
              <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
                {scan.busy ? 'Scanning…' : '▶ Scan'}
              </button>
            </div>
          </Card>
          <Err msg={scan.error} />
          {scan.data && (
            <Card title={`${scan.data.rows.length} of ${scan.data.scanned}`} sub={`levels for ${scan.data.based_on}`}>
              <DataTable
                rows={scan.data.rows}
                csv="pivot-scan"
                cols={[
                  { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
                  { key: 'ltp', label: 'LTP', fmt: 'num' },
                  { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
                  { key: 'cpr_width', label: 'CPR %', fmt: 'num' },
                  { key: 'cpr_type', label: 'CPR' },
                  { key: 'nearest', label: 'Nearest' },
                  { key: 'nearest_level', label: 'Level', fmt: 'num' },
                  { key: 'dist_pct', label: 'Dist %', fmt: 'pct' },
                  ...['S2', 'S1', 'P', 'R1', 'R2'].map((k) => ({ key: k, label: k, fmt: 'num' as const })),
                ]}
              />
            </Card>
          )}
        </>
      )}
      {tab === 'gann' && (
        <>
          <div className="toolbar">
            <Num label="Price (0 = symbol LTP)" value={price} onChange={setPrice} />
          </div>
          <Err msg={gann.error} />
          {gann.data && (
            <div className="grid" style={{ gridTemplateColumns: '340px minmax(0,1fr)' }}>
              <Card title={`Square of 9 — ${nf(gann.data.price)}`}>
                <div className="small">
                  Buy above <b className="up mono">{nf(gann.data.buy_above)}</b> → targets {gann.data.targets_up.map((x: number) => nf(x)).join(', ')}
                </div>
                <div className="small" style={{ marginTop: 4 }}>
                  Sell below <b className="down mono">{nf(gann.data.sell_below)}</b> → targets {gann.data.targets_down.map((x: number) => nf(x)).join(', ')}
                </div>
                <hr className="sep" />
                <div className="tbl-wrap short">
                  <table className="t">
                    <thead>
                      <tr>
                        <th>Degree</th>
                        <th className="r">Resistance</th>
                        <th className="r">Support</th>
                      </tr>
                    </thead>
                    <tbody>
                      {gann.data.resistances.slice(0, 16).map((r: any, i: number) => (
                        <tr key={r.degree}>
                          <td>{r.degree}°</td>
                          <td className="r num up">{nf(r.price)}</td>
                          <td className="r num down">{nf(gann.data.supports[i]?.price)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
              <Card title="Square-of-9 spiral" sub="cardinal cross (cyan) and diagonals (violet) are the strongest levels">
                <table className="gann" style={{ borderCollapse: 'collapse', margin: '0 auto' }}>
                  <tbody>
                    {gann.data.grid.map((row: any[], i: number) => (
                      <tr key={i}>
                        {row.map((c, j) => (
                          <td key={j} className={i === 4 && j === 4 ? 'center' : c.cross ? 'cross' : c.diag ? 'diag' : ''}>
                            {nf(c.v, 0)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </div>
          )}
        </>
      )}
    </Page>
  );
}
