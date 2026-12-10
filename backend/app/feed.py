"""Upstox Market Data Feed V3 (WebSocket + protobuf) without generated code.

The feed streams full quotes (LTP, day OHLC, the forming 1-minute bar, ATP, volume, OI, buy/sell
quantity, best bid/ask) for every subscribed instrument, with no REST rate limit. A small
hand-written protobuf reader decodes only the messages we need (see MarketDataFeed.proto).
"""
from __future__ import annotations

import json
import struct
import threading
import time
import traceback

import requests
import websocket

from .upstox import BASE, UA, client

AUTHORIZE = BASE + "/v3/feed/market-data-feed/authorize"


# ------------------------------------------------------------------ protobuf wire format
def _varint(b: bytes, i: int):
    shift = result = 0
    while True:
        c = b[i]
        i += 1
        result |= (c & 0x7F) << shift
        if not c & 0x80:
            return result, i
        shift += 7


def fields(b: bytes) -> dict[int, list]:
    out: dict[int, list] = {}
    i, n = 0, len(b)
    while i < n:
        tag, i = _varint(b, i)
        num, wt = tag >> 3, tag & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            v = b[i:i + 8]
            i += 8
        elif wt == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]
            i += ln
        elif wt == 5:
            v = b[i:i + 4]
            i += 4
        else:
            raise ValueError(f"unsupported wire type {wt}")
        out.setdefault(num, []).append(v)
    return out


def _d(f, k):  # double
    v = f.get(k)
    return struct.unpack("<d", v[-1])[0] if v else None


def _i(f, k):  # int64 varint (non-negative here)
    v = f.get(k)
    return v[-1] if v else None


def _s(f, k):
    v = f.get(k)
    return v[-1].decode() if v else None


def _m(f, k):
    v = f.get(k)
    return fields(v[-1]) if v else None


def _ltpc(f):
    if f is None:
        return None
    return {"ltp": _d(f, 1), "ltt": _i(f, 2), "ltq": _i(f, 3), "cp": _d(f, 4)}


def _ohlc_list(f):
    if f is None:
        return []
    out = []
    for raw in f.get(1, []):
        o = fields(raw)
        out.append({"interval": _s(o, 1), "open": _d(o, 2), "high": _d(o, 3), "low": _d(o, 4), "close": _d(o, 5), "vol": _i(o, 6) or 0, "ts": _i(o, 7)})
    return out


def decode(b: bytes) -> dict:
    """FeedResponse -> {"type": int, "ts": ms, "feeds": {key: {...}}}"""
    top = fields(b)
    res = {"type": _i(top, 1) or 0, "ts": _i(top, 3), "feeds": {}}
    for entry in top.get(2, []):
        e = fields(entry)
        key = _s(e, 1)
        fd = _m(e, 2)
        if not key or fd is None:
            continue
        item = {}
        if 1 in fd:
            item["ltpc"] = _ltpc(_m(fd, 1))
        full = _m(fd, 2)
        if full is not None:
            mff = _m(full, 1)
            iff = _m(full, 2)
            if mff is not None:
                item["ltpc"] = _ltpc(_m(mff, 1))
                lvl = _m(mff, 2)
                if lvl is not None and lvl.get(1):
                    q = fields(lvl[1][0])
                    item["bid"], item["ask"] = _d(q, 2), _d(q, 4)
                item["ohlc"] = _ohlc_list(_m(mff, 4))
                item["atp"] = _d(mff, 5)
                item["vtt"] = _i(mff, 6)
                item["oi"] = _d(mff, 7)
                item["iv"] = _d(mff, 8)
                item["tbq"] = _d(mff, 9)
                item["tsq"] = _d(mff, 10)
                g = _m(mff, 3)
                if g is not None:
                    item["greeks"] = {"delta": _d(g, 1), "theta": _d(g, 2), "gamma": _d(g, 3), "vega": _d(g, 4)}
            elif iff is not None:
                item["ltpc"] = _ltpc(_m(iff, 1))
                item["ohlc"] = _ohlc_list(_m(iff, 2))
        res["feeds"][key] = item
    return res


# ------------------------------------------------------------------ client
class Feed:
    def __init__(self, on_message):
        self.on_message = on_message
        self.ws: websocket.WebSocketApp | None = None
        self.connected = False
        self.enabled = False
        self.wanted: set[str] = set()
        self.subscribed: set[str] = set()
        self.last_msg = 0.0
        self.messages = 0
        self.connected_since = 0.0
        self.last_error = ""
        self._lock = threading.Lock()
        self._thread = None

    def set_wanted(self, keys):
        with self._lock:
            self.wanted = set(keys)
        self._sync()

    def start(self):
        self.enabled = True
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="upstox-feed", daemon=True)
        self._thread.start()

    def stop(self):
        self.enabled = False
        ws = self.ws
        if ws:
            try:
                ws.close()
            except Exception:
                pass

    def _authorize(self) -> str:
        client.limiter.take()
        r = requests.get(AUTHORIZE, headers={"Authorization": "Bearer " + client.token, "Accept": "application/json", "User-Agent": UA}, timeout=20)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        url = (body.get("data") or {}).get("authorized_redirect_uri")
        if not url:
            raise RuntimeError(((body.get("errors") or [{}])[0].get("message")) or f"feed authorize failed (HTTP {r.status_code})")
        return url

    def _run(self):
        backoff = 2
        while self.enabled:
            try:
                if not client.has_token():
                    time.sleep(5)
                    continue
                url = self._authorize()
                self.ws = websocket.WebSocketApp(url, header=[f"User-Agent: {UA}"], on_open=self._on_open, on_message=self._on_msg,
                                                 on_error=self._on_error, on_close=self._on_close)
                self.ws.run_forever(ping_interval=20, ping_timeout=10)
                backoff = 2
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
            self.connected = False
            self.subscribed = set()
            if self.enabled:
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)

    def _on_open(self, ws):
        self.connected = True
        self.connected_since = time.time()
        self.subscribed = set()
        self.last_error = ""
        self._sync()

    def _on_error(self, ws, err):
        self.last_error = str(err)[:200]

    def _on_close(self, ws, *a):
        self.connected = False

    def _send(self, method: str, keys: list[str]):
        ws = self.ws
        if not keys or not ws or not self.connected:
            return
        for i in range(0, len(keys), 100):
            msg = {"guid": f"{method}-{int(time.time() * 1000)}-{i}", "method": method, "data": {"mode": "full", "instrumentKeys": keys[i:i + 100]}}
            ws.send(json.dumps(msg).encode(), opcode=websocket.ABNF.OPCODE_BINARY)

    def _sync(self):
        if not self.connected:
            return
        with self._lock:
            add = [k for k in self.wanted if k not in self.subscribed]
            rem = [k for k in self.subscribed if k not in self.wanted]
            self.subscribed |= set(add)
            self.subscribed -= set(rem)
        try:
            self._send("unsub", rem)
            self._send("sub", add)
        except Exception as e:
            self.last_error = f"subscribe: {e}"

    def _on_msg(self, ws, data):
        if isinstance(data, str):
            return
        try:
            msg = decode(data)
        except Exception:
            self.last_error = "decode error"
            return
        self.messages += 1
        self.last_msg = time.time()
        if msg["feeds"]:
            try:
                self.on_message(msg)
            except Exception:
                traceback.print_exc()

    def status(self) -> dict:
        return {"enabled": self.enabled, "connected": self.connected, "subscribed": len(self.subscribed), "messages": self.messages,
                "last_message_age": round(time.time() - self.last_msg, 1) if self.last_msg else None, "last_error": self.last_error}
