"""Files from the NSE archives and niftyindices.com: bhav copy with delivery, bulk/block deals,
index constituents, 52-week high/low. Everything is cached under backend/data/cache/nse."""
from __future__ import annotations

import io
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from . import config
from .upstox import UA

NSE_DIR = config.CACHE_DIR / "nse"
_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/"})


def _fetch(url: str, cache: Path, max_age: float | None) -> bytes | None:
    if cache.exists() and (max_age is None or time.time() - cache.stat().st_mtime < max_age):
        return cache.read_bytes()
    try:
        r = _session.get(url, timeout=25)
        if r.status_code == 200 and len(r.content) > 50 and b"<html" not in r.content[:200].lower():
            cache.write_bytes(r.content)
            return r.content
    except requests.RequestException:
        pass
    return cache.read_bytes() if cache.exists() else None


# ---------------- index constituents ----------------
INDEX_FILES = {
    "NIFTY 50": "ind_nifty50list.csv",
    "NIFTY NEXT 50": "ind_niftynext50list.csv",
    "NIFTY 500": "ind_nifty500list.csv",
    "NIFTY BANK": "ind_niftybanklist.csv",
    "NIFTY IT": "ind_niftyitlist.csv",
    "NIFTY AUTO": "ind_niftyautolist.csv",
    "NIFTY PHARMA": "ind_niftypharmalist.csv",
    "NIFTY FMCG": "ind_niftyfmcglist.csv",
    "NIFTY METAL": "ind_niftymetallist.csv",
    "NIFTY REALTY": "ind_niftyrealtylist.csv",
    "NIFTY MEDIA": "ind_niftymedialist.csv",
    "NIFTY PSU BANK": "ind_niftypsubanklist.csv",
    "NIFTY PRIVATE BANK": "ind_nifty_privatebanklist.csv",
    "NIFTY FIN SERVICE": "ind_niftyfinancelist.csv",
    "NIFTY ENERGY": "ind_niftyenergylist.csv",
    "NIFTY OIL & GAS": "ind_niftyoilgaslist.csv",
    "NIFTY HEALTHCARE": "ind_niftyhealthcarelist.csv",
    "NIFTY CONSUMER DURABLES": "ind_niftyconsumerdurableslist.csv",
    "NIFTY INFRA": "ind_niftyinfralist.csv",
    "NIFTY MIDCAP 100": "ind_niftymidcap100list.csv",
    "NIFTY CPSE": "ind_niftycpselist.csv",
    "NIFTY COMMODITIES": "ind_niftycommoditieslist.csv",
}


def index_constituents(name: str) -> pd.DataFrame:
    f = INDEX_FILES.get(name.upper())
    if not f:
        return pd.DataFrame(columns=["Symbol", "Industry", "Company Name"])
    raw = _fetch(f"https://nsearchives.nseindia.com/content/indices/{f}", NSE_DIR / f, 7 * 86400)
    if raw is None:
        raw = _fetch(f"https://www.niftyindices.com/IndexConstituent/{f}", NSE_DIR / f, 7 * 86400)
    if raw is None:
        return pd.DataFrame(columns=["Symbol", "Industry", "Company Name"])
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    return df


