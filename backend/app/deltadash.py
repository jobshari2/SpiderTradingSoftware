"""Delta Dash: 100 bullish/bearish checks in 8 buckets on 6 timeframes for every F&O underlying.

Each check returns +1 (bullish), -1 (bearish) or 0 on the last completed bar. Per timeframe the
bullish and bearish counts are summed; totals over the six timeframes rank the universe, and
sentiment % = bull / (bull + bear). Buckets (check counts): Momentum 23, Breadth 21,
Price action 17, Trend 12, Reversal 11, Data 8, Volatility 4, Volume 4.
"""
from __future__ import annotations

import json
import math
import threading
import time
import traceback

import numpy as np
import pandas as pd

from . import config, history, indicators as I, instruments as ins
from .live import engine
from .upstox import client
from .patterns import candle_patterns
from .intraday import numerical_signals
from .util import pmap, r2

TFS = ["D", "125m", "75m", "25m", "15m", "5m"]
BUCKETS = ["Momentum", "Breadth", "Price action", "Trend", "Reversal", "Data", "Volatility", "Volume"]
SESSIONS = 40
BARS = 400


def _v(s, k=0):
    try:
        x = float(s.iloc[-1 - k])
        return x
    except (IndexError, TypeError, ValueError):
        return math.nan


def sg(bull, bear) -> int:
    return 1 if bull else (-1 if bear else 0)


class F:
    """Indicator values for one symbol on one timeframe (computed lazily, cached)."""

    def __init__(self, df: pd.DataFrame, daily: pd.DataFrame, bench: pd.DataFrame | None, quote: dict | None, tf: str):
        self.df, self.daily, self.bench, self.q, self.tf = df, daily, bench, quote or {}, tf
        self._c = {}

    def s(self, name, *params, out=None):
        k = (name, params, out)
        if k not in self._c:
            self._c[k] = I.compute(self.df, name, list(params) if params else None, out)
        return self._c[k]

    @property
    def c(self):
        return self.df["close"]


def crossed(a: pd.Series, b, within=3, up=True) -> bool:
    b = b if isinstance(b, pd.Series) else pd.Series(b, index=a.index)
    x = (a > b) & (a.shift(1) <= b.shift(1)) if up else (a < b) & (a.shift(1) >= b.shift(1))
    return bool(x.iloc[-within:].any())


# ----------------------------------------------------------------------------- checks
def _session_day(f: F):
    t = f.q.get("time")
    return t.date() if t is not None else history.now_ist().date()


def _day_levels(f: F) -> dict:
    """Previous day / week / month levels and the current session's open/high/low/ltp."""
    if "_lv" in f._c:
        return f._c["_lv"]
    d = f.daily
    lv = {}
    sd = _session_day(f)
    hist = d[d.index.date < sd] if len(d) else d
    if len(hist) >= 2:
        prev = hist.iloc[-1]
        lv.update(pdh=prev["high"], pdl=prev["low"], pdc=prev["close"], pdc2=hist["close"].iloc[-2])
        p = (prev["high"] + prev["low"] + prev["close"]) / 3
        lv.update(pivot=p, r1=2 * p - prev["low"], s1=2 * p - prev["high"])
        sdt = pd.Timestamp(sd)
        wk = hist[hist.index < sdt - pd.Timedelta(days=sdt.weekday())]
        if len(wk):
            w = wk.resample("W-FRI").agg({"high": "max", "low": "min"}).dropna()
            lv.update(pwh=w["high"].iloc[-1], pwl=w["low"].iloc[-1])
        mm = hist[hist.index.to_period("M") < sdt.to_period("M")]
        if len(mm):
            m = mm.resample("ME").agg({"high": "max", "low": "min"}).dropna()
            lv.update(pmh=m["high"].iloc[-1], pml=m["low"].iloc[-1])
        q = f.q
        if q.get("open"):
            lv.update(t_open=q["open"], t_high=q["high"], t_low=q["low"], ltp=q["ltp"])
        else:
            cur = d[d.index.date == sd]
            if len(cur):
                r = cur.iloc[-1]
                lv.update(t_open=r["open"], t_high=r["high"], t_low=r["low"], ltp=r["close"])
    f._c["_lv"] = lv
    return lv


def _nr(f: F, n: int) -> int:
    df = f.df
    if len(df) < n + 2:
        return 0
    rng = (df["high"] - df["low"]).values
    prev_i = len(df) - 2
    if rng[prev_i] <= rng[prev_i - n + 1: prev_i + 1].min():
        c = df["close"].iloc[-1]
        return sg(c > df["high"].iloc[-2], c < df["low"].iloc[-2])
    return 0


