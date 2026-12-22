"""Transaction and result types for the tax library."""

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CostMethod = Literal["actual", "deemed"]
Action = Literal["buy", "sell", "dividend", "osa_withdrawal", "osa_closure"]
Instrument = Literal["stock", "etf", "fund"]


def normalize_instrument(value: object) -> str:
    """Map a blank or Finnish label onto ``stock``, ``etf``, or ``fund``."""

    text = str(value or "").strip().casefold()
    if text in {"", "stock", "osake", "share", "equity"}:
        return "stock"
    if text in {"etf", "indeksiosuus", "indeksiosuusrahasto"}:
        return "etf"
    if text in {"fund", "rahasto", "sijoitusrahasto"}:
        return "fund"
    raise ValueError(f"instrument must be stock, etf, or fund, got {value!r}")


def is_equity_savings_account(account: str) -> bool:
    """True for an equity savings account (osakesäästötili).

    The canonical account name in the CSV is ``osakesaastotili``. The Finnish
    spelling and a few English aliases are accepted so a personal export is
    less brittle.
    """

    token = account.strip().casefold()
    for source, target in (("ä", "a"), ("ö", "o"), ("å", "a"), ("-", ""), (" ", "")):
        token = token.replace(source, target)
    return token in {"osakesaastotili", "osas", "equitysavingsaccount"}


class Transaction(BaseModel):
    """One row of the transactions CSV.

    Money fields are decimals. ``fx_rate_to_eur`` is euros per one unit of
    ``currency``. ``account_value_eur`` and ``net_deposits_eur`` are always
    euros and are used only for ``osa_withdrawal``.

    ``net_deposits_eur`` means payments into the equity savings account minus
    the capital portion of earlier withdrawals. Each withdrawal or closure row
    states that balance itself. The library does not roll it forward.
    """

    model_config = ConfigDict(extra="forbid")

    trade_date: date
    account: str
    ticker: str
    action: Action
    quantity: Decimal = Decimal("0")
    unit_price: Decimal | None = None
    gross_amount: Decimal | None = None
    currency: str
    fee: Decimal = Decimal("0")
    fx_rate_to_eur: Decimal
    withholding_tax: Decimal = Decimal("0")
    account_value_eur: Decimal | None = None
    net_deposits_eur: Decimal | None = None
    notes: str = ""
    listed: bool = True
    instrument: Instrument = "stock"
    source_row: int = Field(default=0, exclude=True)

    @field_validator("instrument", mode="before")
    @classmethod
    def _instrument(cls, value: object) -> str:
        return normalize_instrument(value)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.account.strip() or not self.ticker.strip():
            raise ValueError("account and ticker are required")
        if self.fx_rate_to_eur <= 0:
            raise ValueError("fx_rate_to_eur must be positive")
        if self.fee < 0 or self.withholding_tax < 0:
            raise ValueError("fee and withholding_tax cannot be negative")
        self.currency = self.currency.strip().upper()
        if self.action in {"buy", "sell"}:
            if self.quantity <= 0 or self.unit_price is None or self.unit_price < 0:
                raise ValueError("buy and sell need a positive quantity and a unit price")
        elif self.action == "dividend":
            if self.gross_amount is None or self.gross_amount < 0:
                raise ValueError("a dividend needs gross_amount")
            if self.instrument == "stock" and not self.listed:
                # TODO(v0.2): unlisted dividends. 25 percent is taxable capital
                # income up to an 8 percent yield on the mathematical value,
                # with the EUR 150,000 cap, and the rest is mostly earned income.
                # https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/47901/osinkotulojen-verotus6/
                raise ValueError(
                    "unlisted dividends are not implemented yet (see the TODO in fi_tax.models)"
                )
        elif self.action == "osa_withdrawal":
            if self.gross_amount is None or self.gross_amount <= 0:
                raise ValueError("an equity-savings withdrawal needs a positive gross_amount")
            if self.account_value_eur is None or self.net_deposits_eur is None:
                raise ValueError(
                    "an equity-savings withdrawal needs account_value_eur and net_deposits_eur"
                )
            if self.currency != "EUR" or self.fx_rate_to_eur != 1:
                # TODO(v0.2): foreign-currency cash inside an equity savings account.
                raise ValueError("v0.1 supports equity-savings withdrawals in EUR only")
            if not is_equity_savings_account(self.account):
                raise ValueError("osa_withdrawal requires an equity savings account")
        elif self.action == "osa_closure":
            # A closure while securities remain is rejected rather than guessed.
            # Sell them first and withdraw the cash. See fi_tax.engine._close_account.
            if self.account_value_eur is None or self.net_deposits_eur is None:
                raise ValueError(
                    "an equity-savings closure needs account_value_eur and net_deposits_eur"
                )
            if self.gross_amount is None:
                self.gross_amount = Decimal("0")
            if self.gross_amount < 0:
                raise ValueError("an equity-savings closure cannot withdraw a negative amount")
            if self.currency != "EUR" or self.fx_rate_to_eur != 1:
                raise ValueError("an equity-savings closure is modeled in EUR only")
            if not is_equity_savings_account(self.account):
                raise ValueError("osa_closure requires an equity savings account")
        return self

    def euros(self, amount: Decimal) -> Decimal:
        return amount * self.fx_rate_to_eur