# ---------------- bhav copy with delivery ----------------
def _trading_days_back(n: int, end: date | None = None) -> list[date]:
    d = end or date.today()
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def bhavcopy(day: date) -> pd.DataFrame | None:
    s = day.strftime("%d%m%Y")
    cache = NSE_DIR / f"sec_bhavdata_full_{s}.csv"
    max_age = None if day < date.today() else 1800
    raw = _fetch(f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{s}.csv", cache, max_age)
    if raw is None:
        return None
    df = pd.read_csv(io.BytesIO(raw), skipinitialspace=True)
    df.columns = [c.strip() for c in df.columns]
    df = df[df["SERIES"].astype(str).str.strip().isin(["EQ", "BE", "BZ", "SM", "ST"])].copy()
    for c in ["PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "LAST_PRICE", "CLOSE_PRICE", "AVG_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS", "NO_OF_TRADES", "DELIV_QTY", "DELIV_PER"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df["DATE"] = day.isoformat()
    return df


def recent_bhavcopies(n: int = 20) -> list[pd.DataFrame]:
    out = []
    for d in _trading_days_back(n + 8):
        df = bhavcopy(d)
        if df is not None and len(df):
            out.append(df)
        if len(out) >= n:
            break
    return out


def delivery_report(n_avg: int = 20) -> dict:
    days = recent_bhavcopies(n_avg + 1)
    if not days:
        return {"date": None, "rows": []}
    today = days[0]
    hist = pd.concat(days[1:]) if len(days) > 1 else today.iloc[0:0]
    agg = hist.groupby("SYMBOL").agg(avg_deliv_per=("DELIV_PER", "mean"), avg_qty=("TTL_TRD_QNTY", "mean"), avg_deliv_qty=("DELIV_QTY", "mean"))
    t = today.set_index("SYMBOL").join(agg, how="left")
    t["chg_pct"] = (t["CLOSE_PRICE"] / t["PREV_CLOSE"] - 1) * 100
    t["deliv_ratio"] = t["DELIV_PER"] / t["avg_deliv_per"]
    t["vol_ratio"] = t["TTL_TRD_QNTY"] / t["avg_qty"]
    t["deliv_qty_ratio"] = t["DELIV_QTY"] / t["avg_deliv_qty"]
    t = t.replace([float("inf"), -float("inf")], None)
    rows = []
    for sym, r in t.iterrows():
        rows.append(
            {
                "symbol": sym,
                "series": str(r["SERIES"]).strip(),
                "close": r["CLOSE_PRICE"],
                "chg_pct": _r(r["chg_pct"]),
                "volume": _i(r["TTL_TRD_QNTY"]),
                "turnover_lacs": _r(r["TURNOVER_LACS"]),
                "trades": _i(r["NO_OF_TRADES"]),
                "deliv_qty": _i(r["DELIV_QTY"]),
                "deliv_per": _r(r["DELIV_PER"]),
                "avg_deliv_per": _r(r["avg_deliv_per"]),
                "deliv_ratio": _r(r["deliv_ratio"]),
                "vol_ratio": _r(r["vol_ratio"]),
                "deliv_qty_ratio": _r(r["deliv_qty_ratio"]),
                "high": r["HIGH_PRICE"],
                "low": r["LOW_PRICE"],
                "open": r["OPEN_PRICE"],
                "prev_close": r["PREV_CLOSE"],
            }
        )
    return {"date": today["DATE"].iloc[0], "days_used": len(days), "rows": rows}


def _r(x, n=2):
    try:
        if x is None or pd.isna(x):
            return None
        return round(float(x), n)
    except (TypeError, ValueError):
        return None


def _i(x):
    try:
        if x is None or pd.isna(x):
            return None
        return int(x)
    except (TypeError, ValueError):
        return None


# ---------------- 52 week high / low ----------------
def week52() -> pd.DataFrame:
    for d in _trading_days_back(6):
        s = d.strftime("%d%m%Y")
        raw = _fetch(f"https://nsearchives.nseindia.com/content/CM_52_wk_High_low_{s}.csv", NSE_DIR / f"52wk_{s}.csv", None if d < date.today() else 3600)
        if raw:
            lines = raw.decode("utf-8", "ignore").splitlines()
            start = next((i for i, l in enumerate(lines) if l.upper().startswith('"SYMBOL') or l.upper().startswith("SYMBOL")), None)
            if start is None:
                continue
            df = pd.read_csv(io.StringIO("\n".join(lines[start:])))
            df.columns = [c.strip().upper().replace('"', "") for c in df.columns]
            df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
            df["DATE"] = d.isoformat()
            return df
    return pd.DataFrame()


# ---------------- bulk & block deals ----------------
def deals() -> dict:
    out = {}
    for kind in ("bulk", "block"):
        raw = _fetch(f"https://nsearchives.nseindia.com/content/equities/{kind}.csv", NSE_DIR / f"{kind}_{date.today().isoformat()}.csv", 1800)
        if raw is None:
            out[kind] = []
            continue
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        rows = []
        for _, r in df.iterrows():
            try:
                rows.append(
                    {
                        "date": str(r.get("Date", "")).strip(),
                        "symbol": str(r.get("Symbol", "")).strip(),
                        "name": str(r.get("Security Name", "")).strip(),
                        "client": str(r.get("Client Name", "")).strip(),
                        "side": str(r.get("Buy/Sell", "")).strip().upper(),
                        "qty": int(float(str(r.get("Quantity Traded", "0")).replace(",", ""))),
                        "price": float(str(r.get("Trade Price / Wght. Avg. Price", "0")).replace(",", "")),
                        "kind": kind,
                    }
                )
            except (TypeError, ValueError):
                continue
        out[kind] = rows
    return out


def past_deals(days: int = 30) -> list[dict]:
    """Deals from the dated daily copies kept in the cache (one file per day fetched)."""
    rows = []
    for f in sorted(NSE_DIR.glob("bulk_*.csv")) + sorted(NSE_DIR.glob("block_*.csv")):
        try:
            d = datetime.strptime(f.stem.split("_", 1)[1], "%Y-%m-%d").date()
        except ValueError:
            continue
        if (date.today() - d).days > days:
            continue
        df = pd.read_csv(f)
        df.columns = [c.strip() for c in df.columns]
        kind = f.stem.split("_")[0]
        for _, r in df.iterrows():
            try:
                rows.append({"date": str(r["Date"]).strip(), "symbol": str(r["Symbol"]).strip(), "client": str(r["Client Name"]).strip(),
                             "side": str(r["Buy/Sell"]).strip().upper(), "qty": int(float(str(r["Quantity Traded"]).replace(",", ""))),
                             "price": float(str(r["Trade Price / Wght. Avg. Price"]).replace(",", "")), "kind": kind})
            except (KeyError, TypeError, ValueError):
                continue
    seen, out = set(), []
    for r in rows:
        k = (r["date"], r["symbol"], r["client"], r["side"], r["qty"], r["price"], r["kind"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out
