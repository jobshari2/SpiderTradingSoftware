"""Upstox REST client: one session for the app so every call counts against one set of rate limits.

Token: UPSTOX_ACCESS_TOKEN in .env, a token saved by the OAuth login / "paste token" screen
(backend/data/upstox_token.json), whichever was set last.
"""
from __future__ import annotations

import contextlib
import json
import threading
import time
from collections import deque
from urllib.parse import quote

try:  # use the Windows certificate store (corporate / antivirus TLS inspection)
    import truststore

    truststore.inject_into_ssl()
except Exception:  # pragma: no cover
    pass

import requests

from . import config

BASE = "https://api.upstox.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


class UpstoxError(Exception):
    pass


_local = threading.local()


@contextlib.contextmanager
def _background():
    prev = getattr(_local, "background", False)
    _local.background = True
    try:
        yield
    finally:
        _local.background = prev


class RateLimiter:
    """Upstox: 50/s, 500/min, 2000/30 min per user. Stay a little under each."""

    def __init__(self, windows=((1.0, 20), (60.0, 420), (1800.0, 1850))):
        self.windows = windows
        self.stamps: deque[float] = deque()
        # background jobs (history warm-up, scanners' bulk loads) leave headroom for screens
        self.bg_windows = ((1.0, 12), (60.0, 300), (1800.0, 1450))
        self.lock = threading.Lock()
        self.total = 0
        self.bg_total = 0
        self.waiting = False

    def take(self):
        bg = getattr(_local, "background", False)
        windows = self.bg_windows if bg else self.windows
        while True:
            with self.lock:
                now = time.time()
                while self.stamps and now - self.stamps[0] > 1800:
                    self.stamps.popleft()
                wait = 0.0
                for span, mx in windows:
                    inwin = [t for t in self.stamps if now - t < span]
                    if len(inwin) >= mx:
                        wait = max(wait, span - (now - inwin[0]) + 0.02)
                if wait <= 0:
                    self.stamps.append(now)
                    self.total += 1
                    if bg:
                        self.bg_total += 1
                    return
                self.waiting = True
            time.sleep(min(wait, 2.0))

    def stats(self):
        now = time.time()
        return {"requests": self.total, "background": self.bg_total, "last_minute": sum(1 for t in self.stamps if now - t < 60),
                "last_30min": sum(1 for t in self.stamps if now - t < 1800)}


