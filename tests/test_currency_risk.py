"""Currency risk: the shares, the effect of a fall, and what is not known."""

from datetime import date, timedelta

import pytest

from investment_signals.plugins.investing.currency_risk import currency_risk, year_change
from investment_signals.plugins.investing.models import FxBar, Holding, HoldingSnapshot

DAY = date(2026, 6, 30)


def _pair(
    ticker: str, value: float, currency: str, instrument: str = "stock"
) -> tuple[Holding, HoldingSnapshot]:
    holding = Holding(
        ticker=ticker,
        name=ticker,
        shares=1,
        currency=currency,
        cost_basis_eur=1,
        account="arvo-osuustili",
        instrument=instrument,
    )
    snapshot = HoldingSnapshot(
        ticker=ticker,
        name=ticker,
        shares=1,
        currency=currency,
        price=value,
        fx_to_eur=1,
        market_value_eur=value,
        cost_basis_eur=1,
        unrealized_pnl_eur=0,
        unrealized_return=None,
        weight=0,
        sector="",
    )
    return holding, snapshot


def test_shares_and_the_fall_match_a_hand_calculation() -> None:
    pairs = [
        _pair("A.EX", 300, "USD"),
        _pair("B.EX", 100, "USD"),
        _pair("C.EX", 100, "SEK"),
        _pair("D.EX", 200, "EUR"),
        _pair("E.EX", 100, "EUR", "etf"),
        _pair("F.EX", 100, "USD", "etf"),
    ]
    found = currency_risk([s for _, s in pairs], [h for h, _ in pairs], 100, {})
    assert [row.currency for row in found.rows] == ["USD", "SEK"]
    dollar = found.rows[0]
    assert (dollar.value_eur, dollar.share) == (500, pytest.approx(0.5))
    assert (dollar.effect_eur, dollar.effect) == (pytest.approx(-50), pytest.approx(-0.05))
    assert dollar.rate_change is None
    assert found.share == pytest.approx(0.6)
    assert found.effect_eur == pytest.approx(-60)
    assert found.effect == pytest.approx(-0.06)
    # Only the fund priced in euros. The one in dollars is in the dollar row.
    assert found.euro_funds == pytest.approx(0.1)


def test_a_portfolio_in_euros_has_no_rows() -> None:
    holding, snapshot = _pair("D.EX", 200, "EUR")
    assert currency_risk([snapshot], [holding], 0, {}).rows == ()
    assert currency_risk([], [], 0, {}).rows == ()


def test_the_rate_change_needs_twelve_months() -> None:
    old, new = FxBar(DAY - timedelta(days=365), 0.8), FxBar(DAY, 0.9)
    assert year_change([old, new]) == pytest.approx(0.125)
    assert year_change([FxBar(DAY - timedelta(days=364), 0.8), new]) is None
    assert year_change([]) is None
