"""Price and risk limits, and which crossed limits are new since the last check.

A watchlist name has a target price, saved in ``watchlist.yaml``. A holding can
have a limit for its weight and for its fall from the highest close of the last
twelve months, both in percent and saved in ``alerts.yaml``. The model is not asked.

A crossed limit is told once. It can be told again after the figure has moved
clearly back, or when the limit itself is changed. A figure that is missing or
old crosses nothing: it is a gap, and a gap is told once too.

The largest holding, country, and sector can have a limit too. Those are only
shown as gauges on the Portfolio page, and no message tells about them.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import yaml

from investment_signals.plugins.investing.models import Bar
from investment_signals.plugins.investing.targets import TargetError, read_percent

TARGET = "target"
WEIGHT = "weight"
DROP = "drop"
_WHOLE = ("holding", "country", "sector")

HIGH_DAYS = 365
# Long enough for Christmas and Easter, when an exchange can be closed for five days.
FRESH_DAYS = 7
# How far back a figure must move, as a share of the limit, before it can be told again.
MOVED_BACK = 0.03

_RULE = "a limit is a number above 0 and at most 100, with at most two decimals"


class AlertError(ValueError):
    """The limits, or the memory of what was told, cannot be read or saved."""


@dataclass(frozen=True)
class HoldingLimits:
    """Percents. None means there is no limit."""

    weight: Decimal | None = None
    drop: Decimal | None = None


@dataclass(frozen=True)
class PortfolioLimits:
    """Percents for the largest holding, country, and sector. None means there is no limit."""

    holding: Decimal | None = None
    country: Decimal | None = None
    sector: Decimal | None = None

    @property
    def any(self) -> bool:
        return any(item is not None for item in (self.holding, self.country, self.sector))


@dataclass(frozen=True)
class Check:
    """One figure beside its limit. ``now`` is None when it cannot be checked."""

    kind: str
    ticker: str
    name: str
    limit: float | None
    now: float | None
    problem: str = ""
    currency: str = ""
    day: date | None = None

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.ticker}"

    @property
    def crossed(self) -> bool:
        if self.limit is None or self.now is None:
            return False
        return self.now <= self.limit if self.kind == TARGET else self.now >= self.limit

    @property
    def moved_back(self) -> bool:
        """Clearly on the safe side, so a price that swings around its limit is told once."""

        if self.limit is None or self.now is None:
            return False
        if self.kind == TARGET:
            return self.now > self.limit * (1 + MOVED_BACK)
        return self.now < self.limit * (1 - MOVED_BACK)


@dataclass(frozen=True)
class Told:
    limit: float
    day: date


@dataclass(frozen=True)
class Memory:
    """What earlier messages have told, by ``Check.key``."""

    told: Mapping[str, Told] = field(default_factory=dict)
    gaps: frozenset[str] = frozenset()
    checked: datetime | None = None


@dataclass(frozen=True)
class News:
    crossed: tuple[Check, ...]
    gaps: tuple[Check, ...]
    memory: Memory


def compare(checks: Sequence[Check], memory: Memory, now: datetime) -> News:
    """The crossed limits and the gaps that have not been told, and the memory to save."""

    told: dict[str, Told] = {}
    gaps: set[str] = set()
    crossed_news: list[Check] = []
    gap_news: list[Check] = []
    for check in checks:
        if check.limit is None:
            continue
        old = memory.told.get(check.key)
        if old is not None and old.limit != check.limit:
            old = None
        if check.now is None:
            gaps.add(check.key)
            if check.key not in memory.gaps:
                gap_news.append(check)
            if old is not None:
                told[check.key] = old
        elif check.crossed:
            if old is None:
                crossed_news.append(check)
            told[check.key] = old or Told(check.limit, now.date())
        elif old is not None and not check.moved_back:
            told[check.key] = old
    return News(tuple(crossed_news), tuple(gap_news), Memory(told, frozenset(gaps), now))


def fall_from_high(bars: Sequence[Bar]) -> float | None:
    """How far the last close is below the highest close of twelve months, in percent."""

    if len(bars) < 2:
        return None
    first = bars[-1].date - timedelta(days=HIGH_DAYS)
    high = max(bar.close for bar in bars if bar.date >= first)
    return (1 - bars[-1].close / high) * 100 if high > 0 else None


def read_limit(text: str) -> Decimal | None:
    """A typed limit in percent. An empty field means no limit."""

    try:
        number = read_percent(text)
    except TargetError as exc:
        raise AlertError(_RULE) from exc
    if number is not None and number <= 0:
        raise AlertError(_RULE)
    return number


def load_limits(path: Path) -> dict[str, HoldingLimits]:
    """The saved limits by ticker. A missing file has none."""

    return _load(path)[0]


def load_portfolio_limits(path: Path) -> PortfolioLimits:
    """The limits of the whole portfolio. A missing file has none."""

    return _load(path)[1]


def _load(path: Path) -> tuple[dict[str, HoldingLimits], PortfolioLimits]:
    if not path.exists():
        return {}, PortfolioLimits()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        rows = raw.get("holdings") or {}
        whole = _percents(raw.get("portfolio") or {}, _WHOLE)
        return {_ticker(ticker): _limits(row) for ticker, row in rows.items()}, PortfolioLimits(
            **whole
        )
    except (OSError, UnicodeDecodeError, yaml.YAMLError, AttributeError, AlertError) as exc:
        raise AlertError(f"{path.name} cannot be read. Fix it or move it away.") from exc


def save_limits(
    path: Path,
    changes: Mapping[str, HoldingLimits],
    portfolio: PortfolioLimits | None = None,
) -> None:
    """Change the limits of the given tickers. The others stay as they are.

    The limits of the whole portfolio stay too when ``portfolio`` is None.
    """

    saved_limits, saved_whole = _load(path)
    limits = {**saved_limits, **{_ticker(key): row for key, row in changes.items()}}
    whole = portfolio if portfolio is not None else saved_whole
    rows = {}
    for ticker, row in sorted(limits.items()):
        percents = {WEIGHT: row.weight, DROP: row.drop}
        saved = {name: float(value) for name, value in percents.items() if value is not None}
        if saved:
            rows[ticker] = saved
    body: dict[str, object] = {"holdings": rows}
    if whole.any:
        percents = {name: getattr(whole, name) for name in _WHOLE}
        body["portfolio"] = {
            name: float(value) for name, value in percents.items() if value is not None
        }
    text = yaml.safe_dump(body, sort_keys=False, allow_unicode=True)
    _write(path, "# Limits of the holdings and of the whole portfolio, in percent.\n" + text)


def move_limits(path: Path, old: str, new: str) -> None:
    """Follow a holding to its new ticker. A limit the new ticker already has is kept."""

    limits = load_limits(path)
    moved = limits.get(old.strip().upper())
    if moved is None:
        return
    kept = limits.get(new.strip().upper(), HoldingLimits())
    joined = HoldingLimits(
        kept.weight if kept.weight is not None else moved.weight,
        kept.drop if kept.drop is not None else moved.drop,
    )
    save_limits(path, {old: HoldingLimits(), new: joined})


def load_memory(path: Path) -> Memory:
    if not path.exists():
        return Memory()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Memory(
            told={
                str(key): Told(float(row["limit"]), date.fromisoformat(row["day"]))
                for key, row in raw["told"].items()
            },
            gaps=frozenset(str(key) for key in raw["gaps"]),
            checked=datetime.fromisoformat(raw["checked"]) if raw["checked"] else None,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise AlertError(f"{path.name} cannot be read. Fix it or move it away.") from exc


def save_memory(path: Path, memory: Memory) -> None:
    payload = {
        "checked": memory.checked.isoformat(timespec="seconds") if memory.checked else "",
        "told": {
            key: {"limit": row.limit, "day": row.day.isoformat()}
            for key, row in sorted(memory.told.items())
        },
        "gaps": sorted(memory.gaps),
    }
    _write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _limits(row: object) -> HoldingLimits:
    found = _percents(row, (WEIGHT, DROP))
    return HoldingLimits(found[WEIGHT], found[DROP])


def _percents(row: object, names: Sequence[str]) -> dict[str, Decimal | None]:
    if not isinstance(row, dict):
        raise AlertError("the limits must be a map")
    found: dict[str, Decimal | None] = {}
    for name in names:
        value = row.get(name)
        if isinstance(value, bool):
            raise AlertError(_RULE)
        found[name] = None if value is None else read_limit(str(value))
    return found


def _ticker(value: object) -> str:
    # YAML reads an unquoted ON or NO as a truth value, which is not a ticker.
    if not isinstance(value, str) or not value.strip():
        raise AlertError(f"{value!r} is not a ticker")
    return value.strip().upper()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the file and then moved, so a reader never sees half of it.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
