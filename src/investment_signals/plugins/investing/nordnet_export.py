"""Read Nordnet Finland's own transaction export.

Nordnet's "Tapahtumat ja laskelmat" page exports ``transactions-and-notes-export.csv``:
UTF-16 with a byte-order mark, tab-separated, Finnish headers, and decimal commas.
Five columns are all called ``Valuutta``, so columns are read by position after
the header has been checked. The file has no exchange tickers, only names and
ISINs, so trades are keyed by ISIN and mapped to the portfolio's tickers through
each holding's ``isin``.

Every trade is written in euros: Nordnet's ``Summa`` is the euro amount that left
or reached the account, fees included, so the euro unit price is that amount
less or plus the fee, divided by the quantity.

Rows and what they become:

- ``OSTO`` and ``UUDELLEENSIJ OSINKO`` (a reinvested distribution): buy.
- ``MYYNTI``: sell.
- ``OSINKO``: dividend, with ``LÄHDEVERO`` rows on the same day as foreign tax.
  A ``LÄHDEVERO`` row on the day of a ``TALLETUSKORKO`` row is withholding on
  deposit interest, not on a dividend, and is skipped.
- ``ENNAKKOPIDÄTYS``: skipped. Finnish preliminary withholding is not foreign tax.
- ``JÄTTÖ SIIRTO``: a transfer in from elsewhere. Nordnet does not carry the cost,
  so it is a buy at the price passed in ``transfer_prices``, or at zero cost,
  which leaves the deemed acquisition cost to the tax library.
- ``VAIHTO AP-OTTO`` and ``VAIHTO AP-JÄTTÖ`` on the same day: a fund conversion.
  Earlier rows of the old ISIN move to the new one, quantities scaled by the
  conversion ratio and euro cost kept.
- Cash rows (deposits, withdrawals, interest): skipped.

A sale larger than the shares bought in the file gets a zero-cost lot dated on
the first day of the file, because the shares were acquired before the export
starts. Not tax advice: check the result against Nordnet's annual tax report.
"""

from __future__ import annotations

import contextlib
import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from fi_tax.models import Transaction

HEADER = (
    "Id",
    "Kirjauspäivä",
    "Kauppapäivä",
    "Maksupäivä",
    "Salkku",
    "Tapahtumatyyppi",
    "Arvopaperi",
    "ISIN",
    "Määrä",
    "Kurssi",
)
_TRADE_DATE = 2
_TYPE = 5
_NAME = 6
_ISIN = 7
_QUANTITY = 8
_FEE = 11
_AMOUNT = 13
_TOTAL = 19
_TEXT = 22
_PLACES = Decimal("0.000001")
# A remainder below this many units, left when Nordnet shows a zero balance, is rounding.
_DUST_LIMIT = Decimal("0.1")

_BUY = {"OSTO", "UUDELLEENSIJ OSINKO"}
_SELL = {"MYYNTI"}
_DIVIDEND = {"OSINKO"}
_FOREIGN_TAX = {"LÄHDEVERO"}
_TRANSFER_IN = {"JÄTTÖ SIIRTO"}
_CONVERT_OUT = {"VAIHTO AP-OTTO"}
_CONVERT_IN = {"VAIHTO AP-JÄTTÖ"}
_INTEREST = {"TALLETUSKORKO"}
_SKIP = {
    "TALLETUS",
    "NOSTO",
    "REAALIAIKAINEN TALLE",
    "REAALIAIKAINEN TALLETUS",
    "ENNAKKOPIDÄTYS",
}
_FUND_COUNTRIES = {"LU", "IE", "SE", "NO", "DK"}


class NordnetExportError(ValueError):
    """The text is not a Nordnet Finland transaction export."""


@dataclass(frozen=True)
class _Row:
    line: int
    traded_on: date
    kind: str
    name: str
    isin: str
    quantity: Decimal
    fee: Decimal
    amount: Decimal
    total: Decimal | None
    text: str


@dataclass
class NordnetImport:
    """Transactions in the fi_tax format, plus what the reader decided."""

    transactions: list[Transaction]
    quantities: dict[str, Decimal]
    names: dict[str, str]
    notes: list[str] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)


def is_nordnet_export(raw: bytes) -> bool:
    """True for a UTF-16 file whose header starts like Nordnet's export."""

    try:
        text = raw.decode("utf-16")
    except UnicodeDecodeError:
        return False
    first = text.lstrip("﻿").split("\n", 1)[0]
    return first.split("\t")[: len(HEADER)] == list(HEADER)


