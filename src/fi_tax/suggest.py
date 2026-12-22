"""Sales that would lower the tax. Nothing is recorded, and only tax is considered.

Three questions, each answered with the rules in ``engine``:

- Which sales use the room under the 1,000 euro limit best? A gain inside the
  limit is not taxed, and buying the shares back raises their purchase price.
- Which sales at a loss would lower this year's tax?
- Which lots reach ten years soon, so that waiting gives the 40 percent deemed
  cost?

Source: vero.fi, Arvopaperien luovutusten verotus, sections 3.2, 4.2.2 and 25.2.
https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from fi_tax.engine import anniversary, calculate_taxes, price_sale
from fi_tax.models import Lot, SaleResult, Transaction, is_equity_savings_account
from fi_tax.rates import RATES_2026, CapitalIncomeRates, money
from fi_tax.simulate import SaleSimulation, sellable_lots, simulate_sale
from fi_tax.year_end import build_year_end

# A sale is not worth suggesting for less than this, after fees.
WORTH_IT_EUR = Decimal("1")
WAIT_DAYS = 365
_SHARE = Decimal("1")
_FUND_UNIT = Decimal("0.01")
_ZERO = Decimal("0.00")


@dataclass(frozen=True)
class SuggestedSale:
    """One sale, its result, and the tax it saves before and after trading fees."""

    account: str
    ticker: str
    quantity: Decimal
    unit_price_eur: Decimal
    proceeds_eur: Decimal
    gain_eur: Decimal
    tax_saved_eur: Decimal
    fees_eur: Decimal

    @property
    def saved_after_fees_eur(self) -> Decimal:
        return self.tax_saved_eur - self.fees_eur


@dataclass(frozen=True)
class WaitingLot:
    """A lot that soon gets the 40 percent deemed cost, at today's price."""

    account: str
    ticker: str
    acquired_on: date
    long_from: date
    quantity: Decimal
    gain_now_eur: Decimal
    gain_then_eur: Decimal
    tax_saved_eur: Decimal


@dataclass(frozen=True)
class SaleSuggestions:
    sold_on: date
    proceeds_eur: Decimal
    headroom_eur: Decimal
    tax_eur: Decimal
    # Meant to be made together. At most two sales, which keeps the fees low.
    tax_free: tuple[SuggestedSale, ...]
    # Alternatives. Each is calculated as the only new sale.
    losses: tuple[SuggestedSale, ...]
    waiting: tuple[WaitingLot, ...]


@dataclass(frozen=True)
class _Position:
    account: str
    ticker: str
    price: Decimal
    lots: list[Lot]
    unit: Decimal

    @property
    def held(self) -> Decimal:
        return sum((lot.quantity for lot in self.lots), Decimal("0"))


def suggest_sales(
    transactions: list[Transaction],
    *,
    prices: Mapping[str, Decimal],
    sold_on: date,
    fee_eur: Decimal = Decimal("0"),
    rates: CapitalIncomeRates = RATES_2026,
) -> SaleSuggestions:
    """Look for sales on ``sold_on`` that lower the tax, at the given euro prices.

    ``fee_eur`` is the fee of one trade. Positions without a price and equity
    savings accounts are left out.
    """

    report = calculate_taxes(transactions, rates)
    year = build_year_end(report, sold_on.year, rates)
    result = next((item for item in report.years if item.year == sold_on.year), None)
    funds = {row.ticker for row in transactions if row.instrument == "fund"}
    positions = [
        _position(account, ticker, prices[ticker], lots, ticker in funds)
        for (account, ticker), lots in sellable_lots(report).items()
        if prices.get(ticker, _ZERO) > 0 and not is_equity_savings_account(account)
    ]
    return SaleSuggestions(
        sold_on=sold_on,
        proceeds_eur=year.proceeds_eur,
        headroom_eur=year.headroom_eur,
        tax_eur=result.tax_after_credit_eur if result else _ZERO,
        tax_free=_tax_free(positions, year.headroom_eur, sold_on, fee_eur, rates),
        losses=_losses(transactions, positions, year.headroom_eur, sold_on, fee_eur, rates),
        waiting=_waiting(positions, sold_on, rates),
    )


