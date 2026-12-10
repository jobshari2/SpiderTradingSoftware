import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, RuleSet } from '../api';
import ConditionBuilder, { describeRules } from '../components/ConditionBuilder';
import { Card, Err, GroupSelect, Num, Page, Sel, TfSelect } from '../components/ui';
import { useLoad } from '../hooks';

const blank = () => ({
  name: 'My strategy',
  tf: '5m',
  side: 'BUY',
  universe: { group: 'NIFTY 50' },
  entry: { logic: 'AND', conditions: [] } as RuleSet,
  exit: { logic: 'OR', conditions: [] } as RuleSet,
  instrument: { mode: 'equity', option_action: 'BUY', strike_offset: 0, expiry_index: 0 },
  sizing: { capital: 100000, lots: 1, qty: 0 },
  risk: {
    targets: [{ pct: 1, qty_pct: 100 }],
    stops: [{ pct: 0.75, qty_pct: 100 }],
    sl_to_cost_after_t1: false,
    trail: { mode: 'none', pct: 0.5, activate_pct: 0.5 },
    entry_start: '09:20',
    entry_end: '14:45',
    exit_all: '15:15',
    max_trades_per_day: 6,
    max_open: 4,
    day_loss_limit: 5000,
    day_profit_limit: 0,
  },
});

