"""The order and the grouping of the pages. The most used parts come first."""

import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.render import brief_sections, render_brief_html

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
PAGES = (
    "/",
    "/holdings",
    "/transactions",
    "/prices",
    "/securities",
    "/data",
    "/analysis",
    "/figures/total",
    "/figures/change",
    "/figures/gain",
    "/figures/tax",
    "/targets",
    "/alerts",
    "/calendar",
    "/tax",
    "/watchlist",
    "/forest",
    "/runs",
    "/settings",
    "/settings/api",
    "/stocks/PTEL.EX",
)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    paths = WebPaths(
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
    ensure_demo_files(paths)
    return TestClient(create_app(paths))


def _token(client: TestClient) -> str:
    return client.get("/").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]


def _in_order(text: str, parts: list[str]) -> None:
    places = [text.index(part) for part in parts]
    assert places == sorted(places), parts


def test_the_portfolio_page_starts_with_the_figures_and_ends_with_the_market(
    client: TestClient,
) -> None:
    _in_order(
        client.get("/").text,
        [
            "Total value",
            'id="performance"',
            'id="holdings"',
            'id="trends"',
            'id="allocation"',
            'id="income"',
            'id="market-gauge"',
        ],
    )


@pytest.mark.parametrize("path", PAGES)
def test_every_page_has_one_main_part_and_one_title(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert len(re.findall(r"<main\b", response.text)) == 1
    assert len(re.findall(r"<h1\b", response.text)) == 1


def test_an_unknown_address_gets_a_page_with_a_way_back(client: TestClient) -> None:
    response = client.get("/no-such-page", headers={"accept": "text/html"})
    assert response.status_code == 404
    assert "<h1" in response.text
    assert 'href="/"' in response.text


def _trade(token: str, **changes: str) -> dict[str, str]:
    return {
        "csrf": token,
        "trade_date": "2026-05-01",
        "ticker": "PTEL.EX",
        "action": "buy",
        "account": "arvo-osuustili",
        "quantity": "1",
        "unit_price": "5",
        "gross_amount": "",
        "currency": "EUR",
        "fee": "0",
        "fx_rate_to_eur": "1",
        **changes,
    }


def test_transactions_are_newest_first_and_the_old_ones_are_folded(client: TestClient) -> None:
    token = _token(client)
    for day in range(1, 29):
        saved = client.post("/transactions", data=_trade(token, trade_date=f"2026-05-{day:02}"))
        assert saved.status_code == 200
    page = client.get("/transactions").text
    recent, older = page.split("Older transactions (", 1)
    dates = re.findall(r'data-label="Date">([\d-]+)<', recent)
    old_dates = re.findall(r'data-label="Date">([\d-]+)<', older)
    assert len(dates) == 25
    assert old_dates
    assert dates + old_dates == sorted(dates + old_dates, reverse=True)
    assert older.startswith(f"{len(old_dates)})")


def test_a_mistake_in_a_transaction_keeps_the_rest_of_the_form(client: TestClient) -> None:
    page = client.post(
        "/transactions", data=_trade(_token(client), quantity="many", unit_price="7.25")
    )
    assert page.status_code == 400
    assert re.search(r'<details class="panel" id="add-transaction" open>', page.text)
    assert 'name="unit_price" value="7.25"' in page.text
    assert 'name="quantity" value="many"' in page.text


def test_a_mistake_in_a_holding_keeps_the_rest_of_the_form(client: TestClient) -> None:
    fields = {
        "csrf": _token(client),
        "ticker": "NEW.EX",
        "name": "Example Forest",
        "shares": "many",
        "currency": "EUR",
        "cost_basis_eur": "612",
        "account": "osakesaastotili",
    }
    added = client.post("/holdings", data=fields)
    assert added.status_code == 400
    edited = client.post("/holdings/PTEL.EX", data=fields)
    assert edited.status_code == 400
    for page in (added.text, edited.text):
        assert 'value="Example Forest"' in page
        assert 'value="612"' in page


def test_the_contents_of_a_brief_lead_to_its_sections() -> None:
    html = render_brief_html((EXAMPLES / "sample_brief.md").read_text(encoding="utf-8"))
    sections = brief_sections(html)
    assert [str(title) for _, title in sections[:3]] == ["Summary", "Alerts", "Holdings"]
    assert len({anchor for anchor, _ in sections}) == len(sections) == html.count("<h2")
    assert all(f'id="{anchor}"' in html for anchor, _ in sections)


def test_a_saved_brief_shows_its_contents(client: TestClient) -> None:
    started = client.post(
        "/runs", data={"csrf": _token(client), "provider": "fake"}, follow_redirects=False
    )
    deadline = time.time() + 60
    link = None
    while link is None and time.time() < deadline:
        link = re.search(r'href="(/runs/[^"/]+)"', client.get(started.headers["location"]).text)
        time.sleep(0.05)
    assert link is not None
    page = client.get(link.group(1)).text
    contents = page.split('<nav class="contents"', 1)[1].split("</nav>", 1)[0]
    anchors = re.findall(r'href="#([^"]+)"', contents)
    assert anchors
    assert all(f'<h2 id="{anchor}">' in page for anchor in anchors)
