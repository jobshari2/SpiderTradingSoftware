"""F&O analytics: Black-Scholes / IV / Greeks, strategy payoff, option chain analytics (PCR, max
pain, OI by strike), futures OI build-up, futures premium & cost of carry, derivative summary."""
from __future__ import annotations

import json
import math
import threading
import time
import traceback
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import ndtr

from . import config, history, instruments as ins
from .live import engine
from .upstox import client, UpstoxError
from .util import r2

RISK_FREE = 0.065
_npdf = lambda x: np.exp(-0.5 * np.asarray(x, dtype=float) ** 2) / math.sqrt(2 * math.pi)


# ============================================================================ Black-Scholes
def bs(S, K, T, r, sigma, q=0.0, kind="CE"):
    """Price and Greeks. T in years, sigma as a fraction. Works on numpy arrays for S."""
    S = np.asarray(S, dtype=float)
    kind = kind.upper()
    if T <= 0 or sigma <= 0:
        intrinsic = np.maximum(S - K, 0) if kind == "CE" else np.maximum(K - S, 0)
        delta = np.where(S > K, 1.0, 0.0) if kind == "CE" else np.where(S < K, -1.0, 0.0)
        z = np.zeros_like(S)
        return {"price": intrinsic, "delta": delta, "gamma": z, "theta": z, "vega": z, "rho": z}
    sq = sigma * math.sqrt(T)
    d1 = (np.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / sq
    d2 = d1 - sq
    eq, er = math.exp(-q * T), math.exp(-r * T)
    pdf = _npdf(d1)
    if kind == "CE":
        price = S * eq * ndtr(d1) - K * er * ndtr(d2)
        delta = eq * ndtr(d1)
        theta = (-S * eq * pdf * sigma / (2 * math.sqrt(T)) - r * K * er * ndtr(d2) + q * S * eq * ndtr(d1)) / 365
        rho = K * T * er * ndtr(d2) / 100
    else:
        price = K * er * ndtr(-d2) - S * eq * ndtr(-d1)
        delta = -eq * ndtr(-d1)
        theta = (-S * eq * pdf * sigma / (2 * math.sqrt(T)) + r * K * er * ndtr(-d2) - q * S * eq * ndtr(-d1)) / 365
        rho = -K * T * er * ndtr(-d2) / 100
    gamma = eq * pdf / (S * sq)
    vega = S * eq * pdf * math.sqrt(T) / 100
    return {"price": price, "delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "rho": rho}


def implied_vol(price, S, K, T, r=RISK_FREE, q=0.0, kind="CE") -> float | None:
    if T <= 0 or price <= 0:
        return None
    intrinsic = max(S - K, 0) if kind.upper() == "CE" else max(K - S, 0)
    if price < intrinsic * math.exp(-r * T) - 1e-6:
        return None
    f = lambda s: float(bs(S, K, T, r, s, q, kind)["price"]) - price
    try:
        return brentq(f, 1e-4, 5.0, maxiter=200)
    except (ValueError, RuntimeError):
        return None


def years_to(expiry: str, now: datetime | None = None) -> float:
    now = now or history.now_ist()
    e = datetime.fromisoformat(expiry).replace(hour=15, minute=30)
    return max((e - now).total_seconds(), 0) / (365 * 86400)


def calculator(p: dict) -> dict:
    """Option calculator: price & Greeks from volatility, or IV from a market price."""
    S, K = float(p["spot"]), float(p["strike"])
    kind = p.get("kind", "CE").upper()
    r = float(p.get("rate", RISK_FREE * 100)) / 100
    q = float(p.get("dividend", 0)) / 100
    if p.get("expiry"):
        T = years_to(p["expiry"])
    else:
        T = float(p.get("days", 7)) / 365
    iv = None
    if p.get("market_price"):
        iv = implied_vol(float(p["market_price"]), S, K, T, r, q, kind)
        sigma = iv if iv else float(p.get("volatility", 15)) / 100
    else:
        sigma = float(p.get("volatility", 15)) / 100
    g = {k: float(v) for k, v in bs(S, K, T, r, sigma, q, kind).items()}
    other = "PE" if kind == "CE" else "CE"
    g2 = {k: float(v) for k, v in bs(S, K, T, r, sigma, q, other).items()}
    grid = np.linspace(S * 0.8, S * 1.2, 81)
    curve = bs(grid, K, T, r, sigma, q, kind)
    expiry = np.maximum(grid - K, 0) if kind == "CE" else np.maximum(K - grid, 0)
    return {"kind": kind, "T_days": round(T * 365, 2), "sigma": round(sigma * 100, 2), "implied_vol": round(iv * 100, 2) if iv else None,
            "price": round(g["price"], 2), "delta": round(g["delta"], 4), "gamma": round(g["gamma"], 6), "theta": round(g["theta"], 3), "vega": round(g["vega"], 3), "rho": round(g["rho"], 3),
            "other": {"kind": other, **{k: round(v, 4) for k, v in g2.items()}},
            "parity_check": round(g["price"] - g2["price"] if kind == "CE" else g2["price"] - g["price"], 2), "parity_theory": round(S * math.exp(-q * T) - K * math.exp(-r * T), 2),
            "curve": [{"spot": round(float(s), 2), "value": round(float(v), 2), "expiry": round(float(e), 2), "delta": round(float(d), 4)} for s, v, e, d in zip(grid, curve["price"], expiry, curve["delta"])]}


# ============================================================================ payoff
def payoff(p: dict) -> dict:
    legs = p.get("legs") or []
    if not legs:
        return {"error": "Add at least one leg"}
    spot = float(p["spot"])
    r = float(p.get("rate", RISK_FREE * 100)) / 100
    rng = float(p.get("range_pct", 10)) / 100
    grid = np.linspace(spot * (1 - rng), spot * (1 + rng), 241)
    now = history.now_ist()
    exps = [l["expiry"] for l in legs if l.get("expiry")]
    first_exp = min(exps) if exps else None
    target = now + timedelta(days=float(p.get("days_forward", 0)))
    exp_pnl = np.zeros_like(grid)
    t0_pnl = np.zeros_like(grid)
    tgt_pnl = np.zeros_like(grid)
    net_premium = 0.0
    greeks = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    rows = []
    for l in legs:
        kind = l.get("kind", "CE").upper()
        sgn = 1 if l.get("side", "BUY").upper() == "BUY" else -1
        qty = float(l.get("lots", 1)) * float(l.get("lot_size", 1))
        prem = float(l.get("premium", 0))
        if kind == "FUT":
            exp_pnl += sgn * qty * (grid - prem)
            t0_pnl += sgn * qty * (grid - prem)
            tgt_pnl += sgn * qty * (grid - prem)
            greeks["delta"] += sgn * qty
            rows.append({**l, "value_now": None})
            continue
        K = float(l["strike"])
        iv = float(l.get("iv") or p.get("iv") or 15) / 100
        net_premium += -sgn * qty * prem
        T_now = years_to(l["expiry"], now) if l.get("expiry") else float(l.get("days", 7)) / 365
        T_at_first = years_to(l["expiry"], datetime.fromisoformat(first_exp).replace(hour=15, minute=30)) if (l.get("expiry") and first_exp) else 0.0
        T_tgt = years_to(l["expiry"], target) if l.get("expiry") else max(T_now - float(p.get("days_forward", 0)) / 365, 0)
        val_exp = bs(grid, K, T_at_first, r, iv, 0, kind)["price"]
        exp_pnl += sgn * qty * (val_exp - prem)
        t0_pnl += sgn * qty * (bs(grid, K, T_now, r, iv, 0, kind)["price"] - prem)
        tgt_pnl += sgn * qty * (bs(grid, K, T_tgt, r, iv, 0, kind)["price"] - prem)
        g = bs(spot, K, T_now, r, iv, 0, kind)
        for k in greeks:
            greeks[k] += sgn * qty * float(g[k])
        rows.append({**l, "value_now": round(float(g["price"]), 2)})
    # breakevens
    be = []
    for i in range(1, len(grid)):
        a, b = exp_pnl[i - 1], exp_pnl[i]
        if a == 0 or (a < 0) != (b < 0):
            x = grid[i - 1] + (grid[i] - grid[i - 1]) * (abs(a) / (abs(a) + abs(b)) if (a - b) else 0)
            be.append(round(float(x), 2))
    edge_up = exp_pnl[-1] - exp_pnl[-2]
    edge_dn = exp_pnl[0] - exp_pnl[1]
    max_p = float(exp_pnl.max())
    max_l = float(exp_pnl.min())
    unlimited_profit = (edge_up > 1e-6 and exp_pnl[-1] == max_p) or (edge_dn > 1e-6 and exp_pnl[0] == max_p)
    unlimited_loss = (edge_up < -1e-6 and exp_pnl[-1] == max_l) or (edge_dn < -1e-6 and exp_pnl[0] == max_l)
    # probability of profit under a lognormal at the average IV
    ivs = [float(l.get("iv") or p.get("iv") or 15) / 100 for l in legs if l.get("kind", "CE").upper() != "FUT"]
    sig = (sum(ivs) / len(ivs)) if ivs else 0.15
    T = years_to(first_exp, now) if first_exp else 7 / 365
    pop = None
    if T > 0:
        z = (np.log(grid / spot) - (r - 0.5 * sig * sig) * T) / (sig * math.sqrt(T))
        cdf = ndtr(z)
        prob = np.diff(np.concatenate([[0.0], cdf]))
        prob[-1] += 1 - cdf[-1]
        pop = round(float(prob[exp_pnl > 0].sum()) * 100, 1)
    return {
        "grid": [round(float(x), 2) for x in grid], "expiry_pnl": [round(float(x), 2) for x in exp_pnl], "t0_pnl": [round(float(x), 2) for x in t0_pnl],
        "target_pnl": [round(float(x), 2) for x in tgt_pnl], "breakevens": be, "max_profit": "Unlimited" if unlimited_profit else round(max_p, 2),
        "max_loss": "Unlimited" if unlimited_loss else round(max_l, 2), "net_premium": round(net_premium, 2), "pop": pop,
        "greeks": {k: round(v, 3) for k, v in greeks.items()}, "legs": rows, "first_expiry": first_exp, "spot": spot,
    }


# ============================================================================ option chain
_chain_cache: dict = {}


def chain(underlying: str, expiry: str | None = None) -> dict:
    und = underlying.upper()
    exps = ins.expiries(und)
    if not exps:
        return {"error": f"No options for {und}"}
    expiry = expiry if expiry in exps else exps[0]
    ck = (und, expiry)
    c = _chain_cache.get(ck)
    if c and time.time() - c[0] < 5:
        return c[1]
    key = ins.key_of(und)
    raw = client.option_chain(key, expiry)
    rows = []
    spot = None
    for x in raw:
        spot = x.get("underlying_spot_price") or spot
        ce, pe = x.get("call_options") or {}, x.get("put_options") or {}
        cm, pm = ce.get("market_data") or {}, pe.get("market_data") or {}
        cg, pg = ce.get("option_greeks") or {}, pe.get("option_greeks") or {}
        rows.append({
            "strike": float(x["strike_price"]),
            "ce_key": ce.get("instrument_key"), "pe_key": pe.get("instrument_key"),
            "ce_ltp": cm.get("ltp"), "ce_oi": cm.get("oi") or 0, "ce_prev_oi": cm.get("prev_oi") or 0, "ce_volume": cm.get("volume") or 0,
            "ce_close": cm.get("close_price"), "ce_bid": cm.get("bid_price"), "ce_ask": cm.get("ask_price"),
            "ce_iv": cg.get("iv"), "ce_delta": cg.get("delta"), "ce_gamma": cg.get("gamma"), "ce_theta": cg.get("theta"), "ce_vega": cg.get("vega"),
            "pe_ltp": pm.get("ltp"), "pe_oi": pm.get("oi") or 0, "pe_prev_oi": pm.get("prev_oi") or 0, "pe_volume": pm.get("volume") or 0,
            "pe_close": pm.get("close_price"), "pe_bid": pm.get("bid_price"), "pe_ask": pm.get("ask_price"),
            "pe_iv": pg.get("iv"), "pe_delta": pg.get("delta"), "pe_gamma": pg.get("gamma"), "pe_theta": pg.get("theta"), "pe_vega": pg.get("vega"),
        })
    rows.sort(key=lambda r: r["strike"])
    for r in rows:
        r["ce_oi_chg"] = (r["ce_oi"] or 0) - (r["ce_prev_oi"] or 0)
        r["pe_oi_chg"] = (r["pe_oi"] or 0) - (r["pe_prev_oi"] or 0)
        r["ce_chg"] = r2((r["ce_ltp"] or 0) - (r["ce_close"] or 0)) if r["ce_close"] else None
        r["pe_chg"] = r2((r["pe_ltp"] or 0) - (r["pe_close"] or 0)) if r["pe_close"] else None
    spot = float(spot or (engine.quote(und) or {}).get("ltp") or 0)
    res = {"underlying": und, "expiry": expiry, "expiries": exps, "spot": spot, "lot": ins.U.lots.get(und), "rows": rows, **chain_stats(rows, spot)}
    _chain_cache[ck] = (time.time(), res)
    return res


def chain_stats(rows: list[dict], spot: float) -> dict:
    if not rows:
        return {}
    strikes = np.array([r["strike"] for r in rows])
    ce_oi = np.array([r["ce_oi"] or 0 for r in rows], dtype=float)
    pe_oi = np.array([r["pe_oi"] or 0 for r in rows], dtype=float)
    ce_vol = sum(r["ce_volume"] or 0 for r in rows)
    pe_vol = sum(r["pe_volume"] or 0 for r in rows)
    pain = [float((ce_oi * np.maximum(k - strikes, 0)).sum() + (pe_oi * np.maximum(strikes - k, 0)).sum()) for k in strikes]
    mp = float(strikes[int(np.argmin(pain))])
    atm_i = int(np.argmin(np.abs(strikes - spot))) if spot else len(rows) // 2
    atm = rows[atm_i]
    straddle = (atm["ce_ltp"] or 0) + (atm["pe_ltp"] or 0)
    atm_iv = np.nanmean([x for x in (atm["ce_iv"], atm["pe_iv"]) if x]) if (atm["ce_iv"] or atm["pe_iv"]) else None
    res_i, sup_i = int(np.argmax(ce_oi)), int(np.argmax(pe_oi))
    ce_add = np.array([r["ce_oi_chg"] for r in rows])
    pe_add = np.array([r["pe_oi_chg"] for r in rows])
    return {
        "pcr": r2(pe_oi.sum() / ce_oi.sum(), 3) if ce_oi.sum() else None, "pcr_volume": r2(pe_vol / ce_vol, 3) if ce_vol else None,
        "pcr_change": r2(pe_add.sum() / ce_add.sum(), 3) if ce_add.sum() > 0 else None,
        "max_pain": mp, "pain_curve": [{"strike": float(k), "pain": p} for k, p in zip(strikes, pain)],
        "atm_strike": atm["strike"], "atm_iv": r2(atm_iv) if atm_iv else None, "straddle": r2(straddle),
        "expected_move_pct": r2(straddle / spot * 100) if spot else None, "range_low": r2(spot - straddle), "range_high": r2(spot + straddle),
        "resistance": float(strikes[res_i]), "support": float(strikes[sup_i]),
        "max_ce_add": float(strikes[int(np.argmax(ce_add))]) if len(ce_add) else None, "max_pe_add": float(strikes[int(np.argmax(pe_add))]) if len(pe_add) else None,
        "total_ce_oi": float(ce_oi.sum()), "total_pe_oi": float(pe_oi.sum()), "total_ce_oi_chg": float(ce_add.sum()), "total_pe_oi_chg": float(pe_add.sum()),
    }


def atm_premium_chart(underlying: str, expiry: str, strike: float | None = None) -> dict:
    """1-minute chart of the ATM CE + PE combined premium (straddle) with a 21-period SMA."""
    c = chain(underlying, expiry)
    if "error" in c:
        return c
    strike = strike or c["atm_strike"]
    row = next((r for r in c["rows"] if r["strike"] == float(strike)), None)
    if not row:
        return {"error": "strike not found"}
    out = {}
    for side in ("ce", "pe"):
        k = row[f"{side}_key"]
        try:
            df = history._to_df(client.intraday(k, "minutes", 1))
        except UpstoxError:
            df = history._to_df([])
        out[side] = df["close"] if len(df) else pd.Series(dtype=float)
    if not len(out["ce"]) or not len(out["pe"]):
        return {"strike": strike, "series": [], "note": "No intraday option candles yet today"}
    comb = (out["ce"] + out["pe"]).dropna()
    sma = comb.rolling(21).mean()
    t = (comb.index.astype("int64") // 10**9).astype(int)
    return {"strike": strike, "series": [{"time": int(a), "value": r2(v), "sma": r2(s)} for a, v, s in zip(t, comb.values, sma.values)]}


# ============================================================================ futures: previous day, build-up, premium
_prev: dict[str, dict] = {}  # future key -> {"close", "oi", "day"}
_prev_state = {"loaded": 0, "total": 0, "day": None, "running": False}
PREV_FILE = config.CACHE_DIR / "fut_prev.json"


def _prev_day_for(key: str) -> dict | None:
    """Last few daily closes and OIs of a futures contract: {"rows": [[day, close, oi], ...]}"""
    today = history.now_ist().date()
    try:
        cs = client.candles(key, "days", 1, today.isoformat(), (today - timedelta(days=12)).isoformat())
    except UpstoxError:
        return None
    df = history._to_df(cs)
    df = df[df.index.date < today]
    if not len(df):
        return None
    return {"rows": [[d.date().isoformat(), float(c), float(o)] for d, c, o in zip(df.index[-4:], df["close"].values[-4:], df["oi"].values[-4:])]}


def _prev_for(key: str, session_day: str) -> dict:
    """Close / OI of the session before `session_day` (the quote's trading day)."""
    p = _prev.get(key) or {}
    rows = [r for r in p.get("rows", []) if r[0] < session_day]
    if not rows:
        return {}
    return {"day": rows[-1][0], "close": rows[-1][1], "oi": rows[-1][2]}


def load_prev_futures():
    """Previous-session close and OI for every near/next/far future (one daily-candle call each)."""
    if _prev_state["running"]:
        return
    _prev_state["running"] = True
    try:
        today = history.now_ist().date().isoformat()
        if PREV_FILE.exists():
            saved = json.loads(PREV_FILE.read_text())
            if saved.get("day") == today and saved.get("v") == 2:
                _prev.update(saved["data"])
        keys = [c["key"] for cs in ins.U.futures.values() for c in cs[:1]]
        todo = [k for k in keys if k not in _prev]
        _prev_state.update(total=len(keys), loaded=len(keys) - len(todo), day=today)
        for i, k in enumerate(todo):
            if not client.has_token():
                break
            with client.background():
                r = _prev_day_for(k)
            if r:
                _prev[k] = r
            _prev_state["loaded"] += 1
            if i % 25 == 0:
                PREV_FILE.write_text(json.dumps({"day": today, "v": 2, "data": _prev}))
        PREV_FILE.write_text(json.dumps({"day": today, "v": 2, "data": _prev}))
    except Exception:
        traceback.print_exc()
    finally:
        _prev_state["running"] = False


def start_background():
    def run():
        while not ins.U.loaded_at:
            time.sleep(1)
        load_prev_futures()
    threading.Thread(target=run, name="fut-prev", daemon=True).start()


def classify(price_chg: float, oi_chg: float) -> str:
    if price_chg >= 0 and oi_chg >= 0:
        return "Long Build-up"
    if price_chg < 0 and oi_chg >= 0:
        return "Short Build-up"
    if price_chg >= 0 and oi_chg < 0:
        return "Short Covering"
    return "Long Unwinding"


def _fut_row(und: str, idx: int = 0) -> dict | None:
    cs = ins.U.futures.get(und) or []
    if len(cs) <= idx:
        return None
    c = cs[idx]
    q = engine.quotes.get(f"{und} FUT{idx + 1}") if idx == 0 else _far_quotes().get(c["key"])
    if not q or not q.get("ltp"):
        return None
    sday = (q.get("time") or history.now_ist()).date().isoformat()
    prev = _prev_for(c["key"], sday)
    pc = q.get("prev_close") or prev.get("close")
    poi = prev.get("oi")
    oi = q.get("oi") or 0
    chg = (q["ltp"] / pc - 1) * 100 if pc else 0.0
    oi_chg = (oi - poi) if poi else None
    return {"symbol": und, "contract": c["symbol"], "expiry": c["expiry"], "lot": c["lot"], "ltp": r2(q["ltp"]), "chg_pct": r2(chg),
            "oi": oi, "prev_oi": poi, "oi_chg": oi_chg, "oi_chg_pct": r2(oi_chg / poi * 100) if poi else None, "volume": q.get("volume") or 0,
            "buildup": classify(chg, oi_chg) if oi_chg is not None else None}


def buildup_of(symbol: str) -> str | None:
    if symbol not in ins.U.futures:
        return None
    r = _fut_row(symbol)
    return r["buildup"] if r else None


def premium_of(symbol: str) -> float | None:
    f = engine.quotes.get(f"{symbol} FUT1")
    s = engine.quotes.get(symbol)
    if not f or not s or not f.get("ltp") or not s.get("ltp"):
        return None
    return f["ltp"] - s["ltp"]


def oi_buildup(group: str | None = None) -> dict:
    unds = [u for u in ins.U.futures if u in ins.U.equities or u in ins.U.indices]
    if group:
        members = set(ins.group_symbols(group))
        unds = [u for u in unds if u in members]
    rows = [r for r in (_fut_row(u) for u in unds) if r]
    counts = {}
    for r in rows:
        if r["buildup"]:
            counts[r["buildup"]] = counts.get(r["buildup"], 0) + 1
    rows.sort(key=lambda r: abs(r["oi_chg_pct"] or 0), reverse=True)
    return {"rows": rows, "counts": counts, "prev_loaded": _prev_state["loaded"], "prev_total": _prev_state["total"]}


_far: dict = {"t": 0.0, "q": {}}


def _far_quotes() -> dict:
    """Quotes for next/far month futures (not in the live poll), cached for 15 s."""
    if time.time() - _far["t"] < 15:
        return _far["q"]
    keys = [c["key"] for cs in ins.U.futures.values() for c in cs[1:3]]
    try:
        raw = client.quotes(keys)
        _far["q"] = {k: engine._parse(k, k, q) for k, q in raw.items()}
    except UpstoxError:
        pass
    _far["t"] = time.time()
    return _far["q"]


def futures_premium() -> dict:
    far = _far_quotes()
    rows = []
    today = history.now_ist().date()
    for und, cs in ins.U.futures.items():
        s = engine.quotes.get(und)
        if not s or not s.get("ltp") or not cs:
            continue
        spot = s["ltp"]
        r = {"symbol": und, "spot": r2(spot), "spot_chg": r2(s.get("chg_pct")), "lot": cs[0]["lot"]}
        ois = []
        for i, c in enumerate(cs[:3]):
            q = engine.quotes.get(f"{und} FUT1") if i == 0 else far.get(c["key"])
            if not q or not q.get("ltp"):
                ois.append(0)
                continue
            days = max((date.fromisoformat(c["expiry"]) - today).days, 0) + 1
            prem = q["ltp"] - spot
            tag = ["near", "next", "far"][i]
            r[f"{tag}_expiry"] = c["expiry"]
            r[f"{tag}"] = r2(q["ltp"])
            r[f"{tag}_prem"] = r2(prem)
            r[f"{tag}_prem_pct"] = r2(prem / spot * 100, 3)
            r[f"{tag}_carry_pa"] = r2(prem / spot * 100 * 365 / days)
            r[f"{tag}_oi"] = q.get("oi") or 0
            r[f"{tag}_days"] = days
            ois.append(q.get("oi") or 0)
        tot = sum(ois)
        r["rollover_pct"] = r2(sum(ois[1:]) / tot * 100) if tot else None
        if r.get("near") and r.get("next"):
            r["spread"] = r2(r["next"] - r["near"])
        rows.append(r)
    rows.sort(key=lambda r: r.get("near_carry_pa") or 0, reverse=True)
    return {"rows": rows}


def summary(underlying: str) -> dict:
    und = underlying.upper()
    cs = ins.U.futures.get(und) or []
    spot_q = engine.quote(und) or {}
    far = _far_quotes()
    futs = []
    for i, c in enumerate(cs):
        q = engine.quotes.get(f"{und} FUT1") if i == 0 else far.get(c["key"])
        if not q:
            continue
        prev = _prev_for(c["key"], (q.get("time") or history.now_ist()).date().isoformat())
        futs.append({"contract": c["symbol"], "expiry": c["expiry"], "ltp": r2(q["ltp"]), "chg_pct": r2(q.get("chg_pct")), "oi": q.get("oi"), "prev_oi": prev.get("oi"),
                     "volume": q.get("volume"), "premium": r2(q["ltp"] - spot_q["ltp"]) if spot_q.get("ltp") else None})
    for i in range(1, len(futs)):
        futs[i]["spread_vs_prev"] = r2(futs[i]["ltp"] - futs[i - 1]["ltp"])
    out = {"underlying": und, "spot": spot_q, "lot": ins.U.lots.get(und), "futures": futs, "expiries": ins.expiries(und)}
    try:
        ch = chain(und)
        out["options"] = {k: ch.get(k) for k in ("expiry", "pcr", "pcr_volume", "max_pain", "atm_strike", "atm_iv", "straddle", "expected_move_pct", "range_low", "range_high", "resistance", "support", "total_ce_oi", "total_pe_oi", "total_ce_oi_chg", "total_pe_oi_chg")}
    except UpstoxError as e:
        out["options"] = {"error": str(e)}
    # basis chart: near-month contract daily closes vs spot
    try:
        if cs:
            today = history.now_ist().date()
            fd = history._to_df(client.candles(cs[0]["key"], "days", 1, today.isoformat(), (today - timedelta(days=100)).isoformat()))
            sd = history.daily(und, years=0.4)
            j = fd[["close", "oi"]].join(sd[["close"]].rename(columns={"close": "spot"}), how="inner")
            t = (j.index.astype("int64") // 10**9).astype(int)
            out["basis"] = [{"time": int(a), "future": r2(f), "spot": r2(s), "premium": r2(f - s), "oi": float(o)} for a, f, s, o in zip(t, j["close"], j["spot"], j["oi"])]
    except UpstoxError:
        out["basis"] = []
    return out


# ============================================================================ strategy templates
TEMPLATES = {
    "long_straddle": [("CE", 0, "BUY"), ("PE", 0, "BUY")],
    "short_straddle": [("CE", 0, "SELL"), ("PE", 0, "SELL")],
    "long_strangle": [("CE", 1, "BUY"), ("PE", -1, "BUY")],
    "short_strangle": [("CE", 1, "SELL"), ("PE", -1, "SELL")],
    "bull_call_spread": [("CE", 0, "BUY"), ("CE", 1, "SELL")],
    "bear_put_spread": [("PE", 0, "BUY"), ("PE", -1, "SELL")],
    "bull_put_spread": [("PE", 0, "SELL"), ("PE", -1, "BUY")],
    "bear_call_spread": [("CE", 0, "SELL"), ("CE", 1, "BUY")],
    "iron_condor": [("PE", -2, "BUY"), ("PE", -1, "SELL"), ("CE", 1, "SELL"), ("CE", 2, "BUY")],
    "iron_butterfly": [("PE", -1, "BUY"), ("PE", 0, "SELL"), ("CE", 0, "SELL"), ("CE", 1, "BUY")],
    "call_butterfly": [("CE", -1, "BUY"), ("CE", 0, "SELL"), ("CE", 0, "SELL"), ("CE", 1, "BUY")],
    "call_ratio_spread": [("CE", 0, "BUY"), ("CE", 1, "SELL"), ("CE", 1, "SELL")],
}


def legs_from_chain(underlying: str, expiry: str | None, spec: list[tuple], width: int = 1, lots: int = 1) -> dict:
    """Build legs relative to ATM: (kind, offset in strikes x width, side)."""
    ch = chain(underlying, expiry)
    if "error" in ch:
        return ch
    strikes = [r["strike"] for r in ch["rows"]]
    atm_i = strikes.index(ch["atm_strike"])
    legs = []
    for kind, off, side in spec:
        i = min(max(atm_i + off * width, 0), len(strikes) - 1)
        row = ch["rows"][i]
        k = kind.lower()
        legs.append({"kind": kind, "strike": row["strike"], "side": side, "lots": lots, "lot_size": ch["lot"] or 1, "expiry": ch["expiry"],
                     "premium": row[f"{k}_ltp"] or 0, "iv": row[f"{k}_iv"] or ch.get("atm_iv") or 15, "key": row[f"{k}_key"],
                     "delta": row[f"{k}_delta"]})
    return {"legs": legs, "spot": ch["spot"], "expiry": ch["expiry"], "lot": ch["lot"]}
