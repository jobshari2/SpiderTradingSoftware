"""Option pair / basket algos (paper): legs defined relative to ATM, entered at a time or on a
net-premium condition, managed on combined P&L (target / stop / time) with optional
delta-neutral adjustment, and exitable in one click."""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid

from . import config, history, instruments as ins, store
from .derivatives import chain
from .upstox import UpstoxError
from .util import r2

STATE_FILE = config.DATA_DIR / "optalgo_state.json"

TEMPLATES = {
    "Short straddle 09:20": {"legs": [{"kind": "CE", "offset": 0, "side": "SELL", "lots": 1}, {"kind": "PE", "offset": 0, "side": "SELL", "lots": 1}],
                             "entry": {"time": "09:20"}, "exit": {"stop_pct": 25, "target_pct": 40, "time": "15:15"}, "adjust": {"delta_neutral": False}},
    "Short strangle delta-neutral": {"legs": [{"kind": "CE", "offset": 3, "side": "SELL", "lots": 1}, {"kind": "PE", "offset": -3, "side": "SELL", "lots": 1}],
                                     "entry": {"time": "09:25"}, "exit": {"stop_pct": 30, "target_pct": 50, "time": "15:15"}, "adjust": {"delta_neutral": True, "max_delta": 0.15}},
    "Iron condor": {"legs": [{"kind": "PE", "offset": -4, "side": "BUY", "lots": 1}, {"kind": "PE", "offset": -2, "side": "SELL", "lots": 1},
                             {"kind": "CE", "offset": 2, "side": "SELL", "lots": 1}, {"kind": "CE", "offset": 4, "side": "BUY", "lots": 1}],
                    "entry": {"time": "09:30"}, "exit": {"stop_pct": 50, "target_pct": 50, "time": "15:15"}, "adjust": {"delta_neutral": False}},
    "Long straddle (premium below)": {"legs": [{"kind": "CE", "offset": 0, "side": "BUY", "lots": 1}, {"kind": "PE", "offset": 0, "side": "BUY", "lots": 1}],
                                      "entry": {"time": "09:20", "condition": "premium_below", "value": 0}, "exit": {"stop_pct": 20, "target_pct": 30, "time": "15:10"}, "adjust": {"delta_neutral": False}},
}


def _hm(t) -> int:
    return t.hour * 100 + t.minute


def _now_s() -> str:
    return history.now_ist().strftime("%Y-%m-%d %H:%M:%S")


