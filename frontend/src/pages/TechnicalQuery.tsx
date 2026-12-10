import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, Operand, RuleSet } from '../api';
import ConditionBuilder, { describeRules } from '../components/ConditionBuilder';
import DataTable, { Col } from '../components/DataTable';
import { Card, Err, GroupSelect, Page, SymLink, TfSelect } from '../components/ui';
import { useAction, useLoad, useStored } from '../hooks';

const PRESETS: { name: string; tf: string; rules: RuleSet }[] = [
  {
    name: 'RSI(14) crosses above 60 on 15m, daily trend up',
    tf: '15m',
    rules: {
      logic: 'AND',
      conditions: [
        { left: { ind: 'RSI', params: [14] }, op: 'crosses_above', right: { value: 60 }, within: 2 },
        { left: { ind: 'PRICE', output: 'close', tf: 'D' }, op: 'gt', right: { ind: 'EMA', params: [50], tf: 'D' } },
      ],
    },
  },
  {
    name: 'Supertrend buy + above VWAP (5m)',
    tf: '5m',
    rules: {
      logic: 'AND',
      conditions: [
        { left: { ind: 'SUPERTREND', params: [10, 3], output: 'direction' }, op: 'eq', right: { value: 1 } },
        { left: { ind: 'PRICE', output: 'close' }, op: 'gt', right: { ind: 'VWAP' } },
      ],
    },
  },
  {
    name: 'Bollinger squeeze breakout (daily)',
    tf: 'D',
    rules: {
      logic: 'AND',
      conditions: [
        { left: { ind: 'PRICE', output: 'close' }, op: 'crosses_above', right: { ind: 'BB', params: [20, 2], output: 'upper' }, within: 1 },
        { left: { ind: 'RELVOL', params: [20] }, op: 'gt', right: { value: 1.5 } },
      ],
    },
  },
  {
    name: 'Golden cross 50/200 (daily)',
    tf: 'D',
    rules: { logic: 'AND', conditions: [{ left: { ind: 'SMA', params: [50] }, op: 'crosses_above', right: { ind: 'SMA', params: [200] }, within: 5 }] },
  },
  {
    name: 'MACD bullish cross with ADX > 25 (60m)',
    tf: '60m',
    rules: {
      logic: 'AND',
      conditions: [
        { left: { ind: 'MACD', output: 'macd' }, op: 'crosses_above', right: { ind: 'MACD', output: 'signal' }, within: 2 },
        { left: { ind: 'ADX', params: [14], output: 'adx' }, op: 'gt', right: { value: 25 } },
      ],
    },
  },
];

