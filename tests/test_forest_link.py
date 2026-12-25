"""A listing read from its link. The page is made up, with the layout of the real site."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.forest import listing_page
from investment_signals.plugins.forest.listing_page import (
    add_from_link,
    fetch_page,
    listing_address,
    read_page,
)
from investment_signals.plugins.forest.listings import ForestError, load_listings, make_listing
from investment_signals.web.app import create_app
from investment_signals.web.paths import default_paths, ensure_demo_files

DAY = date(2026, 12, 25)
LINK = "https://www.metsatilat.fi/osta/100000001"
PAGE = """<html><head><title>x</title><style>Kuvaus</style></head><body>
<nav>Osta</nav><script>"Kohdenumero"</script>
<p>Metsätila (Määräala)</p><h1>Honkakorpi 999-444-4-20 (määräala)</h1><p>Esimerkkilä</p>
<span>Kohdenumero</span>:<span>100000001</span>
<dt>Pinta-ala</dt><dd>n. 18,5 ha</dd><dt>Ainespuun määrä</dt><dd>1&nbsp;100 m³</dd>
<dt>Tarjoa viimeistään</dt><dd>11.1.2027 23:59</dd>
<dt>Hintapyyntö</dt><dd>66&nbsp;000 €</dd><button>Ota yhteyttä</button>
<h2>Kuvaus</h2><p>Kangasmaata &amp; taimikkoa.</p>
<dt>Pinta-ala</dt><dd>n. 16 ha</dd><dt>Ainespuun määrä</dt><dd>900 m³</dd>
<h2>Ladattavat aineistot</h2><p>esite.pdf</p>
<p>Maija Myyjä</p><p>040 000 0000</p><p>maija@example.com</p></body></html>"""


def _client(page: str = PAGE, status: int = 200) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(status, text=page))
    )


def test_the_totals_are_read_and_the_seller_is_left_out() -> None:
    found = read_page(PAGE)
    text = found.pop("text")
    assert found == {
        "name": "Honkakorpi (määräala)",
        "municipality": "Esimerkkilä",
        "area": "18,5",
        "price": "66 000",
        "timber": "1 100",
    }
    assert "999-444-4-20" in text
    assert "Tarjoa viimeistään 11.1.2027" in text
    assert "Kangasmaata & taimikkoa." in text
    assert not any(word in text for word in ("Maija", "040", "example.com", "esite.pdf"))


@pytest.mark.parametrize(
    "link",
    [
        LINK,
        LINK + "/",
        "http://metsatilat.fi/osta/100000001?a=b#c",
        "https://www.metsatilat.fi/en/osta/100000001",
    ],
)
def test_the_address_is_always_the_same(link: str) -> None:
    assert listing_address(link) == LINK


@pytest.mark.parametrize(
    "link",
    [
        "",
        "file:///etc/passwd",
        "https://127.0.0.1/osta/100000001",
        "https://www.metsatilat.fi.example.com/osta/100000001",
        "https://www.metsatilat.fi@example.com/osta/100000001",
        "https://www.metsatilat.fi:8443/osta/100000001",
        "https://www.metsatilat.fi:x/osta/100000001",
        "https://www.metsatilat.fi/osta/100000001/tarjous",
        "https://www.metsatilat.fi/back-office",
        "https://[bad/osta/100000001",
    ],
)
def test_no_other_address_is_opened(link: str) -> None:
    with pytest.raises(ForestError, match="Only a listing"):
        listing_address(link)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx.Response(404), "any more"),
        (httpx.Response(503), "did not give"),
        (httpx.Response(302, headers={"location": "https://127.0.0.1/"}), "did not give"),
        (httpx.Response(200, content=b"x" * (listing_page.MAX_BYTES + 1)), "too large"),
    ],
)
def test_a_bad_answer_is_told(answer: httpx.Response, message: str) -> None:
    seen: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return answer

    with (
        httpx.Client(transport=httpx.MockTransport(reply)) as client,
        pytest.raises(ForestError, match=message),
    ):
        fetch_page(LINK, client)
    assert seen == ["www.metsatilat.fi"]


@pytest.mark.parametrize(
    ("page", "message"),
    [
        ("<html></html>", "not understood"),
        (PAGE.replace("Ladattavat aineistot", "Muuta"), "not understood"),
        (PAGE.replace("Hintapyyntö", "Lähtöhinta"), "asking price"),
        (PAGE.replace("n. 18,5 ha", "ei tiedossa"), "area"),
    ],
)
def test_a_page_that_changed_saves_nothing(tmp_path: Path, page: str, message: str) -> None:
    path = tmp_path / "listings.yaml"
    with _client(page) as client, pytest.raises(ForestError, match=message):
        add_from_link(path, LINK, today=DAY, client=client)
    assert not path.exists()


def test_the_same_link_updates_the_listing_and_keeps_what_the_owner_chose(tmp_path: Path) -> None:
    path = tmp_path / "listings.yaml"
    with _client() as client:
        first = add_from_link(path, LINK, today=DAY, client=client)
    own = make_listing(
        name="Oma nimi",
        municipality="Mallila",
        area="18,5",
        price="66000",
        limit="3000",
        link=LINK + "/",
        text="x",
        today=DAY,
        before=first,
    )
    listing_page.put_listing(path, own)
    with _client(PAGE.replace("66&nbsp;000", "60&nbsp;000")) as client:
        add_from_link(path, LINK, today=DAY + timedelta(days=7), client=client)
    (saved,) = load_listings(path)
    assert (saved.id, saved.name, saved.municipality) == (first.id, "Oma nimi", "Mallila")
    assert saved.limit_per_ha == Decimal(3000)
    assert saved.timber_m3 == Decimal(1100)
    assert [item.eur for item in saved.prices] == [Decimal(66000), Decimal(60000)]


def test_the_page_adds_a_listing_from_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def fake(address: str, client: httpx.Client | None = None) -> str:
        asked.append(address)
        return PAGE

    monkeypatch.setattr(listing_page, "fetch_page", fake)
    (tmp_path / "examples").symlink_to(Path(__file__).resolve().parents[1] / "examples")
    paths = default_paths(tmp_path)
    ensure_demo_files(paths)
    client = TestClient(create_app(paths))
    token = client.get("/forest").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]

    refused = client.post("/forest/link", data={"link": LINK})
    assert refused.status_code == 403
    wrong = client.post("/forest/link", data={"csrf": token, "link": "https://example.com/1"})
    assert wrong.status_code == 400
    assert "https://example.com/1" in wrong.text
    assert asked == []

    added = client.post("/forest/link", data={"csrf": token, "link": LINK})
    assert added.status_code == 200
    assert "Check the values below" in added.text
    assert "Read the page again" in added.text
    assert "Honkakorpi" in client.get("/forest").text
    assert asked == [LINK]
