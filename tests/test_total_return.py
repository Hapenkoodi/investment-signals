"""Total return with dividends, and the index next to it. Every number is made up."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from fi_tax.models import Transaction
from investment_signals.plugins.investing.benchmarks import BENCHMARKS, benchmark
from investment_signals.plugins.investing.market import (
    DownloadedHistory,
    MarketDataError,
    history_from_frame,
)
from investment_signals.plugins.investing.models import Bar, FxBar, Holding, Portfolio
from investment_signals.plugins.investing.price_store import DiskMarket, PriceStore, refresh_store
from investment_signals.plugins.investing.total_return import (
    PriceHistory,
    TotalReturn,
    UnitPath,
    euro_path,
    total_return,
    unit_paths,
)
from investment_signals.settings import StoredSettings, effective_settings, save_stored
from investment_signals.web import snapshot
from investment_signals.web.paths import WebPaths, ensure_demo_files, price_store_path
from investment_signals.web.performance import load_performance

ROOT = Path(__file__).resolve().parents[1]
D0 = date(2026, 3, 2)


def _day(offset: int) -> date:
    return D0 + timedelta(days=offset)


def _history(*closes: float, **extra: tuple[tuple[date, float], ...]) -> PriceHistory:
    return PriceHistory(
        tuple(Bar(_day(index), close) for index, close in enumerate(closes)), **extra
    )


def _trade(action: str, day: date, quantity: str = "0", **extra: object) -> Transaction:
    values: dict[str, object] = {
        "trade_date": day,
        "account": "arvo-osuustili",
        "ticker": "AAA.EX",
        "action": action,
        "quantity": Decimal(quantity),
        "currency": "EUR",
        "fx_rate_to_eur": Decimal("1"),
    }
    if action in {"buy", "sell"}:
        values["unit_price"] = Decimal("110")
    return Transaction.model_validate(values | extra)


def _run(
    path: UnitPath, history: PriceHistory, trades: tuple[Transaction, ...] = ()
) -> TotalReturn:
    return total_return([path], {path.ticker: history}, {}, D0, trades=trades)


def _portfolio(shares: float) -> Portfolio:
    holding = Holding(
        ticker="AAA.EX",
        name="Aaa",
        shares=shares,
        currency="EUR",
        cost_basis_eur=1000,
        account="arvo-osuustili",
    )
    return Portfolio(name="Test", base_currency="EUR", cash_eur=0, holdings=[holding])


def test_a_known_deposit_and_a_known_dividend() -> None:
    # Day 1: 10 units go from 100 to 110, and then 10 more are bought.
    # Day 2: 20 units go from 110 to 99 and pay 5 each. 1.10 x 104/110 = 1.04.
    trades = [_trade("buy", _day(1), "10")]
    paths = unit_paths(_portfolio(20), trades)
    history = _history(100, 110, 99, dividends=((_day(2), 5.0),))
    result = total_return(paths, {"AAA.EX": history}, {}, D0, trades=trades)
    assert result.total == pytest.approx(0.04)
    assert result.price_return == pytest.approx(1.10 * 0.90 - 1)
    assert [day for day, _ in result.points] == [_day(0), _day(1), _day(2)]
    assert result.complete


def test_the_size_of_a_deposit_does_not_change_the_return_of_one_holding() -> None:
    history = _history(100, 110, 99)
    small = _run(UnitPath("AAA.EX", "Aaa", "EUR", 11, ((_day(1), 1.0),)), history)
    large = _run(UnitPath("AAA.EX", "Aaa", "EUR", 1010, ((_day(1), 1000.0),)), history)
    assert small.total == pytest.approx(large.total)


def test_only_units_held_the_evening_before_earn_the_dividend() -> None:
    history = _history(100, 100, 100, dividends=((_day(1), 5.0),))
    bought_that_day = UnitPath("AAA.EX", "Aaa", "EUR", 10, ((_day(1), 10.0),))
    assert _run(bought_that_day, history).total == pytest.approx(0)
    assert _run(UnitPath("AAA.EX", "Aaa", "EUR", 10), history).total == pytest.approx(0.05)


def test_a_holding_that_was_sold_counts_for_the_days_it_was_held() -> None:
    sold = UnitPath("BBB.EX", "Bbb", "EUR", 0, ((_day(1), -10.0),))
    kept = UnitPath("AAA.EX", "Aaa", "EUR", 10)
    result = total_return(
        [kept, sold],
        {"AAA.EX": _history(100, 100, 100), "BBB.EX": _history(100, 120, 60)},
        {},
        D0,
    )
    assert result.total == pytest.approx(0.10)


def test_currency_moves_the_price_and_the_dividend() -> None:
    rates = {"USD": [FxBar(_day(0), 0.80), FxBar(_day(1), 1.00)]}
    history = _history(100, 100, dividends=((_day(1), 10.0),))
    result = total_return([UnitPath("AAA.EX", "Aaa", "USD", 1)], {"AAA.EX": history}, rates, D0)
    assert result.total == pytest.approx(110 / 80 - 1)
    without = total_return([UnitPath("AAA.EX", "Aaa", "USD", 1)], {"AAA.EX": history}, {}, D0)
    assert without.total is None
    assert without.left_out == ("Aaa",)


def test_units_bought_before_a_split_are_counted_in_new_units() -> None:
    path = UnitPath("AAA.EX", "Aaa", "EUR", 40, ((_day(1), 10.0),))
    splits = ((_day(2), 2.0),)
    assert path.on(_day(0), splits) == 20
    assert path.on(_day(1), splits) == 40
    assert path.on(_day(0)) == 30


def test_gaps_are_named_and_not_filled() -> None:
    late = PriceHistory((Bar(_day(1), 50.0), Bar(_day(2), 100.0)))
    paths = [
        UnitPath("AAA.EX", "Aaa", "EUR", 1),
        UnitPath("LATE.EX", "Late", "EUR", 2),
        UnitPath("GONE.EX", "Gone", "EUR", 1),
        UnitPath("OLD.EX", "Old", "EUR", 0, ((_day(-300), 5.0), (_day(-200), -5.0))),
        UnitPath("ODD.EX", "Odd", "EUR", 0, ((_day(1), 5.0),)),
    ]
    histories = {"AAA.EX": _history(100, 100, 100), "LATE.EX": late, "ODD.EX": _history(1, 1, 1)}
    result = total_return(paths, histories, {}, D0)
    # Late joins with its own first price, so only its second day counts.
    assert result.total == pytest.approx(0.5)
    assert result.joined_late == ("Late",)
    assert result.left_out == ("Gone",)  # Old was sold long before the period.
    assert result.too_few_units == ("Odd",)
    assert not result.complete


def test_a_series_that_stops_is_named() -> None:
    long = PriceHistory(tuple(Bar(_day(index), 100.0) for index in range(20)))
    paths = [UnitPath("AAA.EX", "Aaa", "EUR", 1), UnitPath("END.EX", "End", "EUR", 1)]
    result = total_return(paths, {"AAA.EX": long, "END.EX": _history(10, 10)}, {}, D0)
    assert result.stopped == ("End",)


def test_a_dividend_received_but_missing_from_the_prices_is_named() -> None:
    closes = tuple(Bar(_day(index), 100.0) for index in range(-200, 30))
    paid = _trade("dividend", _day(20), gross_amount=Decimal("50"))
    path = UnitPath("AAA.EX", "Aaa", "EUR", 10)
    missing = _run(path, PriceHistory(closes), (paid,))
    assert missing.missing_dividends == ("Aaa",)
    assert missing.total == pytest.approx(0)
    # The share goes ex-dividend some days before the money arrives.
    found = _run(path, PriceHistory(closes, ((_day(12), 5.0),)), (paid,))
    assert found.complete
    assert found.total == pytest.approx(0.05)


def test_an_index_is_scaled_to_the_same_start() -> None:
    closes = [Bar(_day(-1), 200.0), Bar(_day(2), 220.0)]
    days = [_day(0), _day(1), _day(2)]
    assert euro_path(closes, None, days) == [
        (_day(0), 100.0),
        (_day(1), 100.0),
        (_day(2), pytest.approx(110.0)),
    ]
    rates = [FxBar(_day(-1), 1.0), FxBar(_day(2), 0.5)]
    assert euro_path(closes, rates, days)[-1][1] == pytest.approx(55.0)
    assert euro_path(closes[1:], None, days) == []


def _frame() -> pd.DataFrame:
    columns = ["Adj Close", "Close", "Dividends", "Stock Splits"]
    frame = pd.DataFrame(
        [[95.0, 100.0, 0.0, 0.0], [100.0, 100.0, 5.0, 0.0], [None, None, 0.0, 2.0]],
        index=pd.to_datetime([_day(0), _day(1), _day(2)]),
        columns=pd.MultiIndex.from_product([columns, ["AAA.EX"]]),
    )
    return frame


def test_a_download_is_split_into_closes_dividends_and_splits() -> None:
    found = history_from_frame(_frame())
    assert found.adjusted == [(_day(0), 95.0), (_day(1), 100.0)]
    assert [bar.close for bar in found.history.closes] == [100.0, 100.0]
    assert found.history.dividends == ((_day(1), 5.0),)
    assert found.history.splits == ((_day(2), 2.0),)
    with pytest.raises(MarketDataError, match="dividend"):
        history_from_frame(_frame().drop(columns="Dividends", level=0))


def test_the_store_keeps_both_closes_and_a_failed_refresh_keeps_the_old(tmp_path: Path) -> None:
    store = PriceStore(tmp_path / "prices.sqlite")
    market = DiskMarket(store)

    def refresh(fetch: object) -> None:
        refresh_store(
            store,
            ["AAA.EX"],
            [],
            start=D0,
            end=_day(3),
            fetch_bars=lambda *_args: [],
            fetch_info=lambda _ticker: None,
            fetch_history=fetch,  # type: ignore[arg-type]
        )

    def offline(*_args: object) -> DownloadedHistory:
        raise OSError("offline")

    refresh(lambda *_args: history_from_frame(_frame()))
    for _round in range(2):
        assert [bar.close for bar in market.history("AAA.EX")] == [95.0, 100.0]
        assert market.total_history("aaa.ex").closes[0].close == 100.0
        assert market.total_history("AAA.EX").dividends == ((_day(1), 5.0),)
        refresh(offline)
    # Closes saved without their dividends are not passed off as complete.
    store.replace_bars("AAA.EX", [(D0, 95.0)])
    with pytest.raises(MarketDataError, match="no saved dividends"):
        market.total_history("AAA.EX")


def _paths(tmp_path: Path) -> WebPaths:
    examples = ROOT / "examples"
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=examples / "market",
        news_dir=examples / "news",
        reports_dir=examples / "reports",
        example_portfolio=examples / "portfolio.yaml",
        example_transactions=examples / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=examples / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return paths


def test_the_example_panel_compares_with_the_made_up_index(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    view = load_performance(paths, "1y")
    assert view.problem == ""
    assert view.index_name == "Example index"
    assert "index-line" in str(view.chart)
    assert view.dividends.startswith("+")
    # The example fund has a manual price only, so it has no history to count.
    assert view.incomplete
    assert view.gaps == ("No price history, so left out: Pohjoinen Kasvurahasto.",)
    save_stored(paths.settings_path, StoredSettings(benchmark="none"))
    alone = load_performance(paths, "1y")
    assert alone.index_name == ""
    assert "index-line" not in str(alone.chart)
    assert alone.total == view.total


def test_saved_prices_without_dividends_wait_for_the_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance", benchmark="sp500"))
    asked: list[tuple[list[str], list[str]]] = []
    monkeypatch.setattr(
        snapshot,
        "schedule_price_refresh",
        lambda _store, names, codes: asked.append((names, codes)),
    )
    store = PriceStore(price_store_path(paths))
    store.replace_bars("PTEL.EX", [(_day(0), 5.0), (_day(1), 5.5)])
    assert "have not been saved yet" in load_performance(paths).problem
    names, codes = asked[-1]
    assert "^SP500TR" in names
    assert "USD" in codes
    assert len(codes) == len(set(codes))

    history = PriceHistory((Bar(_day(0), 5.0), Bar(_day(1), 5.5)))
    store.replace_history("PTEL.EX", DownloadedHistory([(_day(0), 5.0), (_day(1), 5.5)], history))
    view = load_performance(paths)
    assert view.total == "+10.0%"
    assert view.index_name == ""
    assert "S&P 500 prices have not been saved yet" in view.index_note


def test_the_benchmark_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVESTMENT_BENCHMARK", raising=False)
    assert effective_settings(StoredSettings()).benchmark == "msci_world"
    monkeypatch.setenv("INVESTMENT_BENCHMARK", "omxh25")
    resolved = effective_settings(StoredSettings())
    assert resolved.benchmark == "omxh25"
    assert resolved.overrides["benchmark"] == "INVESTMENT_BENCHMARK"
    assert benchmark("none") is None
    for item in BENCHMARKS:
        assert StoredSettings(benchmark=item.code).benchmark == item.code  # type: ignore[arg-type]
