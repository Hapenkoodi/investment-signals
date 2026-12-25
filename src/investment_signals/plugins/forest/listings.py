"""Listings the owner follows, in ``forest/listings.yaml`` among the private files.

The owner types a listing, pastes its text, or gives a link that
``listing_page.py`` reads. Code reads the area, price, and volume of timber
from a pasted text.
"""

from __future__ import annotations

import os
import re
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import yaml

MAX_TEXT = 20_000
MAX_LISTINGS = 200
_MAX_NUMBER = Decimal("1000000000")
_SPACES = "[   ]"
_NUMBER = rf"\d{{1,3}}(?:{_SPACES}\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*"
# "4 400 €/ha" is a price per hectare and "110 m³/ha" is a density, not a total.
_NOT_PER = rf"(?!{_SPACES}*(?:/|per\b))"
_AREA = re.compile(
    rf"(?<![\d.,/])({_NUMBER}){_SPACES}*(?:ha|hehtaaria|hectares)\b{_NOT_PER}", re.IGNORECASE
)
_PRICE = re.compile(
    rf"(?<![\d.,])({_NUMBER}){_SPACES}*(?:€|euroa\b|euros\b|eur\b){_NOT_PER}", re.IGNORECASE
)
_TIMBER = re.compile(
    rf"(?<![\d.,])({_NUMBER}){_SPACES}*(?:k-?)?(?:m³|m3\b|kuutiota\b|mottia\b){_NOT_PER}",
    re.IGNORECASE,
)


class ForestError(ValueError):
    """Something the owner can correct. The text is shown as it is."""


@dataclass(frozen=True)
class PricePoint:
    day: date
    eur: Decimal


@dataclass(frozen=True)
class Listing:
    id: str
    name: str
    municipality: str
    area_ha: Decimal
    prices: tuple[PricePoint, ...]  # Oldest first. The last one is the asking price now.
    timber_m3: Decimal | None = None
    limit_per_ha: Decimal | None = None
    link: str = ""
    text: str = ""

    @property
    def price_eur(self) -> Decimal:
        return self.prices[-1].eur


def read_number(text: str, label: str, *, thousands_dot: bool = False) -> Decimal:
    """A number as people type it in Finland: ``85 000``, ``12,5``, or ``85.000`` for a price."""

    plain = re.sub(r"\s", "", text)
    if "," in plain and "." in plain:
        plain = plain.replace(".", "").replace(",", ".")
    elif thousands_dot and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", plain):
        plain = plain.replace(".", "")
    else:
        plain = plain.replace(",", ".")
    try:
        value = Decimal(plain)
    except InvalidOperation:
        raise ForestError(f"{label} is not a number.") from None
    if not value.is_finite() or not 0 < value <= _MAX_NUMBER:
        raise ForestError(f"{label} must be greater than zero.")
    return value


def _from_text(text: str, pattern: re.Pattern[str], label: str, *, dots: bool = False) -> Decimal:
    found = {read_number(item, label, thousands_dot=dots) for item in pattern.findall(text)}
    if len(found) == 1:
        return found.pop()
    if not found:
        raise ForestError(f"{label} is missing. Type it, or paste a text that has it.")
    raise ForestError(f"The text has more than one value for {label.lower()}. Type the right one.")


def make_listing(
    *,
    name: str,
    municipality: str,
    area: str = "",
    price: str = "",
    timber: str = "",
    limit: str = "",
    link: str = "",
    text: str = "",
    today: date,
    before: Listing | None = None,
) -> Listing:
    """Check a form. An empty area, price, or volume is read from the pasted text."""

    name, municipality, text = " ".join(name.split()), " ".join(municipality.split()), text.strip()
    if not name or len(name) > 100:
        raise ForestError("Give a name of at most 100 characters.")
    if not municipality or len(municipality) > 60:
        raise ForestError("Give the municipality. Past sales are compared by it.")
    if len(text) > MAX_TEXT:
        raise ForestError(f"The text can be at most {MAX_TEXT} characters.")
    area_ha = read_number(area, "Area") if area.strip() else _from_text(text, _AREA, "Area")
    eur = (
        read_number(price, "Price", thousands_dot=True)
        if price.strip()
        else _from_text(text, _PRICE, "Price", dots=True)
    )
    timber_m3 = None
    if timber.strip():
        timber_m3 = read_number(timber, "Volume of timber", thousands_dot=True)
    elif before is None and _TIMBER.search(text):
        timber_m3 = _from_text(text, _TIMBER, "Volume of timber", dots=True)
    per_ha = read_number(limit, "Your limit", thousands_dot=True) if limit.strip() else None
    prices = before.prices if before else ()
    if not prices or prices[-1].eur != eur:
        # Two changes on one day are a correction, not a price history.
        prices = (*(item for item in prices if item.day != today), PricePoint(today, eur))
    return Listing(
        id=before.id if before else uuid.uuid4().hex[:8],
        name=name,
        municipality=municipality,
        area_ha=area_ha,
        prices=prices,
        timber_m3=timber_m3,
        limit_per_ha=per_ha,
        link=_link(link),
        text=text,
    )


