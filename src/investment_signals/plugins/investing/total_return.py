"""Time-weighted total return of the holdings, dividends included.

One day's return is what the units held the evening before are worth at the
day's close, plus the dividends they earned that day, divided by what they were
worth the evening before. The days are multiplied together. Money paid in or
taken out changes the units of the next day and not the return, which is what
"time-weighted" means.

The closes must not be adjusted for dividends, or each dividend would count
twice. They must be adjusted for splits, the way Yahoo's plain close is.

Units are counted backwards from what is held now, by undoing the trades made
after each day. A trade counts from the close of its day, so its own price and
fee are not in the return. Cash is left out, because its history is not known.
A gap is reported in the result and never filled with a guess.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import Bar, FxBar, Portfolio

# Units this close to zero are a rounding remainder, not a position.
_DUST = 1e-6
# A series that ends this long before the others has stopped, not taken a holiday.
_STALE = timedelta(days=10)
# A payment reaches the account within this time of the day the share goes ex-dividend.
_PAYMENT = timedelta(days=120)


@dataclass(frozen=True)
class PriceHistory:
    """Split-adjusted closes, and the dividends and splits of the same days.

    ``dividends`` are per unit in the listing currency on the ex-dividend day,
    before tax. ``splits`` are new units per old unit.
    """

    closes: tuple[Bar, ...]
    dividends: tuple[tuple[date, float], ...] = ()
    splits: tuple[tuple[date, float], ...] = ()


@dataclass(frozen=True)
class UnitPath:
    """Units of one ticker now, and the signed trades that led to them."""

    ticker: str
    name: str
    currency: str
    units_now: float
    trades: tuple[tuple[date, float], ...] = ()

    def on(self, day: date, splits: Sequence[tuple[date, float]] = ()) -> float:
        """Units held at the close of ``day``, counted in today's units."""

        units = self.units_now
        for traded_on, change in self.trades:
            if traded_on > day:
                for split_on, ratio in splits:
                    if traded_on < split_on:
                        change *= ratio
                units -= change
        return 0.0 if abs(units) < _DUST else units


@dataclass(frozen=True)
class TotalReturn:
    """The return path, scaled to 100 on its first day, and what is missing from it."""

    points: tuple[tuple[date, float], ...]
    price_return: float
    left_out: tuple[str, ...] = ()
    joined_late: tuple[str, ...] = ()
    stopped: tuple[str, ...] = ()
    too_few_units: tuple[str, ...] = ()
    missing_dividends: tuple[str, ...] = ()

    @property
    def total(self) -> float | None:
        if len(self.points) < 2:
            return None
        return self.points[-1][1] / self.points[0][1] - 1.0

    @property
    def complete(self) -> bool:
        return not (
            self.left_out
            or self.joined_late
            or self.stopped
            or self.too_few_units
            or self.missing_dividends
        )


def unit_paths(portfolio: Portfolio, trades: Sequence[Transaction]) -> list[UnitPath]:
    """One path per ticker that is held now or appears in the trades."""

    units: dict[str, float] = {}
    names: dict[str, str] = {}
    currencies: dict[str, str] = {}
    changes: dict[str, list[tuple[date, float]]] = {}
    for holding in portfolio.holdings:
        key = holding.ticker.strip().upper()
        units[key] = units.get(key, 0.0) + holding.shares
        names.setdefault(key, holding.name)
        currencies.setdefault(key, holding.currency)
    for row in trades:
        if row.action not in {"buy", "sell"}:
            continue
        key = row.ticker.strip().upper()
        signed = float(row.quantity) if row.action == "buy" else -float(row.quantity)
        changes.setdefault(key, []).append((row.trade_date, signed))
        units.setdefault(key, 0.0)
        names.setdefault(key, key)
        currencies.setdefault(key, row.currency)
    return [
        UnitPath(key, names[key], currencies[key], held, tuple(sorted(changes.get(key, []))))
        for key, held in units.items()
    ]


