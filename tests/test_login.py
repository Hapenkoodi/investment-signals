"""The password, its sessions, and the gate in front of every page."""

import re
import threading
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.routing import Route
from starlette.websockets import WebSocketDisconnect
from typer.testing import CliRunner

from investment_signals import cli
from investment_signals.web import login as login_module
from investment_signals.web import start_brief
from investment_signals.web.app import create_app
from investment_signals.web.login import (
    IDLE_SECONDS,
    MAX_SECONDS,
    TRIES,
    WAIT_SECONDS,
    Login,
    PasswordError,
    TooManyTries,
    hash_password,
    password_matches,
    safe_next,
    save_password,
)
from investment_signals.web.paths import WebPaths, ensure_demo_files, password_path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner()
PASSWORD = "correct horse battery"
PAGE = {"accept": "text/html"}


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _cheap_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login_module, "_N", 2**4)


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    found = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        example_portfolio=ROOT / "examples" / "portfolio.yaml",
        example_transactions=ROOT / "examples" / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
    )
    ensure_demo_files(found)
    return found


def _client(paths: WebPaths, *, https: bool = False, host: str | None = None) -> TestClient:
    base = "https://testserver" if https else "http://testserver"
    return TestClient(create_app(paths, host=host), base_url=base, follow_redirects=False)


def _log_in(client: TestClient, password: str = PASSWORD, target: str = "/"):  # type: ignore[no-untyped-def]
    text = client.get("/login", headers=PAGE).text
    token = re.search(r'name="csrf" value="([^"]+)"', text)
    assert token is not None
    return client.post(
        "/login", data={"csrf": token.group(1), "password": password, "next": target}
    )


# The password


def test_only_a_salted_hash_is_saved_and_only_the_owner_can_read_it(tmp_path: Path) -> None:
    path = tmp_path / "private" / "password-hash"
    save_password(path, PASSWORD)
    saved = path.read_text(encoding="utf-8")
    assert PASSWORD not in saved
    assert path.stat().st_mode & 0o777 == 0o600
    assert [item.name for item in path.parent.iterdir()] == ["password-hash"]
    assert password_matches(PASSWORD, saved.strip())
    assert not password_matches(PASSWORD + "x", saved.strip())
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_the_real_cost_is_the_recommended_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    saved = hash_password(PASSWORD)
    assert saved.startswith("scrypt$131072$8$1$")
    assert password_matches(PASSWORD, saved)


@pytest.mark.parametrize("password", ["", "elevenchars", "x" * 1025])
def test_a_password_of_a_wrong_length_is_not_saved(tmp_path: Path, password: str) -> None:
    path = tmp_path / "password-hash"
    with pytest.raises(PasswordError):
        save_password(path, password)
    assert not path.exists()


@pytest.mark.parametrize(
    "saved",
    [
        "",
        "garbage",
        PASSWORD,
        "scrypt$x$8$1$AAAA$AAAA",
        "scrypt$0$8$1$AAAA$AAAA",
        "scrypt$16$8$1$AAAA$",
        "scrypt$16$8$1$?$?",
        "md5$16$8$1$AAAA$AAAA",
    ],
)
def test_a_damaged_hash_lets_nobody_in(saved: str) -> None:
    assert not password_matches(PASSWORD, saved)


# Sessions and tries


def _login(tmp_path: Path, clock: Clock) -> Login:
    path = tmp_path / "password-hash"
    save_password(path, PASSWORD)
    return Login(path, host="192.0.2.10", clock=clock)


def test_a_session_ends_when_it_is_not_used(tmp_path: Path) -> None:
    clock = Clock()
    login = _login(tmp_path, clock)
    token = login.start("a", PASSWORD)
    assert token is not None
    clock.now += IDLE_SECONDS - 1
    assert login.is_valid(token)
    clock.now += IDLE_SECONDS - 1
    assert login.is_valid(token)
    clock.now += IDLE_SECONDS
    assert not login.is_valid(token)


def test_a_session_ends_after_a_week_even_in_use(tmp_path: Path) -> None:
    clock = Clock()
    login = _login(tmp_path, clock)
    token = login.start("a", PASSWORD)
    assert token is not None
    end = clock.now + MAX_SECONDS
    while clock.now + 3600 < end:
        clock.now += 3600
        assert login.is_valid(token)
    clock.now = end
    assert not login.is_valid(token)


def test_a_new_password_and_a_removed_one_end_the_sessions(tmp_path: Path) -> None:
    login = _login(tmp_path, Clock())
    path = tmp_path / "password-hash"
    first = login.start("a", PASSWORD)
    save_password(path, "another long password")
    assert first is not None
    assert not login.is_valid(first)
    second = login.start("a", "another long password")
    assert second is not None
    path.unlink()
    assert not login.is_valid(second)
    # On the network a missing file does not open the dashboard.
    assert login.is_on()
    assert login.start("a", "another long password") is None


