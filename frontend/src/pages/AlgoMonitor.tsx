import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Kpi, Page, SymLink, Tabs } from '../components/ui';
import { cls, nf } from '../format';
import { useLoad } from '../hooks';

export default function AlgoMonitor() {
  const { data: d, error, reload } = useLoad(() => api.get('/algo/state'), [], 2000);
  const rep = useLoad(() => api.get('/algo/report'), [], 15000);
  const [tab, setTab] = useState('positions');
  const [err, setErr] = useState('');
  const act = async (f: () => Promise<any>) => {
    try {
      await f();
      setErr('');
      reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const t = d?.totals || {};
  return (
    <Page
      title="Algo Monitor & P&L"
      sub={`Paper trading · ${d?.market_open ? 'market open — strategies evaluate on each completed bar' : 'market closed — running strategies resume at the open'}`}
      actions={
        <button className="danger" onClick={() => confirm('Square off ALL open paper positions?') && act(() => api.post('/algo/squareoff', {}))}>
          Square off all
        </button>
      }
    >
      <Err msg={error || err} />
      <div className="grid g4" style={{ marginBottom: 12 }}>
        <Kpi label="Net P&L (today)" value={nf((t.realized || 0) + (t.unrealized || 0), 0)} cls={cls((t.realized || 0) + (t.unrealized || 0))} />
        <Kpi label="Realised" value={nf(t.realized, 0)} cls={cls(t.realized)} />
        <Kpi label="Unrealised (MTM)" value={nf(t.unrealized, 0)} cls={cls(t.unrealized)} />
        <Kpi label="Open positions" value={t.open ?? 0} sub={`${d?.strategies?.filter((s: any) => s.status === 'running').length || 0} strategies running`} />
      </div>
      <Card title="Strategies">
        <DataTable
          rows={d?.strategies || []}
          empty="No strategies — create one in the Algo Builder."
          cols={[
            { key: 'name', label: 'Strategy' },
            { key: 'tf', label: 'TF' },
            { key: 'universe', label: 'Universe', render: (s: any) => s.universe?.group || s.universe?.symbols?.join(',') },
            { key: 'mode', label: 'Instrument', render: (s: any) => s.instrument?.mode || 'equity' },
            { key: 'status', label: 'Status', render: (s: any) => <span className={'badge ' + (s.halted ? 'red' : s.status === 'running' ? 'green' : s.status === 'paused' ? 'amber' : '')}>{s.halted ? `halted: ${s.halted}` : s.status}</span> },
            { key: 'trades', label: 'Trades', align: 'r', render: (s: any) => s.pnl.trades },
            { key: 'openp', label: 'Open', align: 'r', render: (s: any) => s.pnl.open },
            { key: 'pnl', label: 'P&L', align: 'r', sort: (s: any) => s.pnl.realized + s.pnl.unrealized, render: (s: any) => <span className={cls(s.pnl.realized + s.pnl.unrealized)}>{nf(s.pnl.realized + s.pnl.unrealized, 0)}</span> },
            {
              key: 'act',
              label: '',
              render: (s: any) => (
                <span className="row">
                  {s.status !== 'running' && (
                    <button className="sm" onClick={() => act(() => api.post(`/algo/strategies/${s.id}/status`, { status: 'running' }))}>
                      ▶ Start
                    </button>
                  )}
                  {s.status === 'running' && (
                    <button className="sm" onClick={() => act(() => api.post(`/algo/strategies/${s.id}/status`, { status: 'paused' }))}>
                      ❚❚ Pause
                    </button>
                  )}
                  {s.status !== 'stopped' && (
                    <button className="sm" onClick={() => act(() => api.post(`/algo/strategies/${s.id}/status`, { status: 'stopped' }))}>
                      ■ Stop & exit
                    </button>
                  )}
                  <button className="sm" onClick={() => act(() => api.post('/algo/squareoff', { strategy_id: s.id }))}>
                    Square off
                  </button>
                  <button className="sm danger" onClick={() => confirm(`Delete ${s.name}?`) && act(() => api.del('/algo/strategies/' + s.id))}>
                    ✕
                  </button>
                </span>
              ),
            },
          ]}
        />
      </Card>
      <Tabs tabs={[['positions', `Positions (${d?.positions?.length || 0})`], ['signals', `Signal tracker (${d?.signals?.length || 0})`], ['report', 'P&L report']]} value={tab} onChange={setTab} />
      {tab === 'positions' && (
        <DataTable
          rows={d?.positions || []}
          csv="algo-positions"
          empty="No positions today."
          cols={[
            { key: 'entry_time', label: 'Entry', render: (p: any) => p.entry_time?.slice(11) },
            { key: 'strategy', label: 'Strategy' },
            { key: 'instrument', label: 'Instrument', render: (p: any) => <SymLink s={p.symbol} /> },
            { key: 'inst', label: 'Traded', render: (p: any) => p.instrument },
            { key: 'side', label: 'Side', render: (p: any) => <span className={'badge ' + (p.side === 'BUY' ? 'green' : 'red')}>{p.side}</span> },
            { key: 'qty', label: 'Qty', fmt: 'num0' },
            { key: 'remaining', label: 'Open qty', fmt: 'num0' },
            { key: 'entry_price', label: 'Entry ₹', fmt: 'num' },
            { key: 'ltp', label: 'LTP', fmt: 'num' },
            { key: 'levels', label: 'Targets / stop', render: (p: any) => <span className="small">{p.targets.map((x: any) => (x.hit ? '✓' : '') + nf(x.price)).join(' · ')} / <span className="down">{nf(p.trail_price || p.stops.find((x: any) => !x.hit)?.price)}</span></span> },
            { key: 'realized', label: 'Realised', fmt: 'chg' },
            { key: 'unrealized', label: 'MTM', fmt: 'chg' },
            { key: 'status', label: 'Status', render: (p: any) => (p.status === 'open' ? <span className="badge green">open</span> : <span className="badge">{p.exits?.[p.exits.length - 1]?.reason || 'closed'}</span>) },
            {
              key: 'x',
              label: '',
              render: (p: any) =>
                p.status === 'open' ? (
                  <button className="sm" onClick={() => act(() => api.post('/algo/squareoff', { strategy_id: p.strategy_id, position_id: p.id }))}>
                    Exit
                  </button>
                ) : null,
            },
          ]}
        />
      )}
      {tab === 'signals' && (
        <DataTable
          rows={d?.signals || []}
          csv="algo-signals"
          empty="No signals yet."
          cols={[
            { key: 'time', label: 'Time' },
            { key: 'strategy', label: 'Strategy' },
            { key: 'symbol', label: 'Symbol' },
            { key: 'instrument', label: 'Instrument' },
            { key: 'action', label: 'Action', render: (x: any) => <span className={'badge ' + (/ENTRY|BUY/.test(x.action) ? 'green' : /SKIP/.test(x.action) ? '' : 'amber')}>{x.action}</span> },
            { key: 'qty', label: 'Qty', fmt: 'num0' },
            { key: 'price', label: 'Price', fmt: 'num' },
            { key: 'pnl', label: 'P&L', fmt: 'chg' },
            { key: 'note', label: 'Note' },
          ]}
        />
      )}
      {tab === 'report' && (
        <Card title="Day-wise strategy P&L" sub={`total ₹${nf(rep.data?.total, 0)}`}>
          <DataTable
            rows={rep.data?.rows || []}
            csv="algo-report"
            cols={[
              { key: 'date', label: 'Date' },
              { key: 'strategy', label: 'Strategy' },
              { key: 'trades', label: 'Trades', fmt: 'num0' },
              { key: 'wins', label: 'Wins', fmt: 'num0' },
              { key: 'losses', label: 'Losses', fmt: 'num0' },
              { key: 'realized', label: 'Realised', fmt: 'chg' },
              { key: 'unrealized', label: 'MTM', fmt: 'chg' },
              { key: 'net', label: 'Net', fmt: 'chg' },
              { key: 'best', label: 'Best', fmt: 'chg' },
              { key: 'worst', label: 'Worst', fmt: 'chg' },
            ]}
          />
        </Card>
      )}
    </Page>
  );
}
