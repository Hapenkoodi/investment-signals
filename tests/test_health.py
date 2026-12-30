"""A dashboard that is stuck is noticed, restarted, and told about."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from investment_signals import cli
from investment_signals.web import health
from investment_signals.web.health import (
    HealthMemory,
    HealthRun,
    UnitState,
    check_health,
    load_health,
    save_health,
)
from investment_signals.web.watchdog import CHECK_PATH, answers, start_watchdog

BACKUP = "backup.service"
WEB = "web.service"
GOOD = UnitState(True, "inactive", "success")
BAD = UnitState(True, "failed", "exit-code")
NOW = datetime(2026, 1, 2, 3, 4)


class _Site(HTTPServer):
    status = 200


class _Answer(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        assert self.path == CHECK_PATH
        self.send_response(self.server.status)  # type: ignore[attr-defined]
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture
def site() -> Iterator[_Site]:
    server = _Site(("127.0.0.1", 0), _Answer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _check(
    memory: HealthMemory,
    *,
    up: bool = True,
    everything: bool = False,
    **units: UnitState | None,
) -> HealthRun:
    states = {f"{name}.service": state for name, state in units.items()}
    return check_health(
        8000,
        list(states),
        memory,
        everything=everything,
        now=NOW,
        ask=lambda _port: up,
        read=lambda name: states[name],
        wait=lambda _seconds: None,
    )


# The watchdog


def test_only_an_answer_counts(site: _Site) -> None:
    port = site.server_address[1]
    assert answers(port)
    site.status = 303
    assert answers(port)
    site.status = 500
    assert not answers(port)
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        assert not answers(silent.getsockname()[1], timeout=0.1)


def test_systemd_is_told_only_while_the_dashboard_answers(site: _Site, tmp_path: Path) -> None:
    address = str(tmp_path / "notify")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
        systemd.bind(address)
        systemd.settimeout(5)
        stop = start_watchdog(
            site.server_address[1], {"NOTIFY_SOCKET": address, "WATCHDOG_USEC": "150000"}
        )
        assert stop is not None
        assert systemd.recv(100) == b"WATCHDOG=1"
        site.status = 500
        time.sleep(0.2)
        systemd.setblocking(False)
        with pytest.raises(BlockingIOError):
            while True:
                systemd.recv(100)
        time.sleep(0.3)
        with pytest.raises(BlockingIOError):
            systemd.recv(100)
        site.status = 200
        systemd.settimeout(5)
        assert systemd.recv(100) == b"WATCHDOG=1"
        stop.set()


@pytest.mark.parametrize(
    "environ", [{}, {"NOTIFY_SOCKET": "/x"}, {"NOTIFY_SOCKET": "/x", "WATCHDOG_USEC": "0"}]
)
def test_without_a_watchdog_nothing_starts(environ: dict[str, str]) -> None:
    assert start_watchdog(8000, environ) is None


# The message


def test_nothing_is_told_when_all_is_well() -> None:
    run = _check(HealthMemory(), backup=GOOD)
    assert (run.text, run.well) == ("", True)
    shown = _check(HealthMemory(), everything=True, backup=GOOD)
    assert "have succeeded" in shown.text


def test_a_trouble_is_told_once_and_once_when_it_is_over() -> None:
    first = _check(HealthMemory(), up=False, backup=BAD)
    assert first.text.startswith("Investment Signals 2026-01-02 03:04\n\n- The dashboard does not")
    assert "last run of backup failed" in first.text
    assert not first.well
    again = _check(first.memory, up=False, backup=BAD)
    assert (again.text, again.well) == ("", False)
    over = _check(again.memory, backup=GOOD)
    assert "The dashboard answers again." in over.text
    assert "backup works again." in over.text
    assert _check(over.memory, backup=GOOD).text == ""


def test_a_job_that_runs_now_changes_nothing() -> None:
    running = UnitState(True, "activating", "success")
    told = HealthMemory({BACKUP})
    assert _check(told, backup=running).text == ""
    assert _check(told, backup=running).memory.troubles == {BACKUP}
    assert _check(HealthMemory(), backup=running).well


def test_an_unknown_unit_and_a_silent_systemd_are_troubles() -> None:
    assert "does not know backup" in _check(HealthMemory(), backup=UnitState(False)).text
    assert "could not be read" in _check(HealthMemory(), backup=None).text


def test_a_restart_by_systemd_is_told() -> None:
    def web(restarts: int) -> UnitState:
        return UnitState(True, "active", "success", restarts)

    first = _check(HealthMemory(), web=web(3))
    assert first.text == ""
    more = _check(first.memory, web=web(4))
    assert "start web again once." in more.text
    assert _check(more.memory, web=web(4)).text == ""
    # A start by hand begins the count again.
    by_hand = _check(more.memory, web=web(0))
    assert by_hand.text == ""
    assert "again 2 times." in _check(by_hand.memory, web=web(2)).text


def test_a_short_break_is_not_a_trouble() -> None:
    replies = iter([False, False, True])
    waited: list[float] = []
    run = check_health(
        8000, [], HealthMemory(), ask=lambda _port: next(replies), wait=waited.append
    )
    assert run.text == ""
    assert len(waited) == 2


def test_the_memory_is_saved_and_a_damaged_one_is_forgotten(tmp_path: Path) -> None:
    path = tmp_path / "private" / "health-told.json"
    save_health(path, HealthMemory({BACKUP}, {WEB: 2}))
    assert load_health(path) == HealthMemory({BACKUP}, {WEB: 2})
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text('{"troubles": 3}', encoding="utf-8")
    assert load_health(path) == HealthMemory()


def test_the_command_prints_a_new_trouble_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("investment_signals.web.paths.health_path", lambda _p: tmp_path / "h.json")
    monkeypatch.setattr(cli, "_lock_private_files", lambda: None)
    monkeypatch.setattr(health, "_WAIT_SECONDS", 0)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = str(free.getsockname()[1])
    first = CliRunner().invoke(cli.app, ["health", "--port", port])
    assert "does not answer" in first.stdout
    assert first.exit_code == 1
    again = CliRunner().invoke(cli.app, ["health", "--port", port])
    assert (again.stdout, again.exit_code) == ("", 1)
