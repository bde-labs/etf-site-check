from datetime import timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from .model import InputError, Obj
from .nav import ONE_CENT, cash_balancing, money, pro_rata, signature, values
from .premium import (RUN, covered, latest_quarter_end, period_start, posted_in_time, premium_pct, recount, required_ends, runs, statement_deadline)
from .spread import compute, last_midpoint

NAV, BASKET, PREMIUM, SPREAD = "nav-and-holdings", "basket-cash", "premium-and-history", "median-spread"
ONE_PCT = Decimal("0.01")


class Finding:
    def __init__(self, name: str, check: str, severity: str, message: str) -> None:
        self.name, self.check, self.severity, self.message = name, check, severity, message

    def line(self) -> str:
        return "%s %s %s: %s" % (self.name, self.check, self.severity, self.message)


def num(v: Decimal) -> str:
    return "0" if v == 0 else format(v.normalize(), "f")


def holdings_findings(name: str, fund: Obj, add: Any) -> None:
    for h in fund.holdings:
        if not h["cusip"]:
            add(name, NAV, "error", "holding %s has no CUSIP or other identifier" % h["ticker"])
        if h["quantity"] is None:
            add(name, NAV, "error", "holding %s has no quantity" % h["ticker"])
    v = values(fund)
    if v is None:
        add(name, NAV, "info", "NAV not recomputed because a holding has no quantity")
        return
    add(name, NAV, "info", "net assets %s / %s shares = NAV %s" % (money(v["net"]), num(fund.shares_outstanding), v["nav"]))
    stated = [h["weight"] for h in fund.holdings if h["weight"] is not None]
    if stated and abs(sum(stated, Decimal(0)) - 100) > ONE_PCT:
        add(name, NAV, "warn", "stated weights sum to %s percent, not 100 (within 0.01)" % num(sum(stated, Decimal(0))))
    if abs(fund.accrued_income - fund.accrued_expenses) / fund.shares_outstanding < ONE_CENT:
        add(name, NAV, "info", "netted accruals are under one cent per share (Rule 2a-4(b))")


def basket_findings(name: str, fund: Obj, baskets: List[Dict[str, Any]], add: Any) -> None:
    v = values(fund)
    if v is None:
        add(name, BASKET, "info", "baskets not checked because a holding has no quantity")
        return
    first: Optional[Dict[str, Any]] = baskets[0] if baskets else None
    for b in baskets:
        tag = "ap %s sequence %d" % (b["ap"], b["seq"])
        cba = cash_balancing(fund, v["unit"], b)
        add(name, BASKET, "info", "%s: unit value %s, cash balancing amount %s" % (tag, money(v["unit"]), money(cba)))
        if b["stated"] is not None and abs(b["stated"] - cba) > ONE_CENT:
            add(name, BASKET, "error", "%s: cash balancing amount mismatch: expected %s, stated %s" % (tag, money(cba), money(b["stated"])))
        reasons: List[str] = []
        if not pro_rata(fund, b):
            reasons.append("not pro rata")
        if b["cil"]:
            reasons.append("has cash in lieu")
        if first is not None and b is not first and signature(b) != signature(first):
            reasons.append("differs from the initial basket")
        if reasons and not b["custom"]:
            add(name, BASKET, "error", "%s: %s but stated_custom is false" % (tag, " and ".join(reasons)))
        if not reasons and b["custom"]:
            add(name, BASKET, "warn", "%s: marked custom but it is pro rata, in kind and the initial basket" % tag)


def site_findings(name: str, fund: Obj, site: Obj, rows: List[Dict[str, Any]], settings: Obj, add: Any) -> None:
    v = values(fund)
    if v is None:
        if site.pd_unit == "dollars":
            add(name, PREMIUM, "error", "premium or discount is stated in dollars (%s); it must be a percent" % num(site.pd_value))
    else:
        if site.nav is not None and site.nav != v["nav"]:
            add(name, NAV, "error", "stated NAV %s differs from the recomputed NAV %s" % (num(site.nav), v["nav"]))
        market = site.market
        if settings.market_price_basis == "midpoint":
            mid = last_midpoint(rows, fund.as_of, settings)
            if mid is None:
                raise InputError("market_price_basis midpoint needs a regular-session snapshot on as_of")
            market = mid
        if v["nav"] <= 0:
            add(name, PREMIUM, "error", "premium or discount cannot be computed because recomputed NAV is %s (must be above 0)" % v["nav"])
            if site.pd_unit == "dollars":
                add(name, PREMIUM, "error", "premium or discount is stated in dollars (%s); it must be a percent" % num(site.pd_value))
        else:
            expected = premium_pct(market, v["nav"])
            add(name, PREMIUM, "info", "premium or discount %s percent (market %s against NAV %s)" % (expected, num(market), v["nav"]))
            if site.pd_unit == "dollars":
                add(name, PREMIUM, "error", "premium or discount is stated in dollars (%s); it must be a percent" % num(site.pd_value))
            elif site.pd_value != expected:
                add(name, PREMIUM, "error", "premium or discount mismatch: expected %s percent, stated %s" % (expected, num(site.pd_value)))
    history_findings(name, fund, site, add)
    run_findings(name, fund, site, add)


