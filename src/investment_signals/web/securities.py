"""The Securities pages: one record per security, and where each value comes from."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import yaml

from fi_tax import load_transactions
from fi_tax.errors import TaxInputError
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.security_match import (
    SAME,
    Decision,
    Join,
    Record,
    Review,
)
from investment_signals.plugins.investing.security_sources import register_path, sync_local
from investment_signals.plugins.investing.security_store import (
    FIELDS,
    SOURCES,
    Change,
    Chosen,
    Register,
    RegisterError,
    Security,
    SecurityRegister,
)
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import open_market

LABELS = {
    "name": "Name",
    "isin": "ISIN",
    "ticker": "Ticker or fund code",
    "currency": "Currency",
    "instrument": "Type",
    "figi": "FIGI",
    "lei": "LEI of the issuer",
}
# These name the security itself, so a difference in them is worth a look.
_CODES = ("isin", "ticker", "currency", "instrument")


@dataclass(frozen=True)
class Side:
    """One of the two securities in a question."""

    node: str
    id: int
    name: str
    isin: str
    tickers: str
    names: str
    sources: str


@dataclass(frozen=True)
class Question:
    left: Side
    right: Side
    why: str


@dataclass(frozen=True)
class SecurityRow:
    id: int
    name: str
    isin: str
    ticker: str
    kind: str
    sources: str
    differs: str


@dataclass(frozen=True)
class DecisionRow:
    id: int
    text: str
    day: str


@dataclass(frozen=True)
class SecuritiesPage:
    questions: tuple[Question, ...] = ()
    rows: tuple[SecurityRow, ...] = ()
    decisions: tuple[DecisionRow, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class FieldRow:
    label: str
    value: str
    source: str
    since: str
    rule: str
    others: tuple[str, ...]


@dataclass(frozen=True)
class RecordRow:
    source: str
    name: str
    isin: str
    ticker: str
    other: str
    since: str


@dataclass(frozen=True)
class JoinRow:
    """Why two codes are one security, and what takes the join apart."""

    text: str
    left: str
    right: str
    decision: int | None


@dataclass(frozen=True)
class SecurityPage:
    id: int
    title: str
    fields: tuple[FieldRow, ...]
    records: tuple[RecordRow, ...]
    joins: tuple[JoinRow, ...]
    history: tuple[tuple[str, str], ...]  # (day, text)
    merged_into: int | None = None


def register_of(paths: WebPaths) -> SecurityRegister:
    return SecurityRegister(register_path(paths.portfolio_path))


def synced(paths: WebPaths) -> Register:
    """The register after the local files are read into it. No network call."""

    holdings = load_portfolio(paths.portfolio_path).holdings
    try:
        path = paths.transactions_path
        trades = load_transactions(path) if path.exists() else []
    except (TaxInputError, OSError, UnicodeDecodeError):
        # Not read_trades: it gives an empty list, which would look like sold securities.
        trades = None
    try:
        watched = [item.ticker for item in load_watchlist(paths.watchlist_path)]
    except (WatchlistError, ValueError, yaml.YAMLError):
        watched = None
    try:
        return sync_local(paths.portfolio_path, holdings, trades, watched, open_market(paths))
    except (sqlite3.Error, OSError) as exc:
        raise RegisterError(f"The register cannot be read or saved: {exc}") from exc


def load_securities_page(paths: WebPaths) -> SecuritiesPage:
    try:
        register = synced(paths)
    except (PortfolioError, RegisterError) as exc:
        return SecuritiesPage(error=str(exc))
    return SecuritiesPage(
        questions=tuple(
            question for item in register.reviews if (question := _question(register, item))
        ),
        rows=tuple(_row(item) for item in register.securities),
        decisions=tuple(_decision(register, item) for item in reversed(register.decisions)),
    )


def load_security(paths: WebPaths, number: int) -> SecurityPage | None:
    """One security, or None when the register has never had it."""

    register = synced(paths)
    store = register_of(paths)
    history = tuple((item.day, _change(item)) for item in store.history(number))
    found = next((item for item in register.securities if item.id == number), None)
    if found is None:
        if not history:
            return None
        return SecurityPage(
            number, f"Security {number}", (), (), (), history, store.merged_into(number)
        )
    return SecurityPage(
        id=number,
        title=found.label,
        fields=tuple(_field(found.chosen.get(name), name) for name in FIELDS),
        records=tuple(_record(item) for item in found.records),
        joins=tuple(_join(item) for item in found.joins),
        history=history,
    )


def _question(register: Register, item: Review) -> Question | None:
    left, right = register.of(item.left), register.of(item.right)
    if left is None or right is None:
        return None
    if item.reason == "ticker":
        why = "Both use the same ticker, but it is not clear that they have the same ISIN."
    elif item.reason == "other-isin":
        why = "The name is the same, but the ISIN is not. A split or a merger can change an ISIN."
    else:
        why = f"The names are alike ({item.score:.0f} of 100), and no code confirms it."
    return Question(_side(left, item.left), _side(right, item.right), why)


def _side(item: Security, node: str) -> Side:
    return Side(
        node=node,
        id=item.id,
        name=item.label,
        isin=_all(item, "isin"),
        tickers=_all(item, "ticker"),
        names=_all(item, "name"),
        sources=_sources(item),
    )


def _all(item: Security, field: str) -> str:
    return ", ".join(
        dict.fromkeys(str(getattr(one, field)) for one in item.records if getattr(one, field))
    )


def _sources(item: Security) -> str:
    said = {one.source for one in item.records}
    return ", ".join(label for source, label in SOURCES.items() if source in said)


def _row(item: Security) -> SecurityRow:
    differs = [
        LABELS[name].split(" ")[0]
        for name in _CODES
        if name in item.chosen and _differs(item, name)
    ]
    return SecurityRow(
        id=item.id,
        name=item.label,
        isin=item.value("isin"),
        ticker=item.value("ticker"),
        kind=item.value("instrument"),
        sources=_sources(item),
        differs=", ".join(differs),
    )


def _differs(item: Security, field: str) -> bool:
    return bool(item.chosen[field].others)


def _decision(register: Register, item: Decision) -> DecisionRow:
    names = [
        f"{found.label} ({_code(node)})" if (found := register.of(node)) else _code(node)
        for node in (item.left, item.right)
    ]
    verdict = "are the same security" if item.verdict == SAME else "are different securities"
    return DecisionRow(item.id, f"{names[0]} and {names[1]} {verdict}.", item.day)


def _field(chosen: Chosen | None, name: str) -> FieldRow:
    if chosen is None:
        return FieldRow(LABELS[name], "", "", "", "No source has it.", ())
    return FieldRow(
        label=LABELS[name],
        value=chosen.value,
        source=SOURCES[chosen.source],
        since=chosen.since,
        rule=chosen.rule,
        others=tuple(f"{SOURCES[source]}: {value}" for value, source in chosen.others),
    )


def _record(item: Record) -> RecordRow:
    parts = [item.currency, item.instrument]
    parts += [
        f"{LABELS[name].split(' ')[0]} {code}"
        for name in ("figi", "lei")
        if (code := getattr(item, name))
    ]
    return RecordRow(
        source=SOURCES[item.source],
        name=item.name,
        isin=item.isin,
        ticker=item.ticker,
        other=", ".join(part for part in parts if part),
        since=item.seen_on.isoformat(),
    )


def _join(item: Join) -> JoinRow:
    left, right = _code(item.left), _code(item.right)
    if item.rule == "owner":
        text = f"You decided that {left} and {right} are the same security."
    else:
        text = f"{right} is the ticker of {left}, and no other ISIN uses it."
    return JoinRow(text, item.left, item.right, item.decision)


def _change(item: Change) -> str:
    source = SOURCES.get(item.source, "")
    if item.kind == "made":
        return f"Added. First seen in: {source}."
    if item.kind == "merged":
        return f"Security {item.old} became a part of security {item.new}."
    if item.kind == "split":
        return f"Security {item.new} was separated from security {item.old}."
    if item.kind in {"decided", "undone"}:
        verdict = "the same security" if item.field == SAME else "different securities"
        start = "You decided" if item.kind == "decided" else "You took back the decision"
        return f"{start} that {item.old} and {item.new} are {verdict}."
    label = LABELS.get(item.field, item.field)
    if not item.new:
        return f"{label} {item.old} was removed."
    if not item.old:
        return f"{label} is {item.new}. Source: {source}."
    return f"{label} changed from {item.old} to {item.new}. Source: {source}."


def _code(node: str) -> str:
    return node.split(":", 1)[1]
