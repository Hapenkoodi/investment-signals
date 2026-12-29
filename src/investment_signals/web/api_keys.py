"""The keys of the import API, and the check of every request to it.

Another system gets a key of its own. A key can only send what it was made for,
and removing it does not touch the others. Only a hash of a key is saved. A key
is 256 random bits, so a plain SHA-256 is enough: there is no short password to
guess. Without a single key the API is off.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, Response

API_PREFIX = "/api/v1/"
SCOPES = ("trades", "prices")
MAX_BYTES = 1024 * 1024
PER_MINUTE = 60
_WRONG_PER_MINUTE = 20
_MOST_WATCHED = 1000
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class ApiKeyError(ValueError):
    """The key cannot be made or removed. The message is shown to the owner."""


@dataclass(frozen=True)
class ApiKey:
    """One system that may send data. ``digest`` is the hash of its key."""

    name: str
    scopes: tuple[str, ...]
    created: str
    digest: str


def load_keys(path: Path) -> list[ApiKey]:
    """The saved keys. A file that cannot be read is an error, never an open door."""

    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        return [
            ApiKey(
                name=str(row["name"]),
                scopes=tuple(item for item in SCOPES if item in row["scopes"]),
                created=str(row["created"]),
                digest=str(row["digest"]),
            )
            for row in rows
        ]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ApiKeyError("The file of the API keys cannot be read.") from exc


def add_key(path: Path, name: str, scopes: tuple[str, ...]) -> str:
    """Save a new key and return it. It cannot be shown again."""

    if not _NAME.fullmatch(name):
        raise ApiKeyError(
            "The name can have small letters a-z, numbers, and hyphens, at most 32 characters."
        )
    if not scopes or any(item not in SCOPES for item in scopes):
        raise ApiKeyError("Choose what the key may send: --trades, --prices, or both.")
    keys = load_keys(path)
    if any(item.name == name for item in keys):
        raise ApiKeyError(f"There is already a key for {name}. Remove it first.")
    token = "is_" + secrets.token_urlsafe(32)
    _save(path, [*keys, ApiKey(name, scopes, date.today().isoformat(), _digest(token))])
    return token


def remove_key(path: Path, name: str) -> None:
    keys = load_keys(path)
    left = [item for item in keys if item.name != name]
    if len(left) == len(keys):
        raise ApiKeyError(f"There is no key for {name}.")
    _save(path, left)


def _save(path: Path, keys: list[ApiKey]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mkstemp makes the file with mode 0600.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as draft:
            json.dump([asdict(item) for item in keys], draft, indent=1)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ApiGuard:
    """Decides about a request to the API before any of its body is read."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._path = path
        self._clock = clock
        self._recent: dict[str, list[float]] = {}
        self._state = threading.Lock()

    def check(self, connection: HTTPConnection) -> ApiKey | Response:
        """The key of the request, or the refusal to send."""

        try:
            keys = load_keys(self._path)
        except ApiKeyError as exc:
            return refusal(503, str(exc))
        if not keys:
            return refusal(404, "The import API is off. Make a key: investment-signals api add")
        kind, _, token = connection.headers.get("authorization", "").partition(" ")
        found = None
        if kind.lower() == "bearer":
            digest = _digest(token.strip())
            for item in keys:
                if hmac.compare_digest(item.digest.encode(), digest.encode()):
                    found = item
        if found is None:
            address = connection.client.host if connection.client else ""
            if not self._allowed(f"address {address}", _WRONG_PER_MINUTE):
                return _slow_down()
            answer = refusal(401, "Send a valid key in the header Authorization: Bearer.")
            answer.headers["WWW-Authenticate"] = "Bearer"
            return answer
        if not self._allowed(f"key {found.name}", PER_MINUTE):
            return _slow_down()
        if connection.scope.get("method") == "POST":
            size = connection.headers.get("content-length", "")
            if not size.isdecimal():
                return refusal(411, "Send the header Content-Length.")
            if int(size) > MAX_BYTES:
                return refusal(413, "A request can have at most 1 MB. Send the rows in parts.")
        return found

    def _allowed(self, who: str, limit: int) -> bool:
        now = self._clock()
        with self._state:
            recent = [at for at in self._recent.pop(who, []) if now - at < 60]
            allowed = len(recent) < limit
            while len(self._recent) >= _MOST_WATCHED:
                del self._recent[next(iter(self._recent))]
            self._recent[who] = [*recent, now] if allowed else recent
            return allowed


def refusal(status: int, message: str) -> Response:
    """The same shape as every other error of the API."""

    return JSONResponse({"error": message, "errors": []}, status_code=status)


def _slow_down() -> Response:
    answer = refusal(429, "Too many requests. Try again in a minute.")
    answer.headers["Retry-After"] = "60"
    return answer
