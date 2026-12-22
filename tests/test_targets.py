"""Target weights: known figures for the division, the saved file, and the page. No network."""

import re
import stat
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.investing import price_store
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import save_portfolio
from investment_signals.plugins.investing.price_store import PriceStore
from investment_signals.plugins.investing.profile import Profile, profile_from_info
from investment_signals.plugins.investing.targets import (
    COMPANY,
    SECTOR,
    Position,
    TargetError,
    divide,
    load_targets,
    move_target,
    read_amount,
    read_percent,
    save_targets,
)
from investment_signals.settings import StoredSettings, save_stored
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files, price_store_path, targets_path
from investment_signals.web.targets_page import TargetsPage, load_targets_page

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 22)


def D(text: str) -> Decimal:
    return Decimal(text)


def _divide(values: dict[str, str | None], targets: dict[str, str], amount: str):  # type: ignore[no-untyped-def]
    return divide(
        [Position(key, None if value is None else D(value)) for key, value in values.items()],
        {key: D(value) for key, value in targets.items()},
        D(amount),
    )


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    """The example portfolio: 22,962.20 EUR of holdings, and SAGA.EX and LUMI.EX watched."""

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


def _set(paths: WebPaths, group: str = COMPANY, **targets: str) -> None:
    changes = {key.replace("_", "."): D(value) for key, value in targets.items()}
    save_targets(targets_path(paths), group, changes)


def _row(view: TargetsPage, key: str):  # type: ignore[no-untyped-def]
    return next(row for row in view.rows if row.key == key)


def _holding(ticker: str) -> Holding:
    return Holding(
        ticker=ticker,
        name=f"Name of {ticker}",
        shares=10.0,
        currency="EUR",
        cost_basis_eur=100.0,
        account="arvo-osuustili",
    )


def _hold(paths: WebPaths, *holdings: Holding) -> None:
    save_portfolio(
        paths.portfolio_path,
        Portfolio(name="Fictional", base_currency="EUR", cash_eur=5.0, holdings=list(holdings)),
    )


# The division


def test_a_sum_that_fills_every_gap_ends_at_the_targets() -> None:
    result = _divide(
        {"A": "600", "B": "300", "C": "100"}, {"A": "50", "B": "30", "C": "20"}, "1000"
    )
    assert [(part.key, part.money) for part in result.parts] == [
        ("A", D("400")),
        ("B", D("300")),
        ("C", D("300")),
    ]
    assert [part.after for part in result.parts] == [50, 30, 20]
    assert [part.before for part in result.parts] == [60, 30, 10]
    assert result.left_over == 0


def test_a_small_sum_is_shared_by_the_size_of_the_gaps_and_nothing_is_sold() -> None:
    # Together 1,200. The targets are worth 240, 480, and 480, so the gaps are 0, 380, and 180.
    result = _divide({"A": "600", "B": "100", "C": "300"}, {"A": "20", "B": "40", "C": "40"}, "200")
    assert [part.money for part in result.parts] == [0, D("135.71"), D("64.29")]
    assert result.left_over == 0


def test_no_name_goes_over_its_target_and_the_rest_is_left_over() -> None:
    result = _divide({"A": "900", "B": "100"}, {"B": "20"}, "1000")
    assert [(part.key, part.money, part.after) for part in result.parts] == [("B", 300, 20)]
    assert result.left_over == 700


def test_the_cents_add_up_to_the_sum() -> None:
    values: dict[str, str | None] = {"A": "0", "B": "0", "C": "0"}
    result = _divide(values, {"A": "33.33", "B": "33.33", "C": "33.33"}, "100")
    assert sorted(part.money for part in result.parts) == [D("33.33")] * 3
    assert result.left_over == D("0.01")
    result = _divide(values, {"A": "40", "B": "40", "C": "40"}, "100")
    assert sorted(part.money for part in result.parts) == [D("33.33"), D("33.33"), D("33.34")]
    assert result.left_over == 0


def test_a_target_without_a_price_is_left_out_and_the_others_keep_their_proportions() -> None:
    result = _divide({"A": "0", "B": "0", "C": None}, {"A": "50", "B": "25", "C": "25"}, "300")
    assert [(part.key, part.money) for part in result.parts] == [("A", 200), ("B", 100)]
    assert result.left_out == ("C",)
    nothing = _divide({"A": "10", "C": None}, {"A": "0", "C": "100"}, "300")
    assert (nothing.parts, nothing.left_over) == ((), 300)


# What is typed


def test_typed_numbers_are_read_or_refused() -> None:
    assert read_percent(" 12,5 % ") == D("12.5")
    assert read_percent("0") == 0
    assert read_percent("  ") is None
    for text in ("-1", "100.01", "1.234", "nan", "ten"):
        with pytest.raises(TargetError):
            read_percent(text)
    assert read_amount("1 000") == 1000
    assert read_amount("99,50") == D("99.5")
    # A thousands separator would read as a decimal point.
    for text in ("", "0", "-5", "1,000", "1.000", "1,000.00", "inf", "1e30"):
        with pytest.raises(TargetError):
            read_amount(text)


