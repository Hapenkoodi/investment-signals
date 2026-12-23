"""The security register: one record per security, built from every source.

The register keeps what each source said, and the owner's decisions. The groups
and the chosen values are calculated from those two each time, so a decision
can be taken back without a trace of it left in the figures. What changed is
written to a history that is only added to.

It is a register beside the portfolio. Nothing here changes a holding or a trade.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from investment_signals.plugins.investing.security_match import (
    DIFFERENT,
    SAME,
    Cluster,
    Decision,
    Join,
    Matching,
    Record,
    Review,
    contradicts,
    match,
)

SOURCES = {
    "portfolio": "Holdings file",
    "trades": "Transactions",
    "nordnet": "Nordnet export",
    "op": "OP export",
    "watchlist": "Watchlist",
    "price": "Price source",
    "openfigi": "OpenFIGI",
    "gleif": "GLEIF",
}
FIELDS = ("name", "isin", "ticker", "currency", "instrument", "figi", "lei")
_OWN = ("portfolio", "nordnet", "op", "trades", "watchlist", "price", "openfigi")
# Which source is believed first when they disagree.
ORDER: dict[str, tuple[str, ...]] = {
    "name": _OWN,
    "isin": _OWN,
    "ticker": _OWN,
    "currency": ("price", "portfolio"),
    "instrument": ("portfolio", "trades"),
    "figi": ("openfigi",),
    "lei": ("gleif",),
}
# These files are read whole each time, so a name that is missing has been removed.
WHOLE = frozenset({"portfolio", "trades", "watchlist", "price"})
# These only add codes to a security another source has named.
_EXTRA = frozenset({"openfigi", "gleif"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS securities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    made_at TEXT NOT NULL,
    merged_into INTEGER
);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    seen_on TEXT NOT NULL,
    isin TEXT NOT NULL,
    ticker TEXT NOT NULL,
    name TEXT NOT NULL,
    currency TEXT NOT NULL,
    instrument TEXT NOT NULL,
    figi TEXT NOT NULL,
    lei TEXT NOT NULL,
    gone INTEGER NOT NULL DEFAULT 0,
    origin INTEGER,
    security_id INTEGER,
    UNIQUE (source, key)
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    made_at TEXT NOT NULL,
    verdict TEXT NOT NULL,
    left_node TEXT NOT NULL,
    right_node TEXT NOT NULL,
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS chosen (
    security_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (security_id, field)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    made_at TEXT NOT NULL,
    security_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    field TEXT NOT NULL,
    old TEXT NOT NULL,
    new TEXT NOT NULL,
    source TEXT NOT NULL
);
"""


class RegisterError(ValueError):
    """The decision cannot be saved, or the register cannot be read."""


@dataclass(frozen=True)
class Found:
    """What one source says now. The register gives it a number and a day."""

    source: str
    key: str
    isin: str = ""
    ticker: str = ""
    name: str = ""
    currency: str = ""
    instrument: str = ""
    figi: str = ""
    lei: str = ""


@dataclass(frozen=True)
class Chosen:
    """One value of a security, and why it was chosen over the others."""

    field: str
    value: str
    source: str
    since: str
    rule: str
    others: tuple[tuple[str, str], ...]  # (value, source) that say something else


@dataclass(frozen=True)
class Security:
    id: int
    chosen: dict[str, Chosen]
    records: tuple[Record, ...]
    joins: tuple[Join, ...]

    def value(self, field: str) -> str:
        found = self.chosen.get(field)
        return found.value if found else ""

    @property
    def label(self) -> str:
        return self.value("name") or self.value("ticker") or self.value("isin")


@dataclass(frozen=True)
class Change:
    day: str
    kind: str  # "made", "value", "merged", "split", "decided", or "undone"
    field: str
    old: str
    new: str
    source: str


@dataclass(frozen=True)
class Register:
    """Everything the pages show."""

    securities: tuple[Security, ...]
    reviews: tuple[Review, ...]
    decisions: tuple[Decision, ...]

    def of(self, node: str) -> Security | None:
        """The security of an ISIN or a ticker node."""

        for item in self.securities:
            if any(record.node == node for record in item.records):
                return item
        return None


