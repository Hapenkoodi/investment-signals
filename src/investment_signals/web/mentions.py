"""Load mention trends for the dashboard. GDELT is optional and may fail."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from datetime import date
from pathlib import Path

from investment_signals.plugins.investing.mentions import (
    MentionTrend,
    fetch_gdelt_trend,
    load_fixture_trend,
    mention_limit,
    month_key,
)
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.settings import try_stored
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import dashboard_market

_cache_lock = threading.Lock()


def mention_source(paths: WebPaths) -> str:
    stored, _error = try_stored(paths.settings_path)
    return stored.mention_trend_source


def load_mention(paths: WebPaths, ticker: str, name: str) -> MentionTrend | None:
    """Return a trend when the mention source is on. Never raises to the page."""

    if mention_source(paths) != "gdelt":
        return None
    if dashboard_market(paths) != "yfinance":
        directory = paths.market_dir.parent / "mentions"
        trend = load_fixture_trend(directory, ticker, name)
        if ticker != "PTEL.EX":
            return _flat_fixture(trend)
        return trend
    cached = _cached(paths, ticker)
    if cached is not None:
        return cached
    if _calls_this_month(paths) >= mention_limit():
        return MentionTrend(
            ticker=ticker,
            query="",
            days=(),
            sources=(),
            dropped=0,
            latest=None,
            baseline=None,
            trending=False,
            summary="Mention counts are not available. This is not a buy or sell signal.",
            notice="The monthly GDELT call limit has been reached.",
            source_label="GDELT",
        )
    trend = fetch_gdelt_trend(ticker, name)
    _store(paths, trend)
    return trend


def suggestion_trending(paths: WebPaths, ticker: str, name: str) -> bool:
    """Whether a suggested name's mentions are up. False when that is not known.

    Suggestions stop at half of the monthly call limit, so the names the owner
    follows keep the other half.
    """

    if mention_source(paths) != "gdelt":
        return False
    asks = dashboard_market(paths) == "yfinance" and _cached(paths, ticker) is None
    if asks and _calls_this_month(paths) >= mention_limit() // 2:
        return False
    trend = load_mention(paths, ticker, name)
    return trend is not None and trend.trending


def mention_marks(paths: WebPaths) -> dict[str, str]:
    """Ticker to a short marker. A failed lookup leaves the ticker out."""

    if mention_source(paths) != "gdelt":
        return {}
    marks: dict[str, str] = {}
    for ticker, name in _names(paths):
        try:
            trend = load_mention(paths, ticker, name)
        except Exception:
            continue
        if trend is not None and trend.trending:
            marks[ticker] = "Mentions up"
    return marks


def cached_marks(paths: WebPaths) -> dict[str, str]:
    """Markers from today's cache, or from the fictional files. Does not call GDELT."""

    if mention_source(paths) != "gdelt":
        return {}
    if dashboard_market(paths) != "yfinance":
        return mention_marks(paths)
    marks: dict[str, str] = {}
    for ticker, _name in _names(paths):
        trend = _cached(paths, ticker)
        if trend is not None and trend.trending:
            marks[ticker] = "Mentions up"
    return marks


def _flat_fixture(trend: MentionTrend) -> MentionTrend:
    from investment_signals.plugins.investing.mentions import MentionDay, summary_for

    days = tuple(MentionDay(item.day, 3) for item in trend.days)
    return MentionTrend(
        ticker=trend.ticker,
        query=trend.query,
        days=days,
        sources=(),
        dropped=0,
        latest=3 if days else None,
        baseline=3.0 if days else None,
        trending=False,
        summary=summary_for(False, bool(days)),
        notice="",
        source_label=trend.source_label,
    )


def _names(paths: WebPaths) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    try:
        portfolio = load_portfolio(paths.portfolio_path)
        found.extend((item.ticker, item.name) for item in portfolio.holdings)
    except PortfolioError:
        pass
    with contextlib.suppress(WatchlistError, OSError):
        found.extend((item.ticker, item.ticker) for item in load_watchlist(paths.watchlist_path))
    return found


def _cache_path(paths: WebPaths) -> Path:
    return paths.settings_path.parent / "mentions-cache.json"


def _read_cache(paths: WebPaths) -> dict[str, object]:
    path = _cache_path(paths)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _cached(paths: WebPaths, ticker: str) -> MentionTrend | None:
    raw = _read_cache(paths)
    if raw.get("day") != date.today().isoformat():
        return None
    item = raw.get(ticker)
    if not isinstance(item, dict):
        return None
    from investment_signals.plugins.investing.mentions import MentionDay, MentionSource

    days = tuple(
        MentionDay(date.fromisoformat(str(row["day"])), int(row["count"]))
        for row in item.get("days", [])
        if isinstance(row, dict)
    )
    sources = tuple(
        MentionSource(
            str(row.get("title", "")),
            str(row.get("domain", "")),
            str(row.get("url", "")),
            str(row.get("seen", "")),
        )
        for row in item.get("sources", [])
        if isinstance(row, dict)
    )
    return MentionTrend(
        ticker=ticker,
        query=str(item.get("query", "")),
        days=days,
        sources=sources,
        dropped=int(item.get("dropped", 0)),
        latest=item.get("latest") if isinstance(item.get("latest"), int) else None,
        baseline=float(item["baseline"]) if isinstance(item.get("baseline"), int | float) else None,
        trending=bool(item.get("trending")),
        summary=str(item.get("summary", "")),
        notice=str(item.get("notice", "")),
        source_label="GDELT",
    )


def _calls_this_month(paths: WebPaths) -> int:
    raw = _read_cache(paths)
    if raw.get("month") != month_key():
        return 0
    calls = raw.get("calls", 0)
    return calls if isinstance(calls, int) else 0


def _store(paths: WebPaths, trend: MentionTrend) -> None:
    # The suggestions run in a background thread and share this file with the pages.
    with _cache_lock:
        _write_cache(paths, trend)


def _write_cache(paths: WebPaths, trend: MentionTrend) -> None:
    raw = _read_cache(paths)
    month = month_key()
    calls = _calls_this_month(paths) + 2
    payload = {key: value for key, value in raw.items() if key not in {"day", "month", "calls"}}
    if raw.get("day") != date.today().isoformat():
        payload = {}
    payload["day"] = date.today().isoformat()
    payload["month"] = month
    payload["calls"] = calls
    payload[trend.ticker] = {
        "query": trend.query,
        "days": [{"day": item.day.isoformat(), "count": item.count} for item in trend.days],
        "sources": [
            {"title": item.title, "domain": item.domain, "url": item.url, "seen": item.seen}
            for item in trend.sources
        ],
        "dropped": trend.dropped,
        "latest": trend.latest,
        "baseline": trend.baseline,
        "trending": trend.trending,
        "summary": trend.summary,
        "notice": trend.notice,
    }
    path = _cache_path(paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".tmp")
    fresh.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(fresh, path)
