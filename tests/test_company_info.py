"""What the Indicators page tells about the company. No network."""

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import save_portfolio
from investment_signals.plugins.investing.price_store import PriceStore, refresh_store
from investment_signals.plugins.investing.profile import Profile
from investment_signals.plugins.investing.suggestions import (
    Suggestion,
    SuggestionDay,
    save_day,
)
from investment_signals.settings import StoredSettings, save_stored
from investment_signals.web.app import create_app
from investment_signals.web.paths import (
    WebPaths,
    ensure_demo_files,
    price_store_path,
    suggestions_path,
)
from investment_signals.web.stock import load_stock

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 18)
ISIN = "IE0000000001"
FULL = {
    "shortName": "Made Up Pumps",
    "sector": "Industrials",
    "industry": "Pumps",
    "currency": "EUR",
    "marketCap": 2_500_000_000,
    "longBusinessSummary": "Makes <b>pumps</b>. Sells them in Finland.",
    "website": "https://www.example.com",
}


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    made = WebPaths(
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
    ensure_demo_files(made)
    return made


def _refresh(store: PriceStore, info: dict[str, Any], ticker: str = "NEWA.EX") -> None:
    refresh_store(
        store,
        [ticker],
        [],
        start=DAY,
        end=DAY,
        fetch_bars=lambda *_: [(date(2026, 12, 17), 10.0), (DAY, 11.0)],
        fetch_info=lambda _: info,
    )


@pytest.fixture
def live(paths: WebPaths, monkeypatch: pytest.MonkeyPatch) -> WebPaths:
    """Saved live prices, and a holding of NEWA.EX and one known only by its ISIN."""

    monkeypatch.setattr("investment_signals.web.snapshot.schedule_price_refresh", lambda *_: None)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    holdings = [
        Holding(
            ticker=ticker,
            name=f"Name of {ticker}",
            shares=1.0,
            currency="EUR",
            cost_basis_eur=10.0,
            account="arvo-osuustili",
        )
        for ticker in ("NEWA.EX", ISIN)
    ]
    save_portfolio(
        paths.portfolio_path,
        Portfolio(name="Fictional", base_currency="EUR", cash_eur=0.0, holdings=holdings),
    )
    return paths


def test_the_example_page_describes_the_company_without_links(paths: WebPaths) -> None:
    page = TestClient(create_app(paths)).get("/stocks/PTEL.EX").text
    assert "<h1>Pohjola Telecom</h1>" in page
    assert "About the company" in page
    assert "Makes radio network equipment" in page
    assert "Communication equipment" in page
    assert "6.2 billion EUR" in page
    assert "finance.yahoo.com" not in page
    # The figures that were there before are still there.
    assert "EV/EBITDA" in page
    assert "Volatility" in page


def test_a_live_page_shows_the_saved_facts_escaped_and_with_links(live: WebPaths) -> None:
    _refresh(PriceStore(price_store_path(live)), FULL)
    page = TestClient(create_app(live)).get("/stocks/NEWA.EX").text
    assert "Makes &lt;b&gt;pumps&lt;/b&gt;. Sells them in Finland." in page
    assert "https://finance.yahoo.com/quote/NEWA.EX" in page
    assert 'href="https://www.example.com"' in page


def test_an_isin_has_no_link_to_yahoo(live: WebPaths) -> None:
    view = load_stock(live, ISIN, today=DAY)
    assert view is not None
    assert view.company.quote_url == ""
    assert view.company.summary == ""


def test_a_partial_answer_keeps_the_saved_facts(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    _refresh(store, FULL)
    _refresh(store, {"marketCap": 3_000_000_000})
    found = store.profile("newa.ex")
    assert found is not None
    assert (found.industry, found.market_cap) == ("Pumps", 3_000_000_000)
    assert found.summary.startswith("Makes")


def test_a_store_from_an_earlier_version_gets_the_new_column(tmp_path: Path) -> None:
    path = tmp_path / "prices.sqlite"
    _refresh(PriceStore(path), FULL)
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE fundamentals DROP COLUMN profile")
    db.close()
    store = PriceStore(path)
    assert store.profile("NEWA.EX") is None
    assert store.facts("NEWA.EX") is not None
    _refresh(store, FULL)
    found = store.profile("NEWA.EX")
    assert found is not None and found.industry == "Pumps"


def test_gaps_are_filled_from_a_suggestion_of_the_same_source(live: WebPaths) -> None:
    _refresh(PriceStore(price_store_path(live)), {"shortName": "Made Up Pumps"})
    item = Suggestion(
        ticker="NEWA.EX",
        name="Made Up Pumps",
        sector="Industrials",
        currency="EUR",
        price=11.0,
        as_of=DAY,
        reasons=(),
        financial=(),
        risk=(),
        profile=Profile(industry="Pumps", summary="Makes pumps."),
    )
    save_day(suggestions_path(live), SuggestionDay(DAY, "fixture", (item,)))
    view = load_stock(live, "NEWA.EX", today=DAY)
    assert view is not None and view.company.summary == ""
    suggestions_path(live).unlink()
    save_day(suggestions_path(live), SuggestionDay(DAY, "stored", (item,)))
    view = load_stock(live, "NEWA.EX", today=DAY)
    assert view is not None and view.company.summary == "Makes pumps."
    assert ("Industry", "Pumps") in view.company.facts
