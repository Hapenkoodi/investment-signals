"""Concentration, volatility, and drawdown.

Every figure in this module is arithmetic on prices. The model is not called.
Volatility is the sample standard deviation of portfolio returns between
common trading days, the days on which every price and FX series has its own
print, annualized with a 252-day year. Days on which one exchange is closed
would otherwise add forward-filled zero moves and understate it. Drawdown is
the worst peak-to-trough move of the reconstructed euro value. The window
return assumes the current share count was held the whole time. It is not a
time-weighted return.
"""

import math
from datetime import date

from investment_signals.plugins.investing.format import eur, pct
from investment_signals.plugins.investing.models import (
    Alert,
    Bar,
    FxBar,
    HoldingSnapshot,
    Portfolio,
    RiskReport,
)

POSITION_WARNING = 0.30
POSITION_WATCH = 0.20
SECTOR_WARNING = 0.50
VOLATILITY_WARNING = 0.30
VOLATILITY_WATCH = 0.20
DRAWDOWN_WARNING = -0.20
DRAWDOWN_WATCH = -0.10
NAME_LOSS_WATCH = -0.15
CASH_HIGH = 0.25
CASH_LOW = 0.02


class RiskError(ValueError):
    """Prices are missing or the histories do not overlap."""


def euro_value_series(
    portfolio: Portfolio,
    prices: dict[str, list[Bar]],
    fx_series: dict[str, list[FxBar]],
    euro_marks: dict[str, float] | None = None,
    mark_as_of: date | None = None,
) -> list[tuple[date, float]]:
    """Euro value of the current holdings plus cash on each day of the overlap."""

    _price_maps, _fx_maps, dates, values = _window(
        portfolio, prices, fx_series, euro_marks=euro_marks, mark_as_of=mark_as_of
    )
    return list(zip(dates, values, strict=True))


def compute_risk(
    portfolio: Portfolio,
    prices: dict[str, list[Bar]],
    fx_series: dict[str, list[FxBar]],
    sectors: dict[str, str],
    euro_marks: dict[str, float] | None = None,
    mark_as_of: date | None = None,
    missing: list[str] | None = None,
    sector_weights: list[tuple[str, float]] | None = None,
    country_weights: list[tuple[str, float]] | None = None,
) -> RiskReport:
    """Mark the portfolio to the aligned price window and score the rules.

    ``missing`` names holdings the caller left out because the adapter had no
    data for them. They become a warning, because every total and weight in
    the report is then too small or too large.
    """

    price_maps, fx_maps, dates, values = _window(
        portfolio, prices, fx_series, euro_marks=euro_marks, mark_as_of=mark_as_of
    )
    as_of = dates[-1]
    snapshots = _snapshots(
        portfolio,
        price_maps,
        fx_maps,
        sectors,
        as_of,
        values[-1],
        euro_marks or {},
    )
    window_return = 0.0 if values[0] == 0 else values[-1] / values[0] - 1.0
    # Manual euro marks are constant, so only the market series set the calendar.
    series = [*price_maps.values(), *fx_maps.values()]
    common = (
        set.intersection(*({day for day, _ in points} for points in series)) if series else set()
    )
    volatility = _volatility(
        [value for day, value in zip(dates, values, strict=True) if day in common]
    )
    drawdown = _drawdown(values)
    weights = [snapshot.weight for snapshot in snapshots]
    cash_weight = portfolio.cash_eur / values[-1] if values[-1] else 0.0
    hhi = sum(weight * weight for weight in weights) + cash_weight * cash_weight
    largest = max(snapshots, key=lambda snapshot: snapshot.weight)
    sectors_ranked = (
        sorted(sector_weights, key=lambda item: (-item[1], item[0]))
        if sector_weights is not None
        else _sector_weights(snapshots)
    )
    alerts = _alerts(
        snapshots=snapshots,
        largest=largest,
        sector_weights=sectors_ranked,
        volatility=volatility,
        drawdown=drawdown,
        cash_weight=cash_weight,
        missing=missing or [],
    )
    return RiskReport(
        as_of=as_of,
        window_start=dates[0],
        holdings=snapshots,
        cash_eur=portfolio.cash_eur,
        total_value_eur=values[-1],
        holdings_value_eur=values[-1] - portfolio.cash_eur,
        window_return=window_return,
        volatility_annual=volatility,
        max_drawdown=drawdown,
        hhi=hhi,
        largest_weight=largest.weight,
        largest_ticker=largest.ticker,
        sector_weights=sectors_ranked,
        alerts=alerts,
        country_weights=list(country_weights or []),
    )


