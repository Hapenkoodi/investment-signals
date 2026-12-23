"""The export for the dbt models. CI builds the models themselves in a step of its own."""

import csv
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.price_store import PriceStore
from investment_signals.web import analytics, periods
from investment_signals.web.analytics import AnalyticsError, build, export_raw
from investment_signals.web.format import money, percent
from investment_signals.web.paths import (
    WebPaths,
    default_paths,
    ensure_demo_files,
    price_store_path,
)
from investment_signals.web.snapshot import load_dashboard, saved_market

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "analytics"


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    made = default_paths(tmp_path)
    ensure_demo_files(made)
    return made


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_every_source_of_the_models_is_exported(paths: WebPaths, tmp_path: Path) -> None:
    out = tmp_path / "raw"
    export_raw(paths, out)
    text = (MODELS / "models" / "staging" / "_sources.yml").read_text(encoding="utf-8")
    wanted = {table["name"] for table in yaml.safe_load(text)["sources"][0]["tables"]}
    assert {path.stem for path in out.iterdir()} == wanted
    assert all(_rows(path) for path in out.iterdir())


def test_the_files_are_private(paths: WebPaths, tmp_path: Path) -> None:
    out = tmp_path / "raw"
    export_raw(paths, out)
    assert out.stat().st_mode & 0o777 == 0o700
    assert {path.stat().st_mode & 0o777 for path in out.iterdir()} == {0o600}


def test_the_compared_figures_are_the_ones_on_the_page(paths: WebPaths, tmp_path: Path) -> None:
    export_raw(paths, tmp_path / "raw")
    found = {
        (row["figure"], row["item"]): float(row["value"])
        for row in _rows(tmp_path / "raw" / "app_figures.csv")
    }
    shown = load_dashboard(paths)
    assert money(found["total_value", ""]) == shown.total
    assert money(found["unrealised_gain", ""], signed=True) == shown.unrealized
    assert percent(found["change", periods.DEFAULT], signed=True) == shown.window_return
    assert {item for figure, item in found if figure == "total_return"} == {
        item.code for item in periods.PERIODS
    }


def test_the_periods_of_the_models_are_the_ones_of_the_app() -> None:
    seed = {row["period"]: row["days"] for row in _rows(MODELS / "seeds" / "periods.csv")}
    today = date(2026, 6, 30)
    assert set(seed) == {item.code for item in periods.PERIODS}
    for item in periods.PERIODS:
        if seed[item.code]:
            assert periods.start_of(item, today) == today - timedelta(days=int(seed[item.code]))
        else:
            assert item.code == "ytd"


def test_an_unreadable_trade_file_stops_the_export(paths: WebPaths, tmp_path: Path) -> None:
    paths.transactions_path.write_text("not,a,trade\n1,2,3\n", encoding="utf-8")
    with pytest.raises(AnalyticsError, match="cannot be read"):
        export_raw(paths, tmp_path / "raw")
    assert not (tmp_path / "raw").exists()


def test_without_the_project_nothing_is_written(
    paths: WebPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics, "PROJECT", tmp_path / "nowhere")
    with pytest.raises(AnalyticsError, match="checkout"):
        build(paths, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_refresh_does_not_change_a_series_that_was_read(paths: WebPaths) -> None:
    paths.settings_path.write_text("market: yfinance\n", encoding="utf-8")
    store = PriceStore(price_store_path(paths))
    day = date(2026, 6, 30)
    store.replace_bars("DEMO", [(day, 10.0)])
    market = saved_market(paths)
    assert market.history("DEMO")[0].close == 10.0
    store.replace_bars("DEMO", [(day, 20.0)])
    assert market.history("DEMO")[0].close == 10.0
    assert saved_market(paths).history("DEMO")[0].close == 20.0
    with pytest.raises(MarketDataError):
        market.fx("USD")


def test_dbt_sends_no_usage_statistics() -> None:
    project = yaml.safe_load((MODELS / "dbt_project.yml").read_text(encoding="utf-8"))
    assert project["flags"]["send_anonymous_usage_stats"] is False
    source = (ROOT / "src/investment_signals/web/analytics.py").read_text(encoding="utf-8")
    assert re.search(r'"DBT_SEND_ANONYMOUS_USAGE_STATS": "false"', source)
