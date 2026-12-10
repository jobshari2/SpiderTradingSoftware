import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Num, Page, SymLink, TfSelect } from '../components/ui';
import { biasBadge } from '../format';
import { useAction, useIndicators, useStored } from '../hooks';

export default function CandleScan() {
  const cat = useIndicators();
  const [group, setGroup] = useStored('cs.group', 'NIFTY 50');
  const [tf, setTf] = useStored('cs.tf', 'D');
  const [within, setWithin] = useStored('cs.within', 1);
  const [wanted, setWanted] = useStored<string[]>('cs.wanted', []);
  const scan = useAction(() => api.post('/scan/candles', { group, tf, within, patterns: wanted }));
  const pats: Record<string, string> = cat?.candles || {};
  return (
    <Page title="Candlestick pattern scanner" sub="22 single/multi-candle patterns incl. boring & exciting candles">
      <Card>
        <div className="toolbar">
          <GroupSelect value={group} onChange={setGroup} />
          <TfSelect value={tf} onChange={setTf} />
          <Num label="Within last N bars" value={within} onChange={setWithin} min={1} />
          <span className="spacer" />
          <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
            {scan.busy ? 'Scanning…' : '▶ Scan'}
          </button>
        </div>
        <div className="row small">
          <span className="muted">Patterns (none = all):</span>
          {Object.entries(pats).map(([k, b]) => (
            <label key={k} className="row">
              <input type="checkbox" checked={wanted.includes(k)} onChange={(e) => setWanted(e.target.checked ? [...wanted, k] : wanted.filter((x) => x !== k))} />
              <span className={b === 'bull' ? 'up' : b === 'bear' ? 'down' : ''}>{k.replace(/_/g, ' ').toLowerCase()}</span>
            </label>
          ))}
        </div>
      </Card>
      <Err msg={scan.error} />
      {scan.data && (
        <Card title={`${scan.data.rows.length} hits in ${scan.data.scanned} symbols`} sub={`${scan.data.seconds}s`}>
          <DataTable
            rows={scan.data.rows}
            csv="candle-patterns"
            cols={[
              { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
              { key: 'pattern', label: 'Pattern', render: (r: any) => <span className={'badge ' + biasBadge(r.bias)}>{r.pattern.replace(/_/g, ' ')}</span> },
              { key: 'bias', label: 'Bias' },
              { key: 'time', label: 'Bar', render: (r: any) => (r.time.includes('T00:00:00') ? r.time.slice(0, 10) : r.time.replace('T', ' ').slice(0, 16)) },
              { key: 'bars_ago', label: 'Bars ago', fmt: 'num0' },
              { key: 'close', label: 'Close', fmt: 'num' },
            ]}
          />
        </Card>
      )}
    </Page>
  );
}
