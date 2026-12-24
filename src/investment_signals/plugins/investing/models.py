"""Types for the investing plugin, including the model output schemas."""

from datetime import date
from typing import Self

from pydantic import BaseModel, Field, field_validator, model_validator

from investment_signals.core.citations import Claim


def _as_claims(value: object) -> object:
    """A plain text is a claim without a source, so the source check decides about it."""

    if not isinstance(value, list):
        return value
    return [{"text": item} if isinstance(item, str) else item for item in value]


class SectionCommentary(BaseModel):
    """Qualitative prose with sources. Figures are rejected by the guardrail."""

    headline: str
    paragraphs: list[Claim] = Field(min_length=1)

    _read_text = field_validator("paragraphs", mode="before")(_as_claims)

    @model_validator(mode="after")
    def _not_blank(self) -> Self:
        if not self.headline.strip() or any(not item.text.strip() for item in self.paragraphs):
            raise ValueError("commentary text is empty")
        return self

    def prose(self) -> str:
        return "\n".join([self.headline, *(item.text for item in self.paragraphs)])

    def claims(self) -> list[Claim]:
        return self.paragraphs

    def with_claims(self, claims: list[Claim]) -> Self:
        return self.model_copy(update={"paragraphs": claims})


class CoordinatorDraft(BaseModel):
    """The coordinator's summary and reading list. Not a trade instruction."""

    headline: str
    summary: list[Claim] = Field(min_length=1)
    actions: list[str] = Field(min_length=1)

    _read_text = field_validator("summary", mode="before")(_as_claims)

    @model_validator(mode="after")
    def _not_blank(self) -> Self:
        texts = [self.headline, *(item.text for item in self.summary), *self.actions]
        if any(not item.strip() for item in texts):
            raise ValueError("coordinator text is empty")
        return self

    def prose(self) -> str:
        return "\n".join([self.headline, *(item.text for item in self.summary), *self.actions])

    def claims(self) -> list[Claim]:
        return self.summary

    def with_claims(self, claims: list[Claim]) -> Self:
        return self.model_copy(update={"summary": claims})


class Holding:
    """One open position. ``cost_basis_eur`` is the position's euro cost.

    ``instrument`` is ``stock`` when the file omits it. ``price_eur`` is a
    manual euro unit price for a fund that has no exchange ticker.
    ``ongoing_charge_pct`` is a manual ongoing charge in percent, used only
    when the price source has no charge. 0.20 means 0.20 percent a year.
    ``annual_dividend`` is a manual annual dividend per share in the listing
    currency, used only when the price source has no dividend amount.
    """

    def __init__(
        self,
        *,
        ticker: str,
        name: str,
        shares: float,
        currency: str,
        cost_basis_eur: float,
        account: str,
        instrument: str = "stock",
        isin: str = "",
        price_eur: float | None = None,
        price_date: date | None = None,
        ongoing_charge_pct: float | None = None,
        ongoing_charge_date: date | None = None,
        sector_weights: tuple[tuple[str, float], ...] = (),
        country_weights: tuple[tuple[str, float], ...] = (),
        allocation_date: date | None = None,
        annual_dividend: float | None = None,
        dividend_date: date | None = None,
    ) -> None:
        self.ticker = ticker
        self.name = name
        self.shares = shares
        self.currency = currency
        self.cost_basis_eur = cost_basis_eur
        self.account = account
        self.instrument = instrument
        self.isin = isin
        self.price_eur = price_eur
        self.price_date = price_date
        self.ongoing_charge_pct = ongoing_charge_pct
        self.ongoing_charge_date = ongoing_charge_date
        self.sector_weights = sector_weights
        self.country_weights = country_weights
        self.allocation_date = allocation_date
        self.annual_dividend = annual_dividend
        self.dividend_date = dividend_date


class Portfolio:
    """A personal portfolio. v0.1 reports in euros."""

    def __init__(
        self,
        *,
        name: str,
        base_currency: str,
        cash_eur: float,
        holdings: list[Holding],
    ) -> None:
        self.name = name
        self.base_currency = base_currency
        self.cash_eur = cash_eur
        self.holdings = holdings


class Bar:
    """A closing price in the listing currency."""

    def __init__(self, day: date, close: float) -> None:
        self.date = day
        self.close = close


class FxBar:
    """Euros per one unit of a foreign currency."""

    def __init__(self, day: date, eur_per_unit: float) -> None:
        self.date = day
        self.eur_per_unit = eur_per_unit


class Fundamentals:
    """Adapter figures. None means the adapter did not provide a value."""

    def __init__(
        self,
        *,
        ticker: str,
        name: str,
        sector: str,
        trailing_pe: float | None,
        dividend_yield: float | None,
        market_cap: float | None,
        currency: str,
        country: str = "",
    ) -> None:
        self.ticker = ticker
        self.name = name
        self.sector = sector
        self.trailing_pe = trailing_pe
        self.dividend_yield = dividend_yield
        self.market_cap = market_cap
        self.currency = currency
        self.country = country


class PolicyRate:
    """A reference rate. ``rate`` is a fraction, so 0.02 means two percent."""

    def __init__(
        self,
        *,
        name: str,
        rate: float | None,
        as_of: date | None,
        source: str,
    ) -> None:
        self.name = name
        self.rate = rate
        self.as_of = as_of
        self.source = source


class Alert:
    """A rule result. The message is rendered by code and may contain figures."""

    def __init__(self, code: str, severity: str, message: str) -> None:
        self.code = code
        self.severity = severity
        self.message = message


class HoldingSnapshot:
    """One position marked to the last price in the window."""

    def __init__(
        self,
        *,
        ticker: str,
        name: str,
        shares: float,
        currency: str,
        price: float,
        fx_to_eur: float,
        market_value_eur: float,
        cost_basis_eur: float,
        unrealized_pnl_eur: float,
        unrealized_return: float | None,
        weight: float,
        sector: str,
    ) -> None:
        self.ticker = ticker
        self.name = name
        self.shares = shares
        self.currency = currency
        self.price = price
        self.fx_to_eur = fx_to_eur
        self.market_value_eur = market_value_eur
        self.cost_basis_eur = cost_basis_eur
        self.unrealized_pnl_eur = unrealized_pnl_eur
        self.unrealized_return = unrealized_return
        self.weight = weight
        self.sector = sector


class RiskReport:
    """Deterministic portfolio statistics for one price window."""

    def __init__(
        self,
        *,
        as_of: date,
        window_start: date,
        holdings: list[HoldingSnapshot],
        cash_eur: float,
        total_value_eur: float,
        holdings_value_eur: float,
        window_return: float,
        volatility_annual: float | None,
        max_drawdown: float,
        hhi: float,
        largest_weight: float,
        largest_ticker: str,
        sector_weights: list[tuple[str, float]],
        alerts: list[Alert],
        country_weights: list[tuple[str, float]] | None = None,
    ) -> None:
        self.as_of = as_of
        self.window_start = window_start
        self.holdings = holdings
        self.cash_eur = cash_eur
        self.total_value_eur = total_value_eur
        self.holdings_value_eur = holdings_value_eur
        self.window_return = window_return
        self.volatility_annual = volatility_annual
        self.max_drawdown = max_drawdown
        self.hhi = hhi
        self.largest_weight = largest_weight
        self.largest_ticker = largest_ticker
        self.sector_weights = sector_weights
        self.alerts = alerts
        self.country_weights = country_weights or []
