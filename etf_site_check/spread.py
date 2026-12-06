from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from .model import Obj

OPEN = 9 * 3600 + 1800
CLOSE = 16 * 3600
EARLY = 13 * 3600
HUNDRED = Decimal(100)
STEP = Decimal("0.01")


def seconds(ts: Any) -> int:
    return int(ts.hour * 3600 + ts.minute * 60 + ts.second)


def in_session(ts: Any, early: List[Any]) -> bool:
    end = EARLY if ts.date() in early else CLOSE
    return OPEN <= seconds(ts) < end


def window(rows: List[Dict[str, Any]], as_of: Any, settings: Obj) -> List[Dict[str, Any]]:
    first = as_of - timedelta(days=29)
    return [r for r in rows if first <= r["ts"].date() <= as_of and in_session(r["ts"], settings.early)]


def median(values: List[Decimal]) -> Optional[Decimal]:
    if not values:
        return None
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def pct(v: Decimal) -> Decimal:
    return (v * HUNDRED).quantize(STEP, rounding=ROUND_HALF_UP)


def compute(rows: List[Dict[str, Any]], as_of: Any, settings: Obj, locked: str) -> Dict[str, Any]:
    used = window(rows, as_of, settings)
    spreads: List[Decimal] = []
    n_locked = n_crossed = n_zero = 0
    first_crossed: Optional[Any] = None
    for r in used:
        mid = (r["bid"] + r["ask"]) / 2
        if mid == 0:
            n_zero += 1
        elif r["bid"] > r["ask"]:
            n_crossed += 1
            first_crossed = first_crossed or r["ts"]
        elif r["bid"] == r["ask"]:
            n_locked += 1
            if locked == "include":
                spreads.append(Decimal(0))
        else:
            spreads.append((r["ask"] - r["bid"]) / mid)
    m = median(spreads)
    return {"median": None if m is None else pct(m), "used": len(used), "outside": len(rows) - len(used), "locked": n_locked, "crossed": n_crossed,
            "zero": n_zero, "counted": len(spreads), "first_crossed": first_crossed}


def last_midpoint(rows: List[Dict[str, Any]], as_of: Any, settings: Obj) -> Optional[Decimal]:
    day = [r for r in rows if r["ts"].date() == as_of and in_session(r["ts"], settings.early) and r["bid"] <= r["ask"] and r["bid"] + r["ask"] > 0]
    if not day:
        return None
    last = max(day, key=lambda r: r["ts"])
    mid: Decimal = (last["bid"] + last["ask"]) / 2
    return mid
