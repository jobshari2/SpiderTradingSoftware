"""Strategy backtester: rule-based entries/exits from the query engine, next-bar-open fills,
stop-loss / target / trailing stop / max-bars / intraday square-off, costs and slippage."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import history, instruments as ins, query
from .util import pmap, r2

INTRADAY = set(history.TF_MINUTES)


def _load(symbol: str, tf: str, start: date, end: date) -> tuple[pd.DataFrame, query.Ctx]:
    tf = query.norm_tf(tf)
    warm = 400
    if tf in ("D", "W", "M"):
        yrs = (date.today() - start).days / 365 + 1.5
        d = history.daily(symbol, years=min(yrs, 25), live=False)
        frames = {"D": d}
        if tf == "W":
            frames["W"] = d.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum", "oi": "last"}).dropna(subset=["close"])
        if tf == "M":
            frames["M"] = d.resample("ME").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum", "oi": "last"}).dropna(subset=["close"])
        ctx = query.Ctx(symbol, frames=frames, lookback=10**7)
        base = frames[tf]
    else:
        wstart = start - timedelta(days=10)
        m = history.minutes(symbol, wstart, end, include_today=False)
        d = history.daily(symbol, years=(date.today() - start).days / 365 + 1.5, live=False)
        ctx = query.Ctx(symbol, frames={"D": d}, lookback=10**7, minutes_df=m)
        base = ctx.df(tf)
    return base, ctx


def run_symbol(symbol: str, p: dict) -> dict:
    tf = query.norm_tf(p.get("tf", "D"))
    start = date.fromisoformat(p.get("start") or (date.today() - timedelta(days=365)).isoformat())
    end = date.fromisoformat(p.get("end") or date.today().isoformat())
    base, ctx = _load(symbol, tf, start, end)
    if len(base) < 30:
        return {"symbol": symbol, "trades": [], "error": "not enough data"}
    entry = query.eval_rules(ctx, p["entry"], tf)
    exit_sig = query.eval_rules(ctx, p["exit"], tf) if (p.get("exit") and p["exit"].get("conditions")) else pd.Series(False, index=base.index)
    mask = (base.index.date >= start) & (base.index.date <= end)
    idx = np.where(mask)[0]
    if not len(idx):
        return {"symbol": symbol, "trades": []}
    o, h, l, c = base["open"].values, base["high"].values, base["low"].values, base["close"].values
    times = base.index
    ent, ex = entry.values, exit_sig.values
    long = p.get("side", "LONG").upper() in ("LONG", "BUY")
    sl = float(p.get("sl_pct") or 0) / 100
    tg = float(p.get("target_pct") or 0) / 100
    tr = float(p.get("trail_pct") or 0) / 100
    max_bars = int(p.get("max_bars") or 0)
    intraday = tf in INTRADAY and p.get("intraday", True)
    exit_hm = int(str(p.get("exit_time", "15:15")).replace(":", "")) if intraday else None
    e_start = int(str(p.get("entry_start", "09:15")).replace(":", "")) if intraday else None
    e_end = int(str(p.get("entry_end", "15:00")).replace(":", "")) if intraday else None
    slip = float(p.get("slippage_bps", 2)) / 1e4
    cost = float(p.get("cost_bps", 3)) / 1e4
    capital = float(p.get("capital", 100000))
    hm = (times.hour * 100 + times.minute).values if intraday else None
    days = times.normalize().values if intraday else None
    trades = []
    pos = None
    first, last = idx[0], idx[-1]
    for i in range(first, last + 1):
        if pos is not None:
            reason, px = None, None
            if i >= pos["i"]:
                if long:
                    if pos["sl"] and l[i] <= pos["sl"]:
                        reason, px = ("SL" if not pos["trailed"] else "TRAIL"), min(o[i], pos["sl"])
                    elif pos["tg"] and h[i] >= pos["tg"]:
                        reason, px = "TARGET", max(o[i], pos["tg"])
                else:
                    if pos["sl"] and h[i] >= pos["sl"]:
                        reason, px = ("SL" if not pos["trailed"] else "TRAIL"), max(o[i], pos["sl"])
                    elif pos["tg"] and l[i] <= pos["tg"]:
                        reason, px = "TARGET", min(o[i], pos["tg"])
            if reason is None:
                end_of_day = intraday and (i + 1 > last or days[i + 1] != days[i])
                if intraday and (hm[i] >= exit_hm or end_of_day):
                    reason, px = "TIME", c[i]
                elif max_bars and i - pos["i"] + 1 >= max_bars:
                    reason, px = "MAX BARS", c[i]
                elif ex[i] and i + 1 <= last:
                    reason, px = "EXIT RULE", o[i + 1]
                    i_exit = i + 1
                elif i == last:
                    reason, px = "END", c[i]
            if reason:
                px = px * (1 - slip) if long else px * (1 + slip)
                qty = pos["qty"]
                gross = (px - pos["price"]) * qty if long else (pos["price"] - px) * qty
                fees = (pos["price"] + px) * qty * cost
                xi = i + 1 if reason == "EXIT RULE" else i
                trades.append({"symbol": symbol, "side": "LONG" if long else "SHORT", "entry_time": times[pos["i"]].isoformat(), "entry": r2(pos["price"]),
                               "exit_time": times[min(xi, len(times) - 1)].isoformat(), "exit": r2(px), "qty": qty, "pnl": r2(gross - fees),
                               "pnl_pct": r2((gross - fees) / (pos["price"] * qty) * 100), "bars": xi - pos["i"] + 1, "reason": reason})
                pos = None
                if reason == "EXIT RULE":
                    continue
            elif tr:
                if long:
                    pos["hw"] = max(pos["hw"], c[i])
                    t = pos["hw"] * (1 - tr)
                    if t > (pos["sl"] or 0):
                        pos["sl"], pos["trailed"] = t, True
                else:
                    pos["hw"] = min(pos["hw"], c[i])
                    t = pos["hw"] * (1 + tr)
                    if not pos["sl"] or t < pos["sl"]:
                        pos["sl"], pos["trailed"] = t, True
        if pos is None and ent[i] and i + 1 <= last:
            if intraday:
                if not (e_start <= hm[i] <= e_end) or days[i + 1] != days[i]:
                    continue
            price = o[i + 1] * (1 + slip) if long else o[i + 1] * (1 - slip)
            qty = max(1, int(capital // price)) if price > 0 else 0
            if qty <= 0:
                continue
            pos = {"i": i + 1, "price": price, "qty": qty, "hw": price, "trailed": False,
                   "sl": (price * (1 - sl) if long else price * (1 + sl)) if sl else None,
                   "tg": (price * (1 + tg) if long else price * (1 - tg)) if tg else None}
    return {"symbol": symbol, "trades": trades, "bars": int(len(idx))}


def metrics(trades: list[dict], capital: float, start: date, end: date) -> dict:
    if not trades:
        return {"trades": 0}
    pnl = np.array([t["pnl"] for t in trades], dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    df = pd.DataFrame(trades)
    df["exit_dt"] = pd.to_datetime(df["exit_time"])
    df = df.sort_values("exit_dt")
    # `capital` is per trade; trades on many symbols overlap, so the account needs capital x peak concurrent positions.
    ev = sorted([(pd.Timestamp(t["entry_time"]), 1) for t in trades] + [(pd.Timestamp(t["exit_time"]), -1) for t in trades], key=lambda x: (x[0], x[1]))
    run = max_open = 0
    for _, d in ev:
        run += d
        max_open = max(max_open, run)
    account = capital * max(1, max_open)
    eq = account + df["pnl"].cumsum()
    peak = eq.cummax()
    dd = (eq - peak)
    max_dd = float(dd.min())
    max_dd_pct = float((dd / peak).min() * 100)
    daily = df.groupby(df["exit_dt"].dt.normalize())["pnl"].sum()
    yrs = max((end - start).days / 365.25, 1 / 365)
    final = account + pnl.sum()
    cagr = ((final / account) ** (1 / yrs) - 1) * 100 if final > 0 else -100.0
    sharpe = float(daily.mean() / daily.std() * math.sqrt(252)) if len(daily) > 2 and daily.std() > 0 else None
    # streaks
    streak = mx_w = mx_l = 0
    for x in df["pnl"].values:
        streak = (streak + 1 if streak >= 0 else 1) if x > 0 else (streak - 1 if streak <= 0 else -1)
        mx_w, mx_l = max(mx_w, streak), min(mx_l, streak)
    return {
        "trades": int(len(pnl)), "wins": int(len(wins)), "losses": int(len(losses)), "win_rate": r2(len(wins) / len(pnl) * 100),
        "net_pnl": r2(pnl.sum()), "gross_profit": r2(wins.sum()), "gross_loss": r2(losses.sum()),
        "profit_factor": r2(wins.sum() / abs(losses.sum())) if losses.sum() else None, "avg_win": r2(wins.mean()) if len(wins) else 0,
        "avg_loss": r2(losses.mean()) if len(losses) else 0, "expectancy": r2(pnl.mean()), "avg_pnl_pct": r2(np.mean([t["pnl_pct"] for t in trades])),
        "max_drawdown": r2(max_dd), "max_drawdown_pct": r2(max_dd_pct), "return_pct": r2(pnl.sum() / account * 100), "account": r2(account), "max_open": int(max_open), "cagr": r2(cagr), "sharpe": r2(sharpe) if sharpe is not None else None,
        "avg_bars": r2(np.mean([t["bars"] for t in trades]), 1), "max_win_streak": int(mx_w), "max_loss_streak": int(-mx_l),
        "best": r2(pnl.max()), "worst": r2(pnl.min()),
        "equity": [{"time": int(pd.Timestamp(t).value // 10**9), "value": r2(v)} for t, v in zip(df["exit_dt"], eq)],
        "drawdown": [{"time": int(pd.Timestamp(t).value // 10**9), "value": r2(v)} for t, v in zip(df["exit_dt"], dd)],
        "by_reason": df.groupby("reason")["pnl"].agg(["count", "sum"]).round(2).reset_index().to_dict("records"),
        "monthly": [{"month": str(k), "pnl": r2(v)} for k, v in df.groupby(df["exit_dt"].dt.to_period("M"))["pnl"].sum().items()],
    }


def run(p: dict) -> dict:
    syms = p.get("symbols") or []
    if p.get("group"):
        syms = ins.group_symbols(p["group"])
    syms = [s.upper() for s in syms][: int(p.get("max_symbols", 100))]
    if not syms:
        return {"error": "Choose symbols or a group"}
    if not p.get("entry") or not p["entry"].get("conditions"):
        return {"error": "Add at least one entry condition"}
    tf = query.norm_tf(p.get("tf", "D"))
    start = date.fromisoformat(p.get("start") or (date.today() - timedelta(days=365)).isoformat())
    end = date.fromisoformat(p.get("end") or date.today().isoformat())
    if tf in INTRADAY and (end - start).days > 400:
        return {"error": "Intraday backtests are limited to ~13 months of 1-minute data per run"}
    results = pmap(lambda s: run_symbol(s, p), syms)
    trades, per_sym, errors = [], [], []
    for s, r in results:
        if r.get("error"):
            errors.append(f"{s}: {r['error']}")
        t = r.get("trades", [])
        trades += t
        if t:
            pnl = [x["pnl"] for x in t]
            per_sym.append({"symbol": s, "trades": len(t), "win_rate": r2(sum(1 for x in pnl if x > 0) / len(t) * 100), "net_pnl": r2(sum(pnl)),
                            "avg_pnl_pct": r2(np.mean([x["pnl_pct"] for x in t]))})
    per_sym.sort(key=lambda r: -r["net_pnl"])
    capital = float(p.get("capital", 100000))
    m = metrics(trades, capital, start, end)
    trades.sort(key=lambda t: t["entry_time"])
    return {"summary": m, "per_symbol": per_sym, "trades": trades[-2000:], "symbols": len(syms), "errors": errors[:20],
            "entry": query.describe(p["entry"]), "exit": query.describe(p["exit"]) if p.get("exit") else None}