def total_return(
    paths: Sequence[UnitPath],
    histories: Mapping[str, PriceHistory],
    fx: Mapping[str, Sequence[FxBar]],
    start: date,
    *,
    trades: Sequence[Transaction] = (),
) -> TotalReturn:
    """Chain the daily returns from the last close on or before ``start``.

    A ticker without an entry in ``histories``, or in a currency without an
    entry in ``fx``, is left out and named. ``trades`` is only used to check
    that each dividend received has one in the price history.
    """

    priced: dict[str, EuroSeries] = {}
    for path in paths:
        history = histories.get(path.ticker)
        rates = None if path.currency == "EUR" else fx.get(path.currency)
        if history is None or not history.closes or (path.currency != "EUR" and not rates):
            continue
        priced[path.ticker] = EuroSeries(history, rates)
    days = sorted({bar.date for ticker in priced for bar in histories[ticker].closes})
    first = max(0, bisect_right(days, start) - 1)
    days = days[first:]
    opening = days[0] if days else start

    left_out = [
        path.name
        for path in paths
        if path.ticker not in priced
        and (path.units_now > _DUST or any(day > opening for day, _change in path.trades))
    ]
    active = [path for path in paths if path.ticker in priced]
    late: list[str] = []
    stopped: list[str] = []
    short: list[str] = []
    points: list[tuple[date, float]] = []
    level = price_level = 100.0
    for before, day in zip(days, days[1:], strict=False):
        opened = closed = dividends = 0.0
        for path in active:
            series = priced[path.ticker]
            units = path.on(before, series.history.splits)
            if units < 0:
                _note(short, path.name)
            if units <= 0:
                continue
            old = series.close(before)
            new = series.close(day)
            if old is None or new is None:
                _note(late, path.name)
                continue
            if day - series.last > _STALE:
                _note(stopped, path.name)
            opened += units * old
            closed += units * new
            dividends += units * series.dividends(before, day)
        if opened <= 0:
            if points:
                points.append((day, level))
            continue
        if not points:
            points.append((before, level))
        level *= (closed + dividends) / opened
        price_level *= closed / opened
        points.append((day, level))
    return TotalReturn(
        points=tuple(points),
        price_return=price_level / 100.0 - 1.0,
        left_out=tuple(left_out),
        joined_late=tuple(late),
        stopped=tuple(stopped),
        too_few_units=tuple(short),
        missing_dividends=_unmatched(active, histories, trades, opening),
    )


def euro_path(
    closes: Sequence[Bar], rates: Sequence[FxBar] | None, days: Sequence[date]
) -> list[tuple[date, float]]:
    """A price series in euros on ``days``, scaled to 100 on the first of them.

    Empty when the series has no price on or before that first day.
    """

    if not closes or not days:
        return []
    series = EuroSeries(PriceHistory(tuple(closes)), rates)
    base = series.close(days[0])
    if not base:
        return []
    return [(day, 100.0 * (series.close(day) or base) / base) for day in days]


class EuroSeries:
    """Look up closes and dividends in euros. The last known value carries forward."""

    def __init__(self, history: PriceHistory, rates: Sequence[FxBar] | None) -> None:
        self.history = history
        self.last = history.closes[-1].date
        self._days = [bar.date for bar in history.closes]
        self._rates = rates
        self._rate_days = [bar.date for bar in rates or ()]

    def price(self, day: date) -> float | None:
        """The close in the listing currency."""

        index = bisect_right(self._days, day)
        return self.history.closes[index - 1].close if index else None

    def close(self, day: date) -> float | None:
        price, rate = self.price(day), self.rate(day)
        return None if price is None or rate is None else price * rate

    def dividends(self, after: date, until: date) -> float:
        paid = sum(amount for day, amount in self.history.dividends if after < day <= until)
        return paid * (self.rate(until) or 0.0) if paid else 0.0

    def rate(self, day: date) -> float | None:
        if self._rates is None:
            return 1.0
        index = bisect_right(self._rate_days, day)
        return self._rates[index - 1].eur_per_unit if index else None


def _unmatched(
    active: Sequence[UnitPath],
    histories: Mapping[str, PriceHistory],
    trades: Sequence[Transaction],
    opening: date,
) -> tuple[str, ...]:
    """Names with a dividend in the transactions and none in the price history."""

    names = {path.ticker: path.name for path in active}
    found: list[str] = []
    for row in trades:
        key = row.ticker.strip().upper()
        if row.action != "dividend" or key not in names or row.trade_date <= opening:
            continue
        history = histories[key]
        earliest = row.trade_date - _PAYMENT
        if history.closes[0].date > earliest:
            # It may have gone ex-dividend before the saved history begins.
            continue
        if not any(earliest <= day <= row.trade_date for day, _amount in history.dividends):
            _note(found, names[key])
    return tuple(found)


def _note(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)
