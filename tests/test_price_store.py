"""Saved prices: the store, a parallel refresh, and an offline dashboard."""

import time
from datetime import date, timedelta
from pathlib import Path

from investment_signals.plugins.investing.market import MarketDataError, looks_like_isin
from investment_signals.plugins.investing.price_store import (
    DiskMarket,
    PriceStore,
    refresh_store,
)
from investment_signals.settings import StoredSettings, save_stored
from investment_signals.web.paths import WebPaths, ensure_demo_files, price_store_path
from investment_signals.web.snapshot import load_dashboard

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


def _series(end: date, days: int = 40) -> list[tuple[date, float]]:
    start = end - timedelta(days=days - 1)
    return [(start + timedelta(days=offset), 10.0 + offset) for offset in range(days)]


def test_the_store_round_trips_prices_and_reports_their_date(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    end = date(2026, 12, 11)
    store.replace_bars("NOKIA.HE", _series(end))
    market = DiskMarket(store)
    bars = market.history("nokia.he")
    assert bars[-1].date == end
    assert bars[-1].close == 10.0 + 39
    assert store.latest_day() == end
    assert market.fundamentals("NOKIA.HE").trailing_pe is None


def test_a_refresh_fetches_in_parallel_and_skips_an_isin(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    seen: list[str] = []
    end = date(2026, 12, 17)

    def fetch_bars(symbol: str, start: date, stop: date) -> list[tuple[date, float]]:
        del start, stop
        seen.append(symbol)
        if symbol.startswith("EUR"):
            return _series(end, days=5)
        return _series(end)

    def fetch_info(ticker: str) -> dict[str, object] | None:
        return {"trailingPE": 12.0, "shortName": ticker, "currency": "EUR"}

    names = [f"NAME{index}.HE" for index in range(6)] + ["IE00B53SZB19"]
    result = refresh_store(
        store,
        names,
        ["USD"],
        start=end - timedelta(days=40),
        end=end,
        fetch_bars=fetch_bars,
        fetch_info=fetch_info,
    )
    assert "IE00B53SZB19" in result.skipped
    assert "IE00B53SZB19" not in seen
    assert looks_like_isin("IE00B53SZB19")
    assert set(result.saved) == {f"NAME{index}.HE" for index in range(6)}
    assert DiskMarket(store).history("NAME0.HE")[-1].date == end
    assert DiskMarket(store).fundamentals("NAME0.HE").trailing_pe == 12.0
    assert DiskMarket(store).fx("USD")[-1].eur_per_unit < 1


def test_a_failed_refresh_keeps_the_old_prices(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    end = date(2026, 12, 11)
    store.replace_bars("NOKIA.HE", _series(end))

    def fetch_bars(symbol: str, start: date, stop: date) -> list[tuple[date, float]]:
        del symbol, start, stop
        raise OSError("offline")

    result = refresh_store(
        store,
        ["NOKIA.HE"],
        [],
        start=end - timedelta(days=10),
        end=date(2026, 12, 17),
        fetch_bars=fetch_bars,
        fetch_info=lambda _ticker: None,
    )
    assert result.failed == ("NOKIA.HE",)
    assert DiskMarket(store).history("NOKIA.HE")[-1].date == end
    assert store.latest_day() == end


def test_the_fixture_dashboard_names_the_price_date(tmp_path: Path) -> None:
    page = load_dashboard(_paths(tmp_path))
    assert page.as_of in page.price_note
    assert "example series" in page.price_note


def test_the_dashboard_opens_from_saved_prices_without_the_network(
    tmp_path: Path, monkeypatch: object
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    store = PriceStore(price_store_path(paths))
    end = date(2026, 12, 11)
    for ticker in ("NOKIA.HE", "FORTUM.HE", "NDA-FI.HE", "AAPL", "MSFT", "NORD.ETF"):
        store.replace_bars(ticker, _series(end))
    store.replace_fx("USD", _series(end, days=10))
    calls: list[str] = []

    def fetch_bars(symbol: str, start: date, stop: date) -> list[tuple[date, float]]:
        del start, stop
        calls.append(symbol)
        raise OSError("offline")

    patch = monkeypatch.setattr
    patch("investment_signals.plugins.investing.price_store.yfinance_bars", fetch_bars)
    patch("investment_signals.plugins.investing.price_store.yfinance_info", lambda _ticker: None)
    started = time.perf_counter()
    page = load_dashboard(paths)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0
    assert "NOKIA.HE" in {row.ticker for row in page.rows}
    assert page.price_note == "Prices as of 2026-12-11, saved on this machine."
    # The page did not wait on the refresh. The refresh may have started.
    assert elapsed < 2.0


def test_saved_prices_for_twenty_five_names_are_read_within_two_seconds(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    end = date(2026, 12, 11)
    names = [f"T{index:02d}.HE" for index in range(25)]
    for name in names:
        store.replace_bars(name, _series(end, days=200))
    market = DiskMarket(store)
    started = time.perf_counter()
    for name in names:
        assert market.history(name)[-1].date == end
    assert time.perf_counter() - started < 2.0


def test_a_missing_saved_series_is_an_empty_price_not_a_guess(tmp_path: Path) -> None:
    market = DiskMarket(PriceStore(tmp_path / "prices.sqlite"))
    try:
        market.history("NOKIA.HE")
    except MarketDataError as exc:
        assert "no saved prices" in str(exc)
    else:
        raise AssertionError("a missing series should not invent a price")
