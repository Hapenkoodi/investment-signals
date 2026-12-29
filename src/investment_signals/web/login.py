"""The password of the dashboard, its sessions, and the gate in front of every page.

There is one user, so there is one password. Only a scrypt hash of it is saved,
in a file that only the owner can read. A session is a random token in a cookie.
The server keeps the hash of the token in memory, so a restart, a new password,
or logging out ends it for real.

The gate refuses by default: a new route is behind it without anyone remembering
to add it. Without a password the dashboard answers only at this machine's own
address, and a page on another site cannot reach it under a name of its own.

The import API is for programs, so a session does not open it. The gate asks for
a key there instead, also when no password is set.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection, Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from investment_signals.web.api_keys import API_PREFIX, ApiGuard, ApiKey

COOKIE = "is_session"
SHORTEST = 12
LONGEST = 1024

IDLE_SECONDS = 12 * 60 * 60
MAX_SECONDS = 7 * 24 * 60 * 60

TRIES = 5
WAIT_SECONDS = 15 * 60

# The scrypt cost OWASP recommends. One check takes about 128 MB of memory.
_N, _R, _P = 2**17, 8, 1
_MOST_SESSIONS = 50
_MOST_ADDRESSES = 1000
_OPEN_PATHS = ("/static/",)
LOGIN_PATH = "/login"


class PasswordError(ValueError):
    """The password cannot be used. The message is shown to the owner."""


class TooManyTries(Exception):
    """This address has to wait before the next try."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"wait {seconds} seconds")
        self.seconds = seconds


def is_local(host: str) -> bool:
    """True for a name or an address that only this machine can reach."""

    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    parts = (salt, _scrypt(password, salt, _N, _R, _P))
    return "$".join(
        ["scrypt", str(_N), str(_R), str(_P), *(base64.b64encode(part).decode() for part in parts)]
    )


def password_matches(password: str, saved: str) -> bool:
    """False also for a saved line that is damaged, so a damaged file lets nobody in."""

    try:
        kind, n, r, p, salt, wanted = saved.split("$")
        if kind != "scrypt" or len(password) > LONGEST:
            return False
        found = _scrypt(password, base64.b64decode(salt, validate=True), int(n), int(r), int(p))
        return hmac.compare_digest(found, base64.b64decode(wanted, validate=True))
    except (ValueError, binascii.Error, MemoryError):
        return False


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r * p, dklen=32
    )


