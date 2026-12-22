"""FIFO capital gains, dividends, and equity-savings withdrawals.

The choices below follow the public vero.fi guidance cited in ``rates.py``.
Two scoping notes are deliberate:

- The 1,000 euro tests cover every asset the person disposes of in the year,
  not only shares. Pass those other disposals in the file or the exemption
  will be wrong. TODO(v0.2): a separate "other property" row.
- Gift, inheritance, and spouse-transfer acquisition values are not modeled.
  The cost in the file is the cost the caller says is deductible.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from fi_tax.errors import TaxInputError
from fi_tax.models import (
    ClosureResult,
    CostMethod,
    DividendResult,
    LossCarry,
    Lot,
    SaleResult,
    SaleSlice,
    TaxReport,
    Transaction,
    WithdrawalResult,
    YearResult,
    is_equity_savings_account,
)
from fi_tax.rates import RATES_2026, CapitalIncomeRates, capital_income_tax, money


def anniversary(acquired: date, years: int) -> date:
    """The day ``years`` later. 29 February falls on 28 February in a non-leap year."""

    try:
        return acquired.replace(year=acquired.year + years)
    except ValueError:
        return acquired.replace(year=acquired.year + years, day=28)


def held_at_least(acquired: date, sold: date, years: int) -> bool:
    """True when the sale is on or after the anniversary ``years`` later."""

    return sold >= anniversary(acquired, years)


def allocate_money(total: Decimal, parts: list[Decimal]) -> list[Decimal]:
    """Split ``total`` in proportion to ``parts``.

    Every share but the last is rounded to the cent. The last share absorbs
    the residual so the pieces sum to ``total``.
    """

    if not parts:
        return []
    whole = sum(parts, Decimal("0"))
    if whole == 0:
        raise TaxInputError("cannot allocate across a zero quantity")
    amounts: list[Decimal] = []
    running = Decimal("0")
    for index, part in enumerate(parts):
        if index == len(parts) - 1:
            amounts.append(money(total - running))
        else:
            share = money(total * part / whole)
            amounts.append(share)
            running += share
    return amounts


def equity_savings_split(
    withdrawal_eur: Decimal,
    fair_value_eur: Decimal,
    remaining_net_deposits_eur: Decimal,
) -> tuple[Decimal, Decimal]:
    """Return ``(taxable_profit, capital)`` for one withdrawal.

    The taxable part is the withdrawal multiplied by the profit's share of
    the account's fair value at that moment. Profit is the fair value minus
    the remaining net deposits. A loss is not deductible on withdrawal.
    Deducting an equity-savings loss when the account is closed is
    TODO(v0.2).

    Source: vero.fi, Osakesäästötilin verotus, section 6.4.
    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/
    """

    if fair_value_eur <= 0:
        raise TaxInputError("equity savings fair value must be positive")
    if withdrawal_eur <= 0:
        raise TaxInputError("withdrawal must be positive")
    if withdrawal_eur > fair_value_eur:
        raise TaxInputError("withdrawal exceeds the fair value of the equity savings account")
    profit = fair_value_eur - remaining_net_deposits_eur
    if profit <= 0:
        return Decimal("0.00"), money(withdrawal_eur)
    taxable = money(withdrawal_eur * profit / fair_value_eur)
    if taxable > withdrawal_eur:
        taxable = money(withdrawal_eur)
    capital = money(withdrawal_eur - taxable)
    return taxable, capital


def small_sales_headroom(proceeds_eur: Decimal, rates: CapitalIncomeRates = RATES_2026) -> Decimal:
    """Euros of selling price still inside the 1,000 euro exemption.

    A year whose selling prices land exactly on 1,000 euros is still exempt,
    so the headroom is ``max(0, 1,000 - proceeds)``. The statute covers every
    asset disposed of in the year. This figure only knows the ledger it is
    given.

    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
    section 3.2.
    """

    if proceeds_eur >= rates.small_disposal_limit_eur:
        return Decimal("0.00")
    return money(rates.small_disposal_limit_eur - proceeds_eur)


def calculate_taxes(
    transactions: list[Transaction],
    rates: CapitalIncomeRates = RATES_2026,
) -> TaxReport:
    """Run the ledger in date order and tax each calendar year."""

    ordered = sorted(enumerate(transactions), key=lambda item: (item[1].trade_date, item[0]))
    lots: dict[tuple[str, str], list[Lot]] = defaultdict(list)
    sales: list[SaleResult] = []
    dividends: list[DividendResult] = []
    withdrawals: list[WithdrawalResult] = []
    closures: list[ClosureResult] = []

    for _, row in ordered:
        if row.action == "buy":
            _buy(lots, row)
        elif row.action == "sell":
            sales.append(_sell(lots, row, rates))
        elif row.action == "dividend":
            dividends.append(_dividend(row, rates))
        elif row.action == "osa_withdrawal":
            withdrawals.append(_withdrawal(row))
        elif row.action == "osa_closure":
            closures.append(_close_account(row))
        else:
            raise TaxInputError(f"unsupported action {row.action}")

    years = _tax_years(sales, dividends, withdrawals, closures, rates)
    return TaxReport(
        sales=sales,
        dividends=dividends,
        withdrawals=withdrawals,
        closures=closures,
        years=years,
        account_warnings=_account_warnings(transactions),
        open_lots={
            key: [Lot(lot.acquired_on, lot.quantity, lot.cost_eur) for lot in bucket]
            for key, bucket in lots.items()
            if any(lot.quantity > 0 for lot in bucket)
        },
    )


def _account_warnings(rows: list[Transaction]) -> list[str]:
    """ETF and fund units are not permitted holdings of an equity savings account.

    Selling one that is already on the account is still an internal event.
    The warning is the validation; the tax math does not invent a second regime.
    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/
    """

    seen: set[str] = set()
    warnings: list[str] = []
    for row in rows:
        if row.instrument not in {"etf", "fund"} or not is_equity_savings_account(row.account):
            continue
        if row.ticker in seen:
            continue
        seen.add(row.ticker)
        kind = "ETF" if row.instrument == "etf" else "fund"
        warnings.append(
            f"{row.ticker} is recorded as a {kind} on an equity savings account. "
            "That account may hold only listed shares, not fund units or ETFs."
        )
    return warnings


def _key(row: Transaction) -> tuple[str, str]:
    return (row.account.strip().casefold(), row.ticker.strip().upper())


def _buy(lots: dict[tuple[str, str], list[Lot]], row: Transaction) -> None:
    if row.unit_price is None:
        raise TaxInputError("buy is missing a unit price")
    cost = money((row.quantity * row.unit_price + row.fee) * row.fx_rate_to_eur)
    lots[_key(row)].append(Lot(row.trade_date, row.quantity, cost))


def price_sale(
    held: list[Lot], row: Transaction, rates: CapitalIncomeRates = RATES_2026
) -> SaleResult:
    """Price one sale from the open lots of its position. The lots are not changed."""

    copies = [Lot(lot.acquired_on, lot.quantity, lot.cost_eur) for lot in held]
    return _sell({_key(row): copies}, row, rates)


def _sell(
    lots: dict[tuple[str, str], list[Lot]],
    row: Transaction,
    rates: CapitalIncomeRates,
) -> SaleResult:
    """Match a sale to the oldest lots in the same account.

    Book-entry shares are treated as sold in acquisition order (FIFO) unless
    the holder shows that a specific account was the one sold. This library
    applies FIFO inside each account and never across accounts.

    Source: vero.fi, Arvopaperien luovutusten verotus, section 23.3.
    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
    """

    if row.unit_price is None:
        raise TaxInputError("sell is missing a unit price")
    bucket = lots[_key(row)]
    remaining = row.quantity
    consumed: list[tuple[date, Decimal, Decimal]] = []
    while remaining > 0:
        if not bucket:
            raise TaxInputError(
                f"not enough shares of {row.ticker} in account {row.account} "
                f"on {row.trade_date.isoformat()} (row {row.source_row})"
            )
        lot = bucket[0]
        take_qty = remaining if remaining < lot.quantity else lot.quantity
        acquired_on = lot.acquired_on
        if take_qty == lot.quantity:
            cost = lot.cost_eur
            bucket.pop(0)
        else:
            cost = money(lot.cost_eur * take_qty / lot.quantity)
            lot.quantity -= take_qty
            lot.cost_eur = money(lot.cost_eur - cost)
        consumed.append((acquired_on, take_qty, cost))
        remaining -= take_qty

    proceeds = money(row.quantity * row.unit_price * row.fx_rate_to_eur)
    selling_costs = money(row.fee * row.fx_rate_to_eur)
    quantities = [quantity for _, quantity, _ in consumed]
    proceeds_parts = allocate_money(proceeds, quantities)
    fee_parts = allocate_money(selling_costs, quantities)
    inside_osa = is_equity_savings_account(row.account)
    slices: list[SaleSlice] = []
    for (acquired_on, quantity, cost), slice_proceeds, slice_fee in zip(
        consumed, proceeds_parts, fee_parts, strict=True
    ):
        slices.append(
            _price_slice(
                row=row,
                acquired_on=acquired_on,
                quantity=quantity,
                proceeds=slice_proceeds,
                cost=cost,
                selling_costs=slice_fee,
                rates=rates,
                inside_osa=inside_osa,
            )
        )
    return SaleResult(
        ticker=row.ticker,
        account=row.account,
        sold_on=row.trade_date,
        quantity=row.quantity,
        proceeds_eur=proceeds,
        acquisition_cost_eur=sum((cost for _, _, cost in consumed), Decimal("0")),
        selling_costs_eur=selling_costs,
        slices=slices,
        inside_equity_savings_account=inside_osa,
    )


def _price_slice(
    *,
    row: Transaction,
    acquired_on: date,
    quantity: Decimal,
    proceeds: Decimal,
    cost: Decimal,
    selling_costs: Decimal,
    rates: CapitalIncomeRates,
    inside_osa: bool,
) -> SaleSlice:
    """Choose the larger deduction: actual cost, or the deemed cost.

    The deemed acquisition cost (hankintameno-olettama) is 20 percent of the
    selling price, or 40 percent when the shares have been held for at least
    ten years. It replaces both the purchase cost and the selling expenses.
    The taxpayer uses whichever deduction is larger, so a real loss is never
    turned into a deemed gain.

    Inside an equity savings account the disposal is recorded but not taxed.
    """

    long_holding = held_at_least(acquired_on, row.trade_date, rates.long_holding_years)
    rate = rates.deemed_cost_long if long_holding else rates.deemed_cost_short
    deemed = money(proceeds * rate)
    actual = money(cost + selling_costs)
    # https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
    # section 4.2.2: the deemed cost is used when it is the larger deduction.
    method: CostMethod
    if deemed > actual:
        method = "deemed"
        gain = money(proceeds - deemed)
    else:
        method = "actual"
        gain = money(proceeds - actual)
    if inside_osa:
        # Disposals inside an equity savings account are not taxed when they
        # happen. The profit is taxed on withdrawal instead.
        gain = Decimal("0.00")
    return SaleSlice(
        ticker=row.ticker,
        account=row.account,
        acquired_on=acquired_on,
        sold_on=row.trade_date,
        quantity=quantity,
        proceeds_eur=proceeds,
        acquisition_cost_eur=cost,
        selling_costs_eur=selling_costs,
        deemed_deduction_eur=deemed,
        method=method,
        gain_eur=gain,
        long_holding=long_holding,
    )


def _dividend(row: Transaction, rates: CapitalIncomeRates) -> DividendResult:
    if row.gross_amount is None:
        raise TaxInputError("dividend is missing gross_amount")
    gross = money(row.gross_amount * row.fx_rate_to_eur)
    withholding = money(row.withholding_tax * row.fx_rate_to_eur)
    inside_osa = is_equity_savings_account(row.account)
    if inside_osa:
        # A dividend paid into an equity savings account is not taxed on
        # receipt, and foreign withholding on it is not creditable.
        # https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/
        taxable = Decimal("0.00")
        credit_eligible = False
    elif row.instrument in {"etf", "fund"}:
        # A publicly listed ETF distribution is capital income, not a
        # dividend, whether the fund is contractual or a company.
        # https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/47901/osinkotulojen-verotus6/
        # A Finnish fund profit share (tuotto-osuus) is taxed in full as
        # capital income. The 30 percent withholding on the whole payment
        # is the payer's prepayment, not an 85 percent dividend fraction.
        # https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/sijoitusrahastoosuude/
        taxable = gross
        credit_eligible = withholding > 0
    else:
        # Listed dividends from Finland, the EU/EEA, or a tax-treaty country
        # are 85 percent taxable capital income. The caller marks the row
        # listed. The 15 percent exempt share is not a foreign tax credit.
        taxable = money(gross * rates.listed_dividend_taxable_fraction)
        credit_eligible = withholding > 0
    return DividendResult(
        ticker=row.ticker,
        account=row.account,
        paid_on=row.trade_date,
        gross_eur=gross,
        taxable_eur=taxable,
        withholding_eur=withholding,
        inside_equity_savings_account=inside_osa,
        credit_eligible=credit_eligible,
        instrument=row.instrument,
    )


def _close_account(row: Transaction) -> ClosureResult:
    """Recognise a loss only when the equity savings account is closed.

    An ordinary withdrawal does not deduct a negative running profit. On
    closure the deductible loss is the net deposits that the final withdrawal
    does not return as capital. The 1,000 euro disposal rules do not apply:
    an equity-savings result is not a disposal gain.

    The final withdrawal must equal the cash value. A closure while securities
    remain is rejected. That case is not guessed.

    Sources: TVL 50 § 4 moment; Osakesäästötilin verotus, sections 6 and 6.4
    and the closure chapter.
    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/
    https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakes%C3%A4%C3%A4st%C3%B6tili/
    """

    if row.gross_amount is None or row.account_value_eur is None or row.net_deposits_eur is None:
        raise TaxInputError("equity savings closure is incomplete")
    fair = money(row.account_value_eur)
    withdrawal = money(row.gross_amount)
    deposits = money(row.net_deposits_eur)
    if fair < 0 or deposits < 0:
        raise TaxInputError("equity savings closure amounts cannot be negative")
    if withdrawal != fair:
        raise TaxInputError(
            "an equity-savings closure must withdraw the entire cash value "
            f"({fair} EUR). Sell the securities first. "
            "A closure with securities still on the account is not modeled."
        )
    if withdrawal > 0:
        taxable, capital = equity_savings_split(withdrawal, fair, deposits)
    else:
        taxable, capital = Decimal("0.00"), Decimal("0.00")
    shortfall = deposits - capital
    loss = money(shortfall) if shortfall > 0 else Decimal("0.00")
    return ClosureResult(
        account=row.account,
        closed_on=row.trade_date,
        withdrawal_eur=withdrawal,
        fair_value_eur=fair,
        taxable_eur=taxable,
        capital_eur=capital,
        deductible_loss_eur=loss,
    )


def _withdrawal(row: Transaction) -> WithdrawalResult:
    if row.gross_amount is None or row.account_value_eur is None or row.net_deposits_eur is None:
        raise TaxInputError("equity savings withdrawal is incomplete")
    taxable, capital = equity_savings_split(
        money(row.gross_amount),
        money(row.account_value_eur),
        money(row.net_deposits_eur),
    )
    return WithdrawalResult(
        account=row.account,
        withdrawn_on=row.trade_date,
        withdrawal_eur=money(row.gross_amount),
        fair_value_eur=money(row.account_value_eur),
        taxable_eur=taxable,
        capital_eur=capital,
    )


def _tax_years(
    sales: list[SaleResult],
    dividends: list[DividendResult],
    withdrawals: list[WithdrawalResult],
    closures: list[ClosureResult],
    rates: CapitalIncomeRates,
) -> list[YearResult]:
    event_years = {
        *(sale.sold_on.year for sale in sales),
        *(dividend.paid_on.year for dividend in dividends),
        *(withdrawal.withdrawn_on.year for withdrawal in withdrawals),
        *(closure.closed_on.year for closure in closures),
    }
    if not event_years:
        return []
    carries: list[LossCarry] = []
    results: list[YearResult] = []
    for year in range(min(event_years), max(event_years) + 1):
        carries = [
            carry
            for carry in carries
            if year <= carry.origin_year + rates.loss_carryforward_years and carry.amount_eur > 0
        ]
        year_sales = [
            sale
            for sale in sales
            if sale.sold_on.year == year and not sale.inside_equity_savings_account
        ]
        year_dividends = [item for item in dividends if item.paid_on.year == year]
        year_withdrawals = [item for item in withdrawals if item.withdrawn_on.year == year]
        year_closures = [item for item in closures if item.closed_on.year == year]
        touched = bool(year_sales or year_dividends or year_withdrawals or year_closures)
        if not touched and not carries:
            continue
        result, carries = _one_year(
            year,
            year_sales,
            year_dividends,
            year_withdrawals,
            year_closures,
            carries,
            rates,
        )
        if touched or result.loss_used_eur > 0:
            results.append(result)
    return results


def _one_year(
    year: int,
    sales: list[SaleResult],
    dividends: list[DividendResult],
    withdrawals: list[WithdrawalResult],
    closures: list[ClosureResult],
    carries: list[LossCarry],
    rates: CapitalIncomeRates,
) -> tuple[YearResult, list[LossCarry]]:
    """Apply the small-disposal rules, then the oldest losses first.

    When the year's selling prices are at most 1,000 euros, gains are not
    taxed. Share-sale losses are non-deductible only when both the selling
    prices and the acquisition costs are at most 1,000 euros. An exempt gain
    is not netted against a still-deductible loss. That is the paired rule in
    section 3.2 of the disposal guidance: a 200 euro gain on 900 euros of
    sales stays exempt, and a loss stays deductible when acquisition costs
    exceed 1,000 euros.

    An equity-savings closure loss is added after that test. It is not a
    disposal, so the 1,000 euro rule does not block it.

    A deductible loss is used in the loss year and the following five years.
    Losses from 2016 onward may offset other capital income. Older losses
    offset gains only.

    https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
    """

    proceeds = sum((sale.proceeds_eur for sale in sales), Decimal("0"))
    acquisition = sum((sale.acquisition_cost_eur for sale in sales), Decimal("0"))
    gains = sum(
        (sale.calculated_gain_eur for sale in sales if sale.calculated_gain_eur > 0),
        Decimal("0"),
    )
    losses = sum(
        (-sale.calculated_gain_eur for sale in sales if sale.calculated_gain_eur < 0),
        Decimal("0"),
    )
    limit = rates.small_disposal_limit_eur
    # https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
    # section 3.2. The official totals include every asset disposed of.
    has_disposals = bool(sales)
    exemption = has_disposals and proceeds <= limit
    losses_blocked = has_disposals and proceeds <= limit and acquisition <= limit
    taxable_gains = Decimal("0.00") if exemption else gains
    # Share-sale losses can be blocked. Closure losses cannot.
    share_loss = Decimal("0.00") if losses_blocked else losses
    closure_loss = sum((item.deductible_loss_eur for item in closures), Decimal("0"))
    same_year_loss = share_loss + closure_loss

    dividend_income = sum((item.taxable_eur for item in dividends), Decimal("0"))
    withdrawal_income = sum((item.taxable_eur for item in withdrawals), Decimal("0"))
    withdrawal_income += sum((item.taxable_eur for item in closures), Decimal("0"))
    other_income = dividend_income + withdrawal_income

    gains_before_losses = taxable_gains
    loss_used = Decimal("0.00")
    updated: list[LossCarry] = []
    for carry in sorted(carries, key=lambda item: item.origin_year):
        taxable_gains, other_income, used, leftover = _apply_loss(
            carry.amount_eur,
            taxable_gains,
            other_income,
            against_other=carry.origin_year >= rates.other_income_loss_from_year,
        )
        loss_used += used
        if leftover > 0:
            updated.append(LossCarry(carry.origin_year, leftover))

    taxable_gains, other_income, used, leftover = _apply_loss(
        same_year_loss,
        taxable_gains,
        other_income,
        against_other=year >= rates.other_income_loss_from_year,
    )
    loss_used += used
    if leftover > 0:
        updated.append(LossCarry(year, leftover))

    taxable_income = money(taxable_gains + other_income)
    tax = capital_income_tax(taxable_income, rates)
    credit = _foreign_credit(dividends, taxable_income, tax)
    result = YearResult(
        year=year,
        disposal_proceeds_eur=proceeds,
        disposal_acquisition_eur=acquisition,
        calculated_gains_eur=gains,
        calculated_losses_eur=losses,
        small_disposal_exemption=exemption,
        losses_nondeductible=losses_blocked,
        taxable_dividends_eur=dividend_income,
        taxable_withdrawals_eur=withdrawal_income,
        loss_used_eur=loss_used,
        taxable_capital_income_eur=taxable_income,
        tax_before_credit_eur=tax,
        foreign_tax_credit_eur=credit,
        tax_after_credit_eur=money(tax - credit),
        closure_loss_eur=closure_loss,
        remaining_losses=list(updated),
        loss_used_on_gains_eur=gains_before_losses - taxable_gains,
    )
    return result, updated


def _apply_loss(
    loss: Decimal,
    taxable_gains: Decimal,
    other_income: Decimal,
    *,
    against_other: bool,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return ``(gains, other_income, used, leftover)`` after one loss."""

    if loss <= 0:
        return taxable_gains, other_income, Decimal("0.00"), Decimal("0.00")
    used = Decimal("0.00")
    against_gains = min(loss, taxable_gains)
    taxable_gains -= against_gains
    used += against_gains
    loss -= against_gains
    if against_other and loss > 0:
        against_other_income = min(loss, other_income)
        other_income -= against_other_income
        used += against_other_income
        loss -= against_other_income
    return taxable_gains, other_income, used, loss


def _foreign_credit(
    dividends: list[DividendResult],
    taxable_income: Decimal,
    tax_before_credit: Decimal,
) -> Decimal:
    """Cap foreign withholding at the Finnish tax on that dividend.

    TODO(v0.2): tax-treaty ceilings, the per-country limit, and the overall
    credit limit in the act on eliminating international double taxation
    (1552/1995). Finnish preliminary withholding (ennakonpidätys) is not a
    foreign tax and must not be put in the withholding column.

    The Finnish tax attributed to a dividend is its taxable amount divided by
    the year's taxable capital income, times the tax before the credit.
    https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/ulkomailta-saadut-osingot/
    """

    if taxable_income <= 0 or tax_before_credit <= 0:
        return Decimal("0.00")
    credit = Decimal("0.00")
    for dividend in dividends:
        if not dividend.credit_eligible or dividend.withholding_eur <= 0:
            continue
        attributed = money(tax_before_credit * dividend.taxable_eur / taxable_income)
        credit += min(dividend.withholding_eur, attributed)
    return min(money(credit), tax_before_credit)
