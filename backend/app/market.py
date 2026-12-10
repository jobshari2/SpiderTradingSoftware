"""Market overview: dashboard summary & breadth, sectors and groups, index puller/dragger,
comparative performance."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from . import config, history, instruments as ins, store
from .live import engine
from .util import pmap, r2

DASH_INDICES = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "INDIAVIX"]

# Approximate free-float index weights (%), editable from the UI and re-estimable from history.
DEFAULT_WEIGHTS = {
    "NIFTY": {
        "HDFCBANK": 13.0, "ICICIBANK": 8.9, "RELIANCE": 8.4, "INFY": 4.9, "BHARTIARTL": 4.6, "LT": 3.9, "ITC": 3.4, "TCS": 2.9,
        "AXISBANK": 3.0, "SBIN": 3.1, "KOTAKBANK": 2.7, "M&M": 2.5, "BAJFINANCE": 2.3, "HINDUNILVR": 1.9, "SUNPHARMA": 1.6,
        "HCLTECH": 1.5, "MARUTI": 1.5, "NTPC": 1.4, "TITAN": 1.3, "ETERNAL": 1.4, "ULTRACEMCO": 1.2, "TATAMOTORS": 1.0, "TMPV": 1.0,
        "POWERGRID": 1.1, "TRENT": 0.9, "BAJAJFINSV": 1.0, "BEL": 1.1, "TATASTEEL": 1.1, "ASIANPAINT": 0.9, "ADANIPORTS": 0.9,
        "JSWSTEEL": 0.8, "HINDALCO": 0.9, "BAJAJ-AUTO": 0.8, "GRASIM": 0.8, "ONGC": 0.8, "COALINDIA": 0.7, "TECHM": 0.8,
        "SHRIRAMFIN": 0.8, "EICHERMOT": 0.7, "NESTLEIND": 0.7, "SBILIFE": 0.7, "HDFCLIFE": 0.7, "CIPLA": 0.6, "JIOFIN": 0.8,
        "TATACONSUM": 0.6, "APOLLOHOSP": 0.6, "DRREDDY": 0.6, "WIPRO": 0.6, "ADANIENT": 0.5, "INDIGO": 0.9, "MAXHEALTH": 0.6,
        "HEROMOTOCO": 0.5, "BPCL": 0.4, "INDUSINDBK": 0.4,
    },
    "BANKNIFTY": {
        "HDFCBANK": 27.5, "ICICIBANK": 24.5, "SBIN": 9.5, "KOTAKBANK": 8.5, "AXISBANK": 8.8, "INDUSINDBK": 2.8, "FEDERALBNK": 2.6,
        "BANKBARODA": 2.7, "IDFCFIRSTB": 2.4, "AUBANK": 2.4, "CANBK": 2.6, "PNB": 2.3,
    },
}
INDEX_GROUP = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}


def _q(sym):
    return engine.quotes.get(sym)


# ------------------------------------------------------------------ dashboard
def _row(q):
    return {"symbol": q["symbol"], "ltp": r2(q["ltp"]), "chg_pct": r2(q["chg_pct"]), "change": r2(q["change"]), "volume": q.get("volume") or 0,
            "value_cr": r2((q.get("volume") or 0) * (q.get("atp") or q["ltp"]) / 1e7), "high": r2(q.get("high")), "low": r2(q.get("low")), "open": r2(q.get("open"))}


_hi_cache: dict = {"t": 0, "data": {}}


def _hi_lo_levels() -> dict:
    """52-week and multi-year (all-time within available history) high/low per symbol."""
    if time.time() - _hi_cache["t"] < 600 and _hi_cache["data"]:
        return _hi_cache["data"]
    out = {}
    for s, d in list(engine.levels.items()):
        if not len(d):
            continue
        y = d.tail(250)
        out[s] = {"h52": float(y["high"].max()), "l52": float(y["low"].min()), "ath": float(d["high"].max())}
        loc = _local_ath(s)
        if loc:
            out[s]["ath"] = max(out[s]["ath"], loc)
    _hi_cache.update(t=time.time(), data=out)
    return out


_ath_local: dict = {}
ATH_FILE = config.CACHE_DIR / "ath_local.json"


def _local_ath(sym):
    """All-time high from the local NSE history (since 1995), computed once in the background."""
    return _ath_local.get(sym)


def _load_local_ath():
    import json

    if ATH_FILE.exists():
        try:
            _ath_local.update(json.loads(ATH_FILE.read_text()))
        except ValueError:
            pass
    todo = [s for s in ins.U.fno_stocks if s not in _ath_local]
    for i, s in enumerate(todo):
        try:
            d = history._local_daily(s)
            _ath_local[s] = float(d["high"].max()) if d is not None and len(d) else None
        except Exception:
            _ath_local[s] = None
        if i % 40 == 0:
            ATH_FILE.write_text(json.dumps(_ath_local))
    ATH_FILE.write_text(json.dumps(_ath_local))


def start_background():
    import threading

    def run():
        while not ins.U.loaded_at:
            time.sleep(1)
        _load_local_ath()

    threading.Thread(target=run, name="ath-local", daemon=True).start()


def summary() -> dict:
    idx = [_row(q) for s in DASH_INDICES if (q := _q(s))]
    stocks = [q for s in ins.U.fno_stocks if (q := _q(s)) and q.get("ltp")]
    adv = sum(1 for q in stocks if q["chg_pct"] > 0)
    dec = sum(1 for q in stocks if q["chg_pct"] < 0)
    unch = len(stocks) - adv - dec
    rows = [_row(q) for q in stocks]
    lv = _hi_lo_levels()
    new_hi, new_lo, near_hi, near_lo, ath = [], [], [], [], []
    for q in stocks:
        L = lv.get(q["symbol"])
        if not L:
            continue
        r = _row(q)
        hi_today = q.get("high") or q["ltp"]
        lo_today = q.get("low") or q["ltp"]
        if hi_today >= L["h52"]:
            new_hi.append({**r, "level": r2(L["h52"])})
        elif q["ltp"] >= L["h52"] * 0.98:
            near_hi.append({**r, "level": r2(L["h52"]), "gap_pct": r2((L["h52"] / q["ltp"] - 1) * 100)})
        if lo_today <= L["l52"]:
            new_lo.append({**r, "level": r2(L["l52"])})
        elif q["ltp"] <= L["l52"] * 1.02:
            near_lo.append({**r, "level": r2(L["l52"]), "gap_pct": r2((q["ltp"] / L["l52"] - 1) * 100)})
        if hi_today >= L["ath"] * 0.995:
            ath.append({**r, "level": r2(L["ath"])})
    # breadth over the day: share of F&O stocks above open / VWAP
    above_vwap = sum(1 for q in stocks if q.get("atp") and q["ltp"] > q["atp"])
    open_low = [_row(q) for q in stocks if q.get("open") and q.get("low") and abs(q["open"] - q["low"]) <= q["open"] * 0.0003]
    open_high = [_row(q) for q in stocks if q.get("open") and q.get("high") and abs(q["open"] - q["high"]) <= q["open"] * 0.0003]
    sec = sectors()["sectors"]
    return {
        "indices": idx, "breadth": {"advances": adv, "declines": dec, "unchanged": unch, "ad_ratio": r2(adv / dec) if dec else None, "above_vwap": above_vwap, "total": len(stocks)},
        "gainers": sorted(rows, key=lambda r: -(r["chg_pct"] or 0))[:10], "losers": sorted(rows, key=lambda r: (r["chg_pct"] or 0))[:10],
        "active": sorted(rows, key=lambda r: -(r["value_cr"] or 0))[:10],
        "new_high52": new_hi, "new_low52": new_lo, "near_high52": sorted(near_hi, key=lambda r: r["gap_pct"])[:15], "near_low52": sorted(near_lo, key=lambda r: r["gap_pct"])[:15],
        "ath": ath, "open_low": open_low[:20], "open_high": open_high[:20], "sectors": sec,
        "live": engine.status(), "market_open": history.market_open(), "market_phase": history.market_phase(),
    }


# ------------------------------------------------------------------ sectors & groups
def sectors() -> dict:
    out = []
    for s in ins.SECTOR_INDICES + ["BANKNIFTY", "FINNIFTY"]:
        q = _q(s)
        members = ins.sector_members(s)
        mq = [m for x in members if (m := _q(x)) and m.get("ltp")]
        adv = sum(1 for m in mq if m["chg_pct"] > 0)
        dec = sum(1 for m in mq if m["chg_pct"] < 0)
        best = max(mq, key=lambda m: m["chg_pct"]) if mq else None
        worst = min(mq, key=lambda m: m["chg_pct"]) if mq else None
        out.append({"sector": s, "ltp": r2(q["ltp"]) if q else None, "chg_pct": r2(q["chg_pct"]) if q else (r2(np.mean([m["chg_pct"] for m in mq])) if mq else None),
                    "members": len(members), "covered": len(mq), "advances": adv, "declines": dec,
                    "avg_chg": r2(np.mean([m["chg_pct"] for m in mq])) if mq else None,
                    "best": {"symbol": best["symbol"], "chg_pct": r2(best["chg_pct"])} if best else None,
                    "worst": {"symbol": worst["symbol"], "chg_pct": r2(worst["chg_pct"])} if worst else None})
    out.sort(key=lambda r: -(r["chg_pct"] if r["chg_pct"] is not None else -99))
    return {"sectors": out}


def group_detail(name: str) -> dict:
    syms = ins.group_symbols(name)
    engine.ensure(syms)
    rows = []
    for s in syms:
        q = _q(s)
        if not q:
            continue
        d = engine.levels.get(s)
        vr = None
        if d is not None and len(d) > 5 and q.get("volume"):
            avg = float(d["volume"].tail(20).mean())
            t = history.now_ist()
            frac = min(1.0, max(0.05, ((t.hour * 60 + t.minute) - 555) / 375)) if history.market_open() else 1.0
            vr = r2(q["volume"] / (avg * frac)) if avg else None
        rows.append({**_row(q), "vol_ratio": vr, "industry": ins.U.industry.get(s)})
    rows.sort(key=lambda r: -(r["chg_pct"] or 0))
    chg = [r["chg_pct"] for r in rows if r["chg_pct"] is not None]
    return {"group": name, "rows": rows, "stats": {"count": len(rows), "avg_chg": r2(np.mean(chg)) if chg else None,
                                                    "advances": sum(1 for c in chg if c > 0), "declines": sum(1 for c in chg if c < 0),
                                                    "median_chg": r2(np.median(chg)) if chg else None}}


def groups_overview() -> dict:
    """Industry groups of F&O stocks plus custom groups, with average change (rotation view)."""
    out = []
    names = [g for g in ins.U.groups if g.startswith("IND: ")] + list(store.get_groups().keys())
    for g in names:
        syms = ins.group_symbols(g)
        mq = [m for x in syms if (m := _q(x)) and m.get("ltp")]
        if not mq:
            continue
        chg = [m["chg_pct"] for m in mq]
        out.append({"group": g, "count": len(mq), "avg_chg": r2(np.mean(chg)), "advances": sum(1 for c in chg if c > 0), "declines": sum(1 for c in chg if c < 0),
                    "custom": not g.startswith("IND: ")})
    out.sort(key=lambda r: -r["avg_chg"])
    return {"groups": out}


# ------------------------------------------------------------------ puller & dragger
def get_weights(index: str) -> dict:
    saved = store.load("weights", {})
    w = dict(DEFAULT_WEIGHTS.get(index, {}))
    w.update(saved.get(index, {}))
    members = ins.group_symbols(INDEX_GROUP.get(index, index))
    if members:
        w = {s: w.get(s, 0.3) for s in members}
    return w


def set_weights(index: str, weights: dict):
    saved = store.load("weights", {})
    saved[index] = {k.upper(): float(v) for k, v in weights.items()}
    store.save("weights", saved)


def estimate_weights(index: str, days: int = 120) -> dict:
    """Non-negative least squares of index daily returns on member returns (last `days` sessions)."""
    from scipy.optimize import nnls

    members = list(get_weights(index).keys())
    idx = history.daily(index, years=1, live=False)["close"].pct_change()
    cols = {}
    for s, d in pmap(lambda s: history.daily(s, years=1, live=False), members):
        if len(d):
            cols[s] = d["close"].pct_change()
    X = pd.DataFrame(cols).reindex(idx.index).tail(days)
    y = idx.reindex(X.index)
    m = X.notna().all(axis=1) & y.notna()
    X, y = X[m].fillna(0), y[m]
    if len(y) < 30:
        return {"error": "not enough history"}
    coef, _ = nnls(X.values, y.values)
    tot = coef.sum() or 1
    w = {s: round(float(c / tot * 100), 2) for s, c in zip(X.columns, coef)}
    fit = X.values @ coef
    r2v = 1 - ((y.values - fit) ** 2).sum() / ((y.values - y.values.mean()) ** 2).sum()
    return {"weights": w, "r2": round(float(r2v), 4), "days": int(len(y))}


def pullers(index: str = "NIFTY") -> dict:
    index = index.upper()
    w = get_weights(index)
    engine.ensure(list(w))
    iq = _q(index)
    if not iq:
        return {"index": index, "rows": [], "note": "index quote not available yet"}
    prev = iq.get("prev_close") or iq["ltp"]
    tot_w = sum(w.values()) or 1
    rows = []
    for s, wt in w.items():
        q = _q(s)
        if not q or not q.get("prev_close"):
            continue
        ret = q["ltp"] / q["prev_close"] - 1
        pts = prev * (wt / tot_w) * ret
        rows.append({"symbol": s, "weight": r2(wt / tot_w * 100), "ltp": r2(q["ltp"]), "chg_pct": r2(ret * 100), "points": r2(pts)})
    rows.sort(key=lambda r: -r["points"])
    explained = sum(r["points"] for r in rows)
    adv = sum(1 for r in rows if r["chg_pct"] > 0)
    return {"index": index, "ltp": r2(iq["ltp"]), "change": r2(iq["change"]), "chg_pct": r2(iq["chg_pct"]), "explained_points": r2(explained),
            "pullers": [r for r in rows if r["points"] > 0][:15], "draggers": sorted([r for r in rows if r["points"] < 0], key=lambda r: r["points"])[:15],
            "rows": rows, "advances": adv, "declines": len(rows) - adv}


# ------------------------------------------------------------------ comparative chart
def compare(symbols: list[str], tf: str = "D", lookback: int = 120, benchmark: str = "NIFTY") -> dict:
    syms = [s.upper() for s in symbols if s][:8]
    if benchmark and benchmark.upper() not in syms:
        allsyms = syms + [benchmark.upper()]
    else:
        allsyms = syms
    data = dict(pmap(lambda s: history.bars(s, tf, lookback), allsyms))
    series, table = {}, []
    bench = data.get(benchmark.upper()) if benchmark else None
    for s in allsyms:
        d = data.get(s)
        if d is None or not len(d):
            continue
        base = float(d["close"].iloc[0])
        t = (d.index.astype("int64") // 10**9).astype(int)
        series[s] = [{"time": int(a), "value": r2((c / base - 1) * 100)} for a, c in zip(t, d["close"].values)]
        ret = (float(d["close"].iloc[-1]) / base - 1) * 100
        rs = None
        if bench is not None and len(bench) and s != benchmark.upper():
            b = bench["close"].reindex(d.index).ffill()
            if b.notna().any():
                bret = (float(b.iloc[-1]) / float(b.dropna().iloc[0]) - 1) * 100
                rs = r2(ret - bret)
        hi = float(d["high"].max())
        table.append({"symbol": s, "return_pct": r2(ret), "rs_vs_bench": rs, "from_high_pct": r2((float(d["close"].iloc[-1]) / hi - 1) * 100),
                      "volatility": r2(float(d["close"].pct_change().std() * 100)), "benchmark": s == (benchmark or "").upper()})
    table.sort(key=lambda r: -(r["return_pct"] or 0))
    for i, r in enumerate(table):
        r["rank"] = i + 1
    return {"series": series, "table": table, "tf": tf}