def situation_notes(report: RiskReport) -> list[str]:
    """Describe the report without digits, for the model prompt."""

    codes = {alert.code for alert in report.alerts}
    notes: list[str] = []
    if "missing_data" in codes:
        notes.append("Some holdings had no market data and are left out of every figure.")
    if "position_weight" in codes:
        notes.append("One holding is large relative to the rest of the portfolio.")
    if "sector_weight" in codes:
        notes.append("One sector dominates the invested capital.")
    if report.window_return < 0:
        notes.append("The price return over the window is negative.")
    elif report.window_return > 0:
        notes.append("The price return over the window is positive.")
    if report.max_drawdown < 0:
        notes.append("The value path fell from a peak inside the window.")
    if report.volatility_annual is None:
        notes.append("There are not enough daily moves to estimate volatility.")
    elif "volatility" in codes:
        notes.append("Volatility is above a watch line in the rules.")
    losers = [
        snapshot.name
        for snapshot in report.holdings
        if snapshot.unrealized_return is not None and snapshot.unrealized_return <= NAME_LOSS_WATCH
    ]
    if losers:
        notes.append(
            "At least one holding is far enough below its cost to trip the loss rule: "
            + ", ".join(losers)
            + "."
        )
    cash_weight = report.cash_eur / report.total_value_eur if report.total_value_eur else 0.0
    if cash_weight >= CASH_HIGH:
        notes.append("Cash is a large share of the portfolio.")
    elif cash_weight <= CASH_LOW:
        notes.append("Cash is a small share of the portfolio.")
    if not notes:
        notes.append("No risk rule is above a watch level.")
    return notes


def _window(
    portfolio: Portfolio,
    prices: dict[str, list[Bar]],
    fx_series: dict[str, list[FxBar]],
    euro_marks: dict[str, float] | None = None,
    mark_as_of: date | None = None,
) -> tuple[
    dict[str, list[tuple[date, float]]],
    dict[str, list[tuple[date, float]]],
    list[date],
    list[float],
]:
    marks = euro_marks or {}
    market_holdings = [holding for holding in portfolio.holdings if holding.ticker not in marks]
    price_maps = {
        holding.ticker: _points([(bar.date, bar.close) for bar in prices.get(holding.ticker, [])])
        for holding in market_holdings
    }
    for holding in market_holdings:
        if not price_maps[holding.ticker]:
            raise RiskError(f"no prices for {holding.ticker}")
    fx_maps: dict[str, list[tuple[date, float]]] = {}
    for holding in market_holdings:
        if holding.currency == "EUR" or holding.currency in fx_maps:
            continue
        fx_maps[holding.currency] = _points(
            [(bar.date, bar.eur_per_unit) for bar in fx_series.get(holding.currency, [])]
        )
        if not fx_maps[holding.currency]:
            raise RiskError(f"no euro FX series for {holding.currency}")
    series = [*price_maps.values(), *fx_maps.values()]
    if series:
        dates = _aligned_dates(series)
    elif mark_as_of is not None and marks:
        dates = [mark_as_of]
    else:
        raise RiskError("no prices for the portfolio")
    values = [_value_on(portfolio, price_maps, fx_maps, day, marks) for day in dates]
    return price_maps, fx_maps, dates, values


