"""Universe scanners: Technical Query, Market Query, candlestick, chart/harmonic/zone patterns,
pivot (narrow CPR / near level) scans."""
from __future__ import annotations

import math
import time

import pandas as pd

from . import formula, history, instruments as ins, levels, patterns, query, store
from .live import engine
from .util import pmap, r2


def resolve(group: str | None, symbols: list[str] | None) -> list[str]:
    syms = [s.upper() for s in (symbols or []) if s]
    if group:
        syms += ins.group_symbols(group)
    out = list(dict.fromkeys(s for s in syms if ins.key_of(s)))
    return out


def _quote_cols(sym: str) -> dict:
    q = engine.quotes.get(sym) or {}
    return {"ltp": r2(q.get("ltp")), "chg_pct": r2(q.get("chg_pct")), "volume": q.get("volume")}


# ------------------------------------------------------------------ technical query
def technical(p: dict) -> dict:
    t0 = time.time()
    syms = resolve(p.get("group"), p.get("symbols"))[:600]
    rules = p.get("rules") or {}
    tf = query.norm_tf(p.get("tf", "D"))
    cols = p.get("columns") or []
    if not rules.get("conditions"):
        return {"error": "Add at least one condition"}
    engine.ensure(syms)

    def one(sym):
        ctx = query.Ctx(sym, lookback=int(p.get("lookback", 300)))
        ok = query.eval_last(ctx, rules, tf)
        if not ok:
            return None
        row = {"symbol": sym, **_quote_cols(sym)}
        if row["ltp"] is None:
            d = ctx.df(tf)
            if len(d):
                row["ltp"] = r2(d["close"].iloc[-1])
                row["chg_pct"] = r2((d["close"].iloc[-1] / d["close"].iloc[-2] - 1) * 100) if len(d) > 1 else None
        for i, c in enumerate(cols):
            try:
                row[c.get("label") or f"col{i}"] = query.operand_value(ctx, c, tf)
            except Exception:
                row[c.get("label") or f"col{i}"] = None
        return row

    rows = [r for _, r in pmap(one, syms) if r]
    rows.sort(key=lambda r: -(r.get("chg_pct") or 0))
    return {"rows": rows, "scanned": len(syms), "matched": len(rows), "seconds": round(time.time() - t0, 2), "description": query.describe(rules)}


# ------------------------------------------------------------------ market query
def _levels_for(sym: str) -> pd.DataFrame:
    d = engine.levels.get(sym)
    if d is None:
        d = engine.daily_levels(sym)
    return d


def market(p: dict) -> dict:
    t0 = time.time()
    text = (p.get("formula") or "").strip()
    tree = formula.compile_formula(text) if text else None
    syms = resolve(p.get("group") or "F&O STOCKS", p.get("symbols"))[:600]
    engine.ensure(syms)
    f = p.get("filters") or {}
    extra = [c.upper() for c in (p.get("columns") or [])]
    today_in_daily = not history.market_open() and bool(p.get("use_last_session", True))

    def one(sym):
        q = engine.quotes.get(sym)
        d = _levels_for(sym)
        if d is None or not len(d):
            return None
        if today_in_daily and q and q.get("time") is not None:
            # market closed: treat the last session (from the quote) as "today"
            v = formula.variables_from(d, q, engine.tick_vars(sym))
        else:
            v = formula.variables_from(d, q if history.market_open() or q else None, engine.tick_vars(sym))
        if not v:
            return None
        c = v.get("CLOSE")
        if f.get("min_price") and (c or 0) < float(f["min_price"]):
            return None
        if f.get("max_price") and (c or 0) > float(f["max_price"]):
            return None
        chg = v.get("CHG")
        if f.get("min_chg") not in (None, "") and (chg is None or chg < float(f["min_chg"])):
            return None
        if f.get("max_chg") not in (None, "") and (chg is None or chg > float(f["max_chg"])):
            return None
        if f.get("min_qty") and (v.get("QTY") or 0) < float(f["min_qty"]):
            return None
        if f.get("min_value_lakh") and (v.get("VALUE") or 0) < float(f["min_value_lakh"]):
            return None
        if tree is not None and not formula.evaluate(tree, v):
            return None
        row = {"symbol": sym, "ltp": r2(c), "chg_pct": r2(chg), "open": r2(v.get("OPEN")), "high": r2(v.get("HIGH")), "low": r2(v.get("LOW")),
               "qty": v.get("QTY"), "value_lakh": r2(v.get("VALUE")), "pclose": r2(v.get("PCLOSE"))}
        row.update(formula.round_vars(v, extra))
        return row

    rows = [r for _, r in pmap(one, syms) if r]
    rows.sort(key=lambda r: -(r.get("chg_pct") or 0))
    return {"rows": rows, "scanned": len(syms), "matched": len(rows), "seconds": round(time.time() - t0, 2), "levels_loading": engine.levels_loaded < engine.levels_total}


