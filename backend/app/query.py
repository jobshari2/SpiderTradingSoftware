"""Condition engine shared by Technical Query, the backtester and the algo builder.

A rule set is   {"logic": "AND"|"OR", "conditions": [cond | ruleset, ...]}
A condition is  {"left": operand, "op": "gt|lt|gte|lte|eq|crosses_above|crosses_below|rising|falling",
                 "right": operand, "within": 1}
An operand is   {"ind": "RSI", "params": [14], "output": "value", "tf": "15m", "shift": 0}  or  {"value": 60}
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import history, indicators

TF_DUR = {**{k: pd.Timedelta(minutes=v) for k, v in history.TF_MINUTES.items()}, "D": pd.Timedelta(days=1), "W": pd.Timedelta(days=7), "M": pd.Timedelta(days=31)}


class Ctx:
    """Bars and indicator values for one symbol, loaded lazily per timeframe."""

    def __init__(self, symbol: str, frames: dict | None = None, lookback: int = 300, minutes_df: pd.DataFrame | None = None):
        self.symbol = symbol
        self.frames: dict[str, pd.DataFrame] = dict(frames or {})
        self.lookback = lookback
        self.minutes_df = minutes_df
        self.cache: dict = {}

    def df(self, tf: str) -> pd.DataFrame:
        tf = norm_tf(tf)
        if tf not in self.frames:
            if self.minutes_df is not None and tf in history.TF_MINUTES:
                self.frames[tf] = history.resample(self.minutes_df, history.TF_MINUTES[tf]).tail(self.lookback)
            else:
                self.frames[tf] = history.bars(self.symbol, tf, self.lookback)
        return self.frames[tf]

    def series(self, op: dict, default_tf: str) -> tuple[pd.Series | float, str]:
        if "value" in op and op.get("ind") in (None, ""):
            return float(op["value"]), op.get("tf") or default_tf
        tf = norm_tf(op.get("tf") or default_tf)
        key = (tf, op.get("ind", "PRICE").upper(), tuple(op.get("params") or []), op.get("output"), int(op.get("shift") or 0))
        if key not in self.cache:
            df = self.df(tf)
            if not len(df):
                s = pd.Series(dtype=float)
            else:
                s = indicators.compute(df, op.get("ind", "PRICE"), op.get("params"), op.get("output"))
                if op.get("shift"):
                    s = s.shift(int(op["shift"]))
            self.cache[key] = s
        return self.cache[key], tf


def norm_tf(tf: str) -> str:
    if not tf:
        return "D"
    return tf.upper() if tf.upper() in ("D", "W", "M") else tf.lower()


def align(s: pd.Series, s_tf: str, base_index: pd.DatetimeIndex, base_tf: str) -> pd.Series:
    """Values of a series on another timeframe as known at each base bar's close (no look-ahead)."""
    if s_tf == base_tf or not len(s):
        return s.reindex(base_index)
    sc = s.copy()
    if s_tf in ("D", "W", "M"):
        sc.index = sc.index.normalize() + pd.Timedelta(hours=15, minutes=30) + (TF_DUR[s_tf] - pd.Timedelta(days=1))
    else:
        sc.index = sc.index + TF_DUR[s_tf]
    sc = sc[~sc.index.duplicated(keep="last")].sort_index()
    if base_tf in ("D", "W", "M"):
        close_times = base_index.normalize() + pd.Timedelta(hours=15, minutes=30)
    else:
        close_times = base_index + TF_DUR[base_tf]
    out = sc.reindex(sc.index.union(close_times)).ffill().reindex(close_times)
    out.index = base_index
    return out


def _cmp(op: str, l, r, within: int, n_index) -> pd.Series:
    if op in ("rising", "falling"):
        n = int(r) if not isinstance(r, pd.Series) else 1
        d = l.diff()
        res = (d > 0) if op == "rising" else (d < 0)
        return res.rolling(max(1, n)).sum().eq(max(1, n))
    if not isinstance(r, pd.Series):
        r = pd.Series(r, index=n_index)
    if op == "gt":
        res = l > r
    elif op == "lt":
        res = l < r
    elif op == "gte":
        res = l >= r
    elif op == "lte":
        res = l <= r
    elif op == "eq":
        res = (l - r).abs() <= (r.abs() * 1e-6 + 1e-9)
    elif op == "crosses_above":
        res = (l > r) & (l.shift(1) <= r.shift(1))
    elif op == "crosses_below":
        res = (l < r) & (l.shift(1) >= r.shift(1))
    else:
        raise ValueError(f"Unknown operator {op}")
    res = res.fillna(False)
    if within and within > 1:
        res = res.rolling(int(within), min_periods=1).max().astype(bool)
    return res


