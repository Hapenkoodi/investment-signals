"""What is new about the listings, as a message for a phone.

The message leaves this machine, so it has the names the owner gave and no
prices, areas, or links.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from investment_signals.plugins.forest.listings import ForestError, write_private
from investment_signals.plugins.forest.valuation import CHEAP, DROP, LIMIT, Valuation

_WORDS = {
    LIMIT: "at or below your limit per hectare",
    CHEAP: "far below the median of past sales",
    DROP: "the asking price has come down",
}
# A chat app would make a link or markup of these.
_ACTIVE = re.compile(r"[*`\[\]<>|~\\]|://|\.(?=\w)|(?i:media\s*:)")


def forest_message(items: Sequence[Valuation], told: frozenset[str]) -> tuple[str, frozenset[str]]:
    """The text, empty when nothing is new, and the keys to remember after it is sent."""

    lines = []
    for item in items:
        fresh = [_WORDS[notice.kind] for notice in item.notices if notice.key not in told]
        if fresh:
            name = " ".join(_ACTIVE.sub(" ", item.listing.name).split())
            lines.append(f"- {name}: {', '.join(fresh)}")
    current = frozenset(notice.key for item in items for notice in item.notices)
    return "\n".join(["Forest listings", *lines]) if lines else "", current


def load_told(path: Path) -> frozenset[str]:
    if not path.exists():
        return frozenset()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("list")
        return frozenset(str(item) for item in raw)
    except (OSError, ValueError) as exc:
        raise ForestError(f"{path.name} cannot be read. Remove it to start again.") from exc


def save_told(path: Path, told: frozenset[str]) -> None:
    write_private(path, json.dumps(sorted(told)) + "\n")