def _bull_candle(f: F) -> int:
    if "_cp" not in f._c:
        f._c["_cp"] = candle_patterns(f.df.tail(30))
    p = f._c["_cp"]
    bull = any(bool(p[k].iloc[-1]) for k in ("HAMMER", "BULL_ENGULFING", "PIERCING_LINE", "MORNING_STAR", "BULL_HARAMI", "TWEEZER_BOTTOM", "INVERTED_HAMMER", "THREE_WHITE_SOLDIERS"))
    bear = any(bool(p[k].iloc[-1]) for k in ("SHOOTING_STAR", "BEAR_ENGULFING", "DARK_CLOUD_COVER", "EVENING_STAR", "BEAR_HARAMI", "TWEEZER_TOP", "HANGING_MAN", "THREE_BLACK_CROWS"))
    return sg(bull and not bear, bear and not bull)


def _divergence(f: F, look=10) -> int:
    c, r = f.c, f.s("RSI", 14)
    if len(c) < look * 2 + 2:
        return 0
    lo_now, lo_prev = c.iloc[-look:].min(), c.iloc[-2 * look:-look].min()
    hi_now, hi_prev = c.iloc[-look:].max(), c.iloc[-2 * look:-look].max()
    r_lo_now, r_lo_prev = r.iloc[-look:].min(), r.iloc[-2 * look:-look].min()
    r_hi_now, r_hi_prev = r.iloc[-look:].max(), r.iloc[-2 * look:-look].max()
    return sg(lo_now < lo_prev and r_lo_now > r_lo_prev and _v(r) < 50, hi_now > hi_prev and r_hi_now < r_hi_prev and _v(r) > 50)


def _numerical(f: F) -> int:
    sig = numerical_signals(f.df.tail(60), n=2)
    if not sig:
        return 0
    s = sig[-1]
    if len(f.df.tail(60)) - 1 - s["i"] > 6:
        return 0
    return 1 if s["bias"] == "bull" else -1


def _rs(f: F, n=20) -> tuple[float, float]:
    if f.bench is None or not len(f.bench) or len(f.c) < n + 1:
        return math.nan, math.nan
    b = f.bench["close"].reindex(f.c.index).ffill()
    ratio = f.c / b
    return _v(f.c) / _v(f.c, n) - _v(b) / _v(b, n), _v(ratio) - _v(ratio.rolling(10).mean())


def _fractal_break(f: F) -> int:
    up, dn = I.fractals(f.df, 2)
    hi = f.df["high"].where(up).shift(2).ffill()
    lo = f.df["low"].where(dn).shift(2).ffill()
    c = _v(f.c)
    return sg(c > _v(hi), c < _v(lo))


def _quote_checks(f: F):
    q = f.q
    return q


