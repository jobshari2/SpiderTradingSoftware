import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Page, Sel, SymLink, Tabs } from '../components/ui';
import { useLoad } from '../hooks';

export default function Deals() {
  const [days, setDays] = useState('30');
  const [tab, setTab] = useState('bulk');
  const [q, setQ] = useState('');
  const [side, setSide] = useState('');
  const { data, error, loading } = useLoad(() => api.get('/eod/deals', { days }), [days]);
  const rows = useMemo(() => {
    const s = q.toUpperCase();
    return (data?.[tab] || []).filter((r: any) => (!s || r.symbol.includes(s) || r.client.toUpperCase().includes(s)) && (!side || r.side === side));
  }, [data, tab, q, side]);
  return (
    <Page title="Bulk & Block deals" sub="NSE bulk and block deals with current price vs deal price">
      <div className="toolbar">
        <Sel label="Period" value={days} onChange={setDays} options={[['1', 'Today'], ['7', '7 days'], ['30', '30 days'], ['90', '90 days']]} />
        <label className="f">
          Symbol / client
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="search…" />
        </label>
        <Sel label="Side" value={side} onChange={setSide} options={[['', 'Both'], ['BUY', 'Buy'], ['SELL', 'Sell']]} />
      </div>
      <Err msg={error} />
      {loading && <div className="loading">Fetching NSE deal files…</div>}
      <Tabs tabs={[['bulk', `Bulk (${data?.bulk?.length || 0})`], ['block', `Block (${data?.block?.length || 0})`]]} value={tab} onChange={setTab} />
      <Card>
        <DataTable
          rows={rows}
          csv={`${tab}-deals`}
          empty="No deals in this period (NSE files are kept from the day the portal first fetched them)."
          cols={[
            { key: 'date', label: 'Date', sort: (r: any) => new Date(r.date).getTime() },
            { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
            { key: 'client', label: 'Client' },
            { key: 'side', label: 'Side', render: (r: any) => <span className={'badge ' + (r.side === 'BUY' ? 'green' : 'red')}>{r.side}</span> },
            { key: 'qty', label: 'Quantity', fmt: 'big' },
            { key: 'price', label: 'Deal price', fmt: 'num' },
            { key: 'value_cr', label: 'Value ₹Cr', fmt: 'num' },
            { key: 'ltp', label: 'LTP', fmt: 'num' },
            { key: 'from_deal_pct', label: 'vs deal %', fmt: 'pct' },
          ]}
        />
      </Card>
    </Page>
  );
}
