"""What one more sale would do to a tax year. Nothing is recorded.

The simulator adds a hypothetical sale to a copy of the transactions and runs
``calculate_taxes`` with and without it. It has no tax rules of its own, so the
figures match what the tax page shows if the sale is later made and entered.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fi_tax.engine import calculate_taxes
from fi_tax.errors import TaxInputError
from fi_tax.models import Lot, SaleSlice, TaxReport, Transaction
from fi_tax.rates import RATES_2026, CapitalIncomeRates, money
from fi_tax.year_end import build_year_end, quantity_text


@dataclass(frozen=True)
class SimulatedLot:
    """One FIFO lot of the sale, priced with both deductions.

    ``gain_actual_eur`` and ``gain_deemed_eur`` are what each deduction would
    give. ``gain_eur`` is the one the tax rules use.
    """

    acquired_on: date
    long_holding: bool
    quantity: Decimal
    proceeds_eur: Decimal
    actual_deduction_eur: Decimal
    deemed_deduction_eur: Decimal
    deemed_rate: Decimal
    gain_actual_eur: Decimal
    gain_deemed_eur: Decimal
    method: str
    gain_eur: Decimal


@dataclass(frozen=True)
class YearState:
    """The year's tax position, either without the sale or with it."""

    proceeds_eur: Decimal
    headroom_eur: Decimal
    gains_exempt: bool
    losses_nondeductible: bool
    losses_on_gains_eur: Decimal
    losses_on_other_income_eur: Decimal
    # Losses that a later year can still use. A loss whose last year this is
    # does not count.
    losses_left_eur: Decimal
    taxable_income_eur: Decimal
    tax_eur: Decimal


@dataclass(frozen=True)
class SaleSimulation:
    """One hypothetical sale and the year before and after it."""

    ticker: str
    account: str
    sold_on: date
    quantity: Decimal
    unit_price_eur: Decimal
    fee_eur: Decimal
    proceeds_eur: Decimal
    gain_eur: Decimal
    inside_equity_savings_account: bool
    lots: tuple[SimulatedLot, ...]
    before: YearState
    after: YearState

    @property
    def tax_change_eur(self) -> Decimal:
        return self.after.tax_eur - self.before.tax_eur

    @property
    def left_after_tax_eur(self) -> Decimal:
        """Selling price less the fee and the change in the year's tax."""

        return self.proceeds_eur - self.fee_eur - self.tax_change_eur


def simulate_sale(
    transactions: list[Transaction],
    *,
    account: str,
    ticker: str,
    quantity: Decimal,
    unit_price_eur: Decimal,
    sold_on: date,
    fee_eur: Decimal = Decimal("0"),
    rates: CapitalIncomeRates = RATES_2026,
) -> SaleSimulation:
    """Price one sale from ``account``. The caller's list is not changed."""

    if not all(item.is_finite() for item in (quantity, unit_price_eur, fee_eur)):
        raise TaxInputError("quantity, price, and fee must be numbers")
    if quantity <= 0:
        raise TaxInputError("quantity must be positive")
    if unit_price_eur < 0 or fee_eur < 0:
        raise TaxInputError("price and fee cannot be negative")
    key = (account.strip().casefold(), ticker.strip().upper())
    before = calculate_taxes(transactions, rates)
    held = sum((lot.quantity for lot in before.open_lots.get(key, [])), Decimal("0"))
    if quantity > held:
        raise TaxInputError(
            f"the transactions cover {quantity_text(held)} units of {key[1]} "
            f"in account {account}, not {quantity_text(quantity)}"
        )
    sale = Transaction(
        trade_date=sold_on,
        account=account,
        ticker=key[1],
        action="sell",
        quantity=quantity,
        unit_price=unit_price_eur,
        currency="EUR",
        fee=fee_eur,
        fx_rate_to_eur=Decimal("1"),
    )
    after = calculate_taxes([*transactions, sale], rates)
    # The added row comes last on its day, so it is the day's last sale.
    result = [item for item in after.sales if item.sold_on == sold_on][-1]
    return SaleSimulation(
        ticker=key[1],
        account=account,
        sold_on=sold_on,
        quantity=quantity,
        unit_price_eur=unit_price_eur,
        fee_eur=result.selling_costs_eur,
        proceeds_eur=result.proceeds_eur,
        gain_eur=result.calculated_gain_eur,
        inside_equity_savings_account=result.inside_equity_savings_account,
        lots=tuple(_lot(item, rates) for item in result.slices),
        before=_state(before, sold_on.year, rates),
        after=_state(after, sold_on.year, rates),
    )


def sellable_lots(report: TaxReport) -> dict[tuple[str, str], list[Lot]]:
    """Open lots by ``(account, ticker)``, in ticker order."""

    return dict(sorted(report.open_lots.items(), key=lambda item: (item[0][1], item[0][0])))


def _lot(slice_: SaleSlice, rates: CapitalIncomeRates) -> SimulatedLot:
    return SimulatedLot(
        acquired_on=slice_.acquired_on,
        long_holding=slice_.long_holding,
        quantity=slice_.quantity,
        proceeds_eur=slice_.proceeds_eur,
        actual_deduction_eur=slice_.actual_deduction_eur,
        deemed_deduction_eur=slice_.deemed_deduction_eur,
        deemed_rate=rates.deemed_cost_long if slice_.long_holding else rates.deemed_cost_short,
        gain_actual_eur=money(slice_.proceeds_eur - slice_.actual_deduction_eur),
        gain_deemed_eur=money(slice_.proceeds_eur - slice_.deemed_deduction_eur),
        method=slice_.method,
        gain_eur=slice_.gain_eur,
    )


def _state(report: TaxReport, year: int, rates: CapitalIncomeRates) -> YearState:
    summary = build_year_end(report, year, rates)
    result = next((item for item in report.years if item.year == year), None)
    zero = Decimal("0.00")
    left = sum(
        (
            item.amount_eur
            for item in summary.remaining_losses
            if year < item.origin_year + rates.loss_carryforward_years
        ),
        zero,
    )
    return YearState(
        proceeds_eur=summary.proceeds_eur,
        headroom_eur=summary.headroom_eur,
        gains_exempt=summary.small_disposal_exemption,
        losses_nondeductible=summary.losses_nondeductible,
        losses_on_gains_eur=result.loss_used_on_gains_eur if result else zero,
        losses_on_other_income_eur=result.loss_used_on_other_income_eur if result else zero,
        losses_left_eur=left,
        taxable_income_eur=result.taxable_capital_income_eur if result else zero,
        tax_eur=result.tax_after_credit_eur if result else zero,
    )
