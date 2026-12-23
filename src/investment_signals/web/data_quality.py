"""The Data page: what the checks found, and where each set of data comes from. No network call."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from fi_tax import load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import (
    MarketData,
    MarketDataError,
    TotalHistoryMarket,
    looks_like_isin,
)
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.quality import (
    ERROR,
    RULES,
    WARNING,
    CheckedData,
    Finding,
    HeldData,
    Report,
    run_checks,
)
from investment_signals.plugins.investing.quality_checked import (
    Checked,
    CheckedFileError,
    load_checked,
    mark_checked,
    unmark,
)
from investment_signals.web.paths import WebPaths, checked_path, price_store_path
from investment_signals.web.snapshot import (
    dashboard_market,
    holdings_from_trades,
    saved_market,
    view_portfolio,
)


@dataclass(frozen=True)
class RuleRow:
    area: str
    title: str
    why: str
    result: str
    failed: bool


@dataclass(frozen=True)
class SourceRow:
    name: str
    source: str
    rows: str
    newest: str
    saved: str


@dataclass(frozen=True)
class CheckedRow:
    key: str
    text: str
    day: str


@dataclass(frozen=True)
class QualityPage:
    errors: tuple[Finding, ...] = ()
    warnings: tuple[Finding, ...] = ()
    checked: tuple[CheckedRow, ...] = ()
    rules: tuple[RuleRow, ...] = ()
    sources: tuple[SourceRow, ...] = ()
    today: str = ""
    error: str = ""

    @property
    def open(self) -> int:
        return len(self.errors) + len(self.warnings)


def gather(
    paths: WebPaths, *, today: date | None = None, market: MarketData | None = None
) -> CheckedData:
    """Read what the dashboard reads. Raises ``PortfolioError`` or ``ValueError``."""

    portfolio = view_portfolio(paths)
    market = market or saved_market(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    problem = ""
    trades: list[Transaction] = []
    try:
        if paths.transactions_path.exists():
            trades = load_transactions(paths.transactions_path)
    except (TaxInputError, OSError, UnicodeDecodeError) as exc:
        problem = str(exc)

    held = [item.ticker for item in portfolio.holdings if not looks_like_isin(item.ticker)]
    traded = [item.ticker.strip().upper() for item in trades]
    names = [name for name in dict.fromkeys([*held, *traded]) if not looks_like_isin(name)]
    prices = {name: found for name in held if (found := _read(market.history, name))}
    totals = {}
    if isinstance(market, TotalHistoryMarket):
        for name in names:
            try:
                totals[name] = market.total_history(name)
            except MarketDataError:
                continue
    codes = dict.fromkeys(
        [item.currency for item in portfolio.holdings] + [item.currency for item in trades]
    )
    rates = {}
    for code in codes:
        if code != "EUR" and (series := _read(market.fx, code)):
            rates[code] = series
    holdings = []
    for item in portfolio.holdings:
        mark = euro_mark(item, book)
        holdings.append(
            HeldData(
                ticker=item.ticker,
                currency=item.currency,
                quoted=_quoted(market, item.ticker),
                manual_day=mark[0] if mark else None,
            )
        )
    now = today or date.today()
    if dashboard_market(paths) != "yfinance":
        # The example prices end on a fixed day, so their age is counted from it.
        days = [bars[-1].date for bars in prices.values()]
        now = max(days) if days else now
    return CheckedData(
        today=now,
        prices=prices,
        rates=rates,
        totals=totals,
        holdings=holdings,
        trades=trades,
        trade_problem=problem,
    )


def load_quality_page(paths: WebPaths, *, today: date | None = None) -> QualityPage:
    try:
        data = gather(paths, today=today)
        checked = load_checked(checked_path(paths))
    except (PortfolioError, CheckedFileError, ValueError) as exc:
        return QualityPage(error=str(exc))
    report = run_checks(data)
    left = _unchecked(report, checked)
    return QualityPage(
        errors=tuple(item for item in left if item.rule.severity == ERROR),
        warnings=tuple(item for item in left if item.rule.severity == WARNING),
        checked=_checked_rows(report, checked),
        rules=_rule_rows(data, report, left),
        sources=_sources(paths, data, report),
        today=data.today.isoformat(),
    )


def mark(paths: WebPaths, key: str) -> None:
    """Mark a warning as correct. Raises ``ValueError`` when it is not an open warning."""

    found = next((item for item in run_checks(gather(paths)).findings if item.key == key), None)
    if found is None:
        raise ValueError("This finding is no longer there. The page shows the latest check.")
    if found.rule.severity == ERROR:
        raise ValueError("An error cannot be marked as correct. Repair the data instead.")
    mark_checked(checked_path(paths), key)


def take_back(paths: WebPaths, key: str) -> None:
    if not unmark(checked_path(paths), key):
        raise ValueError("This finding was not marked as correct.")


_counts: dict[Path, tuple[object, int]] = {}


def open_count(paths: WebPaths) -> int:
    """How many findings are open, for the Portfolio page. Checked again when a file changes."""

    files = (
        paths.portfolio_path,
        paths.transactions_path,
        paths.settings_path,
        manual_prices_path(paths.portfolio_path),
        price_store_path(paths),
        checked_path(paths),
    )
    state = (date.today(), *(_stamp(path) for path in files))
    known = _counts.get(paths.portfolio_path)
    if known is not None and known[0] == state:
        return known[1]
    count = load_quality_page(paths).open
    _counts[paths.portfolio_path] = (state, count)
    return count


def _stamp(path: Path) -> tuple[int, int]:
    try:
        found = path.stat()
    except OSError:
        return 0, 0
    return found.st_mtime_ns, found.st_size


def _read[T](read: Callable[[str], list[T]], name: str) -> list[T]:
    try:
        return read(name)
    except MarketDataError:
        return []


def _quoted(market: MarketData, ticker: str) -> str:
    if looks_like_isin(ticker):
        return ""
    try:
        return market.fundamentals(ticker).currency.strip()
    except MarketDataError:
        return ""


def _unchecked(report: Report, checked: Sequence[Checked]) -> list[Finding]:
    known = {item.key for item in checked}
    return [
        item for item in report.findings if item.rule.severity == ERROR or item.key not in known
    ]


def _checked_rows(report: Report, checked: Sequence[Checked]) -> tuple[CheckedRow, ...]:
    """Only what the data still has. A mark on data that is gone changes nothing."""

    now = {item.key: item for item in report.findings if item.rule.severity == WARNING}
    return tuple(
        CheckedRow(item.key, f"{found.subject}: {found.detail}", item.day)
        for item in reversed(checked)
        if (found := now.get(item.key))
    )


def _rule_rows(data: CheckedData, report: Report, left: Sequence[Finding]) -> tuple[RuleRow, ...]:
    rows = []
    for rule in RULES:
        total = sum(item.rule.id == rule.id for item in report.findings)
        still = sum(item.rule.id == rule.id for item in left)
        if data.trade_problem and rule.area == "Trades" and rule.id != "trade-file":
            result = "Not checked"
        elif still:
            result = f"{still} found"
        elif total:
            result = f"{total} marked correct"
        else:
            result = "OK"
        rows.append(RuleRow(rule.area, rule.title, rule.why, result, bool(still)))
    return tuple(rows)


def _sources(paths: WebPaths, data: CheckedData, report: Report) -> tuple[SourceRow, ...]:
    live = dashboard_market(paths) == "yfinance"
    source = "Yahoo Finance, saved on this machine" if live else "Example files"
    saved = _saved(price_store_path(paths)) if live else ""
    manual = [item.manual_day for item in data.holdings if item.manual_day]
    counts = report.counts

    def newest(days: Sequence[date]) -> str:
        return max(days).isoformat() if days else ""

    units = "transactions" if holdings_from_trades(paths) else "holdings file"
    return (
        SourceRow(
            "Holdings",
            f"Your {units}",
            f"{counts['holdings']:,}",
            "",
            _saved(paths.transactions_path if units == "transactions" else paths.portfolio_path),
        ),
        SourceRow(
            "Trades",
            "Your transactions file",
            f"{counts['trades']:,}",
            newest([item.trade_date for item in data.trades]),
            _saved(paths.transactions_path),
        ),
        SourceRow(
            "Closing prices",
            source,
            f"{counts['closes']:,}",
            newest([bars[-1].date for bars in data.prices.values()]),
            saved,
        ),
        SourceRow(
            "Dividends",
            source,
            f"{counts['dividends']:,}",
            newest([day for item in data.totals.values() for day, _amount in item.dividends]),
            saved,
        ),
        SourceRow(
            "Euro rates",
            source,
            f"{counts['currency rates']:,}",
            newest([bars[-1].date for bars in data.rates.values()]),
            saved,
        ),
        SourceRow("Manual prices", "Entered by you", f"{len(manual):,}", newest(manual), ""),
    )


def _saved(path: Path) -> str:
    try:
        return f"{datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M}"
    except OSError:
        return ""
