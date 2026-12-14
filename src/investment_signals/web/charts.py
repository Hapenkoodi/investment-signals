"""SVG charts from the fixture prices. The model is not involved."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from html import escape

from markupsafe import Markup

from investment_signals.plugins.investing.market import FixtureMarket, MarketDataError
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.risk import RiskError, compute_risk, euro_value_series
from investment_signals.web.format import fi_eur
from investment_signals.web.paths import WebPaths

_PINE = "#1e4a38"
_INK = "#1b1914"
_LINE = "#ddd4c4"
_COLORS = ("#1e4a38", "#8a3b2f", "#a15c16", "#3d5a80", "#6b5b4f", "#2f6f4e", "#7a4e2d")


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
    market = FixtureMarket(paths.market_dir)
    priced: list[Holding] = []
    for holding in portfolio.holdings:
        try:
            market.history(holding.ticker)
        except MarketDataError:
            continue
        priced.append(holding)
    if not priced:
        return _empty("Ei hinnoiteltuja positioita.")
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    try:
        prices = {item.ticker: market.history(item.ticker) for item in priced}
        fx = {item.currency: market.fx(item.currency) for item in priced if item.currency != "EUR"}
        sectors = {item.ticker: market.fundamentals(item.ticker).sector for item in priced}
        series = euro_value_series(covered, prices, fx)
        risk = compute_risk(covered, prices, fx, sectors)
    except (MarketDataError, RiskError) as exc:
        return _empty(str(exc))
    weight_rows = [(item.ticker, item.weight) for item in risk.holdings]
    cash_weight = risk.cash_eur / risk.total_value_eur if risk.total_value_eur else 0.0
    weight_rows.append(("Käteinen", cash_weight))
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
    width, height = 640, 200
    low, high = min(values), max(values)
    span = high - low or 1.0
    coords: list[str] = []
    for index, value in enumerate(values):
        x = 0.0 if len(values) == 1 else index / (len(values) - 1) * (width - 16) + 8
        y = height - 28 - (value - low) / span * (height - 48)
        coords.append(f"{x:.1f},{y:.1f}")
    start = escape(str(series[0][0]))
    end = escape(str(series[-1][0]))
    label = escape(fi_eur(latest))
    return Markup(
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Salkun arvo {label}">'
        f'<line x1="8" y1="{height - 24}" x2="{width - 8}" y2="{height - 24}" stroke="{_LINE}"/>'
        f'<polyline fill="none" stroke="{_PINE}" stroke-width="2.5" points="{" ".join(coords)}"/>'
        f'<text x="8" y="18" fill="{_INK}" font-size="14">{label}</text>'
        f'<text x="8" y="{height - 6}" fill="{_INK}" font-size="12">{start}</text>'
        f'<text x="{width - 8}" y="{height - 6}" text-anchor="end" '
        f'fill="{_INK}" font-size="12">{end}</text>'
        "</svg>"
    )


def _bar_chart(rows: list[tuple[str, float]]) -> Markup:
    if not rows:
        return Markup("")
    width, row_h = 640, 28
    height = 16 + row_h * len(rows)
    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Pylväskaavio">',
    ]
    for index, (name, weight) in enumerate(rows):
        y = 8 + index * row_h
        bar = max(0.0, min(weight, 1.0)) * (width - 220)
        color = _COLORS[index % len(_COLORS)]
        parts.append(
            f'<text x="0" y="{y + 16}" fill="{_INK}" font-size="13">{escape(name)}</text>'
            f'<rect x="150" y="{y + 4}" width="{bar:.1f}" height="16" fill="{color}"/>'
            f'<text x="{width}" y="{y + 16}" fill="{_INK}" font-size="13" text-anchor="end">'
            f"{weight * 100:.1f} %</text>"
        )
    parts.append("</svg>")
    return Markup("".join(parts))
