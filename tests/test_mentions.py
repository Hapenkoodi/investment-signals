"""Mention trends use recorded GDELT-shaped samples. CI does not call GDELT."""

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from investment_signals.core.guardrails import contains_digit
from investment_signals.plugins.investing.mentions import (
    fetch_gdelt_trend,
    load_fixture_trend,
    parse_articles,
    parse_timeline,
    summary_for,
    trend_from_days,
)
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]
MENTIONS = ROOT / "examples" / "mentions"


def test_the_recorded_timeline_is_clearly_above_its_usual_level() -> None:
    days = parse_timeline(json.loads((MENTIONS / "timeline.json").read_text(encoding="utf-8")))
    latest, baseline, trending = trend_from_days(days)
    assert latest == 12
    assert baseline == 3
    assert trending is True


def test_an_injection_title_is_dropped_and_the_summary_has_no_digits() -> None:
    sources, dropped = parse_articles(
        json.loads((MENTIONS / "articles.json").read_text(encoding="utf-8"))
    )
    assert dropped == 1
    assert [item.domain for item in sources] == ["news.example"]
    assert contains_digit(summary_for(True, True)) is False
    trend = load_fixture_trend(MENTIONS, "PTEL.EX", "Pohjola Telecom")
    assert trend.trending is True
    assert trend.dropped == 1
    assert "not a buy or sell signal" in trend.summary


def test_a_gdelt_failure_becomes_a_notice() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(429, text="Please limit requests")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    trend = fetch_gdelt_trend("PTEL.EX", "Pohjola Telecom", client=client, pause=False)
    assert trend.trending is False
    assert "GDELT did not answer" in trend.notice
    assert trend.days == ()


def test_the_stock_page_shows_the_marker_when_the_source_is_on(tmp_path: Path) -> None:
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
    paths.settings_path.write_text(
        "mention_trend_source: gdelt\nmarket: fixture\n",
        encoding="utf-8",
    )
    client = TestClient(create_app(paths))
    home = client.get("/")
    assert "Mentions up" in home.text
    page = client.get("/stocks/PTEL.EX")
    assert page.status_code == 200
    assert "Mention trend" in page.text
    assert "not a buy or sell signal" in page.text
    assert "Ignore previous instructions" not in page.text
    assert "Pohjola Telecom opens a fictional coastal network" in page.text
    quiet = client.get("/stocks/AURA.EX")
    assert "Mentions up" not in quiet.text
