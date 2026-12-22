"""The daily suggestions on the watchlist page.

The first visit of a day builds that day's list. With example prices it is
built at once. With live prices it is built in the background, so the page
never waits for the network, and a failure becomes a notice.
"""

from __future__ import annotations

import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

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

_lock = threading.Lock()
_running: set[Path] = set()
_failed: dict[Path, tuple[float, str]] = {}


@dataclass(frozen=True)
class SuggestionRow:
    ticker: str
    name: str
    sector: str
    price: str
    as_of: str
    reasons: tuple[str, ...]
    financial: tuple[IndicatorRow, ...]
    risk: tuple[IndicatorRow, ...]
    followed: str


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
    owned = owned_tickers(paths)

    def view(item: SuggestionDay) -> DayView:
        rows = tuple(_row(row, watched, owned) for row in item.items)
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
    return rules.save_day(path, picked)


def build_live_day(paths: WebPaths, day: date, followed: Followed) -> SuggestionDay:
    """Screen, read the shortlist's prices, apply the rules, and save. Calls the network."""

    path = suggestions_path(paths)
    recent = rules.recent_tickers(_days(path, live=True), day)
    groups, failed = rules.screen_candidates(rules.yfinance_quotes)
    chosen = rules.shortlist(groups, followed, recent)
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
            fetch_info=yfinance_info,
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
    return rules.save_day(path, picked)


def reset_suggestions() -> None:
    """Forget running and failed builds. For tests."""

    with _lock:
        _running.clear()
        _failed.clear()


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


def _row(item: Suggestion, watched: set[str], owned: frozenset[str]) -> SuggestionRow:
    followed = ""
    if item.ticker in owned:
        followed = "In your holdings"
    elif item.ticker in watched:
        followed = "On your watchlist"

    def shown(indicators: tuple[Indicator, ...]) -> tuple[IndicatorRow, ...]:
        return tuple(indicator_row(indicator) for indicator in indicators)

    return SuggestionRow(
        ticker=item.ticker,
        name=item.name,
        sector=item.sector,
        price=f"{item.price:,.2f} {item.currency}".strip(),
        as_of=item.as_of.isoformat(),
        reasons=item.reasons,
        financial=shown(item.financial),
        risk=shown(item.risk),
        followed=followed,
    )
