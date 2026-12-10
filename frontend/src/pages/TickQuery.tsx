import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Page, SymLink } from '../components/ui';
import { useLoad } from '../hooks';

export default function TickQuery() {
  const help = useLoad(() => api.get('/formula/help'), []);
  const { data, error, reload } = useLoad(() => api.get('/tickquery'), [], 2000);
  const [form, setForm] = useState<any>({ name: '', formula: 'close>phigh and close=high', group: 'F&O STOCKS', min_tick_qty: 0, cooldown_min: 5, active: true });
  const [err, setErr] = useState('');
  const [sel, setSel] = useState<string | null>(null);
  const [sound, setSound] = useState(false);
  const save = async (q: any) => {
    try {
      await api.post('/tickquery', q);
      setErr('');
      reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const queries = data?.queries || [];
  const cur = queries.find((q: any) => q.id === sel) || queries[0];
  const lastCount = cur?.hits?.length || 0;
  if (sound && lastCount && (window as any).__tqLast !== undefined && lastCount > (window as any).__tqLast) {
    try {
      const a = new AudioContext();
      const o = a.createOscillator();
      o.connect(a.destination);
      o.frequency.value = 880;
      o.start();
      o.stop(a.currentTime + 0.12);
    } catch {
      /* no audio */
    }
  }
  (window as any).__tqLast = lastCount;
  return (
    <Page title="Tick Query" sub={`Formulas evaluated on every live tick · ${data?.market_open ? 'market open' : 'market closed — runs when ticks arrive'}`}>
      <div className="grid" style={{ gridTemplateColumns: '420px minmax(0,1fr)' }}>
        <div>
          <Card title="New tick query">
            <label className="f">
              Name
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </label>
            <label className="f" style={{ marginTop: 6 }}>
              Formula
              <textarea rows={3} value={form.formula} onChange={(e) => setForm({ ...form, formula: e.target.value })} spellCheck={false} />
            </label>
            <div className="row" style={{ marginTop: 6 }}>
              <GroupSelect value={form.group} onChange={(g) => setForm({ ...form, group: g })} />
              <label className="f">
                Min tick qty
                <input type="number" value={form.min_tick_qty} onChange={(e) => setForm({ ...form, min_tick_qty: Number(e.target.value) })} />
              </label>
              <label className="f">
                Re-alert after (min)
                <input type="number" value={form.cooldown_min} onChange={(e) => setForm({ ...form, cooldown_min: Number(e.target.value) })} />
              </label>
            </div>
            <Err msg={err} />
            <div className="row" style={{ marginTop: 8 }}>
              <button className="primary" onClick={() => save(form)}>
                Start query
              </button>
              <span className="muted small">Presets:</span>
              <select value="" onChange={(e) => e.target.value && setForm({ ...form, formula: e.target.value, name: help.data.tick_presets.find((p: any) => p.formula === e.target.value)?.name })}>
                <option value="">choose…</option>
                {(help.data?.tick_presets || []).map((p: any) => (
                  <option key={p.formula} value={p.formula}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          </Card>
          <Card title="Running queries">
            {queries.map((q: any) => (
              <div key={q.id} className="row" style={{ padding: '4px 0', borderBottom: '1px solid var(--border)', background: cur?.id === q.id ? 'var(--panel2)' : undefined }}>
                <span className={'dot ' + (q.active ? 'on' : '')} />
                <a href="#" onClick={(e) => (e.preventDefault(), setSel(q.id))} style={{ flex: 1 }}>
                  <b>{q.name}</b>
                  <div className="small muted mono">{q.formula}</div>
                </a>
                <span className="badge blue">{q.hits.length}</span>
                <button className="sm" onClick={() => save({ ...q, active: !q.active })}>
                  {q.active ? 'Pause' : 'Resume'}
                </button>
                <button className="sm ghost" onClick={async () => (await api.del('/tickquery/' + q.id), reload())}>
                  ✕
                </button>
              </div>
            ))}
            {!queries.length && <div className="muted small">No tick queries yet.</div>}
          </Card>
        </div>
        <Card title={cur ? `Alerts: ${cur.name}` : 'Alerts'} right={<label className="row small"><input type="checkbox" checked={sound} onChange={(e) => setSound(e.target.checked)} /> sound</label>}>
          <Err msg={error} />
          <DataTable
            rows={cur?.hits || []}
            empty="No alerts yet — they stream in here as ticks satisfy the formula."
            cols={[
              { key: 'time', label: 'Time' },
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'ltp', label: 'LTP', fmt: 'num' },
              { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
              { key: 'tick_qty', label: 'Tick qty', fmt: 'big' },
              { key: 'qty', label: 'Day qty', fmt: 'big' },
              { key: 'chg1m', label: '1-min %', fmt: 'pct' },
            ]}
            csv="tick-alerts"
          />
        </Card>
      </div>
    </Page>
  );
}
