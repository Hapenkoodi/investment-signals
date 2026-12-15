"""Charts use the same euro path as the risk report."""

from pathlib import Path

from investment_signals.plugins.investing.manual_prices import mark_portfolio
from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.plugins.investing.risk import compute_risk, euro_value_series
from investment_signals.web.charts import load_charts
from investment_signals.web.paths import WebPaths, ensure_demo_files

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
    assert "NOKIA.HE" in str(charts.weights)
    assert "Technology" in str(charts.sectors)
    assert "<svg" in str(charts.value)
