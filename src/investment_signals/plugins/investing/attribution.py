"""What a return is made of: each holding, prices, currencies, and dividends.

The parts are of the time-weighted total return in ``total_return``. A day's
part of a holding is its gain that day divided by the value of all holdings the
evening before. Added up as such, the days would not give the chained return.
So each day's part is multiplied by how much the portfolio had grown by the
evening before, and then the parts add up to the return exactly.

A day's gain has three parts. With the price p and the euro rate r of the
evening before, and P and R of the day: the currency part is p × (R − r), the
price part is (P − p) × R, and the rest is the dividend.

The money-weighted return is the growth rate at which the opening value and
each purchase grow into the sales, the dividends, and the closing value. It
depends on when money was added, which the time-weighted return does not.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import FxBar
from investment_signals.plugins.investing.total_return import (
    EuroSeries,
    PriceHistory,
    UnitPath,
)


@dataclass(frozen=True)
class Part:
    """One holding's part of the total return. 0.01 is one percentage point."""

    ticker: str
    name: str
    currency: str
    price: float
    fx: float
    dividends: float

    @property
    def total(self) -> float:
        return self.price + self.fx + self.dividends


@dataclass(frozen=True)
class Gain:
    """One holding in euros: closing − opening − bought + sold + dividends."""

    ticker: str
    opening: float
    bought: float
    sold: float
    dividends: float
    closing: float

    @property
    def euros(self) -> float:
        return self.closing - self.opening - self.bought + self.sold + self.dividends


@dataclass(frozen=True)
class Attribution:
    first: date
    last: date
    parts: tuple[Part, ...]
    gains: tuple[Gain, ...]
    money_weighted: float | None  # For the whole period, not for a year.
    not_counted: tuple[str, ...]  # In the parts, but not in the euros.

    @property
    def total(self) -> float:
        return sum(part.total for part in self.parts)

    @property
    def euros(self) -> float:
        return sum(gain.euros for gain in self.gains)


def attribute(
    paths: Sequence[UnitPath],
    histories: Mapping[str, PriceHistory],
    fx: Mapping[str, Sequence[FxBar]],
    start: date,
    trades: Sequence[Transaction] = (),
) -> Attribution | None:
    """Split the return that ``total_return`` gives for the same input."""

    series: dict[str, EuroSeries] = {}
    for path in paths:
        history = histories.get(path.ticker)
        rates = None if path.currency == "EUR" else fx.get(path.currency)
        if history and history.closes and (path.currency == "EUR" or rates):
            series[path.ticker] = EuroSeries(history, rates)
    days = sorted({bar.date for ticker in series for bar in histories[ticker].closes})
    days = days[max(0, bisect_right(days, start) - 1) :]
    active = [path for path in paths if path.ticker in series]

    sums = {path.ticker: [0.0, 0.0, 0.0] for path in active}
    held: set[str] = set()
    level = 1.0
    first: date | None = None
    for before, day in zip(days, days[1:], strict=False):
        steps: list[tuple[str, float, float, float]] = []
        opened = 0.0
        for path in active:
            one = series[path.ticker]
            units = path.on(before, one.history.splits)
            price, rate, now, rate_now = (
                one.price(before),
                one.rate(before),
                one.price(day),
                one.rate(day),
            )
            if units <= 0 or price is None or rate is None or now is None or rate_now is None:
                continue
            opened += units * price * rate
            steps.append(
                (
                    path.ticker,
                    units * (now - price) * rate_now,
                    units * price * (rate_now - rate),
                    units * one.dividends(before, day),
                )
            )
        if opened <= 0:
            continue
        first = first or before
        for ticker, *amounts in steps:
            held.add(ticker)
            for index, amount in enumerate(amounts):
                sums[ticker][index] += level * amount / opened
        level *= 1.0 + sum(sum(amounts) for _ticker, *amounts in steps) / opened
    if first is None:
        return None

    last = days[-1]
    gains: list[Gain] = []
    flows: list[tuple[date, float]] = []
    not_counted: list[str] = []
    for path in active:
        found = _gain(path, series[path.ticker], days, first, trades)
        if found is None:
            not_counted.append(path.name)
            continue
        gain, moved = found
        if path.ticker in held or gain.bought or gain.sold:
            gains.append(gain)
            flows += moved
    return Attribution(
        first=first,
        last=last,
        parts=tuple(
            Part(path.ticker, path.name, path.currency, *sums[path.ticker])
            for path in active
            if path.ticker in held
        ),
        gains=tuple(gains),
        money_weighted=money_weighted(flows, first, last),
        not_counted=tuple(not_counted),
    )


def _gain(
    path: UnitPath,
    series: EuroSeries,
    days: Sequence[date],
    first: date,
    trades: Sequence[Transaction],
) -> tuple[Gain, list[tuple[date, float]]] | None:
    """The euros of one holding, and its flows from the owner's side.

    None when the trades do not lead to the units held, because then a purchase
    or a sale is missing and the result would be wrong by its whole amount.
    """

    splits = series.history.splits
    # A price history can begin after the period. The holding then joins on its first day.
    counted = [day for day in days if day >= first and series.close(day) is not None]
    if not counted:
        return None
    begin, last = counted[0], counted[-1]
    if any(path.on(day, splits) < 0 for day in counted):
        return None
    opening = path.on(begin, splits) * (series.close(begin) or 0.0)
    closing = path.on(last, splits) * (series.close(last) or 0.0)
    flows = [(begin, -opening)]
    bought = sold = paid = 0.0
    for row in trades:
        if row.ticker.strip().upper() != path.ticker or not begin < row.trade_date <= last:
            continue
        if row.action not in {"buy", "sell"} or row.unit_price is None:
            continue
        amount = float(row.quantity * row.unit_price * row.fx_rate_to_eur)
        fee = float(row.fee * row.fx_rate_to_eur)
        if row.action == "buy":
            bought += amount + fee
            flows.append((row.trade_date, -amount - fee))
        else:
            sold += amount - fee
            flows.append((row.trade_date, amount - fee))
    for before, day in zip(counted, counted[1:], strict=False):
        dividend = path.on(before, splits) * series.dividends(before, day)
        if dividend:
            paid += dividend
            flows.append((day, dividend))
    flows.append((last, closing))
    return Gain(path.ticker, opening, bought, sold, paid, closing), flows


def money_weighted(flows: Sequence[tuple[date, float]], first: date, last: date) -> float | None:
    """The return of the whole period that makes the flows worth zero on the last day.

    Money paid in is negative. None when no rate does it. When several do, the
    one closest to zero is given.
    """

    length = (last - first).days
    if length <= 0 or not any(value < 0 for _day, value in flows):
        return None

    def left(growth: float) -> float:
        return sum(value * math.pow(growth, (last - day).days / length) for day, value in flows)

    # Search outwards from no growth for the first change of sign, then halve it.
    step = 1.05
    low = high = 1.0
    at_low = at_high = left(1.0)
    if at_low == 0:
        return 0.0
    for _ in range(300):
        lower, higher = low / step, high * step
        below, above = left(lower), left(higher)
        if below * at_low <= 0:
            return _root(left, lower, low) - 1.0
        if above * at_high <= 0:
            return _root(left, high, higher) - 1.0
        low, at_low, high, at_high = lower, below, higher, above
    return None


def _root(left: Callable[[float], float], low: float, high: float) -> float:
    sign = left(low) > 0
    for _ in range(100):
        middle = (low + high) / 2
        if (left(middle) > 0) == sign:
            low = middle
        else:
            high = middle
    return (low + high) / 2
