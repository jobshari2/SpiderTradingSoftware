import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable, { Col } from '../components/DataTable';
import { Card, Err, GroupSelect, Page, Seg, SymLink } from '../components/ui';
import { heat, nf, pct } from '../format';
import { useLoad, useStored } from '../hooks';

function Cell({ b, s, max }: { b: number; s: number; max: number }) {
  const net = (b - s) / max;
  return (
    <span className="heat" style={{ background: heat(net * 1.6) }} title={`bullish ${b} · bearish ${s}`}>
      <span className="up">{b}</span>/<span className="down">{s}</span>
    </span>
  );
}

export default function DeltaDash() {
  const [group, setGroup] = useStored('dd.group', '');
  const [view, setView] = useStored<'tf' | 'bucket'>('dd.view', 'tf');
  const [side, setSide] = useState<'all' | 'bull' | 'bear'>('all');
  const [detail, setDetail] = useState<string | null>(null);
  const { data, error } = useLoad(() => api.get('/deltadash', { group }), [group], 15000);
  const det = useLoad(() => (detail ? api.get('/deltadash/symbol', { symbol: detail }) : Promise.resolve(null)), [detail]);
  const rows = useMemo(() => {
    let r = data?.rows || [];
    if (side === 'bull') r = r.filter((x: any) => (x.sentiment ?? 0) >= 60);
    if (side === 'bear') r = r.filter((x: any) => (x.sentiment ?? 100) <= 40);
    return r;
  }, [data, side]);
  const tfs: string[] = data?.timeframes || [];
  const buckets: string[] = data?.buckets || [];
  const cols: Col[] = [
    { key: 'symbol', label: 'Symbol', render: (r) => <SymLink s={r.symbol} /> },
    { key: 'ltp', label: 'LTP', fmt: 'num' },
    { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
    { key: 'net', label: 'Net', fmt: 'num0', render: (r) => <b className={r.net > 0 ? 'up' : r.net < 0 ? 'down' : ''}>{r.net}</b> },
    { key: 'bull', label: 'Bull', fmt: 'num0' },
    { key: 'bear', label: 'Bear', fmt: 'num0' },
    { key: 'sentiment', label: 'Sentiment', fmt: 'num', render: (r) => <span className="heat" style={{ background: heat(((r.sentiment ?? 50) - 50) / 35) }}>{nf(r.sentiment, 1)}%</span> },
    ...(view === 'tf'
      ? tfs.map((tf) => ({ key: 'tf_' + tf, label: tf, align: 'r' as const, sort: (r: any) => (r.tf[tf]?.bull ?? 0) - (r.tf[tf]?.bear ?? 0), render: (r: any) => (r.tf[tf]?.na ? <span className="muted">n/a</span> : <Cell b={r.tf[tf].bull} s={r.tf[tf].bear} max={data.max_per_tf} />) }))
      : buckets.map((b) => ({
          key: 'b_' + b,
          label: `${b} (${data.bucket_sizes[b]})`,
          align: 'r' as const,
          sort: (r: any) => r.buckets[b].bull - r.buckets[b].bear,
          render: (r: any) => <Cell b={r.buckets[b].bull} s={r.buckets[b].bear} max={data.bucket_sizes[b] * tfs.length} />,
        }))),
  ];
  return (
    <Page
      title="Delta Dash"
      sub={`100 bullish/bearish checks × ${tfs.length || 6} timeframes · ${data?.updated ? 'updated ' + data.updated : 'computing…'}${data?.running ? ` · refreshing ${data.progress[0]}/${data.progress[1]}` : ''}`}
      actions={
        <button onClick={() => api.post('/deltadash/refresh')} disabled={data?.running}>
          ↻ Refresh now
        </button>
      }
    >
      <div className="toolbar">
        <GroupSelect value={group} onChange={setGroup} allowEmpty />
        <label className="f">
          View
          <Seg value={view} onChange={setView} options={[['tf', 'By timeframe'], ['bucket', 'By bucket']]} />
        </label>
        <label className="f">
          Show
          <Seg value={side} onChange={setSide} options={[['all', 'All'], ['bull', 'Bullish ≥60%'], ['bear', 'Bearish ≤40%']]} />
        </label>
      </div>
      <Err msg={error || data?.last_error} />
      {data && !data.rows.length && <div className="note">Delta Dash is computing the first pass over the F&O universe ({data.progress[0]}/{data.progress[1]}). Rows appear as soon as they are ready.</div>}
      <div className="grid" style={{ gridTemplateColumns: detail ? 'minmax(0,1fr) 460px' : '1fr' }}>
        <DataTable rows={rows} cols={cols} onRow={(r: any) => setDetail(r.symbol)} selected={(r: any) => r.symbol === detail} csv="deltadash" defaultSort={{ key: 'net', dir: -1 }} />
        {detail && (
          <Card title={`${detail} — check matrix`} right={<button className="sm ghost" onClick={() => setDetail(null)}>✕</button>}>
            {det.loading && <div className="loading">Evaluating 100 checks on 6 timeframes…</div>}
            <Err msg={det.error} />
            {det.data?.checks && (
              <div className="tbl-wrap" style={{ maxHeight: '72vh' }}>
                <table className="t">
                  <thead>
                    <tr>
                      <th>Check</th>
                      {tfs.map((t) => (
                        <th key={t} className="r">
                          {t}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {det.data.checks.map((c: any, i: number) => (
                      <>
                        {(i === 0 || det.data.checks[i - 1].bucket !== c.bucket) && (
                          <tr key={'h' + i}>
                            <td colSpan={tfs.length + 1} style={{ background: '#13203a', fontWeight: 600 }}>
                              {c.bucket}
                            </td>
                          </tr>
                        )}
                        <tr key={i}>
                          <td className="small">{c.name}</td>
                          {tfs.map((t) => (
                            <td key={t} className="r" style={{ background: c[t] > 0 ? 'rgba(34,197,94,.25)' : c[t] < 0 ? 'rgba(244,63,94,.25)' : undefined }}>
                              {c[t] > 0 ? '▲' : c[t] < 0 ? '▼' : '·'}
                            </td>
                          ))}
                        </tr>
                      </>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {det.data && (
              <div className="small muted" style={{ marginTop: 6 }}>
                Total bullish {det.data.bull} · bearish {det.data.bear} · sentiment {nf(det.data.sentiment, 1)}% · {pct(det.data.chg_pct)}
              </div>
            )}
          </Card>
        )}
      </div>
    </Page>
  );
}
