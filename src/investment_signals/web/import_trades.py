"""Save the trades and prices that another system sends.

The sender and its own id are kept in the notes of a trade, in the same file as
the trade. So the file alone tells what has arrived: sending a trade again adds
nothing, and when the file is replaced by a broker's full history, the ids go
with the trades they belong to.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.io import COLUMNS
from fi_tax.models import Transaction
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.models import Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.web.ledger import csv_row
from investment_signals.web.pricing import PriceEntry, PriceErrors, save_manual_prices

_NOTE = re.compile(r"API (?P<source>[a-z0-9-]+) (?P<id>\S+)")
_MOST_LOGGED = 500


@dataclass(frozen=True)
class RowNote:
    """Something to tell about one row. Rows are counted from 1; 0 means the whole request."""

    row: int
    field: str
    message: str


class Refused(Exception):
    """Nothing was saved."""

    def __init__(self, message: str, rows: Sequence[RowNote] = (), *, status: int = 422) -> None:
        super().__init__(message)
        self.rows = list(rows)
        self.status = status


@dataclass
class Outcome:
    """What a request changed, or would change."""

    saved: int = 0
    unchanged: int = 0
    warnings: list[RowNote] = field(default_factory=list)
    saved_tickers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SentPrice:
    ticker: str
    price_eur: Decimal
    day: date


def sent_by(notes: str) -> str:
    """The name of the system that sent the trade, or an empty text."""

    found = _NOTE.fullmatch(notes)
    return found["source"] if found else ""


def save_trades(
    portfolio_path: Path,
    transactions_path: Path,
    source: str,
    sent: Sequence[tuple[str, Transaction]],
    *,
    dry_run: bool,
) -> Outcome:
    """Add the new trades, all or none. ``sent`` has the sender's id and the trade."""

    tickers = _tickers_by_isin(_portfolio(portfolio_path))
    before = _trades(transactions_path)
    known = {found: trade for trade in before if (found := _own_id(trade, source))}
    elsewhere = {_likeness(trade) for trade in before if sent_by(trade.notes) != source}
    result = Outcome()
    errors: list[RowNote] = []
    fresh: list[Transaction] = []
    seen: set[str] = set()
    for row, (sender_id, raw) in enumerate(sent, start=1):
        trade = raw.model_copy(
            update={
                "ticker": tickers.get(raw.ticker, raw.ticker),
                "notes": f"API {source} {sender_id}",
            }
        )
        if sender_id in seen:
            errors.append(RowNote(row, "id", "The same id is twice in this request."))
            continue
        seen.add(sender_id)
        saved = known.get(sender_id)
        if saved is not None:
            if _content(saved) == _content(trade):
                result.unchanged += 1
            else:
                message = "This id is already saved with other values. It was not changed."
                errors.append(RowNote(row, "id", message))
            continue
        if _likeness(trade) in elsewhere:
            message = (
                "A trade with the same day, ticker, type, and quantity is already saved from "
                "elsewhere. Check that it is not the same trade."
            )
            result.warnings.append(RowNote(row, "", message))
        fresh.append(trade)
        result.saved_tickers.append(trade.ticker)
    if errors:
        raise Refused("Nothing was saved. Correct the rows and send them again.", errors)
    result.saved = len(fresh)
    if fresh:
        _check_lots(before, fresh)
        if not dry_run:
            _append(transactions_path, fresh)
    return result