CHECKS: list[tuple[str, str, callable]] = [
    # ---------------- Momentum (23)
    ("Momentum", "RSI(14) above/below 50", lambda f: sg(_v(f.s("RSI", 14)) > 50, _v(f.s("RSI", 14)) < 50)),
    ("Momentum", "RSI(14) rising/falling", lambda f: sg(_v(f.s("RSI", 14)) > _v(f.s("RSI", 14), 1), _v(f.s("RSI", 14)) < _v(f.s("RSI", 14), 1))),
    ("Momentum", "RSI(14) > 60 / < 40", lambda f: sg(_v(f.s("RSI", 14)) > 60, _v(f.s("RSI", 14)) < 40)),
    ("Momentum", "MACD vs signal", lambda f: sg(_v(f.s("MACD", out="macd")) > _v(f.s("MACD", out="signal")), _v(f.s("MACD", out="macd")) < _v(f.s("MACD", out="signal")))),
    ("Momentum", "MACD above/below zero", lambda f: sg(_v(f.s("MACD", out="macd")) > 0, _v(f.s("MACD", out="macd")) < 0)),
    ("Momentum", "MACD histogram rising/falling", lambda f: sg(_v(f.s("MACD", out="hist")) > _v(f.s("MACD", out="hist"), 1), _v(f.s("MACD", out="hist")) < _v(f.s("MACD", out="hist"), 1))),
    ("Momentum", "Stochastic %K vs %D", lambda f: sg(_v(f.s("STOCH", out="k")) > _v(f.s("STOCH", out="d")), _v(f.s("STOCH", out="k")) < _v(f.s("STOCH", out="d")))),
    ("Momentum", "Stochastic %K above/below 50", lambda f: sg(_v(f.s("STOCH", out="k")) > 50, _v(f.s("STOCH", out="k")) < 50)),
    ("Momentum", "Stoch RSI %K vs %D", lambda f: sg(_v(f.s("STOCHRSI", out="k")) > _v(f.s("STOCHRSI", out="d")), _v(f.s("STOCHRSI", out="k")) < _v(f.s("STOCHRSI", out="d")))),
    ("Momentum", "CCI(20) above/below 0", lambda f: sg(_v(f.s("CCI", 20)) > 0, _v(f.s("CCI", 20)) < 0)),
    ("Momentum", "CCI(20) > 100 / < -100", lambda f: sg(_v(f.s("CCI", 20)) > 100, _v(f.s("CCI", 20)) < -100)),
    ("Momentum", "ROC(12) positive/negative", lambda f: sg(_v(f.s("ROC", 12)) > 0, _v(f.s("ROC", 12)) < 0)),
    ("Momentum", "Momentum(10) positive/negative", lambda f: sg(_v(f.s("MOM", 10)) > 0, _v(f.s("MOM", 10)) < 0)),
    ("Momentum", "Williams %R above/below -50", lambda f: sg(_v(f.s("WILLR", 14)) > -50, _v(f.s("WILLR", 14)) < -50)),
    ("Momentum", "Awesome oscillator above/below 0", lambda f: sg(_v(f.s("AO")) > 0, _v(f.s("AO")) < 0)),
    ("Momentum", "Awesome oscillator rising/falling", lambda f: sg(_v(f.s("AO")) > _v(f.s("AO"), 1), _v(f.s("AO")) < _v(f.s("AO"), 1))),
    ("Momentum", "TRIX above/below 0", lambda f: sg(_v(f.s("TRIX", 15)) > 0, _v(f.s("TRIX", 15)) < 0)),
    ("Momentum", "Ultimate oscillator above/below 50", lambda f: sg(_v(f.s("UO")) > 50, _v(f.s("UO")) < 50)),
    ("Momentum", "ADX > 20 with +DI / -DI leading", lambda f: sg(_v(f.s("ADX", 14, out="adx")) > 20 and _v(f.s("ADX", 14, out="plus_di")) > _v(f.s("ADX", 14, out="minus_di")), _v(f.s("ADX", 14, out="adx")) > 20 and _v(f.s("ADX", 14, out="plus_di")) < _v(f.s("ADX", 14, out="minus_di")))),
    ("Momentum", "+DI vs -DI", lambda f: sg(_v(f.s("ADX", 14, out="plus_di")) > _v(f.s("ADX", 14, out="minus_di")), _v(f.s("ADX", 14, out="plus_di")) < _v(f.s("ADX", 14, out="minus_di")))),
    ("Momentum", "Aroon up vs down", lambda f: sg(_v(f.s("AROON", 25, out="up")) > _v(f.s("AROON", 25, out="down")), _v(f.s("AROON", 25, out="up")) < _v(f.s("AROON", 25, out="down")))),
    ("Momentum", "Aroon oscillator > 50 / < -50", lambda f: sg(_v(f.s("AROON", 25, out="osc")) > 50, _v(f.s("AROON", 25, out="osc")) < -50)),
    ("Momentum", "ROC(5) positive/negative", lambda f: sg(_v(f.s("ROC", 5)) > 0, _v(f.s("ROC", 5)) < 0)),
    # ---------------- Breadth (21)
    ("Breadth", "Close vs Chande VIDYA", lambda f: sg(_v(f.c) > _v(f.s("VIDYA")), _v(f.c) < _v(f.s("VIDYA")))),
    ("Breadth", "VIDYA rising/falling", lambda f: sg(_v(f.s("VIDYA")) > _v(f.s("VIDYA"), 1), _v(f.s("VIDYA")) < _v(f.s("VIDYA"), 1))),
    ("Breadth", "Elder impulse green/red", lambda f: sg(_v(f.s("ELDER")) > 0, _v(f.s("ELDER")) < 0)),
    ("Breadth", "Elder impulse persistent (2 bars)", lambda f: sg(_v(f.s("ELDER")) > 0 and _v(f.s("ELDER"), 1) > 0, _v(f.s("ELDER")) < 0 and _v(f.s("ELDER"), 1) < 0)),
    ("Breadth", "Close beyond fractal chaos band", lambda f: sg(_v(f.c) > _v(f.s("FRACTAL_BANDS", out="upper")), _v(f.c) < _v(f.s("FRACTAL_BANDS", out="lower")))),
    ("Breadth", "Last fractal high/low broken", _fractal_break),
    ("Breadth", "RMO above/below 0", lambda f: sg(_v(f.s("RMO", out="rmo")) > 0, _v(f.s("RMO", out="rmo")) < 0)),
    ("Breadth", "RMO swing 1 vs swing 2", lambda f: sg(_v(f.s("RMO", out="swing1")) > _v(f.s("RMO", out="swing2")), _v(f.s("RMO", out="swing1")) < _v(f.s("RMO", out="swing2")))),
    ("Breadth", "RMO swing 2 vs swing 3", lambda f: sg(_v(f.s("RMO", out="swing2")) > _v(f.s("RMO", out="swing3")), _v(f.s("RMO", out="swing2")) < _v(f.s("RMO", out="swing3")))),
    ("Breadth", "RSI(7) above/below 50", lambda f: sg(_v(f.s("RSI", 7)) > 50, _v(f.s("RSI", 7)) < 50)),
    ("Breadth", "RSI(21) above/below 50", lambda f: sg(_v(f.s("RSI", 21)) > 50, _v(f.s("RSI", 21)) < 50)),
    ("Breadth", "RSI(14) vs its 9-bar average", lambda f: sg(_v(f.s("RSI", 14)) > _v(f.s("RSI", 14).rolling(9).mean()), _v(f.s("RSI", 14)) < _v(f.s("RSI", 14).rolling(9).mean()))),
    ("Breadth", "Swing: higher high & low / lower high & low", lambda f: sg(_v(f.df["high"]) > _v(f.df["high"], 1) and _v(f.df["low"]) > _v(f.df["low"], 1), _v(f.df["high"]) < _v(f.df["high"], 1) and _v(f.df["low"]) < _v(f.df["low"], 1))),
    ("Breadth", "3-bar swing breakout", lambda f: sg(_v(f.c) > f.df["high"].iloc[-4:-1].max(), _v(f.c) < f.df["low"].iloc[-4:-1].min())),
    ("Breadth", "Relative strength vs NIFTY (20 bars)", lambda f: sg(_rs(f)[0] > 0, _rs(f)[0] < 0)),
    ("Breadth", "Relative strength line vs its average", lambda f: sg(_rs(f)[1] > 0, _rs(f)[1] < 0)),
    ("Breadth", "Close vs 5 bars ago", lambda f: sg(_v(f.c) > _v(f.c, 5), _v(f.c) < _v(f.c, 5))),
    ("Breadth", "Close vs 10 bars ago", lambda f: sg(_v(f.c) > _v(f.c, 10), _v(f.c) < _v(f.c, 10))),
    ("Breadth", "Close vs 20 bars ago", lambda f: sg(_v(f.c) > _v(f.c, 20), _v(f.c) < _v(f.c, 20))),
    ("Breadth", "Up bars in last 10 > 5 / < 5", lambda f: sg((f.c.diff().iloc[-10:] > 0).sum() > 5, (f.c.diff().iloc[-10:] > 0).sum() < 5)),
    ("Breadth", "Close in upper / lower half of 20-bar range", lambda f: sg(_v(f.c) > (_v(f.s("HIGHEST", 20)) + _v(f.s("LOWEST", 20))) / 2, _v(f.c) < (_v(f.s("HIGHEST", 20)) + _v(f.s("LOWEST", 20))) / 2)),
    # ---------------- Price action (17)
    ("Price action", "Price vs previous day high/low", lambda f: sg(_v(f.c) > _day_levels(f).get("pdh", math.inf), _v(f.c) < _day_levels(f).get("pdl", -math.inf))),
    ("Price action", "Price vs previous week high/low", lambda f: sg(_v(f.c) > _day_levels(f).get("pwh", math.inf), _v(f.c) < _day_levels(f).get("pwl", -math.inf))),
    ("Price action", "Price vs previous month high/low", lambda f: sg(_v(f.c) > _day_levels(f).get("pmh", math.inf), _v(f.c) < _day_levels(f).get("pml", -math.inf))),
    ("Price action", "Open = Low / Open = High today", lambda f: sg(abs(_day_levels(f).get("t_open", 0) - _day_levels(f).get("t_low", -1)) <= _day_levels(f).get("t_open", 0) * 0.0005, abs(_day_levels(f).get("t_open", 0) - _day_levels(f).get("t_high", -1)) <= _day_levels(f).get("t_open", 0) * 0.0005)),
    ("Price action", "Close vs previous bar high/low", lambda f: sg(_v(f.c) > _v(f.df["high"], 1), _v(f.c) < _v(f.df["low"], 1))),
    ("Price action", "20-bar range breakout", lambda f: sg(_v(f.c) > f.df["high"].iloc[-21:-1].max(), _v(f.c) < f.df["low"].iloc[-21:-1].min())),
    ("Price action", "NR7 breakout", lambda f: _nr(f, 7)),
    ("Price action", "NR4 breakout", lambda f: _nr(f, 4)),
    ("Price action", "Close vs Parabolic SAR", lambda f: sg(_v(f.c) > _v(f.s("PSAR")), _v(f.c) < _v(f.s("PSAR")))),
    ("Price action", "Price vs daily pivot", lambda f: sg(_v(f.c) > _day_levels(f).get("pivot", math.inf), _v(f.c) < _day_levels(f).get("pivot", -math.inf))),
    ("Price action", "Price above R1 / below S1", lambda f: sg(_v(f.c) > _day_levels(f).get("r1", math.inf), _v(f.c) < _day_levels(f).get("s1", -math.inf))),
    ("Price action", "Close vs VWAP", lambda f: sg(_v(f.c) > _v(f.s("VWAP")), _v(f.c) < _v(f.s("VWAP")))),
    ("Price action", "Green / red bar", lambda f: sg(_v(f.c) > _v(f.df["open"]), _v(f.c) < _v(f.df["open"]))),
    ("Price action", "Close in top / bottom quarter of bar", lambda f: (lambda h, l, c: sg(h > l and (c - l) / (h - l) >= 0.75, h > l and (c - l) / (h - l) <= 0.25))(_v(f.df["high"]), _v(f.df["low"]), _v(f.c))),
    ("Price action", "Vortex +VI vs -VI", lambda f: sg(_v(f.s("VORTEX", out="plus")) > _v(f.s("VORTEX", out="minus")), _v(f.s("VORTEX", out="plus")) < _v(f.s("VORTEX", out="minus")))),
    ("Price action", "Price vs today's open", lambda f: sg(_v(f.c) > _day_levels(f).get("t_open", math.inf), _v(f.c) < _day_levels(f).get("t_open", -math.inf))),
    ("Price action", "Gap up above / gap down below previous day range", lambda f: sg(_day_levels(f).get("t_open", 0) > _day_levels(f).get("pdh", math.inf), _day_levels(f).get("t_open", math.inf) < _day_levels(f).get("pdl", -math.inf))),
    # ---------------- Trend (12)
    ("Trend", "Close vs Rainbow average", lambda f: sg(_v(f.c) > _v(f.s("RAINBOW")), _v(f.c) < _v(f.s("RAINBOW")))),
    ("Trend", "Hull MA rising/falling", lambda f: sg(_v(f.s("HMA", 20)) > _v(f.s("HMA", 20), 1), _v(f.s("HMA", 20)) < _v(f.s("HMA", 20), 1))),
    ("Trend", "Close vs Hull MA(20)", lambda f: sg(_v(f.c) > _v(f.s("HMA", 20)), _v(f.c) < _v(f.s("HMA", 20)))),
    ("Trend", "Close vs EMA(20)", lambda f: sg(_v(f.c) > _v(f.s("EMA", 20)), _v(f.c) < _v(f.s("EMA", 20)))),
    ("Trend", "EMA(20) vs EMA(50)", lambda f: sg(_v(f.s("EMA", 20)) > _v(f.s("EMA", 50)), _v(f.s("EMA", 20)) < _v(f.s("EMA", 50)))),
    ("Trend", "Close vs adaptive MA (KAMA)", lambda f: sg(_v(f.c) > _v(f.s("KAMA")), _v(f.c) < _v(f.s("KAMA")))),
    ("Trend", "KAMA rising/falling", lambda f: sg(_v(f.s("KAMA")) > _v(f.s("KAMA"), 1), _v(f.s("KAMA")) < _v(f.s("KAMA"), 1))),
    ("Trend", "MA 2 lines: SMA(10) vs SMA(20)", lambda f: sg(_v(f.s("SMA", 10)) > _v(f.s("SMA", 20)), _v(f.s("SMA", 10)) < _v(f.s("SMA", 20)))),
    ("Trend", "Close vs Ichimoku cloud", lambda f: (lambda a, b, c: sg(c > max(a, b), c < min(a, b)))(_v(f.s("ICHIMOKU", out="span_a")), _v(f.s("ICHIMOKU", out="span_b")), _v(f.c))),
    ("Trend", "Ichimoku tenkan vs kijun", lambda f: sg(_v(f.s("ICHIMOKU", out="tenkan")) > _v(f.s("ICHIMOKU", out="kijun")), _v(f.s("ICHIMOKU", out="tenkan")) < _v(f.s("ICHIMOKU", out="kijun")))),
    ("Trend", "Supertrend(10,3) direction", lambda f: sg(_v(f.s("SUPERTREND", out="direction")) > 0, _v(f.s("SUPERTREND", out="direction")) < 0)),
    ("Trend", "EMA(50) rising/falling", lambda f: sg(_v(f.s("EMA", 50)) > _v(f.s("EMA", 50), 3), _v(f.s("EMA", 50)) < _v(f.s("EMA", 50), 3))),
    # ---------------- Reversal (11)
    ("Reversal", "RSI oversold turning up / overbought turning down", lambda f: sg(min(_v(f.s("RSI", 14), 1), _v(f.s("RSI", 14), 2)) < 30 and _v(f.s("RSI", 14)) > _v(f.s("RSI", 14), 1), max(_v(f.s("RSI", 14), 1), _v(f.s("RSI", 14), 2)) > 70 and _v(f.s("RSI", 14)) < _v(f.s("RSI", 14), 1))),
    ("Reversal", "Stochastic cross in oversold / overbought", lambda f: sg(crossed(f.s("STOCH", out="k"), f.s("STOCH", out="d"), 3, True) and _v(f.s("STOCH", out="d")) < 30, crossed(f.s("STOCH", out="k"), f.s("STOCH", out="d"), 3, False) and _v(f.s("STOCH", out="d")) > 70)),
    ("Reversal", "Reversal candlestick pattern", _bull_candle),
    ("Reversal", "Bollinger band re-entry", lambda f: sg(_v(f.df["low"], 1) < _v(f.s("BB", out="lower"), 1) and _v(f.c) > _v(f.s("BB", out="lower")), _v(f.df["high"], 1) > _v(f.s("BB", out="upper"), 1) and _v(f.c) < _v(f.s("BB", out="upper")))),
    ("Reversal", "Williams %R leaves -80 / -20", lambda f: sg(crossed(f.s("WILLR", 14), -80, 3, True), crossed(f.s("WILLR", 14), -20, 3, False))),
    ("Reversal", "CCI crosses -100 up / +100 down", lambda f: sg(crossed(f.s("CCI", 20), -100, 3, True), crossed(f.s("CCI", 20), 100, 3, False))),
    ("Reversal", "MACD signal-line cross (3 bars)", lambda f: sg(crossed(f.s("MACD", out="macd"), f.s("MACD", out="signal"), 3, True), crossed(f.s("MACD", out="macd"), f.s("MACD", out="signal"), 3, False))),
    ("Reversal", "Parabolic SAR flip (3 bars)", lambda f: sg(crossed(f.c, f.s("PSAR"), 3, True), crossed(f.c, f.s("PSAR"), 3, False))),
    ("Reversal", "RSI divergence", _divergence),
    ("Reversal", "Supertrend flip (3 bars)", lambda f: (lambda d: sg((d.iloc[-3:] > 0).any() and (d.iloc[-4:-1] < 0).any() and d.iloc[-1] > 0, (d.iloc[-3:] < 0).any() and (d.iloc[-4:-1] > 0).any() and d.iloc[-1] < 0))(f.s("SUPERTREND", out="direction"))),
    ("Reversal", "Numerical analysis turning point", _numerical),
    # ---------------- Data (8) - live quote / derivatives data
    ("Data", "Day change positive/negative", lambda f: sg((f.q.get("chg_pct") or 0) > 0, (f.q.get("chg_pct") or 0) < 0)),
    ("Data", "LTP vs average traded price", lambda f: sg(f.q.get("atp") and f.q["ltp"] > f.q["atp"], f.q.get("atp") and f.q["ltp"] < f.q["atp"])),
    ("Data", "Total buy qty vs sell qty (1.2x)", lambda f: sg((f.q.get("tbq") or 0) > 1.2 * (f.q.get("tsq") or math.inf), (f.q.get("tsq") or 0) > 1.2 * (f.q.get("tbq") or math.inf))),
    ("Data", "Futures OI build-up (long / short)", lambda f: (lambda b: sg(b == "Long Build-up", b == "Short Build-up"))(_buildup(f))),
    ("Data", "Short covering / long unwinding", lambda f: (lambda b: sg(b == "Short Covering", b == "Long Unwinding"))(_buildup(f))),
    ("Data", "Futures premium / discount", lambda f: (lambda p: sg(p is not None and p > 0, p is not None and p < 0))(_premium(f))),
    ("Data", "Volume pace vs 20-day average (up / down day)", lambda f: (lambda r: sg(r > 1.2 and (f.q.get("chg_pct") or 0) > 0, r > 1.2 and (f.q.get("chg_pct") or 0) < 0))(_vol_pace(f))),
    ("Data", "Two-day close up / down", lambda f: (lambda lv: sg(lv.get("ltp", 0) > lv.get("pdc", math.inf) and lv.get("pdc", 0) > _pclose2(f), lv.get("ltp", math.inf) < lv.get("pdc", 0) and lv.get("pdc", math.inf) < _pclose2(f)))(_day_levels(f))),
    # ---------------- Volatility (4)
    ("Volatility", "Close outside Bollinger band", lambda f: sg(_v(f.c) > _v(f.s("BB", out="upper")), _v(f.c) < _v(f.s("BB", out="lower")))),
    ("Volatility", "Bollinger width expanding with trend", lambda f: (lambda exp: sg(exp and _v(f.c) > _v(f.s("BB", out="middle")), exp and _v(f.c) < _v(f.s("BB", out="middle"))))(_v(f.s("BB", out="width")) > _v(f.s("BB", out="width"), 5))),
    ("Volatility", "ATR expanding with trend", lambda f: (lambda exp: sg(exp and _v(f.c) > _v(f.s("EMA", 20)), exp and _v(f.c) < _v(f.s("EMA", 20))))(_v(f.s("ATR", 14)) > _v(f.s("ATR", 14), 5))),
    ("Volatility", "Close outside Keltner channel", lambda f: sg(_v(f.c) > _v(f.s("KELTNER", out="upper")), _v(f.c) < _v(f.s("KELTNER", out="lower")))),
    # ---------------- Volume (4)
    ("Volume", "MFI above/below 50", lambda f: sg(_v(f.s("MFI", 14)) > 50, _v(f.s("MFI", 14)) < 50)),
    ("Volume", "Volume oscillator rising on green / red bar", lambda f: sg(_v(f.s("VOLOSC")) > 0 and _v(f.c) > _v(f.df["open"]), _v(f.s("VOLOSC")) > 0 and _v(f.c) < _v(f.df["open"]))),
    ("Volume", "OBV vs its 20-bar average", lambda f: sg(_v(f.s("OBV")) > _v(f.s("OBV").rolling(20).mean()), _v(f.s("OBV")) < _v(f.s("OBV").rolling(20).mean()))),
    ("Volume", "Chaikin money flow positive/negative", lambda f: sg(_v(f.s("CMF", 20)) > 0, _v(f.s("CMF", 20)) < 0)),
]
assert len(CHECKS) == 100, len(CHECKS)
BUCKET_SIZES = {b: sum(1 for c in CHECKS if c[0] == b) for b in BUCKETS}


