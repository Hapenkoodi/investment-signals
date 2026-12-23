"""How much of the portfolio is priced in other currencies than the euro.

The shares are of the whole portfolio, cash included, because a rate moves only
the part that is not in euros. The effect is arithmetic: a holding loses as many
percent of its euro value as its currency loses against the euro, when its own
price stays the same. It is not a forecast of the rate, and the model is not asked.

A currency is the one the holding is priced in. A fund priced in euros can own
companies in other currencies, or be hedged. That is not known, so it is not
guessed: the share of such funds is told apart.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta

from investment_signals.plugins.investing.models import FxBar, Holding, HoldingSnapshot

BASE = "EUR"
FALL = 0.10

_YEAR = timedelta(days=365)


@dataclass(frozen=True)
class CurrencyShare:
    """One currency. ``effect_eur`` is the change when it falls by ``FALL`` against the euro."""

    currency: str
    value_eur: float
    share: float
    effect_eur: float
    effect: float
    rate_change: float | None


@dataclass(frozen=True)
class CurrencyRisk:
    """The other currencies, the largest first, and their sum. Fractions of the portfolio."""

    rows: tuple[CurrencyShare, ...] = ()
    share: float = 0.0
    effect_eur: float = 0.0
    effect: float = 0.0
    euro_funds: float = 0.0


def currency_risk(
    snapshots: Sequence[HoldingSnapshot],
    holdings: Sequence[Holding],
    cash_eur: float,
    fx: Mapping[str, Sequence[FxBar]],
) -> CurrencyRisk:
    """Group the holdings by currency. The cash of a portfolio is always in euros."""

    total = sum(item.market_value_eur for item in snapshots) + cash_eur
    if total <= 0:
        return CurrencyRisk()
    by_ticker = {holding.ticker: holding for holding in holdings}
    values: dict[str, float] = {}
    euro_funds = 0.0
    for item in snapshots:
        holding = by_ticker[item.ticker]
        if holding.currency != BASE:
            values[holding.currency] = values.get(holding.currency, 0.0) + item.market_value_eur
        elif holding.instrument in {"etf", "fund"}:
            euro_funds += item.market_value_eur
    rows = tuple(
        CurrencyShare(
            currency=code,
            value_eur=value,
            share=value / total,
            effect_eur=-value * FALL,
            effect=-value / total * FALL,
            rate_change=year_change(fx.get(code, ())),
        )
        for code, value in sorted(values.items(), key=lambda item: (-item[1], item[0]))
    )
    return CurrencyRisk(
        rows=rows,
        share=sum(row.share for row in rows),
        effect_eur=sum(row.effect_eur for row in rows),
        effect=sum(row.effect for row in rows),
        euro_funds=euro_funds / total,
    )


def year_change(bars: Sequence[FxBar]) -> float | None:
    """The change of a rate in twelve months. None when the saved rates are shorter."""

    if not bars:
        return None
    start = bars[-1].date - _YEAR
    before = [bar.eur_per_unit for bar in bars if bar.date <= start]
    return bars[-1].eur_per_unit / before[-1] - 1.0 if before and before[-1] > 0 else None