class Lot:
    """A remaining slice of one purchase. Mutable while the ledger runs."""

    def __init__(self, acquired_on: date, quantity: Decimal, cost_eur: Decimal) -> None:
        self.acquired_on = acquired_on
        self.quantity = quantity
        self.cost_eur = cost_eur


class SaleSlice:
    """One FIFO lot consumed by a sale, with the cost method chosen for it."""

    def __init__(
        self,
        *,
        ticker: str,
        account: str,
        acquired_on: date,
        sold_on: date,
        quantity: Decimal,
        proceeds_eur: Decimal,
        acquisition_cost_eur: Decimal,
        selling_costs_eur: Decimal,
        deemed_deduction_eur: Decimal,
        method: CostMethod,
        gain_eur: Decimal,
        long_holding: bool,
    ) -> None:
        self.ticker = ticker
        self.account = account
        self.acquired_on = acquired_on
        self.sold_on = sold_on
        self.quantity = quantity
        self.proceeds_eur = proceeds_eur
        self.acquisition_cost_eur = acquisition_cost_eur
        self.selling_costs_eur = selling_costs_eur
        self.deemed_deduction_eur = deemed_deduction_eur
        self.method = method
        self.gain_eur = gain_eur
        self.long_holding = long_holding

    @property
    def actual_deduction_eur(self) -> Decimal:
        return self.acquisition_cost_eur + self.selling_costs_eur


class SaleResult:
    """A sale, possibly spanning several purchase lots."""

    def __init__(
        self,
        *,
        ticker: str,
        account: str,
        sold_on: date,
        quantity: Decimal,
        proceeds_eur: Decimal,
        acquisition_cost_eur: Decimal,
        selling_costs_eur: Decimal,
        slices: list[SaleSlice],
        inside_equity_savings_account: bool,
    ) -> None:
        self.ticker = ticker
        self.account = account
        self.sold_on = sold_on
        self.quantity = quantity
        self.proceeds_eur = proceeds_eur
        self.acquisition_cost_eur = acquisition_cost_eur
        self.selling_costs_eur = selling_costs_eur
        self.slices = slices
        self.inside_equity_savings_account = inside_equity_savings_account

    @property
    def calculated_gain_eur(self) -> Decimal:
        return sum((slice_.gain_eur for slice_ in self.slices), Decimal("0"))

    @property
    def methods(self) -> str:
        names = list(dict.fromkeys(slice_.method for slice_ in self.slices))
        return "+".join(names)


class DividendResult:
    """A cash dividend. Listed companies are 85 percent taxable outside an OSA."""

    def __init__(
        self,
        *,
        ticker: str,
        account: str,
        paid_on: date,
        gross_eur: Decimal,
        taxable_eur: Decimal,
        withholding_eur: Decimal,
        inside_equity_savings_account: bool,
        credit_eligible: bool,
        instrument: str = "stock",
    ) -> None:
        self.ticker = ticker
        self.account = account
        self.paid_on = paid_on
        self.gross_eur = gross_eur
        self.taxable_eur = taxable_eur
        self.withholding_eur = withholding_eur
        self.inside_equity_savings_account = inside_equity_savings_account
        self.credit_eligible = credit_eligible
        self.instrument = instrument


