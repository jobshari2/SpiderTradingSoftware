"""Settings: read once from the project .env (or backend/.env) and environment variables."""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
for d in (DATA_DIR, CACHE_DIR, CACHE_DIR / "daily", CACHE_DIR / "intraday", CACHE_DIR / "nse"):
    d.mkdir(parents=True, exist_ok=True)


def _load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for p in (ROOT_DIR / ".env", BACKEND_DIR / ".env"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("UPSTOX_", "SPIDER_", "NSE_"))})
    return env


ENV = _load_env()


def get(name: str, default: str = "") -> str:
    return ENV.get(name, default) or default


UPSTOX_API_KEY = get("UPSTOX_API_KEY")
UPSTOX_API_SECRET = get("UPSTOX_API_SECRET")
PORT = int(get("SPIDER_PORT", "8000"))
UPSTOX_REDIRECT_URI = get("SPIDER_REDIRECT_URI", f"http://localhost:{PORT}/api/upstox/callback")
NSE_DATA_DIR = Path(get("NSE_DATA_DIR", "D:/NSE Data"))
POLL_SECONDS = float(get("SPIDER_POLL_SECONDS", "2"))
# Live orders are never sent unless this is set to 1 and the token can trade.
LIVE_ORDERS = get("SPIDER_LIVE_ORDERS", "0") == "1"
TOKEN_FILE = DATA_DIR / "upstox_token.json"
