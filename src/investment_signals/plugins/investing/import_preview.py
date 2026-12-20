"""Compare a broker export with the transactions already on disk.

Parsing stays in the CLI importers. This module only classifies rows so the
dashboard can show the difference before anything is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from fi_tax import load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from investment_signals.plugins.investing.imports import (
    BrokerImportError,
    import_broker_text,
    import_nordnet_export,
    parsed_broker_trades,
    prepare_nordnet_export,
    transactions_have_rows,
    transfer_closing_prices,
)
from investment_signals.plugins.investing.nordnet_export import (
    NordnetExportError,
    is_nordnet_export,
)
from investment_signals.web.ledger import TradeForm

_MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class DiffRow:
    """One parsed trade, marked new, changed, unchanged, or removed."""

    kind: str
    trade_date: str
    ticker: str
    action: str
    quantity: str
    amount: str
    detail: str


@dataclass(frozen=True)
class ImportPreview:
    """What saving this upload would change. Nothing here is written yet."""

    kind: str
    source: str
    rows: tuple[DiffRow, ...]
    new_count: int
    changed_count: int
    removed_count: int
    unchanged_count: int
    skipped: tuple[str, ...]
    notes: tuple[str, ...]
    needs_replace: bool
    transfer_cost: str


def preview_upload(
    raw: bytes,
    *,
    source: str,
    portfolio_path: Path,
    transactions_path: Path,
    transfer_cost: str = "none",
) -> ImportPreview:
    """Parse ``raw`` with the CLI importer and diff it against the local file."""

    if not raw:
        raise BrokerImportError("Choose a Nordnet export file.")
    if len(raw) > _MAX_BYTES:
        raise BrokerImportError("The file is larger than 8 MB.")
    if transfer_cost not in {"close", "none"}:
        raise BrokerImportError("Transfer cost must be close or none.")
    chosen = source.strip().casefold() or "nordnet"
    if chosen not in {"nordnet", "op", "auto"}:
        raise BrokerImportError("source must be nordnet or op")
    if chosen != "op" and is_nordnet_export(raw):
        prices = transfer_closing_prices(raw, portfolio_path) if transfer_cost == "close" else {}
        try:
            parsed, mismatches, unmapped = prepare_nordnet_export(
                raw, portfolio_path, transfer_prices=prices
            )
        except NordnetExportError as exc:
            raise BrokerImportError(str(exc)) from exc
        incoming = list(parsed.transactions)
        existing = _existing(transactions_path)
        rows = _diff(existing, incoming, replace=True)
        notes = list(parsed.notes)
        notes.extend(mismatches)
        notes.extend(f"No holding with this ISIN: {line}" for line in unmapped)
        skipped = tuple(f"{kind} {count}" for kind, count in sorted(parsed.skipped.items()))
        return _preview(
            "nordnet-export",
            "nordnet",
            rows,
            skipped,
            tuple(notes),
            needs_replace=transactions_have_rows(transactions_path),
            transfer_cost=transfer_cost,
        )
    if chosen == "auto":
        chosen = "nordnet"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BrokerImportError("The file is not a Nordnet export or a UTF-8 CSV.") from exc
    _broker, parsed_rows, skipped_rows = parsed_broker_trades(chosen, text)
    incoming = [_as_transaction(trade) for trade, _name in parsed_rows]
    rows = _diff(_existing(transactions_path), incoming, replace=False)
    return _preview(
        chosen,
        chosen,
        rows,
        tuple(skipped_rows),
        (),
        needs_replace=False,
        transfer_cost="none",
    )


def commit_upload(
    raw: bytes,
    *,
    source: str,
    portfolio_path: Path,
    transactions_path: Path,
    replace: bool,
    transfer_cost: str = "none",
) -> int:
    """Write the upload with the same functions the command line uses."""

    preview = preview_upload(
        raw,
        source=source,
        portfolio_path=portfolio_path,
        transactions_path=transactions_path,
        transfer_cost=transfer_cost,
    )
    if preview.kind == "nordnet-export":
        prices = transfer_closing_prices(raw, portfolio_path) if transfer_cost == "close" else {}
        result = import_nordnet_export(
            raw,
            portfolio_path,
            transactions_path,
            replace=replace or not preview.needs_replace,
            transfer_prices=prices,
        )
        return result.imported
    text = raw.decode("utf-8-sig")
    imported = import_broker_text(preview.source, text, portfolio_path, transactions_path)
    return imported.imported


def reminder_due(last_import: date | None, today: date, *, enabled: bool) -> bool:
    """True when the monthly reminder is on and this month has no import."""

    if not enabled:
        return False
    if last_import is None:
        return True
    return (last_import.year, last_import.month) != (today.year, today.month)


def _preview(
    kind: str,
    source: str,
    rows: tuple[DiffRow, ...],
    skipped: tuple[str, ...],
    notes: tuple[str, ...],
    *,
    needs_replace: bool,
    transfer_cost: str,
) -> ImportPreview:
    return ImportPreview(
        kind=kind,
        source=source,
        rows=rows,
        new_count=sum(1 for row in rows if row.kind == "new"),
        changed_count=sum(1 for row in rows if row.kind == "changed"),
        removed_count=sum(1 for row in rows if row.kind == "removed"),
        unchanged_count=sum(1 for row in rows if row.kind == "unchanged"),
        skipped=skipped,
        notes=notes,
        needs_replace=needs_replace,
        transfer_cost=transfer_cost,
    )


def _existing(path: Path) -> list[Transaction]:
    if not path.exists():
        return []
    try:
        return list(load_transactions(path))
    except TaxInputError as exc:
        raise BrokerImportError(str(exc)) from exc


def _as_transaction(trade: TradeForm) -> Transaction:
    return Transaction(
        trade_date=trade.trade_date,
        account=trade.account,
        ticker=trade.ticker,
        action=trade.action,
        quantity=trade.quantity,
        unit_price=trade.unit_price,
        gross_amount=trade.gross_amount,
        currency=trade.currency,
        fee=trade.fee,
        fx_rate_to_eur=trade.fx_rate_to_eur,
        instrument=trade.instrument,
    )


def _diff(
    existing: list[Transaction], incoming: list[Transaction], *, replace: bool
) -> tuple[DiffRow, ...]:
    unused = list(existing)
    rows: list[DiffRow] = []
    for trade in incoming:
        match = _take(unused, trade, exact=True)
        if match is not None:
            rows.append(_row("unchanged", trade, ""))
            continue
        changed = _take(unused, trade, exact=False)
        if changed is not None:
            rows.append(_row("changed", trade, _change_detail(changed, trade)))
            continue
        rows.append(_row("new", trade, ""))
    if replace:
        for trade in unused:
            rows.append(_row("removed", trade, "Not in this export"))
    return tuple(rows)


def _take(unused: list[Transaction], trade: Transaction, *, exact: bool) -> Transaction | None:
    for index, current in enumerate(unused):
        if exact:
            same = _fingerprint(current) == _fingerprint(trade)
        else:
            same = _key(current) == _key(trade)
        if same:
            return unused.pop(index)
    return None


def _key(trade: Transaction) -> tuple[object, ...]:
    return (trade.trade_date, trade.ticker, trade.action, trade.quantity)


def _fingerprint(trade: Transaction) -> tuple[object, ...]:
    return (
        trade.trade_date,
        trade.ticker,
        trade.action,
        trade.quantity,
        trade.unit_price,
        trade.gross_amount,
        trade.currency,
        trade.fee,
        trade.withholding_tax,
    )


def _change_detail(before: Transaction, after: Transaction) -> str:
    parts: list[str] = []
    if before.quantity != after.quantity:
        parts.append(f"quantity {_plain(before.quantity)} to {_plain(after.quantity)}")
    if before.unit_price != after.unit_price:
        parts.append(f"price {_plain(before.unit_price)} to {_plain(after.unit_price)}")
    if before.gross_amount != after.gross_amount:
        parts.append(f"amount {_plain(before.gross_amount)} to {_plain(after.gross_amount)}")
    if before.fee != after.fee:
        parts.append(f"fee {_plain(before.fee)} to {_plain(after.fee)}")
    return "; ".join(parts) or "A recorded field differs"


def _row(kind: str, trade: Transaction, detail: str) -> DiffRow:
    amount = trade.gross_amount if trade.action == "dividend" else trade.unit_price
    return DiffRow(
        kind=kind,
        trade_date=trade.trade_date.isoformat(),
        ticker=trade.ticker,
        action=trade.action,
        quantity=_plain(trade.quantity),
        amount=_plain(amount),
        detail=detail,
    )


def _plain(value: Decimal | None) -> str:
    if value is None:
        return ""
    return format(value, "f")
