"""The brochures of a listing, as files next to the list."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from investment_signals.core.memory import read_text_file
from investment_signals.plugins.forest.listings import ForestError

SUFFIXES = (".pdf", ".md", ".txt")
MAX_BYTES = 15_000_000
MAX_FILES = 10
MAX_CHARS = 200_000


def brochures(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(item for item in folder.iterdir() if item.suffix.lower() in SUFFIXES)


def add_brochure(folder: Path, name: str, content: bytes) -> Path:
    """Save a file that can be read as text. A file with the same name is replaced."""

    base = re.sub(r"[^\w-]+", "-", Path(name).stem).strip("-")[:60] or "brochure"
    suffix = Path(name).suffix.lower()
    if suffix not in SUFFIXES:
        raise ForestError("A brochure must be a PDF, .md, or .txt file.")
    if len(content) > MAX_BYTES:
        raise ForestError(f"A brochure can be at most {MAX_BYTES // 1_000_000} MB.")
    target = folder / f"{base}{suffix}"
    if not target.exists() and len(brochures(folder)) >= MAX_FILES:
        raise ForestError(f"A listing can have at most {MAX_FILES} brochures.")
    folder.mkdir(parents=True, exist_ok=True)
    draft = folder / f".new{suffix}"
    try:
        with os.fdopen(os.open(draft, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb") as out:
            out.write(content)
        if not brochure_text(draft).strip():
            raise ForestError("No text was found in the file. A scanned brochure cannot be read.")
        os.replace(draft, target)
    finally:
        draft.unlink(missing_ok=True)
    return target


def brochure_text(path: Path) -> str:
    try:
        return read_text_file(path)[:MAX_CHARS]
    except Exception as exc:  # A broken PDF fails in many ways inside the PDF reader.
        raise ForestError(f"{path.name.lstrip('.')} cannot be read.") from exc


def remove_brochures(folder: Path) -> None:
    if folder.is_dir():
        shutil.rmtree(folder)
