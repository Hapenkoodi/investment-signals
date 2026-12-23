"""Findings the owner has looked at and found correct, in a small local file."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path


class CheckedFileError(ValueError):
    """The file of checked findings cannot be read."""


@dataclass(frozen=True)
class Checked:
    key: str
    day: str


def load_checked(path: Path) -> tuple[Checked, ...]:
    """The checked findings, oldest first. A missing file is empty."""

    if not path.exists():
        return ()
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        return tuple(Checked(str(key), str(day)) for key, day in rows.items())
    except (OSError, ValueError, AttributeError) as exc:
        raise CheckedFileError(f"{path.name} cannot be read. Repair it or remove it.") from exc


def mark_checked(path: Path, key: str, *, today: date | None = None) -> None:
    rows = {item.key: item.day for item in load_checked(path)}
    rows[key] = (today or date.today()).isoformat()
    _save(path, rows)


def unmark(path: Path, key: str) -> bool:
    rows = {item.key: item.day for item in load_checked(path)}
    found = rows.pop(key, None) is not None
    if found:
        _save(path, rows)
    return found


def _save(path: Path, rows: dict[str, str]) -> None:
    draft = path.with_name(f".{path.name}.draft")
    with os.fdopen(os.open(draft, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as handle:
        json.dump(rows, handle, indent=2, ensure_ascii=False)
    os.replace(draft, path)
