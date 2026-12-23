"""Earnings and dividend dates of a company, as the price source reports them.

A date the source does not have stays empty. None is worked out from last year.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import yaml

EARNINGS = "Earnings report"
EX_DIVIDEND = "Ex-dividend date"
PAYMENT = "Dividend payment"


@dataclass(frozen=True)
class CompanyDates:
    """``earnings_end`` is set when the source gives a range of days."""

    earnings: date | None = None
    earnings_end: date | None = None
    # The source's own guess, not a day the company has confirmed.
    earnings_estimate: bool = False
    ex_dividend: date | None = None
    dividend_paid: date | None = None
    source: str = ""
    as_of: date | None = None

    @property
    def empty(self) -> bool:
        return self.earnings is None and self.ex_dividend is None and self.dividend_paid is None


@dataclass(frozen=True)
class CompanyEvent:
    ticker: str
    name: str
    day: date
    last_day: date
    label: str
    estimate: bool
    source: str
    as_of: date | None


def dates_from_info(info: Mapping[str, object], *, as_of: date) -> CompanyDates:
    """Map a yfinance ``info`` dict. Yahoo gives the days as Unix seconds.

    ``earningsTimestamp`` is not read, because it can be the previous report.
    """

    start = _from_seconds(info.get("earningsTimestampStart"))
    return CompanyDates(
        earnings=start,
        earnings_end=_range_end(start, _from_seconds(info.get("earningsTimestampEnd"))),
        earnings_estimate=info.get("isEarningsDateEstimate") is True,
        ex_dividend=_from_seconds(info.get("exDividendDate")),
        dividend_paid=_from_seconds(info.get("dividendDate")),
        source="Yahoo Finance",
        as_of=as_of,
    )


def dates_from_row(row: Mapping[str, object]) -> CompanyDates:
    """Read dates this app saved, or the ones in the example file."""

    source = row.get("source")
    start = _day(row.get("earnings"))
    return CompanyDates(
        earnings=start,
        earnings_end=_range_end(start, _day(row.get("earnings_end"))),
        earnings_estimate=row.get("earnings_estimate") is True,
        ex_dividend=_day(row.get("ex_dividend")),
        dividend_paid=_day(row.get("dividend_paid")),
        source=source if isinstance(source, str) else "",
        as_of=_day(row.get("as_of")),
    )


def dates_to_row(dates: CompanyDates) -> dict[str, object]:
    return {
        "earnings": _iso(dates.earnings),
        "earnings_end": _iso(dates.earnings_end),
        "earnings_estimate": dates.earnings_estimate,
        "ex_dividend": _iso(dates.ex_dividend),
        "dividend_paid": _iso(dates.dividend_paid),
        "source": dates.source,
        "as_of": _iso(dates.as_of),
    }


def load_fixture_dates(path: Path) -> dict[str, CompanyDates]:
    """The ``calendar`` rows of the fictional companies. A missing file is an empty result."""

    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    found = {}
    for ticker, row in raw.items() if isinstance(raw, dict) else ():
        calendar = row.get("calendar") if isinstance(row, dict) else None
        if isinstance(calendar, dict):
            found[str(ticker).upper()] = dates_from_row(
                {"source": "Demo data (fictional)", "as_of": row.get("as_of"), **calendar}
            )
    return found


def company_dates(market: object, ticker: str) -> CompanyDates | None:
    """What the market source knows about one name. Not every source has dates."""

    reader = getattr(market, "company_dates", None)
    found = reader(ticker) if callable(reader) else None
    return found if isinstance(found, CompanyDates) else None


def upcoming_events(
    ticker: str, name: str, dates: CompanyDates | None, today: date, until: date | None = None
) -> list[CompanyEvent]:
    """Dates from today on. The source often still gives the last ex-dividend date."""

    if dates is None:
        return []
    rows = (
        (dates.earnings, dates.earnings_end, EARNINGS, dates.earnings_estimate),
        (dates.ex_dividend, None, EX_DIVIDEND, False),
        (dates.dividend_paid, None, PAYMENT, False),
    )
    return [
        CompanyEvent(
            ticker, name, day, last or day, label, estimate, dates.source or "", dates.as_of
        )
        for day, last, label, estimate in rows
        if day is not None and (last or day) >= today and (until is None or day <= until)
    ]


def sort_events(events: list[CompanyEvent]) -> list[CompanyEvent]:
    return sorted(events, key=lambda item: (item.day, item.ticker, item.label))


def event_day(event: CompanyEvent) -> str:
    """``2027-01-28``, or ``2027-01-28 to 2027-02-01`` when the source gives a range."""

    if event.last_day == event.day:
        return event.day.isoformat()
    return f"{event.day.isoformat()} to {event.last_day.isoformat()}"


def event_label(event: CompanyEvent) -> str:
    return f"{event.label} (estimate)" if event.estimate else event.label


def _range_end(start: date | None, end: date | None) -> date | None:
    return end if start is not None and end is not None and end > start else None


def _from_seconds(value: object) -> date | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, UTC).date()
    except (OverflowError, OSError, ValueError):
        return None


def _day(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()
