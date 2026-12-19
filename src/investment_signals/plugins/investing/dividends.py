"""Expected dividends for the next 12 months.

The annual amount per share comes from the price source when that source has
one. A manual amount on the holding is used only when the source has none.
A missing amount stays blank and is left out of the totals. The euro figures
are an estimate: shares times the annual amount, converted at the latest euro
rate. A listed share is 85 percent taxable. An ETF distribution and a fund
profit share are 100 percent taxable. The after-tax figure subtracts the
30 percent basic rate from that taxable share. It does not apply the
34 percent bracket, foreign withholding, or a payment calendar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fi_tax.models import is_equity_savings_account
from fi_tax.rates import RATES_2026, money
from investment_signals.plugins.investing.models import Holding

# A source amount above this, in the listing currency per share, is treated
# as missing rather than used as a forecast.
_MAX_PER_SHARE = 10_000.0


@dataclass(frozen=True)
class DividendQuote:
    """One annual dividend per share. ``per_share`` is None when unknown."""

    per_share: float | None
    source: str
    as_of: date | None


@dataclass(frozen=True)
class DividendRow:
    """One holding's 12-month dividend estimate."""

    ticker: str
    name: str
    quote: DividendQuote
    rule: str
    gross_eur: float | None
    taxable_eur: float | None
    after_tax_eur: float | None


@dataclass(frozen=True)
class DividendForecast:
    """The holding rows, and the sums of the rows that have an amount."""

    rows: tuple[DividendRow, ...]
    gross_eur: float | None
    after_tax_eur: float | None
    missing: int


def plausible_dividend(value: object) -> float | None:
    """An annual dividend per share, or None when the value is not usable."""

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
    if number != number or number < 0 or number > _MAX_PER_SHARE:
        return None
    return number


def dividend_rate_from_info(info: dict[str, object]) -> float | None:
    """Read an annual dividend per share out of a yfinance info dict."""

    for key in ("dividendRate", "trailingAnnualDividendRate"):
        found = plausible_dividend(info.get(key))
        if found is not None:
            return found
    return None


def source_quote(market: object, ticker: str) -> DividendQuote:
    """The annual dividend the market adapter has, or a blank quote."""

    reader = getattr(market, "dividend_rate", None)
    if not callable(reader):
        return DividendQuote(None, "", None)
    found = reader(ticker)
    if not isinstance(found, DividendQuote) or found.per_share is None:
        return DividendQuote(None, "", None)
    amount = plausible_dividend(found.per_share)
    if amount is None:
        return DividendQuote(None, "", None)
    return DividendQuote(amount, found.source, found.as_of)


def resolve_quote(holding: Holding, market: object) -> DividendQuote:
    """Price-source dividend first, then the manual amount, otherwise blank."""

    sourced = source_quote(market, holding.ticker)
    if sourced.per_share is not None:
        return sourced
    if holding.annual_dividend is None or holding.dividend_date is None:
        return DividendQuote(None, "", None)
    amount = plausible_dividend(holding.annual_dividend)
    if amount is None:
        return DividendQuote(None, "", None)
    return DividendQuote(amount, "Manual", holding.dividend_date)


def taxable_fraction(holding: Holding) -> tuple[Decimal, str]:
    """The taxable share of one expected payment, and the rule label."""

    if is_equity_savings_account(holding.account):
        return Decimal("0"), "Equity savings account"
    if holding.instrument in {"etf", "fund"}:
        return Decimal("1"), "100%"
    return RATES_2026.listed_dividend_taxable_fraction, "85%"


def forecast_row(
    holding: Holding,
    quote: DividendQuote,
    fx_to_eur: float | None,
) -> DividendRow:
    """Gross, taxable, and after-tax euros for one holding, or blanks."""

    fraction, rule = taxable_fraction(holding)
    if quote.per_share is None or fx_to_eur is None or fx_to_eur <= 0:
        return DividendRow(
            ticker=holding.ticker,
            name=holding.name,
            quote=quote,
            rule=rule if quote.per_share is not None else "",
            gross_eur=None,
            taxable_eur=None,
            after_tax_eur=None,
        )
    gross = money(
        Decimal(str(holding.shares)) * Decimal(str(quote.per_share)) * Decimal(str(fx_to_eur))
    )
    taxable = money(gross * fraction)
    tax = money(taxable * RATES_2026.basic_rate)
    after_tax = money(gross - tax)
    return DividendRow(
        ticker=holding.ticker,
        name=holding.name,
        quote=quote,
        rule=rule,
        gross_eur=float(gross),
        taxable_eur=float(taxable),
        after_tax_eur=float(after_tax),
    )


def dividend_forecast(
    holdings: list[Holding],
    fx_to_eur: dict[str, float],
    market: object,
) -> DividendForecast:
    """Next-12-month dividend estimates for every holding."""

    rows: list[DividendRow] = []
    gross_total = Decimal("0")
    after_total = Decimal("0")
    priced = 0
    missing = 0
    for holding in holdings:
        quote = resolve_quote(holding, market)
        row = forecast_row(holding, quote, fx_to_eur.get(holding.ticker))
        if row.gross_eur is None:
            missing += 1
        else:
            gross_total += Decimal(str(row.gross_eur))
            after_total += Decimal(str(row.after_tax_eur))
            priced += 1
        rows.append(row)
    return DividendForecast(
        rows=tuple(rows),
        gross_eur=float(money(gross_total)) if priced else None,
        after_tax_eur=float(money(after_total)) if priced else None,
        missing=missing,
    )
