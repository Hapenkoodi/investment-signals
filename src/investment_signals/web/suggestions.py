"""The daily suggestions on the watchlist page.

The first visit of a day builds that day's list. With example prices it is
built at once. With live prices it is built in the background, so the page
never waits for the network, and a failure becomes a notice.
"""

from __future__ import annotations

import contextlib
import math
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from investment_signals.plugins.investing import suggestions as rules
from investment_signals.plugins.investing.indicators import Indicator
from investment_signals.plugins.investing.market import MarketData, build_market
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.price_store import (
    REFRESH_DAYS,
    DiskMarket,
    PriceStore,
    refresh_store,
    yfinance_bars,
    yfinance_info,
)
from investment_signals.plugins.investing.profile import (
    Profile,
    lead,
    load_fixture_profiles,
    profile_from_info,
)
from investment_signals.plugins.investing.suggestions import (
    Followed,
    Suggestion,
    SuggestionDay,
    SuggestionError,
    company_key,
    sector_key,
)
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.web.mentions import mention_source, suggestion_trending
from investment_signals.web.paths import WebPaths, suggestions_path
from investment_signals.web.snapshot import dashboard_market, open_market, view_portfolio
from investment_signals.web.stock import IndicatorRow, indicator_row

EARLIER_SHOWN = 30
_RETRY_SECONDS = 600.0
_GDELT_PAUSE = 5.0
_PROFILES_PER_FILL = 20
_PROFILE_RETRY_SECONDS = 3600.0
_SECOND_TRY_SECONDS = 10.0

_lock = threading.Lock()
_running: set[Path] = set()
_failed: dict[Path, tuple[float, str]] = {}
_profiles_asked: dict[tuple[Path, str], float] = {}


@dataclass(frozen=True)
class CompanyCard:
    """What opens from a name: facts, the source's description, and links out."""

    facts: tuple[tuple[str, str], ...]
    summary: str
    website: str
    website_label: str
    quote_url: str


@dataclass(frozen=True)
class SuggestionRow:
    ticker: str
    name: str
    field: str
    lead: str
    price: str
    as_of: str
    reasons: tuple[str, ...]
    financial: tuple[IndicatorRow, ...]
    risk: tuple[IndicatorRow, ...]
    followed: str
    card: CompanyCard


@dataclass(frozen=True)
class DayView:
    day: str
    rows: tuple[SuggestionRow, ...]
    notice: str


@dataclass(frozen=True)
class SuggestionsView:
    today: DayView | None
    earlier: tuple[DayView, ...]
    pending: bool = False
    error: str = ""


def load_suggestions(paths: WebPaths, *, today: date | None = None) -> SuggestionsView:
    """Today's list and the earlier ones. Never raises to the page and never calls the network."""

    day = today or date.today()
    live = dashboard_market(paths) == "yfinance"
    path = suggestions_path(paths)
    try:
        days = _days(path, live)
        current = next((item for item in days if item.day == day), None)
        watched = {item.ticker for item in load_watchlist(paths.watchlist_path)}
        if current is None and not live:
            current = build_fixture_day(paths, day)
    except (SuggestionError, WatchlistError, OSError) as exc:
        return SuggestionsView(None, (), error=str(exc))
    pending, error = False, ""
    if current is None:
        pending, error = _schedule(paths, day)
    if live:
        _fill_profiles(path, days)
    owned = owned_tickers(paths)

    def view(item: SuggestionDay) -> DayView:
        rows = tuple(_row(row, watched, owned, live) for row in item.items)
        return DayView(item.day.isoformat(), rows, item.notice)

    return SuggestionsView(
        today=view(current) if current else None,
        earlier=tuple(view(item) for item in days if item.day < day)[:EARLIER_SHOWN],
        pending=pending,
        error=error,
    )


def suggested_tickers(paths: WebPaths) -> frozenset[str]:
    """Every name on a saved list. The form may add only these."""

    days = _days(suggestions_path(paths), dashboard_market(paths) == "yfinance")
    return frozenset(item.ticker for day in days for item in day.items)


def owned_tickers(paths: WebPaths) -> frozenset[str]:
    try:
        portfolio = view_portfolio(paths)
    except PortfolioError:
        return frozenset()
    return frozenset(item.ticker.upper() for item in portfolio.holdings)


