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
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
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
        page.emulate_media(color_scheme="dark")
        page.goto(app_url)
        expect(page.get_by_role("heading", name="Example Nordic and US Portfolio")).to_be_visible()
        expect(page.get_by_text("Total value")).to_be_visible()
        expect(page.get_by_role("heading", name="Sectors")).to_be_visible()
        page.get_by_role("button", name="Switch to light theme").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        holdings = page.get_by_role("navigation", name="Portfolio")
        holdings.get_by_role("link", name="Holdings").click()
        page.get_by_label("Ticker", exact=True).fill("SAGA.EX")
        page.get_by_label("Name").fill("Saga Retail")
        page.get_by_label("Quantity").fill("12")
        page.get_by_label("Cost basis in euros").fill("240")
        page.get_by_role("button", name="Add holding").click()
        expect(page.get_by_text("SAGA.EX")).to_be_visible()

        page.get_by_role("navigation", name="Primary").get_by_role("link", name="Runs").click()
        page.get_by_role("link", name="New run").click()
        expect(page.locator("#poe-model")).to_be_disabled()
        expect(page.locator("#poe-model")).to_have_value("Claude-Haiku-5.5")
        expect(page.get_by_role("option", name="Claude-Sonnet-5.5")).to_have_count(1)
        page.get_by_role("button", name="Start").click()
        page.get_by_role("link", name="Open brief").click(timeout=60_000)
        expect(page.get_by_role("heading", name="Weekly portfolio brief")).to_be_visible()
        expect(page.get_by_role("heading", name="Timeline")).to_be_visible()
        expect(page.get_by_text("Rejected input")).to_have_count(2)
        expect(page.get_by_text("parallel").first).to_be_visible()
        page.get_by_role("navigation", name="Primary").get_by_role("link", name="Watchlist").click()
        expect(page.get_by_role("heading", name="Watchlist")).to_be_visible()
        expect(page.get_by_text("SAGA.EX").first).to_be_visible()
        expect(page.get_by_text("21.40 EUR").first).to_be_visible()
        page.get_by_role("navigation", name="Primary").get_by_role("link", name="Settings").click()
        expect(page.get_by_text("Not set.")).to_be_visible()
        expect(page.get_by_label("Theme default")).to_be_visible()
        browser.close()


def test_layout_at_desktop_and_phone_follows_the_system_theme(app_url: str, tmp_path: Path) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width, scheme in ((1440, "dark"), (1440, "light"), (390, "dark"), (390, "light")):
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.emulate_media(color_scheme=scheme)
            page.goto(app_url)
            page.evaluate("localStorage.removeItem('investment-signals-theme')")
            page.goto(app_url)
            page.wait_for_selector("text=Total value")
            expect(page.locator("html")).to_have_attribute("data-theme", scheme)
            expect(page.locator(".y-axis").first).to_contain_text("0")
            scroll = page.evaluate("() => document.documentElement.scrollWidth")
            client = page.evaluate("() => document.documentElement.clientWidth")
            assert scroll <= client + 1
            page.screenshot(path=str(tmp_path / f"dashboard-{width}-{scheme}.png"))
            page.goto(app_url + "/watchlist")
            page.wait_for_selector("text=SAGA.EX")
            scroll = page.evaluate("() => document.documentElement.scrollWidth")
            client = page.evaluate("() => document.documentElement.clientWidth")
            assert scroll <= client + 1
            page.screenshot(path=str(tmp_path / f"watchlist-{width}-{scheme}.png"))
            page.goto(app_url + "/settings")
            page.wait_for_selector("text=Holdings from transactions")
            scroll = page.evaluate("() => document.documentElement.scrollWidth")
            client = page.evaluate("() => document.documentElement.clientWidth")
            assert scroll <= client + 1
            page.goto(app_url + "/settings/api")
            page.wait_for_selector("text=Send euro prices")
            scroll = page.evaluate("() => document.documentElement.scrollWidth")
            client = page.evaluate("() => document.documentElement.clientWidth")
            assert scroll <= client + 1
            page.close()
        browser.close()


def test_the_navigation_fits_a_phone_with_a_wide_font(app_url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (390, 360, 320):
            page = browser.new_page(viewport={"width": width, "height": 700})
            page.goto(app_url + "/watchlist")
            # Letter spacing makes the text wide whatever fonts the machine has.
            page.add_style_tag(content=".nav a { letter-spacing: 1px; }")
            nav = page.evaluate(
                "() => { const n = document.querySelector('.nav');"
                " return [n.scrollWidth, n.clientWidth]; }"
            )
            assert nav[0] <= nav[1] + 1
            page.close()
        browser.close()


def test_the_chart_tip_shows_the_day_under_the_pointer(app_url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(app_url)
        plot = page.locator("#total-return .value-plot")
        first, last = plot.locator(".x-axis span").all_inner_texts()
        plot.scroll_into_view_if_needed()
        box = plot.bounding_box()
        assert box is not None
        middle = box["y"] + box["height"] / 3
        tip = plot.locator(".chart-tip")
        # The lines fill the box, so they meet the axis labels.
        drawn = plot.locator("svg line").first.bounding_box()
        assert drawn is not None
        assert drawn["width"] > box["width"] * 0.95
        page.mouse.move(box["x"] + 2, middle)
        expect(tip).to_contain_text(first)
        expect(tip).to_contain_text("Example index")
        page.mouse.move(box["x"] + box["width"] - 2, middle)
        expect(tip).to_contain_text(last)
        browser.close()
