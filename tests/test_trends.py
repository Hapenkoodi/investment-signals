"""Price trends: the averages, the 52-week high and low, and where they show."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.investing.models import Bar
from investment_signals.plugins.investing.trends import (
    FALLING,
    MIXED,
    RISING,
    price_trend,
    trend_indicators,
    trend_state,
)
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
END = date(2026, 6, 30)


def _bars(closes: list[float]) -> list[Bar]:
    """One close for each calendar day, the last one on END."""

    first = END - timedelta(days=len(closes) - 1)
    return [Bar(first + timedelta(days=n), close) for n, close in enumerate(closes)]


def test_the_figures_match_a_hand_calculation() -> None:
    trend = price_trend(_bars([float(n) for n in range(1, 401)]))
    assert trend.as_of == END
    assert trend.state == RISING
    assert trend.quarter == pytest.approx(400 / 337 - 1)
    assert trend.versus_short == pytest.approx(400 / 375.5 - 1)
    assert trend.versus_long == pytest.approx(400 / 300.5 - 1)
    assert trend.versus_high == pytest.approx(0)
    # 52 weeks back from the last day is the close 36.
    assert trend.versus_low == pytest.approx(400 / 36 - 1)


def test_the_state_needs_the_price_and_both_averages_in_order() -> None:
    assert trend_state([float(n) for n in range(1, 201)]) == RISING
    assert trend_state([float(n) for n in range(200, 0, -1)]) == FALLING
    assert trend_state([100.0] * 200) == MIXED
    assert trend_state([*(float(n) for n in range(1, 200)), 1.0]) == MIXED


def test_a_short_history_leaves_blanks() -> None:
    assert price_trend([]).as_of is None
    short = price_trend(_bars([100.0] * 60))
    assert (short.state, short.quarter, short.versus_long) == ("", None, None)
    assert short.versus_short == 0
    # 199 closes are one too few for the average, and less than a year for the high and the low.
    almost = price_trend(_bars([100.0] * 199))
    assert (almost.state, almost.versus_long) == ("", None)
    assert (almost.versus_high, almost.versus_low, almost.changes) == (None, None, ())


def test_the_year_may_start_a_few_days_late_but_not_more() -> None:
    assert price_trend(_bars([100.0] * 358)).versus_high == 0
    assert price_trend(_bars([100.0] * 357)).versus_high is None


def test_a_high_older_than_52_weeks_does_not_count() -> None:
    # The first close is 365 days before the last one, the second is 364 days before it.
    assert price_trend(_bars([500.0, *[100.0] * 365])).versus_high == 0
    assert price_trend(_bars([500.0, *[100.0] * 364])).versus_high == pytest.approx(-0.8)


def test_only_what_is_new_in_five_sessions_is_told() -> None:
    flat = [100.0] * 400
    assert price_trend(_bars(flat)).changes == ()
    up = price_trend(_bars([*flat, 120.0]))
    assert up.changes == (
        "Rose above its 200-day average",
        "50-day average rose above the 200-day average",
        "New 52-week high",
    )
    down = price_trend(_bars([*flat, 80.0]))
    assert down.changes == (
        "Fell below its 200-day average",
        "50-day average fell below the 200-day average",
        "New 52-week low",
    )
    # The same step six sessions ago is not news any more.
    assert price_trend(_bars([*flat, *[120.0] * 6])).changes == ()


def test_the_rows_name_their_source_and_day() -> None:
    rows = trend_indicators(price_trend(_bars([100.0] * 400)))
    assert len(rows) == 5
    assert all(row.source and row.as_of == END and row.detail for row in rows)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=EXAMPLES / "market",
        news_dir=EXAMPLES / "news",
        reports_dir=EXAMPLES / "reports",
        example_portfolio=EXAMPLES / "portfolio.yaml",
        example_transactions=EXAMPLES / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=EXAMPLES / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return TestClient(create_app(paths))


def _panel(text: str) -> str:
    return text.split('id="trends"', 1)[1].split("</section>", 1)[0]


def test_the_portfolio_page_shows_the_same_trends_for_every_period(client: TestClient) -> None:
    panel = _panel(client.get("/").text)
    assert "Against 200-day average" in panel
    assert "not investment advice" in panel
    assert panel == _panel(client.get("/?period=1m").text)


def test_the_currencies_do_not_follow_the_period_either(client: TestClient) -> None:
    def table(address: str) -> str:
        return client.get(address).text.split('id="currencies"', 1)[1].split("</section>", 1)[0]

    panel = table("/")
    assert "USD" in panel and "SEK" in panel and "Together" in panel
    assert "Funds priced in euros are" in panel
    assert panel == table("/?period=1m")


def test_the_stock_page_and_the_watchlist_show_the_trend(client: TestClient) -> None:
    text = client.get("/stocks/PTEL.EX").text
    assert text.count('id="trend"') == 1
    assert "Against 52-week high" in text
    listed = client.get("/watchlist").text
    assert any(
        f"<small>Trend: {state.lower()}</small>" in listed for state in (RISING, FALLING, MIXED)
    )