def _buildup(f: F):
    from . import derivatives

    return derivatives.buildup_of(f.q.get("symbol", ""))


def _premium(f: F):
    from . import derivatives

    return derivatives.premium_of(f.q.get("symbol", ""))


def _pclose2(f: F):
    return _day_levels(f).get("pdc2", math.nan)


def _vol_pace(f: F) -> float:
    d = f.daily
    q = f.q
    if not len(d) or not q.get("volume"):
        return 0.0
    hist = d[d.index.date < _session_day(f)]
    avg = float(hist["volume"].tail(20).mean()) if len(hist) else 0
    if not avg:
        return 0.0
    t = history.now_ist()
    mins = (t.hour * 60 + t.minute) - 555
    frac = min(1.0, max(0.05, mins / 375)) if history.market_open() else 1.0
    return q["volume"] / (avg * frac)


# ----------------------------------------------------------------------------- evaluation
def _completed(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    if tf == "D" or not len(df) or not history.market_open():
        return df
    mins = history.TF_MINUTES[tf]
    now = pd.Timestamp(history.now_ist())
    end = df.index[-1] + pd.Timedelta(minutes=mins)
    return df.iloc[:-1] if end > now else df


def evaluate_symbol(symbol: str, bench_frames: dict | None = None, detail: bool = False) -> dict | None:
    m = history.minutes(symbol, history.sessions_back(SESSIONS))
    m = history._append_live_minute(symbol, m)
    daily = history.daily(symbol, years=1.5)
    q = engine.quote(symbol) or {}
    if len(daily) < 60:
        return None
    frames = {}
    for tf in TFS:
        if tf == "D":
            frames[tf] = daily.tail(BARS)
        else:
            frames[tf] = _completed(history.resample(m, history.TF_MINUTES[tf]), tf).tail(BARS) if len(m) else pd.DataFrame()
    res = {"symbol": symbol, "tf": {}, "buckets": {b: {"bull": 0, "bear": 0} for b in BUCKETS}}
    matrix = {}
    bull_t = bear_t = 0
    for tf in TFS:
        df = frames[tf]
        if df is None or len(df) < 30:
            res["tf"][tf] = {"bull": 0, "bear": 0, "na": True}
            continue
        f = F(df, daily, (bench_frames or {}).get(tf), q, tf)
        b_cnt = s_cnt = 0
        for bucket, name, fn in CHECKS:
            try:
                v = int(fn(f))
            except Exception:
                v = 0
            if v > 0:
                b_cnt += 1
                res["buckets"][bucket]["bull"] += 1
            elif v < 0:
                s_cnt += 1
                res["buckets"][bucket]["bear"] += 1
            if detail:
                matrix.setdefault(name, {"bucket": bucket})[tf] = v
        res["tf"][tf] = {"bull": b_cnt, "bear": s_cnt}
        bull_t += b_cnt
        bear_t += s_cnt
    ltp = q.get("ltp") or float(daily["close"].iloc[-1])
    res.update({"ltp": r2(ltp), "chg_pct": r2(q.get("chg_pct")) if q.get("chg_pct") is not None else None, "bull": bull_t, "bear": bear_t,
                "net": bull_t - bear_t, "sentiment": r2(bull_t / (bull_t + bear_t) * 100, 1) if (bull_t + bear_t) else None,
                "fno": symbol in ins.U.futures, "index": ins.is_index(symbol)})
    if detail:
        res["checks"] = [{"name": k, **v} for k, v in matrix.items()]
    return res


class DeltaDash:
    CACHE = config.CACHE_DIR / "deltadash.json"

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.checks: dict[str, list] = {}  # per-symbol check matrix from the last refresh (drill-down)
        self.updated = 0.0
        self.running = False
        self.progress = (0, 0)
        self.last_error = ""
        self._lock = threading.Lock()
        try:  # show the last table immediately after a restart; the loop refreshes it when stale
            c = json.loads(self.CACHE.read_text())
            self.rows, self.checks, self.updated = c["rows"], c.get("checks", {}), float(c["updated"])
        except (OSError, ValueError, KeyError):
            pass

    def _save(self):
        try:
            self.CACHE.write_text(json.dumps({"rows": self.rows, "checks": self.checks, "updated": self.updated}, default=float))
        except (OSError, TypeError, ValueError):
            traceback.print_exc()

    def detail(self, symbol: str) -> dict | None:
        if symbol in self.rows and symbol in self.checks:
            return {**self.rows[symbol], "checks": self.checks[symbol], "cached": True}
        return evaluate_symbol(symbol, self.bench(), detail=True)

    def universe(self) -> list[str]:
        return [s for s in ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"] if s in ins.U.indices] + list(ins.U.fno_stocks)

    def bench(self) -> dict:
        m = history.minutes("NIFTY", history.sessions_back(SESSIONS))
        d = history.daily("NIFTY", years=1.5)
        out = {"D": d.tail(BARS)}
        for tf in TFS[1:]:
            out[tf] = history.resample(m, history.TF_MINUTES[tf]).tail(BARS) if len(m) else None
        return out

    def refresh(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            self.running = True
            syms = self.universe()
            self.progress = (0, len(syms))
            with client.background():
                bench = self.bench()
            done = 0

            def one(s):
                with client.background():
                    return evaluate_symbol(s, bench, detail=True)

            for i in range(0, len(syms), 16):
                chunk = syms[i:i + 16]
                for s, r in pmap(one, chunk):
                    if r:
                        self.checks[s] = r.pop("checks", [])
                        self.rows[s] = r
                done += len(chunk)
                self.progress = (done, len(syms))
                self._save()
            self.updated = time.time()
            self.last_error = ""
            self._save()
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            self.running = False
            self._lock.release()

    def loop(self):
        while True:
            try:
                if ins.U.loaded_at:
                    stale = time.time() - self.updated > (90 if history.market_open() else 3600)
                    if stale:
                        self.refresh()
            except Exception:
                traceback.print_exc()
            time.sleep(15)

    def start(self):
        threading.Thread(target=self.loop, name="deltadash", daemon=True).start()

    def table(self, group: str | None = None, sort: str = "net") -> dict:
        rows = list(self.rows.values())
        if group:
            members = set(ins.group_symbols(group))
            rows = [r for r in rows if r["symbol"] in members]
        # refresh LTP / change from live quotes
        out = []
        for r in rows:
            q = engine.quotes.get(r["symbol"])
            r = dict(r)
            if q:
                r["ltp"], r["chg_pct"] = r2(q["ltp"]), r2(q["chg_pct"])
            out.append(r)
        key = {"net": lambda r: r["net"], "bull": lambda r: r["bull"], "bear": lambda r: r["bear"], "sentiment": lambda r: r["sentiment"] or 0}.get(sort, lambda r: r["net"])
        out.sort(key=key, reverse=True)
        return {"rows": out, "updated": time.strftime("%H:%M:%S", time.localtime(self.updated)) if self.updated else None, "running": self.running,
                "progress": list(self.progress), "timeframes": TFS, "buckets": BUCKETS, "bucket_sizes": BUCKET_SIZES, "max_per_tf": len(CHECKS), "last_error": self.last_error}


dash = DeltaDash()


def check_catalog() -> list[dict]:
    return [{"bucket": b, "name": n} for b, n, _ in CHECKS]