def _position(account: str, ticker: str, price: Decimal, lots: list[Lot], fund: bool) -> _Position:
    fractional = any(lot.quantity % 1 != 0 for lot in lots)
    return _Position(account, ticker, price, lots, _FUND_UNIT if fund or fractional else _SHARE)


def _sale(
    position: _Position, quantity: Decimal, on: date, fee: Decimal, rates: CapitalIncomeRates
) -> SaleResult:
    row = Transaction(
        trade_date=on,
        account=position.account,
        ticker=position.ticker,
        action="sell",
        quantity=quantity,
        unit_price=position.price,
        currency="EUR",
        fee=fee,
        fx_rate_to_eur=Decimal("1"),
    )
    return price_sale(position.lots, row, rates)


def _tax_free(
    positions: list[_Position],
    headroom: Decimal,
    on: date,
    fee: Decimal,
    rates: CapitalIncomeRates,
) -> tuple[SuggestedSale, ...]:
    """The best one or two sales that fit under the limit together.

    Every whole quantity of every position is tried, and every pair of
    positions. Quantities worth under a euro are tried a euro at a time.
    """

    tables = []
    for position in positions:
        options = _tax_free_options(position, headroom, on, fee, rates)
        if options:
            tables.append(options)
    best: tuple[SuggestedSale, ...] = ()
    best_value = _ZERO
    for options in tables:
        top = max(options, key=lambda item: item.saved_after_fees_eur)
        if top.saved_after_fees_eur > best_value:
            best, best_value = (top,), top.saved_after_fees_eur
    for index, first in enumerate(tables):
        for second in tables[index + 1 :]:
            proceeds, leaders = _leaders(second)
            for item in first:
                fits = bisect_right(proceeds, headroom - item.proceeds_eur)
                if fits == 0:
                    continue
                pair = (item, leaders[fits - 1])
                value = sum((sale.saved_after_fees_eur for sale in pair), _ZERO)
                extra = WORTH_IT_EUR if len(best) == 1 else _ZERO
                if value > best_value + extra:
                    best, best_value = pair, value
    return tuple(sorted(best, key=lambda item: item.saved_after_fees_eur, reverse=True))


def _tax_free_options(
    position: _Position,
    headroom: Decimal,
    on: date,
    fee: Decimal,
    rates: CapitalIncomeRates,
) -> list[SuggestedSale]:
    unit = position.unit
    most = min(position.held, (headroom / position.price / unit).to_integral(ROUND_DOWN) * unit)
    if most <= 0:
        return []
    step = max(unit, (1 / position.price / unit).to_integral(ROUND_UP) * unit)
    quantities = [step * count for count in range(1, int(most / step) + 1)]
    if not quantities or quantities[-1] != most:
        quantities.append(most)
    options = []
    for quantity in quantities:
        sale = _sale(position, quantity, on, fee, rates)
        gain = sale.calculated_gain_eur
        item = SuggestedSale(
            account=position.account,
            ticker=position.ticker,
            quantity=quantity,
            unit_price_eur=position.price,
            proceeds_eur=sale.proceeds_eur,
            gain_eur=gain,
            tax_saved_eur=money(gain * rates.basic_rate),
            # One fee to sell and one to buy back.
            fees_eur=2 * fee,
        )
        if item.saved_after_fees_eur >= WORTH_IT_EUR and item.proceeds_eur <= headroom:
            options.append(item)
    return options


def _leaders(options: list[SuggestedSale]) -> tuple[list[Decimal], list[SuggestedSale]]:
    """The selling prices in order, and the best option at or below each of them."""

    leaders: list[SuggestedSale] = []
    for item in options:
        if not leaders or item.saved_after_fees_eur > leaders[-1].saved_after_fees_eur:
            leaders.append(item)
        else:
            leaders.append(leaders[-1])
    return [item.proceeds_eur for item in options], leaders


