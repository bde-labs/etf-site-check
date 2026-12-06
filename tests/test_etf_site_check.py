import contextlib
import copy
import io
import json
import os
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from etf_site_check.cli import evaluate, main
from etf_site_check.model import InputError, load_baskets, load_fund, load_nbbo, load_settings, load_site
from etf_site_check.nav import values
from etf_site_check.premium import latest_quarter_end, premium_pct, required_ends
from etf_site_check.spread import compute, median, pct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = Decimal
AS_OF = date(2026, 10, 2)


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def raw(name: str) -> bytes:
    with open(path(name), "rb") as fh:
        data: bytes = fh.read()
    return data


def sample(name: str) -> Any:
    return json.loads(raw(name).decode("utf-8"))


def lines(fund: Optional[Dict[str, Any]] = None, baskets: Optional[List[Any]] = None, site: Optional[Dict[str, Any]] = None,
          settings: Optional[Dict[str, Any]] = None, nbbo: Optional[bytes] = None) -> List[str]:
    found = evaluate(("fund", "baskets", "nbbo", "site"), load_settings(settings or sample("settings.json")), load_fund(fund or sample("fund.json")),
                     load_baskets(baskets or sample("baskets.json")), load_nbbo(nbbo or raw("nbbo.csv")), load_site(site or sample("site.json")))
    return [f.line() for f in found]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def csv(*rows: str) -> bytes:
    return ("ts,bid,ask" + chr(10) + "".join(r + chr(10) for r in rows)).encode("utf-8")


def q(day: str, clock: str, bid: str, ask: str) -> str:
    return "%s %s,%s,%s" % (day, clock, bid, ask)


def weekdays(start: date, count: int) -> List[date]:
    out: List[date] = []
    while len(out) < count:
        if start.weekday() < 5:
            out.append(start)
        start += timedelta(days=1)
    return out


def tweak(name: str, **changes: Any) -> Dict[str, Any]:
    data: Dict[str, Any] = copy.deepcopy(sample(name))
    data.update(changes)
    return data


def run_site(flags: List[bool], **statement: Any) -> Dict[str, Any]:
    site = tweak("site.json", daily_series=[{"date": d.isoformat(), "nav": "30.00", "market_price": "30.70" if f else "30.01"}
                                           for d, f in zip(weekdays(date(2026, 9, 14), len(flags)), flags)])
    site["two_pct_statement"].update(statement)
    return site


def q3_site(extra: int = 0) -> Dict[str, Any]:
    days = [d for d in weekdays(date(2026, 7, 1), 70) if d <= date(2026, 9, 30)]
    site = tweak("site.json", daily_series=[{"date": d.isoformat(), "nav": "30.00", "market_price": ["30.02", "29.97", "30.00"][i % 3]} for i, d in enumerate(days)])
    site["history_table"][3].update(premium_days=len(days[0::3]) + extra, discount_days=len(days[1::3]))
    return site


def run_cli(*args: str) -> List[Any]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return [code, out.getvalue(), err.getvalue()]


def cli_files(prefix: str) -> List[str]:
    return ["--settings", path("settings.json"), path("fund.json"), path(prefix + "baskets.json"), path("nbbo.csv"), path(prefix + "site.json")]


