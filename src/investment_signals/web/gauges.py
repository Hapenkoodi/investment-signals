"""Gauges: the largest holding, country, and sector beside the limits the owner has set.

A gauge has a scale only because it has a limit, so a figure without a limit has
no gauge. The limit is at the same place on each one. The model is not involved.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from markupsafe import Markup

from investment_signals.plugins.investing.alerts import AlertError, load_portfolio_limits
from investment_signals.plugins.investing.lookthrough import portfolio_exposure
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.plugins.investing.risk_shares import NO_SECTOR
from investment_signals.web.paths import WebPaths, alerts_path
from investment_signals.web.snapshot import marked_holdings, open_market

# The end of the scale, as a multiple of the limit.
_END = 1.6
_RADIUS = 100.0


@dataclass(frozen=True)
class Gauge:
    title: str
    name: str
    now: str
    limit: str
    status: str
    tone: str  # "within", "over", or "unsure"
    dial: Markup


@dataclass(frozen=True)
class Gauges:
    items: tuple[Gauge, ...] = ()
    unpriced: tuple[str, ...] = ()
    problem: str = ""


def load_gauges(paths: WebPaths) -> Gauges:
    """Empty when no limit is set. Then no price is read."""

    try:
        limits = load_portfolio_limits(alerts_path(paths))
    except AlertError:
        # The Alerts page tells about a file that cannot be read.
        return Gauges()
    if not limits.any:
        return Gauges()
    market = open_market(paths)
    try:
        portfolio, report, unpriced = marked_holdings(paths, market)
    except (PortfolioError, MarketDataError, RiskError):
        return Gauges(problem="The shares cannot be calculated.")
    if report is None or not report.holdings:
        return Gauges(problem="No holding has a price.")
    holdings: dict[str, float] = {}
    names: dict[str, str] = {}
    # A ticker on two accounts is one holding here.
    for item in report.holdings:
        holdings[item.ticker] = holdings.get(item.ticker, 0.0) + item.weight
        names[item.ticker] = item.name or item.ticker
    exposure = portfolio_exposure(
        report.holdings,
        list(portfolio.holdings),
        {item.ticker: item.sector for item in report.holdings},
        market,
    )
    rows = (
        (
            "Largest holding",
            [(names[key], share) for key, share in holdings.items()],
            limits.holding,
        ),
        ("Largest country", exposure.countries, limits.country),
        ("Largest sector", exposure.sectors, limits.sector),
    )
    return Gauges(
        tuple(
            gauge(title, shares, float(limit), missing_price=bool(unpriced))
            for title, shares, limit in rows
            if limit is not None
        ),
        tuple(unpriced),
    )


def gauge(
    title: str,
    shares: Sequence[tuple[str, float]],
    limit: float,
    *,
    missing_price: bool = False,
) -> Gauge:
    """``shares`` are fractions and ``limit`` is in percent."""

    known = [(name, share * 100) for name, share in shares if name not in NO_SECTOR]
    unknown = sum(share * 100 for name, share in shares if name in NO_SECTOR)
    if not known:
        return Gauge(
            title,
            "Not known",
            "—",
            _percent(limit),
            "Not known",
            "unsure",
            _dial(0, limit, "unsure"),
        )
    name, now = max(known, key=lambda row: row[1])
    if missing_price:
        # Without one holding, every other share looks too large.
        status, tone = "Not certain, a price is missing", "unsure"
    elif now >= limit:
        status, tone = "Over your limit", "over"
    elif now + unknown >= limit:
        status, tone = f"Not certain, {unknown:.1f}% is not known", "unsure"
    else:
        status, tone = "Within your limit", "within"
    return Gauge(title, name, f"{now:.1f}%", _percent(limit), status, tone, _dial(now, limit, tone))


def _percent(value: float) -> str:
    return f"{value:g}%"


def _dial(now: float, limit: float, tone: str) -> Markup:
    share = min(1.0, now / (limit * _END))
    at = 1 / _END
    (x1, y1), (x2, y2), (lx, ly) = _place(at, 86), _place(at, 114), _place(at, 124)
    label = f"{now:.1f}% of a limit of {_percent(limit)}" if now else "Not known"
    filled = f'<path class="dial-fill {tone}" d="{_arc(share)}"/>' if share > 0 else ""
    return Markup(
        f'<svg class="chart dial" viewBox="0 0 260 142" role="img" aria-label="{escape(label)}">'
        f'<path class="dial-track" d="{_arc(1.0)}"/>{filled}'
        f'<path class="dial-limit" d="M{x1:.1f},{y1:.1f}L{x2:.1f},{y2:.1f}"/>'
        f'<text class="muted" x="{lx:.1f}" y="{ly:.1f}" font-size="13">'
        f"limit {_percent(limit)}</text>"
        "</svg>"
    )


def _arc(share: float) -> str:
    (x1, y1), (x2, y2) = _place(0.0, _RADIUS), _place(share, _RADIUS)
    return f"M{x1:.1f},{y1:.1f}A{_RADIUS:g},{_RADIUS:g} 0 0 1 {x2:.1f},{y2:.1f}"


def _place(share: float, radius: float) -> tuple[float, float]:
    angle = math.pi * (1 - share)
    return 130 + radius * math.cos(angle), 132 - radius * math.sin(angle)
