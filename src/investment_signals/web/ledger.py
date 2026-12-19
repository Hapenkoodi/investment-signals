"""Read and write the private portfolio and transaction files."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from fi_tax.io import COLUMNS
from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio

Account = Literal["arvo-osuustili", "osakesaastotili"]
Currency = Literal["EUR", "USD", "SEK"]
TradeAction = Literal["buy", "sell", "dividend"]


def clean_ticker(value: str) -> str:
    token = value.strip().upper()
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
    if not token or any(char not in allowed for char in token):
        raise ValueError("A ticker may contain only letters, numbers, a dot, and a hyphen.")
    return token


class FormError(ValueError):
    """A form the user can correct."""


class HoldingForm(BaseModel):
    """One position edited in the browser."""

    ticker: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=80)
    shares: float = Field(gt=0)
    currency: Currency
    cost_basis_eur: float = Field(ge=0)
    account: Account
    instrument: Literal["stock", "etf", "fund"] = "stock"
    isin: str = ""
    price_eur: float | None = None
    price_date: date | None = None
    ongoing_charge_pct: float | None = None
    ongoing_charge_date: date | None = None
    sector_weights: tuple[tuple[str, float], ...] = ()
    country_weights: tuple[tuple[str, float], ...] = ()
    allocation_date: date | None = None
    annual_dividend: float | None = None
    dividend_date: date | None = None

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, value: str) -> str:
        return clean_ticker(value)

    @model_validator(mode="after")
    def _price_pair(self) -> Self:
        if (self.price_eur is None) != (self.price_date is None):
            raise ValueError("A manual price and its date are entered together.")
        if (self.ongoing_charge_pct is None) != (self.ongoing_charge_date is None):
            raise ValueError("A manual ongoing charge and its date are entered together.")
        if self.ongoing_charge_pct is not None and not 0 <= self.ongoing_charge_pct <= 10:
            raise ValueError("An ongoing charge is a percent from 0 to 10.")
        has_split = bool(self.sector_weights or self.country_weights)
        if has_split != (self.allocation_date is not None):
            raise ValueError("A sector or country split and its date are entered together.")
        if (self.annual_dividend is None) != (self.dividend_date is None):
            raise ValueError("A manual annual dividend and its date are entered together.")
        if self.annual_dividend is not None and self.annual_dividend < 0:
            raise ValueError("An annual dividend cannot be negative.")
        return self

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        text = " ".join(value.split())
        if not text:
            raise ValueError("A name is required.")
        return text


class TradeForm(BaseModel):
    """A buy, sell, or dividend appended to the local CSV."""

    trade_date: date
    ticker: str = Field(min_length=1, max_length=16)
    action: TradeAction
    account: Account
    quantity: Decimal = Field(ge=0)
    unit_price: Decimal | None = None
    gross_amount: Decimal | None = None
    currency: Currency
    fee: Decimal = Field(default=Decimal("0"), ge=0)
    fx_rate_to_eur: Decimal = Field(gt=0)
    instrument: Literal["stock", "etf", "fund"] = "stock"

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, value: str) -> str:
        return clean_ticker(value)


def explain(exc: ValidationError) -> str:
    """First validation message, for the form."""

    errors = exc.errors()
    if not errors:
        return "Check the form."
    message = errors[0].get("msg", "Check the form.")
    return str(message).removeprefix("Value error, ")


def add_holding(path: Path, form: HoldingForm, *, cash_eur: float | None = None) -> Portfolio:
    portfolio = load_portfolio(path)
    if any(item.ticker == form.ticker for item in portfolio.holdings):
        raise FormError(f"{form.ticker} is already in the portfolio.")
    holdings = [*portfolio.holdings, _holding(form)]
    updated = _with(portfolio, holdings, cash_eur)
    save_portfolio(path, updated)
    return updated


def update_holding(
    path: Path,
    ticker: str,
    form: HoldingForm,
    *,
    cash_eur: float | None = None,
) -> Portfolio:
    portfolio = load_portfolio(path)
    key = ticker.strip().upper()
    if not any(item.ticker == key for item in portfolio.holdings):
        raise FormError(f"{key} is not in the portfolio.")
    if form.ticker != key and any(item.ticker == form.ticker for item in portfolio.holdings):
        raise FormError(f"{form.ticker} is already in the portfolio.")
    holdings = [_holding(form) if item.ticker == key else item for item in portfolio.holdings]
    updated = _with(portfolio, holdings, cash_eur)
    save_portfolio(path, updated)
    return updated


def delete_holding(path: Path, ticker: str) -> Portfolio:
    portfolio = load_portfolio(path)
    key = ticker.strip().upper()
    holdings = [item for item in portfolio.holdings if item.ticker != key]
    if len(holdings) == len(portfolio.holdings):
        raise FormError(f"{key} is not in the portfolio.")
    if not holdings:
        raise FormError("The portfolio must keep at least one holding.")
    updated = _with(portfolio, holdings, None)
    save_portfolio(path, updated)
    return updated


def update_cash(path: Path, cash_eur: float) -> Portfolio:
    if cash_eur < 0:
        raise FormError("Cash cannot be negative.")
    portfolio = load_portfolio(path)
    updated = _with(portfolio, list(portfolio.holdings), cash_eur)
    save_portfolio(path, updated)
    return updated


def append_trade(path: Path, form: TradeForm, *, notes: str = "") -> Transaction:
    payload: dict[str, object] = {
        "trade_date": form.trade_date,
        "account": form.account,
        "ticker": form.ticker,
        "action": form.action,
        "quantity": form.quantity,
        "unit_price": form.unit_price,
        "gross_amount": form.gross_amount,
        "currency": form.currency,
        "fee": form.fee,
        "fx_rate_to_eur": form.fx_rate_to_eur,
        "withholding_tax": Decimal("0"),
        "notes": notes,
        "listed": True,
        "instrument": form.instrument,
    }
    try:
        trade = Transaction.model_validate(payload)
    except ValidationError as exc:
        raise FormError(explain(exc)) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow(_csv_row(trade))
    return trade


def _holding(form: HoldingForm) -> Holding:
    return Holding(
        ticker=form.ticker,
        name=form.name,
        shares=form.shares,
        currency=form.currency,
        cost_basis_eur=form.cost_basis_eur,
        account=form.account,
        instrument=form.instrument,
        isin=form.isin,
        price_eur=form.price_eur,
        price_date=form.price_date,
        ongoing_charge_pct=form.ongoing_charge_pct,
        ongoing_charge_date=form.ongoing_charge_date,
        sector_weights=form.sector_weights,
        country_weights=form.country_weights,
        allocation_date=form.allocation_date,
        annual_dividend=form.annual_dividend,
        dividend_date=form.dividend_date,
    )


def _with(portfolio: Portfolio, holdings: list[Holding], cash_eur: float | None) -> Portfolio:
    return Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur if cash_eur is None else cash_eur,
        holdings=holdings,
    )


def _csv_row(trade: Transaction) -> dict[str, str]:
    def decimal(value: Decimal | None) -> str:
        if value is None:
            return ""
        return format(value, "f")

    return {
        "trade_date": trade.trade_date.isoformat(),
        "account": trade.account,
        "ticker": trade.ticker,
        "action": trade.action,
        "quantity": decimal(trade.quantity),
        "unit_price": decimal(trade.unit_price),
        "gross_amount": decimal(trade.gross_amount),
        "currency": trade.currency,
        "fee": decimal(trade.fee),
        "fx_rate_to_eur": decimal(trade.fx_rate_to_eur),
        "withholding_tax": decimal(trade.withholding_tax),
        "account_value_eur": decimal(trade.account_value_eur),
        "net_deposits_eur": decimal(trade.net_deposits_eur),
        "notes": trade.notes,
        "listed": "true" if trade.listed else "false",
        "instrument": trade.instrument,
    }
