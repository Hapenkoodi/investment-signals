"""The security register: matching, chosen values, decisions, history, and its pages."""

import json
import re
import stat
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.plugins.investing.import_preview import commit_upload
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio
from investment_signals.plugins.investing.security_match import name_score, plain_name
from investment_signals.plugins.investing.security_sources import (
    ask_openfigi,
    read_lei_file,
    register_path,
)
from investment_signals.plugins.investing.security_store import (
    WHOLE,
    Found,
    Register,
    RegisterError,
    Security,
    SecurityRegister,
)
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.securities import load_securities_page, load_security, synced

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
ISIN = "FI0000000101"
OTHER = "FI0000000102"
LEI = "ABCDEFGHIJ0123456789"
DAY = datetime(2026, 12, 1, 12, tzinfo=UTC)
LATER = datetime(2026, 12, 5, 12, tzinfo=UTC)

HELD = Found("portfolio", "PTEL.EX", isin=ISIN, ticker="PTEL.EX", name="Pohjola Telecom")
PRICED = Found("price", "PTEL.EX", ticker="PTEL.EX", name="Pohjola Telecom Corp", currency="EUR")
BROKER = Found("nordnet", ISIN, isin=ISIN, name="Pohjola Telecom Oyj")


@pytest.fixture
def store(tmp_path: Path) -> SecurityRegister:
    return SecurityRegister(tmp_path / "securities.sqlite")


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    made = WebPaths(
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
    ensure_demo_files(made)
    return made


def _only(register: Register) -> Security:
    assert len(register.securities) == 1
    return register.securities[0]


def test_records_of_one_security_become_one_with_a_source_day_and_rule(
    store: SecurityRegister,
) -> None:
    one = _only(store.sync([HELD, PRICED, BROKER], now=DAY))
    name = one.chosen["name"]
    assert (name.value, name.source, name.since) == ("Pohjola Telecom", "portfolio", "2026-12-01")
    assert name.rule == "The sources disagree. Order: Holdings file, Nordnet export, Price source."
    assert name.others == (
        ("Pohjola Telecom Oyj", "nordnet"),
        ("Pohjola Telecom Corp", "price"),
    )
    assert one.chosen["isin"].rule == "2 sources agree."
    assert one.chosen["currency"].rule == "The only source."
    assert [join.rule for join in one.joins] == ["ticker"]


def test_a_new_day_comes_only_with_a_new_value(store: SecurityRegister) -> None:
    store.sync([HELD], WHOLE, now=DAY)
    same = _only(store.sync([HELD], WHOLE, now=LATER))
    assert same.chosen["name"].since == "2026-12-01"
    assert len(store.history(same.id)) == 4  # made, name, ISIN, and ticker
    renamed = Found("portfolio", "PTEL.EX", isin=ISIN, ticker="PTEL.EX", name="Pohjola Group")
    changed = _only(store.sync([renamed], WHOLE, now=LATER))
    assert changed.chosen["name"].since == "2026-12-05"
    newest = store.history(changed.id)[0]
    assert (newest.field, newest.old, newest.new) == ("name", "Pohjola Telecom", "Pohjola Group")


def test_a_similar_name_only_asks(store: SecurityRegister) -> None:
    listed = Found("op", "PTEL", ticker="PTEL", name="POHJOLA TELECOM OYJ")
    found = store.sync([BROKER, listed], now=DAY)
    assert len(found.securities) == 2
    assert [(item.left, item.right, item.reason) for item in found.reviews] == [
        (f"isin:{ISIN}", "ticker:PTEL", "name")
    ]


def test_a_ticker_of_two_isins_joins_neither(store: SecurityRegister) -> None:
    second = Found("nordnet", OTHER, isin=OTHER, ticker="PTEL.EX", name="Unrelated Mining")
    found = store.sync([HELD, second, PRICED], now=DAY)
    assert len(found.securities) == 3
    assert {item.reason for item in found.reviews} == {"ticker"}
    assert len(found.reviews) == 3


def test_a_decision_joins_and_its_undo_gives_the_numbers_back(store: SecurityRegister) -> None:
    listed = Found("op", "PTEL", ticker="PTEL", name="Pohjola Telecom")
    before = store.sync([BROKER, listed], now=DAY)
    numbers = {item.records[0].node: item.id for item in before.securities}
    joined = store.decide(f"isin:{ISIN}", "ticker:PTEL", "same", now=DAY)
    one = _only(joined)
    assert one.id == min(numbers.values())
    assert joined.reviews == ()
    gone = max(numbers.values())
    assert store.merged_into(gone) == one.id
    assert "merged" in {item.kind for item in store.history(gone)}

    apart = store.undo(joined.decisions[0].id, now=LATER)
    assert {item.records[0].node: item.id for item in apart.securities} == numbers
    assert len(apart.reviews) == 1
    assert apart.decisions == ()
    assert store.merged_into(gone) is None
    assert {"split", "undone"} <= {item.kind for item in store.history(one.id)}
    with pytest.raises(RegisterError, match="already undone"):
        store.undo(joined.decisions[0].id)


def test_a_join_by_ticker_can_be_separated_and_stays_so(store: SecurityRegister) -> None:
    first = _only(store.sync([HELD, PRICED], WHOLE, now=DAY)).id
    apart = store.decide(f"isin:{ISIN}", "ticker:PTEL.EX", "different", now=DAY)
    assert len(apart.securities) == 2
    assert apart.reviews == ()
    again = store.sync([HELD, PRICED], WHOLE, now=LATER)
    assert len(again.securities) == 2
    assert _only(store.undo(again.decisions[0].id, now=LATER)).id == first


def test_a_decision_cannot_go_around_an_earlier_one(store: SecurityRegister) -> None:
    listed = Found("op", "PTEL", ticker="PTEL", name="Pohjola Telecom")
    second = Found("nordnet", OTHER, isin=OTHER, name="Pohjola Telecom")
    store.sync([BROKER, listed, second], now=DAY)
    store.decide(f"isin:{ISIN}", f"isin:{OTHER}", "different")
    store.decide(f"isin:{ISIN}", "ticker:PTEL", "same")
    with pytest.raises(RegisterError, match="marked as different"):
        store.decide(f"isin:{OTHER}", "ticker:PTEL", "same")
    assert len(store.read().securities) == 2


def test_a_changed_mind_replaces_the_decision(store: SecurityRegister) -> None:
    listed = Found("op", "PTEL", ticker="PTEL", name="Pohjola Telecom")
    store.sync([BROKER, listed], now=DAY)
    store.decide(f"isin:{ISIN}", "ticker:PTEL", "different")
    found = store.decide("ticker:PTEL", f"isin:{ISIN}", "same")
    assert len(found.securities) == 1
    assert [item.verdict for item in found.decisions] == ["same"]


@pytest.mark.parametrize(
    ("left", "right", "verdict"),
    [
        (f"isin:{ISIN}", "ticker:GONE", "same"),
        (f"isin:{ISIN}", f"isin:{ISIN}", "same"),
        (f"isin:{ISIN}", "ticker:PTEL.EX", "maybe"),
    ],
)
def test_a_decision_about_nothing_is_refused(
    store: SecurityRegister, left: str, right: str, verdict: str
) -> None:
    store.sync([HELD, PRICED], now=DAY)
    with pytest.raises(RegisterError):
        store.decide(left, right, verdict)
    assert store.read().decisions == ()


def test_a_sold_holding_still_links_its_isin_to_its_ticker(store: SecurityRegister) -> None:
    trade = Found("trades", "PTEL.EX", ticker="PTEL.EX")
    first = _only(store.sync([HELD, BROKER, trade], WHOLE, now=DAY)).id
    assert _only(store.sync([trade], WHOLE, now=LATER)).id == first
    # The holdings file now gives the ISIN another ticker, so the old pair is not used.
    moved = Found("portfolio", "POHJ.EX", isin=ISIN, ticker="POHJ.EX", name="Pohjola Telecom")
    found = store.sync([moved, trade], WHOLE, now=LATER)
    assert {item.value("ticker") for item in found.securities} == {"POHJ.EX", "PTEL.EX"}


def test_a_removed_name_leaves_its_history(store: SecurityRegister) -> None:
    watched = Found("watchlist", "SAGA.EX", ticker="SAGA.EX")
    number = _only(store.sync([watched], WHOLE, now=DAY)).id
    assert store.sync([], WHOLE, now=LATER).securities == ()
    assert store.history(number)
    assert _only(store.sync([watched], WHOLE, now=LATER)).id == number


def test_the_file_is_private(store: SecurityRegister) -> None:
    store.sync([HELD])
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    ("left", "right", "alike"),
    [
        ("Pohjola Telecom Oyj", "POHJOLA TELECOM", True),
        ("Kvarkén Bank Abp", "Kvarken Bank", True),
        ("S&P 500 Index", "SP 500 Index", True),
        ("Fjord Trucks A", "Fjord Trucks B", False),
        ("Tavoite 2040", "Tavoite 2050", False),
        ("World ETF (Acc)", "World ETF (Dist)", False),
        ("Aurora", "Aurora Global Climate Fund", False),
    ],
)
def test_share_classes_years_and_longer_names_are_not_alike(
    left: str, right: str, alike: bool
) -> None:
    assert (name_score(plain_name(left), plain_name(right)) >= 80) is alike


