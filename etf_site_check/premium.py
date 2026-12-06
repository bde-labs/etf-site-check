from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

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


def _observed_weekday(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, 12, 31) if month == 12 else date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _good_friday(year: int) -> date:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day) - timedelta(days=2)


_EXCEPTIONAL_US_MARKET_CLOSURES: Set[date] = {
    date(1985, 9, 27),   # Hurricane Gloria
    date(1994, 4, 27),   # National Day of Mourning (Richard Nixon)
    date(2001, 9, 11),   # September 11 attacks
    date(2001, 9, 12),
    date(2001, 9, 13),
    date(2001, 9, 14),
    date(2004, 6, 11),   # National Day of Mourning (Ronald Reagan)
    date(2007, 1, 2),    # National Day of Mourning (Gerald Ford)
    date(2012, 10, 29),  # Hurricane Sandy
    date(2012, 10, 30),
    date(2018, 12, 5),   # National Day of Mourning (George H. W. Bush)
    date(2025, 1, 9),    # National Day of Mourning (Jimmy Carter)
}


@lru_cache(maxsize=None)
def _us_market_holidays(year: int) -> Set[date]:
    holidays: Set[date] = {
        _nth_weekday(year, 2, 0, 3),
        _good_friday(year),
        _last_weekday(year, 5, 0),
        _observed_weekday(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4),
        _observed_weekday(date(year, 12, 25)),
    }
    if year >= 1998:
        holidays.add(_nth_weekday(year, 1, 0, 3))
    new_year = date(year, 1, 1)
    if new_year.weekday() == 6:
        holidays.add(date(year, 1, 2))
    elif new_year.weekday() < 5:
        holidays.add(new_year)
    if year >= 2022:
        holidays.add(_observed_weekday(date(year, 6, 19)))
    return holidays


def _is_market_closed(day: date) -> bool:
    return day.weekday() >= 5 or day in _us_market_holidays(day.year) or day in _EXCEPTIONAL_US_MARKET_CLOSURES


def _consecutive_trading_days(prev_day: date, next_day: date) -> bool:
    if next_day <= prev_day:
        return False
    cur = prev_day + timedelta(days=1)
    while cur < next_day:
        if not _is_market_closed(cur):
            return False
        cur += timedelta(days=1)
    return True


def runs(series: List[Dict[str, Any]]) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    i = 0
    while i < len(series):
        if abs(series[i]["market"] - series[i]["nav"]) / series[i]["nav"] > TWO:
            j = i + 1
            while (
                j < len(series)
                and _consecutive_trading_days(series[j - 1]["date"], series[j]["date"])
                and abs(series[j]["market"] - series[j]["nav"]) / series[j]["nav"] > TWO
            ):
                j += 1
            out.append((i, j - i))
            i = j
        else:
            i += 1
    return out


def next_trading_day(series: List[Dict[str, Any]], index: int) -> date:
    d = series[index]["date"] + timedelta(days=1)
    while _is_market_closed(d):
        d += timedelta(days=1)
    if index + 1 < len(series) and series[index + 1]["date"] < d:
        obs: date = series[index + 1]["date"]
        return obs
    return d


def statement_deadline(series: List[Dict[str, Any]], first: int) -> Tuple[date, date]:
    eighth = first + RUN - 1
    return series[eighth]["date"], next_trading_day(series, eighth)


def posted_in_time(posted: bool, posted_date: Optional[date], deadline: date, removed_date: Optional[date] = None) -> bool:
    return posted and posted_date is not None and posted_date <= deadline and (removed_date is None or removed_date > deadline)
