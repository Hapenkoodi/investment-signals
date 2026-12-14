"""One browser pass through the local dashboard with the fake provider."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def app_url(tmp_path: Path) -> Iterator[str]:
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
    port = _free_port()
    config = uvicorn.Config(create_app(paths), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


def test_add_a_holding_and_open_a_finished_brief(app_url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(app_url)
        expect(page.get_by_role("heading", name="Example Nordic and US Portfolio")).to_be_visible()
        expect(page.get_by_role("heading", name="Salkun arvo")).to_be_visible()
        expect(page.get_by_role("heading", name="Toimialat")).to_be_visible()
        page.get_by_role("link", name="Salkku", exact=True).click()
        page.get_by_label("Tunnus", exact=True).fill("KESKO.HE")
        page.get_by_label("Nimi").fill("Kesko")
        page.get_by_label("Määrä").fill("12")
        page.get_by_label("Hankintameno euroina").fill("240")
        page.get_by_role("button", name="Lisää positio").click()
        expect(page.get_by_text("KESKO.HE")).to_be_visible()

        page.get_by_role("link", name="Uusi ajo", exact=True).click()
        expect(page.locator("#poe-model")).to_be_disabled()
        expect(page.locator("#poe-model")).to_have_value("Claude-Haiku-5.5")
        expect(page.get_by_role("option", name="Claude-Sonnet-5.5")).to_have_count(1)
        page.get_by_role("button", name="Käynnistä").click()
        page.get_by_role("link", name="Avaa katsaus").click(timeout=60_000)
        expect(page.get_by_role("heading", name="Weekly portfolio brief")).to_be_visible()
        expect(page.get_by_text("Vaiheet")).to_be_visible()
        expect(page.get_by_text("Torjuttu syöte")).to_be_visible()
        expect(page.get_by_text("rinnakkain").first).to_be_visible()
        browser.close()
