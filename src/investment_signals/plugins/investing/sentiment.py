"""Our own market-sentiment gauge, on a 0-100 scale.

This is not CNN's Fear & Greed Index. That index has no official API, so it
is not copied. The score is the average of the components that the price
source can supply. A missing component is left out. The gauge describes
recent conditions. It does not predict.

Put/call and the high-yield bond spread are left out: Yahoo Finance, the
live price source, does not publish a reliable series for either.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.models import Bar

# Live symbols. The fixture uses made-up series with the same roles.
LIVE = {
    "vix": "^VIX",
    "index": "^GSPC",
    "equal": "RSP",
    "cap": "SPY",
}
FIXTURE = {
    "vix": "DEMO.VIX",
    "index": "DEMO.SPX",
    "equal": "DEMO.EW",
    "cap": "DEMO.CW",
}

# VIX at or below CALM scores 100. At or above STRESS scores 0.
VIX_CALM = 12.0
VIX_STRESS = 32.0
# S&P 500 versus its 125-session average. -10% scores 0, +10% scores 100.
MOMENTUM_SESSIONS = 125
MOMENTUM_BAND = 0.10
# Equal-weight versus cap-weight, against that ratio's 50-session average.
BREADTH_SESSIONS = 50
BREADTH_BAND = 0.03

NOTE = (
    "Our own calculation, not CNN's Fear & Greed Index. "
    "It describes recent market conditions and does not predict. "
    "Put/call and the high-yield bond spread are left out, because the price "
    "source does not publish a reliable series for them."
)


@dataclass(frozen=True)
class SentimentFactor:
    """One component. A missing input leaves score blank."""

    name: str
    reading: str
    score: int | None
    source: str
    as_of: date | None
    method: str


@dataclass(frozen=True)
class SentimentGauge:
    """The composite and the components it used."""

    score: int | None
    label: str
    factors: tuple[SentimentFactor, ...]
    note: str
    used: int


def market_gauge(market: MarketData) -> SentimentGauge:
    """Score the market from the series this source can read."""

    symbols = FIXTURE if market.source == "fixture" else LIVE
    source = "Demo data (fictional)" if market.source == "fixture" else "Price history"
    factors = (
        _volatility(_closes(market, symbols["vix"]), source),
        _momentum(_closes(market, symbols["index"]), source),
        _breadth(_closes(market, symbols["equal"]), _closes(market, symbols["cap"]), source),
    )
    scored = [factor.score for factor in factors if factor.score is not None]
    if not scored:
        return SentimentGauge(None, "", factors, NOTE, 0)
    score = int(round(sum(scored) / len(scored)))
    return SentimentGauge(score, _label(score), factors, NOTE, len(scored))


def _closes(market: MarketData, ticker: str) -> list[Bar]:
    try:
        return market.history(ticker)
    except MarketDataError:
        return []


def _volatility(bars: list[Bar], source: str) -> SentimentFactor:
    method = (
        f"VIX at or below {VIX_CALM:.0f} scores 100. "
        f"At or above {VIX_STRESS:.0f} scores 0. In between, the score is linear. "
        "A lower VIX counts as greed."
    )
    if not bars:
        return SentimentFactor("Volatility", "", None, source, None, method)
    level = bars[-1].close
    score = _scale(VIX_STRESS - level, VIX_STRESS - VIX_CALM)
    return SentimentFactor(
        "Volatility",
        f"VIX {level:.2f}",
        score,
        source,
        bars[-1].date,
        method,
    )


def _momentum(bars: list[Bar], source: str) -> SentimentFactor:
    method = (
        f"The index close divided by its {MOMENTUM_SESSIONS}-session average, minus 1. "
        f"{MOMENTUM_BAND:.0%} below the average scores 0. "
        f"{MOMENTUM_BAND:.0%} above it scores 100."
    )
    if len(bars) < MOMENTUM_SESSIONS:
        return SentimentFactor("Momentum", "", None, source, None, method)
    window = bars[-MOMENTUM_SESSIONS:]
    average = sum(bar.close for bar in window) / MOMENTUM_SESSIONS
    if average <= 0:
        return SentimentFactor("Momentum", "", None, source, None, method)
    gap = window[-1].close / average - 1.0
    score = _scale(gap + MOMENTUM_BAND, 2 * MOMENTUM_BAND)
    return SentimentFactor(
        "Momentum",
        f"{gap:+.1%} versus the {MOMENTUM_SESSIONS}-session average",
        score,
        source,
        window[-1].date,
        method,
    )


def _breadth(equal: list[Bar], cap: list[Bar], source: str) -> SentimentFactor:
    method = (
        "Breadth proxy: the equal-weight index divided by the cap-weight index, "
        f"compared with that ratio's {BREADTH_SESSIONS}-session average. "
        "This is not an advance/decline count."
    )
    paired = _paired_ratio(equal, cap)
    if len(paired) < BREADTH_SESSIONS:
        return SentimentFactor("Breadth", "", None, source, None, method)
    window = paired[-BREADTH_SESSIONS:]
    average = sum(ratio for _day, ratio in window) / BREADTH_SESSIONS
    if average <= 0:
        return SentimentFactor("Breadth", "", None, source, None, method)
    gap = window[-1][1] / average - 1.0
    score = _scale(gap + BREADTH_BAND, 2 * BREADTH_BAND)
    return SentimentFactor(
        "Breadth",
        f"Equal-weight versus cap-weight {gap:+.1%} versus its average",
        score,
        source,
        window[-1][0],
        method,
    )


def _paired_ratio(equal: list[Bar], cap: list[Bar]) -> list[tuple[date, float]]:
    caps = {bar.date: bar.close for bar in cap if bar.close > 0}
    rows: list[tuple[date, float]] = []
    for bar in equal:
        other = caps.get(bar.date)
        if other is None or bar.close <= 0:
            continue
        rows.append((bar.date, bar.close / other))
    return rows


def _scale(numerator: float, span: float) -> int:
    if span <= 0:
        return 0
    raw = 100.0 * numerator / span
    return int(round(min(100.0, max(0.0, raw))))


def _label(score: int) -> str:
    if score < 45:
        return "Fearful"
    if score <= 55:
        return "Neutral"
    return "Greedy"
