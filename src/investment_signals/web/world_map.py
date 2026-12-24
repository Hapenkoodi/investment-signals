"""A world map of the country weights. The outlines are in the package, so nothing is fetched."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path

from markupsafe import Markup

UNKNOWN = "Unknown"
# The lower end of each step, and how the legend names it.
STEPS = ((0.0, "Under 3%"), (0.03, "3–10%"), (0.10, "10–30%"), (0.30, "Over 30%"))


@dataclass(frozen=True)
class WorldMap:
    svg: Markup
    not_drawn: tuple[str, ...]  # Places that are too small for this map, or an unknown name.


@dataclass(frozen=True)
class _Outlines:
    width: int
    height: int
    paths: tuple[tuple[str, str], ...]
    by_name: dict[str, int]


def draw(countries: Sequence[tuple[str, float]]) -> WorldMap:
    """``countries`` are shares of the invested capital."""

    outlines = _outlines()
    weights: dict[int, float] = {}
    missing = []
    for name, weight in countries:
        index = outlines.by_name.get(_key(name))
        if index is not None:
            weights[index] = weights.get(index, 0.0) + weight
        elif name != UNKNOWN:
            missing.append(name)
    parts = [
        f'<svg class="chart world-map" viewBox="0 0 {outlines.width * 10} {outlines.height * 10}"'
        ' role="img" aria-label="World map of the country weights. The list has the same figures.">'
    ]
    for index, (name, path) in enumerate(outlines.paths):
        share = weights.get(index, 0.0)
        if share > 0:
            parts.append(
                f'<path class="land-{step(share)}" d="{path}">'
                f"<title>{escape(name)}: {share * 100:.1f}%</title></path>"
            )
        else:
            parts.append(f'<path d="{path}"/>')
    parts.append("</svg>")
    return WorldMap(Markup("".join(parts)), tuple(missing))


def step(share: float) -> int:
    """1 is the smallest share and 4 the largest."""

    return sum(share >= low for low, _label in STEPS)


@cache
def _outlines() -> _Outlines:
    file = Path(__file__).with_name("world_map.json")
    raw = json.loads(file.read_text(encoding="utf-8"))
    rows = raw["countries"]
    return _Outlines(
        width=raw["width"],
        height=raw["height"],
        paths=tuple((row["names"][0], row["path"]) for row in rows),
        by_name={_key(name): index for index, row in enumerate(rows) for name in row["names"]},
    )


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()
