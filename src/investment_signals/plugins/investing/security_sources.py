"""What each source says about the securities, for the register.

The local files are read as they are. GLEIF is a file the owner has downloaded,
so no holding is told to anyone. OpenFIGI is the only lookup over the network:
it sends ISINs, and only when the owner runs its command.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import time
import zipfile
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from typing import IO, Any

import httpx

from fi_tax.models import Transaction
from investment_signals.plugins.investing.market import MarketData, MarketDataError, looks_like_isin
from investment_signals.plugins.investing.models import Holding
from investment_signals.plugins.investing.security_store import (
    WHOLE,
    Found,
    Register,
    RegisterError,
    SecurityRegister,
)

OPENFIGI_URL = "https://api.openfigi.com/v3/mapping"
# Without a key OpenFIGI takes ten ISINs a request and 25 requests a minute.
_FIGI_JOBS = 10
_FIGI_PAUSE = 2.5
_FIGI = re.compile(r"BBG[A-Z0-9]{9}")
_LEI = re.compile(r"[A-Z0-9]{18}[0-9]{2}")


def register_path(portfolio_path: Path) -> Path:
    """The register, next to the other private files."""

    return portfolio_path.parent / "securities.sqlite"


def local_sources(
    holdings: Iterable[Holding],
    trades: Iterable[Transaction],
    watched: Iterable[str],
    market: MarketData | None,
) -> list[Found]:
    """The records of the owner's files and of the saved prices. No network call."""

    found: dict[tuple[str, str], Found] = {}
    for holding in holdings:
        isin, ticker = _codes(holding.ticker, holding.isin)
        item = Found(
            source="portfolio",
            key=holding.ticker.strip().upper(),
            isin=isin,
            ticker=ticker,
            name=_name(holding.name, isin, ticker),
            currency=holding.currency,
            instrument=holding.instrument,
        )
        known = found.get(("portfolio", item.key))
        if known is None or (item.isin and not known.isin):
            found[("portfolio", item.key)] = item
    for trade in trades:
        isin, ticker = _codes(trade.ticker)
        key = isin or ticker
        found[("trades", key)] = Found(
            source="trades", key=key, isin=isin, ticker=ticker, instrument=trade.instrument
        )
    for name in watched:
        isin, ticker = _codes(name)
        key = isin or ticker
        found[("watchlist", key)] = Found(source="watchlist", key=key, isin=isin, ticker=ticker)
    if market is not None:
        for ticker in sorted({item.ticker for item in found.values() if item.ticker}):
            with suppress(MarketDataError):
                facts = market.fundamentals(ticker)
                found[("price", ticker)] = Found(
                    source="price",
                    key=ticker,
                    ticker=ticker,
                    name=_name(facts.name, "", ticker),
                    currency=facts.currency.strip(),
                )
    return list(found.values())


def sync_local(
    portfolio_path: Path,
    holdings: Iterable[Holding],
    trades: Iterable[Transaction] | None,
    watched: Iterable[str] | None,
    market: MarketData | None,
) -> Register:
    """Read the local files into the register.

    None means that a file could not be read. What it said before then stays.
    """

    unread = {"trades": trades, "watchlist": watched, "price": market}
    whole = WHOLE - {name for name, value in unread.items() if value is None}
    found = local_sources(holdings, trades or (), watched or (), market)
    return SecurityRegister(register_path(portfolio_path)).sync(found, whole)


def remember_broker_names(portfolio_path: Path, source: str, names: Iterable[Found]) -> None:
    """Keep the names a broker uses. A problem here never stops an import."""

    found = [item for item in names if item.source == source and item.name]
    if not found:
        return
    with suppress(sqlite3.Error, OSError):
        SecurityRegister(register_path(portfolio_path)).sync(found)


def broker_name(source: str, code: str, name: str) -> Found:
    isin, ticker = _codes(code)
    return Found(
        source=source,
        key=isin or ticker,
        isin=isin,
        ticker=ticker,
        name=_name(name, isin, ticker),
    )