def eval_condition(ctx: Ctx, cond: dict, default_tf: str) -> tuple[pd.Series, str]:
    left, ltf = ctx.series(cond["left"], default_tf)
    right_op = cond.get("right") or {"value": 0}
    right, rtf = ctx.series(right_op, ltf)
    if not isinstance(left, pd.Series):  # constant on the left: swap
        left, right, ltf, rtf = right, left, rtf, ltf
        flip = {"gt": "lt", "lt": "gt", "gte": "lte", "lte": "gte", "crosses_above": "crosses_below", "crosses_below": "crosses_above"}
        cond = {**cond, "op": flip.get(cond["op"], cond["op"])}
    if not isinstance(left, pd.Series):
        raise ValueError("A condition needs at least one indicator or price")
    if isinstance(right, pd.Series) and rtf != ltf:
        right = align(right, rtf, left.index, ltf)
    return _cmp(cond["op"], left, right, int(cond.get("within") or 1), left.index), ltf


def eval_rules(ctx: Ctx, rules: dict, base_tf: str) -> pd.Series:
    """Boolean series on the base timeframe (for backtests and algos)."""
    base = ctx.df(base_tf)
    if not rules or not rules.get("conditions"):
        return pd.Series(False, index=base.index)
    parts = []
    for c in rules["conditions"]:
        if "conditions" in c:
            s = eval_rules(ctx, c, base_tf)
            stf = norm_tf(base_tf)
        else:
            s, stf = eval_condition(ctx, c, base_tf)
        if stf != norm_tf(base_tf):
            s = align(s.astype(float), stf, base.index, norm_tf(base_tf)).fillna(0).astype(bool)
        else:
            s = s.reindex(base.index).fillna(False).astype(bool)
        parts.append(s)
    out = parts[0]
    for p in parts[1:]:
        out = (out & p) if rules.get("logic", "AND").upper() == "AND" else (out | p)
    return out


def eval_last(ctx: Ctx, rules: dict, default_tf: str) -> bool:
    """Is the rule set true on the latest bar (scan mode)? Each condition uses its own timeframe."""
    if not rules or not rules.get("conditions"):
        return False
    vals = []
    for c in rules["conditions"]:
        if "conditions" in c:
            vals.append(eval_last(ctx, c, default_tf))
            continue
        s, _ = eval_condition(ctx, c, default_tf)
        vals.append(bool(s.iloc[-1]) if len(s) else False)
    return all(vals) if rules.get("logic", "AND").upper() == "AND" else any(vals)


def operand_value(ctx: Ctx, op: dict, default_tf: str):
    s, _ = ctx.series(op, default_tf)
    if isinstance(s, pd.Series):
        if not len(s) or pd.isna(s.iloc[-1]):
            return None
        return round(float(s.iloc[-1]), 4)
    return s


def describe(rules: dict) -> str:
    def opd(o):
        if "value" in o and not o.get("ind"):
            return str(o["value"])
        p = ",".join(str(x) for x in (o.get("params") or []))
        out = f"{o.get('ind', 'PRICE')}({p})" if p else o.get("ind", "PRICE")
        if o.get("output") and o.get("output") != "value":
            out += "." + o["output"]
        if o.get("tf"):
            out += f"[{o['tf']}]"
        return out

    sym = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<=", "eq": "=", "crosses_above": "crosses above", "crosses_below": "crosses below", "rising": "rising for", "falling": "falling for"}
    parts = []
    for c in rules.get("conditions", []):
        if "conditions" in c:
            parts.append("(" + describe(c) + ")")
        else:
            parts.append(f"{opd(c['left'])} {sym.get(c['op'], c['op'])} {opd(c.get('right') or {'value': 0})}")
    return f" {rules.get('logic', 'AND')} ".join(parts)