# ------------------------------------------------------------------ candlesticks
def candles(p: dict) -> dict:
    t0 = time.time()
    syms = resolve(p.get("group") or "NIFTY 50", p.get("symbols"))[:600]
    tf = query.norm_tf(p.get("tf", "D"))
    wanted = [x.upper() for x in (p.get("patterns") or [])] or None
    within = int(p.get("within", 1))

    def one(sym):
        df = history.bars(sym, tf, 60)
        hits = patterns.scan_candles(df, wanted, within)
        return [{"symbol": sym, **h} for h in hits]

    rows = [h for _, hs in pmap(one, syms) for h in (hs or [])]
    rows.sort(key=lambda r: (r["bars_ago"], r["symbol"]))
    return {"rows": rows, "scanned": len(syms), "seconds": round(time.time() - t0, 2), "patterns": patterns.CANDLE_PATTERNS}


# ------------------------------------------------------------------ chart / harmonic / zones
def chart_patterns(p: dict) -> dict:
    t0 = time.time()
    syms = resolve(p.get("group") or "NIFTY 50", p.get("symbols"))[:600]
    tf = query.norm_tf(p.get("tf", "D"))
    pct = float(p.get("pct", 4 if tf in ("D", "W", "M") else 1.0))
    kinds = p.get("kinds") or ["chart", "harmonic"]

    def one(sym):
        df = history.bars(sym, tf, 300)
        if len(df) < 40:
            return []
        out = []
        if "chart" in kinds:
            out += patterns.chart_patterns(df, pct)
        if "harmonic" in kinds:
            out += patterns.harmonic_patterns(df, pct)
        if "zones" in kinds:
            last = float(df["close"].iloc[-1])
            for z in levels.supply_demand(df):
                if z["status"] != "broken" and z["bottom"] * 0.998 <= last <= z["top"] * 1.002:
                    out.append({"pattern": f"IN {z['kind'].upper()} ZONE", "bias": "bull" if z["kind"] == "demand" else "bear", "status": z["status"],
                                "level": z["top"] if z["kind"] == "supply" else z["bottom"], "zone": z})
        last = float(df["close"].iloc[-1])
        return [{"symbol": sym, "ltp": r2(last), **x} for x in out]

    rows = [h for _, hs in pmap(one, syms) for h in (hs or [])]
    return {"rows": rows, "scanned": len(syms), "seconds": round(time.time() - t0, 2)}


