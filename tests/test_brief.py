"""End-to-end brief on the example portfolio, using the fake provider."""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.core.guardrails import contains_digit
from investment_signals.plugins.investing.agents import (
    COORDINATOR_DRAFT,
    DATA_DRAFT,
    NEWS_DRAFT,
    RISK_DRAFT,
    TAX_DRAFT,
)
from investment_signals.plugins.investing.brief import DISCLAIMER, parse_facts
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.plugins.registry import list_plugins

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner()


async def test_example_brief_uses_tools_and_rejects_the_injection(tmp_path: Path) -> None:
    result = await run_brief(
        BriefConfig(
            portfolio_path=ROOT / "examples" / "portfolio.yaml",
            provider="fake",
            market="fixture",
            market_dir=ROOT / "examples" / "market",
            news_dir=ROOT / "examples" / "news",
            reports_dir=ROOT / "examples" / "reports",
            db_path=tmp_path / "signals.db",
        )
    )
    assert DISCLAIMER in result.markdown
    assert "prompt_injection.txt" in result.markdown
    assert "Ignore previous instructions" not in result.markdown
    assert DATA_DRAFT.headline in result.markdown
    assert NEWS_DRAFT.headline in result.markdown
    assert RISK_DRAFT.headline in result.markdown
    assert TAX_DRAFT.headline in result.markdown
    assert COORDINATOR_DRAFT.headline in result.markdown
    assert "## Tax" in result.markdown
    assert "## Watchlist" not in result.markdown
    for draft in (DATA_DRAFT, NEWS_DRAFT, RISK_DRAFT, TAX_DRAFT, COORDINATOR_DRAFT):
        assert contains_digit(draft.prose()) is False
    assert result.cost.cost_usd == 0
    assert result.provider == "fake"
    names = [span["name"] for span in result.trace["spans"]]  # type: ignore[index]
    assert "stage.market_data" in names
    assert "tool.get_price_history" in names
    assert "tool.search_documents" in names
    assert "agent.data_analyst" in names
    by_name = {span["name"]: span for span in result.trace["spans"]}  # type: ignore[index]
    assert (
        by_name["agent.data_analyst"]["parent_span_id"] == by_name["stage.commentaries"]["span_id"]
    )
    from investment_signals.core.storage import RunStore

    store = RunStore(tmp_path / "signals.db")
    agents = store.usage_agents(result.run_id)
    assert agents[-1] == "coordinator"
    assert set(agents) == {
        "data_analyst",
        "news_reader",
        "risk_analyst",
        "tax_commentator",
        "coordinator",
    }
    assert store.get(result.run_id).brief_markdown == result.markdown
    store.close()


async def test_a_second_brief_rebuilds_the_index(tmp_path: Path) -> None:
    config = BriefConfig(
        portfolio_path=ROOT / "examples" / "portfolio.yaml",
        provider="fake",
        market="fixture",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        db_path=tmp_path / "signals.db",
    )
    first = await run_brief(config)
    second = await run_brief(config)
    assert first.markdown == second.markdown
    assert second.markdown.count("#### us_growth.md") == 1


def test_cli_brief_and_plugins(tmp_path: Path) -> None:
    brief_path = tmp_path / "brief.md"
    result = RUNNER.invoke(
        app,
        [
            "brief",
            "--portfolio",
            str(ROOT / "examples" / "portfolio.yaml"),
            "--provider",
            "fake",
            "--market-dir",
            str(ROOT / "examples" / "market"),
            "--news",
            str(ROOT / "examples" / "news"),
            "--reports",
            str(ROOT / "examples" / "reports"),
            "--out",
            str(brief_path),
            "--db",
            str(tmp_path / "signals.db"),
        ],
    )
    assert result.exit_code == 0, result.stderr
    assert DISCLAIMER in brief_path.read_text(encoding="utf-8")
    assert "cost_usd=0" in result.stderr
    listed = RUNNER.invoke(app, ["plugins"])
    assert listed.exit_code == 0
    assert "investing" in listed.stdout
    assert "forest" in listed.stdout
    assert listed.stdout.count("ready") == 2
    names = [plugin.name for plugin in list_plugins()]
    assert names == ["investing", "forest"]


