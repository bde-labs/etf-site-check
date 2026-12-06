from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from .model import InputError, Obj

CENT = Decimal("0.01")
ONE_CENT = Decimal("0.01")


def money(v: Decimal) -> str:
    return "%s" % v.quantize(CENT, rounding=ROUND_HALF_UP)


def values(fund: Obj) -> Optional[Dict[str, Decimal]]:
    if any(h["quantity"] is None for h in fund.holdings):
        return None
    holdings = sum((h["quantity"] * h["price"] for h in fund.holdings), Decimal(0))
    net = holdings + fund.cash + fund.accrued_income - fund.accrued_expenses
    step = Decimal(1).scaleb(-fund.nav_decimals)
    nav = (net / fund.shares_outstanding).quantize(step, rounding=ROUND_HALF_UP)
    return {"holdings": holdings, "net": net, "nav": nav, "unit": fund.creation_unit_shares * nav}


def price_of(fund: Obj, ticker: str) -> Decimal:
    for h in fund.holdings:
        if h["ticker"] == ticker:
            value: Decimal = h["price"]
            return value
    raise InputError("basket ticker %s is not a fund holding" % ticker)


def cash_balancing(fund: Obj, unit: Decimal, basket: Dict[str, Any]) -> Decimal:
    return unit - sum((x["quantity"] * price_of(fund, x["ticker"]) for x in basket["basket"]), Decimal(0))


def pro_rata(fund: Obj, basket: Dict[str, Any]) -> bool:
    got = {x["ticker"]: x["quantity"] for x in basket["basket"] + basket["cil"]}
    if len(got) != len(fund.holdings):
        return False
    for h in fund.holdings:
        if h["quantity"] is None or h["ticker"] not in got or got[h["ticker"]] * fund.shares_outstanding != h["quantity"] * fund.creation_unit_shares:
            return False
    return True


def signature(basket: Dict[str, Any]) -> List[Any]:
    return [sorted((x["ticker"], x["quantity"]) for x in basket["basket"]), sorted((x["ticker"], x["quantity"]) for x in basket["cil"])]