def _link(text: str) -> str:
    link = text.strip()
    if not link:
        return ""
    try:
        parts = urlsplit(link)
    except ValueError:
        parts = urlsplit("")
    if parts.scheme not in {"http", "https"} or not parts.hostname or len(link) > 500:
        raise ForestError("The link must start with https:// or http://.")
    return link


def load_listings(path: Path) -> list[Listing]:
    """A missing file is an empty list."""

    if not path.exists():
        return []
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        found = [_listing(row) for row in raw["listings"]]
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ForestError(f"{path.name} cannot be read. Correct the file or remove it.") from exc
    if len({item.id for item in found}) != len(found):
        raise ForestError(f"{path.name} has the same id twice.")
    return found


def _listing(row: dict[str, object]) -> Listing:
    prices = row["prices"]
    identity = str(row["id"])
    if not isinstance(prices, list) or not prices or not re.fullmatch(r"[0-9a-z-]{1,40}", identity):
        raise ValueError("listing")
    timber, limit = row.get("timber_m3"), row.get("limit_per_ha")
    return Listing(
        id=identity,
        name=str(row["name"]),
        municipality=str(row["municipality"]),
        area_ha=_saved(row["area_ha"]),
        prices=tuple(
            PricePoint(date.fromisoformat(str(item["day"])), _saved(item["eur"])) for item in prices
        ),
        timber_m3=None if timber is None else _saved(timber),
        limit_per_ha=None if limit is None else _saved(limit),
        link=_link(str(row.get("link") or "")),
        text=str(row.get("text") or ""),
    )


def _saved(value: object) -> Decimal:
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError("number")
    return number


def save_listings(path: Path, listings: Sequence[Listing]) -> None:
    rows = []
    for item in listings:
        row: dict[str, object] = {
            "id": item.id,
            "name": item.name,
            "municipality": item.municipality,
            "area_ha": str(item.area_ha),
            "prices": [{"day": p.day.isoformat(), "eur": str(p.eur)} for p in item.prices],
        }
        optional = {
            "timber_m3": item.timber_m3 and str(item.timber_m3),
            "limit_per_ha": item.limit_per_ha and str(item.limit_per_ha),
            "link": item.link,
            "text": item.text,
        }
        rows.append(row | {key: value for key, value in optional.items() if value})
    write_private(path, yaml.safe_dump({"listings": rows}, allow_unicode=True, sort_keys=False))


def write_private(path: Path, text: str) -> None:
    """Replace the file in one step. Only the owner can read it."""

    path.parent.mkdir(parents=True, exist_ok=True)
    handle, draft = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(draft, path)
    except BaseException:
        Path(draft).unlink(missing_ok=True)
        raise


def put_listing(path: Path, listing: Listing) -> None:
    """Add a listing, or replace the one with the same id."""

    rows = load_listings(path)
    if any(item.id == listing.id for item in rows):
        rows = [listing if item.id == listing.id else item for item in rows]
    elif len(rows) >= MAX_LISTINGS:
        raise ForestError(f"At most {MAX_LISTINGS} listings can be followed.")
    else:
        rows.append(listing)
    save_listings(path, rows)


def remove_listing(path: Path, listing_id: str) -> None:
    rows = load_listings(path)
    kept = [item for item in rows if item.id != listing_id]
    if len(kept) == len(rows):
        raise ForestError("That listing is not on the list.")
    save_listings(path, kept)
