"""Mention trends from GDELT, or from the fictional demo files.

The count and the threshold are computed in code. Article titles are untrusted
text: a title that tries to override instructions is dropped. The short summary
is written in code and contains no figures. A mention trend is not a buy or
sell signal.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import median
from urllib.parse import urlencode

import httpx

from investment_signals.core.guardrails import injection_phrase

GDELT_DOC = "https://api.gdeltproject.org/api/v2/doc/doc"
_MIN_DAYS = 8
_RATIO = 2.0
_GAP = 3
_DEFAULT_LIMIT = 120
_PAUSE_SECONDS = 5.0


@dataclass(frozen=True)
class MentionDay:
    day: date
    count: int


@dataclass(frozen=True)
class MentionSource:
    title: str
    domain: str
    url: str
    seen: str


@dataclass(frozen=True)
class MentionTrend:
    """One name's mention history and whether today is clearly above normal."""

    ticker: str
    query: str
    days: tuple[MentionDay, ...]
    sources: tuple[MentionSource, ...]
    dropped: int
    latest: int | None
    baseline: float | None
    trending: bool
    summary: str
    notice: str
    source_label: str


def mention_limit() -> int:
    raw = os.getenv("GDELT_MONTHLY_CALL_LIMIT", "").strip()
    if not raw:
        return _DEFAULT_LIMIT
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_LIMIT
    return max(0, value)


def query_for(name: str) -> str:
    cleaned = " ".join(name.replace('"', " ").split())
    return f'"{cleaned}"' if cleaned else ""


def trend_from_days(days: list[MentionDay]) -> tuple[int | None, float | None, bool]:
    """Latest count, the median of the earlier days, and whether it rose clearly."""

    if len(days) < _MIN_DAYS:
        return (days[-1].count if days else None), None, False
    latest = days[-1].count
    baseline = float(median(item.count for item in days[:-1]))
    rose = latest >= baseline * _RATIO and latest - baseline >= _GAP
    return latest, baseline, rose


def parse_timeline(payload: object) -> list[MentionDay]:
    if not isinstance(payload, dict):
        return []
    timeline = payload.get("timeline")
    if not isinstance(timeline, list) or not timeline:
        return []
    series = timeline[0]
    if not isinstance(series, dict):
        return []
    rows = series.get("data")
    if not isinstance(rows, list):
        return []
    days: list[MentionDay] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        stamp = str(row.get("date", ""))
        try:
            day = datetime.strptime(stamp[:8], "%Y%m%d").date()
            count = int(row.get("value", 0))
        except (TypeError, ValueError):
            continue
        if count < 0:
            continue
        days.append(MentionDay(day, count))
    days.sort(key=lambda item: item.day)
    return days


def parse_articles(payload: object) -> tuple[list[MentionSource], int]:
    if not isinstance(payload, dict):
        return [], 0
    articles = payload.get("articles")
    if not isinstance(articles, list):
        return [], 0
    kept: list[MentionSource] = []
    dropped = 0
    for article in articles:
        if not isinstance(article, dict):
            continue
        title = str(article.get("title", "")).strip()
        if not title or injection_phrase(title):
            dropped += 1
            continue
        kept.append(
            MentionSource(
                title=title,
                domain=str(article.get("domain", "")).strip(),
                url=str(article.get("url", "")).strip(),
                seen=str(article.get("seendate", "")).strip(),
            )
        )
    return kept, dropped


def summary_for(trending: bool, available: bool) -> str:
    if not available:
        return "Mention counts are not available. This is not a buy or sell signal."
    if trending:
        return (
            "Mentions are clearly above this name's usual level. This is not a buy or sell signal."
        )
    return "Mentions are near this name's usual level. This is not a buy or sell signal."


def load_fixture_trend(directory: Path, ticker: str, name: str) -> MentionTrend:
    """Read the fictional mention files. Missing files are an empty trend."""

    timeline_path = directory / "timeline.json"
    articles_path = directory / "articles.json"
    days = parse_timeline(_read_json(timeline_path)) if timeline_path.exists() else []
    sources, dropped = (
        parse_articles(_read_json(articles_path)) if articles_path.exists() else ([], 0)
    )
    return _trend(ticker, query_for(name), days, sources, dropped, "", "Demo data (fictional)")


def fetch_gdelt_trend(
    ticker: str,
    name: str,
    *,
    client: httpx.Client | None = None,
    pause: bool = True,
) -> MentionTrend:
    """Ask GDELT for one name. A failure becomes a notice, not an exception."""

    query = query_for(name)
    if not query:
        return _trend(ticker, query, [], [], 0, "This name has no company name to search.", "GDELT")
    own = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        timeline = _get(http, {"query": query, "mode": "timelinevolraw", "timespan": "1m"})
        if pause:
            time.sleep(_PAUSE_SECONDS)
        articles = _get(
            http,
            {"query": query, "mode": "artlist", "timespan": "3d", "maxrecords": "8"},
        )
    except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
        return _trend(
            ticker,
            query,
            [],
            [],
            0,
            f"GDELT did not answer ({exc.__class__.__name__}). The rest of the page is unchanged.",
            "GDELT",
        )
    finally:
        if own:
            http.close()
    days = parse_timeline(timeline)
    sources, dropped = parse_articles(articles)
    notice = "" if days else "GDELT returned no daily mention counts for this name."
    return _trend(ticker, query, days, sources, dropped, notice, "GDELT")


def _get(client: httpx.Client, params: dict[str, str]) -> object:
    query = {"format": "json", **params}
    response = client.get(f"{GDELT_DOC}?{urlencode(query)}")
    if response.status_code == 429:
        raise ValueError("rate limited")
    response.raise_for_status()
    text = response.text.strip()
    if not text.startswith("{"):
        raise ValueError("not json")
    return json.loads(text)


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _trend(
    ticker: str,
    query: str,
    days: list[MentionDay],
    sources: list[MentionSource],
    dropped: int,
    notice: str,
    source_label: str,
) -> MentionTrend:
    latest, baseline, trending = trend_from_days(days)
    return MentionTrend(
        ticker=ticker,
        query=query,
        days=tuple(days),
        sources=tuple(sources),
        dropped=dropped,
        latest=latest,
        baseline=baseline,
        trending=trending and not notice,
        summary=summary_for(trending and not notice, bool(days)),
        notice=notice,
        source_label=source_label,
    )


def month_key(today: date | None = None) -> str:
    current = today or datetime.now(UTC).date()
    return f"{current.year:04d}-{current.month:02d}"