def save_prices(
    portfolio_path: Path,
    transactions_path: Path,
    sent: Sequence[SentPrice],
    *,
    dry_run: bool,
) -> Outcome:
    """Save the newest euro price of each security, all or none. An older one changes nothing."""

    portfolio = _portfolio(portfolio_path)
    _trades(transactions_path)
    tickers = _tickers_by_isin(portfolio)
    held = {item.ticker: item for item in portfolio.holdings}
    try:
        book = load_manual_prices(manual_prices_path(portfolio_path))
    except (OSError, ValueError) as exc:
        raise _unreadable() from exc
    result = Outcome()
    errors: list[RowNote] = []
    entries: list[PriceEntry] = []
    rows: dict[str, int] = {}
    for row, item in enumerate(sent, start=1):
        key = tickers.get(item.ticker, item.ticker)
        if key in rows:
            errors.append(RowNote(row, "ticker", "The same security is twice in this request."))
            continue
        rows[key] = row
        current = euro_mark(held[key], book) if key in held else book.get(key)
        if current is not None and item.day < current[0]:
            result.unchanged += 1
            message = f"A newer price, from {current[0].isoformat()}, is already saved."
            result.warnings.append(RowNote(row, "date", message))
            continue
        if current == (item.day, float(item.price_eur)):
            result.unchanged += 1
            continue
        entries.append(PriceEntry(key, format(item.price_eur, "f"), item.day.isoformat()))
    try:
        # The whole request is checked, so every wrong row is told at once.
        save_manual_prices(
            portfolio_path, transactions_path, entries, dry_run=dry_run or bool(errors)
        )
    except PriceErrors as exc:
        errors.extend(RowNote(rows[key], "ticker", text) for key, text in exc.rows)
    if errors:
        errors.sort(key=lambda item: item.row)
        raise Refused("Nothing was saved. Correct the rows and send them again.", errors)
    result.saved = len(entries)
    result.saved_tickers = [entry.key for entry in entries]
    return result


def _portfolio(path: Path) -> Portfolio:
    try:
        return load_portfolio(path)
    except (PortfolioError, OSError) as exc:
        raise _unreadable() from exc


def _trades(path: Path) -> list[Transaction]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        return load_transactions(path)
    except (TaxInputError, OSError, ValueError) as exc:
        raise _unreadable() from exc


def _unreadable() -> Refused:
    # The reason has a path of the owner's machine in it, so the sender does not get it.
    return Refused("A saved file cannot be read. The owner has to correct it first.", status=409)


def _tickers_by_isin(portfolio: Portfolio) -> dict[str, str]:
    return {item.isin.strip().upper(): item.ticker for item in portfolio.holdings if item.isin}


def _own_id(trade: Transaction, source: str) -> str:
    found = _NOTE.fullmatch(trade.notes)
    return found["id"] if found and found["source"] == source else ""


def _content(trade: Transaction) -> dict[str, object]:
    return trade.model_dump(exclude={"notes", "source_row"})


def _likeness(trade: Transaction) -> tuple[object, ...]:
    return trade.trade_date, trade.ticker.strip().upper(), trade.action, trade.quantity


def _check_lots(before: list[Transaction], fresh: list[Transaction]) -> None:
    """Refuse trades that the tax calculation cannot match, such as a sale of too many shares."""

    try:
        calculate_taxes(before)
    except TaxInputError:
        return  # The saved trades do not match either, so the new ones cannot be judged.
    try:
        calculate_taxes([*before, *fresh])
    except TaxInputError as exc:
        message = "Nothing was saved. The trades do not match each other."
        raise Refused(message, [RowNote(0, "", str(exc))]) from exc


def _append(path: Path, trades: list[Transaction]) -> None:
    """Write the old rows and the new ones beside the file, then put it in place."""

    target = path.resolve()
    header: list[str] = []
    old: list[dict[str, str]] = []
    if target.exists():
        reader = csv.DictReader(io.StringIO(target.read_text(encoding="utf-8-sig"), newline=""))
        header = list(reader.fieldnames or [])
        old = list(reader)
    columns = [*header, *(name for name in COLUMNS if name not in header)]
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as draft:
            writer = csv.DictWriter(draft, columns, restval="", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(old)
            writer.writerows(csv_row(trade) for trade in trades)
        os.replace(name, target)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


# What has arrived


@dataclass(frozen=True)
class Delivery:
    """One request that was saved."""

    at: str
    source: str
    kind: str
    saved: int
    unchanged: int
    tickers: tuple[str, ...]


def log_delivery(path: Path, source: str, kind: str, outcome: Outcome) -> None:
    line = json.dumps(
        {
            "at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "source": source,
            "kind": kind,
            "saved": outcome.saved,
            "unchanged": outcome.unchanged,
            "tickers": sorted(set(outcome.saved_tickers)),
        }
    )
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as draft:
            draft.write("\n".join([*lines[-(_MOST_LOGGED - 1) :], line]) + "\n")
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def load_deliveries(path: Path) -> list[Delivery]:
    """The newest first. A damaged line is left out."""

    if not path.exists():
        return []
    found = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
            found.append(Delivery(**{**row, "tickers": tuple(row["tickers"])}))
        except (ValueError, KeyError, TypeError):
            continue
    return found[::-1]
