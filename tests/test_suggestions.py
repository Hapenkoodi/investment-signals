"""Daily watchlist suggestions: the rules, the saved days, and the page."""

import json
import re
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.investing import suggestions as rules
from investment_signals.plugins.investing.market import build_market
from investment_signals.plugins.investing.profile import profile_from_info
from investment_signals.plugins.investing.suggestions import (
    Candidate,
    Followed,
    SuggestionDay,
    SuggestionError,
    company_key,
    load_days,
    pick_day,
    recent_tickers,
    save_day,
    screen_candidates,
    sector_key,
    shortlist,
    trend_of,
)
from investment_signals.plugins.investing.watchlist import add_watches, load_watchlist
from investment_signals.settings import StoredSettings, save_stored
from investment_signals.web import suggestions as page_module
from investment_signals.web.app import create_app
from investment_signals.web.export_demo import export_demo
from investment_signals.web.paths import WebPaths, ensure_demo_files, suggestions_path
from investment_signals.web.suggestions import SuggestionsView, load_suggestions

ROOT = Path(__file__).resolve().parents[1]
MARKET = ROOT / "examples" / "market"
DAY = date(2026, 12, 11)


def _paths(tmp_path: Path) -> WebPaths:
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=MARKET,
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


def _session(paths: WebPaths) -> tuple[TestClient, str, str]:
    client = TestClient(create_app(paths))
    text = client.get("/watchlist").text
    return client, text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0], text


def _offered(text: str) -> list[str]:
    boxes = re.findall(r'<input type="checkbox"[^>]*>', text)
    return [box.split('value="', 1)[1].split('"', 1)[0] for box in boxes if "disabled" not in box]


def _wait(paths: WebPaths, done: Callable[[SuggestionsView], bool]) -> SuggestionsView:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        view = load_suggestions(paths, today=DAY)
        if done(view):
            return view
        time.sleep(0.05)
    raise AssertionError("the background build did not finish")


def _pick() -> SuggestionDay:
    market = build_market("fixture", MARKET)
    candidates = rules.load_fixture_candidates(MARKET / "candidates.yaml")
    return pick_day(candidates, market, Followed(), day=DAY)


def _rising(ticker: str = "", up: float = 0.004) -> list[float]:
    del ticker
    return [100.0 * (1 + up) ** index * (1.01 if index % 2 else 1.0) for index in range(260)]


def _quote(symbol: str, name: str, **changes: object) -> dict[str, object]:
    return {
        "symbol": symbol,
        "longName": name,
        "quoteType": "EQUITY",
        "regularMarketPrice": 12.0,
        "fiftyDayAverage": 10.0,
        "twoHundredDayAverage": 9.0,
        **changes,
    }


def test_the_momentum_rule_needs_history_and_a_rising_price() -> None:
    found = trend_of(_rising())
    assert found is not None
    closes = _rising()
    assert found.quarter_return == pytest.approx(closes[-1] / closes[-64] - 1)
    assert trend_of(_rising()[:199]) is None
    assert trend_of(_rising(up=-0.002)) is None
    assert trend_of([100.0] * 260) is None


def test_company_and_sector_names_compare_without_their_spelling() -> None:
    assert company_key("Example Works AB (publ)") == company_key("EXAMPLE WORKS")
    assert company_key("Example Works, Inc. Class A") == company_key("Example Works B")
    assert sector_key("financial_services") == sector_key("Financial Services")
    assert sector_key("Unknown") == ""


def test_a_day_leaves_out_followed_and_falling_names_and_explains_the_rest() -> None:
    market = build_market("fixture", MARKET)
    candidates = rules.load_fixture_candidates(MARKET / "candidates.yaml")
    followed = Followed(
        tickers=frozenset({"TYRS.EX"}),
        companies=frozenset({company_key("Skerry Shipping AB")}),
        sectors=frozenset({"technology"}),
    )
    picked = pick_day(candidates, market, followed, day=DAY)
    names = [item.ticker for item in picked.items]
    assert len(names) == rules.PER_DAY
    assert not {"TYRS.EX", "SKER.EX", "VINT.EX", "COBR.EX"} & set(names)
    for item in picked.items:
        assert item.reasons[0].startswith("Up ")
        gap = any("known sectors of your holdings" in reason for reason in item.reasons)
        assert gap == (item.sector != "Technology")
        assert [row.label for row in item.financial][0] == "P/E"
        assert [row.label for row in item.risk] == ["Volatility", "Max drawdown", "1-day 95% VaR"]
        assert all(row.value is not None for row in item.risk)
        assert item.as_of == DAY


