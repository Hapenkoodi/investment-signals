"""What the model is told about the small-sales rule."""

from datetime import date
from decimal import Decimal

from fi_tax import calculate_taxes
from fi_tax.models import Transaction
from investment_signals.plugins.investing.tax_view import (
    GAINS_EXEMPT_NOTE,
    LOSSES_BLOCKED_NOTE,
    build_tax_view,
    tax_situation_notes,
)


def _notes(bought_at: str, sold_at: str) -> list[str]:
    rows = [
        Transaction.model_validate(
            {
                "trade_date": day,
                "account": "arvo-osuustili",
                "ticker": "AAA",
                "action": action,
                "quantity": Decimal("1"),
                "unit_price": Decimal(price),
                "currency": "EUR",
                "fee": Decimal("0"),
                "fx_rate_to_eur": Decimal("1"),
            }
        )
        for day, action, price in (
            (date(2026, 1, 5), "buy", bought_at),
            (date(2026, 6, 1), "sell", sold_at),
        )
    ]
    report = calculate_taxes(rows)
    return tax_situation_notes(build_tax_view(as_of=date(2026, 12, 1), holdings=[], report=report))


def test_a_small_loss_comes_with_its_reason() -> None:
    assert _notes("100", "40") == [GAINS_EXEMPT_NOTE, LOSSES_BLOCKED_NOTE]


def test_a_loss_is_not_mentioned_when_there_is_none() -> None:
    assert _notes("40", "100") == [GAINS_EXEMPT_NOTE]


def test_a_loss_with_a_large_cost_is_not_called_blocked() -> None:
    assert LOSSES_BLOCKED_NOTE not in _notes("1500", "400")


def test_the_reasons_have_no_figures() -> None:
    assert not any(letter.isdigit() for letter in GAINS_EXEMPT_NOTE + LOSSES_BLOCKED_NOTE)
