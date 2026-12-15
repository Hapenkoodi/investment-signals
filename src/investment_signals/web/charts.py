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

_COLORS = (
    "var(--chart-1)",
    "var(--chart-2)",
    "var(--chart-3)",
    "var(--chart-4)",
    "var(--chart-5)",
    "var(--chart-6)",
    "var(--chart-7)",
)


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
    weight_rows.append(("Cash", cash_weight))
    return Charts(
        value=_value_chart(series, risk.total_value_eur),
        weights=_bar_chart(weight_rows),
        sectors=_bar_chart(list(risk.sector_weights)),
        error=None,
    )


def _empty(message: str) -> Charts:
    blank = Markup("")
    return Charts(value=blank, weights=blank, sectors=blank, error=message)


def _value_chart(series: Sequence[tuple[date, float]], latest: float) -> Markup:
    values = [value for _day, value in series]
    if not values:
        return Markup("")
    width, height = 720, 220
    low, high = min(values), max(values)
    span = high - low or 1.0
    coords: list[str] = []
    for index, value in enumerate(values):
        x = 8.0 if len(values) == 1 else index / (len(values) - 1) * (width - 16) + 8
        y = height - 32 - (value - low) / span * (height - 56)
        coords.append(f"{x:.1f},{y:.1f}")
    start = escape(str(series[0][0]))
    end = escape(str(series[-1][0]))
    label = escape(money(latest))
    stroke = "var(--gain)" if values[-1] >= values[0] else "var(--loss)"
    baseline = height - 32
    first_x = coords[0].split(",")[0]
    last_x = coords[-1].split(",")[0]
    area = " ".join(coords) + f" {last_x},{baseline} {first_x},{baseline}"
    return Markup(
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Portfolio value {label}">'
        f'<line x1="8" y1="{height - 32}" x2="{width - 8}" y2="{height - 32}" '
        f'stroke="var(--line)"/>'
        f'<polygon points="{area}" fill="{stroke}" fill-opacity="0.16"/>'
        f'<polyline fill="none" stroke="{stroke}" stroke-width="2.5" '
        f'stroke-linejoin="round" stroke-linecap="round" points="{" ".join(coords)}"/>'
        f'<text x="8" y="18" font-size="14">{label}</text>'
        f'<text class="muted" x="8" y="{height - 8}" font-size="12">{start}</text>'
        f'<text class="muted" x="{width - 8}" y="{height - 8}" text-anchor="end" '
        f'font-size="12">{end}</text>'
        "</svg>"
    )


def _bar_chart(rows: list[tuple[str, float]]) -> Markup:
    if not rows:
        return Markup("")
    width, row_h = 640, 32
    height = 8 + row_h * len(rows)
    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Bar chart">',
    ]
    for index, (name, weight) in enumerate(rows):
        y = 4 + index * row_h
        bar = max(0.0, min(weight, 1.0)) * (width - 250)
        color = _COLORS[index % len(_COLORS)]
        parts.append(
            f'<text x="0" y="{y + 16}" font-size="13">{escape(name)}</text>'
            f'<rect x="148" y="{y + 6}" width="{max(bar, 2):.1f}" height="12" rx="6" '
            f'fill="{color}"/>'
            f'<text x="{width}" y="{y + 16}" font-size="13" text-anchor="end">'
            f"{weight * 100:.1f}%</text>"
        )
    parts.append("</svg>")
    return Markup("".join(parts))
