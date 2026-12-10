"""Opening-range breakout scanner and the Numerical Analysis (decimal turning point) study."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import history, instruments as ins
from .live import engine
from .util import pmap, r2


def session_minutes(symbol: str) -> pd.DataFrame:
    """1-minute bars of the most recent session that has data (today when trading has started)."""
    today = history.now_ist().date()
    df = history.today_minutes(symbol)
    if len(df):
        df = df[df.index.date == df.index[-1].date()]
        if df.index[-1].date() == today:
            return history._append_live_minute(symbol, df)
    m = history.minutes(symbol, history.sessions_back(6), include_today=False)
    if not len(m):
        return m
    last = m.index[-1].date()
    return m[m.index.date == last]


# ------------------------------------------------------------------ opening range
def orb_one(symbol: str, minutes: int = 15, buffer_pct: float = 0.1, vol_mult: float = 0.0) -> dict | None:
    df = session_minutes(symbol)
    if len(df) < minutes + 1:
        return None
    day = df.index[0].normalize()
    since = (df.index - day).total_seconds() / 60 - 555
    rng = df[since < minutes]
    after = df[since >= minutes]
    if not len(rng):
        return None
    orh, orl = float(rng["high"].max()), float(rng["low"].min())
    up_lvl, dn_lvl = orh * (1 + buffer_pct / 100), orl * (1 - buffer_pct / 100)
    avg_vol = float(rng["volume"].mean()) if rng["volume"].sum() else 0
    status, bo_time, bo_side = "inside range", None, None
    c = after["close"].values
    v = after["volume"].values
    for i in range(len(after)):
        ok_vol = (not vol_mult) or (avg_vol and v[i] >= vol_mult * avg_vol)
        if c[i] > up_lvl and ok_vol:
            bo_time, bo_side = after.index[i], "up"
            break
        if c[i] < dn_lvl and ok_vol:
            bo_time, bo_side = after.index[i], "down"
            break
    q = engine.quote(symbol)
    ltp = float(q["ltp"]) if q and q.get("ltp") and history.market_open() else float(df["close"].iloc[-1])
    if bo_side == "up":
        later = after[after.index > bo_time]
        retest = len(later) and float(later["low"].min()) <= orh * 1.001
        status = "broke up" if ltp > orh else "failed breakout"
        if status == "broke up" and retest:
            status = "retested & holding"
    elif bo_side == "down":
        later = after[after.index > bo_time]
        retest = len(later) and float(later["high"].max()) >= orl * 0.999
        status = "broke down" if ltp < orl else "failed breakdown"
        if status == "broke down" and retest:
            status = "retested & holding (short)"
    prev = q.get("prev_close") if q else None
    level = orh if bo_side == "up" else (orl if bo_side == "down" else None)
    return {
        "symbol": symbol, "ltp": r2(ltp), "chg_pct": r2((ltp / prev - 1) * 100) if prev else None,
        "or_high": r2(orh), "or_low": r2(orl), "or_range_pct": r2((orh - orl) / orl * 100),
        "status": status, "side": bo_side, "breakout_time": bo_time.strftime("%H:%M") if bo_time is not None else None,
        "dist_pct": r2((ltp / level - 1) * 100) if level else r2(min(abs(ltp / orh - 1), abs(ltp / orl - 1)) * 100),
        "volume": float(df["volume"].sum()), "session": str(day.date()),
    }


def orb_scan(symbols: list[str], minutes: int = 15, buffer_pct: float = 0.1, vol_mult: float = 0.0) -> list[dict]:
    rows = [r for _, r in pmap(lambda s: orb_one(s, minutes, buffer_pct, vol_mult), symbols) if r]
    order = {"broke up": 0, "retested & holding": 1, "broke down": 2, "retested & holding (short)": 3, "failed breakout": 4, "failed breakdown": 5, "inside range": 6}
    rows.sort(key=lambda r: (order.get(r["status"], 9), -(abs(r["dist_pct"] or 0))))
    return rows


# ------------------------------------------------------------------ numerical analysis
def numerical_signals(df: pd.DataFrame, n: int = 2, high_endings=(0.90, 0.95), low_endings=(0.05, 0.10), tol: float = 0.0, confirm: bool = True) -> list[dict]:
    """Swing highs whose price ends in .90/.95 (bearish) and swing lows ending in .05/.10 (bullish)."""
    if len(df) < 2 * n + 2:
        return []
    h, l, c = df["high"].values, df["low"].values, df["close"].values
    out = []
    t = (df.index.astype("int64") // 10**9).astype(int)

    def frac(x):
        return round(x - np.floor(x + 1e-9), 2)

    for i in range(n, len(df) - n):
        win_h = h[i - n: i + n + 1]
        win_l = l[i - n: i + n + 1]
        if h[i] == win_h.max() and np.argmax(win_h) == n:
            f = frac(h[i])
            if any(abs(f - e) <= tol + 1e-6 for e in high_endings):
                if not confirm or c[i + 1] < c[i]:
                    out.append({"i": i, "time": int(t[i]), "bias": "bear", "level": r2(h[i]), "ending": f"{f:.2f}", "kind": "swing high"})
        if l[i] == win_l.min() and np.argmin(win_l) == n:
            f = frac(l[i])
            if any(abs(f - e) <= tol + 1e-6 for e in low_endings):
                if not confirm or c[i + 1] > c[i]:
                    out.append({"i": i, "time": int(t[i]), "bias": "bull", "level": r2(l[i]), "ending": f"{f:.2f}", "kind": "swing low"})
    return out


def numerical_scan(symbols: list[str], tf: str = "5m", within: int = 6, n: int = 2, tol: float = 0.0) -> list[dict]:
    def one(sym):
        df = history.bars(sym, tf, 300)
        sig = numerical_signals(df, n=n, tol=tol)
        if not sig:
            return None
        s = sig[-1]
        bars_ago = len(df) - 1 - s["i"]
        if bars_ago > within + n:
            return None
        last = float(df["close"].iloc[-1])
        return {"symbol": sym, "tf": tf, "bias": s["bias"], "kind": s["kind"], "level": s["level"], "ending": s["ending"],
                "time": pd.Timestamp(df.index[s["i"]]).strftime("%d-%b %H:%M"), "bars_ago": bars_ago, "ltp": r2(last),
                "move_pct": r2((last / s["level"] - 1) * 100)}

    rows = [r for _, r in pmap(one, symbols) if r]
    rows.sort(key=lambda r: r["bars_ago"])
    return rows