# Sources


def test_the_local_files_make_one_record_for_each_security(paths: WebPaths) -> None:
    found = synced(paths)
    fund = next(item for item in found.securities if item.value("ticker") == "POHJOINEN")
    assert {item.source for item in fund.records} >= {"portfolio", "trades"}
    assert fund.value("isin") == "FI0000000001"
    assert len({item.value("ticker") for item in found.securities}) == len(found.securities)
    assert "SAGA.EX" in {item.value("ticker") for item in found.securities}


def test_an_unreadable_trade_file_does_not_remove_what_it_said(paths: WebPaths) -> None:
    before = synced(paths)
    paths.transactions_path.write_text("not,a,trade,file\n1,2,3,4\n", encoding="utf-8")
    after = synced(paths)
    assert [item.records for item in after.securities] == [
        item.records for item in before.securities
    ]


def test_an_import_keeps_the_names_of_the_broker(paths: WebPaths) -> None:
    portfolio = paths.portfolio_path.read_bytes()
    raw = (EXAMPLES / "imports" / "nordnet_fi_export.csv").read_bytes()
    commit_upload(
        raw,
        source="nordnet",
        portfolio_path=paths.portfolio_path,
        transactions_path=paths.transactions_path,
        replace=True,
    )
    found = synced(paths)
    said = {
        item.isin: item.name
        for one in found.securities
        for item in one.records
        if item.source == "nordnet"
    }
    assert said["US0000000002"] == "Example Corp"
    assert said["FI0000000005"] == "Perintö Oyj"
    assert paths.portfolio_path.read_bytes() == portfolio


