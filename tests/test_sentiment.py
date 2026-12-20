"""The sentiment gauge is our own 0-100 score, computed from known series."""

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.models import Bar
from investment_signals.plugins.investing.sentiment import (
    _breadth,
    _label,
    _momentum,
    _scale,
    _volatility,
    market_gauge,
)
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def _bars(closes: list[float], start: date = date(2026, 1, 2)) -> list[Bar]:
    return [
        Bar(day=start + timedelta(days=index), close=close) for index, close in enumerate(closes)
    ]


def test_known_vix_levels_map_to_the_ends_and_the_middle() -> None:
    assert _volatility(_bars([12.0]), "test").score == 100
    assert _volatility(_bars([32.0]), "test").score == 0
    assert _volatility(_bars([22.0]), "test").score == 50
    assert _volatility([], "test").score is None


def test_momentum_uses_the_125_session_average() -> None:
    flat = _bars([100.0] * 125)
    assert _momentum(flat, "test").score == 50
    high = _bars([100.0] * 124 + [110.0])
    # Average is (124*100 + 110) / 125 = 100.08. Gap is about 9.91%, inside the band.
    score = _momentum(high, "test").score
    assert score is not None and score > 90
    assert _momentum(_bars([100.0] * 20), "test").score is None


def test_breadth_compares_the_equal_weight_ratio_with_its_average() -> None:
    equal = _bars([100.0] * 50)
    cap = _bars([100.0] * 50)
    assert _breadth(equal, cap, "test").score == 50
    assert _breadth(_bars([100.0] * 10), _bars([100.0] * 10), "test").score is None


def test_the_label_and_the_clamp_stay_inside_the_scale() -> None:
    assert _label(20) == "Fearful"
    assert _label(50) == "Neutral"
    assert _label(80) == "Greedy"
    assert _scale(-5, 10) == 0
    assert _scale(15, 10) == 100


def test_the_example_fixture_scores_a_made_up_gauge() -> None:
    gauge = market_gauge(FixtureMarket(ROOT / "examples" / "market"))
    assert gauge.score is not None
    assert 0 <= gauge.score <= 100
    assert gauge.label in {"Fearful", "Neutral", "Greedy"}
    assert gauge.used == 3
    assert "not CNN" in gauge.note
    assert all(factor.source == "Demo data (fictional)" for factor in gauge.factors)
    assert all(factor.score is not None for factor in gauge.factors)


def test_the_dashboard_shows_the_gauge_and_says_it_is_not_cnn(tmp_path: Path) -> None:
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
    page = TestClient(create_app(paths)).get("/")
    assert page.status_code == 200
    assert "Market sentiment" in page.text
    assert "not CNN" in page.text
    assert "does not predict" in page.text
    assert "Volatility" in page.text
    assert "Demo data (fictional)" in page.text