class WithdrawalResult:
    """Taxable profit share of an equity savings account withdrawal."""

    def __init__(
        self,
        *,
        account: str,
        withdrawn_on: date,
        withdrawal_eur: Decimal,
        fair_value_eur: Decimal,
        taxable_eur: Decimal,
        capital_eur: Decimal,
    ) -> None:
        self.account = account
        self.withdrawn_on = withdrawn_on
        self.withdrawal_eur = withdrawal_eur
        self.fair_value_eur = fair_value_eur
        self.taxable_eur = taxable_eur
        self.capital_eur = capital_eur


class ClosureResult:
    """Deductible loss, if any, when an equity savings account is closed.

    ``deductible_loss_eur`` is net deposits that the final withdrawal does not
    return as capital. The 1,000 euro disposal rules do not apply.
    """

    def __init__(
        self,
        *,
        account: str,
        closed_on: date,
        withdrawal_eur: Decimal,
        fair_value_eur: Decimal,
        taxable_eur: Decimal,
        capital_eur: Decimal,
        deductible_loss_eur: Decimal,
    ) -> None:
        self.account = account
        self.closed_on = closed_on
        self.withdrawal_eur = withdrawal_eur
        self.fair_value_eur = fair_value_eur
        self.taxable_eur = taxable_eur
        self.capital_eur = capital_eur
        self.deductible_loss_eur = deductible_loss_eur


class LossCarry:
    """A deductible loss that can still be used in a later year."""

    def __init__(self, origin_year: int, amount_eur: Decimal) -> None:
        self.origin_year = origin_year
        self.amount_eur = amount_eur


class YearResult:
    """Tax figures for one calendar year after exemption and loss relief."""

    def __init__(
        self,
        *,
        year: int,
        disposal_proceeds_eur: Decimal,
        disposal_acquisition_eur: Decimal,
        calculated_gains_eur: Decimal,
        calculated_losses_eur: Decimal,
        small_disposal_exemption: bool,
        losses_nondeductible: bool,
        taxable_dividends_eur: Decimal,
        taxable_withdrawals_eur: Decimal,
        loss_used_eur: Decimal,
        taxable_capital_income_eur: Decimal,
        tax_before_credit_eur: Decimal,
        foreign_tax_credit_eur: Decimal,
        tax_after_credit_eur: Decimal,
        closure_loss_eur: Decimal,
        remaining_losses: list[LossCarry],
        loss_used_on_gains_eur: Decimal = Decimal("0.00"),
    ) -> None:
        self.year = year
        self.disposal_proceeds_eur = disposal_proceeds_eur
        self.disposal_acquisition_eur = disposal_acquisition_eur
        self.calculated_gains_eur = calculated_gains_eur
        self.calculated_losses_eur = calculated_losses_eur
        self.small_disposal_exemption = small_disposal_exemption
        self.losses_nondeductible = losses_nondeductible
        self.taxable_dividends_eur = taxable_dividends_eur
        self.taxable_withdrawals_eur = taxable_withdrawals_eur
        self.loss_used_eur = loss_used_eur
        self.taxable_capital_income_eur = taxable_capital_income_eur
        self.tax_before_credit_eur = tax_before_credit_eur
        self.foreign_tax_credit_eur = foreign_tax_credit_eur
        self.tax_after_credit_eur = tax_after_credit_eur
        self.closure_loss_eur = closure_loss_eur
        self.remaining_losses = remaining_losses
        self.loss_used_on_gains_eur = loss_used_on_gains_eur

    @property
    def loss_used_on_other_income_eur(self) -> Decimal:
        return self.loss_used_eur - self.loss_used_on_gains_eur


class TaxReport:
    """The full result of one transaction file."""

    def __init__(
        self,
        *,
        sales: list[SaleResult],
        dividends: list[DividendResult],
        withdrawals: list[WithdrawalResult],
        closures: list[ClosureResult],
        years: list[YearResult],
        account_warnings: list[str] | None = None,
        open_lots: dict[tuple[str, str], list[Lot]] | None = None,
    ) -> None:
        self.sales = sales
        self.dividends = dividends
        self.withdrawals = withdrawals
        self.closures = closures
        self.years = years
        self.account_warnings = account_warnings or []
        # Lots still held after the last row, keyed by (account, ticker).
        self.open_lots = open_lots or {}