def _snapshots(
    portfolio: Portfolio,
    price_maps: dict[str, list[tuple[date, float]]],
    fx_maps: dict[str, list[tuple[date, float]]],
    sectors: dict[str, str],
    as_of: date,
    total: float,
    euro_marks: dict[str, float],
) -> list[HoldingSnapshot]:
    snapshots: list[HoldingSnapshot] = []
    for holding in portfolio.holdings:
        if holding.ticker in euro_marks:
            price = euro_marks[holding.ticker]
            fx = 1.0
            market_value = holding.shares * price
        else:
            price = _ffill(price_maps[holding.ticker], as_of)
            fx = 1.0 if holding.currency == "EUR" else _ffill(fx_maps[holding.currency], as_of)
            market_value = holding.shares * price * fx
        pnl = market_value - holding.cost_basis_eur
        unrealized = None if holding.cost_basis_eur == 0 else pnl / holding.cost_basis_eur
        snapshots.append(
            HoldingSnapshot(
                ticker=holding.ticker,
                name=holding.name,
                shares=holding.shares,
                currency=holding.currency,
                price=price,
                fx_to_eur=fx,
                market_value_eur=market_value,
                cost_basis_eur=holding.cost_basis_eur,
                unrealized_pnl_eur=pnl,
                unrealized_return=unrealized,
                weight=market_value / total if total else 0.0,
                sector=sectors.get(holding.ticker, "Unknown"),
            )
        )
    return snapshots


def _alerts(
    *,
    snapshots: list[HoldingSnapshot],
    largest: HoldingSnapshot,
    sector_weights: list[tuple[str, float]],
    volatility: float | None,
    drawdown: float,
    cash_weight: float,
    missing: list[str],
) -> list[Alert]:
    alerts: list[Alert] = []
    if missing:
        alerts.append(
            Alert(
                "missing_data",
                "warning",
                f"No market data for {', '.join(sorted(missing))}. "
                "Those holdings are left out of the totals, weights, and risk figures.",
            )
        )
    if largest.weight >= POSITION_WARNING:
        alerts.append(
            Alert(
                "position_weight",
                "warning",
                f"{largest.ticker} is {pct(largest.weight)} of the portfolio, "
                f"at or above the {pct(POSITION_WARNING)} warning line.",
            )
        )
    elif largest.weight >= POSITION_WATCH:
        alerts.append(
            Alert(
                "position_weight",
                "watch",
                f"{largest.ticker} is {pct(largest.weight)} of the portfolio, "
                f"at or above the {pct(POSITION_WATCH)} watch line.",
            )
        )
    if sector_weights and sector_weights[0][1] >= SECTOR_WARNING:
        name, weight = sector_weights[0]
        alerts.append(
            Alert(
                "sector_weight",
                "warning",
                f"{name} is {pct(weight)} of invested capital, "
                f"at or above the {pct(SECTOR_WARNING)} warning line.",
            )
        )
    if volatility is not None and volatility >= VOLATILITY_WARNING:
        alerts.append(
            Alert(
                "volatility",
                "warning",
                f"Annualized volatility is {pct(volatility)}, "
                f"at or above the {pct(VOLATILITY_WARNING)} warning line.",
            )
        )
    elif volatility is not None and volatility >= VOLATILITY_WATCH:
        alerts.append(
            Alert(
                "volatility",
                "watch",
                f"Annualized volatility is {pct(volatility)}, "
                f"at or above the {pct(VOLATILITY_WATCH)} watch line.",
            )
        )
    if drawdown <= DRAWDOWN_WARNING:
        alerts.append(
            Alert(
                "drawdown",
                "warning",
                f"The window drawdown is {pct(drawdown)}, "
                f"at or below the {pct(DRAWDOWN_WARNING)} warning line.",
            )
        )
    elif drawdown <= DRAWDOWN_WATCH:
        alerts.append(
            Alert(
                "drawdown",
                "watch",
                f"The window drawdown is {pct(drawdown)}, "
                f"at or below the {pct(DRAWDOWN_WATCH)} watch line.",
            )
        )
    for snapshot in snapshots:
        if snapshot.unrealized_return is not None and snapshot.unrealized_return <= NAME_LOSS_WATCH:
            alerts.append(
                Alert(
                    "name_loss",
                    "watch",
                    f"{snapshot.ticker} is {pct(snapshot.unrealized_return)} versus its cost, "
                    f"at or below the {pct(NAME_LOSS_WATCH)} watch line. "
                    f"Unrealized result: {eur(snapshot.unrealized_pnl_eur)}.",
                )
            )
    if cash_weight >= CASH_HIGH:
        alerts.append(
            Alert(
                "cash_weight",
                "info",
                f"Cash is {pct(cash_weight)} of the portfolio, "
                f"at or above the {pct(CASH_HIGH)} info line.",
            )
        )
    elif cash_weight <= CASH_LOW:
        alerts.append(
            Alert(
                "cash_weight",
                "watch",
                f"Cash is {pct(cash_weight)} of the portfolio, "
                f"at or below the {pct(CASH_LOW)} watch line.",
            )
        )
    severity = {"warning": 0, "watch": 1, "info": 2}
    alerts.sort(key=lambda alert: (severity.get(alert.severity, 9), alert.code, alert.message))
    return alerts