def test_a_broken_register_does_not_stop_an_import(paths: WebPaths) -> None:
    register_path(paths.portfolio_path).write_bytes(b"this is not a database" * 100)
    raw = (EXAMPLES / "imports" / "op.csv").read_bytes()
    count = commit_upload(
        raw,
        source="op",
        portfolio_path=paths.portfolio_path,
        transactions_path=paths.transactions_path,
        replace=False,
    )
    assert count == 2
    assert "cannot be read" in load_securities_page(paths).error


@pytest.mark.parametrize("zipped", [False, True])
def test_the_lei_comes_from_a_downloaded_file(tmp_path: Path, zipped: bool) -> None:
    text = f"LEI,ISIN\nXXXXXXXXXXXXXXXXXX99,US0000000009\n{LEI},{ISIN}\nbad,{OTHER}\n"
    path = tmp_path / "lei-isin.csv"
    path.write_text(text, encoding="utf-8")
    if zipped:
        with zipfile.ZipFile(tmp_path / "lei-isin.zip", "w") as packed:
            packed.write(path, "lei-isin.csv")
        path = tmp_path / "lei-isin.zip"
    assert [(item.isin, item.lei) for item in read_lei_file(path, [ISIN, OTHER])] == [(ISIN, LEI)]


def test_another_file_is_not_read_as_leis(tmp_path: Path) -> None:
    path = tmp_path / "other.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(RegisterError, match="no LEI and ISIN columns"):
        read_lei_file(path, [ISIN])
    with pytest.raises(RegisterError, match="cannot be read"):
        read_lei_file(tmp_path / "missing.csv", [ISIN])


