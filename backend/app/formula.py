"""Market Query / Tick Query formula language (Spider style).

    CLOSE > PHIGHEST AND QTY > PAVGQTY
    ((VALUE > PVALUE*1.25) OR (QTY > PQTY*1.25)) AND CLOSE = HIGH

Parsed with Python's ast in eval mode, then walked by a small evaluator: only arithmetic,
comparisons, AND/OR/NOT, names and a few whitelisted functions are allowed — never eval().
"""
from __future__ import annotations

import ast
import math
import operator
import re

import numpy as np
import pandas as pd

VARIABLES = {
    "OPEN": "Today's open", "HIGH": "Today's high", "LOW": "Today's low", "CLOSE": "Last traded price", "LTP": "Last traded price",
    "QTY": "Today's traded quantity", "VALUE": "Today's turnover (₹ lakh)", "CHG": "% change vs previous close", "ATP": "Average traded price",
    "PCLOSE": "Previous day close", "PHIGH": "Previous day high", "PLOW": "Previous day low", "POPEN": "Previous day open",
    "PQTY": "Previous day quantity", "PVALUE": "Previous day turnover (₹ lakh)",
    "PCLOSE2": "Close 2 days back (…up to 5)", "PHIGH2": "High 2 days back", "PLOW2": "Low 2 days back", "POPEN2": "Open 2 days back", "PQTY2": "Qty 2 days back",
    "PHIGHEST": "Highest high of the last 5 days", "PLOWEST": "Lowest low of the last 5 days", "PAVGQTY": "Average qty of the last 5 days",
    "PHIGHEST20": "Highest high of the last 20 days", "PLOWEST20": "Lowest low of the last 20 days", "PAVGQTY20": "Average qty of the last 20 days",
    "HIGH52": "52-week high (before today)", "LOW52": "52-week low (before today)",
    "PIVOT": "Classic pivot from previous day", "R1": "Pivot R1", "R2": "Pivot R2", "R3": "Pivot R3", "S1": "Pivot S1", "S2": "Pivot S2", "S3": "Pivot S3",
    "OI": "Open interest (futures)", "POI": "Previous day OI", "OICHG": "% change in OI",
    "TBQ": "Total buy quantity pending", "TSQ": "Total sell quantity pending", "BSRATIO": "TBQ / TSQ",
    "TICKQTY": "Quantity traded since the previous tick", "CHG1M": "% price change over the last minute", "CHG5M": "% price change over the last 5 minutes",
    "VWAP": "Today's VWAP (= ATP)",
}
FUNCS = {"ABS": abs, "MAX": max, "MIN": min, "ROUND": round, "SQRT": math.sqrt}

_ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd, ast.BinOp, ast.Add, ast.Sub, ast.Mult,
            ast.Div, ast.Mod, ast.Pow, ast.Compare, ast.Gt, ast.Lt, ast.GtE, ast.LtE, ast.Eq, ast.NotEq, ast.Name, ast.Load, ast.Constant, ast.Call)


class FormulaError(ValueError):
    pass


def compile_formula(text: str) -> ast.Expression:
    t = text.strip()
    if not t:
        raise FormulaError("Empty formula")
    t = t.replace("<>", "!=")
    t = re.sub(r"(?<![<>!=])=(?!=)", "==", t)
    t = re.sub(r"\bAND\b", " and ", t, flags=re.I)
    t = re.sub(r"\bOR\b", " or ", t, flags=re.I)
    t = re.sub(r"\bNOT\b", " not ", t, flags=re.I)
    t = re.sub(r"[A-Za-z_][A-Za-z_0-9]*", lambda m: m.group(0) if m.group(0) in ("and", "or", "not") else m.group(0).upper(), t)
    try:
        tree = ast.parse(t, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Syntax error near column {e.offset}: {text}") from e
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise FormulaError(f"Not allowed in a formula: {type(node).__name__}")
        if isinstance(node, ast.Call) and (not isinstance(node.func, ast.Name) or node.func.id not in FUNCS):
            raise FormulaError("Unknown function")
        if isinstance(node, ast.Name) and node.id not in VARIABLES and node.id not in FUNCS and not re.fullmatch(r"P(CLOSE|HIGH|LOW|OPEN|QTY|VALUE)[2-5]", node.id):
            raise FormulaError(f"Unknown variable {node.id}")
    return tree


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: lambda a, b: a / b if b else math.nan, ast.Mod: operator.mod, ast.Pow: operator.pow}
_CMP = {ast.Gt: operator.gt, ast.Lt: operator.lt, ast.GtE: operator.ge, ast.LtE: operator.le, ast.Eq: lambda a, b: abs(a - b) <= 1e-6 * max(1.0, abs(b)), ast.NotEq: lambda a, b: abs(a - b) > 1e-6 * max(1.0, abs(b))}


