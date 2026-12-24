"""Capture the README screenshots from the fictional example portfolio.

The dashboard, the brief, and the GIF come from the static demo, so they show
the recorded live brief in `examples/live/demo_run.json`. The editing pages
(holdings, settings, import, login) come from the local app on a temporary copy of
`examples/`, which writes one brief with the fake provider. Every image the
README links to is saved under `docs/screenshots/`. The animated `demo.gif`
needs Pillow:

    uv run --with pillow python scripts/capture_screenshots.py

Without Pillow the PNG files are still written and the GIF is skipped.
"""

import asyncio
import secrets
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import Page, sync_playwright

from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.plugins.investing.security_sources import broker_name, register_path
from investment_signals.plugins.investing.security_store import SecurityRegister
from investment_signals.web.app import create_app
from investment_signals.web.export_demo import export_demo
from investment_signals.web.login import save_password
from investment_signals.web.paths import WebPaths, ensure_demo_files, password_path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
OUT = ROOT / "docs" / "screenshots"
WIDE = {"width": 1440, "height": 900}
NARROW = {"width": 390, "height": 844}


def _paths(tmp: Path) -> WebPaths:
    paths = WebPaths(
        portfolio_path=tmp / "portfolio.yaml",
        transactions_path=tmp / "transactions.csv",
        db_path=tmp / "signals.db",
        market_dir=EXAMPLES / "market",
        news_dir=EXAMPLES / "news",
        reports_dir=EXAMPLES / "reports",
        example_portfolio=EXAMPLES / "portfolio.yaml",
        example_transactions=EXAMPLES / "transactions.csv",
        watchlist_path=tmp / "watchlist.yaml",
        settings_path=tmp / "settings.yaml",
        example_watchlist=EXAMPLES / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return paths


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _open(page: Page, url: str) -> None:
    page.goto(url)
    page.wait_for_load_state("networkidle")
    # A bar that stays on the screen would cover the middle of a tall picture.
    page.add_style_tag(content=".top, .save-bar { position: static !important; }")


def _section(page: Page, heading: str, path: Path) -> None:
    page.locator(f"section:has(:is(h2, h3):text-is('{heading}'))").last.screenshot(path=str(path))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    frames: list[Path] = []
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        paths = _paths(tmp)
        asyncio.run(
            run_brief(
                BriefConfig(
                    portfolio_path=paths.portfolio_path,
                    provider="fake",
                    market="fixture",
                    market_dir=paths.market_dir,
                    news_dir=paths.news_dir,
                    reports_dir=paths.reports_dir,
                    transactions_path=paths.transactions_path,
                    db_path=paths.db_path,
                )
            )
        )
        port = _free_port()
        server = uvicorn.Server(
            uvicorn.Config(create_app(paths), host="127.0.0.1", port=port, log_level="error")
        )
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        site = tmp / "site"
        export_demo(site)
        static = site.as_uri()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport=WIDE)
            page.emulate_media(color_scheme="dark")
            _open(page, static + "/index.html")
            page.screenshot(path=str(OUT / "dashboard.png"), full_page=True)
            _section(page, "Market sentiment", OUT / "sentiment-1440-dark.png")
            _section(page, "Dividend forecast", OUT / "dividends-1440-dark.png")
            for name in ("index-1m.html", "index-1y.html", "index-2y.html"):
                _open(page, f"{static}/{name}")
                frame = tmp / f"frame-{name}.png"
                page.screenshot(path=str(frame))
                frames.append(frame)
            _open(page, static + "/brief.html")
            page.screenshot(path=str(OUT / "brief.png"))
            frame = tmp / "frame-brief.png"
            page.screenshot(path=str(frame))
            frames.append(frame)
            _open(page, static + "/stock-PTEL.EX.html")
            page.screenshot(path=str(OUT / "indicators-1440-dark.png"), full_page=True)
            _open(page, base + "/transactions#import-drop")
            page.screenshot(path=str(OUT / "import-1440-dark.png"))
            page.locator("input[type=file]").first.set_input_files(
                str(EXAMPLES / "imports" / "nordnet_fi_export.csv")
            )
            page.get_by_role("button", name="Preview").first.click()
            page.wait_for_load_state("networkidle")
            page.screenshot(path=str(OUT / "import-preview-1440-dark.png"), full_page=True)
            for name, url in (
                ("holdings.png", "/holdings"),
                ("watchlist.png", "/watchlist"),
                ("calendar.png", "/calendar"),
                ("settings.png", "/settings"),
            ):
                _open(page, base + url)
                page.screenshot(path=str(OUT / name), full_page=True)
            # A broker's name for a holding whose ISIN the holdings file does not have.
            SecurityRegister(register_path(paths.portfolio_path)).sync(
                [broker_name("nordnet", "FI0000000101", "Pohjola Telecom Oyj")]
            )
            _open(page, base + "/securities")
            page.screenshot(path=str(OUT / "securities.png"), full_page=True)
            # The last trade once more, as if it had been imported twice.
            saved_trades = paths.transactions_path.read_text(encoding="utf-8")
            paths.transactions_path.write_text(
                saved_trades.rstrip("\n") + "\n" + saved_trades.splitlines()[-1] + "\n",
                encoding="utf-8",
            )
            _open(page, base + "/analysis")
            page.screenshot(path=str(OUT / "analysis.png"), full_page=True)
            _open(page, base + "/data")
            page.screenshot(path=str(OUT / "data.png"), full_page=True)
            paths.transactions_path.write_text(saved_trades, encoding="utf-8")
            # Mention trends are off by default. With the example market they use made-up counts.
            paths.settings_path.write_text(
                "mention_trend_source: gdelt\nmarket: fixture\n", encoding="utf-8"
            )
            _open(page, base + "/")
            page.locator("#holdings").screenshot(path=str(OUT / "mentions-1440-dark.png"))
            _open(page, base + "/stocks/PTEL.EX")
            page.locator("#mention-trend").screenshot(
                path=str(OUT / "mention-detail-1440-dark.png")
            )
            page.close()

            narrow = browser.new_page(viewport=NARROW)
            narrow.emulate_media(color_scheme="dark")
            _open(narrow, static + "/index.html")
            narrow.screenshot(path=str(OUT / "dashboard-390.png"), full_page=True)
            _section(narrow, "Market sentiment", OUT / "sentiment-390.png")
            _section(narrow, "Dividend forecast", OUT / "dividends-390.png")
            _open(narrow, static + "/stock-PTEL.EX.html")
            narrow.screenshot(path=str(OUT / "indicators-390.png"), full_page=True)
            _open(narrow, base + "/transactions#import-drop")
            narrow.locator("#import-drop").screenshot(path=str(OUT / "import-390.png"))
            _open(narrow, base + "/")
            narrow.locator("#holdings").screenshot(path=str(OUT / "mentions-390.png"))
            _open(narrow, base + "/stocks/PTEL.EX")
            narrow.locator("#mention-trend").screenshot(path=str(OUT / "mention-detail-390.png"))
            # Last, because every page asks for the password after this.
            save_password(password_path(paths), secrets.token_urlsafe(16))
            _open(narrow, base + "/")
            narrow.screenshot(path=str(OUT / "login-390.png"))
            browser.close()
        server.should_exit = True
        _gif(frames, OUT / "demo.gif")
    print(f"wrote screenshots to {OUT}")


def _gif(frames: list[Path], target: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        print("Pillow is not installed, so demo.gif was not rewritten.")
        return
    images = [Image.open(frame).convert("RGB").resize((960, 600)) for frame in frames]
    images[0].save(target, save_all=True, append_images=images[1:], duration=1800, loop=0)
    shutil.copystat(frames[0], target)


if __name__ == "__main__":
    main()
