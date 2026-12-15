"""SVG charts from the fixture prices. The model is not involved."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from html import escape

from markupsafe import Markup

from investment_signals.plugins.investing.manual_prices import (
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketDataError, build_market
from investment_signals.plugins.investing.models import Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.risk import RiskError, compute_risk, euro_value_series
from investment_signals.web.format import money
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import dashboard_market


@dataclass(frozen=True)
class Charts:
    """Three figures for the dashboard. Empty markup when prices are missing."""

    value: Markup
    weights: Markup
    sectors: Markup
    error: str | None


def load_charts(paths: WebPaths) -> Charts:
    """Mark the private portfolio to the fixture and draw the three charts."""

    try:
        portfolio = load_portfolio(paths.portfolio_path)
    except PortfolioError as exc:
        return _empty(str(exc))
    market = build_market(dashboard_market(paths), paths.market_dir)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, _skipped = mark_portfolio(
        portfolio, market, book
    )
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
    except (MarketDataError, RiskError) as exc:
        return _empty(str(exc))
    weight_rows = [(item.ticker, item.weight) for item in risk.holdings]
    cash_weight = risk.cash_eur / risk.total_value_eur if risk.total_value_eur else 0.0
    return Charts(
        value=_value_chart(series),
        weights=_bar_chart(weight_rows, cash=("Cash", cash_weight)),
        sectors=_bar_chart(list(risk.sector_weights)),
        error=None,
    )


def _empty(message: str) -> Charts:
    blank = Markup("")
    return Charts(value=blank, weights=blank, sectors=blank, error=message)


def _value_chart(series: Sequence[tuple[date, float]]) -> Markup:
    """Straight segments on a zero baseline, with axis labels and hover points."""

    if not series:
        return Markup("")
    high = max(value for _day, value in series)
    ceiling = high * 1.08 if high else 1.0
    top, bottom = 4.0, 38.0
    coords: list[str] = []
    points: list[str] = []
    last = len(series) - 1
    for index, (day, value) in enumerate(series):
        x = 0.0 if last == 0 else index / last * 100
        y = bottom if ceiling == 0 else bottom - (value / ceiling) * (bottom - top)
        coords.append(f"{x:.2f},{y:.2f}")
        tip = escape(f"{day.isoformat()} · {money(value)}")
        points.append(
            f'<circle class="chart-point" cx="{x:.2f}" cy="{y:.2f}" r="1.2" '
            f'data-tip="{tip}"></circle>'
        )
    mid = ceiling / 2
    grid = [
        (top, _axis(ceiling)),
        ((top + bottom) / 2, _axis(mid)),
        (bottom, "0"),
    ]
    lines = "".join(
        f'<line x1="0" y1="{y:.2f}" x2="100" y2="{y:.2f}" stroke="var(--line)" stroke-width="0.3"/>'
        for y, _label in grid
    )
    labels = "".join(f"<span>{escape(label)}</span>" for _y, label in grid)
    start = escape(series[0][0].isoformat())
    end = escape(series[-1][0].isoformat())
    label = escape(money(series[-1][1]))
    return Markup(
        f'<figure class="value-chart">'
        f'<div class="y-axis" aria-hidden="true">{labels}</div>'
        f'<div class="value-plot">'
        f'<svg class="chart" viewBox="0 0 100 42" preserveAspectRatio="none" role="img" '
        f'aria-label="Portfolio value {label}, axis from 0" style="color: var(--accent)">'
        f"{lines}"
        f'<polyline fill="none" stroke="currentColor" stroke-width="2" '
        f'vector-effect="non-scaling-stroke" points="{" ".join(coords)}"/>'
        f"{''.join(points)}"
        f"</svg>"
        f'<p class="chart-tip" hidden></p>'
        f'<div class="x-axis"><span>{start}</span><span>{end}</span></div>'
        f"</div></figure>"
    )


def _bar_chart(
    rows: list[tuple[str, float]],
    *,
    cash: tuple[str, float] | None = None,
) -> Markup:
    ordered = sorted(rows, key=lambda item: item[1], reverse=True)
    parts = ['<div class="bars" role="img" aria-label="Bar chart">']
    parts.extend(_bar(name, weight, "accent") for name, weight in ordered)
    if cash is not None:
        parts.append('<p class="bar-split">Cash, separate from holdings</p>')
        parts.append(_bar(cash[0], cash[1], "muted"))
    parts.append("</div>")
    return Markup("".join(parts))


def _bar(name: str, weight: float, tone: str) -> str:
    width = max(0.0, min(weight, 1.0)) * 100
    return (
        f'<div class="bar-row">'
        f'<span class="bar-name">{escape(name)}</span>'
        f'<span class="bar-track"><span class="bar-fill {tone}" style="width:{width:.1f}%"></span>'
        f"</span>"
        f'<span class="bar-pct">{weight * 100:.1f}%</span>'
        f"</div>"
    )


def _axis(value: float) -> str:
    return f"{value:,.0f}"
