"""Tax cases taken from the Finnish Tax Administration's published examples."""

from decimal import Decimal

from evals.cases import (
    vero_deemed_gain,
    vero_short_holding_gain,
    vero_small_sales_blocked_loss,
    vero_small_sales_deductible_loss,
)


def test_deemed_acquisition_cost_matches_the_guide() -> None:
    assert vero_deemed_gain() == Decimal("1500.00")
    assert vero_short_holding_gain() == Decimal("1795.53")


def test_small_sales_loss_rule_matches_the_guide() -> None:
    exempt, blocked, taxable = vero_small_sales_blocked_loss()
    assert exempt is True
    assert blocked is True
    assert taxable == Decimal("0.00")

    exempt_loss, blocked_loss, remaining = vero_small_sales_deductible_loss()
    assert exempt_loss is True
    assert blocked_loss is False
    assert remaining == Decimal("350.00")
