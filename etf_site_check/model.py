import csv
import json
from datetime import date, datetime
from decimal import Decimal, getcontext
from typing import Any, Callable, Dict, List, Optional, Tuple

from .premium import QUARTER_ENDS

getcontext().prec = 60
DIGITS = "0123456789"
IDCHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
LOCKED = ("include", "exclude")
CROSSED = ("exclude", "error")
BASES = ("close", "midpoint")
UNITS = ("percent", "dollars")
MAX_BYTES = 1000000
MAX_ROWS = 20000


class InputError(Exception):
    pass


class Obj:
    def __init__(self, v: Dict[str, Any]) -> None:
        self.__dict__.update(v)


def _obj(v: Any, keys: Tuple[str, ...], where: str) -> Dict[str, Any]:
    if not isinstance(v, dict) or sorted(v) != sorted(keys):
        raise InputError("%s must be an object with exactly the keys %s" % (where, ", ".join(keys)))
    return v


def _dec(v: Any, where: str, signed: bool = False) -> Decimal:
    s = v[1:] if signed and isinstance(v, str) and v[:1] == "-" else v
    if not isinstance(s, str) or not 0 < len(s) <= 20 or s.count(".") > 1 or s[0] == "." or s[-1] == "." or any(c not in DIGITS + "." for c in s):
        raise InputError("%s must be a decimal string" % where)
    return Decimal(v)


def _opt(v: Any, where: str, signed: bool = False) -> Optional[Decimal]:
    return None if v is None else _dec(v, where, signed)


