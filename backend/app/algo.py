"""No-code algo engine (paper trading).

Strategies are JSON (universe, timeframe, entry/exit rules from the query engine, instrument mode,
sizing and a risk block). On every completed bar the entry rules are scanned over the universe;
signals open paper positions at the live price (equity, near-month future, or ATM±n option), and
on every price poll the risk engine manages targets, stops, trailing and time exits. Everything is
logged to a signal tracker and rolled up into a P&L report.

Real order placement is intentionally not implemented: the engine only paper-trades.
"""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from datetime import datetime

import pandas as pd

from . import config, history, instruments as ins, query, risk, store
from .live import engine
from .util import pmap, r2

STATE_FILE = config.DATA_DIR / "algo_state.json"
HISTORY_FILE = config.DATA_DIR / "algo_history.jsonl"
SLIPPAGE_BPS = 2.0

TEMPLATES = [
    {
        "name": "Momentum breakout (20-bar high + volume)", "tf": "15m", "side": "BUY", "universe": {"group": "NIFTY 50"},
        "entry": {"logic": "AND", "conditions": [
            {"left": {"ind": "PRICE", "output": "close"}, "op": "gt", "right": {"ind": "HIGHEST", "params": [20], "shift": 1}},
            {"left": {"ind": "RELVOL", "params": [20]}, "op": "gt", "right": {"value": 1.5}},
            {"left": {"ind": "PRICE", "output": "close"}, "op": "gt", "right": {"ind": "VWAP"}}]},
        "exit": None,
        "risk": {"targets": [{"pct": 1.0, "qty_pct": 50}, {"pct": 2.0, "qty_pct": 50}], "stops": [{"pct": 0.75, "qty_pct": 100}], "sl_to_cost_after_t1": True,
                 "trail": {"mode": "none"}, "entry_start": "09:30", "entry_end": "14:30", "exit_all": "15:15", "max_trades_per_day": 6, "max_open": 4, "day_loss_limit": 5000},
    },
    {
        "name": "Supertrend + VWAP trend follower", "tf": "5m", "side": "BUY", "universe": {"group": "NIFTY 50"},
        "entry": {"logic": "AND", "conditions": [
            {"left": {"ind": "SUPERTREND", "params": [10, 3], "output": "direction"}, "op": "eq", "right": {"value": 1}},
            {"left": {"ind": "SUPERTREND", "params": [10, 3], "output": "direction", "shift": 1}, "op": "eq", "right": {"value": -1}},
            {"left": {"ind": "PRICE", "output": "close"}, "op": "gt", "right": {"ind": "VWAP"}}]},
        "exit": None,
        "risk": {"targets": [{"pct": 1.5, "qty_pct": 100}], "stops": [{"pct": 0.8, "qty_pct": 100}], "trail": {"mode": "indicator", "ind": {"ind": "SUPERTREND", "params": [10, 3], "output": "value"}},
                 "entry_start": "09:20", "entry_end": "14:45", "exit_all": "15:15", "max_trades_per_day": 8, "max_open": 5, "day_loss_limit": 5000},
    },
    {
        "name": "Opening range breakout (15 min)", "tf": "5m", "side": "BUY", "universe": {"group": "F&O STOCKS"},
        "entry": {"logic": "AND", "conditions": [
            {"left": {"ind": "PRICE", "output": "close"}, "op": "crosses_above", "right": {"ind": "ORB", "params": [15], "output": "high"}},
            {"left": {"ind": "RELVOL", "params": [20]}, "op": "gt", "right": {"value": 1.2}}]},
        "exit": None,
        "risk": {"targets": [{"pct": 0.8, "qty_pct": 50}, {"pct": 1.6, "qty_pct": 50}], "stops": [{"pct": 0.6, "qty_pct": 100}], "sl_to_cost_after_t1": True,
                 "trail": {"mode": "pct", "pct": 0.5, "activate_pct": 0.8}, "entry_start": "09:30", "entry_end": "11:30", "exit_all": "15:15", "max_trades_per_day": 5, "max_open": 5, "day_loss_limit": 5000},
    },
    {
        "name": "EMA 9/21 crossover", "tf": "15m", "side": "BUY", "universe": {"group": "NIFTY 50"},
        "entry": {"logic": "AND", "conditions": [{"left": {"ind": "EMA", "params": [9]}, "op": "crosses_above", "right": {"ind": "EMA", "params": [21]}}]},
        "exit": {"logic": "AND", "conditions": [{"left": {"ind": "EMA", "params": [9]}, "op": "crosses_below", "right": {"ind": "EMA", "params": [21]}}]},
        "risk": {"targets": [{"pct": 2.0, "qty_pct": 100}], "stops": [{"pct": 1.0, "qty_pct": 100}], "trail": {"mode": "none"},
                 "entry_start": "09:30", "entry_end": "14:30", "exit_all": "15:15", "max_trades_per_day": 6, "max_open": 4, "day_loss_limit": 5000},
    },
    {
        "name": "RSI oversold reversal", "tf": "15m", "side": "BUY", "universe": {"group": "NIFTY 50"},
        "entry": {"logic": "AND", "conditions": [{"left": {"ind": "RSI", "params": [14]}, "op": "crosses_above", "right": {"value": 30}},
                                                  {"left": {"ind": "PRICE", "output": "close"}, "op": "gt", "right": {"ind": "EMA", "params": [200], "tf": "D"}}]},
        "exit": {"logic": "AND", "conditions": [{"left": {"ind": "RSI", "params": [14]}, "op": "gt", "right": {"value": 65}}]},
        "risk": {"targets": [{"pct": 1.5, "qty_pct": 100}], "stops": [{"pct": 1.0, "qty_pct": 100}], "trail": {"mode": "none"},
                 "entry_start": "09:30", "entry_end": "14:30", "exit_all": "15:15", "max_trades_per_day": 6, "max_open": 4, "day_loss_limit": 5000},
    },
]


