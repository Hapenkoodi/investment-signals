"""Fetch company feeds without letting an address reach this machine or the home network.

The dashboard runs beside other devices, and a feed may redirect anywhere. Each
host is resolved here, every address must be public, and the connection goes to
the address that was checked, so a second DNS answer cannot change it.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from urllib.parse import urljoin, urlsplit

import httpx

from investment_signals import __version__
from investment_signals.plugins.investing.feeds import (
    FeedError,
    SavedFeed,
    check_address,
    parse_feed,
)
from investment_signals.plugins.investing.price_store import PriceStore

Resolver = Callable[[str], list[str]]
Fetcher = Callable[[str], bytes]

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 3
REFRESH_EVERY = timedelta(hours=3)
RETRY_AFTER = timedelta(hours=1)
_TIMEOUT_SECONDS = 10.0
_DEADLINE_SECONDS = 30.0
_WORKERS = 4
_USER_AGENT = (
    f"investment-signals/{__version__} (+https://github.com/Hapenkoodi/investment-signals)"
)
# These IPv6 ranges carry an IPv4 address inside, which may be a private one.
_TUNNELS = (ip_network("64:ff9b::/96"), ip_network("2002::/16"), ip_network("2001::/32"))

_lock = threading.Lock()
_running = False


def resolve_host(host: str) -> list[str]:
    try:
        rows = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FeedError("The web site of the address was not found.") from None
    return [str(row[4][0]) for row in rows]


def download_feed(
    address: str,
    *,
    resolve: Resolver = resolve_host,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> bytes:
    """The body of a feed. Every redirect goes through the same checks as the first address."""

    deadline = clock() + _DEADLINE_SECONDS
    current = check_address(address)
    # trust_env is off, so a proxy setting cannot take the connection elsewhere.
    with httpx.Client(
        transport=transport, timeout=_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
    ) as client:
        for _hop in range(MAX_REDIRECTS + 1):
            answer = _get(client, current, resolve, clock, deadline)
            if isinstance(answer, bytes):
                return answer
            try:
                target = urljoin(current, answer)
            except ValueError:
                raise FeedError(
                    "The web site redirects to something else than an address."
                ) from None
            current = check_address(target)
    raise FeedError("The address redirects too many times.")


def refresh_feeds(
    store: PriceStore,
    addresses: Mapping[str, str],
    *,
    now: datetime | None = None,
    fetch: Fetcher = download_feed,
) -> None:
    """Fetch the feeds that are due. A failed fetch keeps the releases saved earlier."""

    moment = now or datetime.now(UTC)
    due = [
        (ticker, address)
        for ticker, address in addresses.items()
        if _is_due(store.feed(ticker), address, moment)
    ]
    if not due:
        return

    def read(row: tuple[str, str]) -> SavedFeed:
        address = row[1]
        try:
            parsed = parse_feed(fetch(address), address)
        except FeedError as exc:
            return SavedFeed(address, moment, error=str(exc))
        return SavedFeed(address, moment, parsed.releases, parsed.dropped)

    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(due))) as pool:
        for (ticker, _address), found in zip(due, pool.map(read, due), strict=True):
            store.save_feed(ticker, found)


def schedule_feed_refresh(store: PriceStore, addresses: Mapping[str, str]) -> None:
    """Refresh in the background. A second call does nothing while one runs."""

    global _running
    wanted = dict(addresses)
    now = datetime.now(UTC)
    if not any(_is_due(store.feed(ticker), address, now) for ticker, address in wanted.items()):
        return
    with _lock:
        if _running:
            return
        _running = True

    def job() -> None:
        global _running
        try:
            refresh_feeds(store, wanted)
        finally:
            with _lock:
                _running = False

    threading.Thread(target=job, name="feed-refresh", daemon=True).start()


def reset_feed_refresh() -> None:
    """Allow the next refresh to start after a test."""

    global _running
    with _lock:
        _running = False


def _is_due(saved: SavedFeed | None, address: str, now: datetime) -> bool:
    if saved is None or saved.address != address or saved.fetched_at is None:
        return True
    age = now - saved.fetched_at
    # A clock that was set back must not stop the refresh for good.
    return age < timedelta(0) or age >= (RETRY_AFTER if saved.error else REFRESH_EVERY)


def _get(
    client: httpx.Client,
    address: str,
    resolve: Resolver,
    clock: Callable[[], float],
    deadline: float,
) -> bytes | str:
    """The body, or the target of a redirect."""

    host = urlsplit(address).hostname or ""
    number = _public_address(resolve(host))
    client.cookies.clear()
    try:
        with client.stream(
            "GET",
            httpx.URL(address).copy_with(host=number),
            headers={
                "Host": host,
                "User-Agent": _USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
                "Accept-Encoding": "identity",
            },
            # The certificate is still checked against the name, not the number.
            extensions={"sni_hostname": host},
        ) as response:
            if response.is_redirect:
                return response.headers["location"]
            if response.status_code != 200:
                raise FeedError(f"The web site answered with the code {response.status_code}.")
            # A packed answer could grow past the limit in one step.
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise FeedError("The web site sent the feed in a packed form.")
            body = bytearray()
            for chunk in response.iter_raw():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise FeedError("The feed is too large.")
                if clock() > deadline:
                    raise FeedError("The web site answered too slowly.")
            return bytes(body)
    except httpx.TimeoutException:
        raise FeedError("The web site did not answer in time.") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise FeedError("The web site could not be reached.") from None


def _public_address(numbers: list[str]) -> str:
    """One address to connect to. A single private one refuses the whole host."""

    try:
        found = [ip_address(number) for number in numbers]
    except ValueError:
        found = []
    if not found:
        raise FeedError("The web site of the address was not found.")
    if not all(_is_public(item) for item in found):
        raise FeedError("The address leads to a private network, so it was not opened.")
    return str(next((item for item in found if item.version == 4), found[0]))


def _is_public(item: IPv4Address | IPv6Address) -> bool:
    if isinstance(item, IPv6Address) and (
        item.ipv4_mapped is not None or any(item in network for network in _TUNNELS)
    ):
        return False
    return item.is_global and not item.is_multicast
