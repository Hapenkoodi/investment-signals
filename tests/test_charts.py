"""Charts use the same euro path as the risk report."""

from pathlib import Path

from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.plugins.investing.risk import compute_risk, euro_value_series
from investment_signals.web.charts import load_charts
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def test_the_chart_series_ends_on_the_risk_total() -> None:
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    market = FixtureMarket(ROOT / "examples" / "market")
    prices = {item.ticker: market.history(item.ticker) for item in portfolio.holdings}
    fx = {
        item.currency: market.fx(item.currency)
        for item in portfolio.holdings
        if item.currency != "EUR"
    }
    sectors = {item.ticker: market.fundamentals(item.ticker).sector for item in portfolio.holdings}
    series = euro_value_series(portfolio, prices, fx)
    risk = compute_risk(portfolio, prices, fx, sectors)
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
    )
    ensure_demo_files(paths)
    charts = load_charts(paths)
    assert charts.error is None
    assert "NOKIA.HE" in str(charts.weights)
    assert "Technology" in str(charts.sectors)
    assert "<svg" in str(charts.value)
