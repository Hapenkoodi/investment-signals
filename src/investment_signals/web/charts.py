"""SVG charts from the fixture prices. The model is not involved."""

import math
from collections.abc import Container, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape

from markupsafe import Markup
from markupsafe import escape as markup_escape

from investment_signals.plugins.investing.lookthrough import portfolio_exposure
from investment_signals.plugins.investing.manual_prices import (
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.models import Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError, compute_risk, euro_value_series
from investment_signals.web import periods
from investment_signals.web.format import money
from investment_signals.web.links import linked
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import open_market, view_portfolio


@dataclass(frozen=True)
class Charts:
    """Three figures for the dashboard. Empty markup when prices are missing."""

    value: Markup
    weights: Markup
    sectors: Markup
    countries: Markup
    error: str | None


def load_charts(
    paths: WebPaths,
    period: str = periods.DEFAULT,
    *,
    stock_pages: Container[str] = (),
    static: bool = False,
) -> Charts:
    """Mark the private portfolio and draw the charts for ``period``.

    A name in the weights chart links to its page when it is in ``stock_pages``.
    """

    try:
        portfolio = view_portfolio(paths)
    except PortfolioError as exc:
        return _empty(str(exc))
    market = open_market(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, _skipped = mark_portfolio(
        portfolio, market, book
    )
    chosen = periods.parse(period)
    start = periods.start_of(chosen, periods.latest_day(prices, date.today()))
    prices, fx = periods.trim_all(prices, fx, start)
    if not priced:
        return _empty("No priced holdings.")
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    try:
        series = euro_value_series(covered, prices, fx, euro_marks=marks, mark_as_of=mark_as_of)
        risk = compute_risk(covered, prices, fx, sectors, euro_marks=marks, mark_as_of=mark_as_of)
        exposure = portfolio_exposure(risk.holdings, priced, sectors, market)
        risk = compute_risk(
            covered,
            prices,
            fx,
            sectors,
            euro_marks=marks,
            mark_as_of=mark_as_of,
            sector_weights=list(exposure.sectors),
            country_weights=list(exposure.countries),
        )
    except (MarketDataError, RiskError) as exc:
        return _empty(str(exc))
    # Names, not tickers: a fund ticker such as 0P0000ABCD.F says nothing.
    weight_rows = [
        (
            linked(item.ticker, _short(item.name or item.ticker), stock_pages, static=static),
            item.weight,
            f"{item.name} · {item.ticker}",
        )
        for item in risk.holdings
    ]
    cash_weight = risk.cash_eur / risk.total_value_eur if risk.total_value_eur else 0.0
    return Charts(
        value=_value_chart(series),
        weights=_bar_chart(weight_rows, cash=("Cash", cash_weight)),
        sectors=_bar_chart([(name, weight, "") for name, weight in risk.sector_weights]),
        countries=country_bars(risk.country_weights),
        error=None,
    )


def _empty(message: str) -> Charts:
    blank = Markup("")
    return Charts(value=blank, weights=blank, sectors=blank, countries=blank, error=message)


def _value_chart(series: Sequence[tuple[date, float]]) -> Markup:
    """Straight segments on an axis fitted to the values, with labels and hover points.

    A zero baseline flattened a 25 percent fall into a nearly level line. The
    axis now spans a rounded range around the values, and its labels say where
    it starts, so the scale stays readable.

    The drawing fills the box at every width, so the lines meet the labels
    beside them. A non-scaling stroke keeps the line at about 2 px.
    """

    if not series:
        return Markup("")
    high = max(value for _day, value in series)
    low = min(value for _day, value in series)
    floor, mid, ceiling = value_range(low, high)
    width, height = 720.0, 180.0
    top, bottom = 12.0, 164.0
    coords: list[str] = []
    points: list[str] = []
    last = len(series) - 1
    for index, (day, value) in enumerate(series):
        x = 8.0 if last == 0 else 8.0 + index / last * (width - 16.0)
        span = ceiling - floor
        y = bottom if span <= 0 else bottom - ((value - floor) / span) * (bottom - top)
        coords.append(f"{x:.1f},{y:.1f}")
        tip = escape(f"{day.isoformat()} · {money(value)}")
        points.append(
            f'<circle class="chart-point" cx="{x:.1f}" cy="{y:.1f}" r="8" '
            f'fill="transparent" stroke="none" data-tip="{tip}"></circle>'
        )
    grid = [(top, ceiling), ((top + bottom) / 2, mid), (bottom, floor)]
    lines = "".join(
        f'<line x1="8" y1="{y:.1f}" x2="{width - 8:.0f}" y2="{y:.1f}" '
        f'stroke="var(--line)" stroke-width="1" vector-effect="non-scaling-stroke"/>'
        for y, _tick in grid
    )
    labels = "".join(f"<span>{escape(_axis(tick))}</span>" for _y, tick in grid)
    start = escape(series[0][0].isoformat())
    end = escape(series[-1][0].isoformat())
    label = escape(money(series[-1][1]))
    return Markup(
        f'<figure class="value-chart">'
        f'<div class="y-axis" aria-hidden="true">{labels}</div>'
        f'<div class="value-plot">'
        f'<svg class="chart" viewBox="0 0 {width:.0f} {height:.0f}" '
        f'preserveAspectRatio="none" role="img" '
        f'aria-label="Portfolio value {label}, axis from {escape(_axis(floor))}">'
        f"{lines}"
        f'<polyline class="value-line" fill="none" stroke="var(--accent)" '
        f'stroke-width="2" vector-effect="non-scaling-stroke" '
        f'points="{" ".join(coords)}"/>'
        f"{''.join(points)}"
        f"</svg>"
        f'<p class="chart-tip" hidden></p>'
        f'<div class="x-axis"><span>{start}</span><span>{end}</span></div>'
        f"</div></figure>"
    )


def country_bars(countries: Sequence[tuple[str, float]]) -> Markup:
    return _bar_chart([(name, weight, "") for name, weight in countries])


def _short(name: str, limit: int = 32) -> str:
    return name if len(name) <= limit else name[: limit - 1].rstrip() + "…"


def _bar_chart(
    rows: Sequence[tuple[str, float, str]],
    *,
    cash: tuple[str, float] | None = None,
) -> Markup:
    """Bars sorted by weight. Each row is a label, a weight, and a hover title.

    A label that is already markup can hold a link. An image role would hide the
    names and links from a screen reader, so the bars are a group.
    """

    ordered = sorted(rows, key=lambda item: item[1], reverse=True)
    parts = ['<div class="bars" role="group" aria-label="Bar chart">']
    parts.extend(_bar(label, weight, "accent", title) for label, weight, title in ordered)
    if cash is not None:
        parts.append('<p class="bar-split">Cash, separate from holdings</p>')
        parts.append(_bar(cash[0], cash[1], "muted"))
    parts.append("</div>")
    return Markup("".join(parts))


def _bar(name: str, weight: float, tone: str, title: str = "") -> str:
    width = max(0.0, min(weight, 1.0)) * 100
    hover = f' title="{escape(title)}"' if title else ""
    return (
        f'<div class="bar-row"{hover}>'
        f'<span class="bar-name">{markup_escape(name)}</span>'
        f'<span class="bar-track"><span class="bar-fill {tone}" style="width:{width:.1f}%"></span>'
        f"</span>"
        f'<span class="bar-pct">{weight * 100:.1f}%</span>'
        f"</div>"
    )


def _ticks(high: float) -> tuple[float, float, float]:
    """Return 0, a midpoint, and a tidy ceiling at or above ``high``.

    25,462 becomes 0 / 15,000 / 30,000. The ceiling stays a round number so the
    zero baseline does not crowd the line against the top of the plot.
    """

    raw = high * 1.05 if high > 0 else 1.0
    magnitude = 10 ** math.floor(math.log10(raw))
    for multiplier in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        ceiling = multiplier * magnitude
        if ceiling >= raw:
            return 0.0, ceiling / 2, ceiling
    return 0.0, raw, raw * 2


def value_range(low: float, high: float) -> tuple[float, float, float]:
    """A rounded floor and ceiling around the values, and their midpoint.

    The step is a tidy number, so 41,200 to 58,700 becomes 40,000 to 60,000.
    A flat series gets a band of 10 percent around its value.
    """

    if high <= 0:
        _zero, mid, ceiling = _ticks(high)
        return 0.0, mid, ceiling
    spread = high - low if high > low else high * 0.1
    raw_step = spread / 4
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw_step)
    floor = max(0.0, math.floor((low - spread * 0.05) / step) * step)
    ceiling = math.ceil((high + spread * 0.05) / step) * step
    if ceiling <= floor:
        ceiling = floor + step
    return floor, (floor + ceiling) / 2, ceiling


def _axis(value: float) -> str:
    return f"{value:,.0f} EUR"