# ------------------------------------------------------------------ pivots
def pivot_scan(p: dict) -> dict:
    syms = resolve(p.get("group") or "F&O STOCKS", p.get("symbols"))[:600]
    kind = p.get("kind", "classic")
    near_pct = float(p.get("near_pct", 0.3))
    mode = p.get("mode", "narrow_cpr")

    def one(sym):
        d = _levels_for(sym)
        if d is None or len(d) < 3:
            return None
        q = engine.quotes.get(sym)
        today = history.now_ist().date()
        hist = d[d.index.date < today] if (q and history.market_open()) else d
        if not len(hist):
            return None
        last = hist.iloc[-1]
        lv = levels.pivots(float(last["high"]), float(last["low"]), float(last["close"]), kind=kind)
        cpr = levels.cpr_info(float(last["high"]), float(last["low"]), float(last["close"]))
        ltp = q["ltp"] if q and q.get("ltp") else float(last["close"])
        near = min(((k, v) for k, v in lv.items()), key=lambda kv: abs(kv[1] - ltp))
        row = {"symbol": sym, "ltp": r2(ltp), "chg_pct": r2(q.get("chg_pct")) if q else None, "cpr_width": cpr["width_pct"], "cpr_type": cpr["type"],
               "nearest": near[0], "nearest_level": near[1], "dist_pct": r2((ltp / near[1] - 1) * 100), **{k: v for k, v in lv.items()}}
        if mode == "narrow_cpr" and cpr["width_pct"] >= float(p.get("cpr_max", 0.25)):
            return None
        if mode == "near_level" and abs(row["dist_pct"]) > near_pct:
            return None
        return row

    rows = [r for _, r in pmap(one, syms) if r]
    rows.sort(key=lambda r: r["cpr_width"] if mode == "narrow_cpr" else abs(r["dist_pct"]))
    return {"rows": rows, "scanned": len(syms), "based_on": "next session" if not history.market_open() else "today"}


# ------------------------------------------------------------------ saved queries
def saved(kind: str) -> dict:
    return store.collection(f"queries_{kind}")


def save_query(kind: str, q: dict) -> dict:
    import uuid

    q = dict(q)
    q.setdefault("id", uuid.uuid4().hex[:8])
    store.put(f"queries_{kind}", q["id"], q)
    return q


def delete_query(kind: str, qid: str):
    store.remove(f"queries_{kind}", qid)


MARKET_PRESETS = [
    {"name": "Breakout above 5-day high with 3-day lower highs", "formula": "CLOSE>PHIGHEST AND PCLOSE<PHIGH2 AND PCLOSE2<PHIGH3"},
    {"name": "Breakout above 5-day high on volume", "formula": "CLOSE>PHIGHEST AND QTY>PAVGQTY"},
    {"name": "Open = Low and trading above previous high", "formula": "OPEN=LOW AND CLOSE>PHIGH"},
    {"name": "Open = High and trading below previous low", "formula": "OPEN=HIGH AND CLOSE<PLOW"},
    {"name": "Above R1 with turnover > previous day", "formula": "CLOSE>R1 AND VALUE>PVALUE"},
    {"name": "Inside day breakout", "formula": "PHIGH<PHIGH2 AND PLOW>PLOW2 AND CLOSE>PHIGH"},
    {"name": "20-day high breakout", "formula": "CLOSE>PHIGHEST20 AND QTY>PAVGQTY20*1.5"},
    {"name": "Near 52-week high (within 2%)", "formula": "CLOSE>=HIGH52*0.98"},
    {"name": "Long build-up (futures)", "formula": "CHG>0.5 AND OICHG>2"},
    {"name": "Gap up holding above previous high", "formula": "OPEN>PHIGH AND LOW>PHIGH"},
]
TICK_PRESETS = [
    {"name": "Above previous high & at day high", "formula": "close>phigh and close=high"},
    {"name": "Open = Low & at day high", "formula": "open=low and close=high"},
    {"name": "Took out PDL then at day high", "formula": "low<plow and close=high"},
    {"name": "Never below previous close & at day high", "formula": "low>pclose and close=high"},
    {"name": "Gap above previous high & at day high", "formula": "low>phigh and close=high"},
    {"name": "Turnover/qty 25% over yesterday & at day high", "formula": "((value>(pvalue*1.25)) or (qty>(pqty*1.25))) and close=high"},
    {"name": "Big tick quantity with 1-min surge", "formula": "tickqty>pavgqty*0.002 and chg1m>0.3"},
]