class OptionAlgos:
    def __init__(self):
        self.lock = threading.RLock()
        self.baskets: dict[str, dict] = {}  # strategy id -> live basket state
        self.log: list[dict] = []
        self.last_check = 0.0
        self.day = history.now_ist().date().isoformat()
        if STATE_FILE.exists():
            try:
                s = json.loads(STATE_FILE.read_text())
                if s.get("day") == self.day:
                    self.baskets, self.log = s.get("baskets", {}), s.get("log", [])
            except Exception:
                pass

    def _save(self):
        STATE_FILE.write_text(json.dumps({"day": self.day, "baskets": self.baskets, "log": self.log[-1000:]}, default=str))

    @staticmethod
    def strategies() -> dict:
        return store.collection("option_algos")

    def save(self, s: dict) -> dict:
        s = dict(s)
        s.setdefault("id", uuid.uuid4().hex[:8])
        s.setdefault("status", "stopped")
        s["underlying"] = s.get("underlying", "NIFTY").upper()
        store.put("option_algos", s["id"], s)
        return s

    def delete(self, sid):
        self.exit(sid, "DELETED")
        store.remove("option_algos", sid)

    def set_status(self, sid, status):
        s = self.strategies()[sid]
        s["status"] = status
        store.put("option_algos", sid, s)
        if status == "stopped":
            self.exit(sid, "STOPPED")
        return s

    def _log(self, s, action, note="", pnl=None):
        self.log.append({"time": _now_s(), "strategy": s.get("name"), "strategy_id": s.get("id"), "action": action, "note": note, "pnl": r2(pnl) if pnl is not None else None})

    # ------------------------------------------------------------ pricing
    def _chain(self, s):
        exps = ins.expiries(s["underlying"])
        if not exps:
            return None
        exp = exps[min(int(s.get("expiry_index", 0)), len(exps) - 1)]
        return chain(s["underlying"], exp)

    @staticmethod
    def _leg_quote(ch, strike, kind):
        row = next((r for r in ch["rows"] if r["strike"] == strike), None)
        if not row:
            return None, None
        k = kind.lower()
        return row.get(f"{k}_ltp"), row.get(f"{k}_delta")

    def _mark(self, b, ch):
        tot = 0.0
        delta = 0.0
        prem = 0.0
        for leg in b["legs"]:
            if leg.get("closed"):
                tot += leg["realized"]
                continue
            ltp, d = self._leg_quote(ch, leg["strike"], leg["kind"])
            if ltp is None:
                ltp = leg.get("ltp") or leg["entry"]
            leg["ltp"], leg["delta"] = ltp, d
            sgn = 1 if leg["side"] == "BUY" else -1
            leg["pnl"] = r2((ltp - leg["entry"]) * sgn * leg["qty"])
            tot += leg["pnl"] + leg.get("realized", 0)
            delta += sgn * (d or 0) * leg["lots"]
            prem += sgn * ltp * leg["lots"]
        b["pnl"], b["net_delta"], b["net_premium"] = r2(tot), r2(delta, 3), r2(prem)
        b["spot"] = ch.get("spot")
        b["max_pnl"] = max(b.get("max_pnl", tot), tot)
        b["min_pnl"] = min(b.get("min_pnl", tot), tot)

    # ------------------------------------------------------------ actions
    def enter(self, s: dict) -> dict:
        ch = self._chain(s)
        if not ch or "error" in ch:
            raise ValueError("option chain unavailable")
        strikes = [r["strike"] for r in ch["rows"]]
        atm_i = strikes.index(ch["atm_strike"])
        lot = int(ch.get("lot") or 1)
        legs = []
        for l in s["legs"]:
            i = min(max(atm_i + int(l.get("offset", 0)), 0), len(strikes) - 1)
            k = strikes[i]
            ltp, d = self._leg_quote(ch, k, l["kind"])
            if not ltp:
                raise ValueError(f"no price for {k} {l['kind']}")
            qty = int(l.get("lots", 1)) * lot
            legs.append({"kind": l["kind"], "strike": k, "side": l["side"], "lots": int(l.get("lots", 1)), "qty": qty, "entry": ltp, "ltp": ltp, "delta": d,
                         "symbol": ins.option_symbol(s["underlying"], ch["expiry"], k, l["kind"]), "realized": 0.0, "closed": False})
        credit = sum((1 if l["side"] == "SELL" else -1) * l["entry"] * l["qty"] for l in legs)
        b = {"strategy_id": s["id"], "name": s.get("name"), "underlying": s["underlying"], "expiry": ch["expiry"], "entry_time": _now_s(), "legs": legs,
             "entry_credit": r2(credit), "entry_premium": r2(sum(l["entry"] * l["lots"] for l in legs)), "status": "open", "adjustments": 0, "lot": lot}
        self._mark(b, ch)
        with self.lock:
            self.baskets[s["id"]] = b
            self._log(s, "ENTRY", " | ".join(f"{l['side']} {l['strike']:g}{l['kind']} @ {l['entry']}" for l in legs))
            self._save()
        return b

    def exit(self, sid: str, reason: str = "MANUAL"):
        with self.lock:
            b = self.baskets.get(sid)
            if not b or b["status"] != "open":
                return b
            s = self.strategies().get(sid, {"id": sid, "name": b.get("name")})
            try:
                ch = self._chain(s) if s.get("underlying") else None
                if ch:
                    self._mark(b, ch)
            except UpstoxError:
                pass
            for leg in b["legs"]:
                if not leg["closed"]:
                    sgn = 1 if leg["side"] == "BUY" else -1
                    leg["realized"] = leg.get("realized", 0) + (leg["ltp"] - leg["entry"]) * sgn * leg["qty"]
                    leg["closed"] = True
                    leg["exit"] = leg["ltp"]
            b["status"] = "closed"
            b["exit_time"] = _now_s()
            b["exit_reason"] = reason
            b["pnl"] = r2(sum(l["realized"] for l in b["legs"]))
            self._log(s, "EXIT", reason, b["pnl"])
            self._save()
            return b

    def _adjust(self, s, b, ch):
        """Roll the short leg on the side that is losing to the strike that best neutralises delta."""
        lim = float((s.get("adjust") or {}).get("max_delta", 0.15))
        nd = b.get("net_delta") or 0
        if abs(nd) <= lim * max(1, sum(l["lots"] for l in b["legs"] if not l["closed"]) / 2):
            return
        # positive net delta (market fell for a short strangle): the short PE gained delta -> roll the short CE closer? keep it simple:
        # pick the open SELL leg whose delta contributes least to neutrality and move it.
        sells = [l for l in b["legs"] if not l["closed"] and l["side"] == "SELL"]
        if not sells:
            return
        kind_to_move = "CE" if nd > 0 else "PE"  # sell more delta on the opposite side
        leg = next((l for l in sells if l["kind"] == kind_to_move), None)
        if not leg:
            return
        best, best_abs = None, abs(nd)
        rest = nd - (-1) * (leg["delta"] or 0) * leg["lots"]
        for r in ch["rows"]:
            d = r.get(f"{kind_to_move.lower()}_delta")
            p = r.get(f"{kind_to_move.lower()}_ltp")
            if d is None or not p:
                continue
            new = rest + (-1) * d * leg["lots"]
            if abs(new) < best_abs:
                best, best_abs = r, abs(new)
        if not best or best["strike"] == leg["strike"]:
            return
        # close old, open new
        sgn = -1
        leg["realized"] = leg.get("realized", 0) + (leg["ltp"] - leg["entry"]) * sgn * leg["qty"]
        leg["closed"] = True
        leg["exit"] = leg["ltp"]
        k = kind_to_move.lower()
        nl = {"kind": kind_to_move, "strike": best["strike"], "side": "SELL", "lots": leg["lots"], "qty": leg["qty"], "entry": best[f"{k}_ltp"], "ltp": best[f"{k}_ltp"],
              "delta": best[f"{k}_delta"], "symbol": ins.option_symbol(b["underlying"], b["expiry"], best["strike"], kind_to_move), "realized": 0.0, "closed": False}
        b["legs"].append(nl)
        b["adjustments"] += 1
        self._log(s, "ADJUST", f"rolled {leg['strike']:g}{kind_to_move} -> {best['strike']:g}{kind_to_move} (net delta {nd:+.2f})")
        self._mark(b, ch)

    def on_poll(self, eng, changed):
        if time.time() - self.last_check < 5:
            return
        self.last_check = time.time()
        today = history.now_ist().date().isoformat()
        if today != self.day:
            self.baskets, self.log, self.day = {}, [], today
        if not history.market_open():
            return
        now = history.now_ist()
        hm = _hm(now)
        for sid, s in self.strategies().items():
            try:
                if s.get("status") != "running":
                    continue
                b = self.baskets.get(sid)
                entry = s.get("entry") or {}
                ex = s.get("exit") or {}
                if b is None:
                    if hm < int(str(entry.get("time", "09:20")).replace(":", "")) or hm >= int(str(ex.get("time", "15:15")).replace(":", "")):
                        continue
                    cond = entry.get("condition")
                    if cond in ("premium_above", "premium_below") and entry.get("value"):
                        ch = self._chain(s)
                        strikes = [r["strike"] for r in ch["rows"]]
                        atm_i = strikes.index(ch["atm_strike"])
                        prem = 0.0
                        for l in s["legs"]:
                            k = strikes[min(max(atm_i + int(l.get("offset", 0)), 0), len(strikes) - 1)]
                            prem += (self._leg_quote(ch, k, l["kind"])[0] or 0) * int(l.get("lots", 1))
                        v = float(entry["value"])
                        if (cond == "premium_above" and prem < v) or (cond == "premium_below" and prem > v):
                            continue
                    self.enter(s)
                    continue
                if b["status"] != "open":
                    continue
                ch = self._chain(s)
                with self.lock:
                    self._mark(b, ch)
                    base = abs(b["entry_credit"]) or 1
                    pnl = b["pnl"]
                    reason = None
                    if ex.get("target_amt") and pnl >= float(ex["target_amt"]):
                        reason = "TARGET"
                    elif ex.get("stop_amt") and pnl <= -float(ex["stop_amt"]):
                        reason = "STOP"
                    elif ex.get("target_pct") and pnl >= base * float(ex["target_pct"]) / 100:
                        reason = "TARGET %"
                    elif ex.get("stop_pct") and pnl <= -base * float(ex["stop_pct"]) / 100:
                        reason = "STOP %"
                    elif hm >= int(str(ex.get("time", "15:15")).replace(":", "")):
                        reason = "TIME"
                    if reason:
                        self.exit(sid, reason)
                        continue
                    if (s.get("adjust") or {}).get("delta_neutral"):
                        self._adjust(s, b, ch)
                    self._save()
            except Exception:
                traceback.print_exc()

    def state(self) -> dict:
        out = []
        for sid, s in self.strategies().items():
            out.append({**s, "basket": self.baskets.get(sid)})
        return {"strategies": out, "log": list(reversed(self.log[-300:])), "templates": TEMPLATES, "market_open": history.market_open()}

    def preview(self, s: dict) -> dict:
        """Current legs/prices if the basket were entered now (no position taken)."""
        ch = self._chain({**s, "underlying": s.get("underlying", "NIFTY").upper()})
        if not ch or "error" in ch:
            return {"error": "option chain unavailable"}
        strikes = [r["strike"] for r in ch["rows"]]
        atm_i = strikes.index(ch["atm_strike"])
        legs = []
        for l in s.get("legs", []):
            k = strikes[min(max(atm_i + int(l.get("offset", 0)), 0), len(strikes) - 1)]
            ltp, d = self._leg_quote(ch, k, l["kind"])
            row = next(r for r in ch["rows"] if r["strike"] == k)
            legs.append({**l, "strike": k, "ltp": ltp, "delta": d, "iv": row.get(f"{l['kind'].lower()}_iv"), "expiry": ch["expiry"], "lot_size": ch["lot"],
                         "premium": ltp, "key": row.get(f"{l['kind'].lower()}_key")})
        nd = sum((1 if l["side"] == "BUY" else -1) * (l["delta"] or 0) * int(l.get("lots", 1)) for l in legs)
        credit = sum((1 if l["side"] == "SELL" else -1) * (l["ltp"] or 0) * int(l.get("lots", 1)) * (ch["lot"] or 1) for l in legs)
        return {"legs": legs, "spot": ch["spot"], "expiry": ch["expiry"], "net_delta": r2(nd, 3), "credit": r2(credit), "lot": ch["lot"]}


optalgo = OptionAlgos()