def test_one_lei_does_not_join_two_securities(store: SecurityRegister) -> None:
    second = Found("nordnet", OTHER, isin=OTHER, name="Pohjola Telecom Hybrid Bond")
    codes = [Found("gleif", isin, isin=isin, lei=LEI) for isin in (ISIN, OTHER)]
    found = store.sync([BROKER, second, *codes], now=DAY)
    assert [item.value("lei") for item in found.securities] == [LEI, LEI]


def _figi_client(answer: object, asked: list[object], status: int = 200) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        jobs = json.loads(request.content)
        asked.append(jobs)
        rows = [answer] * len(jobs) if status == 200 else answer
        return httpx.Response(status, json=rows)

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_openfigi_gets_only_isins_ten_at_a_time() -> None:
    asked: list[object] = []
    waits: list[float] = []
    listings = [
        {"figi": "BBG000000001", "shareClassFIGI": "BBG00000000A"},
        {"figi": "BBG000000002", "shareClassFIGI": "BBG00000000A"},
    ]
    wanted = [f"FI00000001{number:02}" for number in range(12)]
    with _figi_client({"data": listings}, asked) as client:
        found = ask_openfigi(wanted, client, wait=waits.append)
    assert {item.figi for item in found} == {"BBG00000000A"}
    assert [len(jobs) for jobs in asked if isinstance(jobs, list)] == [10, 2]
    assert asked[1] == [{"idType": "ID_ISIN", "idValue": isin} for isin in wanted[10:]]
    assert len(waits) == 1


@pytest.mark.parametrize(
    "answer",
    [
        {"error": "No identifier found."},
        {"data": [{"shareClassFIGI": "BBG00000000A"}, {"shareClassFIGI": "BBG00000000B"}]},
        {"data": [{"shareClassFIGI": "<script>"}]},
    ],
)
def test_an_unclear_figi_is_left_out(answer: object) -> None:
    with _figi_client(answer, []) as client:
        assert ask_openfigi([ISIN], client) == []


def test_a_refusal_of_openfigi_is_told() -> None:
    with (
        _figi_client({"error": "limit"}, [], status=429) as client,
        pytest.raises(RegisterError, match="OpenFIGI did not answer"),
    ):
        ask_openfigi([ISIN], client)


