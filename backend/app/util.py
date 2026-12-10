"""Small shared helpers: parallel map over symbols and JSON-safe values."""
from __future__ import annotations

import math
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import numpy as np
import pandas as pd

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="scan")


def pmap(fn, items, workers: int = 8, timeout: float | None = None) -> list:
    """Run fn over items in parallel; returns [(item, result)] for items that did not raise."""
    items = list(items)
    if not items:
        return []
    futs = [(it, _pool.submit(fn, it)) for it in items]
    out = []
    for it, f in futs:
        try:
            out.append((it, f.result(timeout=timeout)))
        except Exception:
            if __debug__ and len(out) < 1:
                traceback.print_exc()
    return out


def clean(x):
    """Recursively convert numpy / pandas / NaN values into JSON-safe Python values."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.bool_, bool)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        f = float(x)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    return x


def r2(x, nd: int = 2):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)
