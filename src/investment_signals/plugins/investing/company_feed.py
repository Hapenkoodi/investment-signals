"""Upcoming dates and recent releases of the companies the owner follows.

This joins the dates of the market source with the releases of the saved feeds.
Every date, company, and source comes from here and none from the model.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from investment_signals.plugins.investing.company_dates import (
    CompanyEvent,
    company_dates,
    sort_events,
    upcoming_events,
)
from investment_signals.plugins.investing.feeds import (
    Release,
    SavedFeed,
    feed_host,
    load_feeds,
    load_fixture_feeds,
)
from investment_signals.plugins.investing.price_store import PriceStore

# A weekly brief looks two weeks back, so a skipped week does not lose a release.
RECENT_DAYS = 14
AHEAD_DAYS = 90
PER_COMPANY = 3
MAX_RELEASES = 15


@dataclass(frozen=True)
class CompanyRelease:
    ticker: str
    name: str
    source: str
    release: Release


@dataclass(frozen=True)
class CompanyFeed:
    """What the brief shows. ``undated`` are the companies without an upcoming date."""

    events: tuple[CompanyEvent, ...] = ()
    releases: tuple[CompanyRelease, ...] = ()
    undated: tuple[str, ...] = ()
    # Tickers whose feed had an item that tried to override instructions.
    dropped: tuple[str, ...] = ()
    # Tickers whose feed was not read the last time, with the reason.
    failed: tuple[tuple[str, str], ...] = ()
    # How many of the companies have a feed that has been read.
    feeds: int = 0
    # Why no feed at all could be read, such as a broken file of addresses.
    problem: str = ""


def read_feeds(kind: str, market_dir: Path, store_path: Path, path: Path) -> dict[str, SavedFeed]:
    """Saved answers by ticker, without the network. The example market has its own feeds."""

    if kind == "fixture":
        return load_fixture_feeds(market_dir)
    addresses = load_feeds(path)
    if not addresses:
        return {}
    store = PriceStore(store_path)
    found = {ticker: store.feed(ticker) for ticker in addresses}
    # An answer from an address that has been changed since belongs to another feed.
    return {
        ticker: feed
        for ticker, feed in found.items()
        if feed is not None and feed.address == addresses[ticker]
    }


def releases_of(ticker: str, name: str, feed: SavedFeed | None) -> list[CompanyRelease]:
    if feed is None:
        return []
    source = feed_host(feed.address)
    return [CompanyRelease(ticker, name, source, item) for item in feed.releases]


def sort_releases(rows: list[CompanyRelease]) -> list[CompanyRelease]:
    """Newest first. A release without a date goes last."""

    ordered = sorted(rows, key=lambda item: item.ticker)
    return sorted(ordered, key=lambda item: item.release.day or date.min, reverse=True)


def build_company_feed(
    names: Mapping[str, str],
    market: object,
    feeds: Mapping[str, SavedFeed],
    today: date,
    *,
    funds: Collection[str] = (),
    problem: str = "",
) -> CompanyFeed:
    """The part of a brief. A release without a date is left out, because it may be old.

    ``funds`` report no earnings, so they are not listed as companies without a date.
    """

    events: list[CompanyEvent] = []
    releases: list[CompanyRelease] = []
    undated = []
    since, until = today - timedelta(days=RECENT_DAYS), today + timedelta(days=AHEAD_DAYS)
    for ticker, name in names.items():
        found = upcoming_events(ticker, name, company_dates(market, ticker), today, until)
        events.extend(found)
        if not found and ticker not in funds:
            undated.append(ticker)
        recent = [
            row
            for row in releases_of(ticker, name, feeds.get(ticker))
            if row.release.day is not None and since <= row.release.day <= today
        ]
        releases.extend(sort_releases(recent)[:PER_COMPANY])
    followed = {ticker: feed for ticker, feed in feeds.items() if ticker in names}
    return CompanyFeed(
        events=tuple(sort_events(events)),
        releases=tuple(sort_releases(releases)[:MAX_RELEASES]),
        undated=tuple(undated),
        dropped=tuple(sorted(ticker for ticker, feed in followed.items() if feed.dropped)),
        failed=tuple(
            sorted((ticker, feed.error) for ticker, feed in followed.items() if feed.error)
        ),
        feeds=len(followed),
        problem=problem,
    )
