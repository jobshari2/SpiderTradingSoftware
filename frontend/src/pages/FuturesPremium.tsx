import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Page, SymLink } from '../components/ui';
import { cls, nf } from '../format';
import { useLoad } from '../hooks';

export default function FuturesPremium() {
  const { data, error, loading } = useLoad(() => api.get('/fno/premium'), [], 15000);
  const prem = (tag: string) => (r: any) =>
    r[tag] === undefined ? (
      '–'
    ) : (
      <span>
        <span className={cls(r[`${tag}_prem`])}>{nf(r[`${tag}_prem`])}</span> <span className="muted small">({nf(r[`${tag}_prem_pct`], 3)}%)</span>
      </span>
    );
  return (
    <Page title="Futures Premium / Discount" sub="Near, next and far contracts vs spot · annualised cost of carry · rollover %">
      <Err msg={error} />
      {loading && !data && <div className="loading">Loading futures quotes…</div>}
      {data && (
        <Card title={`${data.rows.length} underlyings`} sub="sorted by near-month carry (annualised); negative = discount">
          <DataTable
            rows={data.rows}
            csv="futures-premium"
            cols={[
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'spot', label: 'Spot', fmt: 'num' },
              { key: 'spot_chg', label: '% Chg', fmt: 'pct' },
              { key: 'near', label: 'Near fut', fmt: 'num' },
              { key: 'near_prem', label: 'Near prem', align: 'r', render: prem('near') },
              { key: 'near_carry_pa', label: 'Carry % p.a.', fmt: 'chg' },
              { key: 'next', label: 'Next fut', fmt: 'num' },
              { key: 'next_prem', label: 'Next prem', align: 'r', render: prem('next') },
              { key: 'far_prem', label: 'Far prem', align: 'r', render: prem('far') },
              { key: 'spread', label: 'Next − near', fmt: 'chg' },
              { key: 'rollover_pct', label: 'Rollover %', fmt: 'num' },
              { key: 'near_days', label: 'Days', fmt: 'num0' },
            ]}
          />
        </Card>
      )}
    </Page>
  );
}
