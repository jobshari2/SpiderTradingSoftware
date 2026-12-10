import { api } from '../api';
import DataTable from '../components/DataTable';
import SvgChart from '../components/SvgChart';
import { Card, Err, Kpi, Page } from '../components/ui';
import { big, cls, nf, pct, tsDate } from '../format';
import { useLoad, useStored } from '../hooks';
import { UnderlyingPicker } from './OptionChain';

export default function DerivSummary() {
  const [und, setUnd] = useStored('ds.und', 'NIFTY');
  const { data: d, error, loading } = useLoad(() => api.get('/fno/summary', { underlying: und }), [und], 15000);
  const o = d?.options || {};
  return (
    <Page title="Derivative Summary" sub="Spot, all futures contracts, option-chain statistics and basis history on one screen">
      <div className="toolbar">
        <UnderlyingPicker value={und} onChange={setUnd} />
      </div>
      <Err msg={error || o.error} />
      {loading && !d && <div className="loading">Loading…</div>}
      {d && (
        <>
          <div className="grid g6" style={{ marginBottom: 12 }}>
            <Kpi label={`${und} spot`} value={nf(d.spot?.ltp)} cls={cls(d.spot?.chg_pct)} sub={<span className={cls(d.spot?.chg_pct)}>{pct(d.spot?.chg_pct)}</span>} />
            <Kpi label="Lot size" value={d.lot ?? '–'} />
            <Kpi label="PCR (OI)" value={nf(o.pcr, 3)} sub={`volume ${nf(o.pcr_volume, 3)}`} />
            <Kpi label="Max pain" value={nf(o.max_pain, 0)} sub={`expiry ${o.expiry || '–'}`} />
            <Kpi label="ATM IV" value={`${nf(o.atm_iv)}%`} sub={`straddle ${nf(o.straddle)} (±${nf(o.expected_move_pct)}%)`} />
            <Kpi label="OI support / resistance" value={`${nf(o.support, 0)} / ${nf(o.resistance, 0)}`} />
          </div>
          <div className="grid g2">
            <Card title="Futures contracts">
              <DataTable
                rows={d.futures}
                cols={[
                  { key: 'contract', label: 'Contract' },
                  { key: 'expiry', label: 'Expiry' },
                  { key: 'ltp', label: 'LTP', fmt: 'num' },
                  { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
                  { key: 'premium', label: 'Premium', fmt: 'chg' },
                  { key: 'spread_vs_prev', label: 'Spread', fmt: 'chg' },
                  { key: 'oi', label: 'OI', fmt: 'big' },
                  { key: 'prev_oi', label: 'Prev OI', fmt: 'big' },
                  { key: 'volume', label: 'Volume', fmt: 'big' },
                ]}
              />
            </Card>
            <Card title="Option OI totals" sub={o.expiry}>
              <div className="grid g2">
                <Kpi label="Total call OI" value={big(o.total_ce_oi)} sub={<span className={cls(o.total_ce_oi_chg)}>Δ {big(o.total_ce_oi_chg)}</span>} />
                <Kpi label="Total put OI" value={big(o.total_pe_oi)} sub={<span className={cls(o.total_pe_oi_chg)}>Δ {big(o.total_pe_oi_chg)}</span>} />
                <Kpi label="Expected range (expiry)" value={`${nf(o.range_low, 0)} – ${nf(o.range_high, 0)}`} />
                <Kpi label="ATM strike" value={nf(o.atm_strike, 0)} />
              </div>
            </Card>
          </div>
          {d.basis?.length > 0 && (
            <div className="grid g2">
              <Card title="Near-month basis (future − spot), daily">
                <SvgChart xs={d.basis.map((b: any) => b.time)} lines={[{ name: 'Premium', ys: d.basis.map((b: any) => b.premium), color: '#22d3ee', fillZero: true }]} xfmt={(x) => tsDate(x).slice(5)} yfmt={(y) => nf(y, 1)} height={240} />
              </Card>
              <Card title="Near-month futures open interest, daily">
                <SvgChart xs={d.basis.map((b: any) => b.time)} bars={[{ name: 'OI', ys: d.basis.map((b: any) => b.oi), color: '#818cf8' }]} xfmt={(x) => tsDate(x).slice(5)} yfmt={big} height={240} />
              </Card>
            </div>
          )}
        </>
      )}
    </Page>
  );
}
