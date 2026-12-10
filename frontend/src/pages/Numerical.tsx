import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, GroupSelect, Num, Page, SymLink, TfSelect } from '../components/ui';
import { biasBadge } from '../format';
import { useAction, useStored } from '../hooks';

export default function Numerical() {
  const [group, setGroup] = useStored('na.group', 'NIFTY 50');
  const [tf, setTf] = useStored('na.tf', '5m');
  const [within, setWithin] = useStored('na.within', 6);
  const [n, setN] = useStored('na.n', 2);
  const [tol, setTol] = useStored('na.tol', 0);
  const scan = useAction(() => api.post('/scan/numerical', { group, tf, within, n, tol }));
  return (
    <Page title="Numerical Analysis" sub="Reversals at price endings: swing highs ending .90/.95 and swing lows ending .05/.10, confirmed by N bars">
      <Card>
        <div className="toolbar">
          <GroupSelect value={group} onChange={setGroup} />
          <TfSelect value={tf} onChange={setTf} />
          <Num label="Confirmation bars" value={n} onChange={setN} min={1} />
          <Num label="Signal within bars" value={within} onChange={setWithin} min={1} />
          <Num label="Price tolerance (₹)" value={tol} onChange={setTol} step={0.05} />
          <span className="spacer" />
          <button className="primary" onClick={() => scan.run()} disabled={scan.busy}>
            {scan.busy ? 'Scanning…' : '▶ Scan'}
          </button>
        </div>
        <div className="note">
          A swing high whose price ends in <code className="f">.90</code>/<code className="f">.95</code> followed by {n} lower closes marks a numerical top; a swing low ending{' '}
          <code className="f">.05</code>/<code className="f">.10</code> followed by {n} higher closes marks a bottom. The level acts as a stop for the reversal trade.
        </div>
      </Card>
      <Err msg={scan.error} />
      {scan.data && (
        <DataTable
          rows={scan.data.rows}
          csv="numerical"
          cols={[
            { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
            { key: 'bias', label: 'Signal', render: (r: any) => <span className={'badge ' + biasBadge(r.bias)}>{r.kind}</span> },
            { key: 'level', label: 'Turn level', fmt: 'num' },
            { key: 'ending', label: 'Ending' },
            { key: 'time', label: 'At' },
            { key: 'bars_ago', label: 'Bars ago', fmt: 'num0' },
            { key: 'ltp', label: 'Last', fmt: 'num' },
            { key: 'move_pct', label: 'Move since %', fmt: 'pct' },
          ]}
        />
      )}
    </Page>
  );
}
