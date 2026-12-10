"""Candles for any symbol and timeframe.

Sources, in order: Upstox v3 historical candles (cached on disk: daily per symbol, 1-minute per
symbol-month), today's 1-minute candles from the Upstox intraday endpoint (short TTL), the live
quote for the forming bar, and the local NSE data folder (daily CSVs) when Upstox is unavailable.
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import config, instruments as ins
from .upstox import client, UpstoxError

DAILY_DIR = config.CACHE_DIR / "daily"
MIN_DIR = config.CACHE_DIR / "intraday"
COLS = ["open", "high", "low", "close", "volume", "oi"]
SESSION_START = "09:15"
TF_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "25m": 25, "30m": 30, "60m": 60, "75m": 75, "125m": 125}
_today_cache: dict[str, tuple[float, pd.DataFrame]] = {}
_daily_mem: dict[str, tuple[float, pd.DataFrame]] = {}
_month_mem: dict[str, pd.DataFrame] = {}
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()
TODAY_TTL = 75.0


def _lock_for(k: str) -> threading.Lock:
    with _glock:
        if k not in _locks:
            _locks[k] = threading.Lock()
        return _locks[k]


def now_ist() -> datetime:
    return datetime.now(ins.IST).replace(tzinfo=None)


def market_open(t: datetime | None = None) -> bool:
    t = t or now_ist()
    if t.weekday() >= 5:
        return False
    return (t.hour, t.minute) >= (9, 15) and (t.hour, t.minute) < (15, 30)


def market_phase(t: datetime | None = None) -> str:
    """'pre-open' (09:00-09:15: indicative prices, no continuous trading), 'open' or 'closed'."""
    t = t or now_ist()
    if market_open(t):
        return "open"
    if t.weekday() < 5 and (9, 0) <= (t.hour, t.minute) < (9, 15):
        return "pre-open"
    return "closed"


def _to_df(candles: list) -> pd.DataFrame:
    if not candles:
        return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], name="time"))
    a = pd.DataFrame(candles, columns=["time", "open", "high", "low", "close", "volume", "oi"][: len(candles[0])])
    a["time"] = pd.to_datetime(a["time"].str.slice(0, 19))
    a = a.set_index("time").sort_index()
    a = a[~a.index.duplicated(keep="last")]
    for c in COLS:
        if c not in a:
            a[c] = 0.0
    return a[COLS].astype("float64")


def _safe(sym: str) -> str:
    return sym.replace(" ", "_").replace("&", "and").replace("/", "_").replace("|", "_")


# ---------------------------------------------------------------- daily
def _local_daily(symbol: str) -> pd.DataFrame | None:
    for folder in ["NIFTY 50", "NIFTY NEXT 50", "NIFTY MIDCAP 100", "NIFTY MIDCAP 150", "NIFTY SMALLCAP 250", "Nifty Bank", "Nifty IT", "Nifty Auto"]:
        p = config.NSE_DATA_DIR / "Equity" / folder / "1d" / f"{symbol}.csv"
        if p.exists():
            df = pd.read_csv(p)
            df["time"] = pd.to_datetime(df["Date"], format="%d/%m/%Y", errors="coerce")
            df = df.dropna(subset=["time"]).set_index("time").sort_index()
            df.columns = [c.lower() for c in df.columns]
            df["oi"] = 0.0
            return df[COLS].astype("float64")
    return None


def daily(symbol: str, years: float = 2.0, live: bool = True) -> pd.DataFrame:
    """Daily candles, oldest first, with today's forming bar from the live quote when the market is open."""
    symbol = symbol.upper()
    key = ins.key_of(symbol)
    path = DAILY_DIR / f"{_safe(symbol)}.parquet"
    today = now_ist().date()
    want_from = today - timedelta(days=int(years * 365) + 5)
    with _lock_for("d:" + symbol):
        mem = _daily_mem.get(symbol)
        if mem and time.time() - mem[0] < 1800 and mem[1].index.min().date() <= want_from + timedelta(days=10):
            df = mem[1]
        else:
            df = pd.read_parquet(path) if path.exists() else None
            last_needed = _last_session_before(today)
            stale = df is None or df.index.max().date() < last_needed or df.index.min().date() > want_from + timedelta(days=10)
            if stale and key and client.has_token():
                try:
                    frm = want_from if df is None or df.index.min().date() > want_from + timedelta(days=10) else df.index.max().date() - timedelta(days=5)
                    parts = []
                    end = today
                    while end > frm:
                        start = max(frm, end - timedelta(days=3650))
                        parts.append(_to_df(client.candles(key, "days", 1, end.isoformat(), start.isoformat())))
                        end = start - timedelta(days=1)
                    new = pd.concat(parts).sort_index() if parts else None
                    if new is not None and len(new):
                        new = new[new.index.date < today]  # today comes from the live quote
                        df = new if df is None else pd.concat([df, new])
                        df = df[~df.index.duplicated(keep="last")].sort_index()
                        df.to_parquet(path)
                except UpstoxError:
                    pass
            if df is None:
                df = _local_daily(symbol)
            if df is None:
                df = _to_df([])
            _daily_mem[symbol] = (time.time(), df)
    df = df[df.index.date >= want_from]
    if live:
        df = _append_live_daily(symbol, df)
    return df


