"""Daily watchlist suggestions, picked by rules in code.

A name qualifies when its last close is above its 50-session average, that
average is above the 200-session one, and the three-month return is positive.
Names that qualify are ranked by that return divided by the name's own
volatility, so one wild day does not win. The model is not asked, and a
suggestion is not a recommendation to buy.

Each day's list is saved with its date and price source. A saved day is never
replaced.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import yaml

from investment_signals.plugins.investing.indicators import (
    Indicator,
    StatementFacts,
    annualized_volatility,
    financial_indicators,
    risk_indicators,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.profile import (
    Profile,
    merge_profiles,
    profile_from_row,
)
from investment_signals.plugins.investing.watchlist import WatchlistError, clean_watch_ticker

PER_DAY = 4
SHORTLIST = 12
MAX_PER_SECTOR = 2
FRESH_DAYS = 14
MENTION_LOOKUPS = 3
KEEP_DAYS = 365

SHORT_AVERAGE = 50
LONG_AVERAGE = 200
QUARTER = 63
# A sector the portfolio lacks is a small preference, not a rule of its own.
_GAP_BONUS = 0.5

# Region, smallest market value in the listing's own currency, and exchanges.
# The exchange list keeps over-the-counter US names out.
REGIONS: tuple[tuple[str, float, tuple[str, ...]], ...] = (
    ("fi", 3e8, ("HEL",)),
    ("se", 3e9, ("STO",)),
    ("us", 2e9, ("NMS", "NYQ")),
)
_SCREEN_SIZE = 100

# Words that differ between two listings of the same company.
_LEGAL = frozenset(
    ("a", "ab", "abp", "ag", "asa", "b", "c", "class", "co", "company", "corp", "corporation")
    + ("inc", "incorporated", "limited", "ltd", "nv", "oy", "oyj", "plc", "publ", "sa", "se")
    + ("ser", "series", "the")
)

_save_lock = threading.Lock()

QuoteFetcher = Callable[[str, float, tuple[str, ...]], Sequence[Mapping[str, object]]]
TrendingCheck = Callable[[str, str], bool]


class SuggestionError(ValueError):
    """The day's list could not be built, or the saved file cannot be read."""


@dataclass(frozen=True)
class Candidate:
    """One name from the screener, before its price history is read."""

    ticker: str
    name: str
    lead: float = 0.0  # last price over the 50-day average, minus one


@dataclass(frozen=True)
class Followed:
    """What the owner already has, so it is not offered as new."""

    tickers: frozenset[str] = frozenset()
    companies: frozenset[str] = frozenset()
    sectors: frozenset[str] = frozenset()

    def covers(self, ticker: str, name: str) -> bool:
        company = company_key(name)
        return ticker.upper() in self.tickers or (bool(company) and company in self.companies)


@dataclass(frozen=True)
class Trend:
    quarter_return: float
    strength: float


@dataclass(frozen=True)
class Suggestion:
    ticker: str
    name: str
    sector: str
    currency: str
    price: float
    as_of: date
    reasons: tuple[str, ...]
    financial: tuple[Indicator, ...]
    risk: tuple[Indicator, ...]
    profile: Profile | None = None


@dataclass(frozen=True)
class SuggestionDay:
    day: date
    source: str
    items: tuple[Suggestion, ...]
    notice: str = ""


def company_key(name: str) -> str:
    """A company name without its legal form and share class."""

    words = re.findall(r"\w+", name.casefold())
    return " ".join(word for word in words if word not in _LEGAL)


def sector_key(sector: str) -> str:
    key = re.sub(r"[\W_]+", "", sector.casefold())
    return "" if key in {"unknown", "etf", "fund"} else key


def trend_of(closes: Sequence[float]) -> Trend | None:
    """The momentum rule. None when the name does not meet it or its history is short."""

    if len(closes) < LONG_AVERAGE or min(closes[-LONG_AVERAGE:]) <= 0:
        return None
    last = closes[-1]
    short = sum(closes[-SHORT_AVERAGE:]) / SHORT_AVERAGE
    long = sum(closes[-LONG_AVERAGE:]) / LONG_AVERAGE
    window = closes[-(QUARTER + 1) :]
    quarter = last / window[0] - 1.0
    volatility = annualized_volatility(window)
    if not last > short > long or quarter <= 0 or not volatility:
        return None
    return Trend(quarter_return=quarter, strength=quarter / volatility)


def candidates_from_quotes(quotes: Sequence[Mapping[str, object]]) -> list[Candidate]:
    """Screener rows whose own averages already point up. Rows that lack a field are left out."""

    found: list[Candidate] = []
    for quote in quotes:
        if quote.get("quoteType") != "EQUITY":
            continue
        try:
            ticker = clean_watch_ticker(str(quote.get("symbol") or ""))
        except WatchlistError:
            continue
        price = _number(quote.get("regularMarketPrice"))
        short = _number(quote.get("fiftyDayAverage"))
        long = _number(quote.get("twoHundredDayAverage"))
        if price is None or short is None or long is None or not price > short > long > 0:
            continue
        name = " ".join(str(quote.get("longName") or quote.get("shortName") or ticker).split())
        found.append(Candidate(ticker, name[:80], price / short - 1.0))
    return found


