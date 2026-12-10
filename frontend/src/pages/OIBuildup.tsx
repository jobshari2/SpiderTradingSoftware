import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Page, SymLink } from '../components/ui';
import { useLoad, useStored } from '../hooks';

const COLORS: Record<string, string> = { 'Long Build-up': 'green', 'Short Covering': 'blue', 'Short Build-up': 'red', 'Long Unwinding': 'amber' };
const HELP: Record<string, string> = {
  'Long Build-up': 'price ↑ OI ↑ — fresh longs',
  'Short Covering': 'price ↑ OI ↓ — shorts exiting',
  'Short Build-up': 'price ↓ OI ↑ — fresh shorts',
  'Long Unwinding': 'price ↓ OI ↓ — longs exiting',
};

export default function OIBuildup() {
  const [group, setGroup] = useStored('oib.group', '');
  const [kind, setKind] = useState('');
  const { data, error } = useLoad(() => api.get('/fno/oi-buildup', { group }), [group], 10000);
  const rows = useMemo(() => (data?.rows || []).filter((r: any) => !kind || r.buildup === kind), [data, kind]);
  return (
    <Page title="OI Build-up" sub="Near-month futures: price change vs open-interest change vs previous session">
      <div className="toolbar">
        <GroupSelect value={group} onChange={setGroup} allowEmpty />
        {data && data.prev_loaded < data.prev_total && <span className="badge amber">loading previous-day OI {data.prev_loaded}/{data.prev_total}</span>}
      </div>
      <Err msg={error} />
      <div className="grid g4" style={{ marginBottom: 12 }}>
        {Object.keys(COLORS).map((k) => (
          <div key={k} className="kpi" style={{ cursor: 'pointer', outline: kind === k ? '1px solid var(--accent)' : undefined }} onClick={() => setKind(kind === k ? '' : k)}>
            <div className="l">{HELP[k]}</div>
            <div className="v">
              <span className={'badge ' + COLORS[k]}>{k}</span> {data?.counts?.[k] || 0}
            </div>
          </div>
        ))}
      </div>
      <Card title={kind || 'All futures'} sub={`${rows.length} contracts`}>
        <DataTable
          rows={rows}
          csv="oi-buildup"
          cols={[
            { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
            { key: 'buildup', label: 'Build-up', render: (r: any) => (r.buildup ? <span className={'badge ' + COLORS[r.buildup]}>{r.buildup}</span> : '–') },
            { key: 'ltp', label: 'Fut LTP', fmt: 'num' },
            { key: 'chg_pct', label: 'Price %', fmt: 'pct' },
            { key: 'oi', label: 'OI', fmt: 'big' },
            { key: 'oi_chg', label: 'OI chg', fmt: 'big' },
            { key: 'oi_chg_pct', label: 'OI %', fmt: 'pct' },
            { key: 'volume', label: 'Volume', fmt: 'big' },
            { key: 'expiry', label: 'Expiry' },
            { key: 'lot', label: 'Lot', fmt: 'num0' },
          ]}
        />
      </Card>
    </Page>
  );
}