function Ladder({ label, rows, onChange }: { label: string; rows: { pct: number; qty_pct: number }[]; onChange: (r: any[]) => void }) {
  return (
    <div>
      <div className="muted small">{label}</div>
      {rows.map((r, i) => (
        <div className="row" key={i} style={{ marginBottom: 4 }}>
          <span className="small">#{i + 1}</span>
          <Num label="% from entry" value={r.pct} step={0.05} onChange={(v) => onChange(rows.map((x, j) => (j === i ? { ...x, pct: v } : x)))} />
          <Num label="% of qty" value={r.qty_pct} onChange={(v) => onChange(rows.map((x, j) => (j === i ? { ...x, qty_pct: v } : x)))} />
          <button className="sm ghost" onClick={() => onChange(rows.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      {rows.length < 4 && (
        <button className="sm" onClick={() => onChange([...rows, { pct: (rows[rows.length - 1]?.pct || 0.5) * 2, qty_pct: 50 }])}>
          + add
        </button>
      )}
    </div>
  );
}

export default function AlgoBuilder() {
  const tpl = useLoad(() => api.get('/algo/templates'), []);
  const st = useLoad(() => api.get('/algo/state'), []);
  const [s, setS] = useState<any>(blank());
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');
  const nav = useNavigate();
  const set = (path: string, v: any) => {
    const keys = path.split('.');
    const n = structuredClone(s);
    let o = n;
    for (const k of keys.slice(0, -1)) o = o[k] = o[k] ?? {};
    o[keys[keys.length - 1]] = v;
    setS(n);
  };
  const load = (t: any) => setS({ ...blank(), ...structuredClone(t), exit: t.exit || { logic: 'OR', conditions: [] }, risk: { ...blank().risk, ...t.risk }, instrument: { ...blank().instrument, ...(t.instrument || {}) }, sizing: { ...blank().sizing, ...(t.sizing || {}) } });
  const save = async (start: boolean) => {
    try {
      setErr('');
      const body = { ...s, exit: s.exit?.conditions?.length ? s.exit : null };
      const r = await api.post('/algo/strategies', body);
      if (start) await api.post(`/algo/strategies/${r.id}/status`, { status: 'running' });
      setS({ ...s, id: r.id });
      setMsg(start ? 'Saved and started (paper trading).' : 'Saved.');
      st.reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const r = s.risk;
  return (
    <Page title="Algo Builder" sub="No-code intraday strategies — paper trading only, evaluated on every completed bar against live prices">
      <div className="note">
        Paper mode: signals open simulated positions at the live price (+2 bps slippage) and the risk engine manages targets, stops, trailing and time exits. Real broker orders are not placed.
      </div>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 300px' }}>
        <div>
          <Card title="Strategy">
            <div className="toolbar">
              <label className="f" style={{ minWidth: 240 }}>
                Name
                <input value={s.name} onChange={(e) => set('name', e.target.value)} />
              </label>
              <GroupSelect value={s.universe.group} onChange={(v) => set('universe.group', v)} label="Universe" />
              <TfSelect value={s.tf} onChange={(v) => set('tf', v)} intradayOnly />
              <Sel label="Direction" value={s.side} onChange={(v) => set('side', v)} options={[['BUY', 'Bullish (long)'], ['SELL', 'Bearish (short)']]} />
            </div>
          </Card>
          <div className="grid g2">
            <Card title="Entry rules" sub={describeRules(s.entry)}>
              <ConditionBuilder value={s.entry} onChange={(v) => set('entry', v)} defaultTf={s.tf} />
            </Card>
            <Card title="Exit rules (optional)" sub={describeRules(s.exit)}>
              <ConditionBuilder value={s.exit || { logic: 'OR', conditions: [] }} onChange={(v) => set('exit', v)} defaultTf={s.tf} />
            </Card>
          </div>
          <div className="grid g2">
            <Card title="Instrument & size">
              <div className="toolbar">
                <Sel label="Trade" value={s.instrument.mode} onChange={(v) => set('instrument.mode', v)} options={[['equity', 'Cash equity'], ['future', 'Near-month future'], ['option', 'Option (ATM ± n)']]} />
                {s.instrument.mode === 'option' && (
                  <>
                    <Sel label="Option action" value={s.instrument.option_action} onChange={(v) => set('instrument.option_action', v)} options={[['BUY', 'Buy (CE for long / PE for short)'], ['SELL', 'Sell (PE for long / CE for short)']]} />
                    <Num label="Strikes OTM" value={s.instrument.strike_offset} onChange={(v) => set('instrument.strike_offset', v)} />
                    <Sel label="Expiry" value={String(s.instrument.expiry_index)} onChange={(v) => set('instrument.expiry_index', Number(v))} options={[['0', 'Current'], ['1', 'Next']]} />
                  </>
                )}
                {s.instrument.mode === 'equity' ? (
                  <>
                    <Num label="Capital / trade ₹" value={s.sizing.capital} onChange={(v) => set('sizing.capital', v)} />
                    <Num label="or fixed qty" value={s.sizing.qty} onChange={(v) => set('sizing.qty', v)} />
                  </>
                ) : (
                  <Num label="Lots" value={s.sizing.lots} onChange={(v) => set('sizing.lots', v)} min={1} />
                )}
              </div>
              <div className="muted small">Targets/stops are measured on the traded instrument's price.</div>
            </Card>
            <Card title="Session & daily guards">
              <div className="toolbar">
                <label className="f">
                  Entries from
                  <input type="time" value={r.entry_start} onChange={(e) => set('risk.entry_start', e.target.value)} />
                </label>
                <label className="f">
                  Entries until
                  <input type="time" value={r.entry_end} onChange={(e) => set('risk.entry_end', e.target.value)} />
                </label>
                <label className="f">
                  Square-off all at
                  <input type="time" value={r.exit_all} onChange={(e) => set('risk.exit_all', e.target.value)} />
                </label>
                <Num label="Max trades / day" value={r.max_trades_per_day} onChange={(v) => set('risk.max_trades_per_day', v)} />
                <Num label="Max open" value={r.max_open} onChange={(v) => set('risk.max_open', v)} />
                <Num label="Daily loss limit ₹" value={r.day_loss_limit} onChange={(v) => set('risk.day_loss_limit', v)} />
                <Num label="Daily profit lock ₹" value={r.day_profit_limit} onChange={(v) => set('risk.day_profit_limit', v)} />
              </div>
            </Card>
          </div>
          <Card title="Risk management" sub="multi-level targets and stops, breakeven shift, trailing">
            <div className="grid g3">
              <Ladder label="Targets" rows={r.targets} onChange={(v) => set('risk.targets', v)} />
              <Ladder label="Stop losses" rows={r.stops} onChange={(v) => set('risk.stops', v)} />
              <div>
                <label className="row small">
                  <input type="checkbox" checked={!!r.sl_to_cost_after_t1} onChange={(e) => set('risk.sl_to_cost_after_t1', e.target.checked)} /> Move stop to cost after target 1
                </label>
                <div className="toolbar" style={{ marginTop: 6 }}>
                  <Sel label="Trailing stop" value={r.trail.mode} onChange={(v) => set('risk.trail.mode', v)} options={[['none', 'None'], ['pct', 'Percent trail'], ['indicator', 'Indicator (underlying)']]} />
                  {r.trail.mode === 'pct' && (
                    <>
                      <Num label="Trail %" value={r.trail.pct} step={0.05} onChange={(v) => set('risk.trail.pct', v)} />
                      <Num label="Activate after %" value={r.trail.activate_pct} step={0.05} onChange={(v) => set('risk.trail.activate_pct', v)} />
                    </>
                  )}
                  {r.trail.mode === 'indicator' && (
                    <Sel
                      label="Trail on"
                      value={JSON.stringify(r.trail.ind || {})}
                      onChange={(v) => set('risk.trail.ind', JSON.parse(v))}
                      options={[
                        [JSON.stringify({ ind: 'SUPERTREND', params: [10, 3], output: 'value' }), 'Supertrend(10,3)'],
                        [JSON.stringify({ ind: 'EMA', params: [20] }), 'EMA 20'],
                        [JSON.stringify({ ind: 'VWAP' }), 'VWAP'],
                        [JSON.stringify({ ind: 'PSAR' }), 'Parabolic SAR'],
                      ]}
                    />
                  )}
                </div>
              </div>
            </div>
          </Card>
          <Err msg={err} />
          {msg && <div className="note">{msg} <a href="/algo-monitor" onClick={(e) => (e.preventDefault(), nav('/algo-monitor'))}>Open Algo Monitor →</a></div>}
          <div className="row">
            <button onClick={() => save(false)}>Save</button>
            <button className="primary" onClick={() => save(true)} disabled={!s.entry.conditions.length}>
              Save & start (paper)
            </button>
            <button onClick={() => nav('/backtest', { state: { rules: s.entry, tf: s.tf, group: s.universe.group } })}>Backtest entry rules →</button>
            <button className="ghost" onClick={() => setS(blank())}>
              New
            </button>
          </div>
        </div>
        <div>
          <Card title="Templates">
            {(tpl.data?.templates || []).map((t: any) => (
              <div key={t.name} style={{ padding: '4px 0', borderBottom: '1px solid var(--border)' }}>
                <a href="#" onClick={(e) => (e.preventDefault(), load(t))}>
                  {t.name}
                </a>
                <div className="small muted">
                  {t.tf} · {t.universe.group}
                </div>
              </div>
            ))}
          </Card>
          <Card title="Saved strategies">
            {(st.data?.strategies || []).map((x: any) => (
              <div key={x.id} className="row" style={{ padding: '3px 0' }}>
                <span className={'dot ' + (x.status === 'running' ? 'on' : '')} />
                <a href="#" style={{ flex: 1 }} onClick={(e) => (e.preventDefault(), load(x), setS((p: any) => ({ ...p, id: x.id, status: x.status })))}>
                  {x.name}
                </a>
                <span className="badge">{x.status}</span>
              </div>
            ))}
            {!st.data?.strategies?.length && <div className="muted small">None yet</div>}
          </Card>
        </div>
      </div>
    </Page>
  );
}
