"""Euro unit prices for funds that have no exchange ticker.

The price lives on the holding (`price_eur`, `price_date`) or in a CSV next
to the portfolio: `ticker,price_eur,price_date`. Nothing is scraped.
"""

from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from investment_signals.plugins.investing.instruments import grouping_sector
from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.models import Bar, Fundamentals, FxBar, Holding, Portfolio


def manual_prices_path(portfolio_path: Path) -> Path:
    return portfolio_path.parent / "manual_prices.csv"


def load_manual_prices(path: Path) -> dict[str, tuple[date, float]]:
    """Return ticker to (quote date, euro unit price). Missing file is empty."""

    if not path.exists():
        return {}
    reader = csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines())
    if reader.fieldnames is None:
        return {}
    book: dict[str, tuple[date, float]] = {}
    for raw in reader:
        if raw is None:
            continue
        ticker = str(raw.get("ticker") or "").strip().upper()
        price_text = str(raw.get("price_eur") or "").strip().replace(",", ".")
        day_text = str(raw.get("price_date") or "").strip()
        if not ticker or not price_text or not day_text:
            continue
        book[ticker] = (date.fromisoformat(day_text), float(price_text))
    return book


def euro_mark(holding: Holding, book: dict[str, tuple[date, float]]) -> tuple[date, float] | None:
    """The manual euro unit price for one holding, if one was supplied."""

    if holding.price_eur is not None and holding.price_date is not None:
        return holding.price_date, holding.price_eur
    return book.get(holding.ticker)


def history_or_mark(
    market: MarketData,
    holding: Holding,
    book: dict[str, tuple[date, float]],
) -> tuple[list[Bar] | None, float | None]:
    """Exchange history, or a manual euro mark when the adapter has no ticker."""

    try:
        bars = market.history(holding.ticker)
    except MarketDataError:
        bars = None
    if bars:
        return bars, None
    marked = euro_mark(holding, book)
    if marked is None:
        return None, None
    return None, marked[1]


def blank_fundamentals(ticker: str) -> Fundamentals:
    """No sector and no ratios. The brief prints those cells empty."""

    return Fundamentals(
        ticker=ticker.upper(),
        name=ticker.upper(),
        sector="",
        trailing_pe=None,
        dividend_yield=None,
        market_cap=None,
        currency="",
    )


def mark_portfolio(
    portfolio: Portfolio,
    market: MarketData,
    book: dict[str, tuple[date, float]],
) -> tuple[
    list[Holding],
    dict[str, list[Bar]],
    dict[str, list[FxBar]],
    dict[str, str],
    dict[str, float],
    date | None,
    list[str],
]:
    """Split holdings into exchange prices and manual euro marks.

    A missing fundamental is a blank, not a reason to drop the position.
    """

    prices: dict[str, list[Bar]] = {}
    fx: dict[str, list[FxBar]] = {}
    sectors: dict[str, str] = {}
    marks: dict[str, float] = {}
    priced: list[Holding] = []
    skipped: list[str] = []
    mark_as_of: date | None = None
    for holding in portfolio.holdings:
        history, mark = history_or_mark(market, holding, book)
        if history is None and mark is None:
            skipped.append(holding.ticker)
            continue
        if history is not None and holding.currency != "EUR" and holding.currency not in fx:
            try:
                fx[holding.currency] = market.fx(holding.currency)
            except MarketDataError:
                skipped.append(holding.ticker)
                continue
        try:
            fund = market.fundamentals(holding.ticker)
        except MarketDataError:
            fund = blank_fundamentals(holding.ticker)
        if holding.instrument in {"etf", "fund"} and (not fund.sector or fund.sector == "Unknown"):
            fund = blank_fundamentals(holding.ticker)
        sectors[holding.ticker] = grouping_sector(holding.instrument, fund.sector)
        priced.append(holding)
        if history is not None:
            prices[holding.ticker] = history
        elif mark is not None:
            marks[holding.ticker] = mark
            marked = euro_mark(holding, book)
            if marked is not None:
                mark_as_of = marked[0]
    return priced, prices, fx, sectors, marks, mark_as_of, skipped


def quote_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])
