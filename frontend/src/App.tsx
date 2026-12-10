import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { NavLink, Route, Routes, useNavigate } from 'react-router-dom';
import { api } from './api';
import { SymbolSearch } from './components/ui';
import { cls, nf, pct } from './format';

const P = (f: () => Promise<any>) => lazy(f);
const pages = {
  Dashboard: P(() => import('./pages/Dashboard')),
  Charts: P(() => import('./pages/Charts')),
  Compare: P(() => import('./pages/Compare')),
  DeltaDash: P(() => import('./pages/DeltaDash')),
  TechnicalQuery: P(() => import('./pages/TechnicalQuery')),
  MarketQuery: P(() => import('./pages/MarketQuery')),
  TickQuery: P(() => import('./pages/TickQuery')),
  Events: P(() => import('./pages/Events')),
  CandleScan: P(() => import('./pages/CandleScan')),
  PatternScan: P(() => import('./pages/PatternScan')),
  OpeningRange: P(() => import('./pages/OpeningRange')),
  Numerical: P(() => import('./pages/Numerical')),
  Replay: P(() => import('./pages/Replay')),
  OptionChain: P(() => import('./pages/OptionChain')),
  OIBuildup: P(() => import('./pages/OIBuildup')),
  FuturesPremium: P(() => import('./pages/FuturesPremium')),
  DerivSummary: P(() => import('./pages/DerivSummary')),
  OptionCalc: P(() => import('./pages/OptionCalc')),
  Payoff: P(() => import('./pages/Payoff')),
  Pullers: P(() => import('./pages/Pullers')),
  Sectors: P(() => import('./pages/Sectors')),
  Delivery: P(() => import('./pages/Delivery')),
  Deals: P(() => import('./pages/Deals')),
  PivotGann: P(() => import('./pages/PivotGann')),
  Backtester: P(() => import('./pages/Backtester')),
  AlgoBuilder: P(() => import('./pages/AlgoBuilder')),
  AlgoMonitor: P(() => import('./pages/AlgoMonitor')),
  OptionAlgos: P(() => import('./pages/OptionAlgos')),
  Settings: P(() => import('./pages/Settings')),
};

const NAV: [string, [string, string, keyof typeof pages][]][] = [
  ['Overview', [['/', 'Dashboard', 'Dashboard'], ['/chart', 'Charts', 'Charts'], ['/compare', 'Comparative chart', 'Compare']]],
  [
    'Scanners',
    [
      ['/deltadash', 'Delta Dash', 'DeltaDash'],
      ['/technical', 'Technical Query', 'TechnicalQuery'],
      ['/market-query', 'Market Query', 'MarketQuery'],
      ['/tick-query', 'Tick Query', 'TickQuery'],
      ['/events', 'Event Selector', 'Events'],
      ['/candles', 'Candlestick scanner', 'CandleScan'],
      ['/patterns', 'Chart & Harmonic', 'PatternScan'],
      ['/orb', 'Opening Range', 'OpeningRange'],
      ['/numerical', 'Numerical Analysis', 'Numerical'],
    ],
  ],
  ['Practice', [['/replay', 'Action Replay', 'Replay']]],
  [
    'Derivatives',
    [
      ['/option-chain', 'Option Chain', 'OptionChain'],
      ['/oi-buildup', 'OI Build-up', 'OIBuildup'],
      ['/futures-premium', 'Futures Premium', 'FuturesPremium'],
      ['/deriv-summary', 'Derivative Summary', 'DerivSummary'],
      ['/option-calc', 'Option Calculator', 'OptionCalc'],
      ['/payoff', 'Strategy Payoff', 'Payoff'],
    ],
  ],
  [
    'Market',
    [
      ['/pullers', 'Puller & Dragger', 'Pullers'],
      ['/sectors', 'Sectors & Groups', 'Sectors'],
      ['/delivery', 'Delivery & Bhav', 'Delivery'],
      ['/deals', 'Bulk & Block deals', 'Deals'],
      ['/pivot-gann', 'Pivot & Gann', 'PivotGann'],
    ],
  ],
  [
    'Strategy',
    [
      ['/backtest', 'Backtester', 'Backtester'],
      ['/algo-builder', 'Algo Builder', 'AlgoBuilder'],
      ['/algo-monitor', 'Algo Monitor & P&L', 'AlgoMonitor'],
      ['/option-algos', 'Option Algos', 'OptionAlgos'],
    ],
  ],
  ['System', [['/settings', 'Settings & Status', 'Settings']]],
];