def build_fixture_day(paths: WebPaths, day: date) -> SuggestionDay:
    """Pick from the fictional names in the example market and save the day."""

    path = suggestions_path(paths)
    market = build_market("fixture", paths.market_dir)
    picked = rules.pick_day(
        rules.load_fixture_candidates(paths.market_dir / "candidates.yaml"),
        market,
        _followed(paths, market),
        day=day,
        recent=rules.recent_tickers(_days(path, live=False), day),
        trending=lambda ticker, name: suggestion_trending(paths, ticker, name),
    )
    profiles = load_fixture_profiles(paths.market_dir / "fundamentals.yaml")
    return rules.save_day(path, rules.with_profiles(picked, profiles))


def build_live_day(paths: WebPaths, day: date, followed: Followed) -> SuggestionDay:
    """Screen, read the shortlist's prices, apply the rules, and save. Calls the network."""

    path = suggestions_path(paths)
    recent = rules.recent_tickers(_days(path, live=True), day)
    groups, failed = rules.screen_candidates(rules.yfinance_quotes)
    chosen = rules.shortlist(groups, followed, recent)
    profiles: dict[str, Profile] = {}

    def info(ticker: str) -> dict[str, object] | None:
        found = yfinance_info(ticker)
        if found:
            profiles[ticker] = profile_from_info(found)
        return found

    # A store of its own, so names that are only looked at do not pile up in the saved prices.
    with tempfile.TemporaryDirectory() as raw:
        store = PriceStore(Path(raw) / "candidates.sqlite")
        result = refresh_store(
            store,
            [item.ticker for item in chosen],
            [],
            start=day - timedelta(days=REFRESH_DAYS),
            end=day,
            fetch_bars=yfinance_bars,
            fetch_info=info,
        )
        if chosen and not result.saved:
            raise SuggestionError("No price history could be read for the screened names.")
        notice = ""
        if failed:
            notice = f"The stock screener did not answer for {', '.join(failed)}."
        picked = rules.pick_day(
            chosen,
            DiskMarket(store),
            followed,
            day=day,
            recent=recent,
            trending=_paced_check(paths),
            notice=notice,
        )
    return rules.save_day(path, rules.with_profiles(picked, profiles))


def reset_suggestions() -> None:
    """Forget running and failed builds. For tests."""

    with _lock:
        _running.clear()
        _failed.clear()
        _profiles_asked.clear()


def _schedule(paths: WebPaths, day: date) -> tuple[bool, str]:
    """Start one background build. Returns whether one is running, and the last failure."""

    path = suggestions_path(paths)
    with _lock:
        if path in _running:
            return True, ""
        when, message = _failed.get(path, (0.0, ""))
        if message and time.monotonic() - when < _RETRY_SECONDS:
            return False, message
        _running.add(path)
        _failed.pop(path, None)

    def job() -> None:
        problem = ""
        try:
            build_live_day(paths, day, _followed(paths, open_market(paths)))
        except (SuggestionError, WatchlistError) as exc:
            problem = str(exc)
        except Exception as exc:  # the page shows the failure, whatever the client raised
            problem = f"The suggestions could not be built ({exc.__class__.__name__})."
        finally:
            with _lock:
                _running.discard(path)
                if problem:
                    _failed[path] = (
                        time.monotonic(),
                        f"{problem} The page tries again in about ten minutes.",
                    )

    threading.Thread(target=job, name="suggestions", daemon=True).start()
    return True, ""


def _fill_profiles(path: Path, days: list[SuggestionDay]) -> None:
    """Read the company facts of saved names that lack a description, in the background.

    The source now and then answers with only a part of the facts. Such a name is
    tried once more after a moment, and then again after an hour. The newest days
    come first.
    """

    missing = dict.fromkeys(
        item.ticker
        for day in days
        for item in day.items
        if item.profile is None or not item.profile.complete
    )
    now = time.monotonic()
    with _lock:
        wanted = [
            name
            for name in missing
            if now - _profiles_asked.get((path, name), -math.inf) >= _PROFILE_RETRY_SECONDS
        ][:_PROFILES_PER_FILL]
        _profiles_asked.update({(path, name): now for name in wanted})
    if not wanted:
        return

    def job() -> None:
        left = _read_profiles(path, wanted)
        if left:
            time.sleep(_SECOND_TRY_SECONDS)
            _read_profiles(path, left)

    threading.Thread(target=job, name="suggestion-profiles", daemon=True).start()


