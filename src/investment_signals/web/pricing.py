"""Link a holding to a market ticker, or save its manual euro prices.

A Nordnet import leaves a security it cannot map keyed by ISIN, both in the
transactions and, with holdings from transactions, on the dashboard. Linking
renames the holding and its trades in the same step: a holding under a ticker
with its trades under an ISIN would lose its cost and its tax lots.

Everything is checked before anything is written. No function here calls the
network; the background refresh finds the new ticker's price.
"""

from __future__ import annotations

import csv
import io
import math
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction, is_equity_savings_account
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import looks_like_isin
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio
from investment_signals.plugins.investing.positions import Position, positions
from investment_signals.web.ledger import FormError, clean_ticker

CURRENCIES = ("EUR", "USD", "SEK")
_MAX_TICKER = 16
_MAX_NAME = 80


class CombineError(FormError):
    """The ticker is already in use, so linking would combine two positions."""


@dataclass(frozen=True)
class PriceEntry:
    """One row of the price form, as typed."""

    key: str
    price: str
    day: str


class PriceErrors(FormError):
    """Prices that cannot be saved. ``rows`` has the key and the reason of each."""

    def __init__(self, rows: list[tuple[str, str]]) -> None:
        super().__init__("Nothing was saved. " + " ".join(f"{key}: {text}" for key, text in rows))
        self.rows = rows


def link_ticker(
    portfolio_path: Path,
    transactions_path: Path,
    key: str,
    ticker: str,
    currency: str,
    *,
    name: str = "",
    combine: bool = False,
) -> str:
    """Move the position ``key`` to ``ticker`` in both files. Returns the ticker."""

    source = key.strip().upper()
    target = _market_ticker(ticker)
    if currency not in CURRENCIES:
        raise FormError("Choose EUR, USD, or SEK.")
    if target == source:
        raise FormError(f"{target} is already the ticker of this holding.")
    portfolio = load_portfolio(portfolio_path)
    trades = _trades(transactions_path)
    held = _find(portfolio, source)
    other = _find(portfolio, target)
    isin = _isin(held, source)
    owner = _with_isin(portfolio, isin, besides=source)
    if owner is not None and owner is not other:
        raise FormError(f"{owner.ticker} already has the ISIN {isin}. Use that ticker.")

    if held is not None:
        if other is not None:
            raise FormError(
                f"{target} is already another holding. Remove one of the two on the Holdings page."
            )
        holdings = [
            _changed(
                item,
                ticker=target,
                currency=currency,
                isin=isin,
                **_kept_price(item, portfolio_path),
            )
            if item is held
            else item
            for item in portfolio.holdings
        ]
    else:
        found = _open_position(trades, source)
        if other is None:
            made = _from_position(found, trades, target, name or source, currency, isin)
            holdings = [*portfolio.holdings, made]
        else:
            if other.isin and isin and other.isin.strip().upper() != isin:
                raise FormError(f"{target} has another ISIN, {other.isin}.")
            holdings = [
                _changed(item, isin=item.isin or isin) if item is other else item
                for item in portfolio.holdings
            ]

    same_security = other is not None and bool(isin) and owner is other
    in_use = other is not None or any(_key(row) == target for row in trades)
    if in_use and not same_security and not combine:
        raise CombineError(
            f"{target} is already in your holdings or trades. Tick the box to combine the "
            "two if they are the same security. Their purchases then share one sale order for tax."
        )

    moved = {source, isin} - {"", target}
    affected = any(_key(row) in moved for row in trades)
    renamed = _renamed_trades(transactions_path, moved, target) if affected else None
    _save(portfolio_path, _with_holdings(portfolio, holdings), transactions_path, renamed, trades)
    return target


def save_manual_prices(
    portfolio_path: Path,
    transactions_path: Path,
    entries: Sequence[PriceEntry],
    *,
    today: date | None = None,
    dry_run: bool = False,
) -> int:
    """Save the changed prices, all or none. Returns how many were changed, or would be."""

    limit = today or date.today()
    portfolio = load_portfolio(portfolio_path)
    book = load_manual_prices(manual_prices_path(portfolio_path))
    holdings = list(portfolio.holdings)
    trades: list[Transaction] | None = None
    errors: list[tuple[str, str]] = []
    changed = 0
    for entry in entries:
        key = entry.key.strip().upper()
        held = next((item for item in holdings if item.ticker == key), None)
        current = euro_mark(held, book) if held else book.get(key)
        if not entry.price.strip() and not entry.day.strip() and current is None:
            continue
        try:
            quote = _quote(entry, limit)
            if held is not None:
                if quote == current:
                    continue
                holdings[holdings.index(held)] = _changed(
                    held, price_date=quote[0], price_eur=quote[1]
                )
            else:
                trades = _trades(transactions_path) if trades is None else trades
                found = _open_position(trades, key)
                isin = key if looks_like_isin(key) else ""
                owner = _with_isin(portfolio, isin, besides=key)
                if owner is not None:
                    raise FormError(f"{owner.ticker} already has the ISIN {isin}. Link it instead.")
                made = _from_position(found, trades, key, key, "EUR", isin)
                holdings.append(_changed(made, price_date=quote[0], price_eur=quote[1]))
            changed += 1
        except FormError as exc:
            errors.append((key, str(exc)))
    if errors:
        raise PriceErrors(errors)
    if changed and not dry_run:
        _save(portfolio_path, _with_holdings(portfolio, holdings))
    return changed


