import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Num, Page, Sel } from '../components/ui';
import { cls, nf } from '../format';
import { useLoad } from '../hooks';
import { UnderlyingPicker } from './OptionChain';

const blank = () => ({
  name: 'Short straddle',
  underlying: 'NIFTY',
  expiry_index: 0,
  legs: [
    { kind: 'CE', offset: 0, side: 'SELL', lots: 1 },
    { kind: 'PE', offset: 0, side: 'SELL', lots: 1 },
  ],
  entry: { time: '09:20', condition: '', value: 0 },
  exit: { target_pct: 40, stop_pct: 25, target_amt: 0, stop_amt: 0, time: '15:15' },
  adjust: { delta_neutral: false, max_delta: 0.15 },
});

export default function OptionAlgos() {
  const { data: d, error, reload } = useLoad(() => api.get('/optalgo/state'), [], 3000);
  const [s, setS] = useState<any>(blank());
  const [prev, setPrev] = useState<any>(null);
  const [err, setErr] = useState('');
  const set = (k: string, v: any) => setS({ ...s, [k]: v });
  const act = async (f: () => Promise<any>) => {
    try {
      await f();
      setErr('');
      reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const preview = () => act(async () => setPrev(await api.post('/optalgo/preview', s)));
  return (
    <Page title="Option Algos" sub="Straddles, strangles, condors and custom baskets relative to ATM — time/premium entry, combined-P&L exits, delta-neutral rolling (paper)">
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 300px' }}>
        <Card title="Basket strategy">
          <div className="toolbar">
            <label className="f" style={{ minWidth: 220 }}>
              Name
              <input value={s.name} onChange={(e) => set('name', e.target.value)} />
            </label>
            <UnderlyingPicker value={s.underlying} onChange={(v) => set('underlying', v)} />
            <Sel label="Expiry" value={String(s.expiry_index)} onChange={(v) => set('expiry_index', Number(v))} options={[['0', 'Current'], ['1', 'Next'], ['2', 'Far']]} />
          </div>
          <table className="t" style={{ marginBottom: 8 }}>
            <thead>
              <tr>
                <th>Side</th>
                <th>Type</th>
                <th>Strike (ATM ± n)</th>
                <th>Lots</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {s.legs.map((l: any, i: number) => {
                const upd = (k: string, v: any) => set('legs', s.legs.map((x: any, j: number) => (j === i ? { ...x, [k]: v } : x)));
                return (
                  <tr key={i}>
                    <td>
                      <select value={l.side} onChange={(e) => upd('side', e.target.value)}>
                        <option>BUY</option>
                        <option>SELL</option>
                      </select>
                    </td>
                    <td>
                      <select value={l.kind} onChange={(e) => upd('kind', e.target.value)}>
                        <option>CE</option>
                        <option>PE</option>
                      </select>
                    </td>
                    <td>
                      <input type="number" value={l.offset} onChange={(e) => upd('offset', Number(e.target.value))} />
                    </td>
                    <td>
                      <input type="number" value={l.lots} min={1} onChange={(e) => upd('lots', Number(e.target.value))} />
                    </td>
                    <td>
                      <button className="sm ghost" onClick={() => set('legs', s.legs.filter((_: any, j: number) => j !== i))}>
                        ✕
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button className="sm" onClick={() => set('legs', [...s.legs, { kind: 'CE', offset: 1, side: 'BUY', lots: 1 }])}>
            + leg
          </button>
          <hr className="sep" />
          <div className="toolbar">
            <label className="f">
              Enter at
              <input type="time" value={s.entry.time} onChange={(e) => set('entry', { ...s.entry, time: e.target.value })} />
            </label>
            <Sel label="Entry condition" value={s.entry.condition || ''} onChange={(v) => set('entry', { ...s.entry, condition: v })} options={[['', 'Time only'], ['premium_above', 'Combined premium ≥'], ['premium_below', 'Combined premium ≤']]} />
            {s.entry.condition && <Num label="Premium (per lot)" value={s.entry.value} onChange={(v) => set('entry', { ...s.entry, value: v })} />}
            <Num label="Target % of credit" value={s.exit.target_pct} onChange={(v) => set('exit', { ...s.exit, target_pct: v })} />
            <Num label="Stop % of credit" value={s.exit.stop_pct} onChange={(v) => set('exit', { ...s.exit, stop_pct: v })} />
            <Num label="Target ₹" value={s.exit.target_amt} onChange={(v) => set('exit', { ...s.exit, target_amt: v })} />
            <Num label="Stop ₹" value={s.exit.stop_amt} onChange={(v) => set('exit', { ...s.exit, stop_amt: v })} />
            <label className="f">
              Exit at
              <input type="time" value={s.exit.time} onChange={(e) => set('exit', { ...s.exit, time: e.target.value })} />
            </label>
            <label className="row small">
              <input type="checkbox" checked={s.adjust.delta_neutral} onChange={(e) => set('adjust', { ...s.adjust, delta_neutral: e.target.checked })} /> Delta-neutral rolling
            </label>
            {s.adjust.delta_neutral && <Num label="Max |net delta| per lot" value={s.adjust.max_delta} step={0.05} onChange={(v) => set('adjust', { ...s.adjust, max_delta: v })} />}
          </div>
          <Err msg={err} />
          <div className="row">
            <button onClick={preview}>Preview legs on live chain</button>
            <button onClick={() => act(async () => setS({ ...s, ...(await api.post('/optalgo/strategies', s)) }))}>Save</button>
            <button
              className="primary"
              onClick={() =>
                act(async () => {
                  const r = await api.post('/optalgo/strategies', s);
                  await api.post(`/optalgo/strategies/${r.id}/status`, { status: 'running' });
                  setS(blank());
                })
              }
            >
              Save & arm (paper)
            </button>
          </div>
          {prev && !prev.error && (
            <div style={{ marginTop: 8 }}>
              <div className="small muted">
                {s.underlying} spot {nf(prev.spot)} · expiry {prev.expiry} · lot {prev.lot} · net credit ₹{nf(prev.credit, 0)} · net delta {nf(prev.net_delta, 3)}
              </div>
              <DataTable
                rows={prev.legs}
                cols={[
                  { key: 'side', label: 'Side' },
                  { key: 'kind', label: 'Type' },
                  { key: 'strike', label: 'Strike', fmt: 'num0' },
                  { key: 'lots', label: 'Lots', fmt: 'num0' },
                  { key: 'ltp', label: 'LTP', fmt: 'num' },
                  { key: 'iv', label: 'IV', fmt: 'num' },
                  { key: 'delta', label: 'Delta', fmt: 'num' },
                ]}
              />
            </div>
          )}
          {prev?.error && <div className="err">{prev.error}</div>}
        </Card>
        <Card title="Templates">
          {Object.entries(d?.templates || {}).map(([name, t]: any) => (
            <div key={name} style={{ padding: '4px 0' }}>
              <a href="#" onClick={(e) => (e.preventDefault(), setS({ ...blank(), ...t, name, entry: { ...blank().entry, ...t.entry }, exit: { ...blank().exit, ...t.exit }, adjust: { ...blank().adjust, ...t.adjust } }), setPrev(null))}>
                {name}
              </a>
            </div>
          ))}
        </Card>
      </div>
      <Err msg={error} />
      <Card title="Armed & running baskets" sub={d?.market_open ? 'market open' : 'market closed — armed baskets enter at their time on the next session'}>
        {(d?.strategies || []).map((x: any) => {
          const b = x.basket;
          return (
            <div key={x.id} className="card" style={{ background: 'var(--panel2)' }}>
              <div className="row">
                <b>{x.name}</b>
                <span className="muted small">
                  {x.underlying} · {x.legs.length} legs · enter {x.entry?.time} · exit {x.exit?.time}
                </span>
                <span className={'badge ' + (x.status === 'running' ? 'green' : '')}>{x.status}</span>
                {b && <span className={'badge ' + (b.status === 'open' ? 'blue' : '')}>basket {b.status}</span>}
                <span className="spacer" />
                {b && <b className={'mono ' + cls(b.pnl)}>₹{nf(b.pnl, 0)}</b>}
                {x.status !== 'running' ? (
                  <button className="sm" onClick={() => act(() => api.post(`/optalgo/strategies/${x.id}/status`, { status: 'running' }))}>
                    Arm
                  </button>
                ) : (
                  <button className="sm" onClick={() => act(() => api.post(`/optalgo/strategies/${x.id}/status`, { status: 'stopped' }))}>
                    Disarm & exit
                  </button>
                )}
                {!b || b.status !== 'open' ? (
                  <button className="sm" onClick={() => act(() => api.post(`/optalgo/strategies/${x.id}/enter`))}>
                    Enter now
                  </button>
                ) : (
                  <button className="sm danger" onClick={() => act(() => api.post(`/optalgo/strategies/${x.id}/exit`))}>
                    Exit basket
                  </button>
                )}
                <button className="sm ghost" onClick={() => act(() => api.del('/optalgo/strategies/' + x.id))}>
                  ✕
                </button>
              </div>
              {b && (
                <>
                  <div className="small muted" style={{ margin: '4px 0' }}>
                    expiry {b.expiry} · entered {b.entry_time?.slice(11)} · credit ₹{nf(b.entry_credit, 0)} · net Δ {nf(b.net_delta, 3)} · spot {nf(b.spot)} · adjustments {b.adjustments} · max ₹{nf(b.max_pnl, 0)} / min ₹{nf(b.min_pnl, 0)}
                  </div>
                  <DataTable
                    rows={b.legs}
                    cols={[
                      { key: 'symbol', label: 'Leg' },
                      { key: 'side', label: 'Side' },
                      { key: 'qty', label: 'Qty', fmt: 'num0' },
                      { key: 'entry', label: 'Entry', fmt: 'num' },
                      { key: 'ltp', label: 'LTP', fmt: 'num' },
                      { key: 'delta', label: 'Δ', fmt: 'num' },
                      { key: 'pnl', label: 'P&L', fmt: 'chg', render: (l: any) => <span className={cls(l.closed ? l.realized : l.pnl)}>{nf(l.closed ? l.realized : l.pnl, 0)}</span> },
                      { key: 'closed', label: '', render: (l: any) => (l.closed ? <span className="badge">rolled/closed</span> : '') },
                    ]}
                  />
                </>
              )}
            </div>
          );
        })}
        {!d?.strategies?.length && <div className="muted small">No option algos yet.</div>}
      </Card>
      <Card title="Activity log">
        <DataTable
          rows={d?.log || []}
          empty="No activity today."
          cols={[
            { key: 'time', label: 'Time' },
            { key: 'strategy', label: 'Strategy' },
            { key: 'action', label: 'Action' },
            { key: 'note', label: 'Note' },
            { key: 'pnl', label: 'P&L', fmt: 'chg' },
          ]}
        />
      </Card>
    </Page>
  );
}
