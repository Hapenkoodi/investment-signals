"""Whether the dashboard answers and its scheduled jobs succeed, as a short message.

This module sends nothing: a scheduler runs ``investment-signals health`` and
delivers what it prints. A trouble is told once, and once more when it is over.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from investment_signals.web.watchdog import answers

_TRIES = 3
_WAIT_SECONDS = 20.0
_DASHBOARD = "dashboard"


@dataclass(frozen=True)
class UnitState:
    """What systemd knows about one unit of the user."""

    found: bool
    active: str = ""
    result: str = ""
    restarts: int = 0


@dataclass
class HealthMemory:
    """What has been told already."""

    troubles: set[str] = field(default_factory=set)
    restarts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class HealthRun:
    """``text`` is empty when nothing is new. ``well`` tells how things are now."""

    text: str
    well: bool
    memory: HealthMemory


def read_unit(name: str) -> UnitState | None:
    """The state of a unit, or None when systemd cannot be asked."""

    fields = "LoadState,ActiveState,Result,NRestarts"
    try:
        found = subprocess.run(
            ["systemctl", "--user", "show", f"--property={fields}", "--", name],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    values = dict(line.split("=", 1) for line in found.stdout.splitlines() if "=" in line)
    restarts = values.get("NRestarts", "")
    return UnitState(
        found=values.get("LoadState") == "loaded",
        active=values.get("ActiveState", ""),
        result=values.get("Result", ""),
        restarts=int(restarts) if restarts.isdecimal() else 0,
    )


def check_health(
    port: int,
    units: Sequence[str],
    memory: HealthMemory,
    *,
    everything: bool = False,
    now: datetime | None = None,
    ask: Callable[[int], bool] = answers,
    read: Callable[[str], UnitState | None] = read_unit,
    wait: Callable[[float], None] = time.sleep,
) -> HealthRun:
    """Compare the state now with what has been told."""

    # Each line is (key, trouble or not, the words for a trouble, the words when it is over).
    states: list[tuple[str, bool, str, str]] = []
    lines: list[str] = []
    fresh = HealthMemory(set(), dict(memory.restarts))
    up = _dashboard_answers(port, ask, wait)
    states.append(
        (_DASHBOARD, not up, "The dashboard does not answer.", "The dashboard answers again.")
    )
    for name in dict.fromkeys(units):
        short = name.removesuffix(".service")
        state = read(name)
        bad, trouble = _unit_trouble(short, state)
        if bad is None:  # It runs right now, so the last result is not known. Keep what was told.
            bad = name in memory.troubles
        states.append((name, bad, trouble, f"{short} works again."))
        if state is not None and state.found:
            before = memory.restarts.get(name)
            fresh.restarts[name] = state.restarts
            if before is not None and state.restarts != before and state.restarts:
                more = state.restarts - before if state.restarts > before else state.restarts
                times = "once" if more == 1 else f"{more} times"
                lines.append(f"systemd had to start {short} again {times}.")
    for key, bad, trouble, over in states:
        if bad:
            fresh.troubles.add(key)
        if bad and (everything or key not in memory.troubles):
            lines.append(trouble)
        elif not bad and key in memory.troubles:
            lines.append(over)
    well = not fresh.troubles
    if everything and not lines:
        lines.append("The dashboard answers, and the jobs have succeeded.")
    if not lines:
        return HealthRun("", well, fresh)
    moment = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    listed = "\n".join(f"- {line}" for line in lines)
    return HealthRun(f"Investment Signals {moment}\n\n{listed}", well, fresh)


def _dashboard_answers(
    port: int, ask: Callable[[int], bool], wait: Callable[[float], None]
) -> bool:
    # A restart after an update takes a moment, and it is not a trouble.
    for number in range(_TRIES):
        if number:
            wait(_WAIT_SECONDS)
        if ask(port):
            return True
    return False


def _unit_trouble(short: str, state: UnitState | None) -> tuple[bool | None, str]:
    if state is None:
        return True, f"The state of {short} could not be read from systemd."
    if not state.found:
        return True, f"systemd does not know {short}."
    failed = f"The last run of {short} failed. The reason is in: journalctl --user -u {short}"
    if state.active in {"activating", "reloading", "deactivating"}:
        return None, failed
    return state.active == "failed" or state.result not in {"", "success"}, failed


def load_health(path: Path) -> HealthMemory:
    """A missing or damaged file means that nothing has been told. A message is then repeated."""

    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return HealthMemory(
            {str(item) for item in saved["troubles"]},
            {str(name): int(count) for name, count in saved["restarts"].items()},
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return HealthMemory()


def save_health(path: Path, memory: HealthMemory) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as draft:
            json.dump({"troubles": sorted(memory.troubles), "restarts": memory.restarts}, draft)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
