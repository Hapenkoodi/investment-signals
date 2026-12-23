"""Price trends of one name, computed from its daily closes.

The trend compares the last close with its 50-session and 200-session averages.
The 52-week high and low are closes too, not the prices of a single trade. The
market source adjusts the closes for dividends and splits. A figure whose
history is too short stays None. The model is not asked, and a trend describes
the past: it is not a forecast or a recommendation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from investment_signals.plugins.investing.indicators import PRICE_SOURCE, Indicator
from investment_signals.plugins.investing.models import Bar

SHORT_AVERAGE = 50
LONG_AVERAGE = 200
QUARTER = 63
WEEK = 5

RISING = "Rising"
FALLING = "Falling"
MIXED = "Mixed"

YEAR = timedelta(days=364)
# The history may start a few days late, because the exchange was closed.
_LATE_START = timedelta(days=7)

STATE_DETAIL = {
    RISING: "The price is above its 50-day average, and that is above the 200-day average.",
    FALLING: "The price is below its 50-day average, and that is below the 200-day average.",
    MIXED: "The price and its 50-day and 200-day averages do not point the same way.",
    "": "There are fewer than 200 daily closes, so the trend is blank.",
}


@dataclass(frozen=True)
class PriceTrend:
    """Fractions, so 0.05 is five percent. ``changes`` tells what is new in five sessions."""

    as_of: date | None
    state: str = ""
    quarter: float | None = None
    versus_short: float | None = None
    versus_long: float | None = None
    versus_high: float | None = None
    versus_low: float | None = None
    changes: tuple[str, ...] = ()


def average(closes: Sequence[float], sessions: int) -> float | None:
    """The mean of the last closes. None when there are fewer of them."""

    return sum(closes[-sessions:]) / sessions if len(closes) >= sessions else None


def trend_state(closes: Sequence[float]) -> str:
    """Rising, Falling, or Mixed. Empty when 200 closes are not available."""

    short, long = average(closes, SHORT_AVERAGE), average(closes, LONG_AVERAGE)
    if short is None or long is None:
        return ""
    if closes[-1] > short > long:
        return RISING
    if closes[-1] < short < long:
        return FALLING
    return MIXED


def price_trend(bars: Sequence[Bar]) -> PriceTrend:
    """Every trend figure of one name. ``bars`` are in date order."""

    if not bars:
        return PriceTrend(None)
    closes = [bar.close for bar in bars]
    last = closes[-1]
    year = _last_year(bars)
    return PriceTrend(
        as_of=bars[-1].date,
        state=trend_state(closes),
        quarter=_versus(last, closes[-QUARTER - 1] if len(closes) > QUARTER else None),
        versus_short=_versus(last, average(closes, SHORT_AVERAGE)),
        versus_long=_versus(last, average(closes, LONG_AVERAGE)),
        versus_high=_versus(last, max(year) if year else None),
        versus_low=_versus(last, min(year) if year else None),
        changes=(*_crossings(closes), *_new_extremes(year)),
    )


def trend_indicators(trend: PriceTrend) -> tuple[Indicator, ...]:
    """The figures as rows for the page of one name."""

    rows = (
        ("Three months", trend.quarter, f"The last close against the one {QUARTER} sessions ago."),
        ("Against 50-day average", trend.versus_short, "The mean of the last 50 closes."),
        ("Against 200-day average", trend.versus_long, "The mean of the last 200 closes."),
        ("Against 52-week high", trend.versus_high, "The highest close of the last 52 weeks."),
        ("Against 52-week low", trend.versus_low, "The lowest close of the last 52 weeks."),
    )
    return tuple(
        Indicator(label, value, "change", PRICE_SOURCE, trend.as_of, detail)
        for label, value, detail in rows
    )


def _versus(last: float, other: float | None) -> float | None:
    return last / other - 1.0 if other is not None and other > 0 else None


def _last_year(bars: Sequence[Bar]) -> list[float]:
    """The closes of the last 52 weeks. Empty when the history does not reach that far."""

    first = bars[-1].date - YEAR
    if bars[0].date > first + _LATE_START:
        return []
    return [bar.close for bar in bars if bar.date >= first]


def _crossings(closes: Sequence[float]) -> list[str]:
    before = closes[:-WEEK]
    old_short, old_long = average(before, SHORT_AVERAGE), average(before, LONG_AVERAGE)
    short, long = average(closes, SHORT_AVERAGE), average(closes, LONG_AVERAGE)
    if old_short is None or old_long is None or short is None or long is None:
        return []
    found = []
    if before[-1] <= old_long and closes[-1] > long:
        found.append("Rose above its 200-day average")
    elif before[-1] >= old_long and closes[-1] < long:
        found.append("Fell below its 200-day average")
    if old_short <= old_long and short > long:
        found.append("50-day average rose above the 200-day average")
    elif old_short >= old_long and short < long:
        found.append("50-day average fell below the 200-day average")
    return found


def _new_extremes(year: Sequence[float]) -> list[str]:
    earlier, week = year[:-WEEK], year[-WEEK:]
    if not earlier:
        return []
    found = []
    if max(week) > max(earlier):
        found.append("New 52-week high")
    if min(week) < min(earlier):
        found.append("New 52-week low")
    return found
