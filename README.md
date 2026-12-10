# Spider Portal

A market-analytics portal for NSE that implements the 30 core features documented in
[`docs/features.html`](docs/features.html) (the feature study of Spider Software's products).
The screenshots that page embeds are Spider Software's own images and are not committed; the page opens without them.
React + TypeScript frontend, Python (FastAPI) backend, Upstox for historical and live data.

## Run it

Requirements: Python 3.11+, Node 18+.

```powershell
pip install -r backend/requirements.txt
.\start.ps1            # builds the frontend on first run, then serves http://127.0.0.1:8000
.\start.ps1 -Rebuild   # rebuild the frontend after changing it
```

For frontend development with hot reload, run the backend as above and `npm run dev` in `frontend/`
(Vite on http://localhost:5173 proxies `/api` to port 8000).

### Configuration (`.env` in the project root or `backend/`)

| Key | Purpose |
| --- | --- |
| `UPSTOX_ACCESS_TOKEN` | Upstox access token (expires daily around 03:30 IST). It can also be pasted on the **Settings** page. |
| `UPSTOX_API_KEY`, `UPSTOX_API_SECRET` | Optional: enables "Login with Upstox" (OAuth) on the Settings page. |
| `SPIDER_REDIRECT_URI` | OAuth redirect, default `http://localhost:8000/api/upstox/callback`. |
| `NSE_DATA_DIR` | Optional local NSE history folder used for all-time highs (default `D:/NSE Data`). |
| `SPIDER_POLL_SECONDS` | REST quote polling interval when the websocket feed is not streaming (default 2). |

Order routing is **paper only**: algos simulate fills against live prices; no broker orders are ever sent.

## How data flows

* **Instruments** — Upstox instrument master + NSE index constituents (groups, sectors, industries, F&O lots and expiries).
* **History** — Upstox v3 candles, cached as Parquet in `backend/data/cache` (daily, and 1-minute by month).
* **Live** — Upstox Market Data Feed v3 websocket (protobuf, decoded in `feed.py`) from 09:00 to 15:40 IST on weekdays;
  1-minute bars are built from the stream. REST snapshots fill in circuit limits/OI range every 60 s and take over if the feed drops.
* **Rate limits** — one shared limiter keeps under Upstox's 50/s, 500/min and 2000/30 min, with a slower lane for background loaders
  (Delta Dash, previous-day OI, daily levels).
* **NSE files** — delivery bhavcopy and bulk/block deals, cached per day.

## Feature map

| Area | Page | Backend |
| --- | --- | --- |
| Dashboard | breadth, sector heat-map, movers, 52-week/ATH, open=high/low | `market.py` |
| Charts | candles, Heikin-Ashi, Renko, line break, Kagi, P&F, Darvas; 40+ indicators; auto trendlines, S/R, supply/demand, chart/harmonic/candle patterns, zig-zag, numerical turns, pivots/CPR | `charttypes.py`, `indicators.py`, `levels.py`, `patterns.py` |
| Comparative chart | rebased performance + relative strength | `market.compare` |
| Delta Dash | 100 bullish/bearish checks × 6 timeframes over the F&O universe, drill-down matrix | `deltadash.py` |
| Technical Query | multi-timeframe indicator conditions, saved queries | `query.py`, `scans.py` |
| Market Query | Spider-style formulas (PHIGH, PCLOSE2, PAVGQTY, R1 …) over live quotes | `formula.py`, `scans.py` |
| Tick Query / Event Selector | formulas and 18 event types evaluated on every live tick | `events.py` |
| Candlestick / Chart & Harmonic / ORB / Numerical / Pivot scanners | pattern and level scanners | `patterns.py`, `intraday.py`, `levels.py` |
| Action Replay | minute-by-minute replay of a past session with scanner + events | `replay.py` |
| Derivatives | option chain (OI, IV, Greeks, PCR, max pain, straddle chart), OI build-up, futures premium & rollover, derivative summary, option calculator, strategy payoff | `derivatives.py` |
| Market tools | puller & dragger, sectors & groups, delivery analysis, bulk & block deals, pivot calculator, Gann square of 9 | `market.py`, `nse.py`, `levels.py` |
| Strategy | backtester, no-code algo builder, algo monitor & P&L report, option basket algos | `backtest.py`, `algo.py`, `risk.py`, `optionalgo.py` |

## Layout

```
backend/app/     FastAPI app (main.py) and engines
backend/data/    runtime state and caches (safe to delete caches)
frontend/src/    React app: pages/ (one per feature), components/ (charts, tables, condition builder)
docs/            feature documentation with screenshots
```
