"""Releases from a company's own RSS or Atom feed.

The owner saves the address of each feed in a private file. A release is
untrusted text: it is reduced to plain text, and one that tries to override
instructions is dropped and counted.
"""

from __future__ import annotations

import os
import tempfile
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
from xml.parsers import expat

import yaml

from investment_signals.core.guardrails import injection_phrase
from investment_signals.plugins.investing.profile import shorten, web_address

MAX_ITEMS = 20
TITLE_LENGTH = 200
SUMMARY_LENGTH = 400
_MAX_ADDRESS = 500
_LOCAL_NAMES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home", ".arpa")

_ATOM = "{http://www.w3.org/2005/Atom}"
_RSS1 = "{http://purl.org/rss/1.0/}"
_DUBLIN = "{http://purl.org/dc/elements/1.1/}"
_ENTRIES = ("item", f"{_RSS1}item", f"{_ATOM}entry")


class FeedError(ValueError):
    """The address, the answer, or the saved file cannot be used. The text is shown to the user."""


@dataclass(frozen=True)
class Release:
    """One item of a feed. ``day`` is None when the feed does not date it."""

    title: str
    link: str
    day: date | None
    summary: str = ""


@dataclass(frozen=True)
class ParsedFeed:
    releases: tuple[Release, ...]
    # Items left out because they contained an instruction-override phrase.
    dropped: int = 0


@dataclass(frozen=True)
class SavedFeed:
    """The last answer of one feed. A failed fetch keeps the earlier releases."""

    address: str
    fetched_at: datetime | None
    releases: tuple[Release, ...] = ()
    dropped: int = 0
    error: str = ""


def check_address(text: str) -> str:
    """An https address on a public host name, or an error that says what is wrong."""

    address = text.strip()
    if len(address) > _MAX_ADDRESS or any(
        char.isspace() or not char.isprintable() for char in address
    ):
        raise FeedError("The address is too long or has a space in it.")
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
    except (UnicodeError, ValueError):
        raise FeedError("This is not a web address.") from None
    if parts.scheme != "https" or not host:
        raise FeedError("The address must start with https://.")
    if parts.username is not None or parts.password is not None:
        raise FeedError("The address must not contain a user name or a password.")
    if port not in (None, 443):
        raise FeedError("The address must not have a port number.")
    if "." not in host or host.endswith(_LOCAL_NAMES) or _is_ip(host):
        raise FeedError("The address must be a public web site, such as https://example.com/feed.")
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def feed_host(address: str) -> str:
    return (urlsplit(address).hostname or "").removeprefix("www.")


def load_feeds(path: Path) -> dict[str, str]:
    """Saved addresses by ticker. A missing file has none."""

    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        rows = {} if raw is None else raw["feeds"]
        found = {} if rows is None else dict(rows)
        # YAML reads an unquoted ON or NO as a truth value, which is not a ticker.
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in found.items()):
            raise FeedError("a feed needs a ticker and an address")
        return {key.strip().upper(): check_address(value) for key, value in found.items()}
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise FeedError(f"{path.name} cannot be read. Fix it or move it away.") from exc


