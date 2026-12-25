"""``investment-signals forest``: the listings without the dashboard."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from investment_signals.plugins.forest.brochures import add_brochure
from investment_signals.plugins.forest.listing_page import add_from_link
from investment_signals.plugins.forest.listings import (
    ForestError,
    load_listings,
    make_listing,
    put_listing,
)
from investment_signals.plugins.forest.note import percent, whole, write_note
from investment_signals.plugins.forest.statistics import load_statistics, refresh_statistics
from investment_signals.plugins.forest.valuation import value
from investment_signals.web.forest_page import forest_files, note_config
from investment_signals.web.paths import default_paths

forest_app = typer.Typer(help="Forest properties for sale, compared with past sales.")


@contextmanager
def _told() -> Iterator[None]:
    try:
        yield
    except (ForestError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


@forest_app.command("list")
def list_all() -> None:
    """Print the listings with their figures."""

    with _told():
        files = forest_files(default_paths())
        book = load_statistics(files.statistics)
        rows = [value(item, book) for item in load_listings(files.listings)]
    if not rows:
        typer.echo("No listings yet.")
    for row in rows:
        versus = f", {percent(row.versus_median)} from the median" if row.versus_median else ""
        typer.echo(f"{row.listing.id}  {row.listing.name}: {whole(row.per_ha)} €/ha{versus}")
        for notice in row.notices:
            typer.echo(f"  {notice.text}")


@forest_app.command("add")
def add(
    name: Annotated[str, typer.Argument(help="Your name for the property.")],
    municipality: Annotated[str, typer.Argument(help="For example Kuhmo.")],
    area: Annotated[str, typer.Option(help="Hectares.")] = "",
    price: Annotated[str, typer.Option(help="Asking price in euros.")] = "",
    timber: Annotated[str, typer.Option(help="Volume of timber in cubic metres.")] = "",
    limit: Annotated[str, typer.Option(help="Tell me at or below this price per hectare.")] = "",
    link: Annotated[str, typer.Option(help="Address of the listing. It is not fetched.")] = "",
    text_file: Annotated[
        Path | None, typer.Option(help="Text of the listing. Missing numbers are read from it.")
    ] = None,
    brochure: Annotated[Path | None, typer.Option(help="A PDF, .md, or .txt file.")] = None,
) -> None:
    """Add a listing."""

    with _told():
        files = forest_files(default_paths())
        listing = make_listing(
            name=name,
            municipality=municipality,
            area=area,
            price=price,
            timber=timber,
            limit=limit,
            link=link,
            text=text_file.read_text(encoding="utf-8") if text_file else "",
            today=date.today(),
        )
        if brochure is not None:
            add_brochure(files.brochures(listing.id), brochure.name, brochure.read_bytes())
        put_listing(files.listings, listing)
    typer.echo(f"added {listing.id}")


@forest_app.command("link")
def link_(
    link: Annotated[str, typer.Argument(help="https://www.metsatilat.fi/osta/123456789")],
) -> None:
    """Read a listing at Metsätilat.fi. A listing on the list is brought up to date."""

    with _told():
        listing = add_from_link(forest_files(default_paths()).listings, link, today=date.today())
    typer.echo(f"saved {listing.id}  {listing.name}")


@forest_app.command("statistics")
def statistics() -> None:
    """Download the prices of past sales for the whole country."""

    with _told():
        book = refresh_statistics(forest_files(default_paths()).statistics, today=date.today())
    typer.echo(f"Saved the forest sales of {book.year}, updated {book.updated}.")


@forest_app.command("note")
def note() -> None:
    """Write a note about the listings with the provider of the Settings page."""

    from investment_signals.cli import _load_env_file

    _load_env_file()
    with _told():
        record = asyncio.run(write_note(note_config(default_paths())))
    typer.echo(record.brief_markdown)
