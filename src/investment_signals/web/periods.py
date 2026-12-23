"""The return period the dashboard shows: one month to two years, or year to date.

The saved price history is longer than any period. The dashboard trims each
series to the period's start, keeping the last close before it as the opening
value, so "Change" and the value chart measure the same span.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from investment_signals.plugins.investing.models import Bar, FxBar


@dataclass(frozen=True)
class Period:
    code: str
    short: str
    long: str


PERIODS: tuple[Period, ...] = (
    Period("1m", "1M", "1 month"),
    Period("3m", "3M", "3 months"),
    Period("6m", "6M", "6 months"),
    Period("ytd", "YTD", "year to date"),
    Period("1y", "1Y", "1 year"),
    Period("2y", "2Y", "2 years"),
)
DEFAULT = "6m"
_BY_CODE = {period.code: period for period in PERIODS}
_DAYS = {"1m": 30, "3m": 91, "6m": 182, "1y": 365, "2y": 730}


def parse(value: object) -> Period:
    """The period named by a query value, or the default for anything else."""

    return _BY_CODE.get(str(value or "").strip().lower(), _BY_CODE[DEFAULT])


def start_of(period: Period, today: date) -> date:
    if period.code == "ytd":
        return date(today.year, 1, 1)
    return today - timedelta(days=_DAYS[period.code])


def trim[SeriesT: (Bar, FxBar)](series: list[SeriesT], start: date) -> list[SeriesT]:
    """Rows on or after ``start``, led by the last row before it when there is one."""

    before = [row for row in series if row.date < start]
    after = [row for row in series if row.date >= start]
    return ([before[-1]] if before else []) + after


def trim_all(
    prices: dict[str, list[Bar]],
    fx: dict[str, list[FxBar]],
    start: date,
) -> tuple[dict[str, list[Bar]], dict[str, list[FxBar]]]:
    return (
        {ticker: trim(bars, start) for ticker, bars in prices.items()},
        {code: trim(bars, start) for code, bars in fx.items()},
    )


def latest_day(prices: Mapping[str, Sequence[Bar]], fallback: date) -> date:
    days = [bars[-1].date for bars in prices.values() if bars]
    return max(days) if days else fallback


def label(period: Period, window_start: date, requested: date) -> tuple[str, str]:
    """``("Change, 6 months", "Since 18 Jun 2026")``. Says when history is shorter."""

    since = f"Since {window_start.day} {window_start:%b %Y}"
    if window_start > requested + timedelta(days=7):
        since += ", the first saved price"
    return f"Change, {period.long}", since