def screen_candidates(fetch: QuoteFetcher) -> tuple[list[list[Candidate]], list[str]]:
    """Candidates per region, and the regions that did not answer."""

    groups: list[list[Candidate]] = []
    failed: list[str] = []
    for region, floor, exchanges in REGIONS:
        try:
            groups.append(candidates_from_quotes(fetch(region, floor, exchanges)))
        except Exception:  # a third-party client raises many types, and one region may fail
            failed.append(region.upper())
    if not groups:
        raise SuggestionError("The stock screener did not answer.")
    return groups, failed


def yfinance_quotes(
    region: str, floor: float, exchanges: tuple[str, ...]
) -> Sequence[Mapping[str, object]]:
    """The region's largest risers of the latest session, from Yahoo's screener."""

    import yfinance as yf

    query = yf.EquityQuery(
        "and",
        [
            yf.EquityQuery("eq", ["region", region]),
            yf.EquityQuery("is-in", ["exchange", *exchanges]),
            yf.EquityQuery("gt", ["intradaymarketcap", floor]),
            yf.EquityQuery("gt", ["avgdailyvol3m", 50_000]),
        ],
    )
    answer = yf.screen(query, size=_SCREEN_SIZE, sortField="percentchange", sortAsc=False)
    quotes = answer.get("quotes") if isinstance(answer, dict) else None
    if not isinstance(quotes, list):
        raise SuggestionError("The stock screener answered without quotes.")
    return [row for row in quotes if isinstance(row, dict)]


def shortlist(
    groups: Sequence[Sequence[Candidate]],
    followed: Followed,
    recent: Collection[str] = (),
    *,
    limit: int = SHORTLIST,
) -> list[Candidate]:
    """Take turns between the regions, so one large market does not fill the list."""

    queues = [
        sorted(
            (item for item in group if not followed.covers(item.ticker, item.name)),
            key=lambda item: (item.ticker in recent, -item.lead, item.ticker),
        )
        for group in groups
    ]
    chosen: list[Candidate] = []
    companies: set[str] = set()
    for index in range(max((len(queue) for queue in queues), default=0)):
        for queue in queues:
            if index >= len(queue) or len(chosen) >= limit:
                continue
            item = queue[index]
            company = company_key(item.name) or item.ticker
            if company in companies:
                continue
            companies.add(company)
            chosen.append(item)
    return chosen


def load_fixture_candidates(path: Path) -> list[Candidate]:
    """The fictional names of the demo. A missing file is an empty list."""

    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    tickers = raw.get("tickers", []) if isinstance(raw, dict) else []
    return [Candidate(clean_watch_ticker(str(ticker)), "") for ticker in tickers]


@dataclass(frozen=True)
class _Ranked:
    suggestion: Suggestion
    score: float
    seen: bool


def pick_day(
    candidates: Sequence[Candidate],
    market: MarketData,
    followed: Followed,
    *,
    day: date,
    recent: Collection[str] = (),
    trending: TrendingCheck | None = None,
    notice: str = "",
) -> SuggestionDay:
    """Apply the rules to each candidate's own price history and keep the best few."""

    ranked = [
        item
        for candidate in candidates
        if (item := _rank(candidate, market, followed, day, candidate.ticker in recent)) is not None
    ]
    # A name shown lately comes back only when there are too few new ones.
    ranked.sort(key=lambda item: (item.seen, -item.score, item.suggestion.ticker))
    chosen: list[Suggestion] = []
    sectors: dict[str, int] = {}
    companies: set[str] = set()
    for item in ranked:
        sector = sector_key(item.suggestion.sector)
        company = company_key(item.suggestion.name) or item.suggestion.ticker
        if company in companies or (sector and sectors.get(sector, 0) >= MAX_PER_SECTOR):
            continue
        companies.add(company)
        sectors[sector] = sectors.get(sector, 0) + 1
        chosen.append(item.suggestion)
        if len(chosen) == PER_DAY:
            break
    if trending is not None:
        chosen = _mentions_first(chosen, trending)
    return SuggestionDay(day=day, source=market.source, items=tuple(chosen), notice=notice)


def _rank(
    candidate: Candidate, market: MarketData, followed: Followed, day: date, seen: bool
) -> _Ranked | None:
    try:
        bars = [bar for bar in market.history(candidate.ticker) if bar.date <= day]
        facts = market.fundamentals(candidate.ticker)
    except MarketDataError:
        return None
    trend = trend_of([bar.close for bar in bars])
    name = candidate.name or facts.name or candidate.ticker
    if trend is None or followed.covers(candidate.ticker, name):
        return None
    reasons = [
        f"Up {trend.quarter_return * 100:.1f}% in three months. "
        "The price is above its 50-day average, and that is above the 200-day average."
    ]
    score = trend.strength
    sector = facts.sector if sector_key(facts.sector) else ""
    if sector and followed.sectors and sector_key(sector) not in followed.sectors:
        reasons.append(f"{sector} is not among the known sectors of your holdings.")
        score += _GAP_BONUS
    suggestion = Suggestion(
        ticker=candidate.ticker,
        name=name,
        sector=sector,
        currency=facts.currency,
        price=bars[-1].close,
        as_of=bars[-1].date,
        reasons=tuple(reasons),
        financial=financial_indicators(_statement(market, candidate.ticker, day)),
        # Beta needs the portfolio as a benchmark. It is on the name's own page once followed.
        risk=risk_indicators(
            [(bar.date, bar.close) for bar in bars], None, benchmark_source="No benchmark"
        )[:3],
    )
    return _Ranked(suggestion, score, seen)


