"""The dashboard runs for days, so nothing may leave files open."""

from __future__ import annotations

import gc
import sqlite3
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from investment_signals.plugins.investing import price_store
from investment_signals.plugins.investing.price_store import PriceStore

DAY = date(2026, 1, 2)


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[sqlite3.Connection]]:
    """Every connection the price store opens. Holding them keeps Python from closing them."""

    connections: list[sqlite3.Connection] = []
    connect = sqlite3.connect

    def remember(path: Path) -> sqlite3.Connection:
        connections.append(connect(path))
        return connections[-1]

    monkeypatch.setattr(price_store.sqlite3, "connect", remember)
    yield connections
    for connection in connections:
        connection.close()


def _is_closed(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def test_price_store_closes_the_file_after_each_use(
    tmp_path: Path, opened: list[sqlite3.Connection]
) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    store.replace_bars("NOVA", [(DAY, 10.0)])

    assert store.latest_day() == DAY
    assert len(opened) >= 3
    assert all(_is_closed(connection) for connection in opened)


def test_price_store_closes_the_file_and_keeps_the_old_rows_after_an_error(
    tmp_path: Path, opened: list[sqlite3.Connection]
) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    store.replace_bars("NOVA", [(DAY, 10.0)])

    with pytest.raises(sqlite3.IntegrityError):
        store.replace_bars("NOVA", [(DAY, 11.0), (DAY, 12.0)])

    assert all(_is_closed(connection) for connection in opened)
    assert [bar.close for bar in store.bars("NOVA")] == [10.0]


def test_a_price_refresh_releases_the_files_of_the_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    released = threading.Event()
    collect = gc.collect

    def note() -> int:
        released.set()
        return collect()

    monkeypatch.setattr(price_store.gc, "collect", note)
    price_store.schedule_price_refresh(
        PriceStore(tmp_path / "prices.sqlite"),
        ["NOVA"],
        [],
        today=DAY,
        fetch_bars=lambda _symbol, _start, _end: [(DAY, 10.0)],
        fetch_info=lambda _ticker: None,
    )

    assert released.wait(10)
