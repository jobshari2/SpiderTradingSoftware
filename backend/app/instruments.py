"""Instrument master (Upstox NSE.json.gz, refreshed daily) and the symbol universes the app works on."""
from __future__ import annotations

import gzip
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

import requests

from . import config, nse
from .upstox import UA

IST = timezone(timedelta(hours=5, minutes=30))
MASTER_FILE = config.CACHE_DIR / "NSE.json.gz"

# Index symbols used across the app -> Upstox index key name
INDEX_KEYS = {
    "NIFTY": "Nifty 50",
    "BANKNIFTY": "Nifty Bank",
    "FINNIFTY": "Nifty Fin Service",
    "MIDCPNIFTY": "NIFTY MID SELECT",
    "NIFTYNXT50": "Nifty Next 50",
    "INDIAVIX": "India VIX",
    "NIFTY IT": "Nifty IT",
    "NIFTY AUTO": "Nifty Auto",
    "NIFTY PHARMA": "Nifty Pharma",
    "NIFTY FMCG": "Nifty FMCG",
    "NIFTY METAL": "Nifty Metal",
    "NIFTY REALTY": "Nifty Realty",
    "NIFTY MEDIA": "Nifty Media",
    "NIFTY PSU BANK": "Nifty PSU Bank",
    "NIFTY PVT BANK": "Nifty Pvt Bank",
    "NIFTY ENERGY": "Nifty Energy",
    "NIFTY INFRA": "Nifty Infra",
    "NIFTY OIL & GAS": "Nifty Oil and Gas",
    "NIFTY HEALTHCARE": "NIFTY HEALTHCARE",
    "NIFTY CONSR DURBL": "NIFTY CONSR DURBL",
    "NIFTY COMMODITIES": "Nifty Commodities",
    "NIFTY CPSE": "Nifty CPSE",
    "NIFTY MIDCAP 100": "NIFTY MIDCAP 100",
    "NIFTY SMLCAP 100": "NIFTY SMLCAP 100",
    "NIFTY 500": "Nifty 500",
}
FNO_INDICES = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]
SECTOR_INDICES = [k for k in INDEX_KEYS if k.startswith("NIFTY ") and k not in ("NIFTY 500", "NIFTY MIDCAP 100", "NIFTY SMLCAP 100")]
# Sector index -> constituent list file in nse.INDEX_FILES
SECTOR_CONSTITUENTS = {
    "NIFTY IT": "NIFTY IT", "NIFTY AUTO": "NIFTY AUTO", "NIFTY PHARMA": "NIFTY PHARMA", "NIFTY FMCG": "NIFTY FMCG",
    "NIFTY METAL": "NIFTY METAL", "NIFTY REALTY": "NIFTY REALTY", "NIFTY MEDIA": "NIFTY MEDIA", "NIFTY PSU BANK": "NIFTY PSU BANK",
    "NIFTY PVT BANK": "NIFTY PRIVATE BANK", "NIFTY ENERGY": "NIFTY ENERGY", "NIFTY OIL & GAS": "NIFTY OIL & GAS",
    "NIFTY HEALTHCARE": "NIFTY HEALTHCARE", "NIFTY CONSR DURBL": "NIFTY CONSUMER DURABLES", "NIFTY INFRA": "NIFTY INFRA",
    "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FIN SERVICE", "NIFTY CPSE": "NIFTY CPSE", "NIFTY COMMODITIES": "NIFTY COMMODITIES",
}


@dataclass
class Universe:
    loaded_at: float = 0
    equities: dict = field(default_factory=dict)  # symbol -> {key, name, isin}
    by_key: dict = field(default_factory=dict)  # instrument_key -> symbol (equities, indices, futures)
    indices: dict = field(default_factory=dict)  # symbol -> key
    futures: dict = field(default_factory=dict)  # underlying symbol -> [ {key, expiry(date str), lot, symbol} ] sorted
    options: dict = field(default_factory=dict)  # underlying -> {expiry: {strike: {"CE": key, "PE": key}}}
    lots: dict = field(default_factory=dict)  # underlying -> lot size
    fno_stocks: list = field(default_factory=list)
    groups: dict = field(default_factory=dict)  # group name -> [symbols]
    industry: dict = field(default_factory=dict)  # symbol -> industry (Nifty 500 list)
    names: dict = field(default_factory=dict)


U = Universe()
_lock = threading.Lock()