def _int(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise InputError("%s must be an integer from %d to %d" % (where, low, high))
    return v


def _bool(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError("%s must be true or false" % where)
    return v


def _text(v: Any, where: str, high: int) -> str:
    if not isinstance(v, str) or not 1 <= len(v) <= high or any(not 32 <= ord(c) < 127 for c in v):
        raise InputError("%s must be 1 to %d ASCII characters" % (where, high))
    return v


def _id(v: Any, where: str) -> str:
    if not isinstance(v, str) or not 1 <= len(v) <= 12 or any(c not in IDCHARS for c in v):
        raise InputError("%s must be 1 to 12 letters or digits" % where)
    return v


def _date(v: Any, where: str) -> date:
    if not isinstance(v, str) or len(v) != 10 or v[4] != "-" or v[7] != "-" or any(c not in DIGITS for c in v[:4] + v[5:7] + v[8:]):
        raise InputError("%s must be a date like 2026-12-01" % where)
    try:
        return date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError("%s must be a real date" % where)


def _opt_date(v: Any, where: str) -> Optional[date]:
    return None if v is None else _date(v, where)


def _list(v: Any, where: str, high: int, item: Callable[[Any, str], Any]) -> List[Any]:
    if not isinstance(v, list) or len(v) > high:
        raise InputError("%s must be a list of at most %d items" % (where, high))
    return [item(x, "%s[%d]" % (where, i)) for i, x in enumerate(v)]


def _holding(x: Any, w: str) -> Dict[str, Any]:
    o = _obj(x, ("ticker", "cusip", "description", "quantity", "price", "weight"), w)
    cusip = o["cusip"]
    if cusip is not None and (not isinstance(cusip, str) or len(cusip) != 9 or any(c not in IDCHARS[:62] for c in cusip)):
        raise InputError("%s.cusip must be null or 9 letters or digits" % w)
    return {"ticker": _id(o["ticker"], w + ".ticker"), "cusip": cusip, "description": _text(o["description"], w + ".description", 60),
            "quantity": _opt(o["quantity"], w + ".quantity"), "price": _dec(o["price"], w + ".price"), "weight": _opt(o["weight"], w + ".weight")}


def load_fund(data: Any) -> Obj:
    keys = ("as_of", "holdings", "cash", "accrued_income", "accrued_expenses", "shares_outstanding", "nav_decimals", "creation_unit_shares")
    d = dict(_obj(data, keys, "fund"))
    d["as_of"] = _date(d["as_of"], "as_of")
    d["holdings"] = _list(d["holdings"], "holdings", 500, _holding)
    if not d["holdings"] or len({h["ticker"] for h in d["holdings"]}) != len(d["holdings"]):
        raise InputError("holdings must be a non-empty list with unique tickers")
    for k in ("cash", "accrued_income", "accrued_expenses", "shares_outstanding", "creation_unit_shares"):
        d[k] = _dec(d[k], k)
    if d["shares_outstanding"] <= 0 or d["creation_unit_shares"] <= 0:
        raise InputError("shares_outstanding and creation_unit_shares must be above 0")
    d["nav_decimals"] = _int(d["nav_decimals"], "nav_decimals", 2, 6)
    return Obj(d)


def _line(x: Any, w: str) -> Dict[str, Any]:
    o = _obj(x, ("ticker", "quantity"), w)
    return {"ticker": _id(o["ticker"], w + ".ticker"), "quantity": _dec(o["quantity"], w + ".quantity")}


def _basket(x: Any, w: str) -> Dict[str, Any]:
    o = _obj(x, ("ap_id", "basket", "cash_in_lieu", "stated_cash_balancing_amount", "stated_custom", "sequence"), w)
    b = _list(o["basket"], w + ".basket", 500, _line)
    c = _list(o["cash_in_lieu"], w + ".cash_in_lieu", 500, _line)
    if not b or len({x["ticker"] for x in b + c}) != len(b + c):
        raise InputError("%s needs at least one basket line and no ticker twice" % w)
    return {"ap": _id(o["ap_id"], w + ".ap_id"), "basket": b, "cil": c, "stated": _opt(o["stated_cash_balancing_amount"], w + ".stated_cash_balancing_amount", True),
            "custom": _bool(o["stated_custom"], w + ".stated_custom"), "seq": _int(o["sequence"], w + ".sequence", 1, 100000)}


def load_baskets(data: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = _list(data, "baskets", 200, _basket)
    if len({x["seq"] for x in out}) != len(out):
        raise InputError("basket sequence numbers must be unique")
    return sorted(out, key=lambda x: x["seq"])


def _period(x: Any, w: str) -> Dict[str, Any]:
    o = _obj(x, ("period_end", "premium_days", "discount_days"), w)
    end = _date(o["period_end"], w + ".period_end")
    if (end.month, end.day) not in QUARTER_ENDS:
        raise InputError("%s.period_end must be a calendar quarter or year end (03-31, 06-30, 09-30, or 12-31)" % w)
    return {"end": end, "premium": _int(o["premium_days"], w + ".premium_days", 0, 400),
            "discount": _int(o["discount_days"], w + ".discount_days", 0, 400)}


def _day(x: Any, w: str) -> Dict[str, Any]:
    o = _obj(x, ("date", "nav", "market_price"), w)
    d = {"date": _date(o["date"], w + ".date"), "nav": _dec(o["nav"], w + ".nav"), "market": _dec(o["market_price"], w + ".market_price")}
    if d["nav"] <= 0:
        raise InputError("%s.nav must be above 0" % w)
    return d


def load_site(data: Any) -> Obj:
    keys = ("nav", "market_price", "premium_discount", "history_table", "median_spread", "spread_label", "two_pct_statement", "daily_series")
    d = dict(_obj(data, keys, "site"))
    d["nav"], d["median_spread"] = _opt(d["nav"], "nav"), _opt(d["median_spread"], "median_spread", True)
    d["market"] = _dec(d["market_price"], "market_price")
    pd = _obj(d["premium_discount"], ("value", "unit"), "premium_discount")
    if pd["unit"] not in UNITS:
        raise InputError("premium_discount.unit must be one of %s" % ", ".join(UNITS))
    d["pd_value"], d["pd_unit"] = _dec(pd["value"], "premium_discount.value", True), pd["unit"]
    d["history"] = _list(d["history_table"], "history_table", 100, _period)
    d["label"] = _text(d["spread_label"], "spread_label", 80)
    st = _obj(d["two_pct_statement"], ("posted", "posted_date", "removed_date"), "two_pct_statement")
    d["posted"], d["posted_date"] = _bool(st["posted"], "two_pct_statement.posted"), _opt_date(st["posted_date"], "two_pct_statement.posted_date")
    d["removed_date"] = _opt_date(st["removed_date"], "two_pct_statement.removed_date")
    if d["posted"] != (d["posted_date"] is not None) or (d["removed_date"] is not None and d["posted_date"] is None):
        raise InputError("two_pct_statement.posted_date is set exactly when posted is true, and removed_date needs a posted_date")
    d["series"] = _list(d["daily_series"], "daily_series", 800, _day)
    if any(b["date"] <= a["date"] for a, b in zip(d["series"], d["series"][1:])):
        raise InputError("daily_series dates must be strictly increasing")
    return Obj(d)


def load_settings(data: Any) -> Obj:
    d = dict(_obj(data, ("locked", "crossed", "session", "early_closes", "market_price_basis"), "settings"))
    if d["locked"] not in LOCKED or d["crossed"] not in CROSSED or d["market_price_basis"] not in BASES or d["session"] != "regular":
        raise InputError("settings.locked must be one of %s, crossed one of %s, session regular and market_price_basis one of %s" % (
            ", ".join(LOCKED), ", ".join(CROSSED), ", ".join(BASES)))
    d["early"] = _list(d["early_closes"], "settings.early_closes", 30, _date)
    return Obj(d)


def _stamp(v: str, w: str) -> datetime:
    if len(v) != 19 or v[4] != "-" or v[7] != "-" or v[10] != " " or v[13] != ":" or v[16] != ":" or any(c not in DIGITS for c in v[:4] + v[5:7] + v[8:10] + v[11:13] + v[14:16] + v[17:]):
        raise InputError("%s must be a time like 2026-10-02 09:30:10" % w)
    try:
        return datetime(int(v[:4]), int(v[5:7]), int(v[8:10]), int(v[11:13]), int(v[14:16]), int(v[17:]))
    except ValueError:
        raise InputError("%s must be a real time" % w)


def load_nbbo(raw: bytes) -> List[Dict[str, Any]]:
    try:
        lines = [x[:-1] if x[-1:] == chr(13) else x for x in raw.decode("utf-8").split(chr(10))]
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    while lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != "ts,bid,ask":
        raise InputError("the header must be ts,bid,ask")
    if len(lines) - 1 > MAX_ROWS:
        raise InputError("more than %d rows" % MAX_ROWS)
    out: List[Dict[str, Any]] = []
    for n, row in enumerate(csv.reader(lines[1:]), 2):
        if len(row) != 3:
            raise InputError("row %d must have 3 columns" % n)
        out.append({"ts": _stamp(row[0], "row %d ts" % n), "bid": _dec(row[1], "row %d bid" % n), "ask": _dec(row[2], "row %d ask" % n)})
    return out


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _read(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        raise InputError("cannot read file")
    if len(raw) > MAX_BYTES:
        raise InputError("larger than %d bytes" % MAX_BYTES)
    return raw


def read_json(path: str, loader: Callable[[Any], Any]) -> Any:
    raw = _read(path)
    try:
        return loader(json.loads(raw.decode("utf-8"), parse_float=_no_float, parse_constant=_no_float))
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    except (ValueError, RecursionError):
        raise InputError("invalid JSON")


def read_nbbo(path: str) -> List[Dict[str, Any]]:
    return load_nbbo(_read(path))
