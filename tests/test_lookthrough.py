"""Fund look-through: country and sector exposure, and the sector alert."""

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from investment_signals.plugins.investing.lookthrough import (
    Allocation,
    parse_weight_text,
    parse_weights,
    portfolio_exposure,
    resolve_allocation,
)
from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.models import Bar, Holding, HoldingSnapshot, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.risk import compute_risk
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.snapshot import load_dashboard

ROOT = Path(__file__).resolve().parents[1]


class _Market:
    def __init__(
        self,
        allocations: dict[str, Allocation] | None = None,
        countries: dict[str, str] | None = None,
    ) -> None:
        self._allocations = allocations or {}
        self._countries = countries or {}

    def allocation(self, ticker: str) -> Allocation | None:
        return self._allocations.get(ticker)

    def country(self, ticker: str) -> str:
        return self._countries.get(ticker, "")


def _snapshot(ticker: str, value: float, sector: str) -> HoldingSnapshot:
    return HoldingSnapshot(
        ticker=ticker,
        name=ticker,
        shares=1,
        currency="EUR",
        price=value,
        fx_to_eur=1,
        market_value_eur=value,
        cost_basis_eur=value,
        unrealized_pnl_eur=0,
        unrealized_return=0,
        weight=0,
        sector=sector,
    )


def _holding(ticker: str, instrument: str, **overrides: object) -> Holding:
    values: dict[str, object] = {
        "ticker": ticker,
        "name": ticker,
        "shares": 1,
        "currency": "EUR",
        "cost_basis_eur": 1,
        "account": "arvo-osuustili",
        "instrument": instrument,
    }
    values.update(overrides)
    return Holding(**values)  # type: ignore[arg-type]


def test_a_known_split_is_applied_and_a_missing_split_stays_grouped() -> None:
    etf = _holding("NORD.ETF", "etf")
    fund = _holding("POHJOINEN", "fund")
    stock = _holding("NOKIA.HE", "stock")
    market = _Market(
        {
            "NORD.ETF": Allocation(
                (("Technology", 0.25), ("Industrials", 0.75)),
                (("Finland", 1.0),),
                "Price source",
                date(2026, 12, 11),
            )
        },
        {"NOKIA.HE": "Finland"},
    )
    exposure = portfolio_exposure(
        [
            _snapshot("NORD.ETF", 400, "ETF"),
            _snapshot("POHJOINEN", 400, "Fund"),
            _snapshot("NOKIA.HE", 200, "Technology"),
        ],
        [etf, fund, stock],
        {"NORD.ETF": "ETF", "POHJOINEN": "Fund", "NOKIA.HE": "Technology"},
        market,
    )
    sectors = dict(exposure.sectors)
    assert sectors["Technology"] == 0.3
    assert sectors["Industrials"] == 0.3
    assert sectors["Fund"] == 0.4
    assert "ETF" not in sectors
    assert exposure.looked_through == ("NORD.ETF",)
    assert exposure.grouped == ("POHJOINEN",)
    countries = dict(exposure.countries)
    assert countries["Finland"] == 0.6
    assert countries["Unknown"] == 0.4


def test_the_source_split_wins_and_a_manual_split_fills_a_gap() -> None:
    holding = _holding(
        "NORD.ETF",
        "etf",
        sector_weights=(("Healthcare", 1.0),),
        country_weights=(("Sweden", 1.0),),
        allocation_date=date(2026, 12, 1),
    )
    market = _Market(
        {
            "NORD.ETF": Allocation(
                (("Technology", 1.0),),
                (),
                "Price source",
                date(2026, 12, 11),
            )
        }
    )
    found = resolve_allocation(holding, market)
    assert found is not None
    assert found.sectors == (("Technology", 1.0),)
    assert found.countries == (("Sweden", 1.0),)
    assert "manual" in found.source


def test_weights_that_do_not_add_up_are_rejected() -> None:
    assert parse_weights({"Technology": 0.4, "Industrials": 0.6}) is not None
    assert parse_weights({"Technology": 0.2}) is None
    assert parse_weight_text("Technology: 40, Industrials: 60") is not None
    assert parse_weight_text("Technology: 40") is None


