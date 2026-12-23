"""A watchlist of tickers that are not positions.

The file is YAML next to the private portfolio. Prices are not stored here.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.models import Fundamentals
from investment_signals.plugins.investing.trends import trend_state


class WatchlistError(ValueError):
    """The watchlist file or a ticker cannot be saved."""


@dataclass(frozen=True)
class WatchItem:
    ticker: str
    note: str = ""
    target_price: float | None = None


@dataclass(frozen=True)
class WatchSnapshot:
    """One name marked from the market adapter. Figures come from code."""

    ticker: str
    name: str
    note: str
    currency: str
    price: float | None
    day_change: float | None
    period_change: float | None
    target_price: float | None
    versus_target: float | None
    sector: str
    trailing_pe: float | None
    dividend_yield: float | None
    market_cap: float | None
    closes: tuple[float, ...]
    error: str
    trend: str = ""


def load_watchlist(path: Path) -> list[WatchItem]:
    """Read the watchlist. A missing file is an empty list."""

    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("items", []), list):
        raise WatchlistError("watchlist.yaml must contain an items list.")
    items: list[WatchItem] = []
    for row in raw.get("items", []):
        if not isinstance(row, dict):
            raise WatchlistError("Each watchlist item must be a mapping.")
        ticker = clean_watch_ticker(str(row.get("ticker", "")))
        note = str(row.get("note", "") or "").strip()
        if len(note) > 200:
            raise WatchlistError("A note can be at most 200 characters.")
        target = row.get("target_price")
        price = None if target in (None, "") else float(target)
        if price is not None and price <= 0:
            raise WatchlistError("A target price must be greater than zero.")
        items.append(WatchItem(ticker=ticker, note=note, target_price=price))
    return items


def save_watchlist(path: Path, items: list[WatchItem]) -> None:
    payload = {
        "items": [
            {
                "ticker": item.ticker,
                "note": item.note,
                "target_price": item.target_price,
            }
            for item in items
        ]
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def add_watch(
    path: Path,
    ticker: str,
    *,
    note: str = "",
    target_price: float | None = None,
) -> list[WatchItem]:
    token = clean_watch_ticker(ticker)
    text = " ".join(note.split())
    if len(text) > 200:
        raise WatchlistError("A note can be at most 200 characters.")
    if target_price is not None and target_price <= 0:
        raise WatchlistError("A target price must be greater than zero.")
    items = load_watchlist(path)
    if any(item.ticker == token for item in items):
        raise WatchlistError(f"{token} is already on the watchlist.")
    items.append(WatchItem(ticker=token, note=text, target_price=target_price))
    save_watchlist(path, items)
    return items


def add_watches(
    path: Path, tickers: Sequence[str], *, owned: Collection[str] = ()
) -> tuple[list[str], list[str]]:
    """Add several names in one save. Returns the added ones and those already followed."""

    items = load_watchlist(path)
    known = {item.ticker for item in items} | {ticker.upper() for ticker in owned}
    added: list[str] = []
    skipped: list[str] = []
    for token in dict.fromkeys(clean_watch_ticker(ticker) for ticker in tickers):
        if token in known:
            skipped.append(token)
            continue
        items.append(WatchItem(ticker=token))
        added.append(token)
    if added:
        save_watchlist(path, items)
    return added, skipped


def set_target_prices(path: Path, changes: Mapping[str, float | None]) -> None:
    """Change the target prices of followed names. None removes a target."""

    items = load_watchlist(path)
    updated = [
        replace(item, target_price=changes[item.ticker]) if item.ticker in changes else item
        for item in items
    ]
    if any(item.target_price is not None and item.target_price <= 0 for item in updated):
        raise WatchlistError("A target price must be greater than zero.")
    if updated != items:
        save_watchlist(path, updated)


def remove_watch(path: Path, ticker: str) -> list[WatchItem]:
    token = clean_watch_ticker(ticker)
    items = load_watchlist(path)
    kept = [item for item in items if item.ticker != token]
    if len(kept) == len(items):
        raise WatchlistError(f"{token} is not on the watchlist.")
    save_watchlist(path, kept)
    return kept


def clean_watch_ticker(value: str) -> str:
    token = value.strip().upper()
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
    if not token or len(token) > 16 or any(char not in allowed for char in token):
        raise WatchlistError("A ticker may contain only letters, numbers, a dot, and a hyphen.")
    return token


def quote_watchlist(items: list[WatchItem], market: MarketData) -> list[WatchSnapshot]:
    """Mark each name. A missing series becomes an error row, not a failed page."""

    return [_quote(item, market) for item in items]


def _quote(item: WatchItem, market: MarketData) -> WatchSnapshot:
    try:
        bars = market.history(item.ticker)
    except MarketDataError as exc:
        return _blank(item, str(exc))
    fundamentals = _fundamentals(item.ticker, market)
    closes = tuple(bar.close for bar in bars)
    price = closes[-1] if closes else None
    day = _change(closes[-2], closes[-1]) if len(closes) >= 2 else None
    period = _change(closes[0], closes[-1]) if closes else None
    versus = None
    if price is not None and item.target_price:
        versus = _change(item.target_price, price)
    currency = fundamentals.currency or "EUR"
    name = item.ticker
    if fundamentals.name and fundamentals.name != item.ticker:
        name = fundamentals.name
    return WatchSnapshot(
        ticker=item.ticker,
        name=name,
        note=item.note,
        currency=currency,
        price=price,
        day_change=day,
        period_change=period,
        target_price=item.target_price,
        versus_target=versus,
        sector=fundamentals.sector,
        trailing_pe=fundamentals.trailing_pe,
        dividend_yield=fundamentals.dividend_yield,
        market_cap=fundamentals.market_cap,
        closes=closes,
        error="",
        trend=trend_state(closes),
    )


def _fundamentals(ticker: str, market: MarketData) -> Fundamentals:
    try:
        return market.fundamentals(ticker)
    except (MarketDataError, OSError, ValueError, TypeError, KeyError, RuntimeError):
        return Fundamentals(
            ticker=ticker,
            name=ticker,
            sector="",
            trailing_pe=None,
            dividend_yield=None,
            market_cap=None,
            currency="",
        )


def _change(previous: float, current: float) -> float | None:
    if previous == 0:
        return None
    return current / previous - 1.0


def _blank(item: WatchItem, error: str) -> WatchSnapshot:
    return WatchSnapshot(
        ticker=item.ticker,
        name=item.ticker,
        note=item.note,
        currency="",
        price=None,
        day_change=None,
        period_change=None,
        target_price=item.target_price,
        versus_target=None,
        sector="",
        trailing_pe=None,
        dividend_yield=None,
        market_cap=None,
        closes=(),
        error=error,
    )