# The file


def test_targets_are_saved_by_group_and_an_empty_one_is_removed(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    assert load_targets(path).companies == {}
    save_targets(path, COMPANY, {"on": D("10.25"), "PTEL.EX": D("20")})
    save_targets(path, SECTOR, {"basic_materials": D("30")})
    save_targets(path, COMPANY, {"PTEL.EX": None, "GONE.EX": None})
    saved = load_targets(path)
    assert saved.companies == {"ON": D("10.25")}
    assert saved.sectors == {"Materials": D("30")}
    assert [item.name for item in tmp_path.iterdir()] == ["targets.yaml"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(TargetError):
        save_targets(path, SECTOR, {"Unknown": D("5")})


@pytest.mark.parametrize(
    "text",
    [
        "[1, 2]",
        "companies: [A]",
        "companies: {ON: 5}",
        "companies: {A: x}",
        "sectors: {",
        "a: b: c",
    ],
)
def test_a_broken_file_is_reported_and_never_overwritten(tmp_path: Path, text: str) -> None:
    path = tmp_path / "targets.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(TargetError, match=r"targets\.yaml cannot be read"):
        save_targets(path, COMPANY, {"PTEL.EX": D("5")})
    assert path.read_text(encoding="utf-8") == text


def test_a_target_follows_a_renamed_holding(tmp_path: Path) -> None:
    path = tmp_path / "targets.yaml"
    move_target(path, "IE0000000001", "NORD.ETF")
    assert not path.exists()
    save_targets(path, COMPANY, {"IE0000000001": D("70"), "NORD.ETF": D("5")})
    move_target(path, "IE0000000001", "NORD.ETF")
    assert load_targets(path).companies == {"NORD.ETF": D("75")}


# The page


def test_the_calculator_gives_euros_units_and_the_price_date(paths: WebPaths) -> None:
    _set(paths, PTEL_EX="25", SAGA_EX="10")
    view = load_targets_page(paths, amount="1000", today=TODAY)
    assert view.plan is not None
    (row,) = view.plan.rows
    # A new holding: 1,000 / 21.40 is 46.7 shares, and 1,000 of 23,962.20 is 4.2 percent.
    assert (row.key, row.money, row.units) == ("SAGA.EX", "1,000.00 EUR", "46")
    assert (row.before, row.after, row.target) == ("0.0%", "4.2%", "10.0%")
    assert (row.price, row.source, row.day) == ("21.40 EUR", "Example prices", "2026-12-11")
    assert "PTEL.EX" in view.plan.at_target
    assert view.sum_off
    assert view.sum_line == "The saved targets add up to 35%. 65% has no target."


def test_a_currency_is_converted_and_a_fund_can_have_part_units(paths: WebPaths) -> None:
    _set(paths, ATLS_EX="100")
    view = load_targets_page(paths, amount="1000", today=TODAY)
    # 225 USD at 0.92 is 207 EUR.
    assert view.plan is not None and view.plan.rows[0].units == "4"
    save_targets(targets_path(paths), COMPANY, {"ATLS.EX": None, "POHJOINEN": D("100")})
    view = load_targets_page(paths, amount="1001", today=TODAY)
    assert view.plan is not None and view.plan.rows[0].units == "80.08"
    assert view.plan.rows[0].source == "Manual"
    view = load_targets_page(paths, amount="5", today=date(2027, 2, 1))
    assert view.plan is not None and view.plan.rows[0].units == "0.40"
    assert "more than 31 days old" in _row(view, "POHJOINEN").note


def test_a_missing_price_leaves_the_name_out_with_a_warning(paths: WebPaths) -> None:
    _hold(paths, _holding("PTEL.EX"), _holding("NONE.EX"))
    _set(paths, PTEL_EX="50", NONE_EX="25", OLD_EX="5")
    view = load_targets_page(paths, amount="100", today=TODAY)
    assert "No price for NONE.EX" in view.warnings[0]
    assert "left out of the calculation: NONE.EX, OLD.EX" in view.warnings[1]
    assert (_row(view, "NONE.EX").value, _row(view, "NONE.EX").target) == ("", "25")
    assert "Not in your holdings" in _row(view, "OLD.EX").note
    assert view.plan is not None
    assert [row.key for row in view.plan.rows] == ["PTEL.EX"]


def test_sectors_open_a_fund_and_offer_the_empty_ones(paths: WebPaths) -> None:
    _set(paths, SECTOR, Technology="30", Energy="20")
    view = load_targets_page(paths, SECTOR, "3000", today=TODAY)
    technology = _row(view, "Technology")
    # 10,400 + 2,070, a quarter of the ETF's 1,000, and 55 percent of the fund's 1,250.
    assert technology.value == "13,407.50 EUR"
    assert "NORD.ETF" in technology.note
    assert _row(view, "Real estate").value == "0.00 EUR"
    assert view.total == "22,962.20 EUR"
    assert view.plan is not None
    assert [(row.key, row.money) for row in view.plan.rows] == [("Energy", "3,000.00 EUR")]


def _live(paths: WebPaths, monkeypatch: pytest.MonkeyPatch, profile: Profile | None) -> PriceStore:
    monkeypatch.setattr("investment_signals.web.snapshot.schedule_price_refresh", lambda *_: None)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    _hold(paths, _holding("PTEL.EX"))
    store = PriceStore(price_store_path(paths))
    for ticker in ("PTEL.EX", "SAGA.EX"):
        price_store.refresh_store(
            store,
            [ticker],
            [],
            start=TODAY,
            end=TODAY,
            fetch_bars=lambda *_: [(date(2026, 12, 17), 10.0), (date(2026, 12, 18), 10.0)],
            fetch_info=lambda _: {"shortName": "Made up"},
        )
    if profile is not None:
        store.save_profile("SAGA.EX", profile)
    return store


@pytest.mark.parametrize(
    ("currency", "note", "price"),
    [
        ("", "currency of the price is not known", ""),
        ("GBP", "not certain", ""),
        ("CHF", "No euro rate for CHF", "10.00 CHF"),
    ],
)
def test_units_are_left_blank_when_the_currency_is_not_certain(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch, currency: str, note: str, price: str
) -> None:
    _live(paths, monkeypatch, profile_from_info({"currency": currency}))
    _set(paths, SAGA_EX="50")
    view = load_targets_page(paths, amount="100", today=TODAY)
    row = _row(view, "SAGA.EX")
    assert note in row.note
    assert view.plan is not None
    assert (view.plan.rows[0].units, view.plan.rows[0].price) == ("", price)
    assert view.plan.rows[0].money == "100.00 EUR"


def test_the_refresh_asks_for_the_rate_of_a_watched_name(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    _live(paths, monkeypatch, Profile(currency="CHF"))
    asked: list[list[str]] = []
    monkeypatch.setattr(
        "investment_signals.web.snapshot.schedule_price_refresh",
        lambda _store, _names, codes: asked.append(list(codes)),
    )
    load_targets_page(paths, today=TODAY)
    assert "CHF" in asked[0]


# The form


def _token(client: TestClient) -> str:
    found = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/targets").text)
    assert found is not None
    return found.group(1)


def test_the_form_saves_and_the_calculator_stores_nothing(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    assert "Save at least one target" in client.get("/targets").text
    form = {"csrf": _token(client), "by": "company", "amount": "500"}
    form |= {"key": ["PTEL.EX", "SAGA.EX"], "target": ["", "12,5"]}  # type: ignore[dict-item]
    answer = client.post("/targets", data=form, follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == "/targets?by=company&done=saved&amount=500"
    before = targets_path(paths).read_bytes()
    page = client.get(answer.headers["location"]).text
    assert "The targets were saved." in page
    assert "500.00 EUR goes to 1 name below target." in page
    assert "not investment advice and not an order" in page
    assert targets_path(paths).read_bytes() == before
    refused = client.get("/targets?amount=1,000")
    assert refused.status_code == 400
    assert "without a thousands separator" in refused.text


def test_a_refused_form_saves_nothing_and_keeps_what_was_typed(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    form = {"csrf": _token(client), "by": "company"}
    form |= {"key": ["PTEL.EX", "SAGA.EX"], "target": ["20", "120"]}  # type: ignore[dict-item]
    answer = client.post("/targets", data=form)
    assert answer.status_code == 400
    assert "Nothing was saved. SAGA.EX" in answer.text
    assert 'value="120"' in answer.text
    assert not targets_path(paths).exists()
    client.post("/targets", data={**form, "csrf": "wrong", "target": ["20", "10"]})
    assert not targets_path(paths).exists()


def test_a_broken_file_shows_the_error_and_no_form(paths: WebPaths) -> None:
    targets_path(paths).write_text("companies: [", encoding="utf-8")
    page = TestClient(create_app(paths)).get("/targets").text
    assert "targets.yaml cannot be read" in page
    assert "Save targets" not in page


@pytest.mark.parametrize("broken", [False, True])
def test_linking_a_holding_moves_its_target(paths: WebPaths, broken: bool) -> None:
    _hold(paths, _holding("IE0000000001"))
    paths.transactions_path.write_text("", encoding="utf-8")
    _set(paths, IE0000000001="40")
    if broken:
        targets_path(paths).write_text("companies: [", encoding="utf-8")
    client = TestClient(create_app(paths))
    form = {"key": "IE0000000001", "ticker": "NEWA.EX", "currency": "EUR"}
    found = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/prices").text)
    assert found is not None
    answer = client.post(
        "/prices/link", data={**form, "csrf": found.group(1)}, follow_redirects=False
    )
    assert answer.status_code == 303
    if not broken:
        assert load_targets(targets_path(paths)).companies == {"NEWA.EX": D("40")}
