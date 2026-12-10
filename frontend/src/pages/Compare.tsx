import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { SeriesChart } from '../components/PriceChart';
import { Card, Err, Num, Page, SymbolSearch, SymLink, TfSelect } from '../components/ui';
import { useLoad, useStored } from '../hooks';

export default function Compare() {
  const [syms, setSyms] = useStored<string[]>('cmp.syms', ['RELIANCE', 'HDFCBANK', 'TCS', 'INFY']);
  const [tf, setTf] = useStored('cmp.tf', 'D');
  const [lookback, setLookback] = useState(120);
  const [bench, setBench] = useState('NIFTY');
  const { data, error, loading } = useLoad(() => api.get('/compare', { symbols: syms.join(','), tf, lookback, benchmark: bench }), [syms.join(','), tf, lookback, bench]);
  const series = data ? Object.entries(data.series).map(([name, d]: any) => ({ name, data: d, color: name === bench ? '#94a3b8' : undefined })) : [];
  return (
    <Page title="Comparative chart" sub="Performance rebased to 0% and relative strength vs a benchmark">
      <div className="toolbar">
        <SymbolSearch onPick={(s) => !syms.includes(s) && syms.length < 8 && setSyms([...syms, s])} placeholder="Add symbol (max 8)…" />
        <div className="chips">
          {syms.map((s) => (
            <span className="chip" key={s}>
              {s}
              <button onClick={() => setSyms(syms.filter((x) => x !== s))}>✕</button>
            </span>
          ))}
        </div>
        <span className="spacer" />
        <TfSelect value={tf} onChange={setTf} />
        <Num label="Bars" value={lookback} onChange={setLookback} />
        <label className="f">
          Benchmark
          <input value={bench} onChange={(e) => setBench(e.target.value.toUpperCase())} style={{ width: 110 }} />
        </label>
      </div>
      <Err msg={error} />
      {loading && !data && <div className="loading">Loading…</div>}
      {data && (
        <>
          <SeriesChart series={series} height={420} fitKey={syms.join(',') + tf + lookback} />
          <Card title="Performance table" style={{ marginTop: 12 }}>
            <DataTable
              rows={data.table}
              cols={[
                
                { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
                { key: 'return_pct', label: 'Return %', fmt: 'pct' },
                { key: 'rs_vs_bench', label: `RS vs ${bench} (pts)`, fmt: 'chg' },
                { key: 'from_high_pct', label: 'From period high %', fmt: 'pct' },
                { key: 'volatility', label: 'Bar volatility %', fmt: 'num' },
              ]}
            />
          </Card>
        </>
      )}
    </Page>
  );
}
