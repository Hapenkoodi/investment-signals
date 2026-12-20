"""Known-value tests for per-stock financial and risk indicators."""

import math
import statistics
from datetime import date
from pathlib import Path

from investment_signals.plugins.investing.indicators import (
    StatementFacts,
    align_closes,
    annualized_volatility,
    beta,
    daily_returns,
    financial_indicators,
    historical_var,
    max_drawdown,
    risk_indicators,
)
from investment_signals.plugins.investing.market import (
    FixtureMarket,
    statement_from_info,
)
from investment_signals.plugins.investing.risk import _drawdown, _volatility

ROOT = Path(__file__).resolve().parents[1]


def test_volatility_matches_the_portfolio_formula_and_sample_stdev() -> None:
    closes = [100.0, 110.0, 90.0, 99.0]
    returns = daily_returns(closes)
    expected_returns = [0.1, 90.0 / 110.0 - 1.0, 99.0 / 90.0 - 1.0]
    pairs = zip(returns, expected_returns, strict=True)
    assert all(math.isclose(left, right) for left, right in pairs)
    expected = statistics.stdev(returns) * math.sqrt(252)
    assert math.isclose(annualized_volatility(closes) or 0.0, expected)
    assert annualized_volatility(closes) == _volatility(closes)
    assert annualized_volatility([100.0, 110.0]) is None


def test_max_drawdown_is_the_peak_to_trough_fraction() -> None:
    closes = [100.0, 110.0, 90.0, 99.0]
    assert max_drawdown(closes) == 90.0 / 110.0 - 1.0
    assert math.isclose(max_drawdown(closes) or 0.0, -2.0 / 11.0)
    assert max_drawdown(closes) == _drawdown(closes)
    assert max_drawdown([100.0]) is None


def test_historical_var_uses_the_nearest_rank_quantile() -> None:
    # 40 returns: the two worst are -10% and -5%, then 38 days of +1%.
    # ceil(0.05 * 40) = 2, so the 95% VaR is the second-worst loss, 5%.
    closes = [100.0, 90.0, 85.5]
    price = 85.5
    for _ in range(38):
        price *= 1.01
        closes.append(price)
    returns = daily_returns(closes)
    ordered = sorted(returns)
    assert len(returns) == 40
    assert math.isclose(ordered[0], -0.10)
    assert math.isclose(ordered[1], -0.05)
    assert historical_var(closes) == -ordered[1]
    assert math.isclose(historical_var(closes) or 0.0, 0.05)
    assert historical_var(closes[:20]) is None


def test_beta_is_two_when_the_asset_moves_twice_the_benchmark() -> None:
    benchmark = [1.0, 1.5, 3.0, 7.5]
    asset = [1.0, 2.0, 6.0, 24.0]
    assert daily_returns(asset) == [1.0, 2.0, 3.0]
    assert daily_returns(benchmark) == [0.5, 1.0, 1.5]
    assert beta(asset, benchmark) == 2.0
    assert beta(asset, [1.0, 1.0, 1.0, 1.0]) is None
    assert beta(asset, benchmark[:-1]) is None


def test_financial_indicators_copy_reported_values_and_leave_gaps() -> None:
    facts = StatementFacts(
        trailing_pe=17.4,
        ev_to_ebitda=None,
        profit_margin=0.062,
        revenue_growth=None,
        debt_to_equity=0.35,
        source="Demo data (fictional)",
        as_of=date(2026, 12, 11),
    )
    rows = {item.label: item for item in financial_indicators(facts)}
    assert rows["P/E"].value == 17.4
    assert rows["EV/EBITDA"].value is None
    assert rows["Profit margin"].value == 0.062
    assert rows["Revenue growth"].value is None
    assert rows["Debt to equity"].value == 0.35
    assert rows["P/E"].source == "Demo data (fictional)"
    assert rows["P/E"].as_of == date(2026, 12, 11)
    assert rows["EV/EBITDA"].as_of == date(2026, 12, 11)


def test_risk_indicators_leave_beta_blank_without_a_benchmark() -> None:
    closes = [
        (date(2026, 1, day), price) for day, price in enumerate([100.0, 110.0, 90.0], start=1)
    ]
    rows = {item.label: item for item in risk_indicators(closes, None, benchmark_source="No book.")}
    assert rows["Volatility"].source == "Price history"
    assert "252" in rows["Volatility"].detail
    assert rows["Max drawdown"].source == "Price history"
    assert rows["1-day 95% VaR"].source == "Price history"
    assert rows["Volatility"].value is not None
    assert rows["Max drawdown"].value == 90.0 / 110.0 - 1.0
    assert rows["1-day 95% VaR"].value is None
    assert rows["Beta"].value is None
    assert rows["Beta"].source == "No book."
    assert rows["Volatility"].as_of == date(2026, 1, 3)


def test_align_closes_keeps_only_shared_dates() -> None:
    asset = [(date(2026, 1, 1), 10.0), (date(2026, 1, 2), 11.0), (date(2026, 1, 4), 12.0)]
    bench = [(date(2026, 1, 2), 5.0), (date(2026, 1, 3), 6.0), (date(2026, 1, 4), 7.0)]
    left, right = align_closes(asset, bench)
    assert left == [11.0, 12.0]
    assert right == [5.0, 7.0]


def test_yfinance_statement_scales_debt_and_keeps_missing_fields_blank() -> None:
    facts = statement_from_info(
        {
            "trailingPE": 10.0,
            "profitMargins": 0.2,
            "debtToEquity": 47.5,
        },
        source="yfinance",
        as_of=date(2026, 12, 16),
    )
    assert facts.trailing_pe == 10.0
    assert facts.profit_margin == 0.2
    assert facts.ev_to_ebitda is None
    assert facts.revenue_growth is None
    assert facts.debt_to_equity == 0.475
    assert facts.source == "yfinance"
    assert facts.as_of == date(2026, 12, 16)
    low = statement_from_info({"debtToEquity": 1.2}, source="yfinance", as_of=None)
    assert low.debt_to_equity == 1.2
    assert statement_from_info({}, source="yfinance", as_of=None).trailing_pe is None


def test_fixture_statement_reads_pohjola_and_leaves_an_etf_blank() -> None:
    market = FixtureMarket(ROOT / "examples" / "market")
    pohjola = market.statement("ptel.ex", retrieved=date(2026, 12, 16))
    assert pohjola.trailing_pe == 17.4
    assert pohjola.ev_to_ebitda == 8.4
    assert pohjola.profit_margin == 0.062
    assert pohjola.revenue_growth == 0.041
    assert pohjola.debt_to_equity == 0.35
    assert pohjola.as_of == date(2026, 12, 11)
    assert pohjola.source == "Demo data (fictional)"
    aurora = market.statement("AURA.EX", retrieved=date(2026, 12, 16))
    assert aurora.trailing_pe == 12.1
    assert aurora.ev_to_ebitda is None
    etf = market.statement("NORD.ETF", retrieved=date(2026, 12, 16))
    assert etf.trailing_pe is None
    assert etf.ev_to_ebitda is None
    assert etf.profit_margin is None
    assert etf.debt_to_equity is None
