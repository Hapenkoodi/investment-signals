"""Names lead to the Indicators page, and only when that page exists."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.web.app import create_app
from investment_signals.web.export_demo import export_demo
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.render import render_brief_html
from investment_signals.web.stock import known_tickers

ROOT = Path(__file__).resolve().parents[1]
ISIN = "IE0000000001"
SOLD = "SOLD.EX"


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    made = WebPaths(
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
    ensure_demo_files(made)
    header = made.transactions_path.read_text(encoding="utf-8").splitlines()[0].split(",")
    lines = [made.transactions_path.read_text(encoding="utf-8").rstrip("\n")]
    for ticker in (SOLD, ISIN):
        for action, day in (("buy", "2026-02-02"), ("sell", "2026-03-02")):
            row = {
                "trade_date": day,
                "ticker": ticker,
                "action": action,
                "account": "arvo-osuustili",
                "quantity": "1",
                "unit_price": "10",
                "currency": "EUR",
                "fee": "0",
                "fx_rate_to_eur": "1",
                "instrument": "stock",
            }
            lines.append(",".join(row.get(name, "") for name in header))
    made.transactions_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return made


@pytest.mark.parametrize(
    "address",
    ["/", "/holdings", "/prices", "/targets?amount=1000", "/transactions", "/tax", "/watchlist"]
    + ["/tax/suggestions", "/holdings/PTEL.EX"],
)
def test_every_link_to_a_stock_opens(paths: WebPaths, address: str) -> None:
    client = TestClient(create_app(paths))
    page = client.get(address)
    assert page.status_code == 200
    links = set(re.findall(r'href="(/stocks/[^"]+)"', page.text))
    assert links
    for link in links:
        assert client.get(link).status_code == 200


def test_ticker_and_name_are_both_links_on_the_overview(paths: WebPaths) -> None:
    page = TestClient(create_app(paths)).get("/").text
    assert '<a href="/stocks/PTEL.EX">PTEL.EX</a>' in page
    assert '<a href="/stocks/PTEL.EX">Pohjola Telecom</a>' in page
    assert '<span class="bar-name"><a href="/stocks/PTEL.EX">' in page


def test_a_sold_name_has_a_page_and_a_bare_isin_stays_text(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    page = client.get("/transactions").text
    assert f'<a href="/stocks/{SOLD}">{SOLD}</a>' in page
    assert f'<td data-label="Ticker">{ISIN}</td>' in page
    sold = client.get(f"/stocks/{SOLD}")
    assert sold.status_code == 200
    assert "In your trades" in sold.text
    assert client.get(f"/stocks/{ISIN}").status_code == 404
    assert SOLD in known_tickers(paths)
    assert ISIN not in known_tickers(paths)


def test_a_sector_is_not_a_link(paths: WebPaths) -> None:
    page = TestClient(create_app(paths)).get("/targets?by=sector").text
    assert "/stocks/" not in page


def test_the_brief_links_known_tickers_and_drops_other_links() -> None:
    text = (
        "| Ticker | Name |\n| --- | --- |\n| PTEL.EX | PTEL.EX |\n| GONE.EX | x |\n\n"
        "[press here](https://example.com)"
    )
    page = str(render_brief_html(text, stock_pages={"PTEL.EX"}))
    assert page.count("<a ") == 1
    assert '<td data-label="Ticker"><a href="/stocks/PTEL.EX">PTEL.EX</a></td>' in page
    assert '<td data-label="Ticker">GONE.EX</td>' in page
    assert "<a " not in str(render_brief_html(text))


def test_the_public_demo_links_only_to_files_it_has(tmp_path: Path) -> None:
    export_demo(tmp_path)
    found = set()
    for page in tmp_path.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert 'href="/stocks/' not in text
        found |= set(re.findall(r'href="(stock-[^"]+)"', text))
    assert "stock-PTEL.EX.html" in found
    assert all((tmp_path / name).exists() for name in found)


def test_only_the_figure_columns_of_a_brief_are_aligned_right() -> None:
    text = "| Date | Event | Value |\n| --- | --- | ---: |\n| today | Report | 5 |\n"
    page = str(render_brief_html(text))
    assert '<th class="num">Value</th>' in page
    assert '<td class="num" data-label="Value">5</td>' in page
    assert '<td data-label="Event">Report</td>' in page
    assert "style=" not in page
    forged = str(
        render_brief_html('<table><tr><td class="error num" style="x">a</td></tr></table>')
    )
    assert "error" not in forged
    assert "style=" not in forged
