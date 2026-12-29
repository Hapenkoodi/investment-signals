"""Another system sends trades and prices with a key of its own."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fi_tax import load_transactions
from investment_signals import api_cli, cli
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.web import login as login_module
from investment_signals.web.api_keys import (
    MAX_BYTES,
    PER_MINUTE,
    ApiKeyError,
    add_key,
    load_keys,
    remove_key,
)
from investment_signals.web.app import create_app
from investment_signals.web.import_trades import load_deliveries
from investment_signals.web.login import save_password
from investment_signals.web.paths import (
    WebPaths,
    api_keys_path,
    api_log_path,
    ensure_demo_files,
    password_path,
)

ROOT = Path(__file__).resolve().parents[1]
BUY = {
    "id": "a-1",
    "date": "2026-01-15",
    "ticker": "NOVA.EX",
    "action": "buy",
    "quantity": "10",
    "unit_price": "12.50",
}
DIVIDEND = {
    "id": "a-2",
    "date": "2026-02-15",
    "ticker": "NOVA.EX",
    "action": "dividend",
    "gross_amount": 8.4,
}


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    examples = ROOT / "examples"
    found = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=examples / "market",
        news_dir=examples / "news",
        reports_dir=examples / "reports",
        example_portfolio=examples / "portfolio.yaml",
        example_transactions=examples / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=examples / "watchlist.yaml",
    )
    ensure_demo_files(found)
    return found


@pytest.fixture
def client(paths: WebPaths) -> TestClient:
    key = add_key(api_keys_path(paths), "ledger", ("trades", "prices"))
    return TestClient(create_app(paths), headers={"Authorization": f"Bearer {key}"})


def _send(client: TestClient, *trades: dict[str, Any], dry_run: bool = False) -> Any:
    flag = "?dry_run=true" if dry_run else ""
    return client.post(f"/api/v1/trades{flag}", json={"trades": list(trades)})


def _price(client: TestClient, *prices: dict[str, Any], dry_run: bool = False) -> Any:
    flag = "?dry_run=true" if dry_run else ""
    return client.post(f"/api/v1/prices{flag}", json={"prices": list(prices)})


# Keys


def test_only_a_hash_of_a_key_is_saved(tmp_path: Path) -> None:
    path = tmp_path / "private" / "api-keys.json"
    token = add_key(path, "ledger", ("trades",))
    assert token not in path.read_text(encoding="utf-8")
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ApiKeyError, match="already"):
        add_key(path, "ledger", ("prices",))
    with pytest.raises(ApiKeyError, match="small letters"):
        add_key(path, "My Ledger", ("prices",))
    with pytest.raises(ApiKeyError, match="Choose"):
        add_key(path, "other", ())
    remove_key(path, "ledger")
    assert load_keys(path) == []
    with pytest.raises(ApiKeyError, match="no key"):
        remove_key(path, "ledger")


def test_the_commands_make_list_and_remove_a_key(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api_cli, "default_paths", lambda: paths)
    monkeypatch.setattr(cli, "_lock_private_files", lambda: None)
    runner = CliRunner()
    assert "API is off" in runner.invoke(cli.app, ["api", "list"]).stdout
    assert runner.invoke(cli.app, ["api", "add", "ledger"]).exit_code == 1
    made = runner.invoke(cli.app, ["api", "add", "ledger", "--trades"])
    token = made.stdout.strip().splitlines()[-1]
    assert token.startswith("is_")
    listed = runner.invoke(cli.app, ["api", "list"]).stdout
    assert "ledger: trades" in listed
    assert token not in listed
    assert runner.invoke(cli.app, ["api", "remove", "ledger"]).exit_code == 0
    assert load_keys(api_keys_path(paths)) == []


# The gate


def test_the_api_is_off_without_a_key(paths: WebPaths) -> None:
    answer = _send(TestClient(create_app(paths)), BUY)
    assert answer.status_code == 404
    assert "off" in answer.json()["error"]


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer wrong", "Basic abc"])
def test_a_wrong_key_saves_nothing(client: TestClient, paths: WebPaths, header: str) -> None:
    before = paths.transactions_path.read_bytes()
    answer = client.post(
        "/api/v1/trades", json={"trades": [BUY]}, headers={"Authorization": header}
    )
    assert answer.status_code == 401
    assert answer.headers["www-authenticate"] == "Bearer"
    assert paths.transactions_path.read_bytes() == before


def test_a_session_and_a_key_do_not_open_each_others_doors(
    client: TestClient, paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(login_module, "_N", 2**4)
    save_password(password_path(paths), "correct horse battery")
    client.follow_redirects = False
    assert client.get("/api/v1/status").status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/settings/api").status_code == 401
    assert client.get("/settings/api/openapi.json").status_code == 401
    assert client.get("/api/v1").status_code == 401

    app = create_app(paths)
    browser = TestClient(app)
    monkeypatch.setattr(login_module.Login, "is_valid", lambda _self, _token: True)
    assert browser.get("/settings/api").status_code == 200
    assert browser.get("/api/v1/status").status_code == 401


def test_a_page_of_another_site_cannot_reach_the_api_by_its_own_name(paths: WebPaths) -> None:
    key = add_key(api_keys_path(paths), "ledger", ("trades",))
    app = create_app(paths, host="127.0.0.1")
    headers = {"Authorization": f"Bearer {key}"}
    elsewhere = TestClient(app, base_url="http://evil.example", headers=headers)
    assert elsewhere.get("/api/v1/status").status_code == 403
    here = TestClient(app, base_url="http://127.0.0.1", headers=headers)
    assert here.get("/api/v1/status").status_code == 200


def test_a_key_sends_only_what_it_was_made_for(paths: WebPaths) -> None:
    key = add_key(api_keys_path(paths), "quotes", ("prices",))
    client = TestClient(create_app(paths), headers={"Authorization": f"Bearer {key}"})
    assert client.get("/api/v1/status").json()["may_send"] == ["prices"]
    assert _send(client, BUY).status_code == 403


def test_a_removed_key_stops_at_once_and_a_damaged_file_lets_nobody_in(
    client: TestClient, paths: WebPaths
) -> None:
    add_key(api_keys_path(paths), "other", ("trades",))
    remove_key(api_keys_path(paths), "ledger")
    assert client.get("/api/v1/status").status_code == 401
    api_keys_path(paths).write_text("[{", encoding="utf-8")
    assert client.get("/api/v1/status").status_code == 503


def test_the_size_and_the_number_of_requests_are_limited(client: TestClient) -> None:
    large = client.post("/api/v1/trades", content=b" " * (MAX_BYTES + 1))
    assert large.status_code == 413
    unknown = client.post("/api/v1/trades", content=iter([b"{}"]))
    assert unknown.status_code == 411
    codes = [client.get("/api/v1/status").status_code for _ in range(PER_MINUTE)]
    assert codes[0] == 200
    assert codes[-1] == 429


# Trades


def test_trades_are_saved_once_with_their_sender(client: TestClient, paths: WebPaths) -> None:
    before = load_transactions(paths.transactions_path)
    holdings = paths.portfolio_path.read_bytes()
    answer = _send(client, BUY, DIVIDEND)
    assert answer.json() == {"dry_run": False, "saved": 2, "unchanged": 0, "warnings": []}
    saved = load_transactions(paths.transactions_path)
    assert [item.model_dump() for item in saved[:-2]] == [item.model_dump() for item in before]
    assert saved[-2].notes == "API ledger a-1"
    assert str(saved[-2].unit_price) == "12.50"
    assert str(saved[-1].gross_amount) == "8.4"
    assert paths.portfolio_path.read_bytes() == holdings

    file = paths.transactions_path.read_bytes()
    again = _send(client, {**BUY, "quantity": 10.0}, DIVIDEND).json()
    assert (again["saved"], again["unchanged"]) == (0, 2)
    assert paths.transactions_path.read_bytes() == file
    assert "from ledger" in client.get("/transactions").text


def test_a_dry_run_saves_nothing(client: TestClient, paths: WebPaths) -> None:
    before = paths.transactions_path.read_bytes()
    assert _send(client, BUY, dry_run=True).json()["saved"] == 1
    assert paths.transactions_path.read_bytes() == before
    assert not api_log_path(paths).exists()


def test_one_wrong_row_stops_all_and_every_wrong_row_is_told(
    client: TestClient, paths: WebPaths
) -> None:
    before = paths.transactions_path.read_bytes()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    answer = _send(
        client,
        BUY,
        {**BUY, "id": "a-3", "quantity": "-1"},
        {**BUY, "id": "a-4", "date": tomorrow},
        {**BUY, "id": "a-5", "unit_price": None},
        {**BUY, "id": "a-6", "currency": "USD"},
        {**BUY, "id": "a-7", "colour": "secret-value"},
    )
    assert answer.status_code == 422
    places = [(item["row"], item["field"]) for item in answer.json()["errors"]]
    assert places == [(2, "quantity"), (3, "date"), (4, ""), (5, ""), (6, "colour")]
    assert "secret-value" not in answer.text
    assert paths.transactions_path.read_bytes() == before


def test_a_used_id_with_other_values_is_refused(client: TestClient) -> None:
    _send(client, BUY)
    answer = _send(client, {**BUY, "quantity": "11"})
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["field"] == "id"
    twice = _send(client, {**BUY, "id": "b"}, {**BUY, "id": "b"})
    assert twice.json()["errors"][0]["row"] == 2


def test_a_sale_of_too_many_shares_is_refused(client: TestClient, paths: WebPaths) -> None:
    before = paths.transactions_path.read_bytes()
    answer = _send(client, BUY, {**BUY, "id": "a-9", "action": "sell", "quantity": "11"})
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["row"] == 0
    assert paths.transactions_path.read_bytes() == before


def test_the_same_trade_from_elsewhere_gives_a_warning(client: TestClient, paths: WebPaths) -> None:
    _send(client, BUY)
    key = add_key(api_keys_path(paths), "second", ("trades",))
    other = TestClient(create_app(paths), headers={"Authorization": f"Bearer {key}"})
    answer = _send(other, BUY).json()
    assert answer["saved"] == 1
    assert answer["warnings"][0]["row"] == 1


def test_an_isin_becomes_the_ticker_of_the_holding(client: TestClient, paths: WebPaths) -> None:
    held = next(item for item in load_portfolio(paths.portfolio_path).holdings if item.isin)
    assert held.ticker != held.isin
    assert _send(client, {**BUY, "ticker": held.isin}).json()["saved"] == 1
    assert load_transactions(paths.transactions_path)[-1].ticker == held.ticker


def test_a_file_without_all_columns_or_a_last_line_break_is_kept(
    client: TestClient, paths: WebPaths
) -> None:
    paths.transactions_path.write_text(
        "trade_date,ticker,account,action,quantity,unit_price,currency,fx_rate_to_eur,mine\n"
        "2025-01-02,OLD.EX,arvo-osuustili,buy,1,2,EUR,1,kept",
        encoding="utf-8",
    )
    assert _send(client, BUY).json()["saved"] == 1
    assert [item.ticker for item in load_transactions(paths.transactions_path)] == [
        "OLD.EX",
        "NOVA.EX",
    ]
    assert ",kept," in paths.transactions_path.read_text(encoding="utf-8")


def test_a_damaged_file_is_not_touched_and_its_place_is_not_told(
    client: TestClient, paths: WebPaths
) -> None:
    paths.transactions_path.write_text("nonsense\n1\n", encoding="utf-8")
    answer = _send(client, BUY)
    assert answer.status_code == 409
    assert str(paths.transactions_path.parent) not in answer.text
    assert paths.transactions_path.read_text(encoding="utf-8") == "nonsense\n1\n"


# Prices


def test_a_price_is_saved_and_an_older_one_is_not(client: TestClient, paths: WebPaths) -> None:
    ticker = load_portfolio(paths.portfolio_path).holdings[0].ticker
    row = {"ticker": ticker, "price_eur": "21.35", "date": "2026-02-02"}
    assert _price(client, row, dry_run=True).json()["saved"] == 1
    assert load_portfolio(paths.portfolio_path).holdings[0].price_eur is None
    assert _price(client, row).json()["saved"] == 1
    assert _price(client, row).json()["unchanged"] == 1
    older = _price(client, {**row, "price_eur": "20", "date": "2026-02-01"}).json()
    assert (older["saved"], older["unchanged"]) == (0, 1)
    assert "newer" in older["warnings"][0]["message"]
    held = load_portfolio(paths.portfolio_path).holdings[0]
    assert (held.price_eur, held.price_date) == (21.35, date(2026, 2, 2))
    assert load_deliveries(api_log_path(paths))[-1].tickers == (ticker,)


def test_a_price_of_something_else_stops_all(client: TestClient, paths: WebPaths) -> None:
    before = paths.portfolio_path.read_bytes()
    ticker = load_portfolio(paths.portfolio_path).holdings[0].ticker
    good = {"ticker": ticker, "price_eur": "21.35", "date": "2026-02-02"}
    answer = _price(client, good, {**good, "ticker": "NOTHELD.EX"}, good)
    assert answer.status_code == 422
    assert [item["row"] for item in answer.json()["errors"]] == [2, 3]
    assert _price(client, {**good, "price_eur": "NaN"}).status_code == 422
    assert paths.portfolio_path.read_bytes() == before


# The description and the example


def test_the_page_shows_the_fields_the_keys_and_what_arrived(client: TestClient) -> None:
    _send(client, BUY)
    page = client.get("/settings/api").text
    for text in ("POST /api/v1/trades", "POST /api/v1/prices", "gross_amount", "ledger"):
        assert text in page
    schema = client.get("/settings/api/openapi.json").json()
    assert set(schema["paths"]) == {"/status", "/trades", "/prices"}
    assert schema["servers"] == [{"url": "/api/v1"}]


def test_the_example_program_checks_and_saves(paths: WebPaths) -> None:
    key = add_key(api_keys_path(paths), "example", ("trades",))
    server = uvicorn.Server(uvicorn.Config(create_app(paths), port=0, log_level="error"))
    socket = server.config.bind_socket()
    thread = threading.Thread(target=server.run, args=([socket],), daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    folder = ROOT / "examples" / "api"
    url = f"http://127.0.0.1:{socket.getsockname()[1]}"

    def run(*more: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(folder / "send_trades.py"), str(folder / "trades.csv")]
        return subprocess.run(
            [*command, "--url", url, *more],
            env={"INVESTMENT_SIGNALS_KEY": key},
            capture_output=True,
            text=True,
            timeout=30,
        )

    try:
        assert "Would save: 2" in run().stdout
        assert "Saved: 2" in run("--save").stdout
        assert "Unchanged: 2" in run("--save").stdout
    finally:
        server.should_exit = True
        thread.join(10)
    assert json.loads(api_log_path(paths).read_text(encoding="utf-8").splitlines()[0])["saved"] == 2