def save_password(path: Path, password: str) -> None:
    """Replace the saved hash. The file is never readable by other users."""

    if len(password) < SHORTEST:
        raise PasswordError(f"The password needs at least {SHORTEST} characters.")
    if len(password) > LONGEST:
        raise PasswordError(f"The password can have at most {LONGEST} characters.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp makes the file with mode 0600.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as draft:
            draft.write(hash_password(password) + "\n")
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def saved_hash(path: Path) -> str | None:
    """None only when there is no file. A file that cannot be read lets nobody in."""

    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return ""


@dataclass
class _Session:
    started: float
    used: float
    password_hash: str


class Login:
    """The sessions and the failed tries of one running dashboard.

    ``host`` is the address the dashboard listens on. Beyond this machine a
    password is a must. ``None`` means that the caller has not bound an address.
    """

    def __init__(
        self, path: Path, *, host: str | None = None, clock: Callable[[], float] = time.time
    ) -> None:
        self._path = path
        self._clock = clock
        self.required = host is not None and not is_local(host)
        self._check_host = host is not None
        self._sessions: dict[str, _Session] = {}
        self._failed: dict[str, list[float]] = {}
        self._state = threading.Lock()
        self._one_check = threading.Lock()

    def is_on(self) -> bool:
        return self.required or saved_hash(self._path) is not None

    def has_password(self) -> bool:
        return saved_hash(self._path) is not None

    def host_allowed(self, name: str) -> bool:
        """Without a password only this machine's own names are answered."""

        return not self._check_host or is_local(name)

    def start(self, address: str, password: str) -> str | None:
        """The token of a new session, or None when the password is wrong."""

        self._stop_if_blocked(address)
        # One check at a time, so many tries at once cannot fill the memory.
        with self._one_check:
            self._stop_if_blocked(address)
            saved = saved_hash(self._path)
            if saved is None or not password_matches(password, saved):
                self._note_failure(address)
                return None
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._state:
            self._failed.pop(address, None)
            while len(self._sessions) >= _MOST_SESSIONS:
                del self._sessions[min(self._sessions, key=lambda k: self._sessions[k].used)]
            self._sessions[_key(token)] = _Session(now, now, saved)
        return token

    def is_valid(self, token: str) -> bool:
        """Whether the session is on. Using it moves the idle limit forward."""

        if not token:
            return False
        saved = saved_hash(self._path)
        now = self._clock()
        with self._state:
            found = self._sessions.get(_key(token))
            if found is None:
                return False
            if (
                found.password_hash != saved
                or now - found.started >= MAX_SECONDS
                or now - found.used >= IDLE_SECONDS
            ):
                del self._sessions[_key(token)]
                return False
            found.used = now
            return True

    def end(self, token: str) -> None:
        with self._state:
            self._sessions.pop(_key(token), None)

    def _stop_if_blocked(self, address: str) -> None:
        now = self._clock()
        with self._state:
            recent = [at for at in self._failed.get(address, []) if now - at < WAIT_SECONDS]
            if len(recent) >= TRIES:
                raise TooManyTries(int(recent[-TRIES] + WAIT_SECONDS - now) + 1)

    def _note_failure(self, address: str) -> None:
        now = self._clock()
        with self._state:
            recent = [at for at in self._failed.pop(address, []) if now - at < WAIT_SECONDS]
            while len(self._failed) >= _MOST_ADDRESSES:
                del self._failed[next(iter(self._failed))]
            self._failed[address] = [*recent, now]


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def safe_next(target: str) -> str:
    """A path of this dashboard to return to. Anything else becomes the front page."""

    if not target.startswith("/") or target.startswith("//"):
        return "/"
    # A browser reads a backslash as a slash, and drops a tab or a line break.
    if "\\" in target or not target.isprintable():
        return "/"
    return "/" if urlsplit(target).path in {LOGIN_PATH, "/logout"} else target


class LoginGate:
    """Middleware that lets a request through only with a session, or to the API with a key."""

    def __init__(self, app: ASGIApp, login: Login, api: ApiGuard) -> None:
        self.app = app
        self.login = login
        self.api = api

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        refusal: Response
        login_on = self.login.is_on()
        if not login_on and not self.login.host_allowed(connection.url.hostname or ""):
            refusal = PlainTextResponse(
                "Without a password the dashboard answers only at 127.0.0.1. "
                "Set one with: investment-signals password\n",
                status_code=403,
            )
        elif scope["path"].startswith(API_PREFIX):
            answer = self.api.check(connection)
            if isinstance(answer, ApiKey):
                scope.setdefault("state", {})["api_key"] = answer
                await self.app(scope, receive, _not_stored(send))
                return
            refusal = answer
        elif not login_on or scope["path"] == LOGIN_PATH or scope["path"].startswith(_OPEN_PATHS):
            await self.app(scope, receive, send)
            return
        elif self.login.is_valid(connection.cookies.get(COOKIE, "")):
            await self.app(scope, receive, _not_stored(send))
            return
        else:
            refusal = _to_login(connection)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await refusal(scope, receive, send)


def _to_login(connection: HTTPConnection) -> Response:
    if connection.headers.get("hx-request") == "true":
        # htmx would put the login page inside a panel, so it is told to move instead.
        return Response(status_code=401, headers={"HX-Redirect": LOGIN_PATH})
    if "text/html" not in connection.headers.get("accept", ""):
        return PlainTextResponse("Log in first.\n", status_code=401)
    target = LOGIN_PATH
    if connection.scope.get("method") == "GET":
        address = connection.url.path + (f"?{connection.url.query}" if connection.url.query else "")
        if safe_next(address) != "/":
            target += f"?next={quote(address, safe='')}"
    return RedirectResponse(target, status_code=303)


def _not_stored(send: Send) -> Send:
    """A page behind the login is not kept by the browser after logging out."""

    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            MutableHeaders(scope=message)["Cache-Control"] = "no-store"
        await send(message)

    return wrapped


def set_session(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=MAX_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
