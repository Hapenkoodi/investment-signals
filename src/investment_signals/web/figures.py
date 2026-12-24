"""How a key figure of the Portfolio page is made: its rule, its inputs, and their sources.

The inputs are added up again here, on their own, and compared with the figure.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from fi_tax import RATES_2026, calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketData
from investment_signals.plugins.investing.models import Portfolio
from investment_signals.plugins.investing.risk import compute_risk
from investment_signals.plugins.investing.tax_view import build_tax_view
from investment_signals.web import periods
from investment_signals.web.format import money, percent, share_count
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import (
    dashboard_market,
    holdings_from_trades,
    open_market,
    view_portfolio,
)

NAMES = {
    "total": "Total value",
    "change": "Change",
    "gain": "Unrealised gain",
    "tax": "Tax estimate",
}


@dataclass(frozen=True)
class FigurePage:
    name: str
    title: str
    value: str
    as_of: str
    rule: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    total: tuple[str, ...]
    check: str
    matches: bool
    sources: tuple[str, ...]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValuedHolding:
    """One holding on the first and the last day, read from the series again."""

    ticker: str
    units: float
    cost: float
    price: str
    price_day: str
    rate: str
    rate_day: str
    start: float
    end: float


@dataclass(frozen=True)
class Valuation:
    inputs: tuple[ValuedHolding, ...]
    cash: float
    start_day: date
    end_day: date
    total: float
    change: float
    gain: float
    period: periods.Period
    unpriced: tuple[str, ...]


def load_figure(paths: WebPaths, name: str, period: str = periods.DEFAULT) -> FigurePage:
    """One figure in euros. Raises what the Portfolio page would show as an error."""

    if name == "tax":
        return _tax(paths)
    found = value_portfolio(paths, period)
    page = {"total": _total, "change": _change, "gain": _gain}[name](found)
    notes = []
    if found.unpriced:
        notes.append(f"Left out, because they have no price: {', '.join(found.unpriced)}.")
    return replace(page, sources=_sources(paths), notes=(*page.notes, *notes))


def value_portfolio(paths: WebPaths, code: str, market: MarketData | None = None) -> Valuation:
    """The value on the first and the last day of a period, holding by holding."""

    portfolio = view_portfolio(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, unpriced = mark_portfolio(
        portfolio, market or open_market(paths), book
    )
    period = periods.parse(code)
    start = periods.start_of(period, periods.latest_day(prices, date.today()))
    prices, fx = periods.trim_all(prices, fx, start)
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    risk = compute_risk(covered, prices, fx, sectors, euro_marks=marks, mark_as_of=mark_as_of)
    inputs = []
    for item in priced:
        if item.ticker in marks:
            manual = euro_mark(item, book)
            value = item.shares * marks[item.ticker]
            inputs.append(
                ValuedHolding(
                    ticker=item.ticker,
                    units=item.shares,
                    cost=item.cost_basis_eur,
                    price=f"{marks[item.ticker]:,.4f} EUR, manual",
                    price_day=manual[0].isoformat() if manual else "",
                    rate="",
                    rate_day="",
                    start=value,
                    end=value,
                )
            )
            continue
        closes = [(bar.date, bar.close) for bar in prices[item.ticker]]
        first = _last(closes, risk.window_start)
        last = _last(closes, risk.as_of)
        rate_first = rate_last = (risk.as_of, 1.0)
        foreign = item.currency != "EUR"
        if foreign:
            series = [(bar.date, bar.eur_per_unit) for bar in fx[item.currency]]
            rate_first, rate_last = _last(series, risk.window_start), _last(series, risk.as_of)
        inputs.append(
            ValuedHolding(
                ticker=item.ticker,
                units=item.shares,
                cost=item.cost_basis_eur,
                price=f"{last[1]:,.4f} {item.currency}",
                price_day=last[0].isoformat(),
                rate=f"{rate_last[1]:.4f}" if foreign else "",
                rate_day=rate_last[0].isoformat() if foreign else "",
                start=item.shares * first[1] * rate_first[1],
                end=item.shares * last[1] * rate_last[1],
            )
        )
    return Valuation(
        inputs=tuple(inputs),
        cash=portfolio.cash_eur,
        start_day=risk.window_start,
        end_day=risk.as_of,
        total=risk.total_value_eur,
        change=risk.window_return,
        gain=sum(item.unrealized_pnl_eur for item in risk.holdings),
        period=period,
        unpriced=tuple(unpriced),
    )


def _last(points: Sequence[tuple[date, float]], day: date) -> tuple[date, float]:
    return max(point for point in points if point[0] <= day)


def _total(found: Valuation) -> FigurePage:
    added = sum(item.end for item in found.inputs) + found.cash
    return _page(
        "total",
        money(found.total),
        found,
        "Units × price × euro rate for each holding, and cash. Every holding is valued on the "
        "same day: the last day that every price and rate reaches.",
        ("Holding", "Units", "Price", "Price from", "Euro rate", "Rate from", "Value"),
        [
            (
                item.ticker,
                share_count(item.units),
                item.price,
                item.price_day,
                item.rate or "—",
                item.rate_day or "—",
                money(item.end),
            )
            for item in found.inputs
        ]
        + [("Cash", "", "", "", "", "", money(found.cash))],
        ("Together", "", "", "", "", "", money(added)),
        _same(added, found.total),
    )


def _change(found: Valuation) -> FigurePage:
    start = sum(item.start for item in found.inputs) + found.cash
    end = sum(item.end for item in found.inputs) + found.cash
    counted = end / start - 1 if start else 0.0
    page = _page(
        "change",
        percent(found.change, signed=True),
        found,
        "Value on the last day ÷ value on the first day − 1. Both days use the units and the "
        "cash you have now, so your purchases and sales are not in it.",
        ("Holding", "Units", f"Value {found.start_day}", f"Value {found.end_day}", "Change"),
        [
            (
                item.ticker,
                share_count(item.units),
                money(item.start),
                money(item.end),
                money(item.end - item.start, signed=True),
            )
            for item in found.inputs
        ]
        + [("Cash", "", money(found.cash), money(found.cash), money(0))],
        ("Together", "", money(start), money(end), percent(counted, signed=True)),
        _same(counted, found.change),
    )
    return replace(
        page,
        title=f"Change, {found.period.long}",
        notes=(
            "Saved Yahoo prices are adjusted for dividends here, so a paid dividend does not "
            "look like a fall.",
        ),
    )


def _gain(found: Valuation) -> FigurePage:
    added = sum(item.end - item.cost for item in found.inputs)
    value, cost = (
        sum(item.end for item in found.inputs),
        sum(item.cost for item in found.inputs),
    )
    return _page(
        "gain",
        money(found.gain, signed=True),
        found,
        "Value now − what you paid, for each holding you still have. Cash and sold holdings are "
        "not in it.",
        ("Holding", "Value", "Cost", "Gain"),
        [
            (
                item.ticker,
                money(item.end),
                money(item.cost),
                money(item.end - item.cost, signed=True),
            )
            for item in found.inputs
        ],
        ("Together", money(value), money(cost), money(added, signed=True)),
        _same(added, found.gain),
    )


def _page(
    name: str,
    value: str,
    found: Valuation,
    rule: str,
    columns: tuple[str, ...],
    rows: Sequence[tuple[str, ...]],
    total: tuple[str, ...],
    same: bool,
) -> FigurePage:
    return FigurePage(
        name=name,
        title=NAMES[name],
        value=value,
        as_of=found.end_day.isoformat(),
        rule=rule,
        columns=columns,
        rows=tuple(rows),
        total=total,
        check=_check(same),
        matches=same,
        sources=(),
    )


def _tax(paths: WebPaths) -> FigurePage:
    if not paths.transactions_path.exists():
        raise TaxInputError("There is no transaction file, so tax is not calculated.")
    report = calculate_taxes(load_transactions(paths.transactions_path))
    try:
        as_of = value_portfolio(paths, periods.DEFAULT).end_day
    except (ValueError, RuntimeError):
        as_of = date.today()
    tax = build_tax_view(as_of=as_of, holdings=[], report=report)
    before_credit = tax.tax_on_basic_eur + tax.tax_on_surtax_eur
    counted = max(before_credit - tax.foreign_credit_eur, Decimal(0))
    same = counted == tax.tax_after_credit_eur
    basic, upper = RATES_2026.basic_rate, RATES_2026.surtax_rate
    return FigurePage(
        name="tax",
        title=f"Tax estimate, {tax.year}",
        value=money(float(tax.tax_after_credit_eur)),
        as_of=as_of.isoformat(),
        rule=f"{basic:.0%} of the taxable income up to "
        f"{money(float(RATES_2026.basic_bracket_limit_eur))}, and {upper:.0%} of the rest, "
        "less the foreign tax credit.",
        columns=("Step", "From", "Amount"),
        rows=(
            (
                "Gains of the year",
                "Sales on the book-entry account",
                money(float(tax.realized_gains_eur)),
            ),
            (
                "Losses of the year",
                "Sales on the book-entry account",
                money(float(tax.realized_losses_eur)),
            ),
            (
                "Taxable income",
                "Gains, deductible losses, and the taxable part of dividends",
                money(float(tax.taxable_income_eur)),
            ),
            (
                f"Tax at {basic:.0%}",
                f"On {money(float(tax.basic_base_eur))}",
                money(float(tax.tax_on_basic_eur)),
            ),
            (
                f"Tax at {upper:.0%}",
                f"On {money(float(tax.surtax_base_eur))}",
                money(float(tax.tax_on_surtax_eur)),
            ),
            (
                "Foreign tax credit",
                "Tax withheld from dividends, limited to the Finnish tax",
                money(-float(tax.foreign_credit_eur)),
            ),
        ),
        total=("Tax after credit", "", money(float(counted))),
        check=_check(same),
        matches=same,
        sources=(
            "Sales and dividends: your transactions file, with the rate of each row.",
            "Rates and limits: the Finnish rules for 2026 in the code.",
        ),
        notes=(
            "The Tax page shows each sale with its cost.",
            "This is a sketch, not tax advice.",
        ),
    )


def _same(counted: float, shown: float) -> bool:
    return math.isclose(counted, shown, rel_tol=1e-9, abs_tol=1e-6)


def _check(same: bool) -> str:
    if same:
        return "The rows were added up again, and they give the same figure."
    return "The rows were added up again, and they do not give the same figure. This is a bug."


def _sources(paths: WebPaths) -> tuple[str, ...]:
    trades = holdings_from_trades(paths)
    live = dashboard_market(paths) == "yfinance"
    return (
        "Units and cost: "
        + ("the open lots of your transactions." if trades else "your holdings file."),
        "Prices and euro rates: "
        + ("Yahoo Finance, saved on this machine." if live else "the example files.")
        + " A manual price is one you entered.",
        "Cash: your holdings file.",
    )
