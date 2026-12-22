"""Charts use the same euro path as the risk report."""

from pathlib import Path

from investment_signals.core.storage import SpanRecord
from investment_signals.plugins.investing.manual_prices import mark_portfolio
from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.plugins.investing.risk import compute_risk, euro_value_series
from investment_signals.web.charts import load_charts
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.summary import ai_summary

ROOT = Path(__file__).resolve().parents[1]


def test_the_chart_series_ends_on_the_risk_total() -> None:
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    market = FixtureMarket(ROOT / "examples" / "market")
    priced, prices, fx, sectors, marks, mark_as_of, skipped = mark_portfolio(portfolio, market, {})
    assert skipped == []
    covered = type(portfolio)(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    series = euro_value_series(covered, prices, fx, euro_marks=marks, mark_as_of=mark_as_of)
    risk = compute_risk(covered, prices, fx, sectors, euro_marks=marks, mark_as_of=mark_as_of)
    assert series[-1][1] == risk.total_value_eur
    assert series[0][1] > 0


def test_dashboard_charts_name_the_largest_holding(tmp_path: Path) -> None:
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
    charts = load_charts(paths)
    assert charts.error is None
    # Bars are labelled by name. The ticker stays in the hover title.
    assert '<span class="bar-name">Pohjola Telecom</span>' in str(charts.weights)
    assert 'title="Pohjola Telecom · PTEL.EX"' in str(charts.weights)
    assert "Technology" in str(charts.sectors)
    assert "Cash, separate from holdings" in str(charts.weights)
    assert "bar-fill accent" in str(charts.weights)
    assert "bar-fill accent" in str(charts.sectors)
    # The axis spans the values, not zero to the top, so a fall stays visible.
    assert "axis from 20,000 EUR" in str(charts.value)
    assert "26,000 EUR" in str(charts.value)
    assert "23,000 EUR" in str(charts.value)
    assert 'stroke="var(--accent)"' in str(charts.value)
    assert 'vector-effect="non-scaling-stroke"' in str(charts.value)
    # The drawing fills its box to meet the axis labels. The stroke above does not scale with it.
    assert 'preserveAspectRatio="none"' in str(charts.value)


def test_the_summary_counts_agents_and_skips_table_figures() -> None:
    markdown = "\n".join(
        [
            "## Summary",
            "",
            "### Headline here",
            "",
            "First sentence. Second sentence.",
            "",
            "## Holdings",
            "",
            "| Ticker |",
            "| --- |",
            "| 10 |",
        ]
    )
    spans = [
        SpanRecord("a", None, "agent.data_analyst", 0, 1, {}),
        SpanRecord("b", None, "guardrail.injection", 0, 1, {}),
    ]
    summary = ai_summary(markdown, spans)
    assert summary is not None
    assert summary.headline == "Headline here"
    assert summary.sentences == ("First sentence.", "Second sentence.")
    assert summary.agents == 1
    assert summary.injections == 1
    assert summary.model_numbers == 0
    assert summary.status == "1 agent · 1 injection blocked · 0 numbers from the model"


def test_value_axis_is_a_rounded_range_around_the_values() -> None:
    from investment_signals.web.charts import value_range

    assert value_range(41_200, 58_700) == (40_000, 50_000, 60_000)
    low, _mid, high = value_range(100, 100)
    assert low < 100 < high
    assert value_range(0, 0)[0] == 0
