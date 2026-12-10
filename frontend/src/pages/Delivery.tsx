import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Num, Page, Seg, SymLink } from '../components/ui';
import { useLoad, useStored } from '../hooks';

export default function Delivery() {
  const { data, error, loading } = useLoad(() => api.get('/eod/delivery'), []);
  const [univ, setUniv] = useStored<'all' | 'fno' | 'n50'>('dl.univ', 'fno');
  const [minRatio, setMinRatio] = useStored('dl.ratio', 1.5);
  const [minDel, setMinDel] = useStored('dl.del', 0);
  const [minTurn, setMinTurn] = useStored('dl.turn', 100);
  const [up, setUp] = useState<'any' | 'up' | 'down'>('any');
  const rows = useMemo(
    () =>
      (data?.rows || []).filter(
        (r: any) =>
          (univ === 'all' || (univ === 'fno' ? r.fno : r.nifty50)) &&
          (r.deliv_qty_ratio ?? 0) >= minRatio &&
          (r.deliv_per ?? 0) >= minDel &&
          (r.turnover_lacs ?? 0) >= minTurn &&
          (up === 'any' || (up === 'up' ? r.chg_pct > 0 : r.chg_pct < 0)),
      ),
    [data, univ, minRatio, minDel, minTurn, up],
  );
  return (
    <Page title="Delivery & Bhav analysis" sub={data ? `NSE bhavcopy ${data.date} · averages over ${data.days_used} sessions` : 'NSE end-of-day delivery data'}>
      <Card>
        <div className="toolbar">
          <label className="f">
            Universe
            <Seg value={univ} onChange={setUniv} options={[['fno', 'F&O'], ['n50', 'NIFTY 50'], ['all', 'All EQ']]} />
          </label>
          <Num label="Delivery qty × avg ≥" value={minRatio} onChange={setMinRatio} step={0.25} />
          <Num label="Delivery % ≥" value={minDel} onChange={setMinDel} />
          <Num label="Turnover ₹L ≥" value={minTurn} onChange={setMinTurn} />
          <label className="f">
            Price
            <Seg value={up} onChange={setUp} options={[['any', 'Any'], ['up', 'Up'], ['down', 'Down']]} />
          </label>
        </div>
        <div className="note">High delivery quantity relative to its average on a rising day suggests genuine accumulation; on a falling day, distribution.</div>
      </Card>
      <Err msg={error} />
      {loading && <div className="loading">Downloading NSE bhavcopies…</div>}
      {data && (
        <DataTable
          rows={rows}
          csv={`delivery-${data.date}`}
          defaultSort={{ key: 'deliv_qty_ratio', dir: -1 }}
          cols={[
            { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
            { key: 'close', label: 'Close', fmt: 'num' },
            { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
            { key: 'volume', label: 'Volume', fmt: 'big' },
            { key: 'vol_ratio', label: 'Vol × avg', fmt: 'num' },
            { key: 'deliv_qty', label: 'Deliv qty', fmt: 'big' },
            { key: 'deliv_qty_ratio', label: 'Deliv qty × avg', fmt: 'num' },
            { key: 'deliv_per', label: 'Deliv %', fmt: 'num' },
            { key: 'avg_deliv_per', label: 'Avg deliv %', fmt: 'num' },
            { key: 'turnover_lacs', label: 'Turnover ₹L', fmt: 'num0' },
            { key: 'trades', label: 'Trades', fmt: 'big' },
          ]}
        />
      )}
    </Page>
  );
}
