import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api, RuleSet } from '../api';
import ConditionBuilder, { describeRules } from '../components/ConditionBuilder';
import DataTable from '../components/DataTable';
import { SeriesChart } from '../components/PriceChart';
import SvgChart from '../components/SvgChart';
import { Card, Err, GroupSelect, Kpi, Num, Page, Sel, SymLink, TfSelect } from '../components/ui';
import { cls, daysAgo, nf, today } from '../format';
import { useAction, useStored } from '../hooks';

export default function Backtester() {
  const loc = useLocation() as any;
  const init = loc.state || {};
  const [group, setGroup] = useStored('bt.group', init.group || 'NIFTY 50');
  const [tf, setTf] = useStored('bt.tf', init.tf || 'D');
  const [entry, setEntry] = useStored<RuleSet>(
    'bt.entry',
    init.rules || {
      logic: 'AND',
      conditions: [{ left: { ind: 'EMA', params: [20] }, op: 'crosses_above', right: { ind: 'EMA', params: [50] }, within: 1 }],
    },
  );
  const [exit, setExit] = useStored<RuleSet>('bt.exit', { logic: 'OR', conditions: [{ left: { ind: 'EMA', params: [20] }, op: 'crosses_below', right: { ind: 'EMA', params: [50] }, within: 1 }] });
  const [p, setP] = useStored<any>('bt.p', { side: 'LONG', sl_pct: 3, target_pct: 0, trail_pct: 0, max_bars: 0, capital: 100000, cost_bps: 3, slippage_bps: 2, entry_start: '09:20', entry_end: '14:45', exit_time: '15:15', start: daysAgo(730), end: today() });
  const set = (k: string) => (v: any) => setP({ ...p, [k]: v });
  const intraday = tf.endsWith('m');
  const bt = useAction(() => api.post('/backtest', { ...p, group, tf, entry, exit, intraday }));
  const [tradeFilter, setTradeFilter] = useState('');
  const r = bt.data;
  const s = r?.summary;
  return (
    <Page title="Backtester" sub="Test indicator rules on history: next-bar-open fills, stop/target/trailing exits, costs & slippage, portfolio metrics">
      <div className="grid g2">
        <Card title="Entry conditions" sub={describeRules(entry)}>
          <ConditionBuilder value={entry} onChange={setEntry} defaultTf={tf} />
        </Card>
        <Card title="Exit conditions (optional)" sub={describeRules(exit)}>
          <ConditionBuilder value={exit} onChange={setExit} defaultTf={tf} />
        </Card>
      </div>
      <Card title="Settings">
        <div className="toolbar">
          <GroupSelect value={group} onChange={setGroup} />
          <TfSelect value={tf} onChange={setTf} />
          <Sel label="Side" value={p.side} onChange={set('side')} options={[['LONG', 'Long'], ['SHORT', 'Short']]} />
          <label className="f">
            From
            <input type="date" value={p.start} onChange={(e) => set('start')(e.target.value)} />
          </label>
          <label className="f">
            To
            <input type="date" value={p.end} onChange={(e) => set('end')(e.target.value)} />
          </label>
          <Num label="Stop loss %" value={p.sl_pct} onChange={set('sl_pct')} step={0.25} />
          <Num label="Target %" value={p.target_pct} onChange={set('target_pct')} step={0.25} />
          <Num label="Trailing stop %" value={p.trail_pct} onChange={set('trail_pct')} step={0.25} />
          <Num label="Max bars in trade" value={p.max_bars} onChange={set('max_bars')} />
          <Num label="Capital / trade ₹" value={p.capital} onChange={set('capital')} />
          <Num label="Cost (bps)" value={p.cost_bps} onChange={set('cost_bps')} />
          <Num label="Slippage (bps)" value={p.slippage_bps} onChange={set('slippage_bps')} />
          {intraday && (
            <>
              <label className="f">
                Entries from
                <input type="time" value={p.entry_start} onChange={(e) => set('entry_start')(e.target.value)} />
              </label>
              <label className="f">
                Entries until
                <input type="time" value={p.entry_end} onChange={(e) => set('entry_end')(e.target.value)} />
              </label>
              <label className="f">
                Square-off at
                <input type="time" value={p.exit_time} onChange={(e) => set('exit_time')(e.target.value)} />
              </label>
            </>
          )}
          <span className="spacer" />
          <button className="primary" onClick={() => bt.run()} disabled={bt.busy}>
            {bt.busy ? 'Running backtest…' : '▶ Run backtest'}
          </button>
        </div>
        {intraday && <div className="muted small">Intraday runs use 1-minute history (max ~13 months per run) and square off every position by the session end.</div>}
      </Card>
      <Err msg={bt.error || r?.error} />
      {r?.errors?.length > 0 && <div className="note small">{r.errors.slice(0, 5).join(' · ')}</div>}
      {s && s.trades === 0 && <div className="note">No trades were generated — loosen the entry conditions or extend the date range.</div>}
      {s && s.trades > 0 && (
        <>
          <div className="grid g6" style={{ marginBottom: 12 }}>
            <Kpi label="Net P&L" value={nf(s.net_pnl, 0)} cls={cls(s.net_pnl)} sub={`${nf(s.return_pct)}% on ₹${nf(s.account, 0)} (₹${nf(p.capital, 0)} × ${s.max_open} max open) · CAGR ${nf(s.cagr)}%`} />
            <Kpi label="Trades" value={s.trades} sub={`${s.wins} W / ${s.losses} L · ${r.symbols} symbols`} />
            <Kpi label="Win rate" value={`${nf(s.win_rate, 1)}%`} sub={`streaks +${s.max_win_streak} / −${s.max_loss_streak}`} />
            <Kpi label="Profit factor" value={nf(s.profit_factor)} sub={`expectancy ₹${nf(s.expectancy, 0)} / trade`} />
            <Kpi label="Max drawdown" value={nf(s.max_drawdown, 0)} cls="down" sub={`${nf(s.max_drawdown_pct)}% · Sharpe ${nf(s.sharpe)}`} />
            <Kpi label="Avg win / loss" value={`${nf(s.avg_win, 0)} / ${nf(s.avg_loss, 0)}`} sub={`avg ${nf(s.avg_bars, 1)} bars · ${nf(s.avg_pnl_pct)}%/trade`} />
          </div>
          <div className="grid g2">
            <Card title="Equity curve">
              <SeriesChart series={[{ name: 'Equity', data: s.equity, color: '#22d3ee' }]} height={260} />
            </Card>
            <Card title="Drawdown">
              <SeriesChart series={[{ name: 'Drawdown', data: s.drawdown, color: '#f43f5e' }]} height={260} />
            </Card>
          </div>
          <div className="grid g2">
            <Card title="Monthly P&L">
              <SvgChart xs={s.monthly.map((_: any, i: number) => i)} bars={[{ name: 'P&L', ys: s.monthly.map((m: any) => m.pnl), color: '#818cf8' }]} xfmt={(x) => s.monthly[Math.round(x)]?.month || ''} height={230} />
            </Card>
            <Card title="Exits by reason">
              <DataTable rows={s.by_reason} cols={[{ key: 'reason', label: 'Reason' }, { key: 'count', label: 'Trades', fmt: 'num0' }, { key: 'sum', label: 'P&L', fmt: 'chg' }]} height="short" />
            </Card>
          </div>
          <div className="grid g2">
            <Card title="By symbol">
              <DataTable
                rows={r.per_symbol}
                onRow={(x: any) => setTradeFilter(tradeFilter === x.symbol ? '' : x.symbol)}
                selected={(x: any) => x.symbol === tradeFilter}
                csv="backtest-symbols"
                cols={[
                  { key: 'symbol', label: 'Symbol' },
                  { key: 'trades', label: 'Trades', fmt: 'num0' },
                  { key: 'win_rate', label: 'Win %', fmt: 'num' },
                  { key: 'net_pnl', label: 'Net P&L', fmt: 'chg' },
                  { key: 'avg_pnl_pct', label: 'Avg %', fmt: 'pct' },
                ]}
              />
            </Card>
            <Card title={`Trades${tradeFilter ? ' — ' + tradeFilter : ''}`} sub="click a symbol to filter">
              <DataTable
                rows={r.trades.filter((t: any) => !tradeFilter || t.symbol === tradeFilter)}
                csv="backtest-trades"
                cols={[
                  { key: 'symbol', label: 'Symbol', render: (t: any) => <SymLink s={t.symbol} /> },
                  { key: 'entry_time', label: 'Entry', render: (t: any) => t.entry_time.replace('T', ' ').slice(0, 16) },
                  { key: 'entry', label: 'Price', fmt: 'num' },
                  { key: 'exit_time', label: 'Exit', render: (t: any) => t.exit_time.replace('T', ' ').slice(0, 16) },
                  { key: 'exit', label: 'Price', fmt: 'num' },
                  { key: 'qty', label: 'Qty', fmt: 'num0' },
                  { key: 'pnl', label: 'P&L', fmt: 'chg' },
                  { key: 'pnl_pct', label: '%', fmt: 'pct' },
                  { key: 'reason', label: 'Exit reason' },
                ]}
              />
            </Card>
          </div>
        </>
      )}
    </Page>
  );
}
