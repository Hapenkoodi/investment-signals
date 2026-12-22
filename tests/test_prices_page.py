"""The Prices page: link an ISIN to a ticker, and save manual fund prices. No network."""

import re
import stat
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fi_tax import load_transactions
from investment_signals.plugins.investing import price_store
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio
from investment_signals.plugins.investing.positions import positions
from investment_signals.settings import StoredSettings, save_stored
from investment_signals.web.app import create_app
from investment_signals.web.ledger import FormError
from investment_signals.web.paths import WebPaths
from investment_signals.web.prices_page import load_prices_page
from investment_signals.web.pricing import (
    CombineError,
    PriceEntry,
    link_ticker,
    save_manual_prices,
)

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 22)
ETF = "IE0000000001"
FUND = "FI0000000001"
STRAY = "IE0000000002"
HEADER = (
    "trade_date,account,ticker,action,quantity,unit_price,gross_amount,currency,fee,"
    "fx_rate_to_eur,withholding_tax,account_value_eur,net_deposits_eur,notes,listed,instrument"
)


def _row(day: str, ticker: str, action: str, quantity: str, price: str, kind: str = "etf") -> str:
    return f"{day},arvo-osuustili,{ticker},{action},{quantity},{price},,EUR,1,1,0,,,,true,{kind}"