def test_the_tries_are_limited_for_each_address(tmp_path: Path) -> None:
    clock = Clock()
    login = _login(tmp_path, clock)
    for _ in range(TRIES):
        assert login.start("a", "wrong") is None
    with pytest.raises(TooManyTries) as stopped:
        login.start("a", PASSWORD)
    assert 0 < stopped.value.seconds <= WAIT_SECONDS + 1
    assert login.start("b", PASSWORD) is not None
    clock.now += WAIT_SECONDS
    assert login.start("a", PASSWORD) is not None


def test_a_right_password_clears_the_failed_tries(tmp_path: Path) -> None:
    login = _login(tmp_path, Clock())
    for _ in range(3):
        for _ in range(TRIES - 1):
            assert login.start("a", "wrong") is None
        assert login.start("a", PASSWORD) is not None


def test_many_tries_at_once_do_not_pass_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    login = _login(tmp_path, Clock())
    checked: list[str] = []

    def count(password: str, saved: str) -> bool:
        checked.append(password)
        return False

    def one_try() -> None:
        try:
            login.start("a", "wrong")
        except TooManyTries:
            return

    monkeypatch.setattr(login_module, "password_matches", count)
    threads = [threading.Thread(target=one_try) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(checked) == TRIES


def test_the_memory_of_tries_and_sessions_has_a_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(login_module, "_MOST_ADDRESSES", 3)
    monkeypatch.setattr(login_module, "_MOST_SESSIONS", 3)
    clock = Clock()
    login = _login(tmp_path, clock)
    for number in range(6):
        login.start(f"address {number}", "wrong")
    assert len(login._failed) == 3
    tokens = []
    for _ in range(4):
        clock.now += 1
        tokens.append(login.start("a", PASSWORD))
    assert [login.is_valid(token or "") for token in tokens] == [False, True, True, True]


# The gate


def test_every_route_needs_the_session(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    app = create_app(paths)
    client = TestClient(app, follow_redirects=False)
    checked = 0
    for route in app.routes:
        if not isinstance(route, Route) or route.path == "/login":
            continue
        address = re.sub(r"{[^}]+}", "x", route.path)
        for method in route.methods or ():
            answer = client.request(method, address, headers=PAGE)
            assert answer.status_code == 303, (method, address)
            assert answer.headers["location"].startswith("/login"), (method, address)
            checked += 1
    assert checked > 30
    assert client.get("/no-such-page", headers=PAGE).status_code == 303
    assert client.get("/static/../settings", headers=PAGE).status_code == 303
    assert client.get("/static/%2e%2e/settings", headers=PAGE).status_code == 404
    assert client.get("/static/app.css").status_code == 200


def test_without_a_session_nothing_of_the_portfolio_is_shown(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    client = _client(paths)
    answer = client.get("/stocks/AURA.EX?period=1y", headers=PAGE)
    assert answer.headers["location"] == "/login?next=%2Fstocks%2FAURA.EX%3Fperiod%3D1y"
    assert client.get("/").status_code == 401
    page = client.get(answer.headers["location"]).text
    assert 'value="/stocks/AURA.EX?period=1y"' in page
    assert "Example Nordic" not in page
    assert 'aria-label="Primary"' not in page


def test_htmx_is_told_to_move_to_the_login_page(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    answer = _client(paths).get("/", headers={**PAGE, "HX-Request": "true"})
    assert answer.status_code == 401
    assert answer.headers["HX-Redirect"] == "/login"
    assert answer.text == ""


def test_a_websocket_is_closed(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        _client(paths).websocket_connect("/anything"),
    ):
        pass
    assert closed.value.code == 1008


def test_log_in_use_and_log_out(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    client = _client(paths)
    wrong = _log_in(client, "not the password")
    assert wrong.status_code == 401
    assert "Wrong password." in wrong.text
    assert "not the password" not in wrong.text
    assert "is_session" not in client.cookies

    answer = _log_in(client, target="/settings")
    assert answer.status_code == 303
    assert answer.headers["location"] == "/settings"
    cookie = answer.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Secure" not in cookie

    page = client.get("/settings", headers=PAGE)
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "Log out" in page.text
    assert client.get("/login?next=/runs").headers["location"] == "/runs"

    session = client.cookies["is_session"]
    assert client.post("/logout", data={"csrf": "x"}).status_code == 403
    token = client.cookies["is_csrf"]
    assert client.post("/logout", data={"csrf": token}).headers["location"] == "/login"
    # The server has forgotten the session, so a copy of the cookie is of no use.
    client.cookies.set("is_session", session)
    assert client.get("/settings", headers=PAGE).status_code == 303


def test_the_cookie_is_secure_over_https(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    assert "Secure" in _log_in(_client(paths, https=True)).headers["set-cookie"]


def test_the_page_tells_about_too_many_tries(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    client = _client(paths)
    for _ in range(TRIES):
        assert _log_in(client, "wrong").status_code == 401
    stopped = _log_in(client)
    assert stopped.status_code == 429
    assert "Try again in 15 min." in stopped.text
    assert int(stopped.headers["retry-after"]) > 0


def test_the_login_form_needs_its_token_and_a_sane_size(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    client = _client(paths)
    assert client.post("/login", data={"password": PASSWORD}).status_code == 403
    assert client.post("/login", data={"password": "x" * 20_000}).status_code == 413
    chunks = client.post("/login", content=iter([b"password=x"]))
    assert chunks.status_code == 413


@pytest.mark.parametrize(
    "target",
    [
        "https://example.com/",
        "//example.com",
        "//[",
        "/\\example.com",
        "/\t/example.com",
        "/runs\r\nSet-Cookie: a=b",
        "javascript:alert(1)",
        "runs",
        "",
        "/login?next=/login",
        "/logout",
    ],
)
def test_an_address_elsewhere_is_not_followed(target: str) -> None:
    assert safe_next(target) == "/"


def test_a_page_of_the_dashboard_is_followed() -> None:
    assert safe_next("/stocks/AURA.EX?period=1y") == "/stocks/AURA.EX?period=1y"


# Without a password


def test_without_a_password_only_this_machine_is_answered(paths: WebPaths) -> None:
    client = _client(paths, host="127.0.0.1")
    for name in ("127.0.0.1:8000", "localhost:8000", "[::1]:8000"):
        assert client.get("/settings", headers={"host": name}).status_code == 200
    for name in ("attacker.example", "192.0.2.10:8000", "127.0.0.1.attacker.example"):
        refused = client.get("/settings", headers={"host": name})
        assert refused.status_code == 403
        assert "investment-signals password" in refused.text
    page = client.get("/settings", headers={"host": "127.0.0.1"}).text
    assert "No password is set." in page
    assert "Log out" not in page
    assert client.get("/login", headers={"host": "127.0.0.1"}).headers["location"] == "/"


def test_a_password_set_while_running_is_asked_for_at_once(paths: WebPaths) -> None:
    client = _client(paths)
    assert client.get("/", headers=PAGE).status_code == 200
    save_password(password_path(paths), PASSWORD)
    assert client.get("/", headers=PAGE).status_code == 303


def test_a_password_removed_while_on_the_network_closes_the_dashboard(paths: WebPaths) -> None:
    save_password(password_path(paths), PASSWORD)
    client = _client(paths, host="0.0.0.0")
    assert _log_in(client).status_code == 303
    password_path(paths).unlink()
    assert client.get("/", headers=PAGE).headers["location"] == "/login"
    assert "No password is set" in client.get("/login").text


# The command line


@pytest.fixture
def served(paths: WebPaths, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    started: list[str] = []

    def run(self: uvicorn.Server, sockets: object = None) -> None:
        del sockets
        started.append(self.config.host)
        self.started = True

    monkeypatch.setattr("investment_signals.web.paths.default_paths", lambda: paths)
    monkeypatch.setattr(cli, "_load_env_file", lambda: None)
    monkeypatch.setattr(cli, "listen_sockets", lambda _config: [])
    monkeypatch.setattr(start_brief, "start_daily_brief", lambda _jobs, _paths: None)
    monkeypatch.setattr(uvicorn.Server, "run", run)
    return started


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.10", "::", "", "my-machine"])
def test_the_dashboard_does_not_start_on_the_network_without_a_password(
    served: list[str], paths: WebPaths, host: str
) -> None:
    command = ["web", "--no-browser", "--host", host]
    refused = RUNNER.invoke(cli.app, command)
    assert refused.exit_code == 1
    assert "investment-signals password" in refused.stderr
    password_path(paths).write_text("\n", encoding="utf-8")
    assert RUNNER.invoke(cli.app, command).exit_code == 1
    assert served == []
    save_password(password_path(paths), PASSWORD)
    assert RUNNER.invoke(cli.app, command).exit_code == 0
    assert served == [host]


def test_the_command_sets_and_removes_the_password(served: list[str], paths: WebPaths) -> None:
    del served
    path = password_path(paths)
    short = RUNNER.invoke(cli.app, ["password"], input="short\nshort\n")
    assert short.exit_code == 1
    assert "at least 12" in short.stderr
    assert not path.exists()
    done = RUNNER.invoke(cli.app, ["password"], input=f"{PASSWORD}\n{PASSWORD}\n")
    assert done.exit_code == 0, done.stderr
    assert PASSWORD not in done.output
    assert password_matches(PASSWORD, path.read_text(encoding="utf-8").strip())
    assert RUNNER.invoke(cli.app, ["password", "--remove"], input="n\n").exit_code == 1
    assert path.exists()
    assert RUNNER.invoke(cli.app, ["password", "--remove"], input="y\n").exit_code == 0
    assert not path.exists()
    assert "No password" in RUNNER.invoke(cli.app, ["password", "--remove"]).stdout
