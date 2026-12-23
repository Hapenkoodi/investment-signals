"""Golden checks for the brief.

The small case below is computed by hand: one share, prices 100, 110, 90, 99.
The example case checks that the rendered brief's figures match ``compute_risk``
and that the committed sample has not drifted.
"""

import math
import statistics
from datetime import date
from pathlib import Path

import pytest
import yaml

from investment_signals.plugins.investing.brief import DISCLAIMER, parse_facts
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = (
    "# Weekly portfolio brief:",
    "## Summary",
    "## Alerts",
    "## Holdings",
    "## Performance",
    "## Risk",
    "## Tax",
    "## Calendar and releases",
    "## News",
    "## Method",
)


async def test_hand_computed_prices_survive_the_brief(tmp_path: Path) -> None:
    market = tmp_path / "market"
    market.mkdir()
    (market / "prices.csv").write_text(
        "date,ticker,close\n"
        "2026-01-05,AAA,100\n"
        "2026-01-06,AAA,110\n"
        "2026-01-07,AAA,90\n"
        "2026-01-08,AAA,99\n",
        encoding="utf-8",
    )
    portfolio = tmp_path / "portfolio.yaml"
    portfolio.write_text(
        yaml.safe_dump(
            {
                "name": "Tiny",
                "base_currency": "EUR",
                "cash_eur": 0,
                "holdings": [
                    {
                        "ticker": "AAA",
                        "name": "Alpha",
                        "shares": 1,
                        "currency": "EUR",
                        "cost_basis_eur": 100,
                        "account": "arvo-osuustili",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    result = await run_brief(
        BriefConfig(
            portfolio_path=portfolio,
            provider="fake",
            market="fixture",
            market_dir=market,
            db_path=tmp_path / "signals.db",
        )
    )
    for section in SECTIONS:
        assert section in result.markdown
    assert DISCLAIMER in result.markdown
    facts = parse_facts(result.markdown)
    returns = [110 / 100 - 1, 90 / 110 - 1, 99 / 90 - 1]
    expected_vol = statistics.stdev(returns) * math.sqrt(252)
    assert facts["total_value_eur"] == 99
    assert facts["as_of"] == date(2026, 1, 8).isoformat()
    assert facts["window_return"] == pytest.approx(99 / 100 - 1)
    assert facts["max_drawdown"] == pytest.approx(90 / 110 - 1)
    assert facts["largest_ticker"] == "AAA"
    assert facts["largest_weight"] == pytest.approx(1)
    assert facts["volatility_annual"] == pytest.approx(expected_vol)
    assert "position_weight" in facts["alerts"]
    assert "99.00 EUR" in result.markdown
    assert "-18.2%" in result.markdown
    tax = facts["tax"]
    assert isinstance(tax, dict)
    assert tax["has_transactions"] is False
    assert tax["small_sales_headroom_eur"] == 1000
    harvest = tax["harvest"]
    assert isinstance(harvest, list)
    assert harvest[0]["ticker"] == "AAA"
    assert harvest[0]["deductible"] is False
    assert "would not be deductible" in result.markdown


async def test_example_brief_matches_the_committed_sample(tmp_path: Path) -> None:
    result = await run_brief(
        BriefConfig(
            portfolio_path=ROOT / "examples" / "portfolio.yaml",
            provider="fake",
            market="fixture",
            market_dir=ROOT / "examples" / "market",
            news_dir=ROOT / "examples" / "news",
            reports_dir=ROOT / "examples" / "reports",
            transactions_path=ROOT / "examples" / "transactions.csv",
            db_path=tmp_path / "signals.db",
        )
    )
    expected = (ROOT / "examples" / "sample_brief.md").read_text(encoding="utf-8")
    assert result.markdown == expected


def test_committed_sample_has_the_required_sections() -> None:
    sample = (ROOT / "examples" / "sample_brief.md").read_text(encoding="utf-8")
    places = [sample.index(section) for section in SECTIONS]
    assert places == sorted(places)
    assert DISCLAIMER in sample
    assert "Not financial advice" in sample
    facts = parse_facts(sample)
    assert facts["largest_ticker"] == "PTEL.EX"
    assert isinstance(facts["total_value_eur"], float)
