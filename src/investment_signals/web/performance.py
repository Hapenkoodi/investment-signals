"""The dashboard's total return and its comparison with an index.

The prices are the ones already saved, so nothing here waits for the network.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape

from markupsafe import Markup

from fi_tax.models import Transaction
from investment_signals.plugins.investing import benchmarks
from investment_signals.plugins.investing.benchmarks import Benchmark
from investment_signals.plugins.investing.market import (
    MarketData,
    MarketDataError,
    TotalHistoryMarket,
)
from investment_signals.plugins.investing.models import FxBar, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.positions import read_trades
from investment_signals.plugins.investing.total_return import (
    PriceHistory,
    TotalReturn,
    UnitPath,
    euro_path,
    total_return,
    unit_paths,
)
from investment_signals.web import periods
from investment_signals.web.charts import value_range
from investment_signals.web.format import percent
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import chosen_benchmark, open_market, view_portfolio

FORMULA = (
    "Time-weighted: each day is the value of the units held the evening before at the day's "
    "close, plus their dividends before tax, divided by the value the evening before. "
    "The days are multiplied together, so money you add or take out does not count as a return. "
    "Trading fees, taxes, and cash are not included."
)
# An index may miss a holiday or the latest session. More than this is a gap.
_INDEX_GAP = timedelta(days=7)

Path = Sequence[tuple[date, float]]


@dataclass(frozen=True)
class Performance:
    """Formatted figures for the panel. ``problem`` replaces them when there are none."""

    chart: Markup = Markup("")
    title: str = "Total return"
    span: str = ""
    total: str = ""
    total_class: str = "flat"
    dividends: str = ""
    index_name: str = ""
    index_return: str = ""
    index_class: str = "flat"
    difference: str = ""
    difference_class: str = "flat"
    incomplete: bool = False
    gaps: tuple[str, ...] = ()
    index_note: str = ""
    formula: str = FORMULA
    problem: str = ""


def load_performance(paths: WebPaths, period: str = periods.DEFAULT) -> Performance:
    """The holdings' total return over ``period`` next to the chosen index."""

    try:
        portfolio = view_portfolio(paths)
    except PortfolioError as exc:
        return Performance(problem=str(exc))
    market = open_market(paths)
    chosen = periods.parse(period)
    result = measured_return(paths, portfolio, market, chosen)
    if result is None:
        return Performance(problem=_waiting(market, "Prices with dividends have"))
    if result.total is None:
        return Performance(problem="There are not enough saved prices for this period.")
    index = _chosen(paths, market)
    index_path: Path = ()
    index_note = ""
    if index is not None:
        index_path, index_note = _index_path(market, index, [day for day, _ in result.points])
    return _formatted(result, index if index_path else None, index_path, index_note, chosen)


@dataclass(frozen=True)
class ReturnInputs:
    """What a return is calculated from. ``latest`` is the last day with a price."""

    trades: list[Transaction]
    units: list[UnitPath]
    histories: dict[str, PriceHistory]
    rates: dict[str, list[FxBar]]
    latest: date


def return_inputs(paths: WebPaths, portfolio: Portfolio, market: MarketData) -> ReturnInputs | None:
    """None when no price with dividends is saved."""

    trades = read_trades(paths.transactions_path)
    units = unit_paths(portfolio, trades)
    histories = _histories(market, units)
    if not histories:
        return None
    return ReturnInputs(
        trades=trades,
        units=units,
        histories=histories,
        rates=_rates(market, {path.currency for path in units}),
        latest=max(history.closes[-1].date for history in histories.values()),
    )


def measured_return(
    paths: WebPaths, portfolio: Portfolio, market: MarketData, period: periods.Period
) -> TotalReturn | None:
    """The unformatted total return, or None when no price with dividends is saved."""

    found = return_inputs(paths, portfolio, market)
    if found is None:
        return None
    start = periods.start_of(period, found.latest)
    return total_return(found.units, found.histories, found.rates, start, trades=found.trades)


def _chosen(paths: WebPaths, market: MarketData) -> Benchmark | None:
    index = chosen_benchmark(paths)
    if index is not None and market.source == "fixture":
        return benchmarks.EXAMPLE
    return index


def _histories(market: MarketData, units: Sequence[UnitPath]) -> dict[str, PriceHistory]:
    found: dict[str, PriceHistory] = {}
    if not isinstance(market, TotalHistoryMarket):
        return found
    for path in units:
        try:
            found[path.ticker] = market.total_history(path.ticker)
        except MarketDataError:
            continue
    return found


def _rates(market: MarketData, currencies: set[str]) -> dict[str, list[FxBar]]:
    found: dict[str, list[FxBar]] = {}
    for code in currencies - {"EUR"}:
        try:
            found[code] = market.fx(code)
        except MarketDataError:
            continue
    return found


def _index_path(market: MarketData, index: Benchmark, days: Sequence[date]) -> tuple[Path, str]:
    try:
        closes = market.history(index.symbol)
        rates = None if index.currency == "EUR" else market.fx(index.currency)
    except MarketDataError:
        return (), _waiting(market, f"{index.name} prices have")
    path = euro_path(closes, rates, days)
    if not path:
        return (), (
            f"The saved {index.name} prices start later than this period, so it is not compared."
        )
    if closes[-1].date < days[-1] - _INDEX_GAP:
        return (), (
            f"The saved {index.name} prices end on {closes[-1].date.isoformat()}, "
            "so it is not compared."
        )
    return path, index.note


