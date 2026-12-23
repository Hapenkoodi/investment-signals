"""HTTP tests for the local dashboard. The brief uses the fake provider."""

import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals import __version__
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


def test_dashboard_shows_the_demo_portfolio(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    response = client.get("/")
    assert response.status_code == 200
    assert "Pohjola Telecom" in response.text
    assert "Total value" in response.text
    assert "Unrealised gain" in response.text
    # Six months by default: the last close on or before 11 June 2026.
    assert "Change, 6 months" in response.text
    assert "Since 11 Jun 2026" in response.text
    assert "the first saved price" not in response.text
    assert "Period change" not in response.text
    assert "<svg" in response.text
    assert "Sectors" in response.text
    assert "Not financial advice" in response.text
    assert "prefers-color-scheme" in response.text
    assert "investment-signals-theme" in response.text


def test_add_edit_and_remove_a_holding(tmp_path: Path) -> None:
    client, token = _session(tmp_path)
    created = client.post(
        "/holdings",
        data={
            "csrf": token,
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
            "csrf": token,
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

    removed = client.post("/holdings/SAMPO.HE/delete", data={"csrf": token}, follow_redirects=True)
    assert removed.status_code == 200
    assert "SAMPO.HE" not in removed.text


def test_invalid_holding_is_rejected(tmp_path: Path) -> None:
    client, token = _session(tmp_path)
    response = client.post(
        "/holdings",
        data={
            "csrf": token,
            "ticker": "BAD TICKER",
            "name": "Nope",
            "shares": "1",
            "currency": "EUR",
            "cost_basis_eur": "1",
            "account": "arvo-osuustili",
        },
    )
    assert response.status_code == 400
    assert "letters, numbers" in response.text


def test_add_dividend_and_run_a_fake_brief(tmp_path: Path) -> None:
    client, token = _session(tmp_path)
    trade = client.post(
        "/transactions",
        data={
            "csrf": token,
            "trade_date": "2026-05-01",
            "ticker": "PTEL.EX",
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
    assert "Dividend" in trade.text

    started = client.post("/runs", data={"csrf": token, "provider": "fake"}, follow_redirects=False)
    assert started.status_code == 303
    job_url = started.headers["location"]
    deadline = time.time() + 60
    body = ""
    while time.time() < deadline:
        page = client.get(job_url)
        body = page.text
        if "Open brief" in body or "failed" in body:
            break
        time.sleep(0.2)
    assert "Open brief" in body
    match = re.search(r'href="(/runs/[0-9a-f]+)"', body)
    assert match is not None
    brief = client.get(match.group(1))
    assert brief.status_code == 200
    assert "Weekly portfolio brief" in brief.text
    assert "cost" in brief.text.lower()
    assert "Rejected input" in brief.text
    assert "prompt_injection.txt" in brief.text
    assert "parallel" in brief.text
    assert "fake" in brief.text


def test_the_run_form_lists_poe_bots_and_a_typed_name_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.setenv("POE_MONTHLY_POINT_LIMIT", "100")
    monkeypatch.setenv("POE_MODELS", "Alpha,Beta")
    monkeypatch.setenv("POE_MODEL", "Gamma")
    seen: dict[str, str] = {}

    async def fake_run(config: object, scripts: object = None, on_stage: object = None) -> None:
        del scripts, on_stage
        seen["model"] = str(getattr(config, "model", ""))
        seen["env"] = __import__("os").environ.get("POE_MODEL", "")
        raise RuntimeError("stopped in test")

    monkeypatch.setattr("investment_signals.web.jobs.run_brief", fake_run)
    client, token = _session(tmp_path)
    form = client.get("/runs/new")
    assert "Alpha" in form.text
    assert "Gamma" in form.text
    assert "Claude-Sonnet-4.5" not in form.text
    started = client.post(
        "/runs",
        data={"csrf": token, "provider": "poe", "model": "Alpha", "model_name": "My-Bot"},
        follow_redirects=True,
    )
    assert started.status_code == 200
    deadline = time.time() + 5
    while time.time() < deadline and "model" not in seen:
        time.sleep(0.05)
    assert seen["model"] == "My-Bot"
    assert seen["env"] == "My-Bot"


def test_an_etf_on_an_equity_savings_account_is_warned(tmp_path: Path) -> None:
    client, token = _session(tmp_path)
    created = client.post(
        "/holdings",
        data={
            "csrf": token,
            "ticker": "BAD.ETF",
            "name": "Misplaced",
            "shares": "1",
            "cost_basis_eur": "10",
            "currency": "EUR",
            "account": "osakesaastotili",
            "instrument": "etf",
            "price_eur": "10",
            "price_date": "2026-12-11",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "ETF" in created.text
    home = client.get("/")
    assert "equity savings account" in home.text


def test_stock_page_shows_fixture_indicators_and_blank_gaps(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    home = client.get("/")
    assert f"Version {__version__}." in home.text
    assert 'href="/stocks/PTEL.EX"' in home.text
    pohjola = client.get("/stocks/PTEL.EX")
    assert pohjola.status_code == 200
    assert "17.40×" in pohjola.text
    assert "8.40×" in pohjola.text
    assert "6.2%" in pohjola.text
    assert "4.1%" in pohjola.text
    assert "0.35" in pohjola.text
    assert "Demo data (fictional)" in pohjola.text
    assert 'data-label="Source"><span title="' in pohjola.text
    assert ">Price history</span>" in pohjola.text
    assert ">Other holdings</span>" in pohjola.text
    assert "252-day year" in pohjola.text
    assert "2026-12-11" in pohjola.text
    assert "Volatility" in pohjola.text
    assert "Max drawdown" in pohjola.text
    assert "1-day 95% VaR" in pohjola.text
    assert "other holdings" in pohjola.text
    assert f"Version {__version__}." in pohjola.text
    aurora = client.get("/stocks/AURA.EX")
    assert "12.10×" in aurora.text
    assert "EV/EBITDA" in aurora.text
    assert aurora.text.split("EV/EBITDA", 1)[1].split("</tr>", 1)[0].count("—") >= 1
    etf = client.get("/stocks/NORD.ETF")
    assert etf.status_code == 200
    assert "Nordic Equity ETF" in etf.text
    assert etf.text.count("—") >= 4
    fund = client.get("/stocks/POHJOINEN")
    assert "manual euro price" in fund.text
    assert "—" in fund.text
    missing = client.get("/stocks/NOT-A-NAME")
    assert missing.status_code == 404
    watch = client.get("/stocks/SAGA.EX")
    assert watch.status_code == 200
    assert "Saga Retail" in watch.text


def test_holdings_show_a_share_count_without_a_currency(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    page = client.get("/holdings").text
    row = page.split(">FJORD-B.EX</a></td>", 1)[1].split("</tr>", 1)[0]
    assert re.search(r'<td class="num" data-label="Quantity">\s*70\s*</td>', row)
    assert "70 SEK" not in row
    assert "· SEK</small>" in row


def test_example_news_is_only_for_the_example_portfolio(tmp_path: Path) -> None:
    from investment_signals.web.paths import document_dirs

    paths = _paths(tmp_path)
    assert document_dirs(paths) == (paths.news_dir, paths.reports_dir)
    text = paths.portfolio_path.read_text(encoding="utf-8")
    renamed = text.replace("name: Example Nordic and US Portfolio", "name: My own")
    assert renamed != text
    paths.portfolio_path.write_text(renamed, encoding="utf-8")
    assert document_dirs(paths) == (None, None)
    own = tmp_path / "news"
    own.mkdir()
    assert document_dirs(paths) == (own, None)


def test_the_period_chips_change_the_return_and_the_chart(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)))
    month = client.get("/?period=1m").text
    assert "Change, 1 month" in month
    # 30 days before 11 Dec is 11 Nov. The opening value is the close before it.
    assert "Since 10 Nov 2026" in month
    assert '<a href="?period=1m#performance" title="1 month" aria-current="true">1M</a>' in month
    assert "2026-11-10" in month  # the value chart starts with the period
    assert "Change, 6 months" in client.get("/?period=bogus").text
    assert "Change, year to date" in client.get("/?period=ytd").text