def evaluate(tree: ast.Expression, v: dict) -> bool:
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            x = v.get(n.id)
            if x is None or (isinstance(x, float) and math.isnan(x)):
                raise KeyError(n.id)
            return x
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                return all(ev(x) for x in n.values)
            return any(ev(x) for x in n.values)
        if isinstance(n, ast.UnaryOp):
            x = ev(n.operand)
            return (not x) if isinstance(n.op, ast.Not) else (-x if isinstance(n.op, ast.USub) else x)
        if isinstance(n, ast.BinOp):
            return _BIN[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.Compare):
            a = ev(n.left)
            for op, c in zip(n.ops, n.comparators):
                b = ev(c)
                if not _CMP[type(op)](a, b):
                    return False
                a = b
            return True
        if isinstance(n, ast.Call):
            return FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise FormulaError("bad node")

    try:
        return bool(ev(tree))
    except (KeyError, ZeroDivisionError, TypeError, ValueError, OverflowError):
        return False


def variables_from(daily: pd.DataFrame, quote: dict | None, ticks: dict | None = None, today_in_daily: bool = False) -> dict:
    """Variables for one symbol. `daily` = daily candles (oldest first). If the market is closed (or
    `today_in_daily`), the last daily bar is "today" and the ones before it are P1..P5."""
    d = daily
    if quote and quote.get("ltp") and not today_in_daily:
        hist = d[d.index.date < quote["time"].date()] if quote.get("time") is not None else d
        cur = {"OPEN": quote.get("open"), "HIGH": quote.get("high"), "LOW": quote.get("low"), "CLOSE": quote["ltp"], "QTY": quote.get("volume") or 0,
               "ATP": quote.get("atp") or quote["ltp"], "OI": quote.get("oi") or 0, "TBQ": quote.get("tbq") or 0, "TSQ": quote.get("tsq") or 0}
    else:
        if not len(d):
            return {}
        last = d.iloc[-1]
        hist = d.iloc[:-1]
        cur = {"OPEN": last["open"], "HIGH": last["high"], "LOW": last["low"], "CLOSE": last["close"], "QTY": last["volume"],
               "ATP": (last["high"] + last["low"] + last["close"]) / 3, "OI": last.get("oi", 0), "TBQ": 0, "TSQ": 0}
    v = {k: (float(x) if x is not None else math.nan) for k, x in cur.items()}
    v["LTP"] = v["CLOSE"]
    v["VWAP"] = v["ATP"]
    v["VALUE"] = v["QTY"] * v["ATP"] / 1e5
    v["BSRATIO"] = v["TBQ"] / v["TSQ"] if v.get("TSQ") else math.nan
    if len(hist):
        for i in range(1, 6):
            if len(hist) >= i:
                r = hist.iloc[-i]
                sfx = "" if i == 1 else str(i)
                v["PCLOSE" + sfx], v["PHIGH" + sfx], v["PLOW" + sfx], v["POPEN" + sfx] = float(r["close"]), float(r["high"]), float(r["low"]), float(r["open"])
                v["PQTY" + sfx] = float(r["volume"])
                v["PVALUE" + sfx] = float(r["volume"]) * float((r["high"] + r["low"] + r["close"]) / 3) / 1e5
        last5, last20 = hist.tail(5), hist.tail(20)
        v["PHIGHEST"], v["PLOWEST"], v["PAVGQTY"] = float(last5["high"].max()), float(last5["low"].min()), float(last5["volume"].mean())
        v["PHIGHEST20"], v["PLOWEST20"], v["PAVGQTY20"] = float(last20["high"].max()), float(last20["low"].min()), float(last20["volume"].mean())
        y = hist.tail(250)
        v["HIGH52"], v["LOW52"] = float(y["high"].max()), float(y["low"].min())
        v["POI"] = float(hist.iloc[-1].get("oi", 0) or 0)
        h, l, c = v["PHIGH"], v["PLOW"], v["PCLOSE"]
        p = (h + l + c) / 3
        v.update({"PIVOT": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l), "R3": h + 2 * (p - l), "S3": l - 2 * (h - p)})
        v["CHG"] = (v["CLOSE"] / c - 1) * 100 if c else math.nan
        v["OICHG"] = (v["OI"] / v["POI"] - 1) * 100 if v.get("POI") else math.nan
    if ticks:
        v.update({k: float(x) for k, x in ticks.items() if x is not None})
    return v


def round_vars(v: dict, keys: list[str]) -> dict:
    out = {}
    for k in keys:
        x = v.get(k.upper())
        out[k.upper()] = None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), 2)
    return out