function Topbar() {
  const [q, setQ] = useState<any>({});
  const [st, setSt] = useState<any>(null);
  const prev = useRef<any>({});
  const nav = useNavigate();
  useEffect(() => {
    let alive = true;
    const load = () => {
      api.get('/quotes', { symbols: 'NIFTY,BANKNIFTY,FINNIFTY,MIDCPNIFTY,INDIAVIX,NIFTY FUT1' }).then((d) => {
        if (!alive) return;
        prev.current = q;
        setQ(d.quotes);
      }).catch(() => {});
      api.get('/status').then((d) => alive && setSt(d)).catch(() => alive && setSt(null));
    };
    load();
    const t = setInterval(() => !document.hidden && load(), 3000);
    return () => {
      alive = false;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const feed = st?.live?.feed;
  const live = feed?.connected ? (st?.market_phase === 'pre-open' ? 'Pre-open · streaming' : 'Streaming') : st?.upstox?.has_token ? (st?.market_open ? 'REST polling' : 'Market closed') : 'No token';
  return (
    <div className="topbar">
      <div className="brand">
        <svg width="22" height="22" viewBox="0 0 32 32">
          <rect width="32" height="32" rx="6" fill="#0e7490" />
          <path d="M4 22 L11 14 L16 18 L23 8 L28 12" stroke="#fff" strokeWidth="3" fill="none" />
        </svg>
        Spider Portal <small>analytics</small>
      </div>
      <div className="tickers">
        {['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'INDIAVIX', 'NIFTY FUT1'].map((s) =>
          q[s] ? (
            <div key={s} className="ticker" onClick={() => nav('/chart?symbol=' + encodeURIComponent(s))}>
              <b>{s.replace(' FUT1', ' FUT')}</b>
              <span>{nf(q[s].ltp)}</span>
              <span className={cls(q[s].chg_pct)}>{pct(q[s].chg_pct)}</span>
            </div>
          ) : null,
        )}
      </div>
      <SymbolSearch autoNav placeholder="Symbol → chart" />
      <span className="row small" title={feed ? `feed: ${feed.subscribed} instruments, ${feed.messages} messages` : ''}>
        <span className={'dot ' + (feed?.connected ? 'on' : st?.upstox?.has_token ? '' : 'off')} />
        {live}
      </span>
      <span className="muted small mono">{st?.server_time?.slice(11) || ''}</span>
    </div>
  );
}

export default function App() {
  return (
    <div className="app">
      <Topbar />
      <nav className="sidebar nav">
        {NAV.map(([sec, items]) => (
          <div key={sec}>
            <div className="nav-sec">{sec}</div>
            {items.map(([to, label]) => (
              <NavLink key={to} to={to} end={to === '/'}>
                {label}
              </NavLink>
            ))}
          </div>
        ))}
        <div className="nav-sec">Docs</div>
        <a href="/features-doc/features.html" target="_blank" rel="noreferrer">
          Feature documentation ↗
        </a>
      </nav>
      <main className="main">
        <Suspense fallback={<div className="loading">Loading…</div>}>
          <Routes>
            {NAV.flatMap(([, items]) => items).map(([to, , key]) => {
              const C = pages[key];
              return <Route key={to} path={to} element={<C />} />;
            })}
            <Route path="*" element={<div className="loading">Page not found</div>} />
          </Routes>
        </Suspense>
      </main>
    </div>
  );
}
