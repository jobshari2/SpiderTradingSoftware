"""Candlestick patterns, zig-zag swings, classical chart patterns and harmonic (XABCD) patterns."""
from __future__ import annotations

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ candlesticks
CANDLE_PATTERNS = {
    "DOJI": "neutral", "HAMMER": "bull", "HANGING_MAN": "bear", "INVERTED_HAMMER": "bull", "SHOOTING_STAR": "bear",
    "BULL_MARUBOZU": "bull", "BEAR_MARUBOZU": "bear", "SPINNING_TOP": "neutral",
    "BULL_ENGULFING": "bull", "BEAR_ENGULFING": "bear", "BULL_HARAMI": "bull", "BEAR_HARAMI": "bear",
    "PIERCING_LINE": "bull", "DARK_CLOUD_COVER": "bear", "TWEEZER_BOTTOM": "bull", "TWEEZER_TOP": "bear",
    "MORNING_STAR": "bull", "EVENING_STAR": "bear", "THREE_WHITE_SOLDIERS": "bull", "THREE_BLACK_CROWS": "bear",
    "BORING_CANDLE": "neutral", "EXCITING_CANDLE": "neutral",
}


def candle_patterns(df: pd.DataFrame) -> dict[str, pd.Series]:
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    up = h - pd.concat([o, c], axis=1).max(axis=1)
    lo = pd.concat([o, c], axis=1).min(axis=1) - l
    green, red = c > o, c < o
    trend = c.shift(1) - c.shift(6)
    downtrend, uptrend = trend < 0, trend > 0
    avg_body = body.rolling(10, min_periods=3).mean()
    po, pc, ph, pl, pb = o.shift(1), c.shift(1), h.shift(1), l.shift(1), body.shift(1)
    pgreen, pred = (pc > po), (pc < po)
    small_upper = up <= 0.25 * rng
    small_lower = lo <= 0.25 * rng
    hammer_shape = (lo >= 2 * body) & small_upper & (body > 0.02 * rng)
    inv_shape = (up >= 2 * body) & small_lower & (body > 0.02 * rng)
    p = {
        "DOJI": body <= 0.1 * rng,
        "HAMMER": downtrend & hammer_shape,
        "HANGING_MAN": uptrend & hammer_shape,
        "INVERTED_HAMMER": downtrend & inv_shape,
        "SHOOTING_STAR": uptrend & inv_shape,
        "BULL_MARUBOZU": green & (body >= 0.9 * rng) & (body > avg_body),
        "BEAR_MARUBOZU": red & (body >= 0.9 * rng) & (body > avg_body),
        "SPINNING_TOP": (body < 0.3 * rng) & (up > body) & (lo > body) & (body > 0.1 * rng),
        "BULL_ENGULFING": downtrend & pred & green & (o <= pc) & (c >= po) & (body > pb),
        "BEAR_ENGULFING": uptrend & pgreen & red & (o >= pc) & (c <= po) & (body > pb),
        "BULL_HARAMI": downtrend & pred & green & (pb > avg_body) & (o > pc) & (c < po) & (body < 0.6 * pb),
        "BEAR_HARAMI": uptrend & pgreen & red & (pb > avg_body) & (o < pc) & (c > po) & (body < 0.6 * pb),
        "PIERCING_LINE": downtrend & pred & green & (o < pl) & (c > (po + pc) / 2) & (c < po),
        "DARK_CLOUD_COVER": uptrend & pgreen & red & (o > ph) & (c < (po + pc) / 2) & (c > po),
        "TWEEZER_BOTTOM": downtrend & pred & green & ((l - pl).abs() <= 0.001 * c),
        "TWEEZER_TOP": uptrend & pgreen & red & ((h - ph).abs() <= 0.001 * c),
        "MORNING_STAR": (c.shift(2) < o.shift(2)) & (body.shift(2) > avg_body) & (body.shift(1) < 0.5 * body.shift(2)) & green & (c > (o.shift(2) + c.shift(2)) / 2) & downtrend.shift(1, fill_value=False),
        "EVENING_STAR": (c.shift(2) > o.shift(2)) & (body.shift(2) > avg_body) & (body.shift(1) < 0.5 * body.shift(2)) & red & (c < (o.shift(2) + c.shift(2)) / 2) & uptrend.shift(1, fill_value=False),
        "THREE_WHITE_SOLDIERS": green & green.shift(1, fill_value=False) & green.shift(2, fill_value=False) & (c > pc) & (pc > c.shift(2)) & (o > po) & (o < pc) & (up < 0.3 * body) & (body > 0.5 * avg_body),
        "THREE_BLACK_CROWS": red & red.shift(1, fill_value=False) & red.shift(2, fill_value=False) & (c < pc) & (pc < c.shift(2)) & (o < po) & (o > pc) & (lo < 0.3 * body) & (body > 0.5 * avg_body),
        "BORING_CANDLE": body < 0.5 * rng,
        "EXCITING_CANDLE": body >= 0.7 * rng,
    }
    return {k: v.fillna(False).astype(bool) for k, v in p.items()}