def _last_session_before(d: date) -> date:
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _append_live_daily(symbol: str, df: pd.DataFrame) -> pd.DataFrame:
    from . import live

    q = live.engine.quote(symbol)
    if not q or not q.get("ltp"):
        return df
    t = q.get("time")
    day = pd.Timestamp((t or now_ist()).date())
    if len(df) and df.index[-1] >= day:
        return df
    if q.get("open") in (None, 0):
        return df
    row = pd.DataFrame([[q["open"], q["high"], q["low"], q["ltp"], q.get("volume") or 0, q.get("oi") or 0]], columns=COLS, index=pd.DatetimeIndex([day], name="time"))
    return pd.concat([df, row])


# ---------------------------------------------------------------- minutes
def _month_file(symbol: str, y: int, m: int):
    return MIN_DIR / _safe(symbol) / f"{y:04d}-{m:02d}.parquet"


def _load_month(symbol: str, key: str, y: int, m: int) -> pd.DataFrame:
    today = now_ist().date()
    mk = f"{symbol}:{y}-{m}"
    if mk in _month_mem:
        cached = _month_mem[mk]
        if (y, m) != (today.year, today.month) or (len(cached) and cached.attrs.get("day") == today.isoformat()):
            return cached
    p = _month_file(symbol, y, m)
    first = date(y, m, 1)
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    current = (y, m) == (today.year, today.month)
    df = None
    if p.exists():
        df = pd.read_parquet(p)
        fresh = not current or datetime.fromtimestamp(p.stat().st_mtime).date() == today
        if not fresh:
            df = None
    if df is None:
        if not client.has_token():
            df = _to_df([])
        else:
            to = min(last, today - timedelta(days=1))
            if to < first:
                df = _to_df([])
            else:
                try:
                    df = _to_df(client.candles(key, "minutes", 1, to.isoformat(), first.isoformat()))
                except UpstoxError:
                    df = _to_df([])
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(p)
    df.attrs["day"] = today.isoformat()
    _month_mem[mk] = df
    return df


def today_minutes(symbol: str, max_age: float = TODAY_TTL) -> pd.DataFrame:
    """Today's 1-minute candles: one REST fetch for the part of the day before the live feed
    started, then the feed's own 1-minute bars (no further requests while streaming)."""
    from . import live

    symbol = symbol.upper()
    key = ins.key_of(symbol)
    feed = live.engine.feed
    streaming = feed.connected and feed.connected_since > 0
    stream = live.engine.stream_minutes(symbol) if streaming else None
    c = _today_cache.get(symbol)
    covered = c is not None and streaming and c[0] >= feed.connected_since - 30 and stream is not None and len(stream)
    if c and (covered or time.time() - c[0] < max_age):
        df = c[1]
    else:
        df = _to_df([])
        if key and client.has_token():
            try:
                df = _to_df(client.intraday(key, "minutes", 1))
            except UpstoxError:
                df = c[1] if c else df
        _today_cache[symbol] = (time.time(), df)
    if stream is not None and len(stream):
        df = pd.concat([df, stream])
        df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def minutes(symbol: str, start: date, end: date | None = None, include_today: bool = True) -> pd.DataFrame:
    """1-minute candles between two dates (inclusive), oldest first."""
    symbol = symbol.upper()
    key = ins.key_of(symbol)
    if not key:
        return _to_df([])
    today = now_ist().date()
    end = end or today
    parts = []
    with _lock_for("m:" + symbol):
        y, m = start.year, start.month
        while (y, m) <= (end.year, end.month):
            parts.append(_load_month(symbol, key, y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if include_today and end >= today:
        parts.append(today_minutes(symbol))
    parts = [p for p in parts if len(p)]
    if not parts:
        return _to_df([])
    df = pd.concat(parts)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df[(df.index.date >= start) & (df.index.date <= end)]
    # regular session only
    hm = df.index.hour * 100 + df.index.minute
    return df[(hm >= 915) & (hm <= 1529)]


def sessions_back(n: int, end: date | None = None) -> date:
    d = end or now_ist().date()
    count = 0
    while count < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            count += 1
    return d


def resample(df: pd.DataFrame, rule_minutes: int) -> pd.DataFrame:
    """Resample 1-minute bars to N minutes, each session anchored at 09:15."""
    if not len(df) or rule_minutes == 1:
        return df
    days = df.index.normalize()
    offs = ((df.index - days) - pd.Timedelta(hours=9, minutes=15)) // pd.Timedelta(minutes=rule_minutes)
    bucket = days + pd.Timedelta(hours=9, minutes=15) + offs * pd.Timedelta(minutes=rule_minutes)
    g = df.groupby(bucket)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last(), "volume": g["volume"].sum(), "oi": g["oi"].last()})
    out.index.name = "time"
    return out


