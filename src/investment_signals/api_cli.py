"""``investment-signals api``: the keys of the import API."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import typer

from investment_signals.web.api_keys import ApiKeyError, add_key, load_keys, remove_key
from investment_signals.web.paths import api_keys_path, default_paths

api_app = typer.Typer(help="Let another system send trades and prices.", no_args_is_help=True)


@contextmanager
def _told() -> Iterator[None]:
    try:
        yield
    except (ApiKeyError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


@api_app.command("add")
def add(
    name: Annotated[str, typer.Argument(help="A name for the system, such as bookkeeping.")],
    trades: Annotated[bool, typer.Option("--trades", help="It may send trades.")] = False,
    prices: Annotated[bool, typer.Option("--prices", help="It may send prices.")] = False,
) -> None:
    """Make a key for one system. The first key turns the API on."""

    scopes = tuple(kind for kind, on in (("trades", trades), ("prices", prices)) if on)
    with _told():
        token = add_key(api_keys_path(default_paths()), name, scopes)
    typer.echo("The key is shown only now. Only a hash of it is saved.", err=True)
    typer.echo(token)


@api_app.command("list")
def list_all() -> None:
    """Print the systems that have a key. The keys themselves are not saved."""

    with _told():
        keys = load_keys(api_keys_path(default_paths()))
    if not keys:
        typer.echo("No keys, so the API is off.")
    for key in keys:
        typer.echo(f"{key.name}: {', '.join(key.scopes)}, made {key.created}")


@api_app.command("remove")
def remove(name: Annotated[str, typer.Argument(help="The name of the system.")]) -> None:
    """Remove a key. It stops working at once. What it sent stays."""

    with _told():
        remove_key(api_keys_path(default_paths()), name)
    typer.echo(f"Removed the key of {name}.")
