"""Portfolio loading and deterministic risk figures."""

import math
import statistics
from datetime import date
from pathlib import Path

import pytest

from investment_signals.plugins.investing.models import Bar, Holding, Portfolio
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.plugins.investing.risk import compute_risk, situation_notes

ROOT = Path(__file__).resolve().parents[1]


def test_yaml_and_csv_example_portfolios_match() -> None:
    yaml_portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    csv_portfolio = load_portfolio(ROOT / "examples" / "portfolio.csv")
    assert yaml_portfolio.name == "Example Nordic and US Portfolio"
    assert yaml_portfolio.cash_eur == csv_portfolio.cash_eur == 2500
    assert [
        (item.ticker, item.shares, item.cost_basis_eur) for item in yaml_portfolio.holdings
    ] == [(item.ticker, item.shares, item.cost_basis_eur) for item in csv_portfolio.holdings]


def test_drawdown_and_weights_are_hand_checked() -> None:
    portfolio = Portfolio(
        name="Tiny",
        base_currency="EUR",
        cash_eur=0,
        holdings=[
            Holding(
                ticker="AAA",
                name="Alpha",
                shares=1,
                currency="EUR",
                cost_basis_eur=100,
                account="arvo-osuustili",
            )
        ],
    )
    prices = {
        "AAA": [
            Bar(date(2026, 1, 5), 100),
            Bar(date(2026, 1, 6), 110),
            Bar(date(2026, 1, 7), 90),
            Bar(date(2026, 1, 8), 99),
        ]
    }
    report = compute_risk(portfolio, prices, {}, {"AAA": "Technology"})
    assert report.total_value_eur == pytest.approx(99)
    assert report.window_return == pytest.approx(99 / 100 - 1)
    assert report.max_drawdown == pytest.approx(90 / 110 - 1)
    assert report.largest_weight == pytest.approx(1)
    assert report.hhi == pytest.approx(1)
    assert report.largest_ticker == "AAA"
    assert {alert.code for alert in report.alerts} >= {"position_weight", "drawdown"}


def test_a_missing_print_is_forward_filled_inside_the_overlap() -> None:
    portfolio = Portfolio(
        name="Two",
        base_currency="EUR",
        cash_eur=0,
        holdings=[
            Holding(
                ticker="AAA",
                name="Alpha",
                shares=1,
                currency="EUR",
                cost_basis_eur=50,
                account="a",
            ),
            Holding(
                ticker="BBB",
                name="Beta",
                shares=1,
                currency="USD",
                cost_basis_eur=50,
                account="a",
            ),
        ],
    )
    from investment_signals.plugins.investing.models import FxBar

    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]
    report = compute_risk(
        portfolio,
        {
            "AAA": [Bar(day, 100) for day in days],
            # No print on 6 January. The window still includes that day.
            "BBB": [Bar(date(2026, 1, 5), 100), Bar(date(2026, 1, 7), 100)],
        },
        {"USD": [FxBar(day, 1) for day in days]},
        {},
    )
    assert report.as_of == date(2026, 1, 7)
    assert report.total_value_eur == pytest.approx(200)
    assert report.max_drawdown == pytest.approx(0)
    assert report.hhi == pytest.approx(0.5)


def _two_listings() -> Portfolio:
    return Portfolio(
        name="Two listings",
        base_currency="EUR",
        cash_eur=0,
        holdings=[
            Holding(
                ticker="HEL",
                name="Helsinki",
                shares=1,
                currency="EUR",
                cost_basis_eur=100,
                account="a",
            ),
            Holding(
                ticker="NYC",
                name="New York",
                shares=1,
                currency="EUR",
                cost_basis_eur=100,
                account="a",
            ),
        ],
    )


def test_volatility_skips_days_when_one_exchange_is_closed() -> None:
    days = [date(2026, 1, day) for day in (5, 6, 7, 8, 9)]
    # NYC is closed on 7 January. Forward-filling it would add a day on which
    # only HEL moves, and a stale zero move for NYC.
    report = compute_risk(
        _two_listings(),
        {
            "HEL": [
                Bar(day, close) for day, close in zip(days, (100, 104, 96, 103, 99), strict=True)
            ],
            "NYC": [
                Bar(date(2026, 1, 5), 100),
                Bar(date(2026, 1, 6), 98),
                Bar(date(2026, 1, 8), 105),
                Bar(date(2026, 1, 9), 101),
            ],
        },
        {},
        {},
    )
    common = [200, 202, 208, 200]
    returns = [common[index] / common[index - 1] - 1 for index in range(1, len(common))]
    assert report.volatility_annual == pytest.approx(statistics.stdev(returns) * math.sqrt(252))
    # The drawdown still walks every day, with NYC forward-filled on 7 January.
    assert report.max_drawdown == pytest.approx(194 / 202 - 1)


def test_missing_holdings_raise_a_warning() -> None:
    days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]
    portfolio = _two_listings()
    portfolio.holdings = portfolio.holdings[:1]
    report = compute_risk(
        portfolio, {"HEL": [Bar(day, 100) for day in days]}, {}, {}, missing=["NYC"]
    )
    warning = next(alert for alert in report.alerts if alert.code == "missing_data")
    assert warning.severity == "warning"
    assert "NYC" in warning.message
    assert any("no market data" in note for note in situation_notes(report))
