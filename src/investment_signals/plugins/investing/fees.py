"""Ongoing charges for funds and ETFs, and the euro cost of those charges.

A charge is a fraction of the current value, so 0.002 is 0.20 percent a year.
The price source wins when it has a figure. A manual percent on the holding
is used only when the source has none. A missing charge stays blank. The
annual euro amount is the current euro value times the charge. It is an
estimate from today's value, not a bill.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from investment_signals.plugins.investing.models import Holding

# A source figure above this is treated as missing. Ongoing charges on
# ordinary funds and ETFs sit well below 10 percent.
_MAX_RATIO = 0.10


@dataclass(frozen=True)
class Charge:
    """One ongoing charge. ``ratio`` is a fraction, or None when unknown."""

    ratio: float | None
    source: str
    as_of: date | None


@dataclass(frozen=True)
class FundCost:
    """One fund or ETF, with the annual euro cost when both inputs exist."""

    ticker: str
    name: str
    charge: Charge
    value_eur: float | None
    annual_eur: float | None


@dataclass(frozen=True)
class FundCosts:
    """The fund and ETF rows, and the sum of the rows that have a cost."""

    rows: tuple[FundCost, ...]
    annual_eur: float | None
    missing: int


def plausible_ratio(value: object) -> float | None:
    """A source charge as a fraction, or None when the value is not usable.

    Yahoo's annual report expense ratio is a fraction: 0.0004 is 0.04 percent.
    A value above 1 is rejected rather than guessed into a percent.
    """

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", ".")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if number != number or number < 0 or number > _MAX_RATIO:
        return None
    return number


def expense_ratio_from_info(info: dict[str, object]) -> float | None:
    """Read an ongoing charge out of a yfinance info dict, if one is present."""

    direct = plausible_ratio(info.get("annualReportExpenseRatio"))
    if direct is not None:
        return direct
    nested = info.get("feesExpensesInvestment")
    if isinstance(nested, dict):
        raw = nested.get("annualReportExpenseRatio")
        if isinstance(raw, dict):
            raw = raw.get("raw")
        return plausible_ratio(raw)
    return None


def source_charge(market: object, ticker: str) -> Charge:
    """The charge the market adapter has, or a blank charge."""

    reader = getattr(market, "expense_ratio", None)
    if not callable(reader):
        return Charge(None, "", None)
    found = reader(ticker)
    if not isinstance(found, Charge) or found.ratio is None:
        return Charge(None, "", None)
    ratio = plausible_ratio(found.ratio)
    if ratio is None:
        return Charge(None, "", None)
    return Charge(ratio, found.source, found.as_of)


def resolve_charge(holding: Holding, market: object) -> Charge:
    """Price-source charge first, then the manual percent, otherwise blank."""

    sourced = source_charge(market, holding.ticker)
    if sourced.ratio is not None:
        return sourced
    if holding.ongoing_charge_pct is None or holding.ongoing_charge_date is None:
        return Charge(None, "", None)
    ratio = plausible_ratio(holding.ongoing_charge_pct / 100.0)
    if ratio is None:
        return Charge(None, "", None)
    return Charge(ratio, "Manual", holding.ongoing_charge_date)


def annual_cost_eur(value_eur: float, ratio: float) -> float:
    """Euro cost of one year of the ongoing charge at the current value."""

    return value_eur * ratio


def fund_costs(
    holdings: list[Holding],
    values_eur: dict[str, float],
    market: object,
) -> FundCosts:
    """Charges and annual euro costs for every fund and ETF in ``holdings``."""

    rows: list[FundCost] = []
    total = 0.0
    priced = 0
    missing = 0
    for holding in holdings:
        if holding.instrument not in {"etf", "fund"}:
            continue
        charge = resolve_charge(holding, market)
        value = values_eur.get(holding.ticker)
        annual = None
        if charge.ratio is None:
            missing += 1
        elif value is not None:
            annual = annual_cost_eur(value, charge.ratio)
            total += annual
            priced += 1
        rows.append(
            FundCost(
                ticker=holding.ticker,
                name=holding.name,
                charge=charge,
                value_eur=value,
                annual_eur=annual,
            )
        )
    return FundCosts(
        rows=tuple(rows),
        annual_eur=total if priced else None,
        missing=missing,
    )