def _download_master() -> list:
    fresh = MASTER_FILE.exists() and datetime.fromtimestamp(MASTER_FILE.stat().st_mtime, IST).date() == datetime.now(IST).date()
    if not fresh:
        try:
            r = requests.get("https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz", headers={"User-Agent": UA}, timeout=60)
            if r.status_code == 200 and len(r.content) > 100000:
                MASTER_FILE.write_bytes(r.content)
        except requests.RequestException:
            pass
    if not MASTER_FILE.exists():
        raise RuntimeError("Cannot download the Upstox instrument master")
    return json.loads(gzip.decompress(MASTER_FILE.read_bytes()))


def _exp(ms) -> str:
    return datetime.fromtimestamp(ms / 1000, IST).date().isoformat()


def load(force: bool = False) -> Universe:
    global U
    with _lock:
        if U.loaded_at and not force and time.time() - U.loaded_at < 6 * 3600:
            return U
        rows = _download_master()
        u = Universe()
        today = datetime.now(IST).date().isoformat()
        idx_by_name = {}
        for x in rows:
            seg, typ = x.get("segment"), x.get("instrument_type")
            if seg == "NSE_EQ" and typ in ("EQ", "BE"):
                sym = x["trading_symbol"]
                if typ == "BE" and sym in u.equities:
                    continue
                u.equities[sym] = {"key": x["instrument_key"], "name": x.get("name", sym), "isin": x.get("isin")}
            elif seg == "NSE_INDEX":
                idx_by_name[x.get("name", "").upper()] = x["instrument_key"]
                idx_by_name[x["instrument_key"].split("|", 1)[1].upper()] = x["instrument_key"]
        for sym, name in INDEX_KEYS.items():
            k = idx_by_name.get(name.upper())
            if k:
                u.indices[sym] = k
        eq_by_key = {v["key"]: s for s, v in u.equities.items()}
        idx_by_key = {v: s for s, v in u.indices.items()}
        for x in rows:
            if x.get("segment") != "NSE_FO":
                continue
            exp = _exp(x["expiry"]) if x.get("expiry") else None
            if not exp or exp < today:
                continue
            ukey = x.get("underlying_key", "")
            und = eq_by_key.get(ukey) or idx_by_key.get(ukey) or x.get("underlying_symbol")
            typ = x.get("instrument_type")
            if typ == "FUT":
                u.futures.setdefault(und, []).append({"key": x["instrument_key"], "expiry": exp, "lot": x.get("lot_size"), "symbol": x.get("trading_symbol")})
                u.lots[und] = x.get("lot_size")
            elif typ in ("CE", "PE"):
                u.options.setdefault(und, {}).setdefault(exp, {}).setdefault(float(x.get("strike_price", 0)), {})[typ] = x["instrument_key"]
                u.lots.setdefault(und, x.get("lot_size"))
        for v in u.futures.values():
            v.sort(key=lambda c: c["expiry"])
        u.fno_stocks = sorted(s for s in u.futures if s in u.equities)
        u.by_key.update(eq_by_key)
        u.by_key.update(idx_by_key)
        for und, cs in u.futures.items():
            for i, c in enumerate(cs):
                u.by_key[c["key"]] = f"{und} FUT{i + 1}"
        u.names = {s: v["name"] for s, v in u.equities.items()}
        # groups
        u.groups["F&O STOCKS"] = list(u.fno_stocks)
        u.groups["F&O INDICES"] = [s for s in FNO_INDICES if s in u.indices]
        for g in ("NIFTY 50", "NIFTY NEXT 50", "NIFTY BANK", "NIFTY 500", "NIFTY MIDCAP 100"):
            df = nse.index_constituents(g)
            if len(df):
                u.groups[g] = [s for s in df["Symbol"].astype(str).str.strip() if s in u.equities]
                if g == "NIFTY 500" and "Industry" in df.columns:
                    u.industry = dict(zip(df["Symbol"].astype(str).str.strip(), df["Industry"].astype(str).str.strip()))
        if "NIFTY 50" not in u.groups:
            u.groups["NIFTY 50"] = u.fno_stocks[:50]
        # industry groups from the Nifty 500 list, F&O stocks only (Spider's "sector groups")
        for sym, ind in u.industry.items():
            if sym in u.fno_stocks:
                u.groups.setdefault("IND: " + ind, []).append(sym)
        u.loaded_at = time.time()
        U = u
        return U


