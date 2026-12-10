"""Event Selector / Rapid Fire (live market events) and Tick Query (user formulas on every tick)."""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections import deque
from datetime import datetime

from . import config, formula, history, instruments as ins, store

EVENT_TYPES = {
    "SUDDEN_RISE": "Sudden rise (≥ x% in 2 min)",
    "SUDDEN_FALL": "Sudden fall (≥ x% in 2 min)",
    "VOLUME_SPIKE": "Volume burst (1-min volume ≫ average)",
    "BULK_BUY": "Bulk buying (pending buy qty ≫ sell qty)",
    "BULK_SELL": "Bulk selling (pending sell qty ≫ buy qty)",
    "DAY_HIGH_BREAK": "New day high (after 09:30)",
    "DAY_LOW_BREAK": "New day low (after 09:30)",
    "PDH_BREAK": "Crossed previous day high",
    "PDL_BREAK": "Crossed previous day low",
    "HIGH52_BREAK": "New 52-week high",
    "LOW52_BREAK": "New 52-week low",
    "GAP_UP": "Gap up (open above previous high)",
    "GAP_DOWN": "Gap down (open below previous low)",
    "OPEN_LOW": "Open = Low (bullish)",
    "OPEN_HIGH": "Open = High (bearish)",
    "OI_SPIKE": "Futures OI jump (≥ x% in 5 min)",
    "UPPER_CIRCUIT": "Near upper circuit",
    "LOWER_CIRCUIT": "Near lower circuit",
}
DEFAULT_SETTINGS = {"sudden_pct": 0.8, "sudden_pct_index": 0.25, "volume_mult": 6.0, "bulk_ratio": 3.0, "oi_pct": 2.0, "cooldown_min": 15}
EVENTS_DIR = config.DATA_DIR / "events"
EVENTS_DIR.mkdir(exist_ok=True)