def choose(records: Sequence[Record]) -> dict[str, Chosen]:
    """The value of each field: the first source in ``ORDER``, then its newest record."""

    chosen: dict[str, Chosen] = {}
    for field in FIELDS:
        order = ORDER[field]
        said = [
            (order.index(item.source), -item.seen_on.toordinal(), item.id, item)
            for item in records
            if item.source in order and getattr(item, field)
        ]
        if not said:
            continue
        said.sort()
        best = said[0][3]
        value = str(getattr(best, field))
        others = dict.fromkeys(
            (str(getattr(item, field)), item.source)
            for *_, item in said
            if getattr(item, field) != value
        )
        sources = {item.source for *_, item in said}
        if others:
            names = [SOURCES[name] for name in order if name in sources]
            rule = (
                f"The sources disagree. Order: {', '.join(names)}."
                if len(names) > 1
                else "The newest value of this source."
            )
        elif len(sources) > 1:
            rule = f"{len(sources)} sources agree."
        else:
            rule = "The only source."
        chosen[field] = Chosen(
            field, value, best.source, best.seen_on.isoformat(), rule, tuple(others)
        )
    return chosen


class SecurityRegister:
    """The register file. Every change is one transaction."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        # Transactions are opened by hand, so a read and the write it leads to are one step.
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def read(self) -> Register:
        with self._connect() as db:
            return _register(db)

    def sync(
        self,
        found: Collection[Found],
        whole: Collection[str] = (),
        *,
        now: datetime | None = None,
    ) -> Register:
        """Save what the sources say and work the securities out again.

        ``whole`` names the sources that were read completely. Their records
        that are no longer found are marked as gone.
        """

        moment = now or datetime.now(UTC)
        with self._connect() as db:
            for item in found:
                _save(db, item, moment)
            for source in whole:
                keys = {item.key for item in found if item.source == source}
                for row in db.execute("SELECT id, key FROM records WHERE source = ?", (source,)):
                    db.execute(
                        "UPDATE records SET gone = ? WHERE id = ?",
                        (int(row["key"] not in keys), row["id"]),
                    )
            return _rebuild(db, moment)

    def decide(
        self, left: str, right: str, verdict: str, *, now: datetime | None = None
    ) -> Register:
        """Save that two nodes are, or are not, the same security."""

        moment = now or datetime.now(UTC)
        if verdict not in {SAME, DIFFERENT}:
            raise RegisterError("Choose the same security or different securities.")
        with self._connect() as db:
            current = _register(db)
            one, two = current.of(left), current.of(right)
            if one is None or two is None or left == right:
                raise RegisterError("The securities have changed. Look at the list again.")
            decisions = _decisions(db)
            pair = Decision(0, verdict, left, right)
            rest = [item for item in decisions if {item.left, item.right} != {left, right}]
            if verdict == SAME and contradicts(_active(db), rest, pair):
                raise RegisterError(
                    "This would also join securities that you have marked as different. "
                    "Undo that decision first."
                )
            for item in decisions:
                if item not in rest:
                    _undo(db, item.id, moment)
            db.execute(
                "INSERT INTO decisions (made_at, verdict, left_node, right_node) "
                "VALUES (?, ?, ?, ?)",
                (moment.isoformat(timespec="seconds"), verdict, left, right),
            )
            for number in {one.id, two.id}:
                _log(db, moment, number, "decided", verdict, _code(left), _code(right), "owner")
            return _rebuild(db, moment)

    def undo(self, decision: int, *, now: datetime | None = None) -> Register:
        """Take a decision back. The rules then apply as if it had not been made."""

        moment = now or datetime.now(UTC)
        with self._connect() as db:
            made = next((item for item in _decisions(db) if item.id == decision), None)
            if made is None:
                raise RegisterError("The decision was already undone.")
            current = _register(db)
            touched = {item.id for node in (made.left, made.right) if (item := current.of(node))}
            _undo(db, decision, moment)
            for number in touched:
                _log(
                    db,
                    moment,
                    number,
                    "undone",
                    made.verdict,
                    _code(made.left),
                    _code(made.right),
                    "owner",
                )
            return _rebuild(db, moment)

    def history(self, security: int) -> tuple[Change, ...]:
        """What has changed in one security, the newest first."""

        with self._connect() as db:
            return tuple(
                Change(
                    str(row["made_at"])[:10],
                    row["kind"],
                    row["field"],
                    row["old"],
                    row["new"],
                    row["source"],
                )
                for row in db.execute(
                    "SELECT * FROM history WHERE security_id = ? ORDER BY id DESC", (security,)
                )
            )

    def merged_into(self, security: int) -> int | None:
        """The security this one is now a part of, or None."""

        with self._connect() as db:
            row = db.execute(
                "SELECT merged_into FROM securities WHERE id = ?", (security,)
            ).fetchone()
            return None if row is None else row["merged_into"]


def _code(node: str) -> str:
    return node.split(":", 1)[1]


def _save(db: sqlite3.Connection, item: Found, moment: datetime) -> None:
    """Add or change one record. The day moves only when what the source says changes."""

    if not item.isin and not item.ticker:
        return
    row = db.execute(
        "SELECT * FROM records WHERE source = ? AND key = ?", (item.source, item.key)
    ).fetchone()
    said = {field: getattr(item, field) for field in FIELDS}
    day = moment.astimezone().date().isoformat()
    if row is None:
        columns = ", ".join(FIELDS)
        marks = ", ".join("?" for _ in FIELDS)
        db.execute(
            f"INSERT INTO records (source, key, seen_on, {columns}) VALUES (?, ?, ?, {marks})",
            (item.source, item.key, day, *said.values()),
        )
        return
    if any(row[field] != value for field, value in said.items()):
        changes = ", ".join(f"{field} = ?" for field in FIELDS)
        db.execute(
            f"UPDATE records SET seen_on = ?, {changes} WHERE id = ?",
            (day, *said.values(), row["id"]),
        )


def _active(db: sqlite3.Connection) -> list[Record]:
    """The records that count now.

    A holding that was sold and removed is often the only place that knew both
    its ISIN and its ticker. That pair is still used while another source names
    the security, unless the holdings file now says otherwise.
    """

    rows = db.execute("SELECT * FROM records ORDER BY id").fetchall()
    here = [row for row in rows if not row["gone"] and row["source"] not in _EXTRA]
    mine = [row for row in here if row["source"] == "portfolio"]
    kept = [
        row
        for row in rows
        if row["gone"]
        and row["source"] == "portfolio"
        and row["isin"]
        and row["ticker"]
        and not any(row["isin"] == own["isin"] or row["ticker"] == own["ticker"] for own in mine)
        and any(row["isin"] == own["isin"] or row["ticker"] == own["ticker"] for own in here)
    ]
    isins = {row["isin"] for row in [*here, *kept] if row["isin"]}
    extra = [row for row in rows if row["source"] in _EXTRA and row["isin"] in isins]
    return [_record(row) for row in [*here, *kept, *extra]]


def _record(row: sqlite3.Row) -> Record:
    return Record(
        id=row["id"],
        source=row["source"],
        key=row["key"],
        seen_on=datetime.fromisoformat(row["seen_on"]).date(),
        **{field: row[field] for field in FIELDS},
    )


def _decisions(db: sqlite3.Connection) -> list[Decision]:
    return [
        Decision(
            row["id"],
            row["verdict"],
            row["left_node"],
            row["right_node"],
            str(row["made_at"])[:10],
        )
        for row in db.execute("SELECT * FROM decisions WHERE undone_at IS NULL ORDER BY id")
    ]


def _undo(db: sqlite3.Connection, decision: int, moment: datetime) -> None:
    db.execute(
        "UPDATE decisions SET undone_at = ? WHERE id = ?",
        (moment.isoformat(timespec="seconds"), decision),
    )


def _log(
    db: sqlite3.Connection,
    moment: datetime,
    security: int,
    kind: str,
    field: str = "",
    old: str = "",
    new: str = "",
    source: str = "",
) -> None:
    db.execute(
        "INSERT INTO history (made_at, security_id, kind, field, old, new, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (moment.isoformat(timespec="seconds"), security, kind, field, old, new, source),
    )


def _register(db: sqlite3.Connection) -> Register:
    """The register as it was last worked out."""

    records = _active(db)
    decisions = _decisions(db)
    found = match(records, decisions)
    numbers = {row["id"]: row["security_id"] for row in db.execute("SELECT * FROM records")}
    return _built(found, decisions, [numbers[item.records[0].id] for item in found.clusters])


def _built(found: Matching, decisions: Sequence[Decision], numbers: Sequence[int]) -> Register:
    securities = [
        Security(number, choose(cluster.records), cluster.records, cluster.joins)
        for number, cluster in zip(numbers, found.clusters, strict=True)
    ]
    securities.sort(key=lambda item: (item.label.casefold(), item.id))
    return Register(tuple(securities), found.reviews, tuple(decisions))


def _rebuild(db: sqlite3.Connection, moment: datetime) -> Register:
    """Match again, keep the numbers of the securities, and log what changed."""

    decisions = _decisions(db)
    found = match(_active(db), decisions)
    before = {
        row["id"]: (row["origin"], row["security_id"])
        for row in db.execute("SELECT * FROM records")
    }
    numbers = _number(db, found.clusters, before, moment)
    now_in = {
        record.id: number
        for number, cluster in zip(numbers, found.clusters, strict=True)
        for record in cluster.records
    }
    _log_moves(db, before, now_in, set(numbers), moment)
    db.execute("UPDATE records SET security_id = NULL")
    db.executemany(
        "UPDATE records SET security_id = ? WHERE id = ?",
        [(number, record) for record, number in now_in.items()],
    )
    register = _built(found, decisions, numbers)
    for item in register.securities:
        _log_values(db, item, moment)
    return register


def _number(
    db: sqlite3.Connection,
    clusters: Sequence[Cluster],
    before: dict[int, tuple[int | None, int | None]],
    moment: datetime,
) -> list[int]:
    """The number of each security.

    A record remembers the security it first belonged to. Joined securities use
    the oldest number, and each gets its own back when they are separated.
    """

    taken: set[int] = set()
    numbers: list[int] = []
    for cluster in clusters:
        origins = {before[record.id][0] for record in cluster.records}
        free = sorted(item for item in origins if item is not None and item not in taken)
        if free:
            number = free[0]
            renamed = [item for item in cluster.records if before[item.id][0] is None]
        else:
            made = db.execute(
                "INSERT INTO securities (made_at) VALUES (?)",
                (moment.isoformat(timespec="seconds"),),
            )
            number = int(made.lastrowid or 0)
            renamed = list(cluster.records)
            _log(db, moment, number, "made", source=cluster.records[0].source)
        db.executemany(
            "UPDATE records SET origin = ? WHERE id = ?", [(number, item.id) for item in renamed]
        )
        taken.add(number)
        numbers.append(number)
    return numbers


def _log_moves(
    db: sqlite3.Connection,
    before: dict[int, tuple[int | None, int | None]],
    now_in: dict[int, int],
    present: set[int],
    moment: datetime,
) -> None:
    moves = {
        (old, now_in[record])
        for record, (_origin, old) in before.items()
        if old is not None and record in now_in and old != now_in[record]
    }
    for old, new in sorted(moves):
        if old in present:
            _log(db, moment, new, "split", old=str(old), new=str(new))
            _log(db, moment, old, "split", old=str(old), new=str(new))
        else:
            _log(db, moment, new, "merged", old=str(old), new=str(new))
            _log(db, moment, old, "merged", old=str(old), new=str(new))
            db.execute("UPDATE securities SET merged_into = ? WHERE id = ?", (new, old))
    db.executemany(
        "UPDATE securities SET merged_into = NULL WHERE id = ?", [(item,) for item in present]
    )


def _log_values(db: sqlite3.Connection, item: Security, moment: datetime) -> None:
    saved = {
        row["field"]: row["value"]
        for row in db.execute("SELECT * FROM chosen WHERE security_id = ?", (item.id,))
    }
    for field in FIELDS:
        value, old = item.value(field), saved.get(field, "")
        if value == old:
            continue
        source = item.chosen[field].source if value else ""
        _log(db, moment, item.id, "value", field, old, value, source)
        db.execute("DELETE FROM chosen WHERE security_id = ? AND field = ?", (item.id, field))
        if value:
            db.execute(
                "INSERT INTO chosen (security_id, field, value, source) VALUES (?, ?, ?, ?)",
                (item.id, field, value, source),
            )