def _sector_weights(snapshots: list[HoldingSnapshot]) -> list[tuple[str, float]]:
    equity = sum(snapshot.market_value_eur for snapshot in snapshots)
    if equity <= 0:
        return []
    totals: dict[str, float] = {}
    for snapshot in snapshots:
        totals[snapshot.sector] = totals.get(snapshot.sector, 0.0) + snapshot.market_value_eur
    ranked = [(sector, value / equity) for sector, value in totals.items()]
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked


def _volatility(values: list[float]) -> float | None:
    returns = [
        values[index] / values[index - 1] - 1.0
        for index in range(1, len(values))
        if values[index - 1] != 0
    ]
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((item - mean) ** 2 for item in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(252)


def _drawdown(values: list[float]) -> float:
    peak = values[0]
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst


def _value_on(
    portfolio: Portfolio,
    price_maps: dict[str, list[tuple[date, float]]],
    fx_maps: dict[str, list[tuple[date, float]]],
    day: date,
    euro_marks: dict[str, float] | None = None,
) -> float:
    marks = euro_marks or {}
    total = portfolio.cash_eur
    for holding in portfolio.holdings:
        if holding.ticker in marks:
            total += holding.shares * marks[holding.ticker]
            continue
        price = _ffill(price_maps[holding.ticker], day)
        fx = 1.0 if holding.currency == "EUR" else _ffill(fx_maps[holding.currency], day)
        total += holding.shares * price * fx
    return total


def _aligned_dates(series: list[list[tuple[date, float]]]) -> list[date]:
    if any(not points for points in series):
        raise RiskError("a price or FX series is empty")
    start = max(points[0][0] for points in series)
    end = min(points[-1][0] for points in series)
    if start > end:
        raise RiskError("price and FX histories do not overlap")
    dates = sorted({day for points in series for day, _ in points if start <= day <= end})
    if not dates:
        raise RiskError("price and FX histories do not overlap")
    return dates


def _points(pairs: list[tuple[date, float]]) -> list[tuple[date, float]]:
    mapping: dict[date, float] = {}
    for day, value in pairs:
        if value <= 0:
            raise RiskError(f"non-positive price on {day.isoformat()}")
        mapping[day] = value
    return sorted(mapping.items())


def _ffill(points: list[tuple[date, float]], day: date) -> float:
    value: float | None = None
    for point_day, close in points:
        if point_day > day:
            break
        value = close
    if value is None:
        raise RiskError(f"no observation on or before {day.isoformat()}")
    return value