def _statement(market: MarketData, ticker: str, day: date) -> StatementFacts:
    reader = getattr(market, "statement", None)
    found = reader(ticker, retrieved=day) if callable(reader) else None
    if isinstance(found, StatementFacts):
        return found
    return StatementFacts(None, None, None, None, None, market.source, None)


def _mentions_first(chosen: list[Suggestion], trending: TrendingCheck) -> list[Suggestion]:
    raised: list[Suggestion] = []
    others: list[Suggestion] = []
    for index, item in enumerate(chosen):
        if index < MENTION_LOOKUPS and trending(item.ticker, item.name):
            reasons = ("News mentions are clearly above this name's usual level.", *item.reasons)
            raised.append(Suggestion(**{**vars(item), "reasons": reasons}))
        else:
            others.append(item)
    return raised + others


def recent_tickers(days: Sequence[SuggestionDay], today: date) -> frozenset[str]:
    first = today - timedelta(days=FRESH_DAYS)
    return frozenset(item.ticker for day in days if first <= day.day < today for item in day.items)


def load_days(path: Path) -> list[SuggestionDay]:
    """Saved days, newest first. Raises ``SuggestionError`` for a file it cannot read."""

    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        days = [_day_from(row) for row in raw["days"]]
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise SuggestionError(f"{path.name} cannot be read. Fix it or move it away.") from exc
    return sorted(days, key=lambda item: item.day, reverse=True)


def with_profiles(day: SuggestionDay, profiles: Mapping[str, Profile]) -> SuggestionDay:
    """Add the company facts that a name lacks. Nothing else changes."""

    return replace(
        day,
        items=tuple(
            replace(item, profile=merge_profiles(item.profile, profiles.get(item.ticker)))
            for item in day.items
        ),
    )


def save_profiles(path: Path, profiles: Mapping[str, Profile]) -> None:
    """Add company facts to days that were saved without them, or with only some."""

    with _save_lock:
        days = load_days(path)
        filled = [with_profiles(day, profiles) for day in days]
        if filled != days:
            _write_days(path, filled)


def save_day(path: Path, new: SuggestionDay) -> SuggestionDay:
    """Save a day once. When that day is already saved, the saved one is returned."""

    with _save_lock:
        days = load_days(path)
        saved = next(
            (item for item in days if (item.day, item.source) == (new.day, new.source)), None
        )
        if saved is not None:
            return saved
        oldest = new.day - timedelta(days=KEEP_DAYS)
        kept = [new, *(item for item in days if item.day >= oldest)]
        kept.sort(key=lambda item: item.day, reverse=True)
        _write_days(path, kept)
    return new


def _write_days(path: Path, days: Sequence[SuggestionDay]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        {"days": [asdict(item) for item in days]},
        default=_iso,
        ensure_ascii=False,
        indent=1,
    )
    # Written beside the file and then moved, so a reader never sees half of it.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _iso(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"cannot save {type(value).__name__}")


def _day_from(row: dict[str, object]) -> SuggestionDay:
    items = row["items"]
    if not isinstance(items, list):
        raise TypeError("items must be a list")
    return SuggestionDay(
        day=date.fromisoformat(str(row["day"])),
        source=str(row["source"]),
        items=tuple(_suggestion_from(item) for item in items),
        notice=str(row.get("notice", "")),
    )


def _suggestion_from(row: dict[str, object]) -> Suggestion:
    price = _number(row["price"])
    reasons = row["reasons"]
    profile = row.get("profile")  # absent on days saved before 0.7.5
    if price is None or not isinstance(reasons, list):
        raise TypeError("a suggestion needs a price and reasons")
    return Suggestion(
        ticker=clean_watch_ticker(str(row["ticker"])),
        name=str(row["name"]),
        sector=str(row["sector"]),
        currency=str(row["currency"]),
        price=price,
        as_of=date.fromisoformat(str(row["as_of"])),
        reasons=tuple(str(item) for item in reasons),
        financial=_indicators_from(row["financial"]),
        risk=_indicators_from(row["risk"]),
        profile=profile_from_row(profile) if isinstance(profile, dict) else None,
    )


def _indicators_from(rows: object) -> tuple[Indicator, ...]:
    if not isinstance(rows, list):
        raise TypeError("indicators must be a list")
    return tuple(
        Indicator(
            label=str(row["label"]),
            value=_number(row["value"]),
            unit=str(row["unit"]),
            source=str(row["source"]),
            as_of=date.fromisoformat(row["as_of"]) if row["as_of"] else None,
            detail=str(row.get("detail", "")),
        )
        for row in rows
    )


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None