_sector_cache: dict = {}


def sector_members(sector: str) -> list[str]:
    if sector in _sector_cache:
        return _sector_cache[sector]
    f = SECTOR_CONSTITUENTS.get(sector)
    out = []
    if f:
        df = nse.index_constituents(f)
        if len(df):
            out = [s for s in df["Symbol"].astype(str).str.strip() if s in U.equities]
    if U.equities:  # don't cache an empty answer from before the instrument list loaded
        _sector_cache[sector] = out
    return out


def all_sector_members() -> list[str]:
    """Union of every sector index's constituents (so the heat-map counts cover non-F&O members)."""
    seen: dict[str, None] = {}
    for sec in SECTOR_CONSTITUENTS:
        try:
            for m in sector_members(sec):
                seen[m] = None
        except Exception:  # network/cache miss: skip this sector for now
            pass
    return list(seen)


def option_symbol(und: str, expiry: str, strike: float, typ: str) -> str:
    k = int(strike) if float(strike).is_integer() else strike
    return f"{und} {expiry} {k} {typ}"


def atm_option(und: str, spot: float, typ: str, offset: int = 0, expiry_index: int = 0) -> dict | None:
    """Option `offset` strikes away from ATM (positive = higher strike) for the n-th expiry."""
    exps = expiries(und)
    if not exps or expiry_index >= len(exps):
        return None
    exp = exps[expiry_index]
    chain = U.options[und.upper()][exp]
    strikes = sorted(k for k, v in chain.items() if typ in v)
    if not strikes:
        return None
    i = min(range(len(strikes)), key=lambda j: abs(strikes[j] - spot))
    i = min(max(i + offset, 0), len(strikes) - 1)
    k = strikes[i]
    return {"symbol": option_symbol(und, exp, k, typ), "key": chain[k][typ], "strike": k, "expiry": exp, "type": typ, "lot": U.lots.get(und.upper())}


def key_of(symbol: str) -> str | None:
    s = symbol.upper().strip()
    if s in U.indices:
        return U.indices[s]
    if s in U.equities:
        return U.equities[s]["key"]
    if s.endswith(" CE") or s.endswith(" PE"):
        try:
            und, exp, strike, typ = s.rsplit(" ", 3)
            return U.options[und][exp][float(strike)][typ]
        except (KeyError, ValueError):
            return None
    if s.endswith(" FUT") or " FUT" in s:
        und, _, n = s.partition(" FUT")
        cs = U.futures.get(und.strip(), [])
        i = int(n or 1) - 1
        return cs[i]["key"] if 0 <= i < len(cs) else None
    return None


def is_index(symbol: str) -> bool:
    return symbol.upper() in U.indices


def search(q: str, limit: int = 20) -> list[dict]:
    q = q.upper().strip()
    out = []
    for s, k in U.indices.items():
        if q in s:
            out.append({"symbol": s, "name": s, "type": "INDEX"})
    for s, v in U.equities.items():
        if s.startswith(q) or (len(q) > 2 and q in v["name"].upper()):
            out.append({"symbol": s, "name": v["name"], "type": "EQ", "fno": s in U.futures})
        if len(out) >= limit * 3:
            break
    for und in U.futures:
        if und.startswith(q):
            out.append({"symbol": f"{und} FUT1", "name": f"{und} near-month future", "type": "FUT"})
    out.sort(key=lambda r: (r["symbol"] != q, not r["symbol"].startswith(q), r["type"] != "INDEX", len(r["symbol"])))
    return out[:limit]


def group_symbols(group: str) -> list[str]:
    from . import store

    g = group.upper().strip()
    for name, syms in U.groups.items():
        if name.upper() == g:
            return list(syms)
    custom = store.get_groups()
    for name, syms in custom.items():
        if name.upper() == g:
            return list(syms)
    if g in U.indices:
        return sector_members(g)
    return []


def list_groups() -> list[str]:
    from . import store

    base = ["F&O STOCKS", "NIFTY 50", "NIFTY NEXT 50", "NIFTY BANK", "NIFTY MIDCAP 100", "NIFTY 500", "F&O INDICES"]
    return [g for g in base if g in U.groups] + sorted(store.get_groups().keys()) + sorted(g for g in U.groups if g.startswith("IND: "))


def expiries(underlying: str) -> list[str]:
    return sorted(U.options.get(underlying.upper(), {}).keys())
