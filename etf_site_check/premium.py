from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

STEP = Decimal("0.01")
TWO = Decimal("0.02")
RUN = 8
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))


def premium_pct(market: Decimal, nav: Decimal) -> Decimal:
    if nav <= 0:
        raise ValueError("nav must be above 0")
    return ((market - nav) / nav * 100).quantize(STEP, rounding=ROUND_HALF_UP)


def latest_quarter_end(as_of: date) -> date:
    ends = [date(y, m, d) for y in (as_of.year - 1, as_of.year) for m, d in QUARTER_ENDS]
    return max(e for e in ends if e <= as_of)


def required_ends(as_of: date) -> List[date]:
    latest = latest_quarter_end(as_of)
    year = latest.year if (latest.month, latest.day) == (12, 31) else latest.year - 1
    ends = [date(year, 12, 31)]
    ends += [date(y, m, d) for y in (year, year + 1) for m, d in QUARTER_ENDS if date(year, 12, 31) < date(y, m, d) <= latest]
    return ends


def period_start(end: date) -> date:
    if (end.month, end.day) not in QUARTER_ENDS:
        raise ValueError("unsupported period_end: %s" % end.isoformat())
    if (end.month, end.day) == (12, 31):
        return date(end.year, 1, 1)
    m = end.month - 2
    return date(end.year, m, 1)


def _skipped_weekdays(first: date, last: date) -> int:
    if last < first:
        return 0
    if (last - first).days >= 3:
        return 2
    return sum(1 for i in range((last - first).days + 1) if (first + timedelta(days=i)).weekday() < 5)


def covered(series: List[Dict[str, Any]], start: date, end: date) -> bool:
    days = [x["date"] for x in series if start <= x["date"] <= end]
    if not days:
        return False
    if _skipped_weekdays(start, days[0] - timedelta(days=1)) > 1:
        return False
    if _skipped_weekdays(days[-1] + timedelta(days=1), end) > 1:
        return False
    if any(_skipped_weekdays(a + timedelta(days=1), b - timedelta(days=1)) > 1 for a, b in zip(days, days[1:])):
        return False
    total_weekdays = sum(1 for i in range((end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5)
    present_weekdays = sum(1 for d in days if d.weekday() < 5)
    max_missing = 11 if (end.month, end.day) == (12, 31) else 4
    return total_weekdays - present_weekdays <= max_missing


def recount(series: List[Dict[str, Any]], start: date, end: date) -> Tuple[int, int, int]:
    days = [x for x in series if start <= x["date"] <= end]
    return (sum(1 for x in days if x["market"] > x["nav"]), sum(1 for x in days if x["market"] < x["nav"]), sum(1 for x in days if x["market"] == x["nav"]))


def runs(series: List[Dict[str, Any]]) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    i = 0
    while i < len(series):
        if abs(series[i]["market"] - series[i]["nav"]) / series[i]["nav"] > TWO:
            j = i
            while j < len(series) and abs(series[j]["market"] - series[j]["nav"]) / series[j]["nav"] > TWO:
                j += 1
            out.append((i, j - i))
            i = j
        else:
            i += 1
    return out


def next_trading_day(series: List[Dict[str, Any]], index: int) -> date:
    if index + 1 < len(series):
        d: date = series[index + 1]["date"]
        return d
    d = series[index]["date"] + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def statement_deadline(series: List[Dict[str, Any]], first: int) -> Tuple[date, date]:
    eighth = first + RUN - 1
    return series[eighth]["date"], next_trading_day(series, eighth)


def posted_in_time(posted: bool, posted_date: Optional[date], deadline: date) -> bool:
    return posted and posted_date is not None and posted_date <= deadline