class EtfSiteCheckTests(unittest.TestCase):
    def test_nav_synthetic_fund(self) -> None:
        v = values(load_fund(sample("fund.json")))
        assert v is not None
        self.assertEqual([v["net"], v["nav"], v["unit"]], [D("1522065.25"), D("30.4413"), D("152206.5")])
        coarse = values(load_fund(tweak("fund.json", nav_decimals=2)))
        assert coarse is not None
        self.assertEqual(coarse["nav"], D("30.44"))
        self.assertIn("fund nav-and-holdings info: net assets 1522065.25 / 50000 shares = NAV 30.4413", lines())
        stale = tweak("site.json", nav="30.4400")
        self.assertIn("site nav-and-holdings error: stated NAV 30.44 differs from the recomputed NAV 30.4413", lines(site=stale))
        self.assertTrue(has(lines(fund=tweak("fund.json", accrued_income="100.00", accrued_expenses="99.00")), "netted accruals are under one cent per share"))
        weights = copy.deepcopy(sample("fund.json"))
        weights["holdings"][2]["weight"] = "33.64"
        self.assertTrue(has(lines(fund=weights), "stated weights sum to 100.06 percent"))
        none = copy.deepcopy(sample("fund.json"))
        none["holdings"][0]["quantity"] = None
        out = lines(fund=none)
        self.assertIn("fund nav-and-holdings error: holding AAA has no quantity", out)
        self.assertIn("fund nav-and-holdings info: NAV not recomputed because a holding has no quantity", out)

        # Missing quantity skips only NAV-dependent calculations; independent site checks still run.
        out_bad = lines(fund=none, site=sample("bad_site.json"))
        self.assertIn("site premium-and-history error: premium or discount is stated in dollars (0.06); it must be a percent", out_bad)
        self.assertIn("site premium-and-history error: history table is stale: latest period_end 2026-06-30, expected 2026-09-30", out_bad)
        self.assertTrue(has(out_bad, "premium-and-history error: premium or discount above 2 percent for 9 consecutive trading days"))
        self.assertFalse(has(out_bad, "stated NAV"))
        self.assertFalse(has(out_bad, "premium or discount mismatch"))

    def test_cash_balancing_amount(self) -> None:
        out = lines()
        self.assertIn("baskets basket-cash info: ap AP1 sequence 1: unit value 152206.50, cash balancing amount 1271.50", out)
        self.assertIn("baskets basket-cash info: ap AP2 sequence 2: unit value 152206.50, cash balancing amount 51956.50", out)
        self.assertFalse(has(out, "basket-cash error"))
        close = sample("baskets.json")
        close[0]["stated_cash_balancing_amount"] = "1271.51"
        self.assertFalse(has(lines(baskets=close), "mismatch"))
        close[0]["stated_cash_balancing_amount"] = "1271.52"
        self.assertIn("baskets basket-cash error: ap AP1 sequence 1: cash balancing amount mismatch: expected 1271.50, stated 1271.52", lines(baskets=close))
        self.assertTrue(has(lines(fund=tweak("fund.json", creation_unit_shares="10000")), "unit value 304413.00"))

    def test_cash_in_lieu_marks_custom(self) -> None:
        bad = sample("baskets.json")
        bad[1]["stated_custom"] = False
        self.assertIn("baskets basket-cash error: ap AP2 sequence 2: has cash in lieu and differs from the initial basket but stated_custom is false", lines(baskets=bad))
        bad[1]["stated_custom"], bad[0]["stated_custom"] = True, True
        self.assertIn("baskets basket-cash warn: ap AP1 sequence 1: marked custom but it is pro rata, in kind and the initial basket", lines(baskets=bad))

    def test_second_basket_same_day_custom(self) -> None:
        second = sample("baskets.json")
        second[1] = {"ap_id": "AP2", "basket": [{"ticker": "AAA", "quantity": "3100"}, {"ticker": "BBB", "quantity": "1000"}, {"ticker": "CCC", "quantity": "500"}],
                     "cash_in_lieu": [], "stated_cash_balancing_amount": None, "stated_custom": False, "sequence": 2}
        self.assertIn("baskets basket-cash error: ap AP2 sequence 2: not pro rata and differs from the initial basket but stated_custom is false", lines(baskets=second))
        second[1]["stated_custom"] = True
        self.assertFalse(has(lines(baskets=second), "basket-cash error"))

    def test_missing_cusip_error(self) -> None:
        fund = copy.deepcopy(sample("fund.json"))
        fund["holdings"][2]["cusip"] = None
        self.assertIn("fund nav-and-holdings error: holding CCC has no CUSIP or other identifier", lines(fund=fund))
        for bad in ("", "ABC"):
            fund["holdings"][2]["cusip"] = bad
            with self.assertRaises(InputError):
                load_fund(fund)

    def test_premium_percent_not_dollars(self) -> None:
        self.assertEqual([premium_pct(D("30.50"), D("30.4413")), premium_pct(D("30.38"), D("30.4413"))], [D("0.19"), D("-0.20")])
        self.assertFalse(has(lines(), "premium-and-history error"))
        site = copy.deepcopy(sample("site.json"))
        site["market_price"], site["premium_discount"]["value"] = "30.38", "-0.20"
        self.assertFalse(has(lines(site=site), "mismatch"))
        site["premium_discount"]["unit"] = "dollars"
        self.assertIn("site premium-and-history error: premium or discount is stated in dollars (-0.2); it must be a percent", lines(site=site))
        site["premium_discount"].update({"unit": "percent", "value": "0.19"})
        self.assertIn("site premium-and-history error: premium or discount mismatch: expected -0.20 percent, stated 0.19", lines(site=site))
        mid = tweak("settings.json", market_price_basis="midpoint")
        self.assertIn("site premium-and-history error: premium or discount mismatch: expected 0.02 percent, stated 0.19", lines(settings=mid))
        with self.assertRaises(InputError):
            lines(settings=mid, nbbo=csv(q("2026-10-01", "10:00:00", "30.44", "30.45")))

    def test_history_table_stale_quarter(self) -> None:
        self.assertIn("site premium-and-history error: history table is stale: latest period_end 2026-06-30, expected 2026-09-30", lines(site=sample("bad_site.json")))
        self.assertEqual([latest_quarter_end(date(2026, 10, 2)), latest_quarter_end(date(2026, 12, 31)), latest_quarter_end(date(2027, 1, 5))],
                         [date(2026, 9, 30), date(2026, 12, 31), date(2026, 12, 31)])
        self.assertEqual(required_ends(AS_OF), [date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)])
        self.assertEqual(required_ends(date(2027, 1, 5)), [date(2026, 12, 31)])
        self.assertTrue(has(lines(site=q3_site()), "history 2026-09-30 recounted: 22 premium, 22 discount, 22 at NAV days"))
        self.assertFalse(has(lines(site=q3_site()), "mismatch"))
        self.assertTrue(has(lines(site=q3_site(1)), "error: history 2026-09-30 mismatch: expected 22 premium and 22 discount days, stated 23 and 22"))
        self.assertTrue(has(lines(), "not recounted because daily_series does not cover them: 2025-12-31, 2026-03-31, 2026-06-30, 2026-09-30"))
        gap = copy.deepcopy(sample("site.json"))
        del gap["history_table"][1]
        self.assertIn("site premium-and-history error: history table has no row for period_end 2026-03-31", lines(site=gap))
        gap["history_table"] = []
        self.assertTrue(has(lines(site=gap), "latest period_end none, expected 2026-09-30"))

    def test_history_gaps_and_unsupported_period_end(self) -> None:
        sparse = tweak("site.json", daily_series=[
            {"date": "2026-07-01", "nav": "30.00", "market_price": "30.05"},
            {"date": "2026-09-30", "nav": "30.00", "market_price": "29.95"},
        ])
        out = lines(site=sparse)
        self.assertTrue(has(out, "not recounted because daily_series does not cover them: 2025-12-31, 2026-03-31, 2026-06-30, 2026-09-30"))
        self.assertFalse(has(out, "history 2026-09-30 mismatch"))

        holiday = q3_site()
        holiday["daily_series"] = [x for x in holiday["daily_series"] if x["date"] != "2026-09-07"]
        p_days = sum(1 for x in holiday["daily_series"] if D(x["market_price"]) > D(x["nav"]))
        d_days = sum(1 for x in holiday["daily_series"] if D(x["market_price"]) < D(x["nav"]))
        holiday["history_table"][3].update(premium_days=p_days, discount_days=d_days)
        self.assertTrue(has(lines(site=holiday), "history 2026-09-30 recounted:"))

        two_day_gap = q3_site()
        two_day_gap["daily_series"] = [x for x in two_day_gap["daily_series"] if x["date"] not in ("2026-08-11", "2026-08-12")]
        self.assertTrue(has(lines(site=two_day_gap), "not recounted because daily_series does not cover them: 2025-12-31, 2026-03-31, 2026-06-30, 2026-09-30"))

        every_other_day = q3_site()
        every_other_day["daily_series"] = every_other_day["daily_series"][::2]
        out_alt = lines(site=every_other_day)
        self.assertTrue(has(out_alt, "not recounted because daily_series does not cover them: 2025-12-31, 2026-03-31, 2026-06-30, 2026-09-30"))
        self.assertFalse(has(out_alt, "history 2026-09-30 mismatch"))

        for bad_end in ("2026-01-31", "2026-07-15", "2026-09-29"):
            bad = copy.deepcopy(sample("site.json"))
            bad["history_table"].append({"period_end": bad_end, "premium_days": 1, "discount_days": 1})
            with self.assertRaises(InputError):
                load_site(bad)

    def test_zero_recomputed_nav_controlled_diagnostic(self) -> None:
        zero_fund = copy.deepcopy(sample("fund.json"))
        for h in zero_fund["holdings"]:
            h["price"] = "0"
        zero_fund["cash"] = "0"
        zero_fund["accrued_income"] = "0"
        zero_fund["accrued_expenses"] = "0"
        out = lines(fund=zero_fund)
        self.assertIn("site premium-and-history error: premium or discount cannot be computed because recomputed NAV is 0.0000 (must be above 0)", out)
        self.assertTrue(has(out, "history rows not recounted"))

        tiny_fund = copy.deepcopy(zero_fund)
        tiny_fund["cash"] = "1.00"
        tiny_fund["nav_decimals"] = 2
        out_tiny = lines(fund=tiny_fund)
        self.assertIn("site premium-and-history error: premium or discount cannot be computed because recomputed NAV is 0.00 (must be above 0)", out_tiny)

    def test_two_percent_run_eight_days(self) -> None:
        self.assertFalse(has(lines(site=run_site([False] + [True] * 7 + [False])), "above 2 percent"))
        eight = lines(site=run_site([False] + [True] * 8 + [False]))
        self.assertIn("site premium-and-history error: premium or discount above 2 percent for 8 consecutive trading days (2026-09-15 to 2026-09-24); no statement is posted, one was due by 2026-09-25", eight)
        self.assertTrue(has(lines(site=run_site([True] * 8)), "one was due by 2026-09-24"))
        ok = lines(site=run_site([False] + [True] * 8 + [False], posted=True, posted_date="2026-09-25"))
        self.assertTrue(has(ok, "premium-and-history info: premium or discount above 2 percent for 8"))
        self.assertFalse(has(ok, "premium-and-history error: premium or discount above"))
        late = lines(site=run_site([False] + [True] * 8 + [False], posted=True, posted_date="2026-09-28"))
        self.assertTrue(has(late, "statement posted 2026-09-28, after the due date 2026-09-25"))
        gone = lines(site=run_site([False], posted=True, posted_date="2026-01-05", removed_date="2026-12-31"))
        self.assertIn("site premium-and-history error: the 2 percent statement was removed 2026-12-31, within one year of posting 2026-01-05", gone)
        self.assertFalse(has(lines(site=run_site([False], posted=True, posted_date="2025-01-05", removed_date="2026-01-05")), "was removed"))
        with self.assertRaises(InputError):
            load_site(run_site([False], posted=True, posted_date=None))

        # Eighth qualifying trading day on fund.as_of (2026-10-02): deadline is 2026-10-05, not overdue yet.
        due_future = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 23), 8)
        ])
        out_future = lines(site=due_future)
        self.assertIn(
            "site premium-and-history info: premium or discount above 2 percent for 8 consecutive trading days (2026-09-23 to 2026-10-02); no statement is posted yet, one is due by 2026-10-05",
            out_future,
        )
        self.assertFalse(has(out_future, "premium-and-history error: premium or discount above"))

        # Deadline equal to fund.as_of (2026-10-02) with no statement posted is overdue.
        due_today = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 22), 8)
        ])
        self.assertIn(
            "site premium-and-history error: premium or discount above 2 percent for 8 consecutive trading days (2026-09-22 to 2026-10-01); no statement is posted, one was due by 2026-10-02",
            lines(site=due_today),
        )

        # Sparse observations months apart, across a 2-weekday gap, or every other weekday are not consecutive.
        monthly = tweak("site.json", daily_series=[
            {"date": "2026-%02d-01" % m, "nav": "30.00", "market_price": "30.70"}
            for m in range(1, 9)
        ])
        self.assertFalse(has(lines(site=monthly), "above 2 percent"))

        split_gap = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 7), 4) + weekdays(date(2026, 9, 15), 4)
        ])
        self.assertFalse(has(lines(site=split_gap), "above 2 percent"))

        alternating = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 1), 16)[::2]
        ])
        self.assertFalse(has(lines(site=alternating), "above 2 percent"))

        # A single omitted ordinary weekday (not a market holiday) breaks run continuity.
        missing_weekday = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 14), 9) if d != date(2026, 9, 16)
        ])
        self.assertFalse(has(lines(site=missing_weekday), "above 2 percent"))

        # A single omitted ordinary weekday after the eighth day does not push the deadline out.
        missing_after = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 14), 8)
        ] + [{"date": "2026-09-25", "nav": "30.00", "market_price": "30.01"}])
        missing_after["two_pct_statement"].update(posted=True, posted_date="2026-09-25")
        self.assertIn(
            "statement posted 2026-09-25, after the due date 2026-09-24",
            "\n".join(lines(site=missing_after)),
        )

        # A single weekday market holiday (Labor Day 2026-09-07) still counts as consecutive.
        with_holiday = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 3), 9) if d != date(2026, 9, 7)
        ])
        self.assertIn(
            "site premium-and-history error: premium or discount above 2 percent for 8 consecutive trading days (2026-09-03 to 2026-09-15); no statement is posted, one was due by 2026-09-16",
            lines(site=with_holiday),
        )

        # Market holiday immediately after the eighth day (Labor Day 2026-09-07) shifts deadline to Tuesday 2026-09-08.
        holiday_deadline = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 8, 26), 8)
        ])
        self.assertIn(
            "one was due by 2026-09-08",
            "\n".join(lines(site=holiday_deadline)),
        )

        # Gap after the eighth day computes deadline as next weekday, not the distant next observation.
        gap_after = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2026, 9, 14), 8)
        ] + [{"date": "2026-10-02", "nav": "30.00", "market_price": "30.01"}])
        self.assertIn(
            "one was due by 2026-09-24",
            "\n".join(lines(site=gap_after)),
        )

        # Exceptional U.S. exchange closure (2025-01-09 national day of mourning) preserves continuity and shifts deadline to 2025-01-10.
        mourning_run = tweak("site.json", daily_series=[
            {"date": d, "nav": "30.00", "market_price": "30.70"}
            for d in ("2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08", "2025-01-10", "2025-01-13", "2025-01-14")
        ])
        self.assertIn(
            "site premium-and-history error: premium or discount above 2 percent for 8 consecutive trading days (2025-01-02 to 2025-01-14); no statement is posted, one was due by 2025-01-15",
            lines(site=mourning_run),
        )
        mourning_deadline = tweak("site.json", daily_series=[
            {"date": d, "nav": "30.00", "market_price": "30.70"}
            for d in ("2024-12-27", "2024-12-30", "2024-12-31", "2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08")
        ])
        mourning_deadline["two_pct_statement"].update(posted=True, posted_date="2025-01-10")
        out_mourning = lines(site=mourning_deadline)
        self.assertIn(
            "site premium-and-history info: premium or discount above 2 percent for 8 consecutive trading days (2024-12-27 to 2025-01-08); statement posted 2025-01-10, due 2025-01-10",
            out_mourning,
        )
        self.assertFalse(has(out_mourning, "premium-and-history error: premium or discount above"))

        # Statement removed before a later qualifying run does not satisfy that run's posting requirement.
        stale_removed = lines(site=run_site([False] + [True] * 8 + [False], posted=True, posted_date="2024-01-01", removed_date="2025-01-01"))
        self.assertIn(
            "site premium-and-history error: premium or discount above 2 percent for 8 consecutive trading days (2026-09-15 to 2026-09-24); statement posted 2024-01-01 was removed 2025-01-01, leaving none posted by the due date 2026-09-25",
            stale_removed,
        )
        self.assertFalse(has(stale_removed, "premium-and-history info: premium or discount above"))

        # Statement removed on the due date itself also does not satisfy the run.
        removed_on_due = lines(site=run_site([False] + [True] * 8 + [False], posted=True, posted_date="2024-01-01", removed_date="2026-09-25"))
        self.assertTrue(has(removed_on_due, "premium-and-history error: premium or discount above 2 percent"))
        self.assertFalse(has(removed_on_due, "premium-and-history info: premium or discount above"))

        # Statement kept past due date but removed within one year of the later qualifying run is rejected.
        removed_after_due = lines(site=run_site([False] + [True] * 8 + [False], posted=True, posted_date="2024-01-01", removed_date="2026-09-26"))
        self.assertTrue(has(removed_after_due, "within one year of the qualifying run"))
        self.assertFalse(has(removed_after_due, "premium-and-history info: premium or discount above"))

        # Prior removed statement with a new run whose deadline is still after fund.as_of is info (not yet overdue).
        due_future_removed = copy.deepcopy(due_future)
        due_future_removed["two_pct_statement"].update(posted=True, posted_date="2024-01-01", removed_date="2025-01-01")
        out_future_removed = lines(site=due_future_removed)
        self.assertIn(
            "site premium-and-history info: premium or discount above 2 percent for 8 consecutive trading days (2026-09-23 to 2026-10-02); prior statement was removed 2025-01-01, a new statement is due by 2026-10-05",
            out_future_removed,
        )
        self.assertFalse(has(out_future_removed, "premium-and-history error: premium or discount above"))

        # Statement kept for at least one full year after a historical run remains valid.
        hist_ok = tweak("site.json", daily_series=[
            {"date": d.isoformat(), "nav": "30.00", "market_price": "30.70"}
            for d in weekdays(date(2025, 9, 15), 8)
        ])
        hist_ok["two_pct_statement"].update(posted=True, posted_date="2025-09-25", removed_date="2026-09-25")
        out_hist_ok = lines(site=hist_ok)
        self.assertTrue(has(out_hist_ok, "premium-and-history info: premium or discount above 2 percent"))
        self.assertFalse(has(out_hist_ok, "premium-and-history error: premium or discount above"))
        self.assertFalse(has(out_hist_ok, "was removed"))

        # Older statement remaining posted through a later run (8th day 2025-09-24, deadline 2025-09-25)
        # must remain posted for one year from the posting deadline (2026-09-25), not the 8th day (2026-09-24).
        renewed_short = copy.deepcopy(hist_ok)
        renewed_short["two_pct_statement"].update(posted=True, posted_date="2024-01-01", removed_date="2026-09-24")
        out_renewed_short = lines(site=renewed_short)
        self.assertTrue(has(out_renewed_short, "within one year of the qualifying run"))
        self.assertFalse(has(out_renewed_short, "premium-and-history info: premium or discount above"))

        renewed_ok = copy.deepcopy(hist_ok)
        renewed_ok["two_pct_statement"].update(posted=True, posted_date="2024-01-01", removed_date="2026-09-25")
        out_renewed_ok = lines(site=renewed_ok)
        self.assertTrue(has(out_renewed_ok, "premium-and-history info: premium or discount above 2 percent"))
        self.assertFalse(has(out_renewed_ok, "premium-and-history error: premium or discount above"))
        self.assertFalse(has(out_renewed_ok, "was removed"))

    def test_median_even_and_odd(self) -> None:
        self.assertEqual([median([D(3), D(1), D(2)]), median([D(4), D(1), D(3), D(2)]), median([])], [D(2), D("2.5"), None])
        self.assertEqual([pct(D("0.00045")), pct(D("0.000449")), pct(D("0.00055"))], [D("0.05"), D("0.04"), D("0.06")])
        settings = load_settings(sample("settings.json"))
        three = [q("2026-10-01", "10:00:%02d" % (10 * i), "30.00", "30.0%d" % i) for i in (1, 2, 3)]
        self.assertEqual([compute(load_nbbo(csv(*three[:n])), AS_OF, settings, "include")["median"] for n in (3, 2)], [D("0.07"), D("0.05")])
        edge = load_nbbo(csv(q("2026-09-03", "09:30:00", "30.00", "30.03"), q("2026-09-02", "10:00:00", "30.00", "30.03"), q("2026-10-02", "15:59:50", "30.00", "30.03"),
                             q("2026-10-02", "16:00:00", "30.00", "30.03"), q("2026-10-02", "09:29:50", "30.00", "30.03"), q("2026-11-27", "13:00:00", "30.00", "30.03")))
        res = compute(edge, AS_OF, settings, "include")
        self.assertEqual([res["counted"], res["outside"], compute(edge, date(2026, 11, 27), settings, "include")["counted"]], [2, 4, 0])
        self.assertTrue(has(lines(nbbo=csv(q("2026-09-02", "10:00:00", "30.00", "30.03"))), "median-spread error: no usable regular-session snapshots"))

    def test_locked_policy_changes_median(self) -> None:
        settings = load_settings(sample("settings.json"))
        rows = load_nbbo(raw("nbbo.csv"))
        self.assertEqual([compute(rows, AS_OF, settings, p)["median"] for p in ("include", "exclude")], [D("0.05"), D("0.07")])
        self.assertIn("nbbo median-spread info: the locked policy changes the result: include gives 0.05, exclude gives 0.07; using include", lines())
        site = tweak("site.json", median_spread="0.07")
        self.assertIn("site median-spread error: median spread mismatch: expected 0.05 percent, stated 0.07", lines(site=site))
        flip = tweak("settings.json", locked="exclude")
        self.assertFalse(has(lines(site=site, settings=flip), "median spread mismatch"))
        self.assertIn("site median-spread error: median spread mismatch: expected 0.07 percent, stated 0.05", lines(settings=flip))

    def test_crossed_quote_policy(self) -> None:
        out = lines()
        self.assertTrue(has(out, "from 5 snapshots (3 outside the window or session, 1 locked, 1 crossed, 0 without a midpoint)"))
        self.assertFalse(has(out, "crossed quote(s)"))
        out = lines(settings=tweak("settings.json", crossed="error"))
        self.assertIn("nbbo median-spread error: 1 crossed quote(s), the first at 2026-10-02 12:00:00; the crossed policy is error", out)
        self.assertTrue(has(out, "median spread 0.05 percent"))

    def test_spread_label_warning(self) -> None:
        def label(text: str) -> List[str]:
            return lines(site=tweak("site.json", spread_label=text))

        self.assertFalse(has(label("30-day median bid-ask spread"), "warn"))
        self.assertFalse(has(label("30-Day Median Bid-Ask Spread"), "warn"))
        self.assertIn("site median-spread warn: spread_label 'median bid-ask spread' should say 30-day median", label("median bid-ask spread"))
        self.assertTrue(has(label("30-day bid-ask spread"), "median-spread warn"))

    def test_float_input_exit_2(self) -> None:
        args = cli_files("")
        args[2] = path("float.json")
        code, out, err = run_cli(*args)
        self.assertEqual([code, out], [2, ""])
        self.assertEqual(err, "error: %s: a float literal is not allowed; use a decimal string" % path("float.json") + chr(10))
        self.assertEqual([run_cli("--bogus")[0], run_cli()[0], run_cli("--settings", path("settings.json"), path("fund.json"))[0]], [2, 2, 2])
        args = cli_files("")
        args[4] = path("settings.json")
        self.assertIn("the header must be ts,bid,ask", run_cli(*args)[2])
        args[4] = path("missing.csv")
        self.assertEqual(run_cli(*args)[0], 2)
        with self.assertRaises(InputError):
            load_settings(tweak("settings.json", locked="maybe"))
        with self.assertRaises(InputError):
            load_fund(tweak("fund.json", as_of="2026-13-01"))

    def test_cli_clean_sample_exit_0(self) -> None:
        code, out, err = run_cli(*cli_files(""))
        self.assertEqual([code, err], [0, ""])
        self.assertTrue(out.endswith("files: 5, errors: 0, warnings: 0" + chr(10)))
        self.assertTrue(all(32 <= ord(c) < 127 or c == chr(10) for c in out))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = run_cli(*cli_files("bad_"))
        self.assertEqual([code, err], [1, ""])
        for check in ("basket-cash error", "median-spread error", "premium-and-history error", "median-spread warn", "nav-and-holdings error"):
            self.assertIn(check, out)
        self.assertTrue(out.endswith("files: 5, errors: 8, warnings: 1" + chr(10)))


if __name__ == "__main__":
    unittest.main()
