"""Live market engine.

Market hours: the Upstox V3 WebSocket feed streams full quotes for the working universe (F&O
stocks, indices, near-month futures, plus anything screens or algos watch); a REST snapshot every
minute fills circuit limits and anything the stream missed. If the feed is down, it falls back to
REST polling. The engine keeps a short tick history and today's 1-minute bars per symbol, and once
a second hands the changed symbols to the listeners (event detectors, tick queries, algo engines).
"""
from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from datetime import datetime

import pandas as pd

from . import config, history, instruments as ins
from .feed import Feed
from .upstox import client, UpstoxError


def _f(x):
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


class LiveEngine:
    def __init__(self):
        self.quotes: dict[str, dict] = {}  # symbol -> parsed quote
        self.ticks: dict[str, deque] = {}  # symbol -> deque[(epoch, ltp, volume, oi)]
        self.bars: dict[str, dict] = {}  # symbol -> {minute epoch (IST wall clock, s): [o, h, l, c, v]}
        self.extra: dict[str, float] = {}  # symbols requested by screens -> last request time
        self.levels: dict[str, pd.DataFrame] = {}  # symbol -> daily candles (for P* variables, events)
        self.levels_loaded = 0
        self.levels_total = 0
        self.polls = 0
        self.last_poll = 0.0
        self.last_snapshot = 0.0
        self.last_error = ""
        self.running = False
        self.listeners = []  # callables(engine, changed_symbols)
        self._changed: set[str] = set()
        self._lock = threading.Lock()
        self.feed = Feed(self._on_feed)
        self.key_to_sym: dict[str, str] = {}

    # ------------------------------------------------------------ universe
    def base_symbols(self) -> list[str]:
        u = ins.U
        syms = list(u.indices.keys()) + list(u.fno_stocks)
        syms += [f"{und} FUT1" for und in u.futures]
        syms += ins.all_sector_members()
        return syms

    def watch(self, symbols):
        now = time.time()
        new = False
        for s in symbols:
            s = s.upper()
            if s not in self.extra:
                new = True
            self.extra[s] = now
        if new and self.feed.connected:
            self._sync_feed()

    def _symbols(self) -> list[str]:
        now = time.time()
        self.extra = {s: t for s, t in self.extra.items() if now - t < 900}
        seen, out = set(), []
        for s in self.base_symbols() + list(self.extra):
            if s not in seen:
                seen.add(s)
                out.append(s)
        return out

    def _keys(self) -> dict[str, str]:
        keys = {}
        for s in self._symbols():
            k = ins.key_of(s)
            if k:
                keys[k] = s
        self.key_to_sym = keys
        return keys

    def _sync_feed(self):
        self.feed.set_wanted(list(self._keys())[:1900])

    # ------------------------------------------------------------ main loop
    def start(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self._loop, name="live-engine", daemon=True).start()
        threading.Thread(target=self._load_levels, name="levels-loader", daemon=True).start()

    @staticmethod
    def _feed_hours() -> bool:
        t = history.now_ist()
        return t.weekday() < 5 and (9, 0) <= (t.hour, t.minute) < (15, 40)

    def _loop(self):
        last_sync = 0.0
        while self.running:
            t0 = time.time()
            try:
                if client.has_token() and ins.U.loaded_at:
                    if self._feed_hours():
                        if not self.feed.enabled:
                            self.feed.start()
                        if time.time() - last_sync > 10:
                            self._sync_feed()
                            last_sync = time.time()
                    elif self.feed.enabled:
                        self.feed.stop()
                    streaming = self.feed.connected and self.feed.last_msg and time.time() - self.feed.last_msg < 15
                    if not streaming:
                        gap = config.POLL_SECONDS if history.market_open() else 60.0
                        if time.time() - self.last_poll >= gap:
                            self.poll()
                    elif time.time() - self.last_snapshot > 60:
                        self.poll()
                    self._dispatch()
            except Exception as e:  # keep running whatever happens
                self.last_error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            time.sleep(max(0.2, 1.0 - (time.time() - t0)))

    def _dispatch(self):
        with self._lock:
            changed = list(self._changed)
            self._changed.clear()
        if not changed:
            return
        for fn in list(self.listeners):
            try:
                fn(self, changed)
            except Exception:
                traceback.print_exc()

    # ------------------------------------------------------------ REST snapshot / fallback poll
    def poll(self):
        keys = self._keys()
        try:
            data = client.quotes(list(keys))
        except UpstoxError as e:
            self.last_error = str(e)
            self.last_poll = self.last_snapshot = time.time()
            return
        now = time.time()
        streaming = self.feed.connected
        with self._lock:
            for k, q in data.items():
                s = keys.get(k)
                if not s:
                    continue
                p = self._parse(s, k, q)
                old = self.quotes.get(s)
                if old and streaming and old.get("_feed"):
                    # keep streamed values, take only what the stream lacks
                    for f in ("uc", "lc", "oi_high", "oi_low"):
                        old[f] = p[f]
                    continue
                self.quotes[s] = p
                self._tick(s, p, now)
        self.polls += 1
        self.last_poll = self.last_snapshot = now
        self.last_error = ""

    def _tick(self, s: str, p: dict, now: float):
        dq = self.ticks.setdefault(s, deque(maxlen=4000))
        if not dq or dq[-1][1] != p["ltp"] or dq[-1][2] != p["volume"]:
            dq.append((now, p["ltp"], p["volume"] or 0, p["oi"] or 0))
            self._changed.add(s)

    def tick_list(self, symbol: str) -> list:
        """Snapshot of a symbol's tick buffer; the feed thread appends to the deque concurrently."""
        dq = self.ticks.get(symbol)
        if not dq:
            return []
        with self._lock:
            return list(dq)

    def forming_minute(self, s: str) -> tuple | None:
        """(open, high, low, close, volume) of the current minute from the tick buffer, or None."""
        ticks = self.tick_list(s.upper())
        if not ticks:
            return None
        start = time.time() // 60 * 60  # minute boundary (IST is a whole number of minutes from UTC)
        cur = [t for t in ticks if t[0] >= start]
        if not cur:
            return None
        before = [t for t in ticks if t[0] < start]
        base = before[-1][2] if before else cur[0][2]
        px = [t[1] for t in cur]
        return px[0], max(px), min(px), px[-1], max(0.0, float(cur[-1][2] - base))

    @staticmethod
    def _parse(sym: str, key: str, q: dict) -> dict:
        o = q.get("ohlc") or {}
        ltp = _f(q.get("last_price")) or 0.0
        nc = _f(q.get("net_change")) or 0.0
        prev = ltp - nc if ltp else None
        t = None
        ltt = q.get("last_trade_time")
        try:
            if ltt and float(ltt) > 0:
                t = datetime.utcfromtimestamp(float(ltt) / 1000 + 19800)  # IST wall clock of the last trade
        except (TypeError, ValueError, OverflowError):
            t = None
        if t is None:
            ts = q.get("timestamp")
            try:
                t = datetime.fromisoformat(ts).replace(tzinfo=None) if ts else history.now_ist()
            except ValueError:
                t = history.now_ist()
        depth = q.get("depth") or {}
        bid = (depth.get("buy") or [{}])[0].get("price") if depth.get("buy") else None
        ask = (depth.get("sell") or [{}])[0].get("price") if depth.get("sell") else None
        return {
            "symbol": sym, "key": key, "ltp": ltp, "open": _f(o.get("open")), "high": _f(o.get("high")), "low": _f(o.get("low")),
            "prev_close": prev, "change": nc, "chg_pct": (nc / prev * 100) if prev else 0.0,
            "volume": _f(q.get("volume")) or 0.0, "atp": _f(q.get("average_price")), "oi": _f(q.get("oi")) or 0.0,
            "tbq": _f(q.get("total_buy_quantity")) or 0.0, "tsq": _f(q.get("total_sell_quantity")) or 0.0,
            "bid": bid or None, "ask": ask or None, "uc": _f(q.get("upper_circuit_limit")), "lc": _f(q.get("lower_circuit_limit")),
            "oi_high": _f(q.get("oi_day_high")), "oi_low": _f(q.get("oi_day_low")), "time": t,
        }

    # ------------------------------------------------------------ websocket feed
    def _on_feed(self, msg: dict):
        now = time.time()
        with self._lock:
            for key, f in msg["feeds"].items():
                s = self.key_to_sym.get(key) or ins.U.by_key.get(key)
                if not s:
                    continue
                lt = f.get("ltpc") or {}
                ltp = lt.get("ltp")
                if not ltp:
                    continue
                q = dict(self.quotes.get(s) or {"symbol": s, "key": key, "uc": None, "lc": None, "oi_high": None, "oi_low": None})
                prev = lt.get("cp") or q.get("prev_close")
                q.update({"ltp": ltp, "prev_close": prev, "change": (ltp - prev) if prev else 0.0, "chg_pct": (ltp / prev - 1) * 100 if prev else 0.0, "_feed": True})
                if lt.get("ltt"):
                    q["time"] = datetime.utcfromtimestamp(lt["ltt"] / 1000 + 19800)
                else:
                    q.setdefault("time", history.now_ist())
                for c in f.get("ohlc") or []:
                    if c["interval"] == "1d":
                        q["open"], q["high"], q["low"] = c["open"], c["high"], c["low"]
                    elif c["interval"] == "I1" and c.get("ts"):
                        m = int(c["ts"] / 1000) + 19800  # IST wall clock as epoch seconds
                        self.bars.setdefault(s, {})[m] = [c["open"], c["high"], c["low"], c["close"], float(c["vol"] or 0)]
                if "vtt" in f:
                    q["volume"] = float(f.get("vtt") or 0)
                    q["atp"] = f.get("atp") or q.get("atp")
                    q["oi"] = f.get("oi") or 0.0
                    q["tbq"], q["tsq"] = f.get("tbq") or 0.0, f.get("tsq") or 0.0
                    if f.get("bid") is not None:
                        q["bid"], q["ask"] = f.get("bid"), f.get("ask")
                for k in ("volume", "oi", "tbq", "tsq"):
                    q.setdefault(k, 0.0)
                self.quotes[s] = q
                self._tick(s, q, now)

    def stream_minutes(self, symbol: str) -> pd.DataFrame:
        """Today's 1-minute bars built from the feed (IST wall-clock index)."""
        b = self.bars.get(symbol.upper())
        if not b:
            return history._to_df([])
        items = sorted(b.items())
        idx = pd.to_datetime([t for t, _ in items], unit="s")
        df = pd.DataFrame([v for _, v in items], columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex(idx, name="time"))
        df["oi"] = 0.0
        today = history.now_ist().date()
        return df[df.index.date == today]

    # ------------------------------------------------------------ daily levels (P* variables, 52w, ATH)
    def _load_levels(self):
        while not ins.U.loaded_at:
            time.sleep(1)
        syms = list(ins.U.indices.keys())[:6] + list(ins.U.fno_stocks)
        self.levels_total = len(syms)
        for s in syms:
            if not self.running:
                return
            while not client.has_token():
                time.sleep(5)
            try:
                with client.background():
                    self.levels[s] = history.daily(s, years=2, live=False).tail(520)
            except Exception:
                pass
            self.levels_loaded += 1

    def daily_levels(self, symbol: str) -> pd.DataFrame:
        d = self.levels.get(symbol)
        if d is None:
            d = history.daily(symbol, years=2, live=False).tail(520)
            self.levels[symbol] = d
        return d

    # ------------------------------------------------------------ access
    def quote(self, symbol: str) -> dict | None:
        symbol = symbol.upper()
        q = self.quotes.get(symbol)
        if q is None and ins.key_of(symbol):
            self.watch([symbol])
        return q

    def ensure(self, symbols) -> None:
        """Fetch quotes right away for symbols not yet known (and keep them watched)."""
        syms = [s.upper() for s in symbols]
        self.watch(syms)
        missing = {}
        for s in syms:
            if s not in self.quotes:
                k = ins.key_of(s)
                if k:
                    missing[k] = s
        if not missing or not client.has_token():
            return
        try:
            data = client.quotes(list(missing))
        except UpstoxError:
            return
        now = time.time()
        with self._lock:
            for k, q in data.items():
                s = missing.get(k)
                if s:
                    p = self._parse(s, k, q)
                    self.quotes[s] = p
                    self._tick(s, p, now)

    def tick_vars(self, symbol: str) -> dict:
        dq = self.tick_list(symbol)
        if not dq:
            return {}
        now, ltp, vol, _ = dq[-1]
        out = {"TICKQTY": (vol - dq[-2][2]) if len(dq) > 1 else 0}
        for name, secs in (("CHG1M", 60), ("CHG5M", 300)):
            base = None
            for t, p, *_ in reversed(dq):
                if now - t >= secs:
                    base = p
                    break
            if base is None and len(dq) > 1:
                base = dq[0][1]
            out[name] = (ltp / base - 1) * 100 if base else 0.0
        return out

    def change_over(self, symbol: str, secs: float) -> tuple[float | None, float]:
        """(% price change, volume traded) over the last `secs` seconds of recorded ticks."""
        dq = self.tick_list(symbol)
        if len(dq) < 2:
            return None, 0.0
        now, ltp, vol, _ = dq[-1]
        for t, p, v, _ in reversed(dq):
            if now - t >= secs:
                return ((ltp / p - 1) * 100 if p else None), vol - v
        t, p, v, _ = dq[0]
        return ((ltp / p - 1) * 100 if p else None), vol - v

    def status(self):
        return {
            "running": self.running, "polls": self.polls, "symbols": len(self.quotes),
            "last_poll": datetime.fromtimestamp(self.last_poll).strftime("%H:%M:%S") if self.last_poll else None,
            "last_error": self.last_error, "market_open": history.market_open(), "feed": self.feed.status(),
            "levels_loaded": self.levels_loaded, "levels_total": self.levels_total,
        }


engine = LiveEngine()