def test_mentions_put_a_name_first_and_say_why() -> None:
    market = build_market("fixture", MARKET)
    candidates = rules.load_fixture_candidates(MARKET / "candidates.yaml")
    plain = pick_day(candidates, market, Followed(), day=DAY)
    raised = plain.items[1].ticker
    asked: list[str] = []

    def trending(ticker: str, _name: str) -> bool:
        asked.append(ticker)
        return ticker == raised

    picked = pick_day(candidates, market, Followed(), day=DAY, trending=trending)
    assert picked.items[0].ticker == raised
    assert "News mentions" in picked.items[0].reasons[0]
    assert len(asked) == rules.MENTION_LOOKUPS
    assert {item.ticker for item in picked.items} == {item.ticker for item in plain.items}


def test_a_new_day_prefers_names_not_shown_lately(tmp_path: Path) -> None:
    path = tmp_path / "suggestions.json"
    market = build_market("fixture", MARKET)
    candidates = rules.load_fixture_candidates(MARKET / "candidates.yaml")
    first = save_day(path, pick_day(candidates, market, Followed(), day=DAY - timedelta(days=1)))
    recent = recent_tickers(load_days(path), DAY)
    second = pick_day(candidates, market, Followed(), day=DAY, recent=recent)
    assert not {item.ticker for item in first.items} & {item.ticker for item in second.items}


def test_a_saved_day_is_never_replaced_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "suggestions.json"
    market = build_market("fixture", MARKET)
    candidates = rules.load_fixture_candidates(MARKET / "candidates.yaml")
    picked = pick_day(candidates, market, Followed(), day=DAY)
    save_day(path, picked)
    assert load_days(path) == [picked]
    assert save_day(path, SuggestionDay(DAY, "fixture", ())) == picked
    assert load_days(path) == [picked]
    save_day(path, SuggestionDay(DAY, "stored", ()))
    assert len(load_days(path)) == 2
    assert [item.name for item in tmp_path.iterdir()] == ["suggestions.json"]


