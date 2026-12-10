import { useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Kpi, Page, Seg, SymLink } from '../components/ui';
import { cls, nf, pct } from '../format';
import { useLoad, useStored } from '../hooks';

function Bars({ rows, max }: { rows: any[]; max: number }) {
  return (
    <div>
      {rows.map((r) => (
        <div key={r.symbol} className="row small" style={{ marginBottom: 3, flexWrap: 'nowrap' }}>
          <span style={{ width: 100 }}>
            <SymLink s={r.symbol} />
          </span>
          <div style={{ flex: 1, background: '#0b1424', borderRadius: 4 }}>
            <div className="bar-h" style={{ width: `${(Math.abs(r.points) / max) * 100}%`, background: r.points > 0 ? 'var(--green)' : 'var(--red)', height: 12 }} />
          </div>
          <span className={'mono ' + cls(r.points)} style={{ width: 60, textAlign: 'right' }}>
            {nf(r.points)}
          </span>
          <span className={'mono ' + cls(r.chg_pct)} style={{ width: 64, textAlign: 'right' }}>
            {pct(r.chg_pct)}
          </span>
        </div>
      ))}
    </div>
  );
}

export default function Pullers() {
  const [index, setIndex] = useStored<'NIFTY' | 'BANKNIFTY'>('pd.index', 'NIFTY');
  const { data: d, error } = useLoad(() => api.get('/market/pullers', { index }), [index], 5000);
  const [editing, setEditing] = useState(false);
  const w = useLoad(() => (editing ? api.get('/market/weights', { index }) : Promise.resolve(null)), [editing, index]);
  const [wEdit, setWEdit] = useState<Record<string, number> | null>(null);
  const [msg, setMsg] = useState('');
  const weights = wEdit || w.data?.weights || {};
  const max = Math.max(0.01, ...(d?.rows || []).map((r: any) => Math.abs(r.points)));
  return (
    <Page title="Puller & Dragger" sub="Which stocks are moving the index, in index points (weight × return × index level)" actions={<Seg value={index} onChange={setIndex} options={[['NIFTY', 'NIFTY 50'], ['BANKNIFTY', 'BANK NIFTY']]} />}>
      <Err msg={error || d?.note} />
      {d?.rows?.length > 0 && (
        <>
          <div className="grid g4" style={{ marginBottom: 12 }}>
            <Kpi label={index} value={nf(d.ltp)} cls={cls(d.change)} sub={<span className={cls(d.change)}>{nf(d.change)} ({pct(d.chg_pct)})</span>} />
            <Kpi label="Explained by members" value={nf(d.explained_points)} cls={cls(d.explained_points)} sub="sum of contributions" />
            <Kpi label="Advances / declines" value={`${d.advances} / ${d.declines}`} />
            <Kpi label="Top puller" value={d.pullers[0]?.symbol || '–'} cls="up" sub={d.pullers[0] ? `+${nf(d.pullers[0].points)} pts` : ''} />
          </div>
          <div className="grid g2">
            <Card title="Pullers (adding points)">
              <Bars rows={d.pullers} max={max} />
            </Card>
            <Card title="Draggers (taking points away)">
              <Bars rows={d.draggers} max={max} />
            </Card>
          </div>
          <Card title="All constituents" right={<button className="sm" onClick={() => setEditing(!editing)}>{editing ? 'Close weights' : 'Edit weights'}</button>}>
            {editing && (
              <div className="note">
                <div className="row">
                  Index weights (%) are approximations of free-float weights. Edit them, or estimate them from the last 120 sessions by non-negative regression of index returns on member returns.
                  <button
                    className="sm"
                    onClick={async () => {
                      const r = await api.post('/market/weights/estimate', { index, days: 120 });
                      if (r.error) setMsg(r.error);
                      else {
                        setWEdit(r.weights);
                        setMsg(`Estimated from ${r.days} sessions · R² ${r.r2}`);
                      }
                    }}
                  >
                    Estimate from history
                  </button>
                  <button
                    className="sm primary"
                    disabled={!wEdit}
                    onClick={async () => {
                      await api.post('/market/weights', { index, weights: wEdit });
                      setWEdit(null);
                      setMsg('Saved');
                      w.reload();
                    }}
                  >
                    Save weights
                  </button>
                  <span>{msg}</span>
                </div>
                <div className="grid g6" style={{ marginTop: 6 }}>
                  {Object.entries(weights).map(([s, v]: any) => (
                    <label key={s} className="f">
                      {s}
                      <input type="number" step="0.01" value={v} onChange={(e) => setWEdit({ ...weights, [s]: Number(e.target.value) })} />
                    </label>
                  ))}
                </div>
              </div>
            )}
            <DataTable
              rows={d.rows}
              defaultSort={{ key: 'points', dir: -1 }}
              csv={`${index}-contribution`}
              cols={[
                { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
                { key: 'weight', label: 'Weight %', fmt: 'num' },
                { key: 'ltp', label: 'LTP', fmt: 'num' },
                { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
                { key: 'points', label: 'Index points', fmt: 'chg' },
              ]}
            />
          </Card>
        </>
      )}
    </Page>
  );
}