def read_nordnet_export(
    raw: bytes,
    *,
    tickers: dict[str, str] | None = None,
    instruments: dict[str, str] | None = None,
    transfer_prices: dict[tuple[str, date], Decimal] | None = None,
    account: str = "arvo-osuustili",
) -> NordnetImport:
    """Turn the export into fi_tax transactions keyed by ticker or ISIN."""

    rows, skipped, first_day = _rows(raw)
    if not rows:
        raise NordnetExportError("the export has no buy, sell, dividend, or transfer rows")
    tickers = tickers or {}
    instruments = instruments or {}
    transfer_prices = transfer_prices or {}
    notes: list[str] = []
    aliases = _conversions(rows, notes)
    names: dict[str, str] = {}
    for row in rows:
        if not row.isin:
            continue
        final = _final(row.isin, aliases)[0]
        # After a conversion, the name is the new fund's, not the old one's.
        if row.isin == final:
            names[final] = row.name
        else:
            names.setdefault(final, row.name)
    foreign_tax = _foreign_tax(rows)
    held: dict[str, Decimal] = defaultdict(Decimal)
    out: list[Transaction] = []

    def key_of(isin: str) -> str:
        return tickers.get(isin, isin)

    def instrument_of(isin: str, name: str) -> str:
        if isin in instruments:
            return instruments[isin]
        if "ETF" in name.upper():
            return "etf"
        return "fund" if isin[:2] in _FUND_COUNTRIES else "stock"

    for row in sorted(rows, key=lambda item: (item.traded_on, item.line)):
        if row.kind in _FOREIGN_TAX | _CONVERT_OUT | _CONVERT_IN | _INTEREST:
            continue
        isin, ratio = _final(row.isin, aliases)
        quantity = _tidy(row.quantity * ratio)
        ticker = key_of(isin)
        instrument = instrument_of(isin, names.get(isin, row.name))
        common = {
            "trade_date": row.traded_on,
            "account": account,
            "ticker": ticker,
            "currency": "EUR",
            "fx_rate_to_eur": Decimal("1"),
            "instrument": instrument,
            "source_row": row.line,
        }
        if row.kind in _BUY:
            price = (abs(row.amount) - row.fee) / quantity
            out.append(
                _make(
                    action="buy",
                    quantity=quantity,
                    unit_price=price,
                    fee=row.fee,
                    notes=f"Nordnet {row.kind.lower()}",
                    **common,
                )
            )
            held[isin] += quantity
        elif row.kind in _TRANSFER_IN:
            known = transfer_prices.get((row.isin, row.traded_on))
            if known is None:
                notes.append(
                    f"{row.name} transfer on {row.traded_on.isoformat()} has no cost. "
                    "The deemed acquisition cost applies on sale."
                )
            out.append(
                _make(
                    action="buy",
                    quantity=quantity,
                    unit_price=known if known is not None else Decimal("0"),
                    notes=(
                        "Nordnet transfer in, cost from the closing price that day"
                        if known is not None
                        else "Nordnet transfer in, cost unknown"
                    ),
                    **common,
                )
            )
            held[isin] += quantity
        elif row.kind in _SELL:
            missing = quantity - held[isin]
            if missing > 0:
                notes.append(
                    f"{row.name}: {_tidy(missing)} sold on {row.traded_on.isoformat()} were "
                    "bought before this export. A zero-cost lot dated "
                    f"{first_day.isoformat()} stands in, so the deemed cost applies."
                )
                out.append(
                    _make(
                        action="buy",
                        quantity=missing,
                        unit_price=Decimal("0"),
                        notes="Acquired before the Nordnet export, cost unknown",
                        **{**common, "trade_date": first_day},
                    )
                )
                held[isin] += missing
            price = (row.amount + row.fee) / quantity
            sold = quantity
            dust = held[isin] - quantity
            if row.total == 0 and Decimal("0") < dust < _DUST_LIMIT:
                # Nordnet's balance is zero after this sale. Reinvested fractions
                # rounded differently leave a remainder; it goes with the sale,
                # so no lot outlives the position.
                sold = _tidy(held[isin])
                notes.append(
                    f"{row.name}: the sale on {row.traded_on.isoformat()} also closes a "
                    f"rounding remainder of {_tidy(dust)} units."
                )
            out.append(
                _make(
                    action="sell",
                    quantity=sold,
                    unit_price=price,
                    fee=row.fee,
                    notes="Nordnet myynti",
                    **common,
                )
            )
            held[isin] -= sold
            if row.total == 0:
                held[isin] = Decimal("0")
        elif row.kind in _DIVIDEND:
            withheld = foreign_tax.pop(row.traded_on, Decimal("0"))
            out.append(
                _make(
                    action="dividend",
                    quantity=Decimal("0"),
                    gross_amount=row.amount,
                    withholding_tax=withheld,
                    notes="Nordnet osinko",
                    **common,
                )
            )
    for day, amount in sorted(foreign_tax.items()):
        notes.append(f"Foreign tax of {amount} EUR on {day.isoformat()} has no dividend that day.")
    out.sort(key=lambda item: (item.trade_date, item.source_row))
    quantities = {
        key_of(isin): _tidy(qty) for isin, qty in held.items() if abs(qty) >= Decimal("0.0001")
    }
    return NordnetImport(
        transactions=out,
        quantities=quantities,
        names={key_of(isin): name for isin, name in names.items()},
        notes=notes,
        skipped=skipped,
    )


