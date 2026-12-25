"""The Forest page: listings, their figures, and the monitoring note."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from markupsafe import Markup
from starlette.datastructures import UploadFile

from investment_signals.core.llm import poe_model_choices
from investment_signals.core.storage import RunRecord
from investment_signals.plugins.forest.alerts import forest_message, load_told, save_told
from investment_signals.plugins.forest.brochures import (
    MAX_BYTES,
    add_brochure,
    brochures,
    remove_brochures,
)
from investment_signals.plugins.forest.listing_page import add_from_link, can_be_read
from investment_signals.plugins.forest.listings import (
    ForestError,
    Listing,
    load_listings,
    make_listing,
    put_listing,
    remove_listing,
)
from investment_signals.plugins.forest.note import (
    NoteConfig,
    latest_note,
    percent,
    whole,
    write_note,
)
from investment_signals.plugins.forest.statistics import (
    CREDIT,
    Statistics,
    knows_municipality,
    load_statistics,
    refresh_statistics,
)
from investment_signals.plugins.forest.valuation import Valuation, value
from investment_signals.settings import SettingsError, effective_settings, load_stored
from investment_signals.web.csrf import matches
from investment_signals.web.paths import WebPaths
from investment_signals.web.render import render_brief_html

logger = logging.getLogger(__name__)

FIELDS = ("name", "municipality", "area", "price", "timber", "limit", "link", "text")
_DONE = {
    "saved": "Saved.",
    "read": "Read from the link. Check the values below.",
    "removed": "Removed.",
    "statistics": "The prices of past sales are up to date.",
    "note": "The note is ready.",
    "brochure": "The brochure is saved.",
}
_writing = threading.Lock()


@dataclass(frozen=True)
class ForestFiles:
    folder: Path

    @property
    def listings(self) -> Path:
        return self.folder / "listings.yaml"

    @property
    def statistics(self) -> Path:
        return self.folder / "statistics.json"

    @property
    def told(self) -> Path:
        return self.folder / "told.json"

    @property
    def runs(self) -> Path:
        return self.folder / "notes.db"

    def brochures(self, listing_id: str) -> Path:
        return self.folder / "brochures" / listing_id


def forest_files(paths: WebPaths) -> ForestFiles:
    """A folder of its own next to the other private files, so a backup has it too."""

    return ForestFiles(paths.settings_path.parent / "forest")


@dataclass(frozen=True)
class ForestRow:
    id: str
    name: str
    municipality: str
    link: str
    area: str
    price: str
    change: str
    per_ha: str
    per_m3: str
    versus: str
    compared: str
    notices: tuple[str, ...]


@dataclass(frozen=True)
class ForestPage:
    rows: tuple[ForestRow, ...] = ()
    statistics: str = ""
    credit: str = CREDIT
    note: Markup = Markup("")
    note_info: str = ""
    writer: str = ""
    error: str = ""


def load_forest_page(files: ForestFiles, writer: str = "") -> ForestPage:
    try:
        listings, book = load_listings(files.listings), load_statistics(files.statistics)
    except ForestError as exc:
        return ForestPage(error=str(exc))
    record = latest_note(files.runs)
    return ForestPage(
        rows=tuple(_row(value(item, book), book) for item in listings),
        statistics=f"Year {book.year}, updated {book.updated}" if book else "",
        note=_note_html(record) if record else Markup(""),
        note_info=_note_info(record) if record else "",
        writer=writer,
        credit=book.source if book else CREDIT,
    )


def _note_html(record: RunRecord) -> Markup:
    # The page has a title already, so the title of the note is left out.
    return render_brief_html(record.brief_markdown.partition("\n")[2])


def _note_info(record: RunRecord) -> str:
    writer = "without a model" if record.provider == "fake" else f"by {record.model}"
    return f"Written {record.as_of} {writer}"


def _row(item: Valuation, book: Statistics | None) -> ForestRow:
    listing, found = item.listing, item.benchmark
    if found is not None:
        compared = (
            f"{whole(found.median_per_ha)} €/ha, {found.region}, {found.size}, {found.sales} sales"
        )
    elif book is None:
        compared = "Get the prices of past sales first"
    elif not knows_municipality(book, listing.municipality):
        compared = "The municipality is not in the statistics. Check the spelling"
    else:
        compared = "No statistics for areas of 2 ha or less"
    return ForestRow(
        id=listing.id,
        name=listing.name,
        municipality=listing.municipality,
        link=listing.link,
        area=f"{_short(listing.area_ha)} ha",
        price=f"{whole(listing.price_eur)} €",
        change=f"{percent(item.price_change)} since the last price" if item.price_change else "",
        per_ha=f"{whole(item.per_ha)} €",
        per_m3=f"{whole(item.per_m3)} €" if item.per_m3 else "—",
        versus=percent(item.versus_median) if item.versus_median is not None else "—",
        compared=compared,
        notices=tuple(notice.text for notice in item.notices),
    )


def _short(number: Decimal) -> str:
    return f"{number.normalize():f}"


def fields_of(listing: Listing) -> dict[str, str]:
    return {
        "name": listing.name,
        "municipality": listing.municipality,
        "area": _short(listing.area_ha),
        "price": _short(listing.price_eur),
        "timber": _short(listing.timber_m3) if listing.timber_m3 else "",
        "limit": _short(listing.limit_per_ha) if listing.limit_per_ha else "",
        "link": listing.link,
        "text": listing.text,
    }


def _listing_of(form: Mapping[str, str], before: Listing | None = None) -> Listing:
    return make_listing(
        name=form["name"],
        municipality=form["municipality"],
        area=form["area"],
        price=form["price"],
        timber=form["timber"],
        limit=form["limit"],
        link=form["link"],
        text=form["text"],
        today=date.today(),
        before=before,
    )


def note_config(paths: WebPaths) -> NoteConfig:
    """The provider and the point cap of the Settings page apply here too."""

    files = forest_files(paths)
    try:
        stored = load_stored(paths.settings_path)
        chosen = effective_settings(stored)
    except SettingsError as exc:
        raise ForestError(str(exc)) from exc
    names = poe_model_choices(stored_models=stored.poe_models, stored_model=stored.poe_model)
    return NoteConfig(
        listings_path=files.listings,
        statistics_path=files.statistics,
        brochures_dir=files.folder / "brochures",
        db_path=files.runs,
        provider=chosen.provider,
        model=names[0] if chosen.provider == "poe" and names else None,
        reasoning_effort=stored.reasoning_effort,
        point_limit=stored.monthly_point_limit,
    )


def new_forest_alerts(
    paths: WebPaths, *, everything: bool = False
) -> tuple[str, Callable[[], None]]:
    """The message about what is new, and what to call after it has been printed."""

    files = forest_files(paths)
    book = load_statistics(files.statistics)
    items = [value(item, book) for item in load_listings(files.listings)]
    told = frozenset[str]() if everything else load_told(files.told)
    text, current = forest_message(items, told)

    def remember() -> None:
        if current != told and not everything:
            save_told(files.told, current)

    return text, remember


def add_forest_routes(
    app: FastAPI,
    paths: WebPaths,
    page: Callable[..., HTMLResponse],
    expired: Callable[[Request], HTMLResponse],
) -> None:
    files = forest_files(paths)

    def listing_of(listing_id: str) -> Listing | None:
        return next((x for x in load_listings(files.listings) if x.id == listing_id), None)

    def show(
        request: Request, error: str = "", status: int = 200, form: Mapping[str, str] | None = None
    ) -> HTMLResponse:
        try:
            config = note_config(paths)
            writer = (config.model or "Poe") if config.provider == "poe" else ""
        except ForestError as exc:
            writer, error = "", error or str(exc)
        view = load_forest_page(files, writer)
        return page(
            request,
            "forest.html",
            status=status,
            title="Forest",
            nav="forest",
            view=view,
            form=form or {},
            error=error or view.error,
            message=_DONE.get(request.query_params.get("done", ""), "") if not error else "",
        )

    def show_listing(
        request: Request, listing: Listing, error: str = "", form: Mapping[str, str] | None = None
    ) -> HTMLResponse:
        return page(
            request,
            "forest_listing.html",
            status=400 if error else 200,
            title=listing.name,
            nav="forest",
            listing=listing,
            can_be_read=can_be_read(listing.link),
            form=form or fields_of(listing),
            brochures=[item.name for item in brochures(files.brochures(listing.id))],
            prices=[(p.day.isoformat(), f"{whole(p.eur)} €") for p in reversed(listing.prices)],
            error=error,
            message=_DONE.get(request.query_params.get("done", ""), "") if not error else "",
        )

    def missing(request: Request) -> HTMLResponse:
        return page(request, "missing.html", status=404, title="Not found")

    @app.get("/forest", response_class=HTMLResponse)
    def forest(request: Request) -> HTMLResponse:
        return show(request)

    @app.post("/forest")
    async def add_listing(request: Request) -> Response:
        posted = await request.form()
        if not matches(request, posted):
            return expired(request)
        form = {name: str(posted.get(name, "")) for name in FIELDS}
        try:
            put_listing(files.listings, _listing_of(form))
        except ForestError as exc:
            return show(request, str(exc), 400, form)
        return RedirectResponse("/forest?done=saved", status_code=303)

    @app.post("/forest/link")
    async def add_link(request: Request) -> Response:
        posted = await request.form()
        if not matches(request, posted):
            return expired(request)
        link = str(posted.get("link", ""))
        try:
            listing = await run_in_threadpool(
                add_from_link, files.listings, link, today=date.today()
            )
        except ForestError as exc:
            return show(request, str(exc), 400, {"link": link})
        return RedirectResponse(f"/forest/{listing.id}?done=read", status_code=303)

    @app.post("/forest/statistics")
    async def update_statistics(request: Request) -> Response:
        if not matches(request, await request.form()):
            return expired(request)
        try:
            await run_in_threadpool(refresh_statistics, files.statistics, today=date.today())
        except ForestError as exc:
            return show(request, str(exc), 502)
        return RedirectResponse("/forest?done=statistics", status_code=303)

    @app.post("/forest/note")
    async def start_note(request: Request) -> Response:
        if not matches(request, await request.form()):
            return expired(request)
        if not _writing.acquire(blocking=False):
            return show(request, "A note is already being written.", 409)
        try:
            config = note_config(paths)
            await run_in_threadpool(lambda: asyncio.run(write_note(config)))
        except ForestError as exc:
            return show(request, str(exc), 400)
        except Exception:
            # The error of a model service can quote the request, so it stays in the log.
            logger.exception("the forest note was not written")
            return show(request, "The note was not written. The reason is in the log.", 502)
        finally:
            _writing.release()
        return RedirectResponse("/forest?done=note#note", status_code=303)

    @app.get("/forest/{listing_id}", response_class=HTMLResponse)
    def forest_listing(request: Request, listing_id: str) -> HTMLResponse:
        try:
            listing = listing_of(listing_id)
        except ForestError as exc:
            return show(request, str(exc), 400)
        return show_listing(request, listing) if listing else missing(request)

    @app.post("/forest/{listing_id}/{action}")
    async def change_listing(request: Request, listing_id: str, action: str) -> Response:
        posted = await request.form()
        if not matches(request, posted):
            return expired(request)
        try:
            listing = listing_of(listing_id)
        except ForestError as exc:
            return show(request, str(exc), 400)
        if listing is None or action not in {"save", "delete", "brochure"}:
            return missing(request)
        form = None
        try:
            if action == "delete":
                remove_listing(files.listings, listing.id)
                remove_brochures(files.brochures(listing.id))
                return RedirectResponse("/forest?done=removed", status_code=303)
            if action == "brochure":
                upload = posted.get("file")
                if not isinstance(upload, UploadFile) or not upload.filename:
                    raise ForestError("Choose a file first.")
                content = await upload.read(MAX_BYTES + 1)
                await run_in_threadpool(
                    add_brochure, files.brochures(listing.id), upload.filename, content
                )
                return RedirectResponse(f"/forest/{listing.id}?done=brochure", status_code=303)
            form = {name: str(posted.get(name, "")) for name in FIELDS}
            changed = _listing_of(form, listing)
            put_listing(files.listings, changed)
        except ForestError as exc:
            return show_listing(request, listing, str(exc), form)
        return RedirectResponse(f"/forest/{listing.id}?done=saved", status_code=303)