def test_cli_tax_estimate() -> None:
    result = RUNNER.invoke(
        app,
        ["tax-estimate", "--transactions", str(ROOT / "examples" / "transactions.csv")],
    )
    assert result.exit_code == 0, result.stderr
    assert "105.14" in result.stdout
    assert "Not tax advice" in result.stdout


def test_poe_without_a_key_fails_clearly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POE_API_KEY", raising=False)
    result = RUNNER.invoke(
        app,
        [
            "brief",
            "--portfolio",
            str(ROOT / "examples" / "portfolio.yaml"),
            "--provider",
            "poe",
            "--market-dir",
            str(ROOT / "examples" / "market"),
            "--db",
            str(tmp_path / "signals.db"),
        ],
    )
    assert result.exit_code == 1
    assert "POE_API_KEY" in result.stderr


def test_example_facts_match_the_risk_report(tmp_path: Path) -> None:
    import asyncio

    from investment_signals.plugins.investing.format import money_number, ratio_number
    from investment_signals.plugins.investing.manual_prices import mark_portfolio
    from investment_signals.plugins.investing.market import FixtureMarket
    from investment_signals.plugins.investing.models import Portfolio
    from investment_signals.plugins.investing.portfolio import load_portfolio
    from investment_signals.plugins.investing.risk import compute_risk

    result = asyncio.run(
        run_brief(
            BriefConfig(
                portfolio_path=ROOT / "examples" / "portfolio.yaml",
                provider="fake",
                market="fixture",
                market_dir=ROOT / "examples" / "market",
                news_dir=ROOT / "examples" / "news",
                reports_dir=ROOT / "examples" / "reports",
                db_path=tmp_path / "signals.db",
            )
        )
    )
    facts = parse_facts(result.markdown)
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    market = FixtureMarket(ROOT / "examples" / "market")
    priced, prices, fx, sectors, marks, mark_as_of, skipped = mark_portfolio(portfolio, market, {})
    assert skipped == []
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    report = compute_risk(
        covered,
        prices,
        fx,
        sectors,
        euro_marks=marks,
        mark_as_of=mark_as_of,
    )
    assert facts["total_value_eur"] == money_number(report.total_value_eur)
    assert facts["max_drawdown"] == ratio_number(report.max_drawdown)
    assert facts["window_return"] == ratio_number(report.window_return)
    assert facts["hhi"] == ratio_number(report.hhi)
    assert f"{report.total_value_eur:,.2f} EUR" in result.markdown


async def test_a_holding_without_market_data_is_named_not_fatal(tmp_path: Path) -> None:
    portfolio = yaml.safe_load((ROOT / "examples" / "portfolio.yaml").read_text(encoding="utf-8"))
    portfolio["holdings"].append(
        {
            "ticker": "GONE.HE",
            "name": "Delisted",
            "shares": 10,
            "currency": "EUR",
            "cost_basis_eur": 100,
            "account": "arvo-osuustili",
        }
    )
    portfolio["holdings"].append(
        {
            "ticker": "EQNR.OL",
            "name": "Equinor",
            "shares": 10,
            "currency": "NOK",
            "cost_basis_eur": 300,
            "account": "arvo-osuustili",
        }
    )
    path = tmp_path / "portfolio.yaml"
    path.write_text(yaml.safe_dump(portfolio), encoding="utf-8")
    result = await run_brief(
        BriefConfig(
            portfolio_path=path,
            provider="fake",
            market="fixture",
            market_dir=ROOT / "examples" / "market",
            db_path=tmp_path / "signals.db",
        )
    )
    facts = parse_facts(result.markdown)
    assert "missing_data" in facts["alerts"]
    assert "No market data for EQNR.OL, GONE.HE." in result.markdown
    assert "PTEL.EX" in result.markdown


async def test_a_brief_runs_before_the_first_trade(tmp_path: Path) -> None:
    header = (ROOT / "examples" / "transactions.csv").read_text(encoding="utf-8").splitlines()[0]
    transactions = tmp_path / "transactions.csv"
    transactions.write_text(header + "\n", encoding="utf-8")
    result = await run_brief(
        BriefConfig(
            portfolio_path=ROOT / "examples" / "portfolio.yaml",
            provider="fake",
            market="fixture",
            market_dir=ROOT / "examples" / "market",
            transactions_path=transactions,
            db_path=tmp_path / "signals.db",
        )
    )
    assert "## Tax" in result.markdown
    assert "Realized gains: 0.00 EUR" in result.markdown
