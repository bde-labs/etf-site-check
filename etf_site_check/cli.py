import sys
from typing import Any, List, Tuple

from .checks import Finding, basket_findings, holdings_findings, site_findings, spread_findings
from .model import InputError, Obj, load_baskets, load_fund, load_settings, load_site, read_json, read_nbbo

USAGE = "error: expected --settings FILE FUND BASKETS NBBO SITE"


def evaluate(names: Tuple[str, str, str, str], settings: Obj, fund: Obj, baskets: List[Any], rows: List[Any], site: Obj) -> List[Finding]:
    found: List[Finding] = []

    def add(name: str, check: str, severity: str, message: str) -> None:
        found.append(Finding(name, check, severity, message))

    holdings_findings(names[0], fund, add)
    basket_findings(names[1], fund, baskets, add)
    spread_findings(names[2], names[3], fund, site, rows, settings, add)
    site_findings(names[3], fund, site, rows, settings, add)
    return found


def main(argv: List[str]) -> int:
    if len(argv) != 6 or argv[0] != "--settings" or any(a == "" or a.startswith("--") for a in argv[1:]):
        print(USAGE, file=sys.stderr)
        return 2
    settings_f, fund_f, baskets_f, nbbo_f, site_f = argv[1:]
    where = settings_f
    try:
        settings = read_json(settings_f, load_settings)
        where = fund_f
        fund = read_json(fund_f, load_fund)
        where = baskets_f
        baskets = read_json(baskets_f, load_baskets)
        where = nbbo_f
        rows = read_nbbo(nbbo_f)
        where = site_f
        site = read_json(site_f, load_site)
        found = evaluate((fund_f, baskets_f, nbbo_f, site_f), settings, fund, baskets, rows, site)
    except InputError as exc:
        print("error: %s: %s" % (where, exc), file=sys.stderr)
        return 2
    for f in found:
        print(f.line())
    errors = sum(1 for f in found if f.severity == "error")
    warns = sum(1 for f in found if f.severity == "warn")
    print("files: 5, errors: %d, warnings: %d" % (errors, warns))
    return 1 if errors else 0


def main_cli() -> int:
    return main(sys.argv[1:])