def bars(symbol: str, tf: str = "D", lookback: int = 300) -> pd.DataFrame:
    """Candles for a timeframe: 1m..125m, D, W, M. lookback = approximate bars wanted."""
    tf = tf.upper() if tf.upper() in ("D", "W", "M") else tf.lower()
    if tf in ("D", "W", "M"):
        yrs = {"D": max(1.2, lookback / 240), "W": max(2, lookback / 50), "M": max(5, lookback / 12)}[tf]
        d = daily(symbol, years=min(yrs, 25))
        if tf == "W":
            d = d.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum", "oi": "last"}).dropna(subset=["close"])
        elif tf == "M":
            d = d.resample("ME").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum", "oi": "last"}).dropna(subset=["close"])
        return d.tail(lookback)
    n = TF_MINUTES.get(tf, 5)
    per_day = max(1, 375 // n)
    days = min(60, max(2, int(np.ceil(lookback / per_day)) + 1))
    df = minutes(symbol, sessions_back(days))
    df = _append_live_minute(symbol, df)
    return resample(df, n).tail(lookback)


def _append_live_minute(symbol: str, df: pd.DataFrame) -> pd.DataFrame:
    """Add/extend the forming minute from the live quote, so scans see the latest price."""
    from . import live

    if not market_open():
        return df
    q = live.engine.quote(symbol)
    if not q or not q.get("ltp"):
        return df
    t = now_ist().replace(second=0, microsecond=0)
    ts = pd.Timestamp(t)
    ltp = q["ltp"]
    if len(df) and df.index[-1] == ts:
        df = df.copy()
        df.iloc[-1, df.columns.get_loc("high")] = max(df.iloc[-1]["high"], ltp)
        df.iloc[-1, df.columns.get_loc("low")] = min(df.iloc[-1]["low"], ltp)
        df.iloc[-1, df.columns.get_loc("close")] = ltp
        return df
    if len(df) and df.index[-1] > ts:
        return df
    fm = live.engine.forming_minute(symbol)  # the feed's 1-minute candle arrives only once the minute closes
    o, h, l, c, v = fm if fm else (ltp, ltp, ltp, ltp, 0.0)
    row = pd.DataFrame([[o, max(h, ltp), min(l, ltp), ltp, v, q.get("oi") or 0.0]], columns=COLS, index=pd.DatetimeIndex([ts], name="time"))
    return pd.concat([df, row])


def to_records(df: pd.DataFrame) -> list[dict]:
    """Candles as JSON rows with epoch seconds (IST wall-clock treated as UTC, as charts expect)."""
    if not len(df):
        return []
    t = (df.index.astype("int64") // 10**9).astype(int)
    out = []
    for i, (o, h, l, c, v) in enumerate(zip(df["open"].values, df["high"].values, df["low"].values, df["close"].values, df["volume"].values)):
        out.append({"time": int(t[i]), "open": round(float(o), 2), "high": round(float(h), 2), "low": round(float(l), 2), "close": round(float(c), 2), "volume": float(v)})
    return out
