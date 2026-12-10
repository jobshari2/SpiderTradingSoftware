"""Small JSON stores under backend/data: custom groups, saved queries, strategies, algo trades, settings."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from . import config

_lock = threading.Lock()


def _path(name: str) -> Path:
    return config.DATA_DIR / f"{name}.json"


def load(name: str, default):
    p = _path(name)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(name: str, value) -> None:
    with _lock:
        p = _path(name)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, indent=1, default=str), encoding="utf-8")
        tmp.replace(p)


def get_groups() -> dict[str, list[str]]:
    return load("groups", {})


def set_group(name: str, symbols: list[str]) -> None:
    g = get_groups()
    g[name] = sorted({s.upper().strip() for s in symbols if s.strip()})
    save("groups", g)


def delete_group(name: str) -> None:
    g = get_groups()
    g.pop(name, None)
    save("groups", g)


def collection(name: str) -> dict:
    return load(name, {})


def put(name: str, key: str, value) -> None:
    c = collection(name)
    c[key] = value
    save(name, c)


def remove(name: str, key: str) -> None:
    c = collection(name)
    c.pop(key, None)
    save(name, c)