class Upstox:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept": "application/json"})
        self.limiter = RateLimiter()
        self._token = ""
        self.token_source = "none"
        self.last_error = ""
        self.ok_at = 0.0
        self._load_token()

    # ---------- token ----------
    def _load_token(self):
        tok, src, saved_at = "", "none", 0.0
        if config.TOKEN_FILE.exists():
            try:
                d = json.loads(config.TOKEN_FILE.read_text())
                tok, src, saved_at = d.get("access_token", ""), "saved", d.get("saved_at", 0)
            except Exception:
                pass
        env_tok = config.get("UPSTOX_ACCESS_TOKEN")
        env_mtime = (config.ROOT_DIR / ".env").stat().st_mtime if (config.ROOT_DIR / ".env").exists() else 0
        if env_tok and (not tok or env_mtime > saved_at):
            tok, src = env_tok, "env"
        self._token, self.token_source = tok, src

    def set_token(self, token: str, source: str = "saved"):
        self._token = token.strip()
        self.token_source = source
        config.TOKEN_FILE.write_text(json.dumps({"access_token": self._token, "saved_at": time.time()}))

    @property
    def token(self) -> str:
        return self._token

    @staticmethod
    def background():
        """Context manager: requests made inside use the lower background rate budget."""
        return _background()

    def has_token(self) -> bool:
        return bool(self._token)

    # ---------- http ----------
    def get(self, path: str, params: dict | None = None, retries: int = 3):
        if not self._token:
            raise UpstoxError("Upstox is not connected: add an access token in Settings")
        url = BASE + path
        for attempt in range(retries + 1):
            self.limiter.take()
            try:
                r = self.session.get(url, params=params, headers={"Authorization": "Bearer " + self._token}, timeout=30)
            except requests.RequestException as e:
                self.last_error = str(e)
                if attempt < retries:
                    time.sleep(0.8 * 2**attempt)
                    continue
                raise UpstoxError(f"Network error: {e}") from e
            if r.status_code == 429 and attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code >= 500 and attempt < retries:
                time.sleep(0.8 * 2**attempt)
                continue
            try:
                body = r.json()
            except ValueError:
                body = {}
            if r.status_code == 401:
                self.last_error = "Upstox token rejected (expired?)"
                raise UpstoxError(self.last_error)
            if r.status_code != 200 or body.get("status") != "success":
                msg = (body.get("errors") or [{}])[0].get("message") or f"Upstox HTTP {r.status_code}"
                self.last_error = msg
                raise UpstoxError(msg)
            self.ok_at = time.time()
            return body.get("data")
        raise UpstoxError("Upstox request failed")

    # ---------- endpoints ----------
    def quotes(self, keys: list[str]) -> dict[str, dict]:
        """Full market quotes keyed by instrument_key (the reply keys by 'NSE_EQ:SYMBOL', so re-key)."""
        out: dict[str, dict] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            data = self.get("/v2/market-quote/quotes", {"instrument_key": ",".join(chunk)}) or {}
            for v in data.values():
                k = v.get("instrument_token")
                if k:
                    out[k] = v
        return out

    def ltp(self, keys: list[str]) -> dict[str, float]:
        out = {}
        for i in range(0, len(keys), 500):
            data = self.get("/v2/market-quote/ltp", {"instrument_key": ",".join(keys[i : i + 500])}) or {}
            for v in data.values():
                out[v.get("instrument_token")] = v.get("last_price")
        return out

    def candles(self, key: str, unit: str, interval: int, to_date: str, from_date: str) -> list:
        """v3 historical candles: unit minutes|hours|days|weeks|months. Newest first from Upstox."""
        path = f"/v3/historical-candle/{quote(key, safe='')}/{unit}/{interval}/{to_date}/{from_date}"
        return (self.get(path) or {}).get("candles", [])

    def intraday(self, key: str, unit: str = "minutes", interval: int = 1) -> list:
        path = f"/v3/historical-candle/intraday/{quote(key, safe='')}/{unit}/{interval}"
        return (self.get(path) or {}).get("candles", [])

    def option_contracts(self, key: str) -> list:
        return self.get("/v2/option/contract", {"instrument_key": key}) or []

    def option_chain(self, key: str, expiry: str) -> list:
        return self.get("/v2/option/chain", {"instrument_key": key, "expiry_date": expiry}) or []

    def profile(self):
        return self.get("/v2/user/profile")

    # ---------- OAuth ----------
    @staticmethod
    def login_url() -> str:
        from urllib.parse import urlencode

        return "https://api.upstox.com/v2/login/authorization/dialog?" + urlencode(
            {"response_type": "code", "client_id": config.UPSTOX_API_KEY, "redirect_uri": config.UPSTOX_REDIRECT_URI}
        )

    def exchange_code(self, code: str):
        r = self.session.post(
            BASE + "/v2/login/authorization/token",
            data={
                "code": code,
                "client_id": config.UPSTOX_API_KEY,
                "client_secret": config.UPSTOX_API_SECRET,
                "redirect_uri": config.UPSTOX_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
        body = r.json()
        tok = body.get("access_token")
        if not tok:
            raise UpstoxError(str(body)[:300])
        self.set_token(tok, "oauth")
        return body

    def status(self):
        return {
            "connected": bool(self._token) and (time.time() - self.ok_at < 600 if self.ok_at else False),
            "has_token": bool(self._token),
            "token_source": self.token_source,
            "last_error": self.last_error,
            "oauth_available": bool(config.UPSTOX_API_KEY and config.UPSTOX_API_SECRET),
            "limiter": self.limiter.stats(),
        }


client = Upstox()
