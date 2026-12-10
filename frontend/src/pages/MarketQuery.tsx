import { useState } from 'react';
import { api } from '../api';
import DataTable, { Col } from '../components/DataTable';
import { Card, Err, GroupSelect, Page, SymLink } from '../components/ui';
import { useAction, useLoad, useStored } from '../hooks';

export default function MarketQuery() {
  const help = useLoad(() => api.get('/formula/help'), []);
  const [group, setGroup] = useStored('mq.group', 'F&O STOCKS');
  const [formula, setFormula] = useStored('mq.formula', 'CLOSE>PHIGHEST AND QTY>PAVGQTY');
  const [filters, setFilters] = useStored<any>('mq.filters', { min_price: '', max_price: '', min_chg: '', max_chg: '', min_qty: '', min_value_lakh: '' });
  const [extra, setExtra] = useStored<string[]>('mq.extra', ['PHIGHEST', 'PAVGQTY']);
  const [auto, setAuto] = useState(false);
  const [name, setName] = useState('');
  const saved = useLoad(() => api.get('/queries/market'), []);
  const scan = useAction(() => api.post('/scan/market', { group, formula, filters, columns: extra }));
  const checked = useAction((f: string) => api.post('/formula/check', { formula: f }));
  useLoad(() => (auto ? scan.run() : Promise.resolve(null)), [auto], auto ? 10000 : 0);
  const vars = help.data?.variables || {};
  const cols: Col[] = [
    { key: 'symbol', label: 'Symbol', render: (r) => <SymLink s={r.symbol} /> },
    { key: 'ltp', label: 'LTP', fmt: 'num' },
    { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
    { key: 'open', label: 'Open', fmt: 'num' },
    { key: 'high', label: 'High', fmt: 'num' },
    { key: 'low', label: 'Low', fmt: 'num' },
    { key: 'pclose', label: 'P.Close', fmt: 'num' },
    { key: 'qty', label: 'Qty', fmt: 'big' },
    { key: 'value_lakh', label: 'Value ₹L', fmt: 'num' },
    ...extra.map((k) => ({ key: k, label: k, fmt: 'num' as const })),
  ];
  const F = (k: string, label: string) => (
    <label className="f">
      {label}
      <input type="number" value={filters[k]} onChange={(e) => setFilters({ ...filters, [k]: e.target.value })} />
    </label>
  );
  return (
    <Page title="Market Query" sub="Spider-style formula over live quotes + daily history (PHIGH, PCLOSE2, PAVGQTY, …)">
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 340px' }}>
        <Card title="Formula">
          <textarea rows={3} value={formula} onChange={(e) => setFormula(e.target.value)} onBlur={() => formula && checked.run(formula)} spellCheck={false} />
          {checked.error && <div className="err">{checked.error}</div>}
          <div className="toolbar" style={{ marginTop: 8 }}>
            <GroupSelect value={group} onChange={setGroup} />
            {F('min_price', 'Rate from')}
            {F('max_price', 'Rate to')}
            {F('min_chg', '% chg from')}
            {F('max_chg', '% chg to')}
            {F('min_qty', 'Min qty')}
            {F('min_value_lakh', 'Min value ₹L')}
          </div>
          <div className="row">
            <span className="muted small">Extra columns:</span>
            {extra.map((k) => (
              <span className="chip" key={k}>
                {k}
                <button onClick={() => setExtra(extra.filter((x) => x !== k))}>✕</button>
              </span>
            ))}
            <select value="" onChange={(e) => e.target.value && !extra.includes(e.target.value) && setExtra([...extra, e.target.value])}>
              <option value="">+ column…</option>
              {Object.keys(vars).map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            <span className="spacer" />
            <label className="row small">
              <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> auto-refresh 10s
            </label>
            <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
              {scan.busy ? 'Running…' : '▶ Run'}
            </button>
          </div>
        </Card>
        <Card title="Presets & saved">
          {(help.data?.market_presets || []).map((p: any) => (
            <div key={p.name} className="small" style={{ padding: '2px 0' }}>
              <a href="#" onClick={(e) => (e.preventDefault(), setFormula(p.formula))}>
                {p.name}
              </a>
            </div>
          ))}
          <hr className="sep" />
          <div className="row" style={{ marginBottom: 4 }}>
            <input placeholder="Save as…" value={name} onChange={(e) => setName(e.target.value)} style={{ flex: 1 }} />
            <button disabled={!name} onClick={async () => (await api.post('/queries/market', { name, formula, group, filters, columns: extra }), setName(''), saved.reload())}>
              Save
            </button>
          </div>
          {(saved.data?.queries || []).map((q: any) => (
            <div key={q.id} className="row small" style={{ justifyContent: 'space-between' }}>
              <a href="#" onClick={(e) => (e.preventDefault(), setFormula(q.formula), setGroup(q.group), q.filters && setFilters(q.filters), q.columns && setExtra(q.columns))}>
                {q.name}
              </a>
              <button className="sm ghost" onClick={async () => (await api.del('/queries/market/' + q.id), saved.reload())}>
                ✕
              </button>
            </div>
          ))}
        </Card>
      </div>
      <Err msg={scan.error} />
      {scan.data && (
        <Card title={`${scan.data.matched} matches of ${scan.data.scanned}`} sub={`${scan.data.seconds}s${scan.data.levels_loading ? ' · daily history still loading for some symbols' : ''}`}>
          <DataTable rows={scan.data.rows} cols={cols} csv="market-query" />
        </Card>
      )}
      <Card title="Variables">
        <div className="grid g3 small">
          {Object.entries(vars).map(([k, v]: any) => (
            <div key={k}>
              <code className="f">{k}</code> <span className="muted">{v}</span>
            </div>
          ))}
        </div>
        <div className="small muted" style={{ marginTop: 6 }}>
          Operators: + − * / ( ) &gt; &lt; &gt;= &lt;= = &lt;&gt; AND OR NOT · functions: ABS MAX MIN ROUND SQRT
        </div>
      </Card>
    </Page>
  );
}
