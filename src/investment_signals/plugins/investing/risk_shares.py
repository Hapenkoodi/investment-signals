"""How the holdings move together, how much of the risk each one brings, and what-if sums.

Everything is about what is held now, over the last 52 weeks. The changes are
weekly and in euros: the exchanges close at different hours and a fund's value
comes days later, so daily changes would make holdings look less alike than
they are.

The risk is the standard deviation of the weekly changes of the portfolio with
today's weights. A holding's share of it is its weight times its covariance
with the portfolio, divided by the variance of the portfolio. The shares add up
to one. A holding that often moves the other way has a negative share.

A scenario is multiplication: an assumed fall times today's value. It does not
say how likely the fall is.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations

from investment_signals.plugins.investing.models import Bar, FxBar

WEEKS = 52
_WEEK = timedelta(days=7)
MARKET_FALL = 0.30
CURRENCY_FALL = 0.10
SECTOR_FALL = 0.30
HOLDING_FALL = 0.50
_REPLAY_WEEKS = 4
# Groups that are not a sector, so a fall of "the sector" would mean nothing.
NO_SECTOR = {"", "Unknown", "ETF", "Fund"}


@dataclass(frozen=True)
class Position:
    ticker: str
    name: str
    currency: str
    value: float


@dataclass(frozen=True)
class RiskShare:
    ticker: str
    name: str
    weight: float  # Of the whole portfolio, cash included.
    volatility: float  # Of the holding, for a year.
    share: float


@dataclass(frozen=True)
class Pair:
    left: str
    right: str
    correlation: float
    tickers: tuple[str, str] = ("", "")


@dataclass(frozen=True)
class RiskPicture:
    first: date
    last: date
    volatility: float  # Of the portfolio, for a year.
    shares: tuple[RiskShare, ...]
    pairs: tuple[Pair, ...]  # The most alike first.
    average: float | None
    left_out: tuple[str, ...]
    worst: tuple[date, date, float] | None  # Euros in the worst four weeks, with today's units.


@dataclass(frozen=True)
class Scenario:
    title: str
    assumption: str
    euros: float


def weekly_changes(
    closes: Sequence[Bar], rates: Sequence[FxBar] | None, last: date
) -> list[float] | None:
    """The 52 weekly changes in euros up to ``last``, or None when the prices do not cover them."""

    days = [bar.date for bar in closes]
    rate_days = [bar.date for bar in rates or ()]
    ends = [last - _WEEK * back for back in range(WEEKS, -1, -1)]
    if not closes or days[-1] < last - _WEEK:
        return None
    values = []
    for day in ends:
        index = bisect_right(days, day)
        if index == 0:
            return None
        value = closes[index - 1].close
        if rates is not None:
            found = bisect_right(rate_days, day)
            if found == 0:
                return None
            value *= rates[found - 1].eur_per_unit
        if value <= 0:
            return None
        values.append(value)
    return [now / before - 1.0 for before, now in zip(values, values[1:], strict=False)]


def risk_picture(
    positions: Sequence[Position],
    prices: Mapping[str, Sequence[Bar]],
    fx: Mapping[str, Sequence[FxBar]],
    total: float,
) -> RiskPicture | None:
    """None when no holding has a year of prices. ``total`` includes the cash."""

    ends = [bars[-1].date for bars in prices.values() if bars]
    if not ends or total <= 0:
        return None
    last = max(ends)
    changes: dict[str, list[float]] = {}
    left_out: list[str] = []
    for item in positions:
        rates = None if item.currency == "EUR" else fx.get(item.currency, ())
        found = weekly_changes(prices.get(item.ticker, ()), rates, last)
        if found is None:
            left_out.append(item.name)
        else:
            changes[item.ticker] = found
    covered = [item for item in positions if item.ticker in changes]
    if not covered:
        return None
    weights = {item.ticker: item.value / total for item in covered}
    portfolio = [
        sum(weights[ticker] * found[week] for ticker, found in changes.items())
        for week in range(WEEKS)
    ]
    variance = statistics.variance(portfolio)
    year = math.sqrt(WEEKS)
    shares = [
        RiskShare(
            ticker=item.ticker,
            name=item.name,
            weight=weights[item.ticker],
            volatility=statistics.stdev(changes[item.ticker]) * year,
            share=(
                weights[item.ticker]
                * statistics.covariance(changes[item.ticker], portfolio)
                / variance
                if variance > 0
                else 0.0
            ),
        )
        for item in covered
    ]
    moving = [item for item in covered if statistics.pvariance(changes[item.ticker]) > 0]
    pairs = [
        Pair(
            one.name,
            other.name,
            statistics.correlation(changes[one.ticker], changes[other.ticker]),
            (one.ticker, other.ticker),
        )
        for one, other in combinations(moving, 2)
    ]
    return RiskPicture(
        first=last - _WEEK * WEEKS,
        last=last,
        volatility=math.sqrt(variance) * year,
        shares=tuple(sorted(shares, key=lambda item: -item.share)),
        pairs=tuple(sorted(pairs, key=lambda item: -item.correlation)),
        average=statistics.fmean(item.correlation for item in pairs) if pairs else None,
        left_out=tuple(left_out),
        worst=_worst(covered, changes, last),
    )


def _worst(
    covered: Sequence[Position], changes: Mapping[str, Sequence[float]], last: date
) -> tuple[date, date, float] | None:
    found: tuple[date, date, float] | None = None
    for start in range(WEEKS - _REPLAY_WEEKS + 1):
        euros = sum(
            item.value
            * (
                math.prod(1.0 + c for c in changes[item.ticker][start : start + _REPLAY_WEEKS])
                - 1.0
            )
            for item in covered
        )
        if euros < 0 and (found is None or euros < found[2]):
            begin = last - _WEEK * (WEEKS - start)
            found = (begin, begin + _WEEK * _REPLAY_WEEKS, euros)
    return found


def scenarios(
    positions: Sequence[Position],
    sectors: Sequence[tuple[str, float]],
    picture: RiskPicture | None,
) -> list[Scenario]:
    """What today's holdings would lose. ``sectors`` are shares of the holdings, without cash."""

    if not positions:
        return []
    invested = sum(item.value for item in positions)
    foreign = sum(item.value for item in positions if item.currency != "EUR")
    rows = [
        Scenario(
            "Everything falls",
            f"Every holding loses {MARKET_FALL:.0%} of its price, bond funds too.",
            -invested * MARKET_FALL,
        )
    ]
    if foreign:
        rows.append(
            Scenario(
                "The euro gets stronger",
                f"Every other currency loses {CURRENCY_FALL:.0%} against the euro. "
                "Prices stay the same.",
                -foreign * CURRENCY_FALL,
            )
        )
        both = invested * MARKET_FALL + foreign * (1 - MARKET_FALL) * CURRENCY_FALL
        rows.append(Scenario("Both at once", "The two above on the same day.", -both))
    named = [(name, weight) for name, weight in sectors if name not in NO_SECTOR]
    if named:
        name, weight = max(named, key=lambda item: item[1])
        rows.append(
            Scenario(
                f"The largest sector falls: {name}",
                f"{name} loses {SECTOR_FALL:.0%}, inside funds too when their sectors are known. "
                "The rest stays the same.",
                -invested * weight * SECTOR_FALL,
            )
        )
    largest = max(positions, key=lambda item: item.value)
    rows.append(
        Scenario(
            f"The largest holding halves: {largest.name}",
            f"It loses {HOLDING_FALL:.0%}. The rest stays the same.",
            -largest.value * HOLDING_FALL,
        )
    )
    if picture is not None and picture.worst is not None:
        begin, end, euros = picture.worst
        rows.append(
            Scenario(
                "The worst four weeks of the past year again",
                f"Prices and rates move as they did from {begin} to {end}, "
                "with the units you have now.",
                euros,
            )
        )
    return rows
