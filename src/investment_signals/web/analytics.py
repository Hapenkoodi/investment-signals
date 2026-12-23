"""Write the raw data of the dbt models as CSV files, and run dbt on them.

dbt has its own environment in ``analytics/``, because it needs older versions
of some packages than the app. The app never reads what dbt makes.
"""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path

from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import (
    MarketData,
    MarketDataError,
    looks_like_isin,
)
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.web import periods
from investment_signals.web.data_quality import gather
from investment_signals.web.figures import value_portfolio
from investment_signals.web.paths import WebPaths
from investment_signals.web.performance import measured_return
from investment_signals.web.snapshot import saved_market, view_portfolio

PROJECT = Path(__file__).resolve().parents[3] / "analytics"
_TRADE_FIELDS = (
    "trade_date",
    "account",
    "ticker",
    "action",
    "quantity",
    "unit_price",
    "gross_amount",
    "currency",
    "fee",
    "fx_rate_to_eur",
    "withholding_tax",
    "instrument",
)
_HOLDING_FIELDS = (
    "holding_no",
    "ticker",
    "isin",
    "name",
    "units",
    "currency",
    "cost_eur",
    "account",
    "instrument",
    "manual_price_eur",
    "manual_price_day",
)

Row = Sequence[object]


class AnalyticsError(RuntimeError):
    """The data cannot be exported, or dbt did not finish."""


def export_raw(paths: WebPaths, out: Path) -> None:
    """Write one CSV file for each raw table. No network call.

    Raises ``PortfolioError`` or ``ValueError`` when a file cannot be read.
    """

    market = saved_market(paths)
    portfolio = view_portfolio(paths)
    data = gather(paths, market=market)
    if data.trade_problem:
        raise AnalyticsError(f"The transactions cannot be read. {data.trade_problem}")
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)

    _write(
        out / "transactions.csv",
        ("source_row", *_TRADE_FIELDS),
        (
            (number, *(getattr(item, name) for name in _TRADE_FIELDS))
            for number, item in enumerate(data.trades, start=1)
        ),
    )
    marks = [euro_mark(item, book) or (None, None) for item in portfolio.holdings]
    _write(
        out / "holdings.csv",
        _HOLDING_FIELDS,
        (
            (
                number,
                item.ticker,
                item.isin,
                item.name,
                item.shares,
                item.currency,
                item.cost_basis_eur,
                item.account,
                item.instrument,
                mark[1],
                mark[0],
            )
            for number, (item, mark) in enumerate(
                zip(portfolio.holdings, marks, strict=True), start=1
            )
        ),
    )
    _write(out / "cash.csv", ("cash_eur",), [(portfolio.cash_eur,)])
    _write(
        out / "adjusted_prices.csv",
        ("ticker", "day", "close"),
        ((name, bar.date, bar.close) for name, bars in data.prices.items() for bar in bars),
    )
    _write(
        out / "prices.csv",
        ("ticker", "day", "close"),
        ((name, bar.date, bar.close) for name, item in data.totals.items() for bar in item.closes),
    )
    _write(
        out / "corporate_actions.csv",
        ("ticker", "day", "kind", "amount"),
        (
            (name, day, kind, amount)
            for name, item in data.totals.items()
            for kind, found in (("dividend", item.dividends), ("split", item.splits))
            for day, amount in found
        ),
    )
    _write(
        out / "fx_rates.csv",
        ("currency", "day", "eur_per_unit"),
        ((code, bar.date, bar.eur_per_unit) for code, bars in data.rates.items() for bar in bars),
    )
    tickers = dict.fromkeys(
        [item.ticker.strip().upper() for item in portfolio.holdings]
        + [item.ticker.strip().upper() for item in data.trades]
    )
    _write(
        out / "security_facts.csv",
        ("ticker", "name", "sector", "country"),
        (facts for name in tickers if (facts := _facts(market, name))),
    )
    _write(out / "app_figures.csv", ("figure", "item", "value"), _app_figures(paths, market))


def build(paths: WebPaths, out: Path, *, docs: Path | None = None) -> None:
    """Export the data, build and test the models, and write their documentation."""

    out = out.resolve()
    if not (PROJECT / "dbt_project.yml").exists():
        raise AnalyticsError("The dbt project is only in a checkout of the repository.")
    if shutil.which("uv") is None:
        raise AnalyticsError("uv was not found. It installs dbt in an environment of its own.")
    out.mkdir(parents=True, exist_ok=True)
    # The database has the same private data as the files it is made of.
    out.chmod(0o700)
    export_raw(paths, out / "raw")
    _dbt(out, "build")
    if docs is not None:
        _dbt(out, "docs", "generate", "--static")
        docs.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out / "target" / "static_index.html", docs / "index.html")


def _dbt(out: Path, *command: str) -> None:
    environment = {
        # The app's own environment must not leak into the one of dbt.
        **{key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"},
        "ANALYTICS_RAW": str(out / "raw"),
        "ANALYTICS_DB": str(out / "analytics.duckdb"),
        "DBT_TARGET_PATH": str(out / "target"),
        "DBT_LOG_PATH": str(out / "logs"),
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
        "DBT_VERSION_CHECK": "false",
        "DO_NOT_TRACK": "1",
    }
    place = ["--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT)]
    done = subprocess.run(
        ["uv", "run", "--project", str(PROJECT), "--frozen", "dbt", "--quiet", *command, *place],
        env=environment,
        check=False,
    )
    if done.returncode:
        raise AnalyticsError(f"dbt {command[0]} failed. The messages above say why.")


def _facts(market: MarketData, ticker: str) -> Row | None:
    if looks_like_isin(ticker):
        return None
    try:
        found = market.fundamentals(ticker)
    except MarketDataError:
        return None
    return ticker, found.name, found.sector, found.country


def _app_figures(paths: WebPaths, market: MarketData) -> list[Row]:
    """The app's own figures. A dbt test compares the models with them."""

    rows: list[Row] = []
    portfolio = view_portfolio(paths)
    for period in periods.PERIODS:
        try:
            value = value_portfolio(paths, period.code, market)
        except (MarketDataError, RiskError):
            continue
        if period.code == periods.DEFAULT:
            rows.append(("total_value", "", value.total))
            rows.append(("unrealised_gain", "", value.gain))
            rows += [
                ("holding_value", str(number), item.end)
                for number, item in enumerate(value.inputs, start=1)
            ]
        rows.append(("change", period.code, value.change))
    for period in periods.PERIODS:
        result = measured_return(paths, portfolio, market, period)
        if result is not None and result.total is not None:
            rows.append(("total_return", period.code, result.total))
            rows.append(("price_return", period.code, result.price_return))
    return rows


def _write(path: Path, columns: Sequence[str], rows: Iterable[Row]) -> None:
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)
