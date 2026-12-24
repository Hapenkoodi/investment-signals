"""The time-weighted return of each calendar month.

The months multiply together into the return of the whole series. The first
month starts at the first price and the last one ends at the latest price, so
those two can be shorter than a month.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class MonthReturn:
    year: int
    month: int
    value: float
    whole: bool


def monthly_returns(points: Sequence[tuple[date, float]]) -> list[MonthReturn]:
    """``points`` are the days and levels of ``TotalReturn``, the oldest first."""

    if len(points) < 2:
        return []
    ends: dict[tuple[int, int], float] = {}
    for day, level in points:
        ends[(day.year, day.month)] = level
    first, before = points[0]
    last = points[-1][0]
    found = []
    for (year, month), level in ends.items():
        starts = (year, month) == (first.year, first.month)
        if starts and points[1][0].month != month:
            continue  # Only the opening value is in this month.
        whole = not starts and ((year, month) != (last.year, last.month) or _month_is_over(last))
        found.append(MonthReturn(year, month, level / before - 1.0, whole))
        before = level
    return found


def _month_is_over(day: date) -> bool:
    """True when no weekday of the month is left after ``day``."""

    following = day + timedelta(days=1)
    while following.weekday() >= 5:
        following += timedelta(days=1)
    return following.month != day.month
