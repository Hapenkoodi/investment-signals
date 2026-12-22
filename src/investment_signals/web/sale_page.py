"""The sale simulator page. Figures come from fi_tax, and nothing is saved."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from fi_tax import RATES_2026, calculate_taxes, load_transactions, simulate_sale
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.simulate import SaleSimulation, SimulatedLot, YearState, sellable_lots
from fi_tax.year_end import quantity_text
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.web.format import account_label, money, percent
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import marked_holdings, unit_prices

_LARGEST = Decimal("1000000000000")


@dataclass(frozen=True)
class Choice:
    """One position the transactions can price: a ticker in one account."""

    value: str
    label: str
    account: str
    ticker: str
    price: Decimal | None


@dataclass(frozen=True)
class SaleLotRow:
    acquired_on: str
    holding: str
    quantity: str
    proceeds: str
    actual_cost: str
    deemed_cost: str
    gain_actual: str
    gain_deemed: str
    used: str
    result: str
    result_class: str


@dataclass(frozen=True)
class CompareRow:
    label: str
    before: str
    after: str
    change: str


@dataclass(frozen=True)
class SaleResultView:
    units: str
    ticker: str
    sold_on: str
    price_line: str
    proceeds: str
    gain: str
    gain_class: str
    tax_change: str
    left: str
    limit_text: str
    loss_text: str
    lots: tuple[SaleLotRow, ...]
    compare: tuple[CompareRow, ...]
    note: str


@dataclass(frozen=True)
class SalePage:
    choices: tuple[Choice, ...]
    uncovered: tuple[str, ...]
    asked: bool
    holding: str
    quantity: str
    price: str
    fee: str
    sold_on: str
    first_day: str
    last_day: str
    error: str
    result: SaleResultView | None


def load_sale_page(
    paths: WebPaths, form: Mapping[str, str], *, today: date | None = None
) -> SalePage:
    """Read the form, and price the sale when one was asked for."""

    current = today or date.today()
    last_day = date(current.year + 1, 12, 31)
    error = ""
    trades: list[Transaction] = []
    choices: tuple[Choice, ...] = ()
    uncovered: tuple[str, ...] = ()
    as_of = ""
    try:
        if paths.transactions_path.exists():
            trades = load_transactions(paths.transactions_path)
        choices, uncovered, as_of = load_choices(paths, trades)
    except TaxInputError as exc:
        error = str(exc)
    asked = bool(form.get("holding"))
    result = None
    if asked and not error:
        try:
            result = _simulate(form, trades, choices, as_of, current, last_day)
        except TaxInputError as exc:
            message = str(exc)
            error = message[:1].upper() + message[1:] + "."
    return SalePage(
        choices=choices,
        uncovered=uncovered,
        asked=asked,
        holding=form.get("holding", ""),
        quantity=form.get("quantity", ""),
        price=form.get("price", ""),
        fee=form.get("fee", ""),
        sold_on=form.get("date", "") or current.isoformat(),
        first_day=current.isoformat(),
        last_day=last_day.isoformat(),
        error=error,
        result=result,
    )


def load_choices(
    paths: WebPaths, trades: list[Transaction]
) -> tuple[tuple[Choice, ...], tuple[str, ...], str]:
    prices: dict[str, Decimal] = {}
    names: dict[str, str] = {}
    as_of = ""
    try:
        portfolio, risk, _unpriced = marked_holdings(paths)
        prices = unit_prices(risk)
        names = {item.ticker: item.name for item in portfolio.holdings}
        as_of = risk.as_of.isoformat() if risk is not None else ""
    except (PortfolioError, MarketDataError, RiskError):
        pass  # The lots are enough. The form then asks for a price.
    choices = []
    for (account, ticker), lots in sellable_lots(calculate_taxes(trades)).items():
        units = quantity_text(sum((lot.quantity for lot in lots), Decimal("0")))
        name = names.get(ticker, "")
        title = f"{ticker}, {name}" if name and name != ticker else ticker
        choices.append(
            Choice(
                value=f"{account}|{ticker}",
                label=f"{title} ({units} units, {account_label(account)})",
                account=account,
                ticker=ticker,
                price=prices.get(ticker),
            )
        )
    covered = {item.ticker for item in choices}
    return tuple(choices), tuple(sorted(set(names) - covered)), as_of


def _simulate(
    form: Mapping[str, str],
    trades: list[Transaction],
    choices: tuple[Choice, ...],
    as_of: str,
    first_day: date,
    last_day: date,
) -> SaleResultView:
    choice = next((item for item in choices if item.value == form.get("holding")), None)
    if choice is None:
        raise TaxInputError("choose a holding from the list")
    quantity = read_number(form.get("quantity", ""), "quantity")
    if quantity is None:
        raise TaxInputError("enter a quantity")
    typed = read_number(form.get("price", ""), "price")
    price = typed if typed is not None else choice.price
    if price is None:
        raise TaxInputError(f"there is no saved price for {choice.ticker}, so enter one")
    fee = read_number(form.get("fee", ""), "fee") or Decimal("0")
    try:
        sold_on = date.fromisoformat(form.get("date", "") or first_day.isoformat())
    except ValueError as exc:
        raise TaxInputError("enter the date as YYYY-MM-DD") from exc
    if not first_day <= sold_on <= last_day:
        raise TaxInputError(f"choose a date from {first_day} to {last_day}")
    result = simulate_sale(
        trades,
        account=choice.account,
        ticker=choice.ticker,
        quantity=quantity,
        unit_price_eur=price,
        fee_eur=fee,
        sold_on=sold_on,
    )
    source = "the price you entered" if typed is not None else f"the saved price of {as_of}"
    return _view(result, source)


def read_number(text: str, name: str) -> Decimal | None:
    if not text.strip():
        return None
    try:
        value = Decimal(text.strip())
    except InvalidOperation as exc:
        raise TaxInputError(f"{name} must be a number, with a point for decimals") from exc
    if not value.is_finite() or abs(value) > _LARGEST:
        raise TaxInputError(f"{name} is out of range")
    return value


def _view(result: SaleSimulation, source: str) -> SaleResultView:
    before, after, year = result.before, result.after, result.sold_on.year
    unit = quantity_text(result.unit_price_eur)
    note = (
        "Only the transactions and dividends in your file are counted. Other sales and "
        "other capital income, such as rent, change the result."
    )
    if year != RATES_2026.tax_year:
        note += f" The {RATES_2026.tax_year} tax rules are used for {year}."
    return SaleResultView(
        units=quantity_text(result.quantity),
        ticker=result.ticker,
        sold_on=result.sold_on.isoformat(),
        price_line=f"At {unit} EUR a unit, {source}. Selling fee {_eur(result.fee_eur)}.",
        proceeds=_eur(result.proceeds_eur),
        gain=_eur(result.gain_eur, signed=True),
        gain_class=_tone(result.gain_eur),
        tax_change=_eur(result.tax_change_eur, signed=True),
        left=_eur(result.left_after_tax_eur),
        limit_text=_limit_text(result),
        loss_text=_loss_text(after, year),
        lots=tuple(_lot(item, result.inside_equity_savings_account) for item in result.lots),
        compare=(
            _compare("Selling prices", before.proceeds_eur, after.proceeds_eur),
            _compare("Room under the 1,000 EUR limit", before.headroom_eur, after.headroom_eur),
            _compare(
                "Losses used against capital gains",
                before.losses_on_gains_eur,
                after.losses_on_gains_eur,
            ),
            _compare(
                "Losses used against other capital income",
                before.losses_on_other_income_eur,
                after.losses_on_other_income_eur,
            ),
            _compare("Losses left for later years", before.losses_left_eur, after.losses_left_eur),
            _compare("Taxable capital income", before.taxable_income_eur, after.taxable_income_eur),
            _compare("Tax for the year", before.tax_eur, after.tax_eur),
        ),
        note=note,
    )


def _limit_text(result: SaleSimulation) -> str:
    before, after = result.before, result.after
    if result.inside_equity_savings_account:
        return (
            "A sale inside an equity savings account is not taxed when it happens and does "
            "not count towards the 1,000 EUR limit. The profit is taxed when you withdraw money."
        )
    if after.gains_exempt and after.losses_nondeductible:
        return (
            "The year's selling prices and acquisition costs both stay at or below 1,000 EUR, "
            "so gains are not taxed and losses cannot be deducted."
        )
    if after.gains_exempt:
        return (
            "The year's selling prices stay at or below 1,000 EUR, so gains are not taxed. "
            "Losses can be deducted, because acquisition costs are above 1,000 EUR."
        )
    if before.gains_exempt:
        return (
            f"This sale takes the year's selling prices from {_eur(before.proceeds_eur)} to "
            f"{_eur(after.proceeds_eur)}, over the 1,000 EUR limit. The gains from the year's "
            "earlier sales become taxable too, and the tax change includes them."
        )
    if before.proceeds_eur == 0:
        return "This sale alone is over the 1,000 EUR limit, so its gains are taxed."
    return "The year's selling prices were already over the 1,000 EUR limit before this sale."


def _loss_text(after: YearState, year: int) -> str:
    used = after.losses_on_gains_eur + after.losses_on_other_income_eur
    if used == 0 and after.losses_left_eur == 0:
        return f"There are no losses to deduct in {year}."
    text = (
        f"Losses are deducted from capital gains first ({_eur(after.losses_on_gains_eur)}), "
        "then from other capital income such as dividends "
        f"({_eur(after.losses_on_other_income_eur)})."
    )
    if after.losses_left_eur > 0:
        text += (
            f" {_eur(after.losses_left_eur)} is left for later years. A loss can be used in "
            "the five years after the year it was made."
        )
    return text


def _lot(lot: SimulatedLot, untaxed: bool) -> SaleLotRow:
    share = percent(float(lot.deemed_rate)).replace(".0%", "%")
    return SaleLotRow(
        acquired_on=lot.acquired_on.isoformat(),
        holding="10 years or more" if lot.long_holding else "Under 10 years",
        quantity=quantity_text(lot.quantity),
        proceeds=_eur(lot.proceeds_eur),
        actual_cost=_eur(lot.actual_deduction_eur),
        deemed_cost=f"{_eur(lot.deemed_deduction_eur)} ({share})",
        gain_actual=_eur(lot.gain_actual_eur, signed=True),
        gain_deemed=_eur(lot.gain_deemed_eur, signed=True),
        used="Not taxed" if untaxed else "Deemed" if lot.method == "deemed" else "Actual",
        result=_eur(lot.gain_eur, signed=True),
        result_class=_tone(lot.gain_eur),
    )


def _compare(label: str, before: Decimal, after: Decimal) -> CompareRow:
    return CompareRow(label, _eur(before), _eur(after), _eur(after - before, signed=True))


def _eur(value: Decimal, *, signed: bool = False) -> str:
    return money(float(value), signed=signed)


def _tone(value: Decimal) -> str:
    return "up" if value > 0 else "down" if value < 0 else ""