def isins(register: Register) -> list[str]:
    return sorted({item.isin for one in register.securities for item in one.records if item.isin})


def read_lei_file(path: Path, wanted: Collection[str]) -> list[Found]:
    """The LEI of each wanted ISIN from GLEIF's ISIN-to-LEI file, zipped or not."""

    left = set(wanted)
    found: list[Found] = []
    try:
        with _opened(path) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            header = [cell.strip().upper() for cell in next(reader, [])]
            if "LEI" not in header or "ISIN" not in header:
                raise RegisterError(
                    "This is not GLEIF's ISIN-to-LEI file: no LEI and ISIN columns."
                )
            lei_at, isin_at = header.index("LEI"), header.index("ISIN")
            for row in reader:
                if len(row) <= max(lei_at, isin_at) or row[isin_at] not in left:
                    continue
                if _LEI.fullmatch(row[lei_at]):
                    isin = row[isin_at]
                    found.append(Found(source="gleif", key=isin, isin=isin, lei=row[lei_at]))
                    left.discard(isin)
                    if not left:
                        break
    except (OSError, UnicodeDecodeError, csv.Error, zipfile.BadZipFile) as exc:
        raise RegisterError(f"The file cannot be read: {exc}") from exc
    return found


def _opened(path: Path) -> IO[bytes]:
    if not zipfile.is_zipfile(path):
        return path.open("rb")
    with zipfile.ZipFile(path) as packed:
        names = [name for name in packed.namelist() if name.lower().endswith(".csv")]
        if len(names) != 1:
            raise RegisterError("The zip file should have one CSV file in it.")
        # The open member keeps the archive open until it is closed.
        return packed.open(names[0])


def ask_openfigi(
    wanted: Sequence[str],
    client: httpx.Client,
    *,
    wait: Callable[[float], None] = time.sleep,
) -> list[Found]:
    """The share class FIGI of each ISIN. Sends the ISINs and nothing else."""

    found: list[Found] = []
    for number, group in enumerate(_batches(wanted, _FIGI_JOBS)):
        if number:
            wait(_FIGI_PAUSE)
        try:
            answer = client.post(
                OPENFIGI_URL, json=[{"idType": "ID_ISIN", "idValue": isin} for isin in group]
            )
            answer.raise_for_status()
            rows = answer.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RegisterError(f"OpenFIGI did not answer as expected: {exc}") from exc
        if not isinstance(rows, list) or len(rows) != len(group):
            raise RegisterError("OpenFIGI did not answer as expected.")
        for isin, row in zip(group, rows, strict=True):
            if figi := _share_class(row):
                found.append(Found(source="openfigi", key=isin, isin=isin, figi=figi))
    return found


def _share_class(row: Any) -> str:
    """One FIGI for all the listings. When they differ, none is chosen."""

    listings = row.get("data") if isinstance(row, dict) else None
    if not isinstance(listings, list):
        return ""
    for level in ("shareClassFIGI", "compositeFIGI", "figi"):
        codes = {
            item[level]
            for item in listings
            if isinstance(item, dict) and isinstance(item.get(level), str) and item[level]
        }
        if codes:
            code = codes.pop()
            return code if not codes and _FIGI.fullmatch(code) else ""
    return ""


def _batches(items: Sequence[str], size: int) -> Iterator[Sequence[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _codes(code: str, isin: str = "") -> tuple[str, str]:
    """The ISIN and the ticker. A holding can be kept under its ISIN."""

    ticker, number = code.strip().upper(), isin.strip().upper()
    if looks_like_isin(ticker):
        return number or ticker, ""
    return number, ticker


def _name(name: str, isin: str, ticker: str) -> str:
    """A name that only repeats a code is not a name."""

    text = " ".join(name.split())
    return "" if text.upper() in {isin, ticker} else text
