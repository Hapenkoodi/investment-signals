"""Tax figures for the weekly brief.

Every number comes from ``fi_tax`` or from the portfolio mark-to-market.
The model does not see these figures as arithmetic it is allowed to redo.
Limitations that the ledger cannot settle are written out as text.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fi_tax import NOT_TAX_ADVICE, RATES_2026
from fi_tax.engine import small_sales_headroom
from fi_tax.models import TaxReport
from fi_tax.rates import CapitalIncomeRates, money
from investment_signals.plugins.investing.format import eur
from investment_signals.plugins.investing.models import HoldingSnapshot

# Said to the model in full. When the prompt only named the rule, a model made up
# a reason for it. The evaluation uses the same sentences.
GAINS_EXEMPT_NOTE = (
    "The small-disposal exemption applies: the selling prices of the year are small in total, "
    "so gains in the transaction file are not taxed."
)
LOSSES_BLOCKED_NOTE = (
    "Share-sale losses in the file are not deductible. The only reason is that both the "
    "selling prices and the acquisition costs of the year's sales are small in total."
)

# The portfolio file has positions. The transaction file has a ledger.
# They are not the same book, and the statute's 1,000 euro test is wider
# than either file. These sentences are printed with the numbers.
LIMITATIONS = (
    "Small-sales headroom counts only disposals in the transaction file. "
    "The statute covers every asset disposed of in the year, and it excludes "
    "tax-exempt disposals. Disposals missing from the file change the headroom.",
    "Loss-harvest notes use the cost basis on the portfolio file. That file has "
    "no acquisition date, so the 20 percent and 40 percent deemed acquisition "
    "cost is not applied to the hint. Sale rows that come from the transaction "
    "file, and the sale simulator on the Tax page, do compare the two methods, "
    "lot by lot.",
    "The portfolio and the transaction file are not reconciled. Open lots in "
    "the file may not be the positions in this brief.",
    "The foreign tax credit is capped at the Finnish tax on the taxable dividend "
    "in this file. Tax-treaty withholding ceilings and the overall credit limit "
    "are not applied.",
    "Unlisted dividends, gift and inheritance acquisition values, and closing an "
    "equity savings account while securities remain are not calculated.",
    "Fund and ETF profit distributions in this file are taxed in full as capital "
    "income. The 85 percent fraction is only for listed-company dividends. The "
    "instrument field says which rule applies; the ticker is not interpreted.",
    "An ETF or fund on an equity savings account is not a permitted holding. "
    "A sale or distribution on that account is still treated as an internal "
    "event, because the guidance says selling a forbidden holding there has no "
    "immediate tax consequence. Closing the account, or treating the purchase "
    "as a withdrawal, is not calculated.",
)


@dataclass(frozen=True)
class LotChoice:
    """One lot and the cost method that produced the lower taxable gain."""

    sold_on: date
    ticker: str
    acquired_on: date
    proceeds_eur: Decimal
    actual_deduction_eur: Decimal
    deemed_deduction_eur: Decimal
    method: str
    gain_eur: Decimal


@dataclass(frozen=True)
class UnrealizedLine:
    """Mark-to-market result for one position. Same figures as the holdings table."""

    ticker: str
    cost_basis_eur: float
    market_value_eur: float
    unrealized_eur: float


@dataclass(frozen=True)
class HarvestHint:
    """A code-written note about a position that is below its cost basis."""

    ticker: str
    deductible: bool
    message: str


@dataclass(frozen=True)
class TaxView:
    """The tax section of one brief. Amounts from the ledger are decimals."""

    year: int
    has_transactions: bool
    realized_gains_eur: Decimal
    realized_losses_eur: Decimal
    taxable_income_eur: Decimal
    basic_base_eur: Decimal
    tax_on_basic_eur: Decimal
    surtax_base_eur: Decimal
    tax_on_surtax_eur: Decimal
    tax_before_credit_eur: Decimal
    foreign_credit_eur: Decimal
    tax_after_credit_eur: Decimal
    proceeds_eur: Decimal
    headroom_eur: Decimal
    exemption: bool
    losses_nondeductible: bool
    closure_loss_eur: Decimal
    lots: tuple[LotChoice, ...]
    unrealized: tuple[UnrealizedLine, ...]
    hints: tuple[HarvestHint, ...]
    limitations: tuple[str, ...]
    disclaimer: str
    account_warnings: tuple[str, ...] = ()


def _warnings(report: TaxReport | None, extra: list[str] | None) -> list[str]:
    found = list(report.account_warnings) if report is not None else []
    for item in extra or []:
        if item not in found:
            found.append(item)
    return found


def build_tax_view(
    *,
    as_of: date,
    holdings: list[HoldingSnapshot],
    report: TaxReport | None,
    rates: CapitalIncomeRates = RATES_2026,
    extra_warnings: list[str] | None = None,
) -> TaxView:
    """Build the tax section for ``as_of.year``."""

    year_result = None
    if report is not None:
        year_result = next((item for item in report.years if item.year == as_of.year), None)
    gains = year_result.calculated_gains_eur if year_result else Decimal("0.00")
    losses = year_result.calculated_losses_eur if year_result else Decimal("0.00")
    income = year_result.taxable_capital_income_eur if year_result else Decimal("0.00")
    basic_base = min(income, rates.basic_bracket_limit_eur)
    surtax_base = income - basic_base
    proceeds = year_result.disposal_proceeds_eur if year_result else Decimal("0.00")
    acquisition = year_result.disposal_acquisition_eur if year_result else Decimal("0.00")
    lots: list[LotChoice] = []
    if report is not None:
        for sale in report.sales:
            if sale.sold_on.year != as_of.year or sale.inside_equity_savings_account:
                continue
            for slice_ in sale.slices:
                lots.append(
                    LotChoice(
                        sold_on=slice_.sold_on,
                        ticker=slice_.ticker,
                        acquired_on=slice_.acquired_on,
                        proceeds_eur=slice_.proceeds_eur,
                        actual_deduction_eur=slice_.actual_deduction_eur,
                        deemed_deduction_eur=slice_.deemed_deduction_eur,
                        method=slice_.method,
                        gain_eur=slice_.gain_eur,
                    )
                )
    unrealized = tuple(
        UnrealizedLine(
            ticker=snapshot.ticker,
            cost_basis_eur=snapshot.cost_basis_eur,
            market_value_eur=snapshot.market_value_eur,
            unrealized_eur=snapshot.unrealized_pnl_eur,
        )
        for snapshot in holdings
    )
    hints = tuple(
        hint
        for snapshot in holdings
        if (
            hint := _harvest_hint(
                snapshot,
                proceeds_eur=proceeds,
                acquisition_eur=acquisition,
                rates=rates,
            )
        )
        is not None
    )
    return TaxView(
        year=as_of.year,
        has_transactions=report is not None,
        realized_gains_eur=gains,
        realized_losses_eur=losses,
        taxable_income_eur=income,
        basic_base_eur=basic_base,
        tax_on_basic_eur=money(basic_base * rates.basic_rate),
        surtax_base_eur=surtax_base,
        tax_on_surtax_eur=money(surtax_base * rates.surtax_rate),
        tax_before_credit_eur=(
            year_result.tax_before_credit_eur if year_result else Decimal("0.00")
        ),
        foreign_credit_eur=year_result.foreign_tax_credit_eur if year_result else Decimal("0.00"),
        tax_after_credit_eur=year_result.tax_after_credit_eur if year_result else Decimal("0.00"),
        proceeds_eur=proceeds,
        headroom_eur=small_sales_headroom(proceeds, rates),
        exemption=bool(year_result and year_result.small_disposal_exemption),
        losses_nondeductible=bool(year_result and year_result.losses_nondeductible),
        closure_loss_eur=year_result.closure_loss_eur if year_result else Decimal("0.00"),
        lots=tuple(lots),
        unrealized=unrealized,
        hints=hints,
        limitations=LIMITATIONS,
        disclaimer=NOT_TAX_ADVICE,
        account_warnings=tuple(_warnings(report, extra_warnings)),
    )


def tax_situation_notes(view: TaxView) -> list[str]:
    """Describe the tax section without digits, for the model prompt."""

    notes: list[str] = []
    if not view.has_transactions:
        notes.append("No transaction file was supplied.")
    elif view.exemption:
        notes.append(GAINS_EXEMPT_NOTE)
    else:
        notes.append("The small-disposal exemption does not apply to the transaction file.")
    if view.losses_nondeductible and view.realized_losses_eur > 0:
        notes.append(LOSSES_BLOCKED_NOTE)
    if view.closure_loss_eur > 0:
        notes.append("An equity savings account was closed at a loss.")
    if view.hints:
        notes.append(
            "At least one position is below its cost. "
            "The tax section discusses a hypothetical sale."
        )
    if not notes:
        notes.append("The tax section is the measurement.")
    return notes


def _harvest_hint(
    snapshot: HoldingSnapshot,
    *,
    proceeds_eur: Decimal,
    acquisition_eur: Decimal,
    rates: CapitalIncomeRates,
) -> HarvestHint | None:
    if snapshot.unrealized_pnl_eur >= -0.005:
        return None
    sale_proceeds = proceeds_eur + _cents(snapshot.market_value_eur)
    sale_cost = acquisition_eur + _cents(snapshot.cost_basis_eur)
    limit = rates.small_disposal_limit_eur
    blocked = sale_proceeds <= limit and sale_cost <= limit
    loss_text = eur(snapshot.unrealized_pnl_eur)
    if blocked:
        message = (
            f"{snapshot.ticker} is {loss_text} versus the cost basis on the portfolio file. "
            "A sale at the latest price would not be deductible: the year's selling prices "
            f"would be {eur(float(sale_proceeds))} and the acquisition cost of what was sold "
            f"would be {eur(float(sale_cost))}, and both stay within "
            f"{eur(float(limit))}. "
            "Deemed acquisition cost is not applied: the portfolio file has no acquisition date. "
            "This is not a recommendation to sell."
        )
    else:
        extra = ""
        if proceeds_eur <= limit < sale_proceeds:
            extra = (
                " That sale would also push the year's selling prices through "
                f"{eur(float(limit))}, so the small-sales exemption would end."
            )
        message = (
            f"{snapshot.ticker} is {loss_text} versus the cost basis on the portfolio file. "
            "A sale at the latest price would realize that loss on the actual-cost method. "
            "The paired small-sales block would not remove it, because selling prices and "
            f"acquisition costs would not both stay within {eur(float(limit))}."
            f"{extra} "
            "Deemed acquisition cost is not applied: the portfolio file has no acquisition date. "
            "This is not a recommendation to sell."
        )
    return HarvestHint(ticker=snapshot.ticker, deductible=not blocked, message=message)


def _cents(value: float) -> Decimal:
    return money(Decimal(f"{value:.2f}"))
