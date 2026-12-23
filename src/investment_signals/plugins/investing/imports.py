"""Import fictional Nordnet and OP transaction exports.

The live broker files were not available to verify, so the columns below are
the ones this importer accepts. A file that does not match raises an error
that names those columns.

Nordnet, comma-separated. Header aliases, in English or Finnish:

- Trade date or Kauppapäivä
- Transaction type or Tapahtumatyyppi (Buy/Osto, Sell/Myynti, Dividend/Osinko)
- Symbol or Tunnus
- Security name or Arvopaperi
- Quantity or Määrä
- Price or Kurssi
- Currency or Valuutta
- Amount or Summa (sign is ignored; the type decides buy or sell)
- Charges or Kokonaiskulut
- Exchange rate or Vaihtokurssi, euros per one unit of the trade currency

OP, semicolon-separated, decimals may use a comma. The same names, plus
Päivä and Tapahtuma. Other rows, such as a cash deposit, are skipped.

Buy fees are added to the euro cost basis. Sell fees stay on the transaction
row and are not added to the remaining cost. This is bookkeeping for the
local files, not a tax calculation.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from investment_signals.plugins.investing.instruments import parse_instrument
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import (
    PortfolioError,
    load_portfolio,
    save_portfolio,
)
from investment_signals.plugins.investing.security_sources import (
    broker_name,
    remember_broker_names,
)
from investment_signals.web.ledger import FormError, TradeForm, append_trade

if TYPE_CHECKING:
    from investment_signals.plugins.investing.nordnet_export import NordnetImport

NORDNET_COLUMNS = (
    "Trade date or Kauppapäivä, Transaction type or Tapahtumatyyppi, "
    "Symbol or Tunnus, Security name or Arvopaperi, Quantity or Määrä, "
    "Price or Kurssi, Currency or Valuutta, Amount or Summa, "
    "Charges or Kokonaiskulut, Exchange rate or Vaihtokurssi. "
    "Comma-separated. The exchange rate is euros per one unit of the trade currency."
)
OP_COLUMNS = (
    "Päivä or Trade date, Tapahtuma or Transaction type, Tunnus or Symbol, "
    "Arvopaperi or Security name, Määrä or Quantity, Kurssi or Price, "
    "Valuutta or Currency, Summa or Amount, Kulut or Charges, "
    "Vaihtokurssi or Exchange rate. Semicolon-separated. Decimals may use a comma. "
    "The exact OP export was not available to verify."
)

_ALIASES = {
    "trade date": "date",
    "kauppapäivä": "date",
    "päivä": "date",
    "päivämäärä": "date",
    "transaction type": "action",
    "tapahtumatyyppi": "action",
    "tapahtuma": "action",
    "security name": "name",
    "arvopaperi": "name",
    "symbol": "ticker",
    "tunnus": "ticker",
    "ticker": "ticker",
    "quantity": "quantity",
    "määrä": "quantity",
    "price": "price",
    "kurssi": "price",
    "currency": "currency",
    "valuutta": "currency",
    "amount": "amount",
    "summa": "amount",
    "charges": "fee",
    "kokonaiskulut": "fee",
    "kulut": "fee",
    "exchange rate": "fx",
    "vaihtokurssi": "fx",
    "instrument": "instrument",
    "laji": "instrument",
    "tyyppi": "instrument",
    "security type": "instrument",
}
_ACTIONS = {
    "buy": "buy",
    "osto": "buy",
    "köp": "buy",
    "sell": "sell",
    "myynti": "sell",
    "sälj": "sell",
    "dividend": "dividend",
    "osinko": "dividend",
    "utdelning": "dividend",
}
_DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y")


class BrokerImportError(ValueError):
    """The broker file does not match the assumed columns."""


@dataclass
class ImportResult:
    """What the file changed in the local portfolio and transaction CSV."""

    imported: int
    skipped: tuple[str, ...] = field(default_factory=tuple)
    holdings: tuple[str, ...] = field(default_factory=tuple)


def import_broker_file(
    source: str,
    file_path: Path,
    portfolio_path: Path,
    transactions_path: Path,
) -> ImportResult:
    """Read one broker CSV and merge it into the local files."""

    text = file_path.read_text(encoding="utf-8-sig")
    return import_broker_text(source, text, portfolio_path, transactions_path)


def import_broker_text(
    source: str,
    text: str,
    portfolio_path: Path,
    transactions_path: Path,
) -> ImportResult:
    """Parse ``text`` and append recognized rows."""

    broker, parsed, skipped = parsed_broker_trades(source, text)
    portfolio = _load_or_empty(portfolio_path)
    for trade, name in parsed:
        try:
            append_trade(
                transactions_path,
                trade,
                notes=f"Imported from {broker}",
            )
        except FormError as exc:
            raise BrokerImportError(str(exc)) from exc
        portfolio = _apply(portfolio, trade, name)
    save_portfolio(portfolio_path, portfolio)
    remember_broker_names(
        portfolio_path, broker, [broker_name(broker, trade.ticker, name) for trade, name in parsed]
    )
    return ImportResult(
        imported=len(parsed),
        skipped=tuple(skipped),
        holdings=tuple(item.ticker for item in portfolio.holdings),
    )


def parsed_broker_trades(
    source: str, text: str
) -> tuple[str, list[tuple[TradeForm, str]], list[str]]:
    """Parse a comma or semicolon export. Does not write a file."""

    broker = source.strip().casefold()
    if broker not in {"nordnet", "op"}:
        raise BrokerImportError("source must be nordnet or op")
    rows = _rows(broker, text)
    parsed: list[tuple[TradeForm, str]] = []
    skipped: list[str] = []
    for index, row in enumerate(rows, start=2):
        action = _ACTIONS.get(_cell(row, "action").casefold())
        if action is None:
            label = _cell(row, "action") or "(empty)"
            skipped.append(f"row {index}: {label}")
            continue
        ticker = _cell(row, "ticker")
        if not ticker:
            raise BrokerImportError(
                f"row {index} has no ticker. Assumed columns: {_assumed(broker)}"
            )
        trade = _trade(broker, row, index, action, ticker)
        parsed.append((trade, _cell(row, "name") or ticker))
    if not parsed:
        raise BrokerImportError(
            f"no buy, sell, or dividend rows. Assumed columns: {_assumed(broker)}"
        )
    return broker, parsed, skipped


def _assumed(broker: str) -> str:
    return NORDNET_COLUMNS if broker == "nordnet" else OP_COLUMNS


def _rows(broker: str, text: str) -> list[dict[str, str]]:
    sample = text.lstrip("\ufeff")
    delimiter = (
        ";" if broker == "op" or sample.splitlines()[0:1] and ";" in sample.splitlines()[0] else ","
    )
    if broker == "nordnet" and ";" not in sample.splitlines()[0]:
        delimiter = ","
    reader = csv.DictReader(sample.splitlines(), delimiter=delimiter)
    if reader.fieldnames is None:
        raise BrokerImportError(f"the file has no header. Assumed columns: {_assumed(broker)}")
    mapped = [_map_header(name) for name in reader.fieldnames]
    if "ticker" not in mapped or "action" not in mapped or "date" not in mapped:
        raise BrokerImportError(
            f"the header is missing a required column. Assumed columns: {_assumed(broker)}"
        )
    rows: list[dict[str, str]] = []
    for raw in reader:
        if raw is None or not any((value or "").strip() for value in raw.values()):
            continue
        item: dict[str, str] = {}
        for header, value in raw.items():
            if header is None:
                continue
            key = _map_header(header)
            if key is not None:
                item[key] = "" if value is None else value.strip()
        rows.append(item)
    return rows


def _map_header(header: str) -> str | None:
    return _ALIASES.get(" ".join(header.strip().casefold().split()))


def _cell(row: dict[str, str], key: str) -> str:
    return row.get(key, "").strip()


def _trade(broker: str, row: dict[str, str], index: int, action: str, ticker: str) -> TradeForm:
    try:
        traded_on = _date(_cell(row, "date"))
        quantity = _decimal(_cell(row, "quantity") or "0")
        price_text = _cell(row, "price")
        amount_text = _cell(row, "amount")
        fee = _decimal(_cell(row, "fee") or "0")
        currency = (_cell(row, "currency") or "EUR").upper()
        fx_text = _cell(row, "fx")
        fx = Decimal("1") if currency == "EUR" and not fx_text else _decimal(fx_text or "0")
    except (InvalidOperation, ValueError) as exc:
        raise BrokerImportError(f"row {index} has an unreadable number or date. {exc}") from exc
    if currency not in {"EUR", "USD", "SEK"}:
        raise BrokerImportError(
            f"row {index} uses {currency}. This importer accepts EUR, USD, and SEK."
        )
    if fx <= 0:
        raise BrokerImportError(
            f"row {index} needs an exchange rate in euros per one {currency}. "
            f"Assumed columns: {_assumed(broker)}"
        )
    unit_price: Decimal | None
    gross: Decimal | None
    if action == "dividend":
        gross = abs(_decimal(amount_text or "0"))
        unit_price = None
        quantity = Decimal("0")
    else:
        if price_text:
            unit_price = abs(_decimal(price_text))
        elif amount_text and quantity > 0:
            unit_price = abs(_decimal(amount_text)) / quantity
        else:
            raise BrokerImportError(
                f"row {index} needs a price. Assumed columns: {_assumed(broker)}"
            )
        gross = None
    try:
        instrument = parse_instrument(_cell(row, "instrument"), name=_cell(row, "name"))
    except ValueError as exc:
        raise BrokerImportError(f"row {index}: {exc}") from exc
    try:
        return TradeForm(
            trade_date=traded_on,
            ticker=ticker,
            action=action,  # type: ignore[arg-type]
            account="arvo-osuustili",
            quantity=quantity,
            unit_price=unit_price,
            gross_amount=gross,
            currency=currency,  # type: ignore[arg-type]
            fee=abs(fee),
            fx_rate_to_eur=fx,
            instrument=instrument,  # type: ignore[arg-type]
        )
    except ValueError as exc:
        raise BrokerImportError(f"row {index}: {exc}") from exc


def _apply(portfolio: Portfolio, trade: TradeForm, name: str) -> Portfolio:
    holdings = list(portfolio.holdings)
    current = next((item for item in holdings if item.ticker == trade.ticker), None)
    fx = float(trade.fx_rate_to_eur)
    if trade.action == "buy":
        assert trade.unit_price is not None
        added = float(trade.quantity) * float(trade.unit_price) * fx + float(trade.fee) * fx
        if current is None:
            holdings.append(
                Holding(
                    ticker=trade.ticker,
                    name=name,
                    shares=float(trade.quantity),
                    currency=trade.currency,
                    cost_basis_eur=added,
                    account=trade.account,
                    instrument=trade.instrument,
                )
            )
        else:
            current.shares += float(trade.quantity)
            current.cost_basis_eur += added
            if current.name == current.ticker:
                current.name = name
    elif trade.action == "sell" and current is not None and current.shares > 0:
        sold = min(float(trade.quantity), current.shares)
        current.cost_basis_eur -= current.cost_basis_eur * (sold / current.shares)
        current.shares -= sold
        if current.shares <= 1e-9:
            holdings = [item for item in holdings if item.ticker != trade.ticker]
    return Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=holdings,
    )


def _load_or_empty(path: Path) -> Portfolio:
    if not path.exists():
        return Portfolio(name="Tuotu salkku", base_currency="EUR", cash_eur=0.0, holdings=[])
    try:
        return load_portfolio(path)
    except PortfolioError as exc:
        raise BrokerImportError(str(exc)) from exc


def _date(value: str) -> date:
    text = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unsupported date {value!r}")


def _decimal(value: str) -> Decimal:
    text = value.strip().replace("\u00a0", "").replace(" ", "")
    if not text:
        raise InvalidOperation("empty number")
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    return Decimal(text)


@dataclass
class NordnetExportResult:
    """What a full Nordnet history import wrote and found."""

    imported: int
    skipped: dict[str, int]
    notes: list[str]
    mismatches: list[str]
    unmapped: list[str]


def import_nordnet_export(
    raw: bytes,
    portfolio_path: Path,
    transactions_path: Path,
    *,
    replace: bool,
    transfer_prices: dict[tuple[str, date], Decimal] | None = None,
) -> NordnetExportResult:
    """Write the whole Nordnet history as the transactions file.

    The export is the full account history, so it replaces the transactions
    file instead of adding to it. The portfolio is read for ISIN-to-ticker
    mapping and compared, not changed: holdings without an ``isin`` stay
    keyed by ISIN in the transactions until the portfolio names it.
    """

    from fi_tax.io import COLUMNS
    from investment_signals.plugins.investing.nordnet_export import security_names
    from investment_signals.web.ledger import _csv_row

    if transactions_have_rows(transactions_path) and not replace:
        raise BrokerImportError(
            f"{transactions_path} already has trades. The Nordnet export is the full "
            "history, so pass --replace to write it instead of the current rows."
        )
    result, mismatches, unmapped = prepare_nordnet_export(
        raw, portfolio_path, transfer_prices=transfer_prices
    )
    transactions_path.parent.mkdir(parents=True, exist_ok=True)
    with transactions_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for trade in result.transactions:
            writer.writerow(_csv_row(trade))
    remember_broker_names(
        portfolio_path,
        "nordnet",
        [broker_name("nordnet", isin, name) for isin, name in security_names(raw).items()],
    )
    return NordnetExportResult(
        imported=len(result.transactions),
        skipped=result.skipped,
        notes=result.notes,
        mismatches=mismatches,
        unmapped=unmapped,
    )


def prepare_nordnet_export(
    raw: bytes,
    portfolio_path: Path,
    *,
    transfer_prices: dict[tuple[str, date], Decimal] | None = None,
) -> tuple[NordnetImport, list[str], list[str]]:
    """Parse a Nordnet export and compare quantities. Does not write a file."""

    from investment_signals.plugins.investing.nordnet_export import read_nordnet_export

    portfolio = _load_or_empty(portfolio_path)
    tickers = {item.isin.upper(): item.ticker for item in portfolio.holdings if item.isin}
    instruments = {item.isin.upper(): item.instrument for item in portfolio.holdings if item.isin}
    result: NordnetImport = read_nordnet_export(
        raw,
        tickers=tickers,
        instruments=instruments,
        transfer_prices=transfer_prices,
    )
    mismatches: list[str] = []
    held = {item.ticker: Decimal(str(item.shares)) for item in portfolio.holdings}
    for ticker, quantity in sorted(result.quantities.items()):
        if ticker in held and held[ticker] != quantity:
            mismatches.append(
                f"{ticker}: portfolio {format(held[ticker], 'f')}, Nordnet {format(quantity, 'f')}"
            )
    mapped = set(tickers.values())
    unmapped = [
        f"{key} {result.names.get(key, '')}".strip()
        for key in sorted(result.quantities)
        if key not in mapped
    ]
    return result, mismatches, unmapped


def transfer_closing_prices(raw: bytes, portfolio_path: Path) -> dict[tuple[str, date], Decimal]:
    """Closing prices on each transfer-in day, for holdings with a ticker and ISIN."""

    from investment_signals.plugins.investing.market import MarketDataError, closing_price
    from investment_signals.plugins.investing.nordnet_export import transfer_days

    portfolio = _load_or_empty(portfolio_path)
    tickers = {item.isin.upper(): item.ticker for item in portfolio.holdings if item.isin}
    prices: dict[tuple[str, date], Decimal] = {}
    for isin, day in transfer_days(raw):
        ticker = tickers.get(isin)
        if ticker is None:
            continue
        try:
            price = closing_price(ticker, day)
        except MarketDataError:
            price = None
        if price is not None:
            prices[(isin, day)] = price
    return prices


def transactions_have_rows(path: Path) -> bool:
    """True when the transactions file already contains a trade."""

    if not path.exists():
        return False
    with path.open(encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip()) > 1