class EventHub:
    def __init__(self):
        self.events: deque = deque(maxlen=5000)
        self.last_fired: dict = {}
        self.state: dict = {}  # symbol -> {"day_high":..., "day_low":..., "above_pdh": bool, ...}
        self.day = None
        self.settings = {**DEFAULT_SETTINGS, **store.load("event_settings", {})}
        self.lock = threading.Lock()
        self.tick_queries: dict = store.load("tick_queries", {})
        self.tick_hits: dict[str, deque] = {}
        self._compiled: dict = {}
        self._load_today()

    def _load_today(self):
        f = EVENTS_DIR / f"{history.now_ist().date().isoformat()}.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines()[-5000:]:
                try:
                    self.events.append(json.loads(line))
                except ValueError:
                    pass

    # ------------------------------------------------------------ events
    def fire(self, sym, typ, price, chg, detail="", cooldown=None):
        now = time.time()
        k = (sym, typ)
        cd = (cooldown if cooldown is not None else self.settings["cooldown_min"]) * 60
        if now - self.last_fired.get(k, 0) < cd:
            return
        self.last_fired[k] = now
        ev = {"id": uuid.uuid4().hex[:10], "time": history.now_ist().strftime("%H:%M:%S"), "date": history.now_ist().date().isoformat(),
              "symbol": sym, "type": typ, "label": EVENT_TYPES.get(typ, typ), "price": round(price, 2) if price else None,
              "chg_pct": round(chg, 2) if chg is not None else None, "detail": detail,
              "bias": "bull" if typ in ("SUDDEN_RISE", "BULK_BUY", "DAY_HIGH_BREAK", "PDH_BREAK", "HIGH52_BREAK", "GAP_UP", "OPEN_LOW", "UPPER_CIRCUIT") else ("bear" if typ in ("SUDDEN_FALL", "BULK_SELL", "DAY_LOW_BREAK", "PDL_BREAK", "LOW52_BREAK", "GAP_DOWN", "OPEN_HIGH", "LOWER_CIRCUIT") else "neutral")}
        with self.lock:
            self.events.append(ev)
        try:
            with open(EVENTS_DIR / f"{ev['date']}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev) + "\n")
        except OSError:
            pass

    def on_poll(self, eng, changed):
        today = history.now_ist().date()
        if self.day != today:
            self.day, self.state, self.last_fired = today, {}, {}
            self.events = deque([e for e in self.events if e.get("date") == today.isoformat()], maxlen=5000)
        if not history.market_open():
            return
        now = history.now_ist()
        after930 = (now.hour, now.minute) >= (9, 30)
        st = self.settings
        for sym in changed:
            q = eng.quotes.get(sym)
            if not q or not q["ltp"]:
                continue
            is_idx = sym in ins.U.indices
            is_fut = sym.endswith(" FUT1")
            ltp, chg = q["ltp"], q["chg_pct"]
            s = self.state.setdefault(sym, {})
            # sudden move over 2 minutes
            pc, vol2 = eng.change_over(sym, 120)
            thr = st["sudden_pct_index"] if is_idx else st["sudden_pct"]
            if pc is not None and not is_fut:
                if pc >= thr:
                    self.fire(sym, "SUDDEN_RISE", ltp, chg, f"+{pc:.2f}% in 2 min", cooldown=10)
                elif pc <= -thr:
                    self.fire(sym, "SUDDEN_FALL", ltp, chg, f"{pc:.2f}% in 2 min", cooldown=10)
            if is_fut:
                dq = eng.tick_list(sym)
                if len(dq) > 2:
                    base = next((x[3] for x in reversed(dq) if dq[-1][0] - x[0] >= 300), dq[0][3])
                    if base and q["oi"] and (q["oi"] / base - 1) * 100 >= st["oi_pct"]:
                        self.fire(sym.replace(" FUT1", ""), "OI_SPIKE", ltp, chg, f"OI +{(q['oi'] / base - 1) * 100:.1f}% in 5 min, price {chg:+.2f}%")
                continue
            if is_idx:
                continue
            lv = eng.levels.get(sym)
            # volume burst: last minute volume vs average minute volume of the last 20 days
            if lv is not None and len(lv) > 5:
                avg_min = float(lv["volume"].tail(20).mean()) / 375.0
                _, v1 = eng.change_over(sym, 60)
                if avg_min > 0 and v1 > st["volume_mult"] * avg_min and v1 > 0:
                    self.fire(sym, "VOLUME_SPIKE", ltp, chg, f"{v1:,.0f} shares in 1 min = {v1 / avg_min:.0f}× avg", cooldown=10)
            # pending quantity imbalance
            if q["tbq"] and q["tsq"]:
                r = q["tbq"] / q["tsq"]
                if r >= st["bulk_ratio"]:
                    self.fire(sym, "BULK_BUY", ltp, chg, f"buy qty {q['tbq']:,.0f} vs sell {q['tsq']:,.0f} ({r:.1f}×)", cooldown=30)
                elif r <= 1 / st["bulk_ratio"]:
                    self.fire(sym, "BULK_SELL", ltp, chg, f"sell qty {q['tsq']:,.0f} vs buy {q['tbq']:,.0f} ({1 / r:.1f}×)", cooldown=30)
            # day high / low breaks
            hi, lo = q.get("high"), q.get("low")
            if after930 and hi and "day_high" in s and hi > s["day_high"] and ltp >= hi:
                self.fire(sym, "DAY_HIGH_BREAK", ltp, chg, f"new high {hi}", cooldown=20)
            if after930 and lo and "day_low" in s and lo < s["day_low"] and ltp <= lo:
                self.fire(sym, "DAY_LOW_BREAK", ltp, chg, f"new low {lo}", cooldown=20)
            if hi:
                s["day_high"] = hi
            if lo:
                s["day_low"] = lo
            # levels from daily history
            if lv is not None and len(lv) > 2:
                hist = lv[lv.index.date < today]
                if len(hist):
                    pdh, pdl = float(hist["high"].iloc[-1]), float(hist["low"].iloc[-1])
                    h52, l52 = float(hist["high"].tail(250).max()), float(hist["low"].tail(250).min())
                    above = ltp > pdh
                    if s.get("above_pdh") is False and above:
                        self.fire(sym, "PDH_BREAK", ltp, chg, f"above PDH {pdh}")
                    s["above_pdh"] = above
                    below = ltp < pdl
                    if s.get("below_pdl") is False and below:
                        self.fire(sym, "PDL_BREAK", ltp, chg, f"below PDL {pdl}")
                    s["below_pdl"] = below
                    if ltp > h52:
                        self.fire(sym, "HIGH52_BREAK", ltp, chg, f"52w high was {h52}", cooldown=120)
                    if ltp < l52:
                        self.fire(sym, "LOW52_BREAK", ltp, chg, f"52w low was {l52}", cooldown=120)
                    op = q.get("open")
                    if op and not s.get("gap_checked"):
                        s["gap_checked"] = True
                        if op > pdh:
                            self.fire(sym, "GAP_UP", op, chg, f"open {op} > PDH {pdh}", cooldown=600)
                        elif op < pdl:
                            self.fire(sym, "GAP_DOWN", op, chg, f"open {op} < PDL {pdl}", cooldown=600)
            op = q.get("open")
            if after930 and op and not s.get("ohl_checked"):
                s["ohl_checked"] = True
                if lo and abs(op - lo) < 1e-9:
                    self.fire(sym, "OPEN_LOW", ltp, chg, f"open = low = {op}", cooldown=600)
                elif hi and abs(op - hi) < 1e-9:
                    self.fire(sym, "OPEN_HIGH", ltp, chg, f"open = high = {op}", cooldown=600)
            if q.get("uc") and ltp >= q["uc"] * 0.995:
                self.fire(sym, "UPPER_CIRCUIT", ltp, chg, f"UC {q['uc']}", cooldown=60)
            if q.get("lc") and ltp <= q["lc"] * 1.005:
                self.fire(sym, "LOWER_CIRCUIT", ltp, chg, f"LC {q['lc']}", cooldown=60)
        self.run_tick_queries(eng, changed)

    def list(self, types=None, symbol=None, limit=500):
        with self.lock:
            ev = list(self.events)
        if types:
            ev = [e for e in ev if e["type"] in types]
        if symbol:
            ev = [e for e in ev if e["symbol"] == symbol.upper()]
        return ev[::-1][:limit]

    def set_settings(self, s: dict):
        self.settings.update({k: float(v) for k, v in s.items() if k in DEFAULT_SETTINGS})
        store.save("event_settings", self.settings)

    # ------------------------------------------------------------ tick queries
    def save_tick_query(self, q: dict) -> dict:
        formula.compile_formula(q["formula"])
        qid = q.get("id") or uuid.uuid4().hex[:8]
        q = {"id": qid, "name": q.get("name") or q["formula"][:40], "formula": q["formula"], "group": q.get("group", "F&O STOCKS"),
             "min_tick_qty": float(q.get("min_tick_qty") or 0), "cooldown_min": float(q.get("cooldown_min") or 5), "active": bool(q.get("active", True))}
        self.tick_queries[qid] = q
        self._compiled.pop(qid, None)
        store.save("tick_queries", self.tick_queries)
        return q

    def delete_tick_query(self, qid):
        self.tick_queries.pop(qid, None)
        self.tick_hits.pop(qid, None)
        store.save("tick_queries", self.tick_queries)

    def run_tick_queries(self, eng, changed):
        if not self.tick_queries:
            return
        changed_set = set(changed)
        for qid, q in self.tick_queries.items():
            if not q.get("active"):
                continue
            tree = self._compiled.get(qid)
            if tree is None:
                try:
                    tree = self._compiled[qid] = formula.compile_formula(q["formula"])
                except formula.FormulaError:
                    continue
            hits = self.tick_hits.setdefault(qid, deque(maxlen=1000))
            for sym in ins.group_symbols(q["group"]):
                if sym not in changed_set:
                    continue
                quote = eng.quotes.get(sym)
                lv = eng.levels.get(sym)
                if not quote or lv is None:
                    continue
                tv = eng.tick_vars(sym)
                if tv.get("TICKQTY", 0) < q["min_tick_qty"]:
                    continue
                v = formula.variables_from(lv, quote, tv)
                if formula.evaluate(tree, v):
                    k = ("TQ" + qid, sym)
                    now = time.time()
                    if now - self.last_fired.get(k, 0) < q["cooldown_min"] * 60:
                        continue
                    self.last_fired[k] = now
                    hits.append({"time": history.now_ist().strftime("%H:%M:%S"), "symbol": sym, "ltp": quote["ltp"], "chg_pct": round(quote["chg_pct"], 2),
                                 "qty": quote["volume"], "tick_qty": tv.get("TICKQTY"), "chg1m": round(tv.get("CHG1M", 0), 2)})


hub = EventHub()
