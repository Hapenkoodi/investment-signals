"""The Data page, the figure pages, and the command, on the fictional example files."""

import re
from datetime import date, timedelta
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.plugins.investing.price_store import PriceStore
from investment_signals.web.app import create_app
from investment_signals.web.data_quality import gather, load_quality_page, open_count
from investment_signals.web.figures import NAMES, load_figure
from investment_signals.web.paths import WebPaths, ensure_demo_files, price_store_path
from investment_signals.web.periods import PERIODS
from investment_signals.web.snapshot import load_dashboard

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    made = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=EXAMPLES / "market",
        news_dir=EXAMPLES / "news",
        reports_dir=EXAMPLES / "reports",
        example_portfolio=EXAMPLES / "portfolio.yaml",
        example_transactions=EXAMPLES / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=EXAMPLES / "watchlist.yaml",
    )
    ensure_demo_files(made)
    return made


@pytest.fixture
def client(paths: WebPaths) -> TestClient:
    return TestClient(create_app(paths))


def _repeat_last_trade(paths: WebPaths) -> None:
    text = paths.transactions_path.read_text(encoding="utf-8").rstrip("\n")
    paths.transactions_path.write_text(f"{text}\n{text.splitlines()[-1]}\n", encoding="utf-8")


def _token(client: TestClient) -> str:
    return client.get("/data").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]


def test_the_example_data_has_no_errors(paths: WebPaths) -> None:
    page = load_quality_page(paths)
    assert not page.error
    assert page.errors == ()


def test_a_repeated_trade_can_be_marked_correct_and_taken_back(
    paths: WebPaths, client: TestClient
) -> None:
    before = open_count(paths)
    _repeat_last_trade(paths)
    assert open_count(paths) == before + 1
    assert "/data" in client.get("/").text
    text = client.get("/data").text
    assert "Another" in text
    key = next(
        item.key for item in load_quality_page(paths).warnings if item.rule.id == "trade-duplicate"
    )
    form = {"csrf": _token(client), "finding": key}
    assert client.post("/data/mark", data={"finding": key}).status_code == 403
    assert client.post("/data/mark", data=form).url.query == b"done=mark"
    assert open_count(paths) == before
    assert [item.key for item in load_quality_page(paths).checked] == [key]
    assert client.post("/data/undo", data=form).url.query == b"done=undo"
    assert open_count(paths) == before + 1
    assert client.post("/data/undo", data=form).status_code == 400
    assert client.post("/data/other", data=form).status_code == 404


def test_an_error_cannot_be_marked(paths: WebPaths, client: TestClient) -> None:
    paths.transactions_path.write_text("not,a,trade\n1,2,3\n", encoding="utf-8")
    page = load_quality_page(paths)
    assert [item.rule.id for item in page.errors] == ["trade-file"]
    assert {row.result for row in page.rules if row.area == "Trades"} == {"1 found", "Not checked"}
    form = {"csrf": _token(client), "finding": page.errors[0].key}
    answer = client.post("/data/mark", data=form)
    assert answer.status_code == 400
    assert "cannot be marked" in answer.text


def test_an_old_saved_price_is_found(paths: WebPaths) -> None:
    paths.settings_path.write_text("market: yfinance\n", encoding="utf-8")
    today = date(2026, 6, 30)
    data = gather(paths, today=today)
    assert data.today == today
    assert not data.prices
    store = PriceStore(price_store_path(paths))
    ticker = data.holdings[0].ticker
    store.replace_bars(ticker, [(today - timedelta(days=back), 10.0) for back in (22, 21, 20)])
    found = load_quality_page(paths, today=today).errors
    assert (ticker, "price-old") in {(item.subject, item.rule.id) for item in found}


def test_a_broken_file_is_told_on_the_page(paths: WebPaths, client: TestClient) -> None:
    (paths.settings_path.parent / "data-checked.json").write_text("{", encoding="utf-8")
    assert "data-checked.json cannot be read" in client.get("/data").text
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("period", [item.code for item in PERIODS])
def test_each_figure_is_the_one_on_the_portfolio_page(paths: WebPaths, period: str) -> None:
    shown = load_dashboard(paths, period)
    figures = {name: load_figure(paths, name, period) for name in NAMES}
    assert all(item.matches for item in figures.values())
    assert figures["total"].value == shown.total
    assert figures["change"].value == shown.window_return
    assert figures["gain"].value == shown.unrealized
    assert figures["tax"].value == shown.tax_estimate


def test_the_portfolio_page_links_each_figure(client: TestClient) -> None:
    links = set(re.findall(r'href="(/figures/[^"]+)"', unescape(client.get("/?period=1y").text)))
    assert links == {
        "/figures/total",
        "/figures/change?period=1y",
        "/figures/gain",
        "/figures/tax",
    }
    assert client.get("/figures/other").status_code == 404


def test_a_figure_that_cannot_be_calculated_says_why(paths: WebPaths, client: TestClient) -> None:
    paths.transactions_path.unlink()
    assert "no transaction file" in client.get("/figures/tax").text


def test_the_command_tells_what_it_found(paths: WebPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("investment_signals.web.paths.default_paths", lambda: paths)
    good = CliRunner().invoke(app, ["check-data"])
    assert good.exit_code == 0
    assert "0 errors" in good.output
    paths.transactions_path.write_text("not,a,trade\n1,2,3\n", encoding="utf-8")
    bad = CliRunner().invoke(app, ["check-data"])
    assert bad.exit_code == 1
    assert "ERROR transactions" in bad.output