def test_the_figi_command_asks_before_it_sends(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[object] = []
    monkeypatch.setattr("investment_signals.web.paths.default_paths", lambda: paths)
    monkeypatch.setattr(
        "investment_signals.plugins.investing.security_sources.ask_openfigi",
        lambda wanted, _client: sent.append(wanted) or [],
    )
    refused = CliRunner().invoke(app, ["securities", "figi"], input="n\n")
    assert refused.exit_code == 1
    assert "This sends 2 ISINs to api.openfigi.com" in refused.output
    assert sent == []
    done = CliRunner().invoke(app, ["securities", "figi", "--yes"])
    assert done.exit_code == 0
    assert "FIGI found for 0 of 2 ISINs." in done.output
    assert sent == [["FI0000000001", "IE0000000001"]]


def test_the_lei_command_saves_the_codes(
    paths: WebPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("investment_signals.web.paths.default_paths", lambda: paths)
    path = tmp_path / "lei-isin.csv"
    path.write_text(f"LEI,ISIN\n{LEI},FI0000000001\n", encoding="utf-8")
    done = CliRunner().invoke(app, ["securities", "lei", str(path)])
    assert "LEI found for 1 of 2 ISINs." in done.output
    fund = next(item for item in synced(paths).securities if item.value("isin") == "FI0000000001")
    assert fund.value("lei") == LEI


# Pages


def _token(client: TestClient) -> str:
    found = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/securities").text)
    assert found
    return found.group(1)


def _twins(paths: WebPaths) -> None:
    """The broker calls a holding by its ISIN, which the holdings file does not have."""

    SecurityRegister(register_path(paths.portfolio_path)).sync(
        [Found("nordnet", ISIN, isin=ISIN, name="Pohjola Telecom Oyj")]
    )
    portfolio = load_portfolio(paths.portfolio_path)
    save_portfolio(paths.portfolio_path, portfolio)


def test_the_page_asks_saves_and_undoes(paths: WebPaths) -> None:
    _twins(paths)
    client = TestClient(create_app(paths))
    files = [path.read_bytes() for path in (paths.portfolio_path, paths.transactions_path)]
    page = client.get("/securities").text
    assert "The names are alike (100 of 100)" in page
    form = {"csrf": _token(client), "left": f"isin:{ISIN}", "right": "ticker:PTEL.EX"}
    saved = client.post(
        "/securities/decide", data={**form, "verdict": "same"}, follow_redirects=False
    )
    assert (saved.status_code, saved.headers["location"]) == (303, "/securities?done=decided")
    page = client.get("/securities").text
    assert "Nothing to decide" in page
    decision = re.search(r'name="decision" value="(\d+)"', page)
    assert decision
    number = next(item.id for item in synced(paths).securities if item.value("ticker") == "PTEL.EX")
    detail = client.get(f"/securities/{number}").text
    assert f"You decided that {ISIN} and PTEL.EX are the same security." in detail
    assert "Nordnet export: Pohjola Telecom Oyj" in detail
    undone = client.post(
        "/securities/undo",
        data={"csrf": form["csrf"], "decision": decision.group(1)},
        follow_redirects=False,
    )
    assert undone.headers["location"] == "/securities?done=undone"
    assert "The names are alike" in client.get("/securities").text
    # The register never writes to the owner's own files.
    assert files == [path.read_bytes() for path in (paths.portfolio_path, paths.transactions_path)]


def test_the_forms_need_the_token_and_a_real_question(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    form = {"left": "isin:NOPE", "right": "ticker:PTEL.EX", "verdict": "same"}
    assert client.post("/securities/decide", data=form).status_code == 403
    assert client.post("/securities/undo", data={"decision": "1"}).status_code == 403
    token = _token(client)
    refused = client.post("/securities/decide", data={**form, "csrf": token})
    assert refused.status_code == 400
    assert "The securities have changed" in refused.text
    assert client.post("/securities/undo", data={"csrf": token, "decision": "x"}).status_code == 400


def test_an_unknown_security_is_not_found(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    assert client.get("/securities/999").status_code == 404


def test_a_merged_security_points_to_the_one_it_joined(paths: WebPaths) -> None:
    _twins(paths)
    synced(paths)
    store = SecurityRegister(register_path(paths.portfolio_path))
    before = {item.id for item in store.read().securities}
    after = store.decide(f"isin:{ISIN}", "ticker:PTEL.EX", "same")
    (gone,) = before - {item.id for item in after.securities}
    view = load_security(paths, gone)
    assert view is not None and view.merged_into in {item.id for item in after.securities}
    page = TestClient(create_app(paths)).get(f"/securities/{gone}").text
    assert f'<a href="/securities/{view.merged_into}">' in page


def test_names_from_a_file_are_escaped(paths: WebPaths) -> None:
    SecurityRegister(register_path(paths.portfolio_path)).sync(
        [Found("nordnet", ISIN, isin=ISIN, name="<script>alert(1)</script>")]
    )
    page = TestClient(create_app(paths)).get("/securities").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
