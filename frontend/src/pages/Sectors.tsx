import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import DataTable from '../components/DataTable';
import { Card, Err, Kpi, Page, SymbolSearch, SymLink, Tabs } from '../components/ui';
import { cls, heat, nf, pct } from '../format';
import { invalidateGroups, useLoad } from '../hooks';

export default function Sectors() {
  const [sp, setSp] = useSearchParams();
  const sel = sp.get('sector') || sp.get('group') || '';
  const [tab, setTab] = useState(sp.get('group') ? 'groups' : 'sectors');
  const sectors = useLoad(() => api.get('/market/sectors'), [], 10000);
  const groups = useLoad(() => (tab === 'groups' ? api.get('/market/groups') : Promise.resolve(null)), [tab], 15000);
  const detail = useLoad(() => (sel ? api.get('/market/group', { name: sel }) : Promise.resolve(null)), [sel], 10000);
  const [newName, setNewName] = useState('');
  const [newSyms, setNewSyms] = useState<string[]>([]);
  const pick = (name: string) => setSp(tab === 'groups' ? { group: name } : { sector: name });
  return (
    <Page title="Sectors & Groups" sub="Sector indices with breadth, industry groups and your own custom watch-groups">
      <Tabs tabs={[['sectors', 'Sector indices'], ['groups', 'Industry & custom groups'], ['new', 'Create group']]} value={tab} onChange={setTab} />
      <Err msg={sectors.error || groups.error} />
      <div className="grid" style={{ gridTemplateColumns: sel ? 'minmax(0,1fr) minmax(0,1.3fr)' : '1fr' }}>
        <div>
          {tab === 'sectors' && sectors.data && (
            <div className="heatmap">
              {sectors.data.sectors.map((s: any) => (
                <div key={s.sector} className="tile" style={{ background: heat((s.chg_pct || 0) / 2), outline: sel === s.sector ? '2px solid var(--accent)' : undefined }} onClick={() => pick(s.sector)}>
                  <div className="n">{s.sector}</div>
                  <div className="v">
                    {nf(s.ltp)} <span className={cls(s.chg_pct)}>{pct(s.chg_pct)}</span>
                  </div>
                  <div className="small">
                    {s.advances}↑ {s.declines}↓ · best {s.best?.symbol} {pct(s.best?.chg_pct, 1)}
                  </div>
                </div>
              ))}
            </div>
          )}
          {tab === 'groups' && (
            <DataTable
              rows={groups.data?.groups || []}
              onRow={(r: any) => pick(r.group)}
              selected={(r: any) => r.group === sel}
              defaultSort={{ key: 'avg_chg', dir: -1 }}
              empty={groups.loading ? 'Loading…' : 'No groups'}
              cols={[
                { key: 'group', label: 'Group', render: (r: any) => <span>{r.group.replace('IND: ', '')} {r.custom && <span className="badge blue">custom</span>}</span> },
                { key: 'count', label: 'Stocks', fmt: 'num0' },
                { key: 'avg_chg', label: 'Avg % chg', fmt: 'pct' },
                { key: 'advances', label: 'Adv', fmt: 'num0' },
                { key: 'declines', label: 'Dec', fmt: 'num0' },
              ]}
            />
          )}
          {tab === 'new' && (
            <Card title="New custom group">
              <div className="row">
                <input placeholder="Group name" value={newName} onChange={(e) => setNewName(e.target.value)} />
                <SymbolSearch onPick={(s) => !newSyms.includes(s) && setNewSyms([...newSyms, s])} placeholder="Add symbols…" />
                <button
                  className="primary"
                  disabled={!newName || !newSyms.length}
                  onClick={async () => {
                    await api.post('/groups', { name: newName, symbols: newSyms });
                    invalidateGroups();
                    setNewName('');
                    setNewSyms([]);
                    setTab('groups');
                  }}
                >
                  Save group
                </button>
              </div>
              <div className="chips" style={{ marginTop: 8 }}>
                {newSyms.map((s) => (
                  <span className="chip" key={s}>
                    {s}
                    <button onClick={() => setNewSyms(newSyms.filter((x) => x !== s))}>✕</button>
                  </span>
                ))}
              </div>
              <div className="muted small" style={{ marginTop: 6 }}>
                Custom groups appear in every group selector (scanners, Delta Dash, tick queries, replay).
              </div>
            </Card>
          )}
        </div>
        {sel && (
          <Card
            title={sel}
            right={
              <span className="row">
                {groups.data?.groups?.find((g: any) => g.group === sel)?.custom && (
                  <button
                    className="sm danger"
                    onClick={async () => {
                      await api.del('/groups', { name: sel });
                      invalidateGroups();
                      setSp({});
                      groups.reload();
                    }}
                  >
                    Delete group
                  </button>
                )}
                <button className="sm ghost" onClick={() => setSp({})}>
                  ✕
                </button>
              </span>
            }
          >
            <Err msg={detail.error} />
            {detail.data && (
              <>
                <div className="grid g4" style={{ marginBottom: 8 }}>
                  <Kpi label="Stocks" value={detail.data.stats.count} />
                  <Kpi label="Average" value={pct(detail.data.stats.avg_chg)} cls={cls(detail.data.stats.avg_chg)} />
                  <Kpi label="Median" value={pct(detail.data.stats.median_chg)} cls={cls(detail.data.stats.median_chg)} />
                  <Kpi label="Adv / Dec" value={`${detail.data.stats.advances} / ${detail.data.stats.declines}`} />
                </div>
                <DataTable
                  rows={detail.data.rows}
                  defaultSort={{ key: 'chg_pct', dir: -1 }}
                  csv={sel}
                  cols={[
                    { key: 'symbol', label: 'Symbol', render: (r: any) => <SymLink s={r.symbol} /> },
                    { key: 'ltp', label: 'LTP', fmt: 'num' },
                    { key: 'chg_pct', label: '% Chg', fmt: 'pct' },
                    { key: 'high', label: 'High', fmt: 'num' },
                    { key: 'low', label: 'Low', fmt: 'num' },
                    { key: 'value_cr', label: 'Value ₹Cr', fmt: 'num' },
                    { key: 'vol_ratio', label: 'Vol × avg', fmt: 'num', title: 'Volume vs 20-day average, adjusted for time of day' },
                    { key: 'industry', label: 'Industry' },
                  ]}
                />
              </>
            )}
          </Card>
        )}
      </div>
    </Page>
  );
}
