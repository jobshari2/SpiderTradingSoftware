"""Action Replay: play back a past session minute by minute with a Market Query formula and the
event detectors running, as if the market were live."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import formula, history, instruments as ins
from .util import pmap, r2

SESSION_MIN = 375
_sessions: dict[str, "Replay"] = {}


class Replay:
    def __init__(self, day: date, symbols: list[str], formula_text: str | None):
        self.id = uuid.uuid4().hex[:8]
        self.day = day
        self.cursor = -1
        self.formula_text = formula_text or ""
        self.tree = formula.compile_formula(formula_text) if formula_text else None
        self.hits: list[dict] = []
        self.hit_first: dict[str, int] = {}
        self.data: dict[str, dict] = {}
        self.events: list[dict] = []
        grid = pd.date_range(datetime.combine(day, datetime.min.time()) + timedelta(hours=9, minutes=15), periods=SESSION_MIN, freq="1min")
        self.grid = grid

        def load(sym):
            m = history.minutes(sym, day, day, include_today=False)
            if not len(m):
                return None
            d = history.daily(sym, years=1.2, live=False)
            d = d[d.index.date < day]
            return m, d

        for sym, res in pmap(load, symbols):
            if not res:
                continue
            m, d = res
            m = m.reindex(grid)
            filled = m["close"].ffill().bfill()
            o = m["open"].fillna(filled).values
            h = m["high"].fillna(filled).values
            l = m["low"].fillna(filled).values
            c = filled.values
            v = m["volume"].fillna(0).values
            tp = (h + l + c) / 3
            cv = np.cumsum(v)
            self.data[sym] = {"o": o, "h": h, "l": l, "c": c, "v": v, "cum_h": np.maximum.accumulate(h), "cum_l": np.minimum.accumulate(l), "cum_v": cv,
                              "vwap": np.where(cv > 0, np.cumsum(tp * v) / np.where(cv > 0, cv, 1), np.cumsum(tp) / np.arange(1, len(tp) + 1)), "daily": d,
                              "pclose": float(d["close"].iloc[-1]) if len(d) else None, "pdh": float(d["high"].iloc[-1]) if len(d) else None,
                              "pdl": float(d["low"].iloc[-1]) if len(d) else None}
        self._events()

    def _events(self):
        ev = []
        for sym, x in self.data.items():
            c, h, l, v = x["c"], x["h"], x["l"], x["v"]
            pdh, pdl, pc = x["pdh"], x["pdl"], x["pclose"]
            fired = set()
            for k in range(1, SESSION_MIN):
                t = self.grid[k].strftime("%H:%M")
                if pdh and "PDH" not in fired and h[k] > pdh and x["cum_h"][k - 1] <= pdh:
                    fired.add("PDH")
                    ev.append({"k": k, "time": t, "symbol": sym, "type": "PDH_BREAK", "price": r2(c[k]), "detail": f"crossed prev-day high {pdh:.2f}"})
                if pdl and "PDL" not in fired and l[k] < pdl and x["cum_l"][k - 1] >= pdl:
                    fired.add("PDL")
                    ev.append({"k": k, "time": t, "symbol": sym, "type": "PDL_BREAK", "price": r2(c[k]), "detail": f"crossed prev-day low {pdl:.2f}"})
                if k >= 15 and h[k] > x["cum_h"][k - 1] and ("DH", k // 15) not in fired:
                    fired.add(("DH", k // 15))
                    ev.append({"k": k, "time": t, "symbol": sym, "type": "DAY_HIGH_BREAK", "price": r2(c[k]), "detail": f"new day high {h[k]:.2f}"})
                if k >= 15 and l[k] < x["cum_l"][k - 1] and ("DL", k // 15) not in fired:
                    fired.add(("DL", k // 15))
                    ev.append({"k": k, "time": t, "symbol": sym, "type": "DAY_LOW_BREAK", "price": r2(c[k]), "detail": f"new day low {l[k]:.2f}"})
                if k >= 10:
                    avg = v[max(0, k - 30):k].mean()
                    if avg > 0 and v[k] > 6 * avg and ("VOL", k // 10) not in fired:
                        fired.add(("VOL", k // 10))
                        ev.append({"k": k, "time": t, "symbol": sym, "type": "VOLUME_SPIKE", "price": r2(c[k]), "detail": f"{v[k] / avg:.1f}x avg 1-min volume"})
                if k >= 5 and c[k - 5]:
                    ch = (c[k] / c[k - 5] - 1) * 100
                    lim = 0.25 if ins.is_index(sym) else 0.8
                    if abs(ch) >= lim and ("SUD", k // 15) not in fired:
                        fired.add(("SUD", k // 15))
                        ev.append({"k": k, "time": t, "symbol": sym, "type": "SUDDEN_RISE" if ch > 0 else "SUDDEN_FALL", "price": r2(c[k]), "detail": f"{ch:+.2f}% in 5 min"})
        ev.sort(key=lambda e: e["k"])
        self.events = ev

    def quote_at(self, sym: str, k: int) -> dict:
        x = self.data[sym]
        t = self.grid[k].to_pydatetime()
        return {"symbol": sym, "ltp": float(x["c"][k]), "open": float(x["o"][0]), "high": float(x["cum_h"][k]), "low": float(x["cum_l"][k]),
                "volume": float(x["cum_v"][k]), "atp": float(x["vwap"][k]), "oi": 0.0, "tbq": 0.0, "tsq": 0.0, "time": t,
                "prev_close": x["pclose"], "chg_pct": (float(x["c"][k]) / x["pclose"] - 1) * 100 if x["pclose"] else 0.0}

    def _ticks(self, sym, k):
        x = self.data[sym]
        c = x["c"]
        return {"TICKQTY": float(x["v"][k]), "CHG1M": (c[k] / c[k - 1] - 1) * 100 if k >= 1 else 0.0, "CHG5M": (c[k] / c[max(0, k - 5)] - 1) * 100}

    def step(self, n: int = 1, chart_symbol: str | None = None, chart_tf: int = 1) -> dict:
        start = self.cursor + 1
        self.cursor = min(SESSION_MIN - 1, self.cursor + max(1, n))
        new_hits = []
        if self.tree is not None:
            for k in range(start, self.cursor + 1):
                for sym in self.data:
                    if sym in self.hit_first:
                        continue
                    v = formula.variables_from(self.data[sym]["daily"], self.quote_at(sym, k), self._ticks(sym, k))
                    if formula.evaluate(self.tree, v):
                        self.hit_first[sym] = k
                        h = {"time": self.grid[k].strftime("%H:%M"), "symbol": sym, "price": r2(self.data[sym]["c"][k]),
                             "chg_pct": r2((self.data[sym]["c"][k] / self.data[sym]["pclose"] - 1) * 100) if self.data[sym]["pclose"] else None}
                        self.hits.append(h)
                        new_hits.append(h)
        return self.snapshot(chart_symbol, chart_tf, new_hits)

    def seek(self, hhmm: str, chart_symbol=None, chart_tf=1) -> dict:
        h, m = map(int, hhmm.split(":"))
        k = max(0, min(SESSION_MIN - 1, (h * 60 + m) - 555))
        if k <= self.cursor:
            self.cursor = -1
            self.hits, self.hit_first = [], {}
        return self.step(k - self.cursor, chart_symbol, chart_tf)

    def snapshot(self, chart_symbol=None, chart_tf=1, new_hits=None) -> dict:
        k = max(self.cursor, 0)
        rows = []
        for sym in self.data:
            q = self.quote_at(sym, k)
            rows.append({"symbol": sym, "ltp": r2(q["ltp"]), "chg_pct": r2(q["chg_pct"]), "open": r2(q["open"]), "high": r2(q["high"]), "low": r2(q["low"]),
                         "volume": q["volume"], "vwap": r2(q["atp"]), "hit": self.grid[self.hit_first[sym]].strftime("%H:%M") if sym in self.hit_first else None})
        rows.sort(key=lambda r: -(r["chg_pct"] or 0))
        out = {"id": self.id, "date": self.day.isoformat(), "cursor": self.cursor, "time": self.grid[k].strftime("%H:%M"), "done": self.cursor >= SESSION_MIN - 1,
               "rows": rows, "hits": list(reversed(self.hits)), "new_hits": new_hits or [], "formula": self.formula_text,
               "events": [e for e in reversed(self.events) if e["k"] <= self.cursor][:300]}
        if chart_symbol and chart_symbol in self.data:
            x = self.data[chart_symbol]
            df = pd.DataFrame({"open": x["o"][: k + 1], "high": x["h"][: k + 1], "low": x["l"][: k + 1], "close": x["c"][: k + 1], "volume": x["v"][: k + 1], "oi": 0.0},
                              index=self.grid[: k + 1])
            if chart_tf > 1:
                df = history.resample(df, chart_tf)
            out["chart"] = {"symbol": chart_symbol, "candles": history.to_records(df), "pdh": x["pdh"], "pdl": x["pdl"], "pclose": x["pclose"],
                            "vwap": [{"time": int(t.value // 10**9), "value": r2(v)} for t, v in zip(self.grid[: k + 1], x["vwap"][: k + 1])]}
        return out


def create(day: str, group: str | None, symbols: list[str] | None, formula_text: str | None) -> dict:
    d = date.fromisoformat(day)
    if d >= history.now_ist().date():
        raise ValueError("Pick a past trading day")
    syms = [s.upper() for s in (symbols or [])]
    if group:
        syms += ins.group_symbols(group)
    syms = list(dict.fromkeys(syms))[:120]
    if not syms:
        raise ValueError("Choose a group or symbols")
    r = Replay(d, syms, formula_text)
    if not r.data:
        raise ValueError("No intraday data for that day (holiday or not available)")
    _sessions.clear()
    _sessions[r.id] = r
    snap = r.snapshot()
    snap["symbols"] = sorted(r.data)
    return snap


def get(rid: str) -> Replay:
    if rid not in _sessions:
        raise KeyError("Replay session expired - start again")
    return _sessions[rid]


def recent_days(n: int = 15) -> list[str]:
    out = []
    d = history.now_ist().date()
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.isoformat())
    return out