def save_feeds(path: Path, changes: Mapping[str, str]) -> None:
    """Change the named tickers. An empty address removes the feed."""

    updated = load_feeds(path)
    for ticker, address in changes.items():
        key = ticker.strip().upper()
        if address.strip():
            updated[key] = check_address(address)
        else:
            updated.pop(key, None)
    text = "# News feeds (RSS or Atom) of your companies.\n" + yaml.safe_dump(
        {"feeds": updated}, sort_keys=True, allow_unicode=True
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the file and then moved, so a reader never sees half of it.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def parse_feed(content: bytes, address: str) -> ParsedFeed:
    """Read RSS 2.0, RSS 1.0, or Atom. ``address`` completes a relative link."""

    _refuse_doctype(content)
    try:
        root = ElementTree.fromstring(content)
    except (ElementTree.ParseError, LookupError, ValueError):
        raise FeedError("The answer is not an RSS or Atom feed.") from None
    if root.tag.rsplit("}", 1)[-1] not in {"rss", "RDF", "feed"}:
        raise FeedError("The answer is not an RSS or Atom feed.")
    found: list[Release] = []
    dropped = 0
    for entry in root.iter():
        if entry.tag not in _ENTRIES:
            continue
        title = _plain(_text(entry, "title"))
        summary = _plain(_text(entry, "description", "summary", "content"))
        if injection_phrase(f"{title} {summary}") is not None:
            dropped += 1
            continue
        if not title:
            continue
        found.append(
            Release(
                title=shorten(title, TITLE_LENGTH),
                link=_link(entry, address),
                day=_day(_text(entry, "pubDate", "published", "date", "updated")),
                summary=shorten(summary, SUMMARY_LENGTH),
            )
        )
    found.sort(key=lambda item: item.day or date.min, reverse=True)
    return ParsedFeed(tuple(found[:MAX_ITEMS]), dropped)


def load_fixture_feeds(directory: Path) -> dict[str, SavedFeed]:
    """The fictional releases of the demo, read with the same parser as a live feed."""

    found = {}
    for path in sorted((directory / "feeds").glob("*.xml")):
        ticker = path.stem.upper()
        address = f"https://{ticker.rsplit('.', 1)[0].lower()}.example/releases.xml"
        parsed = parse_feed(path.read_bytes(), address)
        found[ticker] = SavedFeed(address, None, parsed.releases, parsed.dropped)
    return found


def release_to_row(release: Release) -> dict[str, object]:
    return {
        "title": release.title,
        "link": release.link,
        "day": None if release.day is None else release.day.isoformat(),
        "summary": release.summary,
    }


def release_from_row(row: Mapping[str, object]) -> Release:
    day = row.get("day")
    return Release(
        title=str(row.get("title") or ""),
        link=web_address(row.get("link")),
        day=date.fromisoformat(day) if isinstance(day, str) else None,
        summary=str(row.get("summary") or ""),
    )


def _refuse_doctype(content: bytes) -> None:
    """A document type can define entities that grow without a limit, so none is accepted."""

    def refuse(*_args: object) -> None:
        raise FeedError("The feed has a document type definition, which is not accepted.")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = refuse
    try:
        parser.Parse(content, True)
    except (expat.ExpatError, LookupError, UnicodeError):
        raise FeedError("The answer is not an RSS or Atom feed.") from None


def _text(entry: ElementTree.Element, *names: str) -> str:
    """The first of the elements that has text. Other vocabularies may reuse a name."""

    for name in names:
        for space in ("", _ATOM, _RSS1, _DUBLIN):
            node = entry.find(f"{space}{name}")
            text = "" if node is None else "".join(node.itertext()).strip()
            if text:
                return text
    return ""


def _link(entry: ElementTree.Element, address: str) -> str:
    link = _text(entry, "link")
    if not link:
        for node in entry.findall(f"{_ATOM}link"):
            if node.get("rel", "alternate") == "alternate" and node.get("href"):
                link = node.get("href", "")
                break
    if not link:
        guid = entry.find("guid")
        if guid is not None and guid.get("isPermaLink", "true") == "true":
            link = (guid.text or "").strip()
    if not link:
        return ""
    try:
        return web_address(urljoin(address, link))
    except ValueError:
        return ""


def _day(text: str) -> date | None:
    """The day as the feed writes it. RSS uses mail dates and Atom uses ISO dates."""

    if not text:
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


class _Words(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in {"script", "style"}:
            self._hidden = tag
        # A block ends a word, but an emphasis inside one does not.
        if tag not in {"a", "b", "em", "i", "span", "strong", "sub", "sup"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == self._hidden:
            self._hidden = ""
        if tag in {"p", "div", "li", "td", "th", "h1", "h2", "h3", "h4"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _plain(text: str) -> str:
    """Words without markup and without characters that do not show."""

    reader = _Words()
    reader.feed(text)
    reader.close()
    joined = "".join(
        " " if char.isspace() else char
        for char in "".join(reader.parts)
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Co", "Cs"}
    )
    return " ".join(joined.split())


def _is_ip(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True
