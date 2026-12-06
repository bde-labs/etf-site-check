# etf-site-check

Check made-up ETF website files against the daily items in SEC Rule 6c-11.

[![Checks](https://github.com/bde-labs/etf-site-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/etf-site-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/etf-site-check etf-site-check --settings path/to/settings.json path/to/fund.json path/to/baskets.json path/to/nbbo.csv path/to/site.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/etf-site-check
etf-site-check --settings path/to/settings.json path/to/fund.json path/to/baskets.json path/to/nbbo.csv path/to/site.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/etf-site-check.git && cd etf-site-check
python3 -B -m etf_site_check --settings samples/settings.json samples/fund.json samples/baskets.json samples/nbbo.csv samples/site.json
```

The bundled clean samples exit 0:

```
samples/fund.json nav-and-holdings info: net assets 1522065.25 / 50000 shares = NAV 30.4413
samples/baskets.json basket-cash info: ap AP1 sequence 1: unit value 152206.50, cash balancing amount 1271.50
samples/baskets.json basket-cash info: ap AP2 sequence 2: unit value 152206.50, cash balancing amount 51956.50
samples/nbbo.csv median-spread info: median spread 0.05 percent from 5 snapshots (3 outside the window or session, 1 locked, 1 crossed, 0 without a midpoint)
samples/nbbo.csv median-spread info: the locked policy changes the result: include gives 0.05, exclude gives 0.07; using include
samples/site.json premium-and-history info: premium or discount 0.19 percent (market 30.5 against NAV 30.4413)
samples/site.json premium-and-history info: history rows not recounted because daily_series does not cover them: 2025-12-31, 2026-03-31, 2026-06-30, 2026-09-30
files: 5, errors: 0, warnings: 0
```

An engineering checker and teaching aid for the daily website items of SEC Rule 6c-11 (17 CFR 270.6c-11) and Rule 2a-4 (17 CFR 270.2a-4), run on made-up ETF data. It gives no investment advice or trading signals and holds no real fund, vendor or issuer data. Standard library only, Python 3.9, offline, no floats.

    python3 -B -m etf_site_check --settings SETTINGS FUND BASKETS NBBO SITE
    bash check

One line per finding, `<file> <check-id> <severity>: <message>` (the file the finding is about), then `files: 5, errors: X, warnings: W`. Exit 1 on any `error`, 0 otherwise, 2 on malformed input or a float literal. Money and rates are decimal strings. Nothing is fetched.

## Checks

1. `nav-and-holdings`: NAV is (sum of quantity x price + cash + accrued income - accrued expenses) / shares outstanding, rounded half up to `nav_decimals`. A wrong stated NAV, or a holding without a CUSIP or quantity, is an `error`; stated weights not summing to 100 (within 0.01) are a `warn`; netted accruals under one cent per share are an `info` (2a-4(b)).
2. `basket-cash`: the creation unit value is `creation_unit_shares` x NAV; the cash balancing amount is that value less the in-kind basket at the fund prices (cash-in-lieu names are paid in cash). A stated amount more than 0.01 away is an `error`. A basket that is not pro rata, has cash in lieu, or differs from the initial basket (lowest sequence) must have `stated_custom` true.
3. `premium-and-history`: premium or discount is (market - NAV) / NAV in percent to 0.01, half up; a value stated in dollars is an `error`. The history table needs the last full calendar year and each full quarter since (a latest `period_end` older than the latest quarter end is an `error`); rows the daily series covers are recounted. A run of 8 or more trading days with a premium or discount above 2 percent needs a statement posted by the next trading day, kept for a year.
4. `median-spread`: regular-session snapshots (09:30:00 up to but not including 16:00:00, 13:00:00 on early-close days) in the 30 calendar days ending on `as_of`; spread is (ask - bid) / midpoint; the median is the middle value or the mean of the two middle values, in percent rounded half up to 0.01. The rule is silent on locked and crossed quotes, so `settings.locked` and `settings.crossed` declare the policy. A wrong stated median is an `error`; a label without "30-day" and "median" is a `warn`.

Not modelled: Rule 18f-4, semi-transparent ETFs, N-PORT and N-CEN, tax lots, intraday indicative value.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/etf-site-check/issues) or start a [discussion](https://github.com/bde-labs/etf-site-check/discussions). Run `bash check` from the repository root to verify all tests offline.
