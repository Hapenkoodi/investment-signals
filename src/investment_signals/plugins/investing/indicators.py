"""Per-name financial and risk figures.

Every number in this module is arithmetic or a value the market adapter
already returned. A missing input stays None. The model is not called.
Price trends are in trends.py, and the market gauge is in sentiment.py.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

# Same year length as portfolio volatility in risk.py.
TRADING_DAYS = 252
VAR_CONFIDENCE = 0.95
MIN_VAR_RETURNS = 20

PRICE_SOURCE = "Price history"
VOLATILITY_DETAIL = "Sample standard deviation of daily simple returns, annualized with 252 days."
DRAWDOWN_DETAIL = "Worst peak-to-trough move of the close."
VAR_DETAIL = (
    "Historical 95% 1-day loss. Nearest rank ceil(5% of the return count). "
    "Blank when fewer than 20 returns."
)


@dataclass(frozen=True)
class Indicator:
    """One figure, with the place it came from and the day it refers to."""

    label: str
    value: float | None
    unit: str
    source: str
    as_of: date | None
    detail: str = ""


@dataclass(frozen=True)
class StatementFacts:
    """Reported statement ratios. None means the source did not provide it."""

    trailing_pe: float | None
    ev_to_ebitda: float | None
    profit_margin: float | None
    revenue_growth: float | None
    debt_to_equity: float | None
    source: str
    as_of: date | None


def daily_returns(closes: Sequence[float]) -> list[float]:
    """Simple returns. A zero previous close is skipped, matching portfolio volatility."""

    returns: list[float] = []
    for index in range(1, len(closes)):
        previous = closes[index - 1]
        if previous == 0:
            continue
        returns.append(closes[index] / previous - 1.0)
    return returns


def annualized_volatility(closes: Sequence[float]) -> float | None:
    """Sample standard deviation of daily simple returns, times sqrt(252)."""

    returns = daily_returns(closes)
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((item - mean) ** 2 for item in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(TRADING_DAYS)


def max_drawdown(closes: Sequence[float]) -> float | None:
    """Worst close divided by the running peak, minus one. None without a path."""

    if len(closes) < 2:
        return None
    peak = closes[0]
    worst = 0.0
    for value in closes:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst


def historical_var(
    closes: Sequence[float],
    *,
    confidence: float = VAR_CONFIDENCE,
) -> float | None:
    """One-day historical VaR as a positive fraction of value.

    The loss is the empirical quantile at ``1 - confidence``, using the
    nearest-rank method: sort the daily simple returns and take rank
    ``ceil((1 - confidence) * n)``, counting from 1. The product is rounded
    to 10 decimal places first so binary noise does not bump an integer
    rank. Fewer than 20 returns is not a sample, so the result is None. A
    quantile that is not a loss is reported as 0.
    """

    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    returns = daily_returns(closes)
    if len(returns) < MIN_VAR_RETURNS:
        return None
    ordered = sorted(returns)
    # Round before ceil so 0.05 * 40, which is 2 + a binary ulp, stays rank 2.
    tail = round((1.0 - confidence) * len(ordered), 10)
    rank = math.ceil(tail)
    rank = min(max(rank, 1), len(ordered))
    loss = -ordered[rank - 1]
    return loss if loss > 0 else 0.0


def beta(asset: Sequence[float], benchmark: Sequence[float]) -> float | None:
    """OLS beta of asset simple returns on benchmark simple returns.

    The two close series must already share dates and the same length.
    Covariance and variance use the sample divisor ``n - 1``. None when the
    series differ in length, when there are fewer than two paired returns,
    or when the benchmark does not move.
    """

    if len(asset) != len(benchmark) or len(asset) < 3:
        return None
    asset_returns = daily_returns(asset)
    bench_returns = daily_returns(benchmark)
    if len(asset_returns) < 2 or len(asset_returns) != len(bench_returns):
        return None
    mean_asset = sum(asset_returns) / len(asset_returns)
    mean_bench = sum(bench_returns) / len(bench_returns)
    variance = sum((item - mean_bench) ** 2 for item in bench_returns) / (len(bench_returns) - 1)
    if variance == 0:
        return None
    covariance = sum(
        (left - mean_asset) * (right - mean_bench)
        for left, right in zip(asset_returns, bench_returns, strict=True)
    ) / (len(asset_returns) - 1)
    return covariance / variance


def align_closes(
    asset: Sequence[tuple[date, float]],
    benchmark: Sequence[tuple[date, float]],
) -> tuple[list[float], list[float]]:
    """Keep closes on dates present in both series, in date order."""

    bench = {day: value for day, value in benchmark}
    paired = [(day, value, bench[day]) for day, value in asset if day in bench]
    paired.sort(key=lambda item: item[0])
    return [item[1] for item in paired], [item[2] for item in paired]


def financial_indicators(facts: StatementFacts) -> tuple[Indicator, ...]:
    """Copy reported ratios. A missing field stays blank."""

    rows = (
        ("P/E", facts.trailing_pe, "multiple"),
        ("EV/EBITDA", facts.ev_to_ebitda, "multiple"),
        ("Profit margin", facts.profit_margin, "percent"),
        ("Revenue growth", facts.revenue_growth, "percent"),
        ("Debt to equity", facts.debt_to_equity, "ratio"),
    )
    return tuple(
        Indicator(label=label, value=value, unit=unit, source=facts.source, as_of=facts.as_of)
        for label, value, unit in rows
    )


def risk_indicators(
    closes: Sequence[tuple[date, float]],
    benchmark: Sequence[tuple[date, float]] | None,
    *,
    benchmark_source: str,
    benchmark_detail: str = "",
) -> tuple[Indicator, ...]:
    """Volatility, drawdown, and VaR from this name. Beta only with a benchmark.

    ``benchmark_source`` is the short label shown in the table. ``benchmark_detail``
    is the method sentence, shown beside the table rather than in the column.
    """

    ordered = sorted(closes, key=lambda item: item[0])
    values = [value for _, value in ordered]
    as_of = ordered[-1][0] if ordered else None
    beta_value: float | None = None
    beta_as_of = as_of
    if benchmark:
        asset_aligned, bench_aligned = align_closes(ordered, benchmark)
        beta_value = beta(asset_aligned, bench_aligned)
        common_days = {day for day, _ in benchmark}
        overlap = [day for day, _ in ordered if day in common_days]
        beta_as_of = overlap[-1] if overlap else None
    return (
        Indicator(
            "Volatility",
            annualized_volatility(values),
            "percent",
            PRICE_SOURCE,
            as_of,
            VOLATILITY_DETAIL,
        ),
        Indicator(
            "Max drawdown", max_drawdown(values), "percent", PRICE_SOURCE, as_of, DRAWDOWN_DETAIL
        ),
        Indicator(
            "1-day 95% VaR", historical_var(values), "percent", PRICE_SOURCE, as_of, VAR_DETAIL
        ),
        Indicator("Beta", beta_value, "ratio", benchmark_source, beta_as_of, benchmark_detail),
    )
