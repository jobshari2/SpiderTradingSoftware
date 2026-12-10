import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Page, SymLink } from '../components/ui';
import { biasBadge } from '../format';
import { useLoad, useStored } from '../hooks';

export default function Events() {
  const [types, setTypes] = useStored<string[]>('ev.types', []);
  const [group, setGroup] = useStored('ev.group', '');
  const [symbol, setSymbol] = useState('');
  const { data, error } = useLoad(() => api.get('/events', { types: types.join(','), group, symbol: symbol.toUpperCase() }), [types.join(','), group, symbol], 3000);
  const [settings, setSettings] = useState<any>(null);
  const s = settings || data?.settings;
  const allTypes: Record<string, string> = data?.types || {};
  const toggle = (k: string) => setTypes(types.includes(k) ? types.filter((x) => x !== k) : [...types, k]);
  return (
    <Page title="Event Selector" sub={`Live market events detected on every tick · ${data?.market_open ? 'market open' : 'market closed — showing today\'s log'}`}>
      <div className="grid" style={{ gridTemplateColumns: '300px minmax(0,1fr)' }}>
        <div>
          <Card title="Event types" sub="none ticked = all">
            {Object.entries(allTypes).map(([k, l]) => (
              <label key={k} className="row small" style={{ padding: '2px 0' }}>
                <input type="checkbox" checked={types.includes(k)} onChange={() => toggle(k)} />
                <span style={{ flex: 1 }}>{l}</span>
                <span className="badge">{data?.counts?.[k] || 0}</span>
              </label>
            ))}
          </Card>
          <Card title="Filters">
            <GroupSelect value={group} onChange={setGroup} allowEmpty />
            <label className="f" style={{ marginTop: 6 }}>
              Symbol
              <input value={symbol} onChange={(e) => setSymbol(e.target.value)} placeholder="any" />
            </label>
          </Card>
          {s && (
            <Card title="Thresholds">
              {[
                ['sudden_pct', 'Sudden move % (stocks, 2 min)'],
                ['sudden_pct_index', 'Sudden move % (indices)'],
                ['volume_mult', 'Volume burst × avg 1-min'],
                ['bulk_ratio', 'Bulk buy/sell qty ratio'],
                ['oi_pct', 'Futures OI jump % (5 min)'],
                ['cooldown_min', 'Re-alert cooldown (min)'],
              ].map(([k, l]) => (
                <label key={k} className="f" style={{ marginBottom: 4 }}>
                  {l}
                  <input type="number" step="any" value={s[k]} onChange={(e) => setSettings({ ...s, [k]: Number(e.target.value) })} />
                </label>
              ))}
              <button className="sm" disabled={!settings} onClick={() => api.post('/events/settings', settings).then(() => setSettings(null))}>
                Save thresholds
              </button>
            </Card>
          )}
        </div>
        <Card title={`Events (${data?.events?.length || 0})`}>
          <Err msg={error} />
          <DataTable
            rows={data?.events || []}
            empty="No events yet. Events are generated from live ticks during market hours (09:15–15:30 IST)."
            csv="events"
            cols={[
              { key: 'time', label: 'Time' },
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'label', label: 'Event', render: (r: any) => <span className={'badge ' + biasBadge(r.bias)}>{r.label}</span> },
              { key: 'price', label: 'Price', fmt: 'num' },
              { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
              { key: 'detail', label: 'Detail' },
            ]}
          />
        </Card>
      </div>
    </Page>
  );
}
