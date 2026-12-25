"""Read one listing from its own page, when the owner gives the link.

Only Metsätilat.fi is known. One press reads one page: nothing is searched,
followed, or read on a schedule. The seller's contact details are left out.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from investment_signals import __version__
from investment_signals.plugins.forest.listings import (
    MAX_TEXT,
    ForestError,
    Listing,
    load_listings,
    make_listing,
    put_listing,
)

SITE = "Metsätilat.fi"
MAX_BYTES = 5_000_000
_HOSTS = {"metsatilat.fi", "www.metsatilat.fi"}
_PATH = re.compile(r"/(?:[a-z]{2}/)?osta/(\d{4,12})/?")
_PROPERTY_ID = re.compile(r"\b\d{1,3}-\d{1,3}-\d{1,4}-\d{1,4}\b")
_HIDDEN = {"script", "style", "noscript", "svg", "template"}
_UNKNOWN = "The page was not understood. Add the listing by hand."


def listing_address(link: str) -> str:
    """The Finnish page of the listing. Any other address is refused, so no other host is opened."""

    try:
        parts = urlsplit(link.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        host, port, parts = None, None, urlsplit("")
    found = _PATH.fullmatch(parts.path)
    if parts.scheme not in {"http", "https"} or host not in _HOSTS or port or found is None:
        raise ForestError(
            f"Only a listing at {SITE} can be read, such as "
            "https://www.metsatilat.fi/osta/123456789. Add others by hand."
        )
    return f"https://www.metsatilat.fi/osta/{found.group(1)}"


def fetch_page(address: str, client: httpx.Client | None = None) -> str:
    """The page as text. A redirect is not followed."""

    own = client or httpx.Client(timeout=20)
    try:
        with own.stream(
            "GET", address, headers={"User-Agent": f"investment-signals/{__version__}"}
        ) as answer:
            if answer.status_code in {404, 410}:
                raise ForestError(f"{SITE} does not have this listing any more.")
            if answer.status_code != 200:
                raise ForestError(f"{SITE} did not give the page. Try again later.")
            body = bytearray()
            for part in answer.iter_bytes():
                body += part
                if len(body) > MAX_BYTES:
                    raise ForestError("The page is too large to read.")
    except httpx.HTTPError as exc:
        raise ForestError(f"{SITE} did not answer. Try again later.") from exc
    finally:
        if client is None:
            own.close()
    return body.decode("utf-8", errors="replace")


class _Lines(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._hidden += tag in _HIDDEN

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN and self._hidden:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        line = " ".join(data.split())
        if line and not self._hidden:
            self.lines.append(line)


def read_page(page: str) -> dict[str, str]:
    """The fields of the form. The totals are above the description, so only those are read."""

    parser = _Lines()
    parser.feed(page)
    parser.close()
    lines = parser.lines
    try:
        number = lines.index("Kohdenumero")
        start = lines.index("Kuvaus", number)
    except ValueError:
        raise ForestError(_UNKNOWN) from None
    if number < 2:
        raise ForestError(_UNKNOWN)
    title, municipality, top = lines[number - 2], lines[number - 1], lines[number:start]
    end = next(
        (
            index
            for index in range(start, len(lines))
            if lines[index] in {"Ladattavat aineistot", "Hintatiedot", "Kysymykset"}
        ),
        None,
    )
    if end is None:
        # Without the end, the contact details could come along.
        raise ForestError(_UNKNOWN)
    offers = _after(top, "Tarjoa viimeistään")
    text = [title, *([f"Tarjoa viimeistään {offers}"] if offers else []), *lines[start + 1 : end]]
    # The property id is in the text. In the name it would look like a figure to the note.
    name = " ".join(_PROPERTY_ID.sub(" ", title).split())
    return {
        "name": (name or municipality)[:100].strip(),
        "municipality": municipality,
        "area": _number(_after(top, "Pinta-ala"), "ha"),
        "price": _number(_after(top, "Hintapyyntö"), "€"),
        "timber": _number(_after(top, "Ainespuun määrä"), "m³"),
        "text": "\n".join(text)[:MAX_TEXT],
    }


def _after(lines: Sequence[str], label: str) -> str:
    return next((value for name, value in zip(lines, lines[1:], strict=False) if name == label), "")


def _number(value: str, unit: str) -> str:
    found = re.fullmatch(rf"(?:n\.\s*)?(\d[\d\s.,]*?)\s*{unit}", value)
    return found.group(1) if found else ""


def add_from_link(
    path: Path, link: str, *, today: date, client: httpx.Client | None = None
) -> Listing:
    """Add the listing, or bring the one with the same link up to date.

    The owner's name, municipality, and limit stay. A new price goes to the history.
    """

    address = listing_address(link)
    before = next((x for x in load_listings(path) if _same(x.link, address)), None)
    found = read_page(fetch_page(address, client))
    if not found["area"] or not found["price"]:
        missing = "area" if not found["area"] else "asking price"
        raise ForestError(f"The page does not tell the {missing}. Add the listing by hand.")
    timber = found["timber"]
    if before is not None and not timber and before.timber_m3:
        timber = str(before.timber_m3)
    listing = make_listing(
        name=before.name if before else found["name"],
        municipality=before.municipality if before else found["municipality"],
        area=found["area"],
        price=found["price"],
        timber=timber,
        limit=str(before.limit_per_ha) if before and before.limit_per_ha else "",
        link=address,
        text=found["text"],
        today=today,
        before=before,
    )
    put_listing(path, listing)
    return listing


def _same(link: str, address: str) -> bool:
    try:
        return listing_address(link) == address
    except ForestError:
        return False


def can_be_read(link: str) -> bool:
    try:
        return bool(listing_address(link))
    except ForestError:
        return False
