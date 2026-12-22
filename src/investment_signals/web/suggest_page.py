"""The sale suggestions page. Figures come from fi_tax, and nothing is saved."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode

from fi_tax import RATES_2026, load_transactions, suggest_sales
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.suggest import SaleSuggestions, SuggestedSale, WaitingLot
from fi_tax.year_end import quantity_text
from investment_signals.web.format import account_label, money
from investment_signals.web.paths import WebPaths
from investment_signals.web.sale_page import Choice, load_choices, read_number


@dataclass(frozen=True)
class SaleRow:
    name: str
    account: str
    quantity: str
    proceeds: str
    gain: str
    gain_class: str
    saved: str
    fees: str
    net: str
    link: str


@dataclass(frozen=True)
class WaitRow:
    name: str
    account: str
    acquired_on: str
    long_from: str
    quantity: str
    gain_now: str
    gain_then: str
    saved: str
    link: str


@dataclass(frozen=True)
class SuggestPage:
    years: tuple[int, ...]
    year: int
    fee: str
    error: str
    has_lots: bool
    basis: str
    headroom: str
    tax: str
    tax_free: tuple[SaleRow, ...]
    tax_free_total: str
    tax_free_empty: str
    losses: tuple[SaleRow, ...]
    losses_empty: str
    waiting: tuple[WaitRow, ...]
    left_out: tuple[str, ...]


def load_suggest_page(
    paths: WebPaths, form: Mapping[str, str], *, today: date | None = None
) -> SuggestPage:
    """Suggestions for this year from today, or for the first trading days of next year."""

    current = today or date.today()
    years = (current.year, current.year + 1)
    year = years[1] if form.get("year") == str(years[1]) else years[0]
    sold_on = current if year == current.year else _first_weekday(year)
    error = ""
    trades: list[Transaction] = []
    choices: tuple[Choice, ...] = ()
    uncovered: tuple[str, ...] = ()
    as_of = ""
    result: SaleSuggestions | None = None
    fee = Decimal("0")
    try:
        if paths.transactions_path.exists():
            trades = load_transactions(paths.transactions_path)
        choices, uncovered, as_of = load_choices(paths, trades)
        fee = read_number(form.get("fee", ""), "fee") or Decimal("0")
        if fee < 0:
            raise TaxInputError("fee cannot be negative")
        prices = {item.ticker: item.price for item in choices if item.price is not None}
        result = suggest_sales(trades, prices=prices, sold_on=sold_on, fee_eur=fee)
    except TaxInputError as exc:
        message = str(exc)
        error = message[:1].upper() + message[1:] + "."
    unpriced = {item.ticker for item in choices if item.price is None}
    basis = f"Calculated for a sale on {sold_on.isoformat()} at the saved prices of {as_of}."
    if year != RATES_2026.tax_year:
        basis += f" The {RATES_2026.tax_year} tax rules are used for {year}."
    tax_free = result.tax_free if result else ()
    return SuggestPage(
        years=years,
        year=year,
        fee=form.get("fee", ""),
        error=error,
        has_lots=bool(choices),
        basis=basis,
        headroom=_eur(result.headroom_eur) if result else "",
        tax=_eur(result.tax_eur) if result else "",
        tax_free=tuple(_sale(item, sold_on, fee) for item in tax_free),
        tax_free_total=_total(tax_free),
        tax_free_empty=_tax_free_empty(result, years) if result else "",
        losses=tuple(_sale(item, sold_on, fee) for item in result.losses) if result else (),
        losses_empty=_losses_empty(result) if result else "",
        waiting=tuple(_wait(item) for item in result.waiting) if result else (),
        left_out=tuple(sorted({*uncovered, *unpriced})),
    )


def _first_weekday(year: int) -> date:
    """2 January or the next weekday. 1 January is a holiday."""

    day = date(year, 1, 2)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _total(sales: tuple[SuggestedSale, ...]) -> str:
    if len(sales) < 2:
        return ""
    proceeds = sum((item.proceeds_eur for item in sales), Decimal("0"))
    saved = sum((item.saved_after_fees_eur for item in sales), Decimal("0"))
    return f"Together the sales are {_eur(proceeds)} and save {_eur(saved)} after fees."


def _tax_free_empty(result: SaleSuggestions, years: tuple[int, ...]) -> str:
    year = result.sold_on.year
    if result.headroom_eur == 0:
        text = (
            f"The sales of {year} are already {_eur(result.proceeds_eur)}, so there is no room "
            "left under the 1,000 EUR limit."
        )
        return text + (f" See {years[1]} for a fresh limit." if year == years[0] else "")
    return (
        "No sale that fits under the limit would save tax. A holding needs a gain, one unit "
        "has to fit in the room that is left, and the saving has to be more than the fees."
    )


def _losses_empty(result: SaleSuggestions) -> str:
    if result.tax_eur == 0:
        return f"There is no tax to lower in {result.sold_on.year}, going by your transactions."
    return "No holding has a loss that would lower the year's tax."


def _sale(item: SuggestedSale, on: date, fee: Decimal) -> SaleRow:
    query = {
        "holding": f"{item.account}|{item.ticker}",
        "quantity": quantity_text(item.quantity),
        "date": on.isoformat(),
        "fee": quantity_text(fee) if fee else "",
    }
    return SaleRow(
        name=item.ticker,
        account=account_label(item.account),
        quantity=quantity_text(item.quantity),
        proceeds=_eur(item.proceeds_eur),
        gain=_eur(item.gain_eur, signed=True),
        gain_class="up" if item.gain_eur > 0 else "down",
        saved=_eur(item.tax_saved_eur),
        fees=_eur(item.fees_eur),
        net=_eur(item.saved_after_fees_eur),
        link=f"/tax/simulate?{urlencode(query)}",
    )


def _wait(item: WaitingLot) -> WaitRow:
    query = {
        "holding": f"{item.account}|{item.ticker}",
        "quantity": quantity_text(item.quantity),
        "date": item.long_from.isoformat(),
    }
    return WaitRow(
        name=item.ticker,
        account=account_label(item.account),
        acquired_on=item.acquired_on.isoformat(),
        long_from=item.long_from.isoformat(),
        quantity=quantity_text(item.quantity),
        gain_now=_eur(item.gain_now_eur, signed=True),
        gain_then=_eur(item.gain_then_eur, signed=True),
        saved=_eur(item.tax_saved_eur),
        link=f"/tax/simulate?{urlencode(query)}",
    )


def _eur(value: Decimal, *, signed: bool = False) -> str:
    return money(float(value), signed=signed)