def _read_profiles(path: Path, tickers: list[str]) -> list[str]:
    """Save what the source knows of each name. Returns the names still without a description."""

    found: dict[str, Profile] = {}
    for ticker in tickers:
        # The client raises many types, and a card without facts is not worth a notice.
        with contextlib.suppress(Exception):
            if info := yfinance_info(ticker):
                found[ticker] = profile_from_info(info)
    with contextlib.suppress(SuggestionError, OSError):
        rules.save_profiles(path, found)
    return [name for name in tickers if name not in found or not found[name].complete]


def _days(path: Path, live: bool) -> list[SuggestionDay]:
    """Lists made from the example prices are not shown beside live ones, or the reverse."""

    return [item for item in rules.load_days(path) if (item.source != "fixture") == live]


def _followed(paths: WebPaths, market: MarketData) -> Followed:
    """Holdings and watchlist names, with the sectors the holdings are known to cover."""

    watched = [item.ticker for item in load_watchlist(paths.watchlist_path)]
    names = [market.fundamentals(ticker).name for ticker in watched]
    tickers = set(watched)
    sectors: set[str] = set()
    try:
        holdings = view_portfolio(paths).holdings
    except PortfolioError:
        holdings = []
    allocation = getattr(market, "allocation", None)
    for item in holdings:
        tickers.add(item.ticker.upper())
        names.append(item.name)
        sectors.add(sector_key(market.fundamentals(item.ticker).sector))
        split = allocation(item.ticker) if callable(allocation) else None
        if split is not None:
            sectors.update(sector_key(sector) for sector, _weight in split.sectors)
    return Followed(
        tickers=frozenset(tickers),
        companies=frozenset(key for name in names if (key := company_key(name))),
        sectors=frozenset(sectors - {""}),
    )


def _paced_check(paths: WebPaths) -> rules.TrendingCheck | None:
    """GDELT asks for five seconds between requests, so names after the first wait."""

    if mention_source(paths) != "gdelt":
        return None
    asked = False

    def check(ticker: str, name: str) -> bool:
        nonlocal asked
        if asked:
            time.sleep(_GDELT_PAUSE)
        asked = True
        return suggestion_trending(paths, ticker, name)

    return check


def _row(item: Suggestion, watched: set[str], owned: frozenset[str], live: bool) -> SuggestionRow:
    followed = ""
    if item.ticker in owned:
        followed = "In your holdings"
    elif item.ticker in watched:
        followed = "On your watchlist"

    def shown(indicators: tuple[Indicator, ...]) -> tuple[IndicatorRow, ...]:
        return tuple(indicator_row(indicator) for indicator in indicators)

    known = item.profile or Profile()
    return SuggestionRow(
        ticker=item.ticker,
        name=item.name,
        field=known.industry or known.sector or item.sector,
        lead=lead(known.summary),
        price=f"{item.price:,.2f} {item.currency}".strip(),
        as_of=item.as_of.isoformat(),
        reasons=item.reasons,
        financial=shown(item.financial),
        risk=shown(item.risk),
        followed=followed,
        card=_card(item, live),
    )


def _card(item: Suggestion, live: bool) -> CompanyCard:
    known = item.profile or Profile()
    currency = known.currency or item.currency
    place = ", ".join(part for part in (known.city, known.country) if part)
    value = "" if known.market_cap is None else _large(known.market_cap, currency)
    dividend = "" if known.dividend_yield is None else f"{known.dividend_yield * 100:.1f}%"
    facts = (
        ("Sector", known.sector or item.sector),
        ("Industry", known.industry),
        ("Country", place),
        ("Employees", "" if known.employees is None else f"{known.employees:,}"),
        ("Market value", value),
        ("Dividend yield", dividend),
        ("Exchange", known.exchange),
        ("Currency", currency),
    )
    host = urlsplit(known.website).hostname or ""
    return CompanyCard(
        facts=tuple((label, text) for label, text in facts if text),
        summary=known.summary,
        website=known.website,
        website_label=host.removeprefix("www."),
        # The fictional names of the example have no page there.
        quote_url=f"https://finance.yahoo.com/quote/{quote(item.ticker, safe='')}" if live else "",
    )


def _large(value: float, currency: str) -> str:
    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if value >= size:
            return f"{value / size:,.1f} {word} {currency}".strip()
    return f"{value:,.0f} {currency}".strip()
