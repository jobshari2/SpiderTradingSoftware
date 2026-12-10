"""FastAPI application: REST API for every module and the built React frontend."""
from __future__ import annotations

import functools
import json
from datetime import datetime
import threading
import time
import traceback

from fastapi import Body, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import (backtest, charttypes, config, deltadash, derivatives, events, formula, history, indicators, instruments as ins, intraday, levels, market,
               nse, patterns, query, replay, scans, store)
from .algo import TEMPLATES as ALGO_TEMPLATES, algo
from .live import engine
from .optionalgo import optalgo
from .upstox import UpstoxError, client
from .util import clean, r2

app = FastAPI(title="Spider-style Market Analytics Portal", version="1.0")
FRONTEND = config.ROOT_DIR / "frontend" / "dist"
BOOT = {"instruments": "pending", "error": "", "started": time.time()}


class CleanJSON(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(clean(content), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def api(fn):
    """Wrap a sync endpoint so numpy / NaN values serialise and errors come back as JSON."""

    @functools.wraps(fn)
    def w(*a, **k):
        try:
            res = fn(*a, **k)
        except (ValueError, KeyError, UpstoxError, formula.FormulaError) as e:
            return CleanJSON({"error": str(e).strip("'\"")}, status_code=400)
        except Exception as e:  # pragma: no cover
            traceback.print_exc()
            return CleanJSON({"error": f"{type(e).__name__}: {e}"}, status_code=500)
        if isinstance(res, JSONResponse) or hasattr(res, "body_iterator") or isinstance(res, (RedirectResponse, FileResponse)):
            return res
        return CleanJSON(res)

    return w


# ============================================================================ startup
def _boot():
    try:
        ins.load()
        BOOT["instruments"] = "ready"
    except Exception as e:
        BOOT["instruments"] = "failed"
        BOOT["error"] = str(e)
        traceback.print_exc()
        return
    engine.listeners += [events.hub.on_poll, algo.on_poll, optalgo.on_poll]
    engine.start()
    derivatives.start_background()
    market.start_background()
    deltadash.dash.start()


@app.on_event("startup")
def startup():
    threading.Thread(target=_boot, name="boot", daemon=True).start()


# ============================================================================ system
@app.get("/api/status")
@api
def status():
    return {"upstox": client.status(), "live": engine.status(), "boot": BOOT, "instruments": {"equities": len(ins.U.equities), "fno": len(ins.U.fno_stocks), "indices": len(ins.U.indices)},
            "deltadash": {"progress": deltadash.dash.progress, "running": deltadash.dash.running, "updated": deltadash.dash.updated},
            "server_time": history.now_ist().strftime("%Y-%m-%d %H:%M:%S"), "market_open": history.market_open(), "market_phase": history.market_phase(), "live_orders": False}


@app.post("/api/upstox/token")
@api
def set_token(body: dict = Body(...)):
    tok = (body.get("token") or "").strip()
    if len(tok) < 20:
        raise ValueError("Paste a valid Upstox access token")
    old = (client._token, client.token_source)
    client.set_token(tok, "pasted")
    try:
        prof = client.profile()
    except UpstoxError as e:
        client._token, client.token_source = old
        raise ValueError(f"Token rejected by Upstox: {e}")
    return {"ok": True, "profile": {k: prof.get(k) for k in ("user_name", "user_id", "broker", "exchanges")} if isinstance(prof, dict) else None}


@app.get("/api/upstox/login")
def upstox_login():
    if not (config.UPSTOX_API_KEY and config.UPSTOX_API_SECRET):
        return CleanJSON({"error": "Set UPSTOX_API_KEY and UPSTOX_API_SECRET in .env to use the login flow"}, status_code=400)
    return RedirectResponse(client.login_url())


@app.get("/api/upstox/callback")
def upstox_callback(code: str = ""):
    try:
        client.exchange_code(code)
        return RedirectResponse("/settings?login=ok")
    except Exception as e:
        return RedirectResponse(f"/settings?login=failed&reason={type(e).__name__}")


@app.get("/api/search")
@api
def search(q: str = "", limit: int = 20):
    return {"results": ins.search(q, limit) if q else []}


@app.get("/api/groups")
@api
def groups():
    custom = store.get_groups()
    return {"groups": [{"name": g, "count": len(ins.group_symbols(g)), "custom": g in custom} for g in ins.list_groups()],
            "sectors": ins.SECTOR_INDICES + ["BANKNIFTY", "FINNIFTY"]}


@app.get("/api/groups/members")
@api
def group_members(name: str):
    return {"name": name, "symbols": ins.group_symbols(name)}


@app.post("/api/groups")
@api
def save_group(body: dict = Body(...)):
    name = (body.get("name") or "").strip().upper()
    syms = [s.strip().upper() for s in body.get("symbols", []) if s.strip()]
    if not name:
        raise ValueError("Group name required")
    bad = [s for s in syms if not ins.key_of(s)]
    store.set_group(name, [s for s in syms if ins.key_of(s)])
    return {"ok": True, "name": name, "invalid": bad}


@app.delete("/api/groups")
@api
def delete_group(name: str):
    store.delete_group(name.upper())
    return {"ok": True}


@app.get("/api/quotes")
@api
def quotes(symbols: str):
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip()][:500]
    engine.ensure(syms)
    out = {}
    for s in syms:
        q = engine.quotes.get(s)
        if q:
            out[s] = {k: (r2(v) if isinstance(v, float) else v) for k, v in q.items() if k != "time"}
    return {"quotes": out}


# ============================================================================ charts
@app.get("/api/indicators")
@api
def indicator_catalog():
    return {"indicators": indicators.catalog(), "candles": patterns.CANDLE_PATTERNS, "timeframes": ["1m", "3m", "5m", "10m", "15m", "25m", "30m", "60m", "75m", "125m", "D", "W", "M"]}


@app.get("/api/chart")
@api
def chart(symbol: str, tf: str = "D", lookback: int = 400, type: str = "candles", box: float = 0, box_pct: float = 0, reversal: int = 3, lines: int = 3, kagi_pct: float = 1.0):
    symbol = symbol.upper()
    if not ins.key_of(symbol):
        raise ValueError(f"Unknown symbol {symbol}")
    engine.watch([symbol])
    df = history.bars(symbol, tf, lookback)
    q = engine.quotes.get(symbol)
    base = {"symbol": symbol, "tf": tf, "type": type, "name": ins.U.names.get(symbol, symbol),
            "quote": {k: (r2(v) if isinstance(v, float) else v) for k, v in q.items() if k != "time"} if q else None}
    if not len(df):
        return {**base, "candles": [], "error": "No data"}
    if type == "heikin":
        return {**base, "candles": charttypes.heikin(df)["bars"]}
    if type == "renko":
        return {**base, **charttypes.renko(df, box or None, box_pct or None), "synthetic": True}
    if type == "linebreak":
        return {**base, **charttypes.line_break(df, lines), "synthetic": True}
    if type == "kagi":
        return {**base, **charttypes.kagi(df, kagi_pct), "synthetic": True}
    if type == "pnf":
        return {**base, **charttypes.point_figure(df, box or None, box_pct or None, reversal), "synthetic": True}
    if type == "darvas":
        return {**base, "candles": history.to_records(df), **charttypes.darvas(df)}
    return {**base, "candles": history.to_records(df)}


@app.post("/api/chart/indicators")
@api
def chart_indicators(body: dict = Body(...)):
    symbol, tf = body["symbol"].upper(), body.get("tf", "D")
    df = history.bars(symbol, tf, int(body.get("lookback", 400)))
    t = (df.index.astype("int64") // 10**9).astype(int)
    out = []
    for spec in body.get("indicators", []):
        name = spec["name"].upper()
        reg = indicators.REGISTRY.get(name)
        if not reg:
            continue
        outputs = spec.get("outputs") or reg.get("outputs") or ["value"]
        series = []
        for o in outputs:
            if name == "PRICE":
                s = indicators.compute(df, name, None, o)
            else:
                s = indicators.compute(df, name, spec.get("params"), None if o == "value" else o)
            series.append({"output": o, "data": [{"time": int(a), "value": round(float(v), 4)} for a, v in zip(t, s.values) if v == v]})
        out.append({"name": name, "params": spec.get("params"), "pane": reg["pane"], "label": reg["label"], "series": series})
    return {"indicators": out}


@app.get("/api/chart/overlays")
@api
def chart_overlays(symbol: str, tf: str = "D", lookback: int = 400, items: str = "trendlines,sr", pct: float = 0, pivot_kind: str = "classic"):
    symbol = symbol.upper()
    df = history.bars(symbol, tf, lookback)
    if not len(df):
        return {}
    want = set(items.split(","))
    tfu = query.norm_tf(tf)
    zz = pct or (4.0 if tfu in ("D", "W", "M") else 0.8)
    out = {}
    if "trendlines" in want:
        out["trendlines"] = levels.trendlines(df, zz * 0.7)
    if "sr" in want:
        out["sr"] = levels.support_resistance(df, zz * 0.6)
    if "zones" in want:
        out["zones"] = levels.supply_demand(df)
    if "patterns" in want:
        out["patterns"] = patterns.chart_patterns(df, zz) + patterns.harmonic_patterns(df, zz)
    if "zigzag" in want:
        out["zigzag"] = [{"time": p["time"], "value": round(p["price"], 2)} for p in patterns.zigzag(df, zz)]
    if "candles" in want:
        out["candles"] = patterns.candle_markers(df)
    if "numerical" in want:
        out["numerical"] = [{k: v for k, v in s.items() if k != "i"} for s in intraday.numerical_signals(df)]
    if "pivots" in want:
        d = history.daily(symbol, years=1)
        out["pivots"] = levels.pivot_table(d, "D", pivot_kind)
    return out


@app.get("/api/compare")
@api
def compare(symbols: str, tf: str = "D", lookback: int = 120, benchmark: str = "NIFTY"):
    return market.compare(symbols.split(","), tf, lookback, benchmark)


# ============================================================================ scanners
@app.get("/api/deltadash")
@api
def delta_dash(group: str | None = None, sort: str = "net"):
    return deltadash.dash.table(group, sort)


@app.get("/api/deltadash/checks")
@api
def delta_checks():
    return {"checks": deltadash.check_catalog(), "bucket_sizes": deltadash.BUCKET_SIZES, "timeframes": deltadash.TFS}


@app.get("/api/deltadash/symbol")
@api
def delta_symbol(symbol: str):
    return deltadash.dash.detail(symbol.upper()) or {"error": "not enough data"}


@app.post("/api/deltadash/refresh")
@api
def delta_refresh():
    threading.Thread(target=deltadash.dash.refresh, daemon=True).start()
    return {"ok": True}


@app.post("/api/scan/technical")
@api
def scan_technical(body: dict = Body(...)):
    return scans.technical(body)


@app.post("/api/scan/market")
@api
def scan_market(body: dict = Body(...)):
    return scans.market(body)


@app.get("/api/formula/help")
@api
def formula_help():
    return {"variables": formula.VARIABLES, "functions": list(formula.FUNCS), "market_presets": scans.MARKET_PRESETS, "tick_presets": scans.TICK_PRESETS}


@app.post("/api/formula/check")
@api
def formula_check(body: dict = Body(...)):
    formula.compile_formula(body.get("formula", ""))
    return {"ok": True}


@app.get("/api/queries/{kind}")
@api
def list_queries(kind: str):
    return {"queries": list(scans.saved(kind).values())}


@app.post("/api/queries/{kind}")
@api
def save_query(kind: str, body: dict = Body(...)):
    return scans.save_query(kind, body)


@app.delete("/api/queries/{kind}/{qid}")
@api
def delete_query(kind: str, qid: str):
    scans.delete_query(kind, qid)
    return {"ok": True}


@app.get("/api/tickquery")
@api
def tick_queries():
    out = []
    for qid, q in events.hub.tick_queries.items():
        out.append({**q, "hits": list(reversed(list(events.hub.tick_hits.get(qid, []))))[:300]})
    return {"queries": out, "market_open": history.market_open(), "live": engine.status()}


@app.post("/api/tickquery")
@api
def tick_query_save(body: dict = Body(...)):
    return events.hub.save_tick_query(body)


@app.delete("/api/tickquery/{qid}")
@api
def tick_query_delete(qid: str):
    events.hub.delete_tick_query(qid)
    return {"ok": True}


@app.get("/api/events")
@api
def list_events(types: str = "", symbol: str = "", group: str = "", limit: int = 500):
    ev = events.hub.list(types.split(",") if types else None, symbol or None, 5000)
    if group:
        members = set(ins.group_symbols(group))
        ev = [e for e in ev if e["symbol"] in members]
    counts = {}
    for e in ev:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    return {"events": ev[:limit], "counts": counts, "types": events.EVENT_TYPES, "settings": events.hub.settings, "market_open": history.market_open()}


@app.post("/api/events/settings")
@api
def event_settings(body: dict = Body(...)):
    events.hub.set_settings(body)
    return {"settings": events.hub.settings}


@app.post("/api/scan/candles")
@api
def scan_candles(body: dict = Body(...)):
    return scans.candles(body)


@app.post("/api/scan/patterns")
@api
def scan_patterns(body: dict = Body(...)):
    return scans.chart_patterns(body)


@app.post("/api/scan/orb")
@api
def scan_orb(body: dict = Body(...)):
    syms = scans.resolve(body.get("group") or "F&O STOCKS", body.get("symbols"))
    rows = intraday.orb_scan(syms, int(body.get("minutes", 15)), float(body.get("buffer_pct", 0.1)), float(body.get("vol_mult", 0)))
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"rows": rows, "counts": counts}


@app.post("/api/scan/numerical")
@api
def scan_numerical(body: dict = Body(...)):
    syms = scans.resolve(body.get("group") or "NIFTY 50", body.get("symbols"))
    return {"rows": intraday.numerical_scan(syms, body.get("tf", "5m"), int(body.get("within", 6)), int(body.get("n", 2)), float(body.get("tol", 0)))}


@app.post("/api/scan/pivots")
@api
def scan_pivots(body: dict = Body(...)):
    return scans.pivot_scan(body)


# ============================================================================ replay
@app.get("/api/replay/days")
@api
def replay_days():
    return {"days": replay.recent_days(20)}


@app.post("/api/replay/start")
@api
def replay_start(body: dict = Body(...)):
    return replay.create(body["date"], body.get("group"), body.get("symbols"), body.get("formula"))


@app.post("/api/replay/{rid}/step")
@api
def replay_step(rid: str, body: dict = Body(...)):
    return replay.get(rid).step(int(body.get("n", 1)), body.get("symbol"), int(body.get("tf", 1)))


@app.post("/api/replay/{rid}/seek")
@api
def replay_seek(rid: str, body: dict = Body(...)):
    return replay.get(rid).seek(body.get("time", "09:15"), body.get("symbol"), int(body.get("tf", 1)))


# ============================================================================ tools
@app.get("/api/tools/pivots")
@api
def tool_pivots(symbol: str, kind: str = "classic", period: str = "D"):
    d = history.daily(symbol.upper(), years=2)
    out = {"symbol": symbol.upper(), "kind": kind, "period": period, **levels.pivot_table(d, period, kind)}
    out["all"] = {k: levels.pivot_table(d, period, k).get("levels") for k in ("classic", "fibonacci", "camarilla", "woodie")}
    return out


@app.get("/api/tools/gann")
@api
def tool_gann(price: float = 0, symbol: str = ""):
    if not price and symbol:
        engine.ensure([symbol.upper()])
        q = engine.quotes.get(symbol.upper())
        price = q["ltp"] if q else float(history.daily(symbol.upper(), years=0.2)["close"].iloc[-1])
    if not price:
        raise ValueError("Enter a price or symbol")
    return {**levels.gann_sq9(float(price)), **levels.gann_square_grid(round(float(price)), 9)}


# ============================================================================ derivatives
@app.get("/api/fno/underlyings")
@api
def fno_underlyings():
    idx = [u for u in ins.FNO_INDICES if u in ins.U.options]
    return {"indices": idx, "stocks": sorted(u for u in ins.U.options if u not in idx), "lots": ins.U.lots}


@app.get("/api/fno/expiries")
@api
def fno_expiries(underlying: str):
    return {"expiries": ins.expiries(underlying.upper()), "futures": [c["expiry"] for c in ins.U.futures.get(underlying.upper(), [])]}


@app.get("/api/fno/oi-buildup")
@api
def fno_oi(group: str = ""):
    return derivatives.oi_buildup(group or None)


@app.get("/api/fno/chain")
@api
def fno_chain(underlying: str, expiry: str = ""):
    return derivatives.chain(underlying, expiry or None)


@app.get("/api/fno/atm-chart")
@api
def fno_atm_chart(underlying: str, expiry: str = "", strike: float = 0):
    return derivatives.atm_premium_chart(underlying.upper(), expiry or ins.expiries(underlying.upper())[0], strike or None)


@app.get("/api/fno/premium")
@api
def fno_premium():
    return derivatives.futures_premium()


@app.get("/api/fno/summary")
@api
def fno_summary(underlying: str):
    return derivatives.summary(underlying)


@app.post("/api/fno/bs")
@api
def fno_bs(body: dict = Body(...)):
    return derivatives.calculator(body)


@app.post("/api/fno/payoff")
@api
def fno_payoff(body: dict = Body(...)):
    return derivatives.payoff(body)


@app.get("/api/fno/template")
@api
def fno_template(underlying: str, name: str, expiry: str = "", width: int = 1, lots: int = 1):
    spec = derivatives.TEMPLATES.get(name)
    if not spec:
        raise ValueError("unknown template")
    return derivatives.legs_from_chain(underlying.upper(), expiry or None, spec, width, lots)


@app.get("/api/fno/positions")
@api
def fno_positions():
    return {"positions": list(store.collection("payoff_positions").values()), "templates": list(derivatives.TEMPLATES)}


@app.post("/api/fno/positions")
@api
def fno_position_save(body: dict = Body(...)):
    import uuid

    body.setdefault("id", uuid.uuid4().hex[:8])
    store.put("payoff_positions", body["id"], body)
    return body


@app.delete("/api/fno/positions/{pid}")
@api
def fno_position_delete(pid: str):
    store.remove("payoff_positions", pid)
    return {"ok": True}


# ============================================================================ market
@app.get("/api/market/summary")
@api
def market_summary():
    return market.summary()


@app.get("/api/market/sectors")
@api
def market_sectors():
    return market.sectors()


@app.get("/api/market/groups")
@api
def market_groups():
    return market.groups_overview()


@app.get("/api/market/group")
@api
def market_group(name: str):
    return market.group_detail(name)


@app.get("/api/market/pullers")
@api
def market_pullers(index: str = "NIFTY"):
    return market.pullers(index)


@app.get("/api/market/weights")
@api
def market_weights(index: str = "NIFTY"):
    return {"index": index.upper(), "weights": market.get_weights(index.upper())}


@app.post("/api/market/weights")
@api
def market_weights_save(body: dict = Body(...)):
    market.set_weights(body["index"].upper(), body["weights"])
    return {"ok": True}


@app.post("/api/market/weights/estimate")
@api
def market_weights_estimate(body: dict = Body(...)):
    return market.estimate_weights(body.get("index", "NIFTY").upper(), int(body.get("days", 120)))


@app.get("/api/eod/delivery")
@api
def eod_delivery(n_avg: int = 20):
    rep = nse.delivery_report(n_avg)
    fno = set(ins.U.fno_stocks)
    n50 = set(ins.U.groups.get("NIFTY 50", []))
    for r in rep.get("rows", []):
        r["fno"] = r["symbol"] in fno
        r["nifty50"] = r["symbol"] in n50
    return rep


@app.get("/api/eod/deals")
@api
def eod_deals(days: int = 30):
    try:
        nse.deals()  # refresh today's copies (cached for 30 min)
    except Exception:
        pass
    rows = nse.past_deals(days)

    def _dt(r):
        try:
            return datetime.strptime(r["date"], "%d-%b-%Y")
        except ValueError:
            return datetime.min

    rows.sort(key=_dt, reverse=True)
    d = {"bulk": [r for r in rows if r["kind"] == "bulk"], "block": [r for r in rows if r["kind"] == "block"]}
    for kind in ("bulk", "block"):
        for r in d.get(kind, []):
            q = engine.quotes.get(r["symbol"])
            if q and q.get("ltp") and r.get("price"):
                r["ltp"] = r2(q["ltp"])
                r["from_deal_pct"] = r2((q["ltp"] / r["price"] - 1) * 100)
            r["value_cr"] = r2((r.get("qty") or 0) * (r.get("price") or 0) / 1e7)
    return d


# ============================================================================ strategy
@app.post("/api/backtest")
@api
def run_backtest(body: dict = Body(...)):
    return backtest.run(body)


@app.get("/api/algo/state")
@api
def algo_state():
    return algo.state()


@app.get("/api/algo/templates")
@api
def algo_templates():
    return {"templates": ALGO_TEMPLATES}


@app.post("/api/algo/strategies")
@api
def algo_save(body: dict = Body(...)):
    return algo.save_strategy(body)


@app.delete("/api/algo/strategies/{sid}")
@api
def algo_delete(sid: str):
    algo.delete_strategy(sid)
    return {"ok": True}


@app.post("/api/algo/strategies/{sid}/status")
@api
def algo_status(sid: str, body: dict = Body(...)):
    st = body.get("status")
    if st not in ("running", "paused", "stopped"):
        raise ValueError("status must be running, paused or stopped")
    return algo.set_status(sid, st)


@app.post("/api/algo/squareoff")
@api
def algo_squareoff(body: dict = Body(default={})):
    algo.square_off(body.get("strategy_id"), "MANUAL", body.get("position_id"))
    return {"ok": True}


@app.get("/api/algo/report")
@api
def algo_report():
    return algo.report()


@app.get("/api/optalgo/state")
@api
def optalgo_state():
    return optalgo.state()


@app.post("/api/optalgo/strategies")
@api
def optalgo_save(body: dict = Body(...)):
    return optalgo.save(body)


@app.delete("/api/optalgo/strategies/{sid}")
@api
def optalgo_delete(sid: str):
    optalgo.delete(sid)
    return {"ok": True}


@app.post("/api/optalgo/strategies/{sid}/status")
@api
def optalgo_status(sid: str, body: dict = Body(...)):
    return optalgo.set_status(sid, body.get("status", "stopped"))


@app.post("/api/optalgo/strategies/{sid}/enter")
@api
def optalgo_enter(sid: str):
    s = optalgo.strategies()[sid]
    return optalgo.enter(s)


@app.post("/api/optalgo/strategies/{sid}/exit")
@api
def optalgo_exit(sid: str):
    return optalgo.exit(sid, "MANUAL") or {"ok": True}


@app.post("/api/optalgo/preview")
@api
def optalgo_preview(body: dict = Body(...)):
    return optalgo.preview(body)


# ============================================================================ frontend
DOCS = config.ROOT_DIR / "docs"
if DOCS.exists():
    app.mount("/features-doc", StaticFiles(directory=DOCS, html=True), name="docs")
if (FRONTEND / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return CleanJSON({"error": "not found"}, status_code=404)
    f = FRONTEND / path
    if path and f.is_file():
        return FileResponse(f)
    idx = FRONTEND / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return CleanJSON({"message": "Frontend not built yet. Run: cd frontend && npm install && npm run build"})
