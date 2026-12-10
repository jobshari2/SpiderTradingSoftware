import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Num, Page, SymLink, TfSelect } from '../components/ui';
import { biasBadge, nf } from '../format';
import { useAction, useStored } from '../hooks';

export default function PatternScan() {
  const [group, setGroup] = useStored('ps.group', 'NIFTY 50');
  const [tf, setTf] = useStored('ps.tf', 'D');
  const [pct, setPct] = useStored('ps.pct', 4);
  const [kinds, setKinds] = useStored<string[]>('ps.kinds', ['chart', 'harmonic']);
  const [filter, setFilter] = useState('');
  const scan = useAction(() => api.post('/scan/patterns', { group, tf, pct, kinds }));
  const rows = useMemo(() => (scan.data?.rows || []).filter((r: any) => !filter || r.pattern === filter), [scan.data, filter]);
  const names = useMemo(() => Array.from(new Set((scan.data?.rows || []).map((r: any) => r.pattern))) as string[], [scan.data]);
  return (
    <Page title="Chart & Harmonic pattern scanner" sub="Double tops/bottoms, H&S, triangles, rectangles, Gartley/Bat/Butterfly/Crab/Cypher, AB=CD, supply/demand zones">
      <Card>
        <div className="toolbar">
          <GroupSelect value={group} onChange={setGroup} />
          <TfSelect value={tf} onChange={(v) => (setTf(v), setPct(v.endsWith('m') ? 1 : 4))} />
          <Num label="Zig-zag swing %" value={pct} onChange={setPct} step={0.5} />
          {[
            ['chart', 'Chart patterns'],
            ['harmonic', 'Harmonics'],
            ['zones', 'Price in supply/demand zone'],
          ].map(([k, l]) => (
            <label key={k} className="row small">
              <input type="checkbox" checked={kinds.includes(k)} onChange={(e) => setKinds(e.target.checked ? [...kinds, k] : kinds.filter((x) => x !== k))} />
              {l}
            </label>
          ))}
          <span className="spacer" />
          <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
            {scan.busy ? 'Scanning…' : '▶ Scan'}
          </button>
        </div>
      </Card>
      <Err msg={scan.error} />
      {scan.data && (
        <Card
          title={`${scan.data.rows.length} patterns in ${scan.data.scanned} symbols`}
          sub={`${scan.data.seconds}s`}
          right={
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All patterns</option>
              {names.map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          }
        >
          <DataTable
            rows={rows}
            csv="chart-patterns"
            cols={[
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'pattern', label: 'Pattern', render: (r: any) => <span className={'badge ' + biasBadge(r.bias)}>{r.pattern.replace(/_/g, ' ')}</span> },
              { key: 'status', label: 'Status' },
              { key: 'ltp', label: 'Last', fmt: 'num' },
              { key: 'level', label: 'Key level', fmt: 'num' },
              { key: 'target', label: 'Target', fmt: 'num' },
              { key: 'stop', label: 'Stop', fmt: 'num' },
              { key: 'ratios', label: 'Ratios', render: (r: any) => (r.ratios ? Object.entries(r.ratios).map(([k, v]) => `${k} ${nf(v, 3)}`).join(' · ') : r.zone ? `${nf(r.zone.bottom)}–${nf(r.zone.top)} ${r.zone.pattern}` : '') },
            ]}
          />
        </Card>
      )}
    </Page>
  );
}
