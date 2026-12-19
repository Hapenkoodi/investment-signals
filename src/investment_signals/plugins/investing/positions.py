"""Holdings computed from the transaction file.

With a full trade history, the portfolio file only has to say how to price a
holding: its ticker, name, currency, instrument, ISIN, and any manual price.
How many units are held, and at what euro cost, follow from the trades: the
open FIFO lots that ``fi_tax`` leaves after the last row.

``reconcile`` lists where the two disagree, and ``from_transactions`` builds
the portfolio the brief and the dashboard use when the owner turns
``holdings_from_transactions`` on. Without trades, nothing changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import Holding, Portfolio

# A share count this close to zero is a rounding remainder, not a position.
_DUST = Decimal("0.000001")
# Two counts this close, or two costs within a euro (a portfolio typed in whole euros),
# are the same for reconciliation.
_SHARES_TOLERANCE = 0.0001
_COST_TOLERANCE = 1.00


@dataclass(frozen=True)
class Position:
    """Units and euro cost left in the open lots of one ticker, all accounts."""

    ticker: str
    shares: Decimal
    cost_eur: Decimal
    instrument: str
    first_acquired: date


@dataclass(frozen=True)
class Difference:
    """One ticker where the portfolio file and the trades disagree."""

    ticker: str
    kind: str  # "shares", "cost", "only_portfolio", "only_trades", "sold"
    portfolio_shares: float | None
    trade_shares: float | None
    portfolio_cost: float | None
    trade_cost: float | None

    def describe(self) -> str:
        if self.kind == "only_trades":
            return f"{self.ticker}: {self.trade_shares:g} units in the trades, not in the portfolio"
        if self.kind == "only_portfolio":
            return f"{self.ticker}: in the portfolio, no trades for it"
        if self.kind == "sold":
            return (
                f"{self.ticker}: {self.portfolio_shares:g} units in the portfolio, "
                "all sold in the trades"
            )
        if self.kind == "shares":
            return (
                f"{self.ticker}: {self.portfolio_shares:g} units in the portfolio, "
                f"{self.trade_shares:g} in the trades"
            )
        return (
            f"{self.ticker}: cost {self.portfolio_cost:,.2f} EUR in the portfolio, "
            f"{self.trade_cost:,.2f} EUR in the trades"
        )


def positions(transactions: list[Transaction]) -> dict[str, Position]:
    """Open units and euro cost per ticker after every row has been applied."""

    report = calculate_taxes(transactions)
    instruments = {row.ticker.strip().upper(): row.instrument for row in transactions}
    totals: dict[str, list[Decimal]] = {}
    first: dict[str, date] = {}
    for (_account, ticker), lots in report.open_lots.items():
        for lot in lots:
            if lot.quantity <= 0:
                continue
            shares, cost = totals.setdefault(ticker, [Decimal("0"), Decimal("0")])
            totals[ticker] = [shares + lot.quantity, cost + lot.cost_eur]
            first[ticker] = min(first.get(ticker, lot.acquired_on), lot.acquired_on)
    return {
        ticker: Position(
            ticker=ticker,
            shares=shares,
            cost_eur=cost,
            instrument=instruments.get(ticker, "stock"),
            first_acquired=first[ticker],
        )
        for ticker, (shares, cost) in sorted(totals.items())
        if shares > _DUST
    }


def traded_tickers(transactions: list[Transaction]) -> set[str]:
    return {row.ticker.strip().upper() for row in transactions if row.action in {"buy", "sell"}}


def reconcile(portfolio: Portfolio, transactions: list[Transaction]) -> list[Difference]:
    """Where the portfolio file and the trades disagree, sorted by ticker."""

    open_positions = positions(transactions)
    traded = traded_tickers(transactions)
    out: list[Difference] = []
    seen: set[str] = set()
    for holding in portfolio.holdings:
        key = holding.ticker.strip().upper()
        seen.add(key)
        found = open_positions.get(key)
        if found is None:
            kind = "sold" if key in traded else "only_portfolio"
            out.append(Difference(key, kind, holding.shares, None, holding.cost_basis_eur, None))
            continue
        trade_shares = float(found.shares)
        trade_cost = float(found.cost_eur)
        if abs(holding.shares - trade_shares) > _SHARES_TOLERANCE:
            kind = "shares"
        elif abs(holding.cost_basis_eur - trade_cost) > _COST_TOLERANCE:
            kind = "cost"
        else:
            continue
        out.append(
            Difference(key, kind, holding.shares, trade_shares, holding.cost_basis_eur, trade_cost)
        )
    for key, found in open_positions.items():
        if key not in seen:
            out.append(
                Difference(
                    key, "only_trades", None, float(found.shares), None, float(found.cost_eur)
                )
            )
    return sorted(out, key=lambda item: item.ticker)


def from_transactions(portfolio: Portfolio, transactions: list[Transaction]) -> Portfolio:
    """The portfolio with units and cost taken from the trades.

    A holding with trades gets the open units and euro cost of its lots, and a
    holding sold out in the trades is dropped. A holding with no trades at all
    keeps its own numbers, because it may be held somewhere the trades do not
    cover. A ticker with open lots and no holding is added under its own key,
    priced in euros, so it is not silently left out of the value.
    """

    if not transactions:
        return portfolio
    open_positions = positions(transactions)
    traded = traded_tickers(transactions)
    holdings: list[Holding] = []
    seen: set[str] = set()
    for holding in portfolio.holdings:
        key = holding.ticker.strip().upper()
        seen.add(key)
        found = open_positions.get(key)
        if found is None:
            if key not in traded:
                holdings.append(holding)
            continue
        holdings.append(
            Holding(
                ticker=holding.ticker,
                name=holding.name,
                shares=float(found.shares),
                currency=holding.currency,
                cost_basis_eur=float(found.cost_eur),
                account=holding.account,
                instrument=holding.instrument,
                isin=holding.isin,
                price_eur=holding.price_eur,
                price_date=holding.price_date,
                ongoing_charge_pct=holding.ongoing_charge_pct,
                ongoing_charge_date=holding.ongoing_charge_date,
                sector_weights=holding.sector_weights,
                country_weights=holding.country_weights,
                allocation_date=holding.allocation_date,
                annual_dividend=holding.annual_dividend,
                dividend_date=holding.dividend_date,
            )
        )
    for key, found in open_positions.items():
        if key in seen:
            continue
        holdings.append(
            Holding(
                ticker=key,
                name=key,
                shares=float(found.shares),
                currency="EUR",
                cost_basis_eur=float(found.cost_eur),
                account="arvo-osuustili",
                instrument=found.instrument,
            )
        )
    return Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=holdings,
    )


def read_trades(path: Path | None) -> list[Transaction]:
    """The trades in ``path``, or none when the file is missing or unreadable."""

    if path is None or not path.exists():
        return []
    try:
        return load_transactions(path)
    except TaxInputError:
        return []