def _holding(ticker: str, **changes: Any) -> Holding:
    fields: dict[str, Any] = {
        "ticker": ticker,
        "name": f"Name of {ticker}",
        "shares": 10.0,
        "currency": "EUR",
        "cost_basis_eur": 100.0,
        "account": "arvo-osuustili",
    }
    return Holding(**{**fields, **changes})


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    """A priced share, an ETF and a fund known by ISIN, and an ISIN only in the trades."""

    save_portfolio(
        tmp_path / "portfolio.yaml",
        Portfolio(
            name="Fictional",
            base_currency="EUR",
            cash_eur=5.0,
            holdings=[
                _holding("PTEL.EX"),
                _holding(ETF, instrument="etf"),
                _holding(
                    "POHJOINEN",
                    instrument="fund",
                    isin=FUND,
                    price_eur=12.5,
                    price_date=date(2026, 12, 11),
                ),
            ],
        ),
    )
    (tmp_path / "transactions.csv").write_text(
        "\n".join(
            [
                HEADER,
                _row("2025-01-10", ETF, "buy", "10", "10"),
                _row("2025-01-10", STRAY, "buy", "4", "20"),
                _row("2025-02-10", "PTEL.EX", "buy", "10", "10", "stock"),
                _row("2025-03-10", STRAY, "sell", "1", "25"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return WebPaths(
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


def _files(paths: WebPaths) -> tuple[bytes, bytes]:
    return paths.portfolio_path.read_bytes(), paths.transactions_path.read_bytes()


def _held(paths: WebPaths, ticker: str) -> Holding:
    return next(
        item for item in load_portfolio(paths.portfolio_path).holdings if item.ticker == ticker
    )


def _link(paths: WebPaths, key: str, ticker: str, **more: Any) -> str:
    currency = more.pop("currency", "EUR")
    return link_ticker(paths.portfolio_path, paths.transactions_path, key, ticker, currency, **more)


def _save(paths: WebPaths, *rows: tuple[str, str, str]) -> int:
    return save_manual_prices(
        paths.portfolio_path,
        paths.transactions_path,
        [PriceEntry(*row) for row in rows],
        today=TODAY,
    )


def test_holdings_are_sorted_by_where_the_price_comes_from(paths: WebPaths) -> None:
    view = load_prices_page(paths, today=TODAY)
    assert [row.key for row in view.needed] == [ETF, STRAY]
    assert [row.key for row in view.manual] == ["POHJOINEN"]
    assert [row.key for row in view.exchange] == ["PTEL.EX"]
    stray = view.needed[1]
    assert (stray.units, stray.in_file) == ("3", False)
    assert "In your trades" in stray.note


def test_the_list_follows_holdings_from_transactions(paths: WebPaths) -> None:
    save_stored(paths.settings_path, StoredSettings(holdings_from_transactions=True))
    view = load_prices_page(paths, today=TODAY)
    assert [row.key for row in view.needed] == [ETF, STRAY]
    assert "In your trades" not in view.needed[1].note
    assert not view.needed[1].in_file


def test_an_old_manual_price_needs_attention(paths: WebPaths) -> None:
    view = load_prices_page(paths, today=date(2027, 1, 12))
    assert "POHJOINEN" in [row.key for row in view.needed]
    assert view.manual == ()


def test_a_price_in_another_currency_is_pointed_out(paths: WebPaths) -> None:
    _link(paths, ETF, "ATLS.EX", currency="EUR")
    row = next(item for item in load_prices_page(paths).exchange if item.key == "ATLS.EX")
    assert "quotes this in USD" in row.note


def test_linking_moves_the_holding_and_its_trades(paths: WebPaths) -> None:
    before = positions(load_transactions(paths.transactions_path))[ETF]
    assert _link(paths, ETF, " nord.etf ") == "NORD.ETF"
    linked = _held(paths, "NORD.ETF")
    assert (linked.isin, linked.name, linked.instrument) == (ETF, f"Name of {ETF}", "etf")
    after = positions(load_transactions(paths.transactions_path))
    assert ETF not in after
    assert (after["NORD.ETF"].shares, after["NORD.ETF"].cost_eur) == (
        before.shares,
        before.cost_eur,
    )
    text = paths.transactions_path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == HEADER
    assert text.replace("NORD.ETF", ETF).splitlines()[1] == _row(
        "2025-01-10", ETF, "buy", "10", "10"
    )
    assert "NORD.ETF" in [row.key for row in load_prices_page(paths, today=TODAY).exchange]


def test_linking_an_isin_from_the_trades_adds_the_holding(paths: WebPaths) -> None:
    _link(paths, STRAY, "NORD.ETF", name="Nordic  Equity ETF")
    made = _held(paths, "NORD.ETF")
    assert (made.name, made.shares, made.isin) == ("Nordic Equity ETF", 3.0, STRAY)
    # Four bought at 20 plus a fee of 1, a quarter of them sold.
    assert made.cost_basis_eur == 60.75
    assert made.account == "arvo-osuustili"


def test_a_holding_that_names_the_isin_takes_its_trades_without_asking(paths: WebPaths) -> None:
    portfolio = load_portfolio(paths.portfolio_path)
    portfolio.holdings[0].isin = STRAY
    save_portfolio(paths.portfolio_path, portfolio)
    row = next(item for item in load_prices_page(paths, today=TODAY).needed if item.key == STRAY)
    assert row.ticker_text == "PTEL.EX"
    with pytest.raises(FormError, match="already has the ISIN"):
        _link(paths, STRAY, "NORD.ETF")
    _link(paths, STRAY, "PTEL.EX")
    found = positions(load_transactions(paths.transactions_path))
    assert STRAY not in found
    assert found["PTEL.EX"].shares == Decimal("13")


def test_combining_two_positions_is_asked_first(paths: WebPaths) -> None:
    before = _files(paths)
    with pytest.raises(CombineError, match="same security"):
        _link(paths, STRAY, "PTEL.EX")
    assert _files(paths) == before
    _link(paths, STRAY, "PTEL.EX", combine=True)
    assert _held(paths, "PTEL.EX").isin == STRAY
    assert STRAY not in positions(load_transactions(paths.transactions_path))


@pytest.mark.parametrize(
    ("key", "ticker", "message"),
    [
        (ETF, STRAY, "That is an ISIN"),
        (ETF, "", "letters, numbers"),
        (ETF, "NORD ETF", "letters, numbers"),
        (ETF, "A" * 17, "at most 16"),
        (ETF, "PTEL.EX", "already another holding"),
        ("POHJOINEN", "POHJOINEN", "already the ticker"),
        ("IE0000000009", "NORD.ETF", "not in your holdings"),
    ],
)
def test_a_refused_link_changes_nothing(
    paths: WebPaths, key: str, ticker: str, message: str
) -> None:
    before = _files(paths)
    with pytest.raises(FormError, match=message):
        _link(paths, key, ticker, combine=True)
    assert _files(paths) == before
    assert sorted(item.name for item in paths.portfolio_path.parent.iterdir()) == [
        "portfolio.yaml",
        "transactions.csv",
    ]


def test_a_different_isin_on_the_target_is_refused(paths: WebPaths) -> None:
    with pytest.raises(FormError, match="has another ISIN"):
        _link(paths, STRAY, "POHJOINEN", combine=True)


def test_unreadable_trades_stop_the_link(paths: WebPaths) -> None:
    paths.transactions_path.write_text(HEADER + "\nnot-a-date,x\n", encoding="utf-8")
    before = _files(paths)
    with pytest.raises(FormError, match="nothing was saved"):
        _link(paths, ETF, "NORD.ETF")
    assert _files(paths) == before


def test_a_price_from_the_csv_follows_the_holding(paths: WebPaths) -> None:
    (paths.portfolio_path.parent / "manual_prices.csv").write_text(
        f"ticker,price_eur,price_date\n{ETF},48.5,2026-12-18\n", encoding="utf-8"
    )
    _link(paths, ETF, "UNKNOWN.EX")
    linked = _held(paths, "UNKNOWN.EX")
    assert (linked.price_eur, linked.price_date) == (48.5, date(2026, 12, 18))


def test_private_file_permissions_are_kept(paths: WebPaths) -> None:
    for path in (paths.portfolio_path, paths.transactions_path):
        path.chmod(0o600)
    _link(paths, ETF, "NORD.ETF")
    for path in (paths.portfolio_path, paths.transactions_path):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_prices_are_saved_together(paths: WebPaths) -> None:
    trades = paths.transactions_path.read_bytes()
    changed = _save(
        paths,
        ("POHJOINEN", "13,05", "2026-12-21"),
        (ETF, "1 048.50", "2026-12-21"),
        (STRAY, "", ""),
    )
    assert changed == 2
    assert _held(paths, "POHJOINEN").price_eur == 13.05
    assert _held(paths, ETF).price_eur == 1048.5
    assert _held(paths, ETF).price_date == date(2026, 12, 21)
    assert paths.transactions_path.read_bytes() == trades
    assert [row.key for row in load_prices_page(paths, today=TODAY).needed] == [STRAY]


def test_an_unchanged_price_is_not_written(paths: WebPaths) -> None:
    before = _files(paths)
    assert _save(paths, ("POHJOINEN", "12.5", "2026-12-11"), (ETF, "", "")) == 0
    assert _files(paths) == before


def test_a_price_for_an_isin_in_the_trades_adds_the_holding(paths: WebPaths) -> None:
    assert _save(paths, (STRAY, "21", "2026-12-21")) == 1
    made = _held(paths, STRAY)
    assert (made.isin, made.shares, made.price_eur) == (STRAY, 3.0, 21.0)


@pytest.mark.parametrize(
    ("price", "day", "message"),
    [
        ("", "2026-12-21", "together"),
        ("13", "", "together"),
        ("", "", "together"),
        ("thirteen", "2026-12-21", "not a number"),
        ("nan", "2026-12-21", "above zero"),
        ("0", "2026-12-21", "above zero"),
        ("13", "21.12.2026", "not a date"),
        ("13", "2026-12-23", "in the future"),
    ],
)
def test_one_wrong_price_saves_none(paths: WebPaths, price: str, day: str, message: str) -> None:
    before = _files(paths)
    with pytest.raises(FormError, match=f"POHJOINEN: .*{message}"):
        _save(paths, (ETF, "48.5", "2026-12-21"), ("POHJOINEN", price, day))
    assert _files(paths) == before


def _client(paths: WebPaths) -> tuple[TestClient, str]:
    client = TestClient(create_app(paths))
    found = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/prices").text)
    assert found is not None
    return client, found.group(1)


def test_the_page_links_saves_and_keeps_what_was_typed(paths: WebPaths) -> None:
    client, token = _client(paths)
    text = client.get("/prices").text
    assert ETF in text
    assert STRAY in text

    refused = client.post(
        "/prices/link",
        data={"csrf": token, "key": STRAY, "ticker": "PTEL.EX", "currency": "EUR", "name": "Mine"},
    )
    assert refused.status_code == 400
    assert 'name="combine"' in refused.text
    assert 'value="Mine"' in refused.text

    linked = client.post(
        "/prices/link",
        data={"csrf": token, "key": ETF, "ticker": "NORD.ETF", "currency": "EUR"},
        follow_redirects=False,
    )
    assert (linked.status_code, linked.headers["location"]) == (303, "/prices?done=linked")

    wrong = client.post(
        "/prices",
        data={
            "csrf": token,
            "key": ["POHJOINEN", STRAY],
            "price": ["13.10", "abc"],
            "day": ["2026-12-14", "2026-12-14"],
        },
    )
    assert wrong.status_code == 400
    assert 'value="13.10"' in wrong.text
    assert 'value="abc"' in wrong.text
    assert _held(paths, "POHJOINEN").price_eur == 12.5

    saved = client.post(
        "/prices",
        data={"csrf": token, "key": ["POHJOINEN"], "price": ["13.10"], "day": ["2026-12-14"]},
        follow_redirects=False,
    )
    assert saved.headers["location"] == "/prices?done=saved"
    assert _held(paths, "POHJOINEN").price_eur == 13.1


def test_posts_need_the_form_token(paths: WebPaths) -> None:
    client, _token = _client(paths)
    before = _files(paths)
    link = {"key": ETF, "ticker": "NORD.ETF", "currency": "EUR"}
    price = {"key": "POHJOINEN", "price": "1", "day": "2026-12-14"}
    assert client.post("/prices/link", data=link).status_code == 403
    assert client.post("/prices", data=price).status_code == 403
    assert _files(paths) == before


def test_other_pages_lead_here(paths: WebPaths) -> None:
    client, _token = _client(paths)
    assert 'on the <a href="/prices">Prices page</a>' in client.get("/").text


def test_no_isin_leaves_the_machine(paths: WebPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def bars(ticker: str, _start: date, _end: date) -> list[tuple[date, float]]:
        asked.append(ticker)
        return []

    scheduled: list[str] = []

    def schedule(store: price_store.PriceStore, names: list[str], codes: list[str]) -> None:
        scheduled.extend(names)
        price_store.refresh_store(
            store,
            names,
            codes,
            start=date(2026, 12, 1),
            end=TODAY,
            fetch_bars=bars,
            fetch_info=lambda _ticker: None,
        )

    monkeypatch.setattr("investment_signals.web.snapshot.schedule_price_refresh", schedule)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    client, token = _client(paths)
    client.post(
        "/prices/link", data={"csrf": token, "key": ETF, "ticker": "NORD.ETF", "currency": "EUR"}
    )
    assert ETF in scheduled
    assert "NORD.ETF" in asked
    assert not {ETF, FUND, STRAY} & set(asked)
