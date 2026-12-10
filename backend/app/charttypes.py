"""Price-based chart types: Heikin-Ashi, Renko, Kagi, Point & Figure, Three-line break and Darvas boxes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import atr, heikin_ashi


def _t(ts) -> int:
    return int(pd.Timestamp(ts).value // 10**9)


def _box(df: pd.DataFrame, box: float | None, box_pct: float | None) -> float:
    if box and box > 0:
        return float(box)
    last = float(df["close"].iloc[-1])
    if box_pct and box_pct > 0:
        return round(last * box_pct / 100, 2) or 0.05
    a = float(atr(df, 14).iloc[-1]) if len(df) > 15 else last * 0.01
    return round(max(a, last * 0.001), 2)


def renko(df: pd.DataFrame, box: float | None = None, box_pct: float | None = None) -> dict:
    """Close-based renko. Returns bricks as candles (open/close, high=max, low=min) with sequential
    synthetic times so the chart spaces them evenly, plus the real time each brick formed."""
    b = _box(df, box, box_pct)
    closes = df["close"].values
    times = df.index
    bricks = []
    base = round(closes[0] / b) * b
    direction = 0
    for i, c in enumerate(closes):
        while True:
            if direction >= 0 and c >= base + b:
                bricks.append((base, base + b, times[i]))
                base += b
                direction = 1
            elif direction <= 0 and c <= base - b:
                bricks.append((base, base - b, times[i]))
                base -= b
                direction = -1
            elif direction == 1 and c <= base - 2 * b:
                base -= b  # reversal needs two boxes
                bricks.append((base, base - b, times[i]))
                base -= b
                direction = -1
            elif direction == -1 and c >= base + 2 * b:
                base += b
                bricks.append((base, base + b, times[i]))
                base += b
                direction = 1
            else:
                break
    return {"box": b, "bars": _seq([(o, max(o, c), min(o, c), c, t) for o, c, t in bricks])}


def _seq(rows):
    """Assign increasing day-spaced synthetic times; keep the real time for the tooltip."""
    out = []
    t0 = 946684800  # 2000-01-01
    for k, (o, h, l, c, t) in enumerate(rows):
        out.append({"time": t0 + k * 86400, "open": round(float(o), 2), "high": round(float(h), 2), "low": round(float(l), 2), "close": round(float(c), 2), "real_time": _t(t)})
    return out


def line_break(df: pd.DataFrame, lines: int = 3) -> dict:
    closes, times = df["close"].values, df.index
    rows = []
    for i in range(1, len(closes)):
        c = closes[i]
        if not rows:
            p = closes[0]
            if c != p:
                rows.append((p, c, times[i]))
            continue
        last_o, last_c, _ = rows[-1]
        up = last_c > last_o
        recent = rows[-lines:]
        hi = max(max(o, cc) for o, cc, _ in recent)
        lo = min(min(o, cc) for o, cc, _ in recent)
        if up:
            if c > last_c:
                rows.append((last_c, c, times[i]))
            elif c < lo:
                rows.append((last_o, c, times[i]))
        else:
            if c < last_c:
                rows.append((last_c, c, times[i]))
            elif c > hi:
                rows.append((last_o, c, times[i]))
    return {"lines": lines, "bars": _seq([(o, max(o, c), min(o, c), c, t) for o, c, t in rows])}


def kagi(df: pd.DataFrame, reversal_pct: float = 1.0) -> dict:
    """Kagi line: points where direction reverses by reversal_pct; thickness (yang/yin) flips
    when a prior shoulder/waist is crossed."""
    closes, times = df["close"].values, df.index
    pts = [(closes[0], times[0])]
    direction = 0
    ext = closes[0]
    for i in range(1, len(closes)):
        c = closes[i]
        if direction >= 0:
            if c > ext:
                ext = c
                if direction == 1:
                    pts[-1] = (c, times[i])
                else:
                    direction = 1
                    pts.append((c, times[i]))
            elif (ext - c) / ext * 100 >= reversal_pct:
                direction = -1
                ext = c
                pts.append((c, times[i]))
        else:
            if c < ext:
                ext = c
                pts[-1] = (c, times[i])
            elif (c - ext) / ext * 100 >= reversal_pct:
                direction = 1
                ext = c
                pts.append((c, times[i]))
    # yang (thick) when price exceeds the previous shoulder, yin (thin) when below previous waist
    segs = []
    yang = True
    for k in range(1, len(pts)):
        p0, p1 = pts[k - 1][0], pts[k][0]
        if k >= 3:
            prev_shoulder = max(pts[k - 2][0], pts[k - 3][0]) if p1 > p0 else None
            prev_waist = min(pts[k - 2][0], pts[k - 3][0]) if p1 < p0 else None
            if prev_shoulder is not None and p1 > prev_shoulder:
                yang = True
            if prev_waist is not None and p1 < prev_waist:
                yang = False
        segs.append({"from": round(float(p0), 2), "to": round(float(p1), 2), "yang": yang, "real_time": _t(pts[k][1])})
    t0 = 946684800
    line = [{"time": t0 + k * 86400, "value": round(float(p), 2), "real_time": _t(t)} for k, (p, t) in enumerate(pts)]
    return {"reversal_pct": reversal_pct, "line": line, "segments": segs, "signal": "BUY (yang)" if segs and segs[-1]["yang"] else "SELL (yin)"}


def point_figure(df: pd.DataFrame, box: float | None = None, box_pct: float | None = None, reversal: int = 3) -> dict:
    """High/low point & figure. Columns of X (rising) and O (falling)."""
    b = _box(df, box, box_pct)
    h, l, times = df["high"].values, df["low"].values, df.index
    cols = []
    cur = None
    for i in range(len(h)):
        if cur is None:
            cur = {"type": "X", "low": np.floor(l[i] / b) * b, "high": np.floor(h[i] / b) * b, "start": _t(times[i])}
            continue
        if cur["type"] == "X":
            top = np.floor(h[i] / b) * b
            if top > cur["high"]:
                cur["high"] = top
            elif np.ceil(l[i] / b) * b <= cur["high"] - reversal * b:
                cols.append(cur)
                cur = {"type": "O", "high": cur["high"] - b, "low": np.ceil(l[i] / b) * b, "start": _t(times[i])}
        else:
            bot = np.ceil(l[i] / b) * b
            if bot < cur["low"]:
                cur["low"] = bot
            elif np.floor(h[i] / b) * b >= cur["low"] + reversal * b:
                cols.append(cur)
                cur = {"type": "X", "low": cur["low"] + b, "high": np.floor(h[i] / b) * b, "start": _t(times[i])}
    if cur:
        cols.append(cur)
    cols = cols[-80:]
    out = [{"type": c["type"], "high": round(float(c["high"]), 2), "low": round(float(c["low"]), 2), "boxes": int(round((c["high"] - c["low"]) / b)) + 1, "start": c["start"]} for c in cols]
    sig = None
    if len(out) >= 3:
        last, prev_same = out[-1], out[-3]
        if last["type"] == "X" and last["high"] > prev_same["high"]:
            sig = "Double-top buy"
        elif last["type"] == "O" and last["low"] < prev_same["low"]:
            sig = "Double-bottom sell"
    return {"box": b, "reversal": reversal, "columns": out, "signal": sig}


def darvas(df: pd.DataFrame, confirm: int = 3) -> dict:
    """Darvas boxes: a new high not exceeded for `confirm` bars sets the top; the low not undercut
    for `confirm` bars after that sets the bottom. Breakout above top = buy, below bottom = sell."""
    h, l, c, times = df["high"].values, df["low"].values, df["close"].values, df.index
    boxes = []
    i = 0
    n = len(h)
    while i < n - confirm * 2:
        top_i = i
        j = i + 1
        while j < n and j - top_i <= confirm:
            if h[j] > h[top_i]:
                top_i = j
            j += 1
        if j - top_i <= confirm:
            break
        top = h[top_i]
        bot_i = top_i + 1
        k = bot_i + 1
        while k < n and k - bot_i <= confirm:
            if l[k] < l[bot_i]:
                bot_i = k
            if h[k] > top:
                break
            k += 1
        if k < n and h[k] > top:
            i = k
            continue
        bot = l[bot_i]
        # box lasts until close escapes
        e = k
        while e < n and bot <= c[e] <= top:
            e += 1
        status = "active" if e >= n else ("breakout" if c[e] > top else "breakdown")
        boxes.append({"top": round(float(top), 2), "bottom": round(float(bot), 2), "start": _t(times[top_i]), "end": _t(times[min(e, n - 1)]), "status": status})
        i = max(e, top_i + 1)
    return {"boxes": boxes[-30:]}


def heikin(df: pd.DataFrame) -> dict:
    ha = heikin_ashi(df)
    from .history import to_records

    ha["volume"] = df["volume"]
    return {"bars": to_records(ha)}
