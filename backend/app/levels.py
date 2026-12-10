"""Auto trendlines, support/resistance, supply/demand zones, pivots (Classic, Fibonacci, Camarilla,
Woodie) with CPR, and the Gann Square of 9."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .indicators import atr
from .patterns import zigzag


def _t(df, i):
    return int(df.index[i].value // 10**9)


# ------------------------------------------------------------------ trendlines
def trendlines(df: pd.DataFrame, pct: float = 2.5, max_lines: int = 4) -> list[dict]:
    """Lines through pairs of recent swing highs (falling = resistance) and swing lows (rising =
    support) that price has respected since: no close beyond the line between the anchors."""
    piv = [p for p in zigzag(df, pct) if not p.get("unconfirmed")]
    c = df["close"].values
    n = len(df)
    out = []
    for kind, typ in (("resistance", "H"), ("support", "L")):
        pts = [p for p in piv if p["type"] == typ][-6:]
        cands = []
        for a in range(len(pts)):
            for b in range(a + 1, len(pts)):
                p1, p2 = pts[a], pts[b]
                i1, i2 = p1["i"], p2["i"]
                if i2 - i1 < 3:
                    continue
                slope = (p2["price"] - p1["price"]) / (i2 - i1)
                if kind == "resistance" and slope > 0 and p2["price"] > p1["price"] * 1.0:
                    pass
                line = p1["price"] + slope * (np.arange(i1, n) - i1)
                seg = c[i1:n]
                tol = 0.003 * p1["price"]
                if kind == "resistance":
                    viol = np.sum(seg[: i2 - i1] > line[: i2 - i1] + tol)
                else:
                    viol = np.sum(seg[: i2 - i1] < line[: i2 - i1] - tol)
                if viol > 1:
                    continue
                touches = sum(1 for q in pts if q["i"] >= i1 and abs(q["price"] - (p1["price"] + slope * (q["i"] - i1))) <= tol * 2)
                cur = float(line[-1])
                broken = (c[-1] > cur + tol) if kind == "resistance" else (c[-1] < cur - tol)
                cands.append({"kind": kind, "touches": touches, "recency": i2, "slope_pct": round(slope / p1["price"] * 100, 4),
                              "p1": {"time": p1["time"], "price": round(p1["price"], 2)}, "p2": {"time": p2["time"], "price": round(p2["price"], 2)},
                              "end": {"time": _t(df, n - 1), "price": round(cur, 2)}, "current": round(cur, 2),
                              "status": "broken" if broken else "intact"})
        cands.sort(key=lambda x: (x["touches"], x["recency"]), reverse=True)
        out += cands[: max_lines // 2]
    return out


# ------------------------------------------------------------------ support / resistance
def support_resistance(df: pd.DataFrame, pct: float = 2.0, max_levels: int = 8) -> list[dict]:
    """Cluster swing points within ~0.6 ATR; strength = touches, recency breaks ties."""
    piv = zigzag(df, pct)
    if not piv:
        return []
    a = float(atr(df, 14).iloc[-1]) if len(df) > 15 else float((df["high"] - df["low"]).mean())
    tol = max(a * 0.6, float(df["close"].iloc[-1]) * 0.002)
    clusters: list[dict] = []
    for p in piv:
        for cl in clusters:
            if abs(cl["price"] - p["price"]) <= tol:
                cl["prices"].append(p["price"])
                cl["price"] = float(np.mean(cl["prices"]))
                cl["last_i"] = max(cl["last_i"], p["i"])
                break
        else:
            clusters.append({"price": p["price"], "prices": [p["price"]], "last_i": p["i"]})
    last = float(df["close"].iloc[-1])
    out = []
    for cl in clusters:
        out.append({"price": round(cl["price"], 2), "touches": len(cl["prices"]), "kind": "resistance" if cl["price"] > last else "support",
                    "last_time": _t(df, cl["last_i"]), "distance_pct": round((cl["price"] / last - 1) * 100, 2)})
    out.sort(key=lambda x: (x["touches"], x["last_time"]), reverse=True)
    out = out[:max_levels]
    out.sort(key=lambda x: x["price"], reverse=True)
    return out


# ------------------------------------------------------------------ supply / demand zones
def supply_demand(df: pd.DataFrame, base_max: int = 3, leg_mult: float = 1.5, max_zones: int = 8) -> list[dict]:
    """Base of 1..base_max boring candles (body < 50% of range) followed by an exciting leg-out
    candle whose range is >= leg_mult x ATR. Leg up -> demand zone, leg down -> supply zone.
    Zone = high/low of the base; marked tested/broken by later price."""
    if len(df) < 30:
        return []
    o, h, l, c = df["open"].values, df["high"].values, df["low"].values, df["close"].values
    rng = h - l
    body = np.abs(c - o)
    a = atr(df, 14).values
    boring = body < 0.5 * np.where(rng == 0, np.nan, rng)
    zones = []
    n = len(df)
    i = 15
    while i < n - 1:
        if boring[i]:
            j = i
            while j + 1 < n and boring[j + 1] and j - i + 1 < base_max:
                j += 1
            k = j + 1
            if k < n and not math.isnan(a[k]) and rng[k] >= leg_mult * a[k] and body[k] >= 0.6 * rng[k]:
                top, bot = float(h[i: j + 1].max()), float(l[i: j + 1].min())
                up = c[k] > o[k]
                if up and c[k] > top or (not up) and c[k] < bot:
                    zones.append({"kind": "demand" if up else "supply", "top": round(top, 2), "bottom": round(bot, 2), "start": _t(df, i), "leg_time": _t(df, k), "i": k,
                                  "pattern": ("DBR" if c[max(0, i - 1)] < o[max(0, i - 1)] else "RBR") if up else ("RBD" if c[max(0, i - 1)] > o[max(0, i - 1)] else "DBD")})
            i = j + 1
        else:
            i += 1
    out = []
    for z in zones:
        after_l, after_h, after_c = l[z["i"] + 1:], h[z["i"] + 1:], c[z["i"] + 1:]
        if z["kind"] == "demand":
            broken = bool(len(after_c) and (after_c < z["bottom"]).any())
            tests = int(np.sum((after_l <= z["top"]) & (after_l >= z["bottom"]))) if len(after_l) else 0
        else:
            broken = bool(len(after_c) and (after_c > z["top"]).any())
            tests = int(np.sum((after_h >= z["bottom"]) & (after_h <= z["top"]))) if len(after_h) else 0
        z = {k: v for k, v in z.items() if k != "i"}
        z.update({"status": "broken" if broken else ("fresh" if tests == 0 else f"tested {tests}x"), "end": _t(df, n - 1)})
        out.append(z)
    live = [z for z in out if z["status"] != "broken"]
    return (live[-max_zones:] if live else out[-3:])


# ------------------------------------------------------------------ pivots
def pivots(h: float, l: float, c: float, o: float | None = None, kind: str = "classic") -> dict:
    kind = kind.lower()
    p = (h + l + c) / 3
    r = h - l
    if kind == "fibonacci":
        lv = {"P": p, "R1": p + 0.382 * r, "R2": p + 0.618 * r, "R3": p + r, "S1": p - 0.382 * r, "S2": p - 0.618 * r, "S3": p - r}
    elif kind == "camarilla":
        lv = {"P": p, "R1": c + r * 1.1 / 12, "R2": c + r * 1.1 / 6, "R3": c + r * 1.1 / 4, "R4": c + r * 1.1 / 2,
              "S1": c - r * 1.1 / 12, "S2": c - r * 1.1 / 6, "S3": c - r * 1.1 / 4, "S4": c - r * 1.1 / 2}
    elif kind == "woodie":
        p = (h + l + 2 * c) / 4
        lv = {"P": p, "R1": 2 * p - l, "R2": p + r, "R3": h + 2 * (p - l), "S1": 2 * p - h, "S2": p - r, "S3": l - 2 * (h - p)}
    else:
        lv = {"P": p, "R1": 2 * p - l, "R2": p + r, "R3": h + 2 * (p - l), "R4": h + 3 * (p - l), "S1": 2 * p - h, "S2": p - r, "S3": l - 2 * (h - p), "S4": l - 3 * (h - p)}
    bc = (h + l) / 2
    tc = 2 * ((h + l + c) / 3) - bc
    lv["TC"], lv["BC"] = max(tc, bc), min(tc, bc)
    return {k: round(v, 2) for k, v in lv.items()}


def cpr_info(h, l, c) -> dict:
    lv = pivots(h, l, c)
    width = (lv["TC"] - lv["BC"]) / lv["P"] * 100
    return {"pivot": lv["P"], "tc": lv["TC"], "bc": lv["BC"], "width_pct": round(width, 3),
            "type": "narrow (trending day likely)" if width < 0.25 else ("wide (range day likely)" if width > 0.6 else "normal")}


def pivot_table(daily: pd.DataFrame, period: str = "D", kind: str = "classic") -> dict:
    """Pivots for the next session from the last completed day / week / month."""
    if not len(daily):
        return {}
    d = daily
    if period == "W":
        d = d.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    elif period == "M":
        d = d.resample("ME").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    if len(d) < 2:
        return {}
    last = d.iloc[-2]
    cur = d.iloc[-1]
    return {"based_on": d.index[-2].date().isoformat(), "levels": pivots(float(last["high"]), float(last["low"]), float(last["close"]), kind=kind),
            "cpr": cpr_info(float(last["high"]), float(last["low"]), float(last["close"])), "current_close": round(float(cur["close"]), 2),
            "next_levels": pivots(float(cur["high"]), float(cur["low"]), float(cur["close"]), kind=kind), "next_based_on": d.index[-1].date().isoformat()}


# ------------------------------------------------------------------ Gann square of 9
def gann_sq9(price: float, steps: int = 4) -> dict:
    """Levels at 45-degree increments around the square of 9: (sqrt(p) +/- k*0.125)^2 per 45 deg."""
    rt = math.sqrt(price)
    up, dn = [], []
    for k in range(1, steps * 8 + 1):
        deg = k * 45
        up.append({"degree": deg, "price": round((rt + k * 0.125) ** 2, 2)})
        v = rt - k * 0.125
        if v > 0:
            dn.append({"degree": deg, "price": round(v ** 2, 2)})
    # nearest cardinal/ordinal levels as buy-above / sell-below
    return {"price": price, "resistances": up, "supports": dn,
            "buy_above": up[0]["price"], "targets_up": [x["price"] for x in up[1:5]],
            "sell_below": dn[0]["price"] if dn else None, "targets_down": [x["price"] for x in dn[1:5]]}


def gann_square_grid(center: float, size: int = 9) -> dict:
    """The square-of-9 spiral grid starting at `center` (step 1), for display."""
    grid = [[0.0] * size for _ in range(size)]
    x = y = size // 2
    val = center
    grid[y][x] = val
    step = 1
    dirs = [(1, 0), (0, -1), (-1, 0), (0, 1)]
    d = 0
    n = 1
    while n < size * size:
        for _ in range(2):
            dx, dy = dirs[d % 4]
            for _ in range(step):
                x += dx
                y += dy
                val += 1
                n += 1
                if 0 <= x < size and 0 <= y < size:
                    grid[y][x] = val
                if n >= size * size:
                    break
            d += 1
            if n >= size * size:
                break
        step += 1
    c = size // 2
    cardinal = {(c, i) for i in range(size)} | {(i, c) for i in range(size)}
    diag = {(i, i) for i in range(size)} | {(i, size - 1 - i) for i in range(size)}
    cells = [[{"v": grid[r][q], "cross": (r, q) in cardinal, "diag": (r, q) in diag} for q in range(size)] for r in range(size)]
    return {"grid": cells}