def _losses(
    transactions: list[Transaction],
    positions: list[_Position],
    headroom: Decimal,
    on: date,
    fee: Decimal,
    rates: CapitalIncomeRates,
) -> tuple[SuggestedSale, ...]:
    found = []
    for position in positions:
        quantity = _largest_loss(position, on, fee, rates)
        if quantity is None:
            continue

        def run(amount: Decimal, position: _Position = position) -> SaleSimulation:
            return simulate_sale(
                transactions,
                account=position.account,
                ticker=position.ticker,
                quantity=amount,
                unit_price_eur=position.price,
                sold_on=on,
                fee_eur=fee,
                rates=rates,
            )

        result = run(quantity)
        # Going over the limit can tax earlier gains, so staying under it can save more.
        under = (headroom / position.price / position.unit).to_integral(ROUND_DOWN) * position.unit
        if 0 < under < quantity:
            result = min(result, run(under), key=lambda item: item.tax_change_eur)
        if result.after.losses_left_eur > result.before.losses_left_eur:
            result = _smallest_enough(run, result, position.unit)
        item = SuggestedSale(
            account=position.account,
            ticker=position.ticker,
            quantity=result.quantity,
            unit_price_eur=position.price,
            proceeds_eur=result.proceeds_eur,
            gain_eur=result.gain_eur,
            tax_saved_eur=-result.tax_change_eur,
            fees_eur=fee,
        )
        if item.saved_after_fees_eur >= WORTH_IT_EUR:
            found.append(item)
    return tuple(sorted(found, key=lambda item: item.saved_after_fees_eur, reverse=True))


def _largest_loss(
    position: _Position, on: date, fee: Decimal, rates: CapitalIncomeRates
) -> Decimal | None:
    """The quantity with the largest loss. FIFO makes it end where a lot ends."""

    best: Decimal | None = None
    lowest = _ZERO
    quantity = Decimal("0")
    for lot in position.lots:
        quantity += lot.quantity
        gain = _sale(position, quantity, on, fee, rates).calculated_gain_eur
        if gain < lowest:
            best, lowest = quantity, gain
    return best


def _smallest_enough(
    run: Callable[[Decimal], SaleSimulation], full: SaleSimulation, unit: Decimal
) -> SaleSimulation:
    """Fewer units that save as much tax, when the whole loss is not needed this year."""

    low, high = 0, int((full.quantity / unit).to_integral(ROUND_DOWN))
    best = full
    while low + 1 < high:
        middle = (low + high) // 2
        attempt = run(middle * unit)
        if attempt.after.tax_eur <= full.after.tax_eur:
            best, high = attempt, middle
        else:
            low = middle
    return best


def _waiting(
    positions: list[_Position], on: date, rates: CapitalIncomeRates
) -> tuple[WaitingLot, ...]:
    found = []
    for position in positions:
        for lot in position.lots:
            long_from = anniversary(lot.acquired_on, rates.long_holding_years)
            if not on < long_from <= on + timedelta(days=WAIT_DAYS):
                continue
            alone = _Position(
                position.account, position.ticker, position.price, [lot], position.unit
            )
            now = _sale(alone, lot.quantity, on, _ZERO, rates).calculated_gain_eur
            then = _sale(alone, lot.quantity, long_from, _ZERO, rates).calculated_gain_eur
            saved = money((now - then) * rates.basic_rate)
            if saved < WORTH_IT_EUR:
                continue
            found.append(
                WaitingLot(
                    account=position.account,
                    ticker=position.ticker,
                    acquired_on=lot.acquired_on,
                    long_from=long_from,
                    quantity=lot.quantity,
                    gain_now_eur=now,
                    gain_then_eur=then,
                    tax_saved_eur=saved,
                )
            )
    return tuple(sorted(found, key=lambda item: item.long_from))