def _hm(t: datetime) -> int:
    return t.hour * 100 + t.minute


def _now_s() -> str:
    return history.now_ist().strftime("%Y-%m-%d %H:%M:%S")


class AlgoEngine:
    def __init__(self):
        self.lock = threading.RLock()
        self.positions: list[dict] = []
        self.signals: list[dict] = []
        self.halted: dict[str, str] = {}
        self.last_eval: dict[str, str] = {}
        self.trail_values: dict[tuple, float] = {}
        self.evaluating: set = set()
        self.day = history.now_ist().date().isoformat()
        self._load()

    # ------------------------------------------------------------ persistence
    def _load(self):
        if STATE_FILE.exists():
            try:
                s = json.loads(STATE_FILE.read_text())
                if s.get("day") == self.day:
                    self.positions, self.signals, self.halted = s.get("positions", []), s.get("signals", []), s.get("halted", {})
                else:
                    self._archive(s.get("positions", []))
            except Exception:
                traceback.print_exc()

    def _save(self):
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": self.day, "positions": self.positions, "signals": self.signals[-3000:], "halted": self.halted}, default=str))
        tmp.replace(STATE_FILE)

    def _archive(self, positions):
        with open(HISTORY_FILE, "a") as f:
            for p in positions:
                f.write(json.dumps(p, default=str) + "\n")

    def _roll_day(self):
        today = history.now_ist().date().isoformat()
        if today != self.day:
            with self.lock:
                # anything still open from a previous day is closed at its last price
                for p in self.positions:
                    if p["status"] == "open":
                        risk.apply_exit(p, "DAY END", p["remaining"], p.get("ltp") or p["entry_price"], self.day + " 15:30:00")
                self._archive(self.positions)
                self.positions, self.signals, self.halted, self.last_eval = [], [], {}, {}
                self.day = today
                self._save()

    # ------------------------------------------------------------ strategies
    @staticmethod
    def strategies() -> dict:
        return store.collection("strategies")

    def save_strategy(self, s: dict) -> dict:
        s = dict(s)
        s.setdefault("id", uuid.uuid4().hex[:8])
        s.setdefault("status", "stopped")
        s.setdefault("instrument", {"mode": "equity"})
        s.setdefault("sizing", {"capital": 100000})
        s.setdefault("created", _now_s())
        if query.norm_tf(s.get("tf", "5m")) not in history.TF_MINUTES:
            raise ValueError("Algo timeframe must be intraday (1m ... 125m)")
        store.put("strategies", s["id"], s)
        return s

    def delete_strategy(self, sid: str):
        self.square_off(sid, "DELETED")
        store.remove("strategies", sid)

    def set_status(self, sid: str, status: str):
        s = self.strategies().get(sid)
        if not s:
            raise KeyError(sid)
        s["status"] = status
        if status == "running":
            self.halted.pop(sid, None)
            self.last_eval.pop(sid, None)
        store.put("strategies", sid, s)
        if status == "stopped":
            self.square_off(sid, "STOPPED")
        return s

    # ------------------------------------------------------------ signals & fills
    def _signal(self, strategy, symbol, instrument, action, qty, price, pnl=None, note=""):
        self.signals.append({"time": _now_s(), "strategy_id": strategy.get("id"), "strategy": strategy.get("name"), "symbol": symbol, "instrument": instrument,
                             "action": action, "qty": qty, "price": r2(price), "pnl": r2(pnl) if pnl is not None else None, "note": note})

    def _ltp(self, instrument: str) -> float | None:
        q = engine.quotes.get(instrument)
        return q.get("ltp") if q else None

    def _open(self, s: dict, symbol: str, und_ltp: float):
        inst = s.get("instrument") or {"mode": "equity"}
        mode = inst.get("mode", "equity")
        bullish = s.get("side", "BUY") == "BUY"
        sizing = s.get("sizing") or {}
        lot = 1
        if mode == "future":
            instrument = f"{symbol} FUT1"
            lot = int(ins.U.lots.get(symbol) or 1)
            side = "BUY" if bullish else "SELL"
        elif mode == "option":
            action = inst.get("option_action", "BUY")
            typ = ("CE" if bullish else "PE") if action == "BUY" else ("PE" if bullish else "CE")
            off = int(inst.get("strike_offset", 0))
            o = ins.atm_option(symbol, und_ltp, typ, off if typ == "CE" else -off, int(inst.get("expiry_index", 0)))
            if not o:
                self._signal(s, symbol, "-", "SKIP", 0, und_ltp, note="no option contract")
                return
            instrument = o["symbol"]
            lot = int(o["lot"] or 1)
            side = action
        else:
            instrument = symbol
            side = "BUY" if bullish else "SELL"
        engine.ensure([instrument])
        ltp = self._ltp(instrument)
        if not ltp:
            self._signal(s, symbol, instrument, "SKIP", 0, und_ltp, note="no price for instrument")
            return
        if mode in ("future", "option"):
            qty = int(sizing.get("lots") or 1) * lot
        elif sizing.get("qty"):
            qty = int(sizing["qty"])
        else:
            qty = max(1, int(float(sizing.get("capital") or 100000) // ltp))
        price = ltp * (1 + SLIPPAGE_BPS / 1e4) if side == "BUY" else ltp * (1 - SLIPPAGE_BPS / 1e4)
        pos = risk.new_position(s, symbol, instrument, side, qty, lot, price, _now_s(), und_ltp)
        pos["bullish"] = bullish
        pos["mode"] = "paper"
        self.positions.append(pos)
        self._signal(s, symbol, instrument, side, qty, price, note=f"entry ({'bullish' if bullish else 'bearish'})")

    def _exit(self, s: dict, pos: dict, reason: str, qty: int, price: float):
        long = pos["side"] == "BUY"
        fill = price * (1 - SLIPPAGE_BPS / 1e4) if long else price * (1 + SLIPPAGE_BPS / 1e4)
        p = risk.apply_exit(pos, reason, qty, fill, _now_s())
        self._signal(s, pos["symbol"], pos["instrument"], f"{reason} {'SELL' if long else 'BUY'}", qty, fill, p)

    def square_off(self, sid: str | None = None, reason: str = "MANUAL", pos_id: str | None = None):
        strategies = self.strategies()
        with self.lock:
            for p in self.positions:
                if p["status"] != "open":
                    continue
                if pos_id and p["id"] != pos_id:
                    continue
                if sid and p["strategy_id"] != sid:
                    continue
                ltp = self._ltp(p["instrument"]) or p.get("ltp") or p["entry_price"]
                self._exit(strategies.get(p["strategy_id"], {"id": p["strategy_id"], "name": p.get("strategy")}), p, reason, p["remaining"], ltp)
            self._save()

    # ------------------------------------------------------------ engine tick
    def on_poll(self, eng, changed):
        self._roll_day()
        now = history.now_ist()
        hm = _hm(now)
        strategies = self.strategies()
        dirty = False
        with self.lock:
            open_insts = [p["instrument"] for p in self.positions if p["status"] == "open"]
            if open_insts:
                engine.watch(open_insts)
            for p in self.positions:
                if p["status"] != "open":
                    continue
                s = strategies.get(p["strategy_id"])
                if not s:
                    continue
                ltp = self._ltp(p["instrument"])
                if not ltp:
                    continue
                und = engine.quotes.get(p["symbol"])
                tv = self.trail_values.get((s["id"], p["symbol"]))
                exits = risk.check(p, ltp, s, hm if history.market_open() else 0, und["ltp"] if und else None, tv)
                for reason, q, px in exits:
                    self._exit(s, p, reason, q, px)
                    dirty = True
            # account guards per strategy
            for sid, s in strategies.items():
                if s.get("status") != "running" or sid in self.halted:
                    continue
                mine = [p for p in self.positions if p["strategy_id"] == sid]
                if not mine:
                    continue
                why = risk.day_guard(s, sum(p["realized"] for p in mine), sum(risk.unrealized(p) for p in mine))
                if why:
                    self.halted[sid] = why
                    for p in mine:
                        if p["status"] == "open":
                            self._exit(s, p, "KILL", p["remaining"], self._ltp(p["instrument"]) or p["ltp"])
                    self._signal(s, "-", "-", "HALT", 0, 0, note=why)
                    dirty = True
            if dirty:
                self._save()
        if not history.market_open():
            return
        # bar-close evaluation (in a worker thread so the poll loop never blocks)
        for sid, s in strategies.items():
            if s.get("status") != "running" or sid in self.halted or sid in self.evaluating:
                continue
            tf = query.norm_tf(s.get("tf", "5m"))
            n = history.TF_MINUTES.get(tf, 5)
            mins = (now.hour * 60 + now.minute) - 555
            if mins < n:
                continue
            boundary = now.replace(second=0, microsecond=0) - pd.Timedelta(minutes=mins % n)
            key = boundary.strftime("%Y-%m-%d %H:%M")
            if self.last_eval.get(sid) == key or (now - boundary).total_seconds() < 12:
                continue
            self.last_eval[sid] = key
            self.evaluating.add(sid)
            threading.Thread(target=self._evaluate, args=(s, pd.Timestamp(boundary)), daemon=True, name=f"algo-{sid}").start()

    def universe(self, s: dict) -> list[str]:
        u = s.get("universe") or {}
        syms = list(u.get("symbols") or [])
        if u.get("group"):
            syms += ins.group_symbols(u["group"])
        seen, out = set(), []
        for x in syms:
            x = x.upper()
            if x not in seen and ins.key_of(x):
                seen.add(x)
                out.append(x)
        return out[:250]

    def _evaluate(self, s: dict, boundary: pd.Timestamp):
        try:
            tf = query.norm_tf(s.get("tf", "5m"))
            n = history.TF_MINUTES.get(tf, 5)
            days = min(30, max(3, int(300 / max(1, 375 // n)) + 2))
            trail = (s.get("risk") or {}).get("trail") or {}

            def one(sym):
                history.today_minutes(sym, max_age=10)
                m = history.minutes(sym, history.sessions_back(days))
                m = m[m.index < boundary]
                ctx = query.Ctx(sym, minutes_df=m, lookback=400)
                ent = query.eval_last(ctx, s["entry"], tf) if s.get("entry", {}).get("conditions") else False
                ex = query.eval_last(ctx, s["exit"], tf) if (s.get("exit") or {}).get("conditions") else False
                tv = query.operand_value(ctx, trail["ind"], tf) if trail.get("mode") == "indicator" and trail.get("ind") else None
                return ent, ex, tv

            results = pmap(one, self.universe(s))
            now = history.now_ist()
            with self.lock:
                for sym, (ent, ex, tv) in results:
                    if tv is not None:
                        self.trail_values[(s["id"], sym)] = tv
                    mine_open = [p for p in self.positions if p["strategy_id"] == s["id"] and p["status"] == "open" and p["symbol"] == sym]
                    if ex:
                        for p in mine_open:
                            self._exit(s, p, "EXIT RULE", p["remaining"], self._ltp(p["instrument"]) or p["ltp"])
                        mine_open = []
                    if not ent:
                        continue
                    q = engine.quotes.get(sym) or {}
                    und_ltp = q.get("ltp")
                    if not und_ltp:
                        continue
                    rk = s.get("risk") or {}
                    today_trades = [p for p in self.positions if p["strategy_id"] == s["id"]]
                    open_n = sum(1 for p in today_trades if p["status"] == "open")
                    note = None
                    if not risk.in_window(s, _hm(now)):
                        note = "outside entry window"
                    elif mine_open:
                        note = "already in position"
                    elif rk.get("max_trades_per_day") and len(today_trades) >= int(rk["max_trades_per_day"]):
                        note = "max trades/day reached"
                    elif rk.get("max_open") and open_n >= int(rk["max_open"]):
                        note = "max open positions reached"
                    elif rk.get("one_entry_per_symbol", True) and any(p["symbol"] == sym for p in today_trades):
                        note = "symbol already traded today"
                    if note:
                        self._signal(s, sym, sym, "SIGNAL", 0, und_ltp, note=f"skipped: {note}")
                        continue
                    self._open(s, sym, und_ltp)
                self._save()
        except Exception:
            traceback.print_exc()
        finally:
            self.evaluating.discard(s["id"])

    # ------------------------------------------------------------ views
    def state(self) -> dict:
        strategies = self.strategies()
        with self.lock:
            pos = [dict(p, unrealized=r2(risk.unrealized(p))) for p in self.positions]
        per = {}
        for p in pos:
            d = per.setdefault(p["strategy_id"], {"realized": 0.0, "unrealized": 0.0, "open": 0, "trades": 0})
            d["realized"] += p["realized"]
            d["unrealized"] += p["unrealized"] or 0
            d["open"] += p["status"] == "open"
            d["trades"] += 1
        strat = []
        for sid, s in strategies.items():
            d = per.get(sid, {"realized": 0, "unrealized": 0, "open": 0, "trades": 0})
            strat.append({**s, "halted": self.halted.get(sid), "pnl": {k: r2(v) if isinstance(v, float) else v for k, v in d.items()}})
        return {"strategies": strat, "positions": pos, "signals": list(reversed(self.signals[-500:])),
                "totals": {"realized": r2(sum(p["realized"] for p in pos)), "unrealized": r2(sum(p["unrealized"] or 0 for p in pos)),
                           "open": sum(1 for p in pos if p["status"] == "open")},
                "market_open": history.market_open(), "mode": "paper"}

    def report(self) -> dict:
        rows = []
        if HISTORY_FILE.exists():
            for line in HISTORY_FILE.read_text().splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
        with self.lock:
            rows += [dict(p) for p in self.positions]
        agg = {}
        for p in rows:
            day = str(p.get("entry_time", ""))[:10]
            k = (day, p.get("strategy") or p.get("strategy_id"))
            a = agg.setdefault(k, {"date": day, "strategy": k[1], "trades": 0, "wins": 0, "losses": 0, "realized": 0.0, "unrealized": 0.0, "best": None, "worst": None})
            pnl = p.get("realized", 0) + (risk.unrealized(p) if p.get("status") == "open" else 0)
            a["trades"] += 1
            if p.get("status") == "closed":
                a["wins"] += pnl > 0
                a["losses"] += pnl <= 0
            a["realized"] += p.get("realized", 0)
            a["unrealized"] += risk.unrealized(p) if p.get("status") == "open" else 0
            a["best"] = pnl if a["best"] is None else max(a["best"], pnl)
            a["worst"] = pnl if a["worst"] is None else min(a["worst"], pnl)
        out = sorted(agg.values(), key=lambda a: (a["date"], a["strategy"] or ""), reverse=True)
        for a in out:
            for k in ("realized", "unrealized", "best", "worst"):
                a[k] = r2(a[k]) if a[k] is not None else None
            a["net"] = r2((a["realized"] or 0) + (a["unrealized"] or 0))
        return {"rows": out, "total": r2(sum(a["net"] or 0 for a in out))}


algo = AlgoEngine()
