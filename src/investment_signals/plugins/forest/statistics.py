"""Prices of past forest sales, from the National Land Survey of Finland.

The statistics service is open and free, and its data has the CC BY 4.0
license. The same tables are asked for the whole country every time, so the
service does not learn which municipalities the owner follows.
https://www.maanmittauslaitos.fi/kiinteistotietojen-rajapintapalvelut/kiinteistokauppojen-tilastopalvelu-rest
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx

from investment_signals import __version__
from investment_signals.plugins.forest.listings import ForestError, write_private

BASE = "https://khr.maanmittauslaitos.fi/tilastopalvelu/rest/1.1"
CREDIT = "National Land Survey of Finland, purchase price register, CC BY 4.0"
# The service itself warns against comparing averages of fewer sales than this.
ENOUGH_SALES = 30
MAX_BYTES = 10_000_000
FORMAT = 1


@dataclass(frozen=True)
class SizeClass:
    label: str
    above: Decimal
    upto: Decimal | None
    count_id: int
    median_id: int

    def has(self, area: Decimal) -> bool:
        return area > self.above and (self.upto is None or area <= self.upto)


# Tables 4.4: only forest land, unbuilt, representative sales.
SIZES = (
    SizeClass("2–5 ha", Decimal(2), Decimal(5), 4411, 4413),
    SizeClass("5–10 ha", Decimal(5), Decimal(10), 4421, 4423),
    SizeClass("over 10 ha", Decimal(10), None, 4431, 4433),
)
# From the nearest area to the widest.
LEVELS = ("KUNTA", "SEUTUKUNTA", "MAAKUNTA", "MAA")


@dataclass(frozen=True)
class Region:
    name: str
    level: str
    inside: tuple[int, ...]  # Ids of the wider regions.


@dataclass(frozen=True)
class Statistics:
    year: int
    updated: str
    regions: dict[int, Region]
    # Number of sales and median price per hectare, by region and size class.
    sales: dict[tuple[int, str], tuple[int, Decimal]]
    source: str = CREDIT


@dataclass(frozen=True)
class Benchmark:
    """The past sales one listing is compared with."""

    region: str
    level: str
    size: str
    year: int
    sales: int
    median_per_ha: Decimal


def find_benchmark(book: Statistics, municipality: str, area: Decimal) -> Benchmark | None:
    """The nearest area with enough sales of the same size class. None when there is none."""

    size = next((item for item in SIZES if item.has(area)), None)
    home = _municipality(book, municipality)
    if size is None or home is None:
        return None
    around = [home, *book.regions[home].inside]
    for level in LEVELS:
        for region_id in around:
            region = book.regions.get(region_id)
            if region is None or region.level != level:
                continue
            count, median = book.sales.get((region_id, size.label), (0, Decimal(0)))
            if count >= ENOUGH_SALES and median > 0:
                return Benchmark(region.name, level, size.label, book.year, count, median)
    return None


def knows_municipality(book: Statistics, name: str) -> bool:
    return _municipality(book, name) is not None


def _municipality(book: Statistics, name: str) -> int | None:
    wanted = name.strip().casefold()
    return next(
        (
            key
            for key, region in book.regions.items()
            if region.level == "KUNTA" and region.name.casefold() == wanted
        ),
        None,
    )


def download_statistics(client: httpx.Client, *, today: date) -> Statistics:
    """The last full year for every region and size class."""

    year = today.year - 1
    regions = {
        int(row["id"]): Region(
            str(row["title"]["fi"]), str(row["category"]), tuple(int(x) for x in row["memberOf"])
        )
        for row in _get(client, "/regions")
        if row["category"] in LEVELS
    }
    sales: dict[tuple[int, str], tuple[int, Decimal]] = {}
    for size in SIZES:
        counts, medians = (
            {
                int(row["region"]): Decimal(str(row["value"]))
                for row in _get(client, f"/indicators/{indicator}/data?years={year}")
                if int(row["region"]) in regions and int(row["year"]) == year
            }
            for indicator in (size.count_id, size.median_id)
        )
        for region_id, count in counts.items():
            if region_id in medians:
                sales[region_id, size.label] = (int(count), medians[region_id])
    if not regions or not sales:
        raise ForestError(f"The statistics service has no forest sales for {year}.")
    info = _get(client, f"/indicators/{SIZES[-1].median_id}")
    return Statistics(year, str(info["data-updated"])[:10], regions, sales)


def _get(client: httpx.Client, path: str) -> Any:
    agent = f"investment-signals/{__version__}"
    body = bytearray()
    try:
        with client.stream("GET", BASE + path, headers={"User-Agent": agent}) as answer:
            answer.raise_for_status()
            for part in answer.iter_bytes():
                body += part
                if len(body) > MAX_BYTES:
                    raise ForestError("The statistics service sent too much data.")
        return json.loads(body)
    except httpx.HTTPError as exc:
        raise ForestError("The statistics service did not answer. Try again later.") from exc
    except ValueError as exc:
        if isinstance(exc, ForestError):
            raise
        raise ForestError("The statistics service sent something unexpected.") from exc


def refresh_statistics(
    path: Path, *, today: date, client: httpx.Client | None = None
) -> Statistics:
    """Download and save. A failed download keeps the file saved earlier."""

    try:
        if client is not None:
            book = download_statistics(client, today=today)
        else:
            with httpx.Client(timeout=30, follow_redirects=False) as own:
                book = download_statistics(own, today=today)
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        if isinstance(exc, ForestError):
            raise
        raise ForestError("The statistics service sent something unexpected.") from exc
    save_statistics(path, book)
    return book


def save_statistics(path: Path, book: Statistics) -> None:
    data = {
        "format": FORMAT,
        "source": book.source,
        "year": book.year,
        "updated": book.updated,
        "regions": [
            {"id": key, "name": item.name, "level": item.level, "inside": list(item.inside)}
            for key, item in book.regions.items()
        ],
        "sales": [
            {"region": region, "size": size, "count": count, "median": str(median)}
            for (region, size), (count, median) in book.sales.items()
        ],
    }
    write_private(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def load_statistics(path: Path) -> Statistics | None:
    """None before the first download."""

    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["format"] != FORMAT:
            raise ValueError("format")
        return Statistics(
            int(raw["year"]),
            str(raw["updated"]),
            {
                int(row["id"]): Region(row["name"], row["level"], tuple(row["inside"]))
                for row in raw["regions"]
            },
            {
                (int(row["region"]), row["size"]): (int(row["count"]), Decimal(row["median"]))
                for row in raw["sales"]
            },
            str(raw["source"]),
        )
    except (OSError, KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ForestError(f"{path.name} cannot be read. Update the statistics again.") from exc