def scan_candles(df: pd.DataFrame, wanted: list[str] | None, within: int = 1) -> list[dict]:
    if len(df) < 8:
        return []
    pats = candle_patterns(df)
    out = []
    for name, s in pats.items():
        if wanted and name not in wanted:
            continue
        if name in ("BORING_CANDLE", "EXCITING_CANDLE") and not wanted:
            continue
        idx = np.where(s.values[-within:])[0]
        if len(idx):
            i = len(df) - within + idx[-1]
            out.append({"pattern": name, "bias": CANDLE_PATTERNS[name], "time": df.index[i].isoformat(), "bars_ago": len(df) - 1 - i, "close": round(float(df["close"].iloc[i]), 2)})
    return out


def candle_markers(df: pd.DataFrame, wanted: list[str] | None = None, max_n: int = 200) -> list[dict]:
    pats = candle_patterns(df)
    t = (df.index.astype("int64") // 10**9).astype(int)
    out = []
    for name, s in pats.items():
        if name in ("BORING_CANDLE", "EXCITING_CANDLE", "SPINNING_TOP", "DOJI") and not (wanted and name in wanted):
            continue
        if wanted and name not in wanted:
            continue
        for i in np.where(s.values)[0]:
            out.append({"time": int(t[i]), "pattern": name, "bias": CANDLE_PATTERNS[name]})
    out.sort(key=lambda m: m["time"])
    return out[-max_n:]


# ------------------------------------------------------------------ zig-zag
def zigzag(df: pd.DataFrame, pct: float = 3.0, use_atr: bool = False, atr_mult: float = 2.0) -> list[dict]:
    """Swing points: a reversal of at least pct % (or atr_mult × ATR) from the running extreme.
    The last point is the running extreme (unconfirmed)."""
    h, l = df["high"].values, df["low"].values
    n = len(h)
    if n < 3:
        return []
    if use_atr:
        from .indicators import atr

        a = atr(df, 14).bfill().values
    piv = []
    trend = 0
    ext_i, ext_p = 0, h[0]
    low_i, low_p = 0, l[0]
    for i in range(1, n):
        thr = (atr_mult * a[i]) if use_atr else None
        if trend >= 0:
            if h[i] > ext_p:
                ext_i, ext_p = i, h[i]
            drop = (ext_p - l[i]) if use_atr else (ext_p - l[i]) / ext_p * 100
            if trend == 0 and l[i] < low_p:
                low_i, low_p = i, l[i]
            if drop >= (thr if use_atr else pct):
                if trend == 0 and low_i < ext_i:
                    piv.append({"i": low_i, "price": float(low_p), "type": "L"})
                piv.append({"i": ext_i, "price": float(ext_p), "type": "H"})
                trend = -1
                ext_i, ext_p = i, l[i]
        else:
            if l[i] < ext_p:
                ext_i, ext_p = i, l[i]
            rise = (h[i] - ext_p) if use_atr else (h[i] - ext_p) / ext_p * 100
            if rise >= (thr if use_atr else pct):
                piv.append({"i": ext_i, "price": float(ext_p), "type": "L"})
                trend = 1
                ext_i, ext_p = i, h[i]
    if trend != 0:
        piv.append({"i": ext_i, "price": float(ext_p), "type": "H" if trend == 1 else "L", "unconfirmed": True})
    for p in piv:
        p["time"] = int(df.index[p["i"]].value // 10**9)
    return piv


# ------------------------------------------------------------------ chart patterns
def _near(a, b, tol):
    return abs(a - b) / max(abs(b), 1e-9) <= tol


def chart_patterns(df: pd.DataFrame, pct: float = 3.0, tol: float = 0.02) -> list[dict]:
    piv = zigzag(df, pct)
    out = []
    if len(piv) < 4:
        return out
    last_close = float(df["close"].iloc[-1])
    P = piv[-7:]

    def pts(seq):
        return [{"time": p["time"], "price": round(p["price"], 2)} for p in seq]

    # double top / bottom on the last 3 confirmed-or-running pivots
    a, b, c = piv[-3], piv[-2], piv[-1]
    if a["type"] == "H" and b["type"] == "L" and c["type"] == "H" and _near(a["price"], c["price"], tol) and (a["price"] - b["price"]) / a["price"] > pct / 100:
        status = "confirmed" if last_close < b["price"] else "forming"
        out.append({"pattern": "DOUBLE_TOP", "bias": "bear", "status": status, "points": pts([a, b, c]), "level": round(b["price"], 2), "target": round(b["price"] - (max(a["price"], c["price"]) - b["price"]), 2)})
    if a["type"] == "L" and b["type"] == "H" and c["type"] == "L" and _near(a["price"], c["price"], tol) and (b["price"] - a["price"]) / a["price"] > pct / 100:
        status = "confirmed" if last_close > b["price"] else "forming"
        out.append({"pattern": "DOUBLE_BOTTOM", "bias": "bull", "status": status, "points": pts([a, b, c]), "level": round(b["price"], 2), "target": round(b["price"] + (b["price"] - min(a["price"], c["price"])), 2)})
    # head & shoulders
    if len(piv) >= 5:
        s1, n1, hd, n2, s2 = piv[-5:]
        if [x["type"] for x in (s1, n1, hd, n2, s2)] == ["H", "L", "H", "L", "H"] and hd["price"] > s1["price"] and hd["price"] > s2["price"] and _near(s1["price"], s2["price"], tol * 2):
            neck = (n1["price"] + n2["price"]) / 2
            out.append({"pattern": "HEAD_AND_SHOULDERS", "bias": "bear", "status": "confirmed" if last_close < neck else "forming", "points": pts([s1, n1, hd, n2, s2]), "level": round(neck, 2), "target": round(neck - (hd["price"] - neck), 2)})
        if [x["type"] for x in (s1, n1, hd, n2, s2)] == ["L", "H", "L", "H", "L"] and hd["price"] < s1["price"] and hd["price"] < s2["price"] and _near(s1["price"], s2["price"], tol * 2):
            neck = (n1["price"] + n2["price"]) / 2
            out.append({"pattern": "INV_HEAD_AND_SHOULDERS", "bias": "bull", "status": "confirmed" if last_close > neck else "forming", "points": pts([s1, n1, hd, n2, s2]), "level": round(neck, 2), "target": round(neck + (neck - hd["price"]), 2)})
    # triangles / rectangles from the last two highs and lows
    highs = [p for p in P if p["type"] == "H"][-2:]
    lows = [p for p in P if p["type"] == "L"][-2:]
    if len(highs) == 2 and len(lows) == 2:
        dh = (highs[1]["price"] - highs[0]["price"]) / highs[0]["price"]
        dl = (lows[1]["price"] - lows[0]["price"]) / lows[0]["price"]
        flat = tol * 0.75
        name = None
        if dh < -flat and dl > flat:
            name, bias = "SYMMETRIC_TRIANGLE", "neutral"
        elif abs(dh) <= flat and dl > flat:
            name, bias = "ASCENDING_TRIANGLE", "bull"
        elif dh < -flat and abs(dl) <= flat:
            name, bias = "DESCENDING_TRIANGLE", "bear"
        elif abs(dh) <= flat and abs(dl) <= flat:
            name, bias = "RECTANGLE", "neutral"
        if name:
            seq = sorted(highs + lows, key=lambda p: p["i"])
            top, bot = max(highs[1]["price"], highs[0]["price"] if name == "RECTANGLE" else highs[1]["price"]), min(lows[1]["price"], lows[0]["price"] if name == "RECTANGLE" else lows[1]["price"])
            status = "breakout up" if last_close > top else ("breakdown" if last_close < bot else "forming")
            out.append({"pattern": name, "bias": "bull" if status == "breakout up" else ("bear" if status == "breakdown" else bias), "status": status, "points": pts(seq), "level": round(top if status != "breakdown" else bot, 2),
                        "upper": [{"time": highs[0]["time"], "price": round(highs[0]["price"], 2)}, {"time": highs[1]["time"], "price": round(highs[1]["price"], 2)}],
                        "lower": [{"time": lows[0]["time"], "price": round(lows[0]["price"], 2)}, {"time": lows[1]["time"], "price": round(lows[1]["price"], 2)}]})
    return out


# ------------------------------------------------------------------ harmonics
HARMONICS = {
    # name: (AB/XA range, BC/AB range, CD/BC range, AD/XA range)
    "GARTLEY": ((0.55, 0.68), (0.382, 0.886), (1.13, 1.618), (0.74, 0.83)),
    "BAT": ((0.382, 0.5), (0.382, 0.886), (1.618, 2.618), (0.85, 0.93)),
    "BUTTERFLY": ((0.74, 0.83), (0.382, 0.886), (1.618, 2.24), (1.20, 1.65)),
    "CRAB": ((0.382, 0.618), (0.382, 0.886), (2.24, 3.618), (1.55, 1.70)),
    "CYPHER": ((0.382, 0.618), (1.13, 1.414), (0.0, 99.0), (0.74, 0.83)),
}


def _in(x, r, slack=0.04):
    return r[0] - slack <= x <= r[1] + slack


def harmonic_patterns(df: pd.DataFrame, pct: float = 3.0) -> list[dict]:
    piv = zigzag(df, pct)
    out = []
    if len(piv) < 4:
        return out
    last_close = float(df["close"].iloc[-1])
    # AB=CD on the last four points
    A, B, C, D = piv[-4:]
    ab, bc, cd = abs(B["price"] - A["price"]), abs(C["price"] - B["price"]), abs(D["price"] - C["price"])
    if ab and bc and 0.382 - 0.03 <= bc / ab <= 0.886 + 0.03 and 0.9 <= cd / ab <= 1.1 and 1.13 - 0.05 <= cd / bc <= 2.618 + 0.05:
        bull = D["type"] == "L"
        out.append(_harm("AB=CD", bull, [A, B, C, D], D, last_close, {"BC/AB": bc / ab, "CD/AB": cd / ab}))
    if len(piv) >= 5:
        X, A, B, C, D = piv[-5:]
        xa = abs(A["price"] - X["price"])
        ab, bc, cd = abs(B["price"] - A["price"]), abs(C["price"] - B["price"]), abs(D["price"] - C["price"])
        ad = abs(D["price"] - A["price"])
        if xa and ab and bc:
            r = {"AB/XA": ab / xa, "BC/AB": bc / ab, "CD/BC": cd / bc, "AD/XA": ad / xa}
            for name, (rab, rbc, rcd, rad) in HARMONICS.items():
                if _in(r["AB/XA"], rab) and _in(r["BC/AB"], rbc) and _in(r["CD/BC"], rcd) and _in(r["AD/XA"], rad, 0.05):
                    out.append(_harm(name, D["type"] == "L", [X, A, B, C, D], D, last_close, r))
    return out


def _harm(name, bull, seq, D, last_close, ratios):
    d = D["price"]
    return {
        "pattern": name, "bias": "bull" if bull else "bear",
        "status": ("reversing" if (bull and last_close > d * 1.003) or ((not bull) and last_close < d * 0.997) else "in PRZ") + (" (D unconfirmed)" if D.get("unconfirmed") else ""),
        "points": [{"time": p["time"], "price": round(p["price"], 2)} for p in seq],
        "level": round(d, 2), "ratios": {k: round(v, 3) for k, v in ratios.items()},
        "stop": round(d * (0.98 if bull else 1.02), 2),
        "target": round(d + (seq[-2]["price"] - d) * 0.618, 2),
    }