def _waiting(market: MarketData, what: str) -> str:
    if market.source == "fixture":
        return f"{what} not been added to the example files."
    return (
        f"{what} not been saved yet. They are fetched in the background, "
        "so open the page again in a minute."
    )


def _formatted(
    result: TotalReturn,
    index: Benchmark | None,
    index_path: Path,
    index_note: str,
    period: periods.Period,
) -> Performance:
    total = result.total or 0.0
    first, last = result.points[0][0], result.points[-1][0]
    index_return = index_path[-1][1] / index_path[0][1] - 1.0 if index_path else 0.0
    gap = total - index_return
    return Performance(
        chart=_chart(result.points, index_path, index.name if index else ""),
        title=f"Total return, {period.long}",
        span=f"{first.isoformat()} to {last.isoformat()}",
        total=percent(total, signed=True),
        total_class=_tone(total),
        dividends=_points(total - result.price_return),
        index_name=index.name if index else "",
        index_return=percent(index_return, signed=True) if index else "",
        index_class=_tone(index_return),
        difference=_points(gap) if index else "",
        difference_class=_tone(gap),
        incomplete=not result.complete,
        gaps=_gaps(result),
        index_note=index_note,
    )


def _gaps(result: TotalReturn) -> tuple[str, ...]:
    lines = (
        (result.left_out, "No price history, so left out"),
        (result.joined_late, "Counted only from the first saved price"),
        (result.stopped, "Prices stopped, so the last one is used"),
        (result.too_few_units, "The trades and the units held do not match"),
        (
            result.missing_dividends,
            "A dividend is in your transactions but not in the price source, so it is not counted",
        ),
    )
    return tuple(f"{text}: {', '.join(names)}." for names, text in lines if names)


def _tone(value: float) -> str:
    shown = round(value, 3)
    return "up" if shown > 0 else "down" if shown < 0 else "flat"


def _points(value: float) -> str:
    """A difference between two percentages, in percentage points."""

    return percent(value, signed=True).replace("%", " pp")


def _chart(own: Path, index: Path, index_name: str) -> Markup:
    """Two lines from the same starting point. The axis is the change in percent."""

    values = [value for _day, value in (*own, *index)]
    floor, mid, ceiling = value_range(min(values), max(values))
    width, height, top, bottom = 720.0, 180.0, 12.0, 164.0
    last = len(own) - 1

    def at(position: int, value: float) -> tuple[float, float]:
        x = 8.0 + position / last * (width - 16.0)
        return x, bottom - (value - floor) / (ceiling - floor) * (bottom - top)

    def line(path: Path, name: str) -> str:
        coords = " ".join(
            "{:.1f},{:.1f}".format(*at(position, value))
            for position, (_day, value) in enumerate(path)
        )
        return (
            f'<polyline class="{name}" fill="none" stroke-width="2" '
            f'vector-effect="non-scaling-stroke" points="{coords}"/>'
        )

    points: list[str] = []
    for position, (day, value) in enumerate(own):
        tip = f"{day.isoformat()} · Portfolio {_change(value)}"
        if index:
            tip += f" · {index_name} {_change(index[position][1])}"
        x, y = at(position, value)
        points.append(
            f'<circle class="chart-point" cx="{x:.1f}" cy="{y:.1f}" r="8" '
            f'fill="transparent" stroke="none" data-tip="{escape(tip)}"></circle>'
        )
    grid = "".join(
        f'<line x1="8" y1="{y:.1f}" x2="{width - 8:.0f}" y2="{y:.1f}" '
        f'stroke="var(--line)" stroke-width="1" vector-effect="non-scaling-stroke"/>'
        for y in (top, (top + bottom) / 2, bottom)
    )
    labels = "".join(f"<span>{_axis(tick)}</span>" for tick in (ceiling, mid, floor))
    summary = f"Portfolio {_change(own[-1][1])}"
    legend = '<span class="key key-own">Portfolio</span>'
    if index:
        summary += f", {index_name} {_change(index[-1][1])}"
        legend += f'<span class="key key-index">{escape(index_name)}</span>'
    return Markup(
        f'<p class="chart-legend">{legend}</p>'
        f'<figure class="value-chart">'
        f'<div class="y-axis" aria-hidden="true">{labels}</div>'
        f'<div class="value-plot">'
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" '
        f'preserveAspectRatio="none" role="img" '
        f'aria-label="{escape(summary)}">'
        f"{grid}"
        f"{line(index, 'index-line') if index else ''}"
        f"{line(own, 'value-line')}"
        f"{''.join(points)}"
        f"</svg>"
        f'<p class="chart-tip" hidden></p>'
        f'<div class="x-axis"><span>{own[0][0].isoformat()}</span>'
        f"<span>{own[-1][0].isoformat()}</span></div>"
        f"</div></figure>"
    )


def _change(value: float) -> str:
    return percent(value / 100.0 - 1.0, signed=True)


def _axis(value: float) -> str:
    change = round(value - 100.0, 2)
    sign = "+" if change > 0 else "−" if change < 0 else ""
    return f"{sign}{abs(change):g}%"
