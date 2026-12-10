import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import DataTable, { Col } from '../components/DataTable';
import { Card, Err, Kpi, Page, SymLink } from '../components/ui';
import { cls, heat, nf, pct } from '../format';
import { useLoad } from '../hooks';

const moverCols: Col[] = [
  { key: 'symbol', label: 'Symbol', render: (r) => <SymLink s={r.symbol} /> },
  { key: 'ltp', label: 'LTP', fmt: 'num' },
  { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
  { key: 'value_cr', label: 'Value ₹Cr', fmt: 'num' },
];
const levelCols: Col[] = [
  { key: 'symbol', label: 'Symbol', render: (r) => <SymLink s={r.symbol} /> },
  { key: 'ltp', label: 'LTP', fmt: 'num' },
  { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
  { key: 'level', label: 'Level', fmt: 'num' },
];

export default function Dashboard() {
  const { data: d, error } = useLoad(() => api.get('/market/summary'), [], 5000);
  const nav = useNavigate();
  if (!d) return <Page title="Dashboard">{error ? <Err msg={error} /> : <div className="loading">Loading market summary…</div>}</Page>;
  const b = d.breadth;
  const advPct = b.total ? (b.advances / b.total) * 100 : 0;
  return (
    <Page title="Market Dashboard" sub={d.market_open ? 'live' : d.market_phase === 'pre-open' ? 'pre-open — indices show indicative values; stocks show the last close until 09:15' : 'market closed — last session'}>
      <div className="grid g6" style={{ marginBottom: 12 }}>
        {d.indices.map((i: any) => (
          <div key={i.symbol} onClick={() => nav('/chart?symbol=' + i.symbol)} style={{ cursor: 'pointer' }}>
            <Kpi label={i.symbol} value={nf(i.ltp)} cls={cls(i.chg_pct)} sub={<span className={cls(i.chg_pct)}>{nf(i.change)} ({pct(i.chg_pct)}) · H {nf(i.high)} L {nf(i.low)}</span>} />
          </div>
        ))}
      </div>
      <div className="grid g3">
        <Card title="F&O breadth" sub={`${b.total} stocks`}>
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <span className="up">▲ {b.advances} advances</span>
            <span className="muted">{b.unchanged} unch</span>
            <span className="down">{b.declines} declines ▼</span>
          </div>
          <div style={{ display: 'flex', height: 10, borderRadius: 5, overflow: 'hidden', margin: '8px 0' }}>
            <div style={{ width: advPct + '%', background: 'var(--green)' }} />
            <div style={{ flex: 1, background: 'var(--red)' }} />
          </div>
          <div className="row small muted">
            A/D ratio <b className="mono">{nf(b.ad_ratio)}</b> · above VWAP <b className="mono">{b.above_vwap}</b> / {b.total}
          </div>
        </Card>
        <Card title="Open = Low (bullish)" sub={`${d.open_low.length}`}>
          <div className="chips">
            {d.open_low.map((r: any) => (
              <span key={r.symbol} className="chip">
                <SymLink s={r.symbol} /> <span className={cls(r.chg_pct)}>{pct(r.chg_pct, 1)}</span>
              </span>
            ))}
          </div>
        </Card>
        <Card title="Open = High (bearish)" sub={`${d.open_high.length}`}>
          <div className="chips">
            {d.open_high.map((r: any) => (
              <span key={r.symbol} className="chip">
                <SymLink s={r.symbol} /> <span className={cls(r.chg_pct)}>{pct(r.chg_pct, 1)}</span>
              </span>
            ))}
          </div>
        </Card>
      </div>
      <Card title="Sector heat-map" sub="click a sector for its members">
        <div className="heatmap">
          {d.sectors.map((s: any) => (
            <div key={s.sector} className="tile" style={{ background: heat((s.chg_pct || 0) / 2) }} onClick={() => nav('/sectors?sector=' + encodeURIComponent(s.sector))}>
              <div className="n">{s.sector.replace('NIFTY ', '')}</div>
              <div className="v">{pct(s.chg_pct)}</div>
              <div className="small muted">
                {s.advances}↑ {s.declines}↓
              </div>
            </div>
          ))}
        </div>
      </Card>
      <div className="grid g3">
        <Card title="Top gainers">
          <DataTable rows={d.gainers} cols={moverCols} height="short" />
        </Card>
        <Card title="Top losers">
          <DataTable rows={d.losers} cols={moverCols} height="short" />
        </Card>
        <Card title="Most active (value)">
          <DataTable rows={d.active} cols={moverCols} height="short" />
        </Card>
      </div>
      <div className="grid g4">
        <Card title="New 52-week highs" sub={String(d.new_high52.length)}>
          <DataTable rows={d.new_high52} cols={levelCols} height="short" />
        </Card>
        <Card title="Near 52-week high (≤2%)" sub={String(d.near_high52.length)}>
          <DataTable rows={d.near_high52} cols={[...levelCols, { key: 'gap_pct', label: 'Gap %', fmt: 'num' }]} height="short" />
        </Card>
        <Card title="At all-time high" sub={String(d.ath.length)}>
          <DataTable rows={d.ath} cols={levelCols} height="short" />
        </Card>
        <Card title="New 52-week lows" sub={String(d.new_low52.length)}>
          <DataTable rows={[...d.new_low52, ...d.near_low52]} cols={levelCols} height="short" />
        </Card>
      </div>
    </Page>
  );
}
