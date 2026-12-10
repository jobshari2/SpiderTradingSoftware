"""Indicator library. Every function takes an OHLCV DataFrame and returns a Series or a dict of Series
aligned to it. REGISTRY describes them for the condition builder (params, outputs, overlay or pane)."""
from __future__ import annotations

import numpy as np
import pandas as pd


# ------------------------------------------------------------------ helpers
def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(int(n), min_periods=int(n)).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=int(n), adjust=False, min_periods=int(n)).mean()


def rma(s: pd.Series, n: int) -> pd.Series:  # Wilder
    return s.ewm(alpha=1.0 / int(n), adjust=False, min_periods=int(n)).mean()


def wma(s: pd.Series, n: int) -> pd.Series:
    n = int(n)
    w = np.arange(1, n + 1, dtype=float)
    return s.rolling(n, min_periods=n).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)


def tr(df):
    pc = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)


def atr(df, n=14):
    return rma(tr(df), n)


# ------------------------------------------------------------------ trend / MAs
def ind_sma(df, period=20, source="close"):
    return sma(df[source], period)


def ind_ema(df, period=20, source="close"):
    return ema(df[source], period)


def ind_wma(df, period=20):
    return wma(df["close"], period)


def ind_hma(df, period=20):
    n = int(period)
    return wma(2 * wma(df["close"], max(1, n // 2)) - wma(df["close"], n), max(1, int(np.sqrt(n))))


def ind_dema(df, period=20):
    e = ema(df["close"], period)
    return 2 * e - ema(e, period)


def ind_tema(df, period=20):
    e1 = ema(df["close"], period)
    e2 = ema(e1, period)
    return 3 * e1 - 3 * e2 + ema(e2, period)


def ind_kama(df, period=10, fast=2, slow=30):
    c = df["close"].values.astype(float)
    n = int(period)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return pd.Series(out, index=df.index)
    fsc, ssc = 2 / (fast + 1), 2 / (slow + 1)
    out[n - 1] = c[n - 1]
    for i in range(n, len(c)):
        change = abs(c[i] - c[i - n])
        vol = np.sum(np.abs(np.diff(c[i - n : i + 1])))
        er = change / vol if vol else 0
        sc = (er * (fsc - ssc) + ssc) ** 2
        out[i] = out[i - 1] + sc * (c[i] - out[i - 1])
    return pd.Series(out, index=df.index)


def ind_vidya(df, period=14, cmo_period=9):
    c = df["close"]
    d = c.diff()
    up = d.clip(lower=0).rolling(int(cmo_period)).sum()
    dn = (-d.clip(upper=0)).rolling(int(cmo_period)).sum()
    cmo = ((up - dn) / (up + dn).replace(0, np.nan)).abs().fillna(0).values
    alpha = 2 / (int(period) + 1)
    cv = c.values.astype(float)
    out = np.full(len(cv), np.nan)
    start = int(cmo_period)
    if len(cv) > start:
        out[start] = cv[start]
        for i in range(start + 1, len(cv)):
            k = alpha * cmo[i]
            out[i] = k * cv[i] + (1 - k) * out[i - 1]
    return pd.Series(out, index=df.index)


def ind_rainbow(df, depth=10):
    """Rainbow average: mean of 10 recursively smoothed 2-period SMAs (Mel Widner)."""
    s = df["close"]
    layers = []
    for _ in range(int(depth)):
        s = sma(s, 2)
        layers.append(s)
    return sum(layers) / len(layers)


def ind_vwap(df):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.normalize()
    v = df["volume"].replace(0, np.nan)
    if v.isna().all():  # indices have no volume: fall back to a cumulative typical-price average
        return tp.groupby(day).expanding().mean().reset_index(level=0, drop=True)
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vv = df["volume"].groupby(day).cumsum().replace(0, np.nan)
    return pv / vv


def ind_supertrend(df, period=10, multiplier=3.0):
    a = atr(df, period).values
    hl2 = ((df["high"] + df["low"]) / 2).values
    c = df["close"].values
    n = len(c)
    ub, lb = hl2 + multiplier * a, hl2 - multiplier * a
    st = np.full(n, np.nan)
    d = np.zeros(n)
    fub, flb = ub.copy(), lb.copy()
    for i in range(1, n):
        if np.isnan(a[i]):
            continue
        fub[i] = ub[i] if (np.isnan(fub[i - 1]) or ub[i] < fub[i - 1] or c[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (np.isnan(flb[i - 1]) or lb[i] > flb[i - 1] or c[i - 1] < flb[i - 1]) else flb[i - 1]
        if d[i - 1] == 0:
            d[i] = 1 if c[i] > fub[i] else -1
        elif d[i - 1] == 1:
            d[i] = -1 if c[i] < flb[i] else 1
        else:
            d[i] = 1 if c[i] > fub[i] else -1
        st[i] = flb[i] if d[i] == 1 else fub[i]
    return {"value": pd.Series(st, index=df.index), "direction": pd.Series(d, index=df.index)}


def ind_psar(df, step=0.02, maximum=0.2):
    h, l = df["high"].values, df["low"].values
    n = len(h)
    sar = np.full(n, np.nan)
    if n < 3:
        return pd.Series(sar, index=df.index)
    bull, af, ep = True, step, h[0]
    sar[0] = l[0]
    for i in range(1, n):
        prev = sar[i - 1]
        s = prev + af * (ep - prev)
        if bull:
            s = min(s, l[i - 1], l[i - 2] if i > 1 else l[i - 1])
            if l[i] < s:
                bull, s, ep, af = False, ep, l[i], step
            elif h[i] > ep:
                ep, af = h[i], min(af + step, maximum)
        else:
            s = max(s, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > s:
                bull, s, ep, af = True, ep, h[i], step
            elif l[i] < ep:
                ep, af = l[i], min(af + step, maximum)
        sar[i] = s
    return pd.Series(sar, index=df.index)


def ind_bb(df, period=20, stddev=2.0):
    m = sma(df["close"], period)
    sd = df["close"].rolling(int(period)).std(ddof=0)
    up, lo = m + stddev * sd, m - stddev * sd
    return {"upper": up, "middle": m, "lower": lo, "width": (up - lo) / m * 100, "pctb": (df["close"] - lo) / (up - lo)}


def ind_keltner(df, period=20, multiplier=2.0, atr_period=10):
    m = ema(df["close"], period)
    a = atr(df, atr_period)
    return {"upper": m + multiplier * a, "middle": m, "lower": m - multiplier * a}


def ind_donchian(df, period=20):
    up = df["high"].rolling(int(period)).max()
    lo = df["low"].rolling(int(period)).min()
    return {"upper": up, "lower": lo, "middle": (up + lo) / 2}


def ind_ichimoku(df, tenkan=9, kijun=26, senkou=52):
    def mid(n):
        return (df["high"].rolling(n).max() + df["low"].rolling(n).min()) / 2

    t, k = mid(int(tenkan)), mid(int(kijun))
    return {"tenkan": t, "kijun": k, "span_a": ((t + k) / 2).shift(int(kijun)), "span_b": mid(int(senkou)).shift(int(kijun))}


# ------------------------------------------------------------------ oscillators
def ind_rsi(df, period=14, source="close"):
    d = df[source].diff()
    g = rma(d.clip(lower=0), period)
    l_ = rma(-d.clip(upper=0), period)
    rs = g / l_.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(g.notna())


def ind_stoch(df, k=14, d=3, smooth=3):
    lo = df["low"].rolling(int(k)).min()
    hi = df["high"].rolling(int(k)).max()
    raw = 100 * (df["close"] - lo) / (hi - lo).replace(0, np.nan)
    kk = sma(raw, smooth)
    return {"k": kk, "d": sma(kk, d)}


def ind_stochrsi(df, rsi_period=14, stoch_period=14, k=3, d=3):
    r = ind_rsi(df, rsi_period)
    lo, hi = r.rolling(int(stoch_period)).min(), r.rolling(int(stoch_period)).max()
    raw = 100 * (r - lo) / (hi - lo).replace(0, np.nan)
    kk = sma(raw, k)
    return {"k": kk, "d": sma(kk, d)}


def ind_willr(df, period=14):
    hi = df["high"].rolling(int(period)).max()
    lo = df["low"].rolling(int(period)).min()
    return -100 * (hi - df["close"]) / (hi - lo).replace(0, np.nan)


def ind_cci(df, period=20):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    m = sma(tp, period)
    md = tp.rolling(int(period)).apply(lambda x: np.mean(np.abs(x - x.mean())), raw=True)
    return (tp - m) / (0.015 * md.replace(0, np.nan))


def ind_macd(df, fast=12, slow=26, signal=9):
    m = ema(df["close"], fast) - ema(df["close"], slow)
    s = ema(m, signal)
    return {"macd": m, "signal": s, "hist": m - s}


def ind_adx(df, period=14):
    up = df["high"].diff()
    dn = -df["low"].diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    a = atr(df, period)
    pdi = 100 * rma(pdm, period) / a.replace(0, np.nan)
    ndi = 100 * rma(ndm, period) / a.replace(0, np.nan)
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    return {"adx": rma(dx, period), "plus_di": pdi, "minus_di": ndi}


def ind_atr(df, period=14):
    return atr(df, period)


def ind_roc(df, period=12):
    return 100 * (df["close"] / df["close"].shift(int(period)) - 1)


def ind_mom(df, period=10):
    return df["close"] - df["close"].shift(int(period))


def ind_mfi(df, period=14):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    mf = tp * df["volume"]
    pos = mf.where(tp > tp.shift(1), 0.0).rolling(int(period)).sum()
    neg = mf.where(tp < tp.shift(1), 0.0).rolling(int(period)).sum()
    return 100 - 100 / (1 + pos / neg.replace(0, np.nan))


def ind_obv(df):
    return (np.sign(df["close"].diff()).fillna(0) * df["volume"]).cumsum()


def ind_cmf(df, period=20):
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    mfm = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng
    return (mfm * df["volume"]).rolling(int(period)).sum() / df["volume"].rolling(int(period)).sum().replace(0, np.nan)


def ind_aroon(df, period=25):
    n = int(period)
    up = df["high"].rolling(n + 1).apply(lambda x: 100 * np.argmax(x) / n, raw=True)
    dn = df["low"].rolling(n + 1).apply(lambda x: 100 * np.argmin(x) / n, raw=True)
    return {"up": up, "down": dn, "osc": up - dn}


def ind_trix(df, period=15):
    e = ema(ema(ema(df["close"], period), period), period)
    return 100 * e.pct_change()


def ind_uo(df, p1=7, p2=14, p3=28):
    pc = df["close"].shift(1)
    bp = df["close"] - pd.concat([df["low"], pc], axis=1).min(axis=1)
    t = tr(df)

    def avg(n):
        return bp.rolling(n).sum() / t.rolling(n).sum().replace(0, np.nan)

    return 100 * (4 * avg(int(p1)) + 2 * avg(int(p2)) + avg(int(p3))) / 7


def ind_ao(df, fast=5, slow=34):
    hl2 = (df["high"] + df["low"]) / 2
    return sma(hl2, fast) - sma(hl2, slow)


def ind_vortex(df, period=14):
    n = int(period)
    vmp = (df["high"] - df["low"].shift(1)).abs().rolling(n).sum()
    vmm = (df["low"] - df["high"].shift(1)).abs().rolling(n).sum()
    t = tr(df).rolling(n).sum().replace(0, np.nan)
    return {"plus": vmp / t, "minus": vmm / t}


def ind_elder(df, period=13):
    e = ema(df["close"], period)
    h = ind_macd(df)["hist"]
    up = (e.diff() > 0) & (h.diff() > 0)
    dn = (e.diff() < 0) & (h.diff() < 0)
    return pd.Series(np.where(up, 1, np.where(dn, -1, 0)), index=df.index, dtype=float)


def ind_volosc(df, fast=5, slow=10):
    s = ema(df["volume"], slow).replace(0, np.nan)
    return 100 * (ema(df["volume"], fast) - s) / s


def ind_chaikin(df, fast=3, slow=10):
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    ad = (((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng * df["volume"]).fillna(0).cumsum()
    return ema(ad, fast) - ema(ad, slow)


def ind_rmo(df):
    """Rahul Mohindar Oscillator (swing trade 1 and its 81-period EMA)."""
    c = df["close"]
    s, layers = c, []
    for _ in range(10):
        s = sma(s, 2)
        layers.append(s)
    avg = sum(layers) / 10
    rng = (c.rolling(10).max() - c.rolling(10).min()).replace(0, np.nan)
    st1 = 100 * (c - avg) / rng
    return {"rmo": ema(st1, 81), "swing1": st1, "swing2": ema(st1, 30), "swing3": ema(ema(st1, 30), 30)}


def fractals(df, n=2):
    h, l = df["high"], df["low"]
    up = pd.Series(True, index=df.index)
    dn = pd.Series(True, index=df.index)
    for k in range(1, n + 1):
        up &= (h > h.shift(k)) & (h > h.shift(-k))
        dn &= (l < l.shift(k)) & (l < l.shift(-k))
    return up.fillna(False), dn.fillna(False)


def ind_fractal_bands(df, n=2):
    """Fractal chaos bands: last confirmed fractal high / low (confirmed n bars later, no look-ahead)."""
    up, dn = fractals(df, n)
    hi = df["high"].where(up).shift(n).ffill()
    lo = df["low"].where(dn).shift(n).ffill()
    return {"upper": hi, "lower": lo}


def ind_highest(df, period=20, source="high"):
    return df[source].rolling(int(period)).max()


def ind_lowest(df, period=20, source="low"):
    return df[source].rolling(int(period)).min()


def ind_volsma(df, period=20):
    return sma(df["volume"], period)


def ind_change(df, period=1):
    return 100 * (df["close"] / df["close"].shift(int(period)) - 1)


def ind_relvol(df, period=20):
    return df["volume"] / sma(df["volume"], period).shift(1).replace(0, np.nan)


def _day_groups(df):
    return df.index.normalize()


def ind_prevday(df):
    """Previous session high/low/close/open and today's running open/high/low (intraday frames)."""
    day = _day_groups(df)
    g = df.groupby(day)
    d = pd.DataFrame({"h": g["high"].max(), "l": g["low"].min(), "c": g["close"].last(), "o": g["open"].first()})
    prev = d.shift(1)
    out = {"pdh": prev["h"].reindex(day).values, "pdl": prev["l"].reindex(day).values, "pdc": prev["c"].reindex(day).values}
    out = {k: pd.Series(v, index=df.index) for k, v in out.items()}
    out["day_open"] = pd.Series(d["o"].reindex(day).values, index=df.index)
    out["day_high"] = df["high"].groupby(day).cummax()
    out["day_low"] = df["low"].groupby(day).cummin()
    return out


def ind_orb(df, minutes=15):
    """Opening range high/low of each session (first N minutes from 09:15), known once the range is complete."""
    day = _day_groups(df)
    mins = (df.index - day).total_seconds() / 60 - 555  # minutes since 09:15
    inrange = mins < int(minutes)
    hi = df["high"].where(inrange).groupby(day).transform("max")
    lo = df["low"].where(inrange).groupby(day).transform("min")
    done = ~inrange
    return {"high": hi.where(done), "low": lo.where(done)}


def heikin_ashi(df):
    ha = pd.DataFrame(index=df.index)
    ha["close"] = (df["open"] + df["high"] + df["low"] + df["close"]) / 4
    o = np.zeros(len(df))
    if len(df):
        o[0] = (df["open"].iloc[0] + df["close"].iloc[0]) / 2
        hc = ha["close"].values
        for i in range(1, len(df)):
            o[i] = (o[i - 1] + hc[i - 1]) / 2
    ha["open"] = o
    ha["high"] = pd.concat([df["high"], ha["open"], ha["close"]], axis=1).max(axis=1)
    ha["low"] = pd.concat([df["low"], ha["open"], ha["close"]], axis=1).min(axis=1)
    ha["volume"] = df["volume"]
    ha["oi"] = df.get("oi", 0)
    return ha[["open", "high", "low", "close", "volume", "oi"]]


# ------------------------------------------------------------------ registry
def P(name, default, label=None):
    return {"name": name, "default": default, "label": label or name}


REGISTRY: dict[str, dict] = {
    "PRICE": {"fn": None, "label": "Price field", "params": [], "outputs": ["close", "open", "high", "low", "volume", "oi", "hl2", "typical"], "pane": "overlay"},
    "SMA": {"fn": ind_sma, "label": "Simple MA", "params": [P("period", 20)], "pane": "overlay"},
    "EMA": {"fn": ind_ema, "label": "Exponential MA", "params": [P("period", 20)], "pane": "overlay"},
    "WMA": {"fn": ind_wma, "label": "Weighted MA", "params": [P("period", 20)], "pane": "overlay"},
    "HMA": {"fn": ind_hma, "label": "Hull MA", "params": [P("period", 20)], "pane": "overlay"},
    "DEMA": {"fn": ind_dema, "label": "Double EMA", "params": [P("period", 20)], "pane": "overlay"},
    "TEMA": {"fn": ind_tema, "label": "Triple EMA", "params": [P("period", 20)], "pane": "overlay"},
    "KAMA": {"fn": ind_kama, "label": "Kaufman adaptive MA", "params": [P("period", 10), P("fast", 2), P("slow", 30)], "pane": "overlay"},
    "VIDYA": {"fn": ind_vidya, "label": "Chande VIDYA", "params": [P("period", 14), P("cmo_period", 9)], "pane": "overlay"},
    "RAINBOW": {"fn": ind_rainbow, "label": "Rainbow average", "params": [P("depth", 10)], "pane": "overlay"},
    "VWAP": {"fn": ind_vwap, "label": "VWAP (session)", "params": [], "pane": "overlay"},
    "SUPERTREND": {"fn": ind_supertrend, "label": "Supertrend", "params": [P("period", 10), P("multiplier", 3.0)], "outputs": ["value", "direction"], "pane": "overlay"},
    "PSAR": {"fn": ind_psar, "label": "Parabolic SAR", "params": [P("step", 0.02), P("maximum", 0.2)], "pane": "overlay"},
    "BB": {"fn": ind_bb, "label": "Bollinger Bands", "params": [P("period", 20), P("stddev", 2.0)], "outputs": ["upper", "middle", "lower", "width", "pctb"], "pane": "overlay"},
    "KELTNER": {"fn": ind_keltner, "label": "Keltner Channel", "params": [P("period", 20), P("multiplier", 2.0), P("atr_period", 10)], "outputs": ["upper", "middle", "lower"], "pane": "overlay"},
    "DONCHIAN": {"fn": ind_donchian, "label": "Donchian Channel", "params": [P("period", 20)], "outputs": ["upper", "lower", "middle"], "pane": "overlay"},
    "ICHIMOKU": {"fn": ind_ichimoku, "label": "Ichimoku", "params": [P("tenkan", 9), P("kijun", 26), P("senkou", 52)], "outputs": ["tenkan", "kijun", "span_a", "span_b"], "pane": "overlay"},
    "FRACTAL_BANDS": {"fn": ind_fractal_bands, "label": "Fractal chaos bands", "params": [P("n", 2)], "outputs": ["upper", "lower"], "pane": "overlay"},
    "HIGHEST": {"fn": ind_highest, "label": "Highest high (N)", "params": [P("period", 20)], "pane": "overlay"},
    "LOWEST": {"fn": ind_lowest, "label": "Lowest low (N)", "params": [P("period", 20)], "pane": "overlay"},
    "PREVDAY": {"fn": ind_prevday, "label": "Previous day / day levels", "params": [], "outputs": ["pdh", "pdl", "pdc", "day_open", "day_high", "day_low"], "pane": "overlay"},
    "ORB": {"fn": ind_orb, "label": "Opening range", "params": [P("minutes", 15)], "outputs": ["high", "low"], "pane": "overlay"},
    "RSI": {"fn": ind_rsi, "label": "RSI", "params": [P("period", 14)], "pane": "sub"},
    "STOCH": {"fn": ind_stoch, "label": "Stochastic", "params": [P("k", 14), P("d", 3), P("smooth", 3)], "outputs": ["k", "d"], "pane": "sub"},
    "STOCHRSI": {"fn": ind_stochrsi, "label": "Stochastic RSI", "params": [P("rsi_period", 14), P("stoch_period", 14), P("k", 3), P("d", 3)], "outputs": ["k", "d"], "pane": "sub"},
    "WILLR": {"fn": ind_willr, "label": "Williams %R", "params": [P("period", 14)], "pane": "sub"},
    "CCI": {"fn": ind_cci, "label": "CCI", "params": [P("period", 20)], "pane": "sub"},
    "MACD": {"fn": ind_macd, "label": "MACD", "params": [P("fast", 12), P("slow", 26), P("signal", 9)], "outputs": ["macd", "signal", "hist"], "pane": "sub"},
    "ADX": {"fn": ind_adx, "label": "ADX / DMI", "params": [P("period", 14)], "outputs": ["adx", "plus_di", "minus_di"], "pane": "sub"},
    "ATR": {"fn": ind_atr, "label": "ATR", "params": [P("period", 14)], "pane": "sub"},
    "ROC": {"fn": ind_roc, "label": "Rate of change %", "params": [P("period", 12)], "pane": "sub"},
    "MOM": {"fn": ind_mom, "label": "Momentum", "params": [P("period", 10)], "pane": "sub"},
    "CHANGE": {"fn": ind_change, "label": "% change over N bars", "params": [P("period", 1)], "pane": "sub"},
    "MFI": {"fn": ind_mfi, "label": "Money Flow Index", "params": [P("period", 14)], "pane": "sub"},
    "OBV": {"fn": ind_obv, "label": "On-balance volume", "params": [], "pane": "sub"},
    "CMF": {"fn": ind_cmf, "label": "Chaikin money flow", "params": [P("period", 20)], "pane": "sub"},
    "CHAIKIN": {"fn": ind_chaikin, "label": "Chaikin oscillator", "params": [P("fast", 3), P("slow", 10)], "pane": "sub"},
    "AROON": {"fn": ind_aroon, "label": "Aroon", "params": [P("period", 25)], "outputs": ["up", "down", "osc"], "pane": "sub"},
    "TRIX": {"fn": ind_trix, "label": "TRIX", "params": [P("period", 15)], "pane": "sub"},
    "UO": {"fn": ind_uo, "label": "Ultimate oscillator", "params": [P("p1", 7), P("p2", 14), P("p3", 28)], "pane": "sub"},
    "AO": {"fn": ind_ao, "label": "Awesome oscillator", "params": [P("fast", 5), P("slow", 34)], "pane": "sub"},
    "VORTEX": {"fn": ind_vortex, "label": "Vortex", "params": [P("period", 14)], "outputs": ["plus", "minus"], "pane": "sub"},
    "ELDER": {"fn": ind_elder, "label": "Elder impulse (+1/0/-1)", "params": [P("period", 13)], "pane": "sub"},
    "RMO": {"fn": ind_rmo, "label": "Rahul Mohindar osc.", "params": [], "outputs": ["rmo", "swing1", "swing2", "swing3"], "pane": "sub"},
    "VOLOSC": {"fn": ind_volosc, "label": "Volume oscillator %", "params": [P("fast", 5), P("slow", 10)], "pane": "sub"},
    "VOLSMA": {"fn": ind_volsma, "label": "Volume SMA", "params": [P("period", 20)], "pane": "sub"},
    "RELVOL": {"fn": ind_relvol, "label": "Relative volume (x avg)", "params": [P("period", 20)], "pane": "sub"},
}


def compute(df: pd.DataFrame, name: str, params: list | dict | None = None, output: str | None = None) -> pd.Series:
    name = name.upper()
    spec = REGISTRY.get(name)
    if spec is None:
        raise ValueError(f"Unknown indicator {name}")
    if name == "PRICE":
        out = (output or "close").lower()
        if out == "hl2":
            return (df["high"] + df["low"]) / 2
        if out == "typical":
            return (df["high"] + df["low"] + df["close"]) / 3
        return df[out]
    kwargs = {}
    plist = spec["params"]
    if isinstance(params, dict):
        kwargs = {k: v for k, v in params.items() if any(p["name"] == k for p in plist)}
    elif params:
        for p, v in zip(plist, params):
            if v is not None and v != "":
                kwargs[p["name"]] = type(p["default"])(v)
    res = spec["fn"](df, **kwargs)
    if isinstance(res, dict):
        key = output or spec.get("outputs", [next(iter(res))])[0]
        return res[key]
    return res


def catalog() -> list[dict]:
    return [{"name": k, "label": v["label"], "params": v["params"], "outputs": v.get("outputs", ["value"]), "pane": v["pane"]} for k, v in REGISTRY.items()]