def test_the_sector_alert_uses_the_looked_through_split() -> None:
    portfolio = Portfolio(
        name="Look",
        base_currency="EUR",
        cash_eur=0,
        holdings=[_holding("WIDE.ETF", "etf")],
    )
    prices = {"WIDE.ETF": [Bar(date(2026, 12, 10), 10), Bar(date(2026, 12, 11), 10)]}
    plain = compute_risk(portfolio, prices, {}, {"WIDE.ETF": "ETF"})
    assert plain.sector_weights[0] == ("ETF", 1.0)
    assert any(alert.code == "sector_weight" for alert in plain.alerts)
    looked = compute_risk(
        portfolio,
        prices,
        {},
        {"WIDE.ETF": "ETF"},
        sector_weights=[("Technology", 0.4), ("Industrials", 0.6)],
    )
    assert looked.sector_weights[0][0] == "Industrials"
    sector_alert = next(alert for alert in looked.alerts if alert.code == "sector_weight")
    assert sector_alert.message.startswith("Industrials")


def test_the_example_dashboard_looks_through_both_funds(tmp_path: Path) -> None:
    market = FixtureMarket(ROOT / "examples" / "market")
    etf = market.allocation("NORD.ETF")
    assert etf is not None
    assert etf.sectors[0][0] == "Industrials"
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    fund = next(item for item in portfolio.holdings if item.ticker == "POHJOINEN")
    assert fund.sector_weights[0] == ("Technology", 0.55)
    paths = _paths(tmp_path)
    figures = load_dashboard(paths)
    by_ticker = {row.ticker: row for row in figures.exposure_rows}
    assert "Industrials" in by_ticker["NORD.ETF"].sectors
    assert by_ticker["NORD.ETF"].source == "Demo data (fictional)"
    assert by_ticker["POHJOINEN"].source == "Manual"
    page = TestClient(create_app(paths)).get("/")
    assert "Countries" in page.text
    assert "Fund allocations" in page.text
    sectors = page.text.split("<h2>Sectors</h2>", 1)[1].split("<h2>Countries</h2>", 1)[0]
    assert ">ETF<" not in sectors
    assert ">Fund<" not in sectors


def test_the_holding_form_saves_a_manual_split(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client = TestClient(create_app(paths))
    token = client.get("/").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    saved = client.post(
        "/holdings/POHJOINEN",
        data={
            "csrf": token,
            "ticker": "POHJOINEN",
            "name": "Pohjoinen Kasvurahasto",
            "shares": "100",
            "currency": "EUR",
            "cost_basis_eur": "1100",
            "account": "arvo-osuustili",
            "instrument": "fund",
            "isin": "FI0000000001",
            "price_eur": "12.50",
            "price_date": "2026-12-11",
            "ongoing_charge_pct": "1.20",
            "ongoing_charge_date": "2026-12-11",
            "sector_weights": "Technology: 70, Healthcare: 30",
            "country_weights": "Finland: 100",
            "allocation_date": "2026-12-12",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    fund = next(
        item for item in load_portfolio(paths.portfolio_path).holdings if item.ticker == "POHJOINEN"
    )
    assert fund.sector_weights[0] == ("Technology", 0.7)
    assert fund.allocation_date == date(2026, 12, 12)


def test_a_split_that_does_not_add_up_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "portfolio.yaml"
    path.write_text(
        "name: Bad\nbase_currency: EUR\ncash_eur: 0\nholdings:\n"
        "  - ticker: BAD\n    name: Bad\n    shares: 1\n    currency: EUR\n"
        "    cost_basis_eur: 1\n    account: arvo-osuustili\n    instrument: fund\n"
        "    sector_weights:\n      Technology: 0.2\n    allocation_date: 2026-12-11\n",
        encoding="utf-8",
    )
    try:
        load_portfolio(path)
    except PortfolioError as exc:
        assert "sector_weights" in str(exc)
    else:
        raise AssertionError("a split that does not add up was accepted")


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