def test_an_unreadable_file_is_reported_and_left_alone(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    path = suggestions_path(paths)
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(SuggestionError):
        load_days(path)
    response = TestClient(create_app(paths)).get("/watchlist")
    assert response.status_code == 200
    assert "suggestions.json cannot be read" in response.text
    assert path.read_text(encoding="utf-8") == "{broken"


def test_the_screener_rows_are_checked_and_one_region_may_fail() -> None:
    def fetch(region: str, _floor: float, _exchanges: tuple[str, ...]) -> list[dict[str, object]]:
        if region == "se":
            raise OSError("offline")
        return [
            _quote("GOOD.EX", "Good Works Oyj"),
            _quote("FUND.EX", "A fund", quoteType="ETF"),
            _quote("DOWN.EX", "Falling", regularMarketPrice=8.0),
            _quote("BAD<TICKER>", "Not a ticker"),
            _quote("NONE.EX", "No average", fiftyDayAverage=None),
        ]

    groups, failed = screen_candidates(fetch)
    assert [[item.ticker for item in group] for group in groups] == [["GOOD.EX"], ["GOOD.EX"]]
    assert failed == ["SE"]


def test_the_shortlist_takes_turns_and_drops_a_second_listing() -> None:
    north = [Candidate("A.EX", "Alpha Oyj", 0.1), Candidate("B.EX", "Beta Oyj", 0.3)]
    west = [Candidate("BB", "Beta Inc", 0.9), Candidate("C", "Gamma Inc", 0.2)]
    names = [item.ticker for item in shortlist([north, west], Followed())]
    assert names == ["B.EX", "A.EX", "C"]
    held = Followed(companies=frozenset({"beta"}))
    assert [item.ticker for item in shortlist([north, west], held)] == ["A.EX", "C"]


def test_add_watches_never_makes_a_duplicate(tmp_path: Path) -> None:
    path = tmp_path / "watchlist.yaml"
    assert add_watches(path, ["aaa.ex", "BBB.EX", "AAA.EX"], owned={"BBB.EX"}) == (
        ["AAA.EX"],
        ["BBB.EX"],
    )
    assert add_watches(path, ["AAA.EX"]) == ([], ["AAA.EX"])
    assert [item.ticker for item in load_watchlist(path)] == ["AAA.EX"]


def test_one_button_adds_every_selected_name_and_the_list_stays(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client, token, text = _session(paths)
    offered = _offered(text)
    assert len(offered) == rules.PER_DAY
    assert "not investment advice" in text
    assert "Add selected to watchlist" in text
    before = load_watchlist(paths.watchlist_path)

    done = client.post("/watchlist/suggestions", data={"csrf": token, "ticker": offered[:2]})
    assert done.status_code == 200
    assert "Added 2 names to the watchlist." in done.text
    assert _offered(done.text) == offered[2:]
    assert done.text.count("On your watchlist") == 2
    saved = [item.ticker for item in load_watchlist(paths.watchlist_path)]
    assert saved == [item.ticker for item in before] + offered[:2]

    again = client.post("/watchlist/suggestions", data={"csrf": token, "ticker": offered[0]})
    assert "already followed" in again.text
    assert [item.ticker for item in load_watchlist(paths.watchlist_path)] == saved


def test_the_form_refuses_nothing_unknown_names_and_a_missing_token(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client, token, text = _session(paths)
    before = load_watchlist(paths.watchlist_path)
    empty = client.post("/watchlist/suggestions", data={"csrf": token})
    assert empty.status_code == 400
    assert "Select at least one" in empty.text
    other = client.post("/watchlist/suggestions", data={"csrf": token, "ticker": "OTHER.EX"})
    assert other.status_code == 400
    forged = client.post("/watchlist/suggestions", data={"ticker": _offered(text)[0]})
    assert forged.status_code == 403
    assert load_watchlist(paths.watchlist_path) == before


def test_live_prices_build_the_day_in_the_background(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    asked: list[str] = []

    def quotes(region: str, _floor: float, _exchanges: tuple[str, ...]) -> list[dict[str, object]]:
        if region != "fi":
            raise OSError("offline")
        # The first is a holding under another ticker, so its name must rule it out.
        return [_quote("PTEL2.EX", "Pohjola Telecom Oyj"), _quote("NEWA.EX", "New Works Oyj")]

    def bars(symbol: str, _start: date, end: date) -> list[tuple[date, float]]:
        asked.append(symbol)
        if symbol != "NEWA.EX":
            raise OSError("offline")
        closes = _rising()
        first = end - timedelta(days=len(closes) - 1)
        return [(first + timedelta(days=index), close) for index, close in enumerate(closes)]

    info = {"longName": "New Works Oyj", "sector": "Energy", "currency": "EUR", "trailingPE": 11.0}
    info |= {"country": "Finland", "industry": "Wind power", "website": "https://www.example.com"}
    monkeypatch.setattr(rules, "yfinance_quotes", quotes)
    monkeypatch.setattr(page_module, "yfinance_bars", bars)
    monkeypatch.setattr(page_module, "yfinance_info", lambda _ticker: info)
    for name in ("yfinance_bars", "yfinance_info"):
        monkeypatch.setattr(
            f"investment_signals.plugins.investing.price_store.{name}",
            getattr(page_module, name),
        )

    assert load_suggestions(paths, today=DAY).pending
    view = _wait(paths, lambda item: item.today is not None)
    assert view.today is not None
    assert [row.ticker for row in view.today.rows] == ["NEWA.EX"]
    assert "SE, US" in view.today.notice
    assert "PTEL2.EX" not in asked
    saved = json.loads(suggestions_path(paths).read_text(encoding="utf-8"))
    assert saved["days"][0]["day"] == DAY.isoformat()
    card = view.today.rows[0].card
    assert ("Industry", "Wind power") in card.facts
    assert ("Country", "Finland") in card.facts
    assert (card.website, card.website_label) == ("https://www.example.com", "example.com")
    assert card.quote_url == "https://finance.yahoo.com/quote/NEWA.EX"


def test_days_saved_without_company_facts_get_them_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    picked = replace(_pick(), source="yfinance")
    path = suggestions_path(paths)
    save_day(path, picked)
    raw = json.loads(path.read_text(encoding="utf-8"))
    for item in raw["days"][0]["items"]:
        del item["profile"]  # as 0.7.4 wrote it
    path.write_text(json.dumps(raw), encoding="utf-8")
    first = picked.items[0].ticker
    asked: list[str] = []

    def info(ticker: str) -> dict[str, object]:
        asked.append(ticker)
        if ticker != first:
            raise OSError("offline")
        return {"country": "Finland", "longBusinessSummary": "Makes <b>things</b>."}

    monkeypatch.setattr(page_module, "yfinance_info", info)
    monkeypatch.setattr(page_module, "_SECOND_TRY_SECONDS", 0.0)

    def known(view: SuggestionsView) -> bool:
        return view.today is not None and bool(view.today.rows[0].card.summary)

    view = _wait(paths, known)
    assert view.today is not None
    assert ("Country", "Finland") in view.today.rows[0].card.facts
    assert [row.price for row in view.today.rows] == [
        f"{item.price:,.2f} {item.currency}" for item in picked.items
    ]
    others = [item.ticker for item in picked.items[1:]]
    _wait(paths, lambda _view: len(asked) >= 1 + 2 * len(others))
    load_suggestions(paths, today=DAY)
    assert sorted(asked) == sorted([first, *others, *others])  # a silent name gets a second try


def test_a_partial_answer_is_asked_for_again_and_keeps_what_was_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))
    picked = replace(_pick(), source="yfinance")
    partial = {item.ticker: profile_from_info({"marketCap": 5e9}) for item in picked.items}
    save_day(suggestions_path(paths), rules.with_profiles(picked, partial))
    answers: list[dict[str, object]] = [{"marketCap": 7e9}]
    asked: list[str] = []

    def info(ticker: str) -> dict[str, object]:
        asked.append(ticker)
        return answers[-1]

    monkeypatch.setattr(page_module, "yfinance_info", info)
    monkeypatch.setattr(page_module, "_SECOND_TRY_SECONDS", 0.0)
    _wait(paths, lambda _view: len(asked) == 2 * len(picked.items))
    answers.append(
        {
            "marketCap": 9e9,
            "industry": "Pumps",
            "longBusinessSummary": "Makes pumps for ships. It has two plants.",
        }
    )
    load_suggestions(paths, today=DAY)
    assert len(asked) == 2 * len(picked.items)  # not again within the hour

    monkeypatch.setattr(page_module, "_PROFILE_RETRY_SECONDS", 0.0)
    view = _wait(paths, lambda item: item.today is not None and bool(item.today.rows[-1].lead))
    assert view.today is not None
    row = view.today.rows[-1]
    assert (row.field, row.lead) == ("Pumps", "Makes pumps for ships.")
    assert row.card.summary == "Makes pumps for ships. It has two plants."
    assert dict(row.card.facts)["Market value"].startswith("5.0 billion")


def test_the_list_says_what_a_company_does_and_the_card_admits_a_gap(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _client, _token, text = _session(paths)
    assert text.count('<p class="lead">') == rules.PER_DAY
    assert "has not given a description" not in text
    picked = replace(_pick(), day=date.today())
    suggestions_path(paths).unlink()
    save_day(suggestions_path(paths), picked)
    _client, _token, text = _session(paths)
    assert '<p class="lead">' not in text
    assert text.count("has not given a description") == rules.PER_DAY


def test_the_card_escapes_the_source_text_and_links_only_to_web_addresses(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    today = date.today()
    picked = replace(_pick(), day=today)
    info = {"longBusinessSummary": "<script>x</script>", "website": "javascript:alert(1)"}
    profiles = {item.ticker: profile_from_info(info) for item in picked.items}
    save_day(suggestions_path(paths), rules.with_profiles(picked, profiles))
    _client, _token, text = _session(paths)
    assert "&lt;script&gt;x&lt;/script&gt;" in text
    assert "<script>x" not in text
    assert "javascript:" not in text
    assert "finance.yahoo.com" not in text  # the example names are fictional


def test_a_silent_screener_is_a_notice_and_saves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    save_stored(paths.settings_path, StoredSettings(market="yfinance"))

    def offline(*_args: object) -> list[tuple[date, float]]:
        raise OSError("offline")

    prefix = "investment_signals.plugins.investing.price_store"
    monkeypatch.setattr(f"{prefix}.yfinance_bars", offline)
    monkeypatch.setattr(f"{prefix}.yfinance_info", lambda _ticker: None)
    load_suggestions(paths, today=DAY)
    view = _wait(paths, lambda item: bool(item.error))
    assert "did not answer" in view.error
    assert not view.pending
    assert not suggestions_path(paths).exists()


def test_the_demo_shows_an_earlier_day_and_no_form(tmp_path: Path) -> None:
    export_demo(tmp_path)
    text = (tmp_path / "watchlist.html").read_text(encoding="utf-8")
    assert "Suggestions for 2026-12-11" in text
    assert "2026-12-10" in text
    assert "not investment advice" in text
    assert "checkbox" not in text
    assert "Add selected" not in text
    assert (tmp_path / "static" / "info.js").exists()
    cards = re.findall(r'<button type="button" class="info-name" popovertarget="([^"]+)"', text)
    assert cards
    assert len(cards) == len(set(cards))
    assert all(f'id="{card}" popover' in text for card in cards)
    assert "<dt>Industry</dt>" in text
    assert "<dt>Country</dt>" in text