def history_findings(name: str, fund: Obj, site: Obj, add: Any) -> None:
    latest = latest_quarter_end(fund.as_of)
    have = sorted(r["end"] for r in site.history)
    if not have or have[-1] < latest:
        add(name, PREMIUM, "error", "history table is stale: latest period_end %s, expected %s" % (have[-1].isoformat() if have else "none", latest.isoformat()))
    for e in required_ends(fund.as_of):
        if have and e < have[-1] and e not in have:
            add(name, PREMIUM, "error", "history table has no row for period_end %s" % e.isoformat())
    skipped: List[str] = []
    for r in sorted(site.history, key=lambda x: x["end"]):
        start = period_start(r["end"])
        label = "history %s" % r["end"].isoformat()
        if not covered(site.series, start, r["end"]):
            skipped.append(r["end"].isoformat())
            continue
        p, d, a = recount(site.series, start, r["end"])
        add(name, PREMIUM, "info", "%s recounted: %d premium, %d discount, %d at NAV days" % (label, p, d, a))
        if (p, d) != (r["premium"], r["discount"]):
            add(name, PREMIUM, "error", "%s mismatch: expected %d premium and %d discount days, stated %d and %d" % (label, p, d, r["premium"], r["discount"]))
    if skipped:
        add(name, PREMIUM, "info", "history rows not recounted because daily_series does not cover them: %s" % ", ".join(skipped))


def run_findings(name: str, fund: Obj, site: Obj, add: Any) -> None:
    for first, length in runs(site.series):
        if length < RUN:
            continue
        _eighth, deadline = statement_deadline(site.series, first)
        last = site.series[first + length - 1]["date"]
        head = "premium or discount above 2 percent for %d consecutive trading days (%s to %s)" % (length, site.series[first]["date"].isoformat(), last.isoformat())
        if not site.posted:
            if fund.as_of < deadline:
                add(name, PREMIUM, "info", "%s; no statement is posted yet, one is due by %s" % (head, deadline.isoformat()))
            else:
                add(name, PREMIUM, "error", "%s; no statement is posted, one was due by %s" % (head, deadline.isoformat()))
        elif site.removed_date is not None and site.removed_date <= deadline:
            if fund.as_of < deadline:
                add(name, PREMIUM, "info", "%s; prior statement was removed %s, a new statement is due by %s" % (head, site.removed_date.isoformat(), deadline.isoformat()))
            else:
                add(name, PREMIUM, "error", "%s; statement posted %s was removed %s, leaving none posted by the due date %s" % (head, site.posted_date.isoformat(), site.removed_date.isoformat(), deadline.isoformat()))
        elif not posted_in_time(site.posted, site.posted_date, deadline, site.removed_date):
            add(name, PREMIUM, "error", "%s; statement posted %s, after the due date %s" % (head, site.posted_date.isoformat() if site.posted_date else "none", deadline.isoformat()))
        elif site.removed_date is not None and site.removed_date < deadline + timedelta(days=365):
            add(name, PREMIUM, "error", "%s; statement posted %s was removed %s, within one year of the qualifying run" % (head, site.posted_date.isoformat(), site.removed_date.isoformat()))
        else:
            add(name, PREMIUM, "info", "%s; statement posted %s, due %s" % (head, site.posted_date.isoformat() if site.posted_date else "none", deadline.isoformat()))
    if site.removed_date is not None and site.posted_date is not None and site.removed_date < site.posted_date + timedelta(days=365):
        add(name, PREMIUM, "error", "the 2 percent statement was removed %s, within one year of posting %s" % (site.removed_date.isoformat(), site.posted_date.isoformat()))


def spread_findings(name: str, site_name: str, fund: Obj, site: Obj, rows: List[Dict[str, Any]], settings: Obj, add: Any) -> None:
    res = compute(rows, fund.as_of, settings, settings.locked)
    other = compute(rows, fund.as_of, settings, "exclude" if settings.locked == "include" else "include")
    if res["median"] is None:
        add(name, SPREAD, "error", "no usable regular-session snapshots in the 30 days ending %s" % fund.as_of.isoformat())
        return
    add(name, SPREAD, "info", "median spread %s percent from %d snapshots (%d outside the window or session, %d locked, %d crossed, %d without a midpoint)" % (
        res["median"], res["counted"], res["outside"], res["locked"], res["crossed"], res["zero"]))
    if res["crossed"] and settings.crossed == "error":
        add(name, SPREAD, "error", "%d crossed quote(s), the first at %s; the crossed policy is error" % (res["crossed"], res["first_crossed"].strftime("%Y-%m-%d %H:%M:%S")))
    if other["median"] != res["median"]:
        add(name, SPREAD, "info", "the locked policy changes the result: %s gives %s, %s gives %s; using %s" % (
            settings.locked, res["median"], "exclude" if settings.locked == "include" else "include", other["median"], settings.locked))
    if site.median_spread is not None and site.median_spread != res["median"]:
        add(site_name, SPREAD, "error", "median spread mismatch: expected %s percent, stated %s" % (res["median"], num(site.median_spread)))
    low = site.label.lower()
    if "30-day" not in low or "median" not in low:
        add(site_name, SPREAD, "warn", "spread_label %s should say 30-day median" % repr(site.label))