def security_names(raw: bytes) -> dict[str, str]:
    """The newest name Nordnet uses for each ISIN, also for what was sold long ago."""

    rows, _skipped, _first_day = _rows(raw)
    rows.sort(key=lambda row: (row.traded_on, row.line))
    return {row.isin: row.name for row in rows if row.isin and row.name}


def _rows(raw: bytes) -> tuple[list[_Row], dict[str, int], date]:
    if not is_nordnet_export(raw):
        raise NordnetExportError(
            "not a Nordnet Finland export: expected UTF-16, tab-separated, "
            "with the header " + ", ".join(HEADER)
        )
    text = raw.decode("utf-16").lstrip("﻿")
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    next(reader)
    rows: list[_Row] = []
    skipped: dict[str, int] = defaultdict(int)
    days: list[date] = []
    for line, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        cells = cells + [""] * (_TEXT + 1 - len(cells))
        kind = cells[_TYPE].strip().upper()
        with contextlib.suppress(ValueError):
            days.append(date.fromisoformat(cells[_TRADE_DATE].strip()))
        known = (
            _BUY
            | _SELL
            | _DIVIDEND
            | _FOREIGN_TAX
            | _TRANSFER_IN
            | _CONVERT_OUT
            | _CONVERT_IN
            | _INTEREST
        )
        if kind not in known:
            skipped[kind or "(empty)"] += 1
            continue
        try:
            row = _Row(
                line=line,
                traded_on=date.fromisoformat(cells[_TRADE_DATE].strip()),
                kind=kind,
                name=cells[_NAME].strip(),
                isin=cells[_ISIN].strip().upper(),
                quantity=_number(cells[_QUANTITY]),
                fee=abs(_number(cells[_FEE])),
                amount=_number(cells[_AMOUNT]),
                total=_number(cells[_TOTAL]) if cells[_TOTAL].strip() else None,
                text=cells[_TEXT].strip(),
            )
        except (InvalidOperation, ValueError) as exc:
            raise NordnetExportError(f"line {line} has an unreadable date or number") from exc
        if kind not in _FOREIGN_TAX | _DIVIDEND | _INTEREST and not row.isin:
            raise NordnetExportError(f"line {line} ({kind}) has no ISIN")
        if kind in _BUY | _SELL | _TRANSFER_IN and row.quantity <= 0:
            raise NordnetExportError(f"line {line} ({kind}) has no quantity")
        rows.append(row)
    if not days:
        raise NordnetExportError("the export has no dated rows")
    return rows, dict(skipped), min(days)


def _conversions(rows: list[_Row], notes: list[str]) -> dict[str, tuple[str, Decimal]]:
    """Map an old ISIN to its new ISIN and the new units per old unit."""

    outs = defaultdict(list)
    ins = defaultdict(list)
    for row in rows:
        if row.kind in _CONVERT_OUT:
            outs[row.traded_on].append(row)
        elif row.kind in _CONVERT_IN:
            ins[row.traded_on].append(row)
    aliases: dict[str, tuple[str, Decimal]] = {}
    for day in sorted(set(outs) | set(ins)):
        if len(outs[day]) != 1 or len(ins[day]) != 1:
            raise NordnetExportError(
                f"conversion on {day.isoformat()} needs one VAIHTO AP-OTTO and one "
                "VAIHTO AP-JÄTTÖ row"
            )
        old, new = outs[day][0], ins[day][0]
        aliases[old.isin] = (new.isin, new.quantity / old.quantity)
        notes.append(
            f"{old.name} became {new.name} on {day.isoformat()}; "
            "earlier lots moved with their euro cost."
        )
    return aliases


def _final(isin: str, aliases: dict[str, tuple[str, Decimal]]) -> tuple[str, Decimal]:
    ratio = Decimal("1")
    seen: set[str] = set()
    while isin in aliases and isin not in seen:
        seen.add(isin)
        isin, step = aliases[isin]
        ratio *= step
    return isin, ratio


def _foreign_tax(rows: list[_Row]) -> dict[date, Decimal]:
    interest_days = {row.traded_on for row in rows if row.kind in _INTEREST}
    taxes: dict[date, Decimal] = defaultdict(Decimal)
    for row in rows:
        if row.kind in _FOREIGN_TAX and row.traded_on not in interest_days:
            taxes[row.traded_on] += abs(row.amount)
    return taxes


def _make(**fields: object) -> Transaction:
    return Transaction.model_validate(fields)


def _tidy(value: Decimal) -> Decimal:
    """Six decimals, without trailing zeros."""

    return value.quantize(_PLACES).normalize()


def _number(value: str) -> Decimal:
    text = value.strip().replace(" ", "").replace(" ", "").replace(",", ".")
    return Decimal(text) if text else Decimal("0")


def transfer_days(raw: bytes) -> list[tuple[str, date]]:
    """ISIN and trade date of each transfer-in row, for pricing them."""

    rows, _, _ = _rows(raw)
    return sorted({(row.isin, row.traded_on) for row in rows if row.kind in _TRANSFER_IN})