export default function TechnicalQuery() {
  const [group, setGroup] = useStored('tq.group', 'NIFTY 50');
  const [tf, setTf] = useStored('tq.tf', 'D');
  const [rules, setRules] = useStored<RuleSet>('tq.rules', PRESETS[0].rules);
  const [cols, setCols] = useStored<Operand[]>('tq.cols', [{ ind: 'RSI', params: [14], label: 'RSI' }]);
  const [name, setName] = useState('');
  const saved = useLoad(() => api.get('/queries/technical'), []);
  const scan = useAction(() => api.post('/scan/technical', { group, tf, rules, columns: cols }));
  const nav = useNavigate();
  const resCols: Col[] = [
    { key: 'symbol', label: 'Symbol', render: (r) => <SymLink s={r.symbol} /> },
    { key: 'ltp', label: 'LTP', fmt: 'num' },
    { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
    { key: 'volume', label: 'Volume', fmt: 'big' },
    ...cols.map((c) => ({ key: c.label || c.ind || 'col', label: c.label || c.ind, fmt: 'num' as const })),
  ];
  return (
    <Page title="Technical Query" sub="Multi-timeframe indicator conditions over any group of stocks">
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 300px' }}>
        <Card title="Conditions" sub={describeRules(rules)}>
          <div className="toolbar">
            <GroupSelect value={group} onChange={setGroup} />
            <TfSelect value={tf} onChange={setTf} label="Scan timeframe" />
            <label className="f">
              Preset
              <select
                value=""
                onChange={(e) => {
                  const p = PRESETS[Number(e.target.value)];
                  if (p) {
                    setRules(p.rules);
                    setTf(p.tf);
                  }
                }}
              >
                <option value="">Load a preset…</option>
                {PRESETS.map((p, i) => (
                  <option key={i} value={i}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <ConditionBuilder value={rules} onChange={setRules} defaultTf={tf} />
          <hr className="sep" />
          <div className="row">
            <span className="muted small">Report columns:</span>
            {cols.map((c, i) => (
              <span className="chip" key={i}>
                {c.label}
                <button onClick={() => setCols(cols.filter((_, j) => j !== i))}>✕</button>
              </span>
            ))}
            <select
              value=""
              onChange={(e) => {
                const m: Record<string, Operand> = {
                  RSI: { ind: 'RSI', params: [14], label: 'RSI' },
                  ADX: { ind: 'ADX', params: [14], output: 'adx', label: 'ADX' },
                  'EMA 20': { ind: 'EMA', params: [20], label: 'EMA20' },
                  'EMA 50': { ind: 'EMA', params: [50], label: 'EMA50' },
                  'Rel. volume': { ind: 'RELVOL', params: [20], label: 'RelVol' },
                  ATR: { ind: 'ATR', params: [14], label: 'ATR' },
                  'MFI': { ind: 'MFI', params: [14], label: 'MFI' },
                  '% chg 5 bars': { ind: 'CHANGE', params: [5], label: 'Chg5' },
                  'Daily RSI': { ind: 'RSI', params: [14], tf: 'D', label: 'RSI_D' },
                };
                if (m[e.target.value]) setCols([...cols, m[e.target.value]]);
              }}
            >
              <option value="">+ column…</option>
              {['RSI', 'ADX', 'EMA 20', 'EMA 50', 'Rel. volume', 'ATR', 'MFI', '% chg 5 bars', 'Daily RSI'].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            <span className="spacer" />
            <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
              {scan.busy ? 'Scanning…' : '▶ Run scan'}
            </button>
          </div>
        </Card>
        <Card title="Saved queries">
          <div className="row" style={{ marginBottom: 6 }}>
            <input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} style={{ flex: 1 }} />
            <button
              disabled={!name}
              onClick={async () => {
                await api.post('/queries/technical', { name, group, tf, rules, columns: cols });
                setName('');
                saved.reload();
              }}
            >
              Save
            </button>
          </div>
          {(saved.data?.queries || []).map((q: any) => (
            <div key={q.id} className="row small" style={{ justifyContent: 'space-between', padding: '3px 0' }}>
              <a
                href="#"
                onClick={(e) => {
                  e.preventDefault();
                  setRules(q.rules);
                  setTf(q.tf);
                  setGroup(q.group);
                  setCols(q.columns || []);
                }}
              >
                {q.name}
              </a>
              <button
                className="sm ghost"
                onClick={async () => {
                  await api.del('/queries/technical/' + q.id);
                  saved.reload();
                }}
              >
                ✕
              </button>
            </div>
          ))}
          {!saved.data?.queries?.length && <div className="muted small">No saved queries yet</div>}
          <hr className="sep" />
          <button className="sm" onClick={() => nav('/backtest', { state: { rules, tf, group } })}>
            Backtest these conditions →
          </button>
        </Card>
      </div>
      <Err msg={scan.error} />
      {scan.data && (
        <Card title={`Results: ${scan.data.matched} of ${scan.data.scanned}`} sub={`${scan.data.seconds}s · ${scan.data.description}`}>
          <DataTable rows={scan.data.rows} cols={resCols} csv="technical-query" />
        </Card>
      )}
    </Page>
  );
}
