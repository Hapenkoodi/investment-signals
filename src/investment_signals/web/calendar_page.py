"""The Calendar page: coming dates, company releases, and the feeds they come from.

A page shows only what is saved. ``refresh_company_feeds`` reads the feeds in a
background thread, so no request waits for a company's web site.
"""

from __future__ import annotations

import contextlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from investment_signals.plugins.investing.company_dates import (
    CompanyEvent,
    company_dates,
    event_day,
    event_label,
    sort_events,
    upcoming_events,
)
from investment_signals.plugins.investing.company_feed import (
    CompanyRelease,
    read_feeds,
    releases_of,
    sort_releases,
)
from investment_signals.plugins.investing.feed_fetch import schedule_feed_refresh
from investment_signals.plugins.investing.feeds import (
    FeedError,
    SavedFeed,
    check_address,
    load_feeds,
    save_feeds,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.price_store import PriceStore
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.settings import SettingsError, effective_settings, try_stored
from investment_signals.web.paths import WebPaths, feeds_path, price_store_path
from investment_signals.web.snapshot import dashboard_market, open_market, view_portfolio

MAX_SHOWN = 40
_FUNDS = {"etf", "fund"}


@dataclass(frozen=True)
class EventRow:
    day: str
    ticker: str
    name: str
    label: str
    source: str


@dataclass(frozen=True)
class ReleaseRow:
    """``link`` is empty for the made-up releases, whose sites do not exist."""

    day: str
    ticker: str
    name: str
    title: str
    link: str
    summary: str
    source: str


@dataclass(frozen=True)
class CompanyNews:
    """One company's part, for its Indicators page."""

    events: tuple[EventRow, ...] = ()
    releases: tuple[ReleaseRow, ...] = ()
    has_feed: bool = False
    is_fund: bool = False
    note: str = ""


@dataclass(frozen=True)
class FeedRow:
    """One field of the form. ``address`` is what the field shows."""

    key: str
    name: str
    address: str
    fetched_at: str
    error: str
    kept: bool
    followed: bool


@dataclass(frozen=True)
class CalendarPage:
    live: bool
    enabled: bool
    day: str = ""
    events: tuple[EventRow, ...] = ()
    undated: tuple[str, ...] = ()
    releases: tuple[ReleaseRow, ...] = ()
    dropped: tuple[str, ...] = ()
    feeds: tuple[FeedRow, ...] = ()
    error: str = ""
    feed_error: str = ""


def feeds_enabled(paths: WebPaths) -> bool:
    stored, _error = try_stored(paths.settings_path)
    try:
        return effective_settings(stored).company_feed
    except SettingsError:
        return stored.company_feed


def refresh_company_feeds(paths: WebPaths) -> None:
    """Start reading the feeds that are due, for the names the owner follows now."""

    if dashboard_market(paths) != "yfinance" or not feeds_enabled(paths):
        return
    # The page tells about a file that cannot be read.
    with contextlib.suppress(FeedError):
        addresses = load_feeds(feeds_path(paths))
        followed = _followed(paths)[0]
        wanted = {ticker: text for ticker, text in addresses.items() if ticker in followed}
        if wanted:
            schedule_feed_refresh(PriceStore(price_store_path(paths)), wanted)


def company_news(
    paths: WebPaths,
    market: MarketData,
    ticker: str,
    name: str,
    *,
    is_fund: bool = False,
    today: date | None = None,
) -> CompanyNews:
    """What is saved about one company. Nothing is fetched."""

    events = upcoming_events(
        ticker, name, company_dates(market, ticker), _day(paths, market, [ticker], today)
    )
    feeds, problem = _saved_feeds(paths)
    feed = feeds.get(ticker)
    return CompanyNews(
        events=_event_rows(events),
        releases=_release_rows(paths, sort_releases(releases_of(ticker, name, feed))),
        has_feed=feed is not None,
        is_fund=is_fund,
        note=problem,
    )


def load_calendar_page(
    paths: WebPaths, *, typed: Mapping[str, str] | None = None, today: date | None = None
) -> CalendarPage:
    """The whole page. ``typed`` is a refused form, shown again as it was written."""

    live, enabled = dashboard_market(paths) == "yfinance", feeds_enabled(paths)
    names, funds, error = _followed(paths)
    market = open_market(paths)
    for ticker, name in names.items():
        # A watchlist entry has no name of its own.
        names[ticker] = name or market.fundamentals(ticker).name or ticker
    day = _day(paths, market, names, today)
    events: list[CompanyEvent] = []
    undated = []
    for ticker, name in names.items():
        found = upcoming_events(ticker, name, company_dates(market, ticker), day)
        events.extend(found)
        if not found and ticker not in funds:
            undated.append(ticker)
    feeds, _problem = _saved_feeds(paths)
    rows = [
        row
        for ticker, name in names.items()
        for row in releases_of(ticker, name, feeds.get(ticker))
    ]
    addresses: dict[str, str] = {}
    feed_error = ""
    try:
        addresses = load_feeds(feeds_path(paths))
    except FeedError as exc:
        feed_error = str(exc)
    return CalendarPage(
        live=live,
        enabled=enabled,
        day=day.isoformat(),
        events=_event_rows(sort_events(events)),
        undated=tuple(undated),
        releases=_release_rows(paths, sort_releases(rows)[:MAX_SHOWN]),
        dropped=tuple(ticker for ticker in names if ticker in feeds and feeds[ticker].dropped),
        feeds=_feed_rows(names, funds, addresses, feeds if live else {}, typed or {}),
        error=error,
        feed_error=feed_error,
    )


def save_feed_form(paths: WebPaths, keys: Sequence[str], values: Sequence[str]) -> None:
    """Save the addresses of the names the page lists. An empty field removes one.

    Raises ``FeedError`` with the ticker in the text, and then nothing is saved.
    """

    if len(keys) != len(values):
        raise FeedError("The form was incomplete. Nothing was saved.")
    path = feeds_path(paths)
    allowed = set(_followed(paths)[0]) | set(load_feeds(path))
    changes = {}
    for key, value in zip(keys, values, strict=True):
        if key not in allowed:
            raise FeedError(f"{key} is not in the portfolio or on the watchlist.")
        try:
            changes[key] = check_address(value) if value.strip() else ""
        except FeedError as exc:
            raise FeedError(f"{key}: {exc} Nothing was saved.") from None
    save_feeds(path, changes)


def _followed(paths: WebPaths) -> tuple[dict[str, str], set[str], str]:
    """Names by ticker, the funds among them, and what could not be read."""

    names: dict[str, str] = {}
    funds: set[str] = set()
    problems = []
    try:
        for item in view_portfolio(paths).holdings:
            names[item.ticker.upper()] = item.name
            if item.instrument in _FUNDS:
                funds.add(item.ticker.upper())
    except (PortfolioError, OSError) as exc:
        problems.append(str(exc))
    try:
        for entry in load_watchlist(paths.watchlist_path):
            names.setdefault(entry.ticker.upper(), "")
    except (WatchlistError, OSError) as exc:
        problems.append(str(exc))
    return names, funds, " ".join(problems)


def _saved_feeds(paths: WebPaths) -> tuple[dict[str, SavedFeed], str]:
    """Saved answers, or why there are none. A feed that is turned off is not shown."""

    if not feeds_enabled(paths):
        return {}, "Company releases are turned off in Settings."
    try:
        found = read_feeds(
            dashboard_market(paths), paths.market_dir, price_store_path(paths), feeds_path(paths)
        )
    except FeedError as exc:
        return {}, str(exc)
    return found, ""


def _day(paths: WebPaths, market: MarketData, names: Iterable[str], today: date | None) -> date:
    """The example has its own calendar, which ends on its last price and not today."""

    now = today or date.today()
    if dashboard_market(paths) == "yfinance":
        return now
    last = []
    for ticker in names:
        with contextlib.suppress(MarketDataError):
            last.append(market.history(ticker)[-1].date)
    return max(last, default=now)


def _event_rows(events: Iterable[CompanyEvent]) -> tuple[EventRow, ...]:
    return tuple(
        EventRow(
            event_day(item),
            item.ticker,
            item.name,
            event_label(item),
            f"{item.source}, {item.as_of}" if item.as_of else item.source,
        )
        for item in events
    )


def _release_rows(paths: WebPaths, rows: Iterable[CompanyRelease]) -> tuple[ReleaseRow, ...]:
    live = dashboard_market(paths) == "yfinance"
    return tuple(
        ReleaseRow(
            "" if item.release.day is None else item.release.day.isoformat(),
            item.ticker,
            item.name,
            item.release.title,
            item.release.link if live else "",
            item.release.summary,
            item.source,
        )
        for item in rows
    )


def _feed_rows(
    names: Mapping[str, str],
    funds: Collection[str],
    addresses: Mapping[str, str],
    saved: Mapping[str, SavedFeed],
    typed: Mapping[str, str],
) -> tuple[FeedRow, ...]:
    """Every company, and any other name that has an address, so it can be removed."""

    keys = [ticker for ticker in names if ticker not in funds or ticker in addresses]
    keys.extend(ticker for ticker in addresses if ticker not in names)
    rows = []
    for key in keys:
        feed = saved.get(key)
        fetched = feed.fetched_at if feed is not None else None
        rows.append(
            FeedRow(
                key=key,
                name="" if names.get(key, key) == key else names[key],
                address=typed.get(key, addresses.get(key, "")),
                fetched_at="" if fetched is None else fetched.isoformat(),
                error=feed.error if feed is not None else "",
                kept=feed is not None and bool(feed.releases),
                followed=key in names,
            )
        )
    return tuple(rows)