def _market_ticker(value: str) -> str:
    try:
        ticker = clean_ticker(value)
    except ValueError as exc:
        raise FormError(str(exc)) from exc
    if looks_like_isin(ticker):
        raise FormError("That is an ISIN. Enter the ticker Yahoo Finance uses for it.")
    if len(ticker) > _MAX_TICKER:
        raise FormError(f"A ticker has at most {_MAX_TICKER} characters.")
    return ticker


def _quote(entry: PriceEntry, today: date) -> tuple[date, float]:
    text = "".join(entry.price.split()).replace(",", ".")
    if not text or not entry.day.strip():
        raise FormError("Enter the price and its date together.")
    try:
        price = float(text)
    except ValueError as exc:
        raise FormError("The price is not a number.") from exc
    if not math.isfinite(price) or price <= 0:
        raise FormError("The price must be above zero.")
    try:
        day = date.fromisoformat(entry.day.strip())
    except ValueError as exc:
        raise FormError("The price date is not a date.") from exc
    if day > today:
        raise FormError("The price date is in the future.")
    return day, price


def _trades(path: Path) -> list[Transaction]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        return load_transactions(path)
    except TaxInputError as exc:
        raise FormError(f"The transactions could not be read, so nothing was saved: {exc}") from exc


def _open_position(trades: list[Transaction], key: str) -> Position:
    try:
        found = positions(trades).get(key)
    except TaxInputError as exc:
        raise FormError(f"The transactions could not be read as lots: {exc}") from exc
    if found is None:
        raise FormError(f"{key} is not in your holdings or among the open trades.")
    return found


def _from_position(
    found: Position,
    trades: list[Transaction],
    ticker: str,
    name: str,
    currency: str,
    isin: str,
) -> Holding:
    accounts = [row.account for row in trades if _key(row) == found.ticker]
    savings = bool(accounts) and all(is_equity_savings_account(item) for item in accounts)
    return Holding(
        ticker=ticker,
        name=" ".join(name.split())[:_MAX_NAME],
        shares=float(found.shares),
        currency=currency,
        cost_basis_eur=round(float(found.cost_eur), 2),
        account="osakesaastotili" if savings else "arvo-osuustili",
        instrument=found.instrument,
        isin=isin,
    )


def _isin(held: Holding | None, source: str) -> str:
    if held is not None and held.isin.strip():
        return held.isin.strip().upper()
    return source if looks_like_isin(source) else ""


def _with_isin(portfolio: Portfolio, isin: str, *, besides: str) -> Holding | None:
    if not isin:
        return None
    return next(
        (
            item
            for item in portfolio.holdings
            if item.ticker != besides and isin in {item.ticker, item.isin.strip().upper()}
        ),
        None,
    )


def _kept_price(holding: Holding, portfolio_path: Path) -> dict[str, object]:
    """A price in ``manual_prices.csv`` is found by the old key, so it moves to the holding."""

    mark = euro_mark(holding, load_manual_prices(manual_prices_path(portfolio_path)))
    return {} if mark is None else {"price_date": mark[0], "price_eur": mark[1]}


def _find(portfolio: Portfolio, ticker: str) -> Holding | None:
    return next((item for item in portfolio.holdings if item.ticker == ticker), None)


def _key(row: Transaction) -> str:
    return row.ticker.strip().upper()


def _changed(holding: Holding, **changes: object) -> Holding:
    return Holding(**{**vars(holding), **changes})


def _with_holdings(portfolio: Portfolio, holdings: list[Holding]) -> Portfolio:
    return Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=holdings,
    )


def _renamed_trades(path: Path, moved: set[str], target: str) -> str:
    """The transactions file with only the ticker cells of ``moved`` changed."""

    text = path.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    column = rows[0].index("ticker")
    for row in rows[1:]:
        if len(row) > column and row[column].strip().upper() in moved:
            row[column] = target
    out = io.StringIO(newline="")
    csv.writer(out).writerows(rows)
    return out.getvalue()


def _save(
    portfolio_path: Path,
    portfolio: Portfolio,
    transactions_path: Path | None = None,
    transactions: str | None = None,
    before: list[Transaction] | None = None,
) -> None:
    """Write both files beside the originals first, then put them in place."""

    staged: list[tuple[Path, Path]] = []
    try:
        if transactions_path is not None and transactions is not None:
            target = transactions_path.resolve()
            draft = _draft(target, staged)
            draft.write_text(transactions, encoding="utf-8", newline="")
            _check_lots(before or [], draft)
        target = portfolio_path.resolve()
        save_portfolio(_draft(target, staged), portfolio)
        for draft, target in staged:
            os.replace(draft, target)
    finally:
        for draft, _target in staged:
            draft.unlink(missing_ok=True)


def _draft(target: Path, staged: list[tuple[Path, Path]]) -> Path:
    draft = target.with_name(f".{target.name}.draft")
    draft.touch(mode=0o600)
    shutil.copymode(target, draft)
    staged.append((draft, target))
    return draft


def _check_lots(before: list[Transaction], draft: Path) -> None:
    """Refuse a rename that would leave trades the tax library cannot match."""

    try:
        calculate_taxes(before)
    except TaxInputError:
        return
    try:
        calculate_taxes(load_transactions(draft))
    except TaxInputError as exc:
        raise FormError(f"The trades would no longer match, so nothing was saved: {exc}") from exc
