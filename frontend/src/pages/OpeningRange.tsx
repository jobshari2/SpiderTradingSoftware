import { useMemo, useState } from 'react';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Num, Page, Sel, SymLink } from '../components/ui';
import { useAction, useLoad, useStored } from '../hooks';

const BADGE: Record<string, string> = {
  'broke up': 'green',
  'retested & holding': 'green',
  'broke down': 'red',
  'retested & holding (short)': 'red',
  'failed breakout': 'amber',
  'failed breakdown': 'amber',
  'inside range': 'blue',
};

export default function OpeningRange() {
  const [group, setGroup] = useStored('orb.group', 'F&O STOCKS');
  const [minutes, setMinutes] = useStored('orb.min', '15');
  const [buffer, setBuffer] = useStored('orb.buf', 0.1);
  const [vol, setVol] = useStored('orb.vol', 0);
  const [auto, setAuto] = useState(false);
  const [status, setStatus] = useState('');
  const scan = useAction(() => api.post('/scan/orb', { group, minutes: Number(minutes), buffer_pct: buffer, vol_mult: vol }));
  useLoad(() => (auto ? scan.run() : Promise.resolve(null)), [auto, group, minutes], auto ? 30000 : 0);
  const rows = useMemo(() => (scan.data?.rows || []).filter((r: any) => !status || r.status === status), [scan.data, status]);
  return (
    <Page title="Opening Range Breakout" sub="Breakouts, retests and failures of the first 5/15/30/60-minute range">
      <Card>
        <div className="toolbar">
          <GroupSelect value={group} onChange={setGroup} />
          <Sel label="Opening range" value={minutes} onChange={setMinutes} options={[['5', '5 min'], ['15', '15 min'], ['30', '30 min'], ['60', '60 min']]} />
          <Num label="Breakout buffer %" value={buffer} onChange={setBuffer} step={0.05} />
          <Num label="Breakout candle vol × avg (0 = off)" value={vol} onChange={setVol} step={0.5} />
          <span className="spacer" />
          <label className="row small">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> auto 30s
          </label>
          <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
            {scan.busy ? 'Scanning…' : '▶ Scan'}
          </button>
        </div>
      </Card>
      <Err msg={scan.error} />
      {scan.data && (
        <>
          <div className="row" style={{ marginBottom: 8 }}>
            <button className={'sm ' + (status === '' ? 'primary' : '')} onClick={() => setStatus('')}>
              All {scan.data.rows.length}
            </button>
            {Object.entries(scan.data.counts).map(([k, n]: any) => (
              <button key={k} className={'sm ' + (status === k ? 'primary' : '')} onClick={() => setStatus(k)}>
                {k} {n}
              </button>
            ))}
          </div>
          <DataTable
            rows={rows}
            csv="orb"
            cols={[
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'status', label: 'Status', render: (r: any) => <span className={'badge ' + (BADGE[r.status] || '')}>{r.status}</span> },
              { key: 'ltp', label: 'LTP', fmt: 'num' },
              { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
              { key: 'or_high', label: 'OR high', fmt: 'num' },
              { key: 'or_low', label: 'OR low', fmt: 'num' },
              { key: 'or_range_pct', label: 'OR width %', fmt: 'num' },
              { key: 'breakout_time', label: 'Breakout at' },
              { key: 'dist_pct', label: 'From level %', fmt: 'pct' },
              { key: 'session', label: 'Session' },
            ]}
          />
        </>
      )}
    </Page>
  );
}
