"""HTTP tests for the local dashboard. The brief uses the fake provider."""

import re
import time
from pathlib import Path

from fastapi.testclient import TestClient

from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def _paths(tmp_path: Path) -> WebPaths:
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        example_portfolio=ROOT / "examples" / "portfolio.yaml",
        example_transactions=ROOT / "examples" / "transactions.csv",
    )
    ensure_demo_files(paths)
    return paths


def test_dashboard_shows_the_demo_portfolio(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    response = client.get("/")
    assert response.status_code == 200
    assert "Nokia" in response.text
    assert "Pienluovutuksen vara" in response.text
    assert "<svg" in response.text
    assert "Toimialat" in response.text
    assert "Ei sijoitusneuvontaa" in response.text


def test_add_edit_and_remove_a_holding(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    created = client.post(
        "/holdings",
        data={
            "ticker": "sampo.he",
            "name": "Sampo",
            "shares": "15",
            "currency": "EUR",
            "cost_basis_eur": "600",
            "account": "osakesaastotili",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    page = client.get("/holdings")
    assert "SAMPO.HE" in page.text
    assert "Osakesäästötili" in page.text or "osakesaastotili" in page.text

    edited = client.post(
        "/holdings/SAMPO.HE",
        data={
            "ticker": "SAMPO.HE",
            "name": "Sampo Oyj",
            "shares": "16",
            "currency": "EUR",
            "cost_basis_eur": "640",
            "account": "osakesaastotili",
        },
        follow_redirects=True,
    )
    assert edited.status_code == 200
    assert "Sampo Oyj" in edited.text

    removed = client.post("/holdings/SAMPO.HE/delete", follow_redirects=True)
    assert removed.status_code == 200
    assert "SAMPO.HE" not in removed.text


def test_invalid_holding_is_rejected(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    response = client.post(
        "/holdings",
        data={
            "ticker": "BAD TICKER",
            "name": "Nope",
            "shares": "1",
            "currency": "EUR",
            "cost_basis_eur": "1",
            "account": "arvo-osuustili",
        },
    )
    assert response.status_code == 400
    assert "tunnus" in response.text


def test_add_dividend_and_run_a_fake_brief(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    trade = client.post(
        "/transactions",
        data={
            "trade_date": "2026-05-01",
            "ticker": "NOKIA.HE",
            "action": "dividend",
            "account": "arvo-osuustili",
            "quantity": "0",
            "gross_amount": "25",
            "currency": "EUR",
            "fee": "0",
            "fx_rate_to_eur": "1",
        },
        follow_redirects=True,
    )
    assert trade.status_code == 200
    assert "Osinko" in trade.text

    started = client.post("/runs", data={"provider": "fake"}, follow_redirects=False)
    assert started.status_code == 303
    job_url = started.headers["location"]
    deadline = time.time() + 60
    body = ""
    while time.time() < deadline:
        page = client.get(job_url)
        body = page.text
        if "Avaa katsaus" in body or "epäonnistui" in body:
            break
        time.sleep(0.2)
    assert "Avaa katsaus" in body
    match = re.search(r'href="(/runs/[0-9a-f]+)"', body)
    assert match is not None
    brief = client.get(match.group(1))
    assert brief.status_code == 200
    assert "Weekly portfolio brief" in brief.text
    assert "kustannus" in brief.text.lower()
    assert "Torjuttu syöte" in brief.text
    assert "prompt_injection.txt" in brief.text
    assert "rinnakkain" in brief.text
