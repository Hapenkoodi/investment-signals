"""Watchlist storage, settings precedence, and the optional brief section."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.core.guardrails import contains_digit
from investment_signals.core.llm import poe_request_settings
from investment_signals.plugins.investing.agents import WATCHLIST_DRAFT
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.settings import StoredSettings, effective_settings, save_stored
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner()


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
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return paths


def _session(tmp_path: Path) -> tuple[TestClient, str]:
    client = TestClient(create_app(_paths(tmp_path)))
    page = client.get("/")
    token = page.text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    return client, token


def test_cli_adds_lists_and_removes_a_name(tmp_path: Path) -> None:
    path = tmp_path / "watchlist.yaml"
    added = RUNNER.invoke(
        app,
        ["watchlist", "add", "saga.ex", "--note", "Demo", "--target", "22.5", "--file", str(path)],
    )
    assert added.exit_code == 0, added.stderr
    listed = RUNNER.invoke(app, ["watchlist", "list", "--file", str(path)])
    assert listed.exit_code == 0
    assert "SAGA.EX" in listed.stdout
    assert "22.5" in listed.stdout
    removed = RUNNER.invoke(app, ["watchlist", "remove", "SAGA.EX", "--file", str(path)])
    assert removed.exit_code == 0, removed.stderr
    empty = RUNNER.invoke(app, ["watchlist", "list", "--file", str(path)])
    assert "empty" in empty.stdout


def test_environment_beats_the_settings_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "settings.yaml"
    save_stored(
        path,
        StoredSettings(
            brief_provider="fake", poe_model="From-File", web_search=True, theme="light"
        ),
    )
    monkeypatch.setenv("INVESTMENT_PROVIDER", "poe")
    monkeypatch.setenv("POE_MODEL", "From-Env")
    monkeypatch.delenv("POE_WEB_SEARCH", raising=False)
    monkeypatch.delenv("POE_REASONING_EFFORT", raising=False)
    resolved = effective_settings(StoredSettings(poe_model="From-File", web_search=True))
    # File values apply when the env var is empty.
    assert resolved.web_search is True
    assert poe_request_settings(web_search=True)["extra_body"]["web_search"] is True
    monkeypatch.setenv("POE_WEB_SEARCH", "off")
    assert poe_request_settings(web_search=True)["extra_body"]["web_search"] is False
    resolved = effective_settings(
        StoredSettings(brief_provider="fake", poe_model="From-File", theme="light")
    )
    assert resolved.provider == "poe"
    assert resolved.poe_model == "From-Env"
    assert resolved.overrides["provider"] == "INVESTMENT_PROVIDER"
    assert path.exists()


def test_a_post_without_the_token_is_rejected(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    response = client.post("/watchlist", data={"ticker": "SAGA.EX"})
    assert response.status_code == 403
    assert "Form expired" in response.text


def test_settings_round_trip_hides_the_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE_API_KEY", "super-secret-value")
    client, token = _session(tmp_path)
    page = client.get("/settings")
    assert "Set in the environment." in page.text
    assert "super-secret-value" not in page.text
    saved = client.post(
        "/settings",
        data={
            "csrf": token,
            "brief_provider": "fake",
            "poe_model": "Claude-Haiku-5.5",
            "poe_models": "",
            "monthly_point_limit": "40",
            "reasoning_effort": "low",
            "web_search": "false",
            "market": "fixture",
            "include_watchlist": "true",
            "theme": "light",
            "base_currency": "EUR",
            "benchmark": "sp500",
            "poe_api_key": "super-secret-value",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    text = (tmp_path / "settings.yaml").read_text(encoding="utf-8")
    assert "super-secret-value" not in text
    assert "include_watchlist: true" in text
    assert "benchmark: sp500" in text
    assert "system theme" in client.get("/settings").text


def test_the_watchlist_page_quotes_the_example(tmp_path: Path) -> None:
    client, token = _session(tmp_path)
    page = client.get("/watchlist")
    assert "SAGA.EX" in page.text
    assert "21.40 EUR" in page.text
    added = client.post(
        "/watchlist",
        data={"csrf": token, "ticker": "PTEL.EX", "note": "Also watched", "target_price": "6"},
        follow_redirects=True,
    )
    assert added.status_code == 200
    assert "PTEL.EX" in added.text
    prefill = client.get("/holdings?prefill=PTEL.EX")
    assert re.search(r'name="ticker"[^>]*value="PTEL.EX"', prefill.text)


async def test_an_included_watchlist_is_measured_in_code(tmp_path: Path) -> None:
    watch = tmp_path / "watchlist.yaml"
    watch.write_text(
        "items:\n  - ticker: SAGA.EX\n    note: Demo\n    target_price: 22.5\n",
        encoding="utf-8",
    )
    result = await run_brief(
        BriefConfig(
            portfolio_path=ROOT / "examples" / "portfolio.yaml",
            provider="fake",
            market="fixture",
            market_dir=ROOT / "examples" / "market",
            news_dir=ROOT / "examples" / "news",
            reports_dir=ROOT / "examples" / "reports",
            db_path=tmp_path / "signals.db",
            include_watchlist=True,
            watchlist_path=watch,
        )
    )
    assert "## Watchlist" in result.markdown
    assert "21.40 EUR" in result.markdown
    assert WATCHLIST_DRAFT.headline in result.markdown
    assert contains_digit(WATCHLIST_DRAFT.prose()) is False
