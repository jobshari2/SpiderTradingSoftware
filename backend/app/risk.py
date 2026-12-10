"""Position risk state machine shared by the algo engine: up to 4 targets and 4 stop-losses with
partial quantities, stop to cost after the first target, percentage or indicator trailing,
time exit, and account-level day loss / profit guards."""
from __future__ import annotations

import math
import uuid


def _round_qty(q: float, lot: int) -> int:
    lot = max(1, int(lot or 1))
    n = int(round(q / lot)) * lot
    return max(lot, n)


def new_position(strategy: dict, symbol: str, instrument: str, side: str, qty: int, lot: int, price: float, when: str, underlying_price: float | None) -> dict:
    risk = strategy.get("risk") or {}
    long = side == "BUY"
    sgn = 1 if long else -1
    targets, stops = [], []
    remaining = qty
    for t in (risk.get("targets") or [])[:4]:
        if not t.get("pct"):
            continue
        q = min(remaining, _round_qty(qty * float(t.get("qty_pct", 100)) / 100, lot))
        if q <= 0:
            continue
        targets.append({"price": round(price * (1 + sgn * float(t["pct"]) / 100), 2), "qty": q, "hit": False, "pct": float(t["pct"])})
        remaining -= q
    if targets and remaining > 0:
        targets[-1]["qty"] += remaining
    remaining = qty
    for s in (risk.get("stops") or [])[:4]:
        if not s.get("pct"):
            continue
        q = min(remaining, _round_qty(qty * float(s.get("qty_pct", 100)) / 100, lot))
        if q <= 0:
            continue
        stops.append({"price": round(price * (1 - sgn * float(s["pct"]) / 100), 2), "qty": q, "hit": False, "pct": float(s["pct"])})
        remaining -= q
    if stops and remaining > 0:
        stops[-1]["qty"] += remaining
    return {
        "id": uuid.uuid4().hex[:10], "strategy_id": strategy["id"], "strategy": strategy.get("name"), "symbol": symbol, "instrument": instrument,
        "side": side, "qty": qty, "remaining": qty, "lot": lot, "entry_price": round(price, 2), "entry_time": when, "underlying_entry": underlying_price,
        "targets": targets, "stops": stops, "trail_price": None, "high_water": price, "realized": 0.0, "ltp": price, "status": "open",
        "exit_time": None, "exits": [],
    }


def pnl_of(pos: dict, price: float, qty: int) -> float:
    return (price - pos["entry_price"]) * qty if pos["side"] == "BUY" else (pos["entry_price"] - price) * qty


def unrealized(pos: dict) -> float:
    return pnl_of(pos, pos.get("ltp") or pos["entry_price"], pos["remaining"]) if pos["status"] == "open" else 0.0


def check(pos: dict, ltp: float, strategy: dict, now_hm: int, underlying_ltp: float | None = None, trail_ind_value: float | None = None) -> list[tuple[str, int, float]]:
    """Update the position with a new price; return exits [(reason, qty, price)] to execute."""
    if pos["status"] != "open" or not ltp:
        return []
    risk = strategy.get("risk") or {}
    long = pos["side"] == "BUY"
    pos["ltp"] = ltp
    exits: list[tuple[str, int, float]] = []
    rem = pos["remaining"]

    def take(reason, q):
        nonlocal rem
        q = min(q, rem)
        if q > 0:
            exits.append((reason, q, ltp))
            rem -= q

    # trailing anchor
    pos["high_water"] = max(pos["high_water"], ltp) if long else min(pos["high_water"], ltp)
    trail = risk.get("trail") or {}
    if trail.get("mode") == "pct" and float(trail.get("pct") or 0) > 0:
        activate = float(trail.get("activate_pct") or 0) / 100
        moved = (pos["high_water"] / pos["entry_price"] - 1) if long else (1 - pos["high_water"] / pos["entry_price"])
        if moved >= activate:
            t = pos["high_water"] * (1 - float(trail["pct"]) / 100) if long else pos["high_water"] * (1 + float(trail["pct"]) / 100)
            if pos["trail_price"] is None or (long and t > pos["trail_price"]) or ((not long) and t < pos["trail_price"]):
                pos["trail_price"] = round(t, 2)
    # stops
    for i, s in enumerate(pos["stops"]):
        if s["hit"]:
            continue
        if (long and ltp <= s["price"]) or ((not long) and ltp >= s["price"]):
            s["hit"] = True
            take(f"SL{i + 1}", s["qty"])
    # targets
    for i, t in enumerate(pos["targets"]):
        if t["hit"]:
            continue
        if (long and ltp >= t["price"]) or ((not long) and ltp <= t["price"]):
            t["hit"] = True
            take(f"TGT{i + 1}", t["qty"])
            if i == 0 and risk.get("sl_to_cost_after_t1"):
                for s in pos["stops"]:
                    if not s["hit"]:
                        s["price"] = pos["entry_price"]
    # trailing stop hit
    if rem > 0 and pos["trail_price"] is not None:
        if (long and ltp <= pos["trail_price"]) or ((not long) and ltp >= pos["trail_price"]):
            take("TRAIL", rem)
    # indicator trailing on the underlying (e.g. Supertrend / EMA): bullish trade exits below it
    if rem > 0 and trail.get("mode") == "indicator" and trail_ind_value is not None and underlying_ltp is not None:
        bullish = pos.get("bullish", long)
        if (bullish and underlying_ltp < trail_ind_value) or ((not bullish) and underlying_ltp > trail_ind_value):
            take("TRAIL-IND", rem)
    # time exit
    exit_all = int(str(risk.get("exit_all") or "15:15").replace(":", ""))
    if rem > 0 and now_hm >= exit_all:
        take("TIME", rem)
    return exits


def apply_exit(pos: dict, reason: str, qty: int, price: float, when: str) -> float:
    qty = min(qty, pos["remaining"])
    p = pnl_of(pos, price, qty)
    pos["remaining"] -= qty
    pos["realized"] = round(pos["realized"] + p, 2)
    pos["exits"].append({"reason": reason, "qty": qty, "price": round(price, 2), "time": when, "pnl": round(p, 2)})
    if pos["remaining"] <= 0:
        pos["status"] = "closed"
        pos["exit_time"] = when
    return p


def day_guard(strategy: dict, realized_today: float, unrealized_now: float) -> str | None:
    risk = strategy.get("risk") or {}
    tot = realized_today + unrealized_now
    loss = float(risk.get("day_loss_limit") or 0)
    prof = float(risk.get("day_profit_limit") or 0)
    if loss > 0 and tot <= -loss:
        return f"Day loss limit hit ({tot:.0f})"
    if prof > 0 and tot >= prof:
        return f"Day profit target hit ({tot:.0f})"
    return None


def in_window(strategy: dict, now_hm: int) -> bool:
    risk = strategy.get("risk") or {}
    a = int(str(risk.get("entry_start") or "09:15").replace(":", ""))
    b = int(str(risk.get("entry_end") or "15:00").replace(":", ""))
    return a <= now_hm <= b
