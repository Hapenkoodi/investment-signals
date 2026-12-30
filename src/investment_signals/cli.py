"""Command line for briefs, tax sketches, and the plugin list."""

import asyncio
import contextlib
import ipaddress
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from fi_tax import calculate_taxes, load_transactions, render_tax_report
from fi_tax.errors import TaxInputError
from investment_signals import __version__
from investment_signals.api_cli import api_app
from investment_signals.core.llm import ProviderError
from investment_signals.forest_cli import forest_app
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.pipeline import BriefConfig, BriefError, run_brief
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.registry import list_plugins

if TYPE_CHECKING:
    import uvicorn

    from investment_signals.plugins.investing.security_store import (
        Found,
        Register,
        SecurityRegister,
    )

app = typer.Typer(add_completion=False, no_args_is_help=False)
watch_app = typer.Typer(help="Add, remove, and list names that are not positions.")
app.add_typer(watch_app, name="watchlist")
app.add_typer(forest_app, name="forest")
security_app = typer.Typer(help="Add LEI and FIGI codes to the security register.")
app.add_typer(security_app, name="securities")
app.add_typer(api_app, name="api")


LOCALHOST = "127.0.0.1"
HOST_HELP = (
    "Address to listen on. The default 127.0.0.1 keeps the dashboard on this machine. "
    "0.0.0.0 or a LAN address opens it to the network, and needs a password: "
    "set one with the password command. "
    "127.0.0.1 works on this machine in every case."
)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Do not open a browser when no command is given.")
    ] = False,
    port: Annotated[int, typer.Option(help="Port when no command is given.")] = 8000,
    host: Annotated[str, typer.Option(help=HOST_HELP)] = LOCALHOST,
) -> None:
    """Research briefs for a personal portfolio. With no command, open the local dashboard."""

    _lock_private_files()
    if ctx.invoked_subcommand is None:
        serve_local(host=host, port=port, open_browser=not no_browser)


def _lock_private_files() -> None:
    """Every command closes the private folder from other users, when there is one."""

    from investment_signals.web.paths import default_paths, lock_private_folder

    try:
        folder = default_paths().portfolio_path.parent
    except FileNotFoundError:
        return
    if folder.is_dir() and not lock_private_folder(folder):
        typer.echo(f"Other users of this machine may be able to read {folder}.", err=True)


@app.command()
def brief(
    portfolio: Annotated[Path, typer.Option(help="YAML or CSV portfolio.")],
    provider: Annotated[
        str, typer.Option(help="auto, fake, poe, openai, anthropic, or ollama.")
    ] = "auto",
    market: Annotated[
        str,
        typer.Option(help="fixture, yfinance, or empty to use settings then fixture."),
    ] = "",
    include_watchlist: Annotated[
        str,
        typer.Option(
            help="yes, no, or empty to follow settings. Default off when settings are absent."
        ),
    ] = "",
    market_dir: Annotated[
        Path, typer.Option(help="Fixture directory used when market is fixture.")
    ] = Path("examples/market"),
    news: Annotated[Path | None, typer.Option(help="Folder of news files to retrieve.")] = None,
    reports: Annotated[
        Path | None, typer.Option(help="Folder of report files to retrieve.")
    ] = None,
    transactions: Annotated[
        Path | None,
        typer.Option(help="Transactions CSV for the tax section. Omit to skip realized tax."),
    ] = None,
    out: Annotated[Path | None, typer.Option(help="Also write the brief to this path.")] = None,
    db: Annotated[
        Path, typer.Option(help="SQLite file for the run log. LanceDB uses a sibling directory.")
    ] = Path("data/private/signals.db"),
) -> None:
    """Write a weekly portfolio brief."""

    _load_env_file()
    from investment_signals.settings import SettingsError, effective_settings, try_stored

    stored, _message = try_stored(portfolio.parent / "settings.yaml")
    try:
        resolved = effective_settings(stored)
    except SettingsError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    flag = include_watchlist.strip().lower()
    if flag in {"yes", "true", "on"}:
        include = True
    elif flag in {"no", "false", "off"}:
        include = False
    else:
        include = resolved.include_watchlist
    config = BriefConfig(
        portfolio_path=portfolio,
        provider=provider,
        market=market or resolved.market,
        market_dir=market_dir,
        news_dir=news,
        reports_dir=reports,
        transactions_path=transactions,
        db_path=db,
        include_watchlist=include,
        company_feed=resolved.company_feed,
        feeds_path=portfolio.parent / "feeds.yaml",
        holdings_from_transactions=resolved.holdings_from_transactions,
        watchlist_path=portfolio.parent / "watchlist.yaml",
        web_search=stored.web_search,
        reasoning_effort=stored.reasoning_effort,
        point_limit=stored.monthly_point_limit,
    )
    try:
        result = asyncio.run(run_brief(config))
    except (BriefError, ProviderError, MarketDataError, PortfolioError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.markdown, encoding="utf-8")
    typer.echo(result.markdown)
    typer.echo(
        " ".join(
            [
                f"provider={result.provider}",
                f"model={result.model}",
                f"input_tokens={result.cost.input_tokens}",
                f"output_tokens={result.cost.output_tokens}",
                f"cost_usd={result.cost.cost_usd}",
                f"run_id={result.run_id}",
            ]
        ),
        err=True,
    )


@app.command("tax-estimate")
def tax_estimate(
    transactions: Annotated[
        Path, typer.Option(help="Transactions CSV. See fi_tax for the columns.")
    ],
    out: Annotated[Path | None, typer.Option(help="Also write the report to this path.")] = None,
) -> None:
    """Estimate Finnish investment tax from a transactions file. Not tax advice."""

    try:
        report = calculate_taxes(load_transactions(transactions))
    except TaxInputError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    text = render_tax_report(report)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    typer.echo(text)


@app.command("plugins")
def plugins() -> None:
    """List domain plugins."""

    for plugin in list_plugins():
        status = "ready" if plugin.available else "planned"
        typer.echo(f"{plugin.name:12} {status:8} {plugin.description}")


@app.command("import-csv")
def import_csv(
    source: Annotated[str, typer.Option(help="nordnet or op.")],
    file: Annotated[
        Path, typer.Option(help="Broker CSV. See the importer for the assumed columns.")
    ],
    portfolio: Annotated[Path, typer.Option(help="YAML portfolio to update.")] = Path(
        "data/private/portfolio.yaml"
    ),
    transactions: Annotated[Path, typer.Option(help="Transactions CSV to append to.")] = Path(
        "data/private/transactions.csv"
    ),
    replace: Annotated[
        bool,
        typer.Option(help="Nordnet's own export only: replace the transactions file with it."),
    ] = False,
    transfer_cost: Annotated[
        str,
        typer.Option(
            help="Nordnet's own export only: 'close' prices transferred-in shares at that "
            "day's closing price, 'none' leaves the cost unknown."
        ),
    ] = "none",
) -> None:
    """Import a Nordnet or OP CSV into the local portfolio and transactions."""

    from investment_signals.plugins.investing.imports import (
        BrokerImportError,
        import_broker_file,
        import_nordnet_export,
        transfer_closing_prices,
    )
    from investment_signals.plugins.investing.nordnet_export import (
        NordnetExportError,
        is_nordnet_export,
    )

    try:
        raw = file.read_bytes()
    except OSError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if source.strip().casefold() == "nordnet" and is_nordnet_export(raw):
        if transfer_cost not in {"close", "none"}:
            typer.echo("--transfer-cost must be close or none", err=True)
            raise typer.Exit(code=1)
        try:
            prices = transfer_closing_prices(raw, portfolio) if transfer_cost == "close" else {}
            native = import_nordnet_export(
                raw, portfolio, transactions, replace=replace, transfer_prices=prices
            )
        except (BrokerImportError, NordnetExportError, OSError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        skipped = ", ".join(f"{kind} {count}" for kind, count in sorted(native.skipped.items()))
        typer.echo(f"imported={native.imported} into {transactions}")
        if skipped:
            typer.echo(f"skipped: {skipped}")
        for note in native.notes:
            typer.echo(f"note: {note}")
        for line in native.mismatches:
            typer.echo(f"quantity differs: {line}")
        for line in native.unmapped:
            typer.echo(f"no holding with this ISIN in the portfolio: {line}")
        return

    try:
        result = import_broker_file(source, file, portfolio, transactions)
    except (BrokerImportError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    skipped = f" skipped={len(result.skipped)}" if result.skipped else ""
    typer.echo(f"imported={result.imported}{skipped} holdings={','.join(result.holdings)}")


@app.command("reconcile")
def reconcile_command(
    portfolio: Annotated[Path, typer.Option(help="YAML portfolio.")] = Path(
        "data/private/portfolio.yaml"
    ),
    transactions: Annotated[Path, typer.Option(help="Transactions CSV.")] = Path(
        "data/private/transactions.csv"
    ),
) -> None:
    """Compare the portfolio file with the units and cost left in the trades."""

    from fi_tax.errors import TaxInputError
    from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
    from investment_signals.plugins.investing.positions import read_trades, reconcile

    try:
        differences = reconcile(load_portfolio(portfolio), read_trades(transactions))
    except (PortfolioError, TaxInputError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if not differences:
        typer.echo("The portfolio and the trades agree.")
        return
    for item in differences:
        typer.echo(item.describe())
    raise typer.Exit(code=2)


@app.command("export-demo")
def export_demo_command(
    out: Annotated[Path, typer.Option(help="Directory for the static fictional demo.")] = Path(
        "site"
    ),
) -> None:
    """Write a static dashboard and brief for the fictional example portfolio."""

    from investment_signals.web.export_demo import export_demo

    try:
        provider = export_demo(out)
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"wrote {out}")
    if provider != "poe":
        typer.echo(
            "The demo brief uses the fake provider. Record a live one with "
            "live-eval --provider poe --record examples/live/demo_run.json.",
            err=True,
        )


@app.command("live-eval")
def live_eval_command(
    provider: Annotated[str, typer.Option(help="fake or poe.")] = "fake",
    out: Annotated[Path, typer.Option(help="Markdown report to write.")] = Path("live-eval.md"),
    record: Annotated[
        Path | None,
        typer.Option(help="Also save the brief and its spans for the static demo."),
    ] = None,
) -> None:
    """Run the example brief and record cost, time, and guardrail rejections."""

    from investment_signals.live_eval import render_live_report, run_recorded, write_report
    from investment_signals.recorded_run import record_run

    _load_env_file()

    if record is not None and provider != "poe":
        typer.echo("--record needs --provider poe. A fake brief is not a live recording.", err=True)
        raise typer.Exit(code=1)
    config = _example_config(provider)
    row = run_recorded(config, requested_model=_requested_model(provider))
    write_report(out, render_live_report(row))
    typer.echo(f"wrote {out}")
    if row.status != "ok":
        typer.echo(row.status, err=True)
        raise typer.Exit(code=1)
    if record is not None:
        record_run(config.db_path, row.run_id, record)
        typer.echo(f"wrote {record}")


@app.command("compare-models")
def compare_models_command(
    provider: Annotated[str, typer.Option(help="fake or poe.")] = "fake",
    models: Annotated[
        str,
        typer.Option(
            help="Comma-separated Poe bot names. Ignored as labels when provider is fake."
        ),
    ] = "Claude-Haiku-5.5,Claude-Sonnet-5.5,Gemini-3.8-Flash",
    out: Annotated[Path, typer.Option(help="Markdown table to write.")] = Path(
        "model-comparison.md"
    ),
) -> None:
    """Run the example brief once per model and write a markdown table."""

    from investment_signals.live_eval import compare_models, render_comparison, write_report

    _load_env_file()

    names = tuple(part.strip() for part in models.split(",") if part.strip())
    rows = compare_models(_example_config(provider), names)
    write_report(out, render_comparison(rows))
    typer.echo(f"wrote {out}")


@app.command("evaluate")
def evaluate_command(
    provider: Annotated[str, typer.Option(help="fake or poe. Only poe costs points.")] = "fake",
    models: Annotated[
        str, typer.Option(help="Comma-separated Poe bot names.")
    ] = "Claude-Haiku-5.5,Claude-Sonnet-5.5,Gemini-3.8-Flash",
    repeats: Annotated[int, typer.Option(min=1, max=10, help="Rounds of the same tasks.")] = 1,
    max_points: Annotated[
        int | None, typer.Option(help="Stop at this many Poe points. Needed with poe.")
    ] = None,
    out: Annotated[
        Path, typer.Option(help="Where the answers are saved. The report goes next to it.")
    ] = Path("model-evaluation.json"),
    from_file: Annotated[
        Path | None,
        typer.Option("--from", help="Write the report again from saved answers. Calls no model."),
    ] = None,
) -> None:
    """Give the same made-up tasks to several models, and write a report."""

    from investment_signals.model_eval import (
        EvalError,
        evaluate,
        load_run,
        render_report,
        save_run,
    )
    from investment_signals.settings import try_stored
    from investment_signals.web.paths import default_paths

    try:
        if from_file is not None:
            run, report = load_run(from_file), from_file.with_suffix(".md")
        else:
            _load_env_file()
            limit = None
            if provider == "poe":
                stored, _error = try_stored(default_paths().settings_path)
                limit = stored.monthly_point_limit
            run = evaluate(
                [part.strip() for part in models.split(",") if part.strip()],
                provider=provider,
                repeats=repeats,
                max_points=max_points,
                monthly_limit=limit,
                say=typer.echo,
            )
            report = out.with_suffix(".md")
            save_run(run, out)
            typer.echo(f"wrote {out}")
    except (EvalError, FileNotFoundError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    report.write_text(render_report(run), encoding="utf-8")
    typer.echo(f"wrote {report}")
    if run.stopped:
        typer.echo(run.stopped, err=True)
        raise typer.Exit(code=2)


@app.command()
def web(
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Do not open a browser.")
    ] = False,
    host: Annotated[str, typer.Option(help=HOST_HELP)] = LOCALHOST,
) -> None:
    """Open the local dashboard. By default it does not listen on the network."""

    serve_local(host=host, port=port, open_browser=not no_browser)


@app.command("password")
def password_command(
    remove: Annotated[
        bool, typer.Option("--remove", help="Remove the password. Then only this machine gets in.")
    ] = False,
) -> None:
    """Set or change the password of the dashboard. Only a hash of it is saved."""

    from investment_signals.web.login import PasswordError, save_password
    from investment_signals.web.paths import default_paths, password_path

    try:
        path = password_path(default_paths())
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if remove:
        if not path.exists():
            typer.echo("No password is set.")
            return
        typer.confirm("Remove the password?", abort=True)
        path.unlink()
        typer.echo("Removed. The dashboard starts only at 127.0.0.1 now.")
        return
    new = typer.prompt("New password", hide_input=True, confirmation_prompt=True)
    try:
        save_password(path, new)
    except PasswordError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Saved a hash of the password in {path}. Open browsers have to log in again.")


def network_warning(host: str) -> str | None:
    """The warning to print when the dashboard listens beyond this machine."""

    from investment_signals.web.login import is_local

    if is_local(host):
        return None
    return (
        f"Listening on {host}. The password is asked for, but the address is plain http, "
        "so others on the same network could read the traffic. Use this on a home network "
        "only, and a VPN such as Tailscale from elsewhere. Do not open the port to the internet."
    )


def listen_sockets(config: "uvicorn.Config") -> list[socket.socket]:
    """The socket for the chosen address, and one for 127.0.0.1 when it is not covered.

    A LAN address alone would leave the dashboard unreachable at the address that
    is printed and opened on this machine.
    """

    import uvicorn

    first = config.bind_socket()
    address, port = first.getsockname()[:2]
    if address == LOCALHOST or ipaddress.ip_address(address).is_unspecified:
        return [first]
    local = uvicorn.Config(config.app, host=LOCALHOST, port=port, log_level=config.log_level)
    return [first, local.bind_socket()]


def serve_local(*, port: int, open_browser: bool, host: str = LOCALHOST) -> None:
    """Start the dashboard on ``host`` and seed the demo portfolio when needed."""

    import uvicorn

    from investment_signals.web.app import create_app
    from investment_signals.web.login import is_local, saved_hash
    from investment_signals.web.paths import default_paths, ensure_demo_files, password_path
    from investment_signals.web.start_brief import start_daily_brief
    from investment_signals.web.watchdog import start_watchdog

    _load_env_file()
    try:
        paths = default_paths()
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if not paths.example_portfolio.exists() or not paths.market_dir.exists():
        typer.echo("The demo market files are missing.", err=True)
        raise typer.Exit(code=1)
    if not is_local(host) and not saved_hash(password_path(paths)):
        typer.echo(
            f"Not started: {host} is open to the network, and no password is set. "
            "Set one with: investment-signals password",
            err=True,
        )
        raise typer.Exit(code=1)
    ensure_demo_files(paths)
    url = f"http://127.0.0.1:{port}"
    typer.echo(url)
    warning = network_warning(host)
    if warning:
        typer.echo(warning, err=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    web = create_app(paths, host=host)
    config = uvicorn.Config(web, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    with contextlib.suppress(KeyboardInterrupt):
        # A port that is taken ends the command here, before a brief spends any points.
        sockets = listen_sockets(config)
        line = start_daily_brief(web.state.jobs, paths)
        if line:
            typer.echo(line)
        watching = start_watchdog(port)
        try:
            server.run(sockets=sockets)
        finally:
            if watching is not None:
                watching.set()
    if not server.started:
        raise typer.Exit(code=3)


@app.command("analytics")
def analytics_command(
    example: Annotated[
        bool, typer.Option("--example", help="Use the fictional example files.")
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(help="Where the database goes. Your own data defaults to data/private/."),
    ] = None,
    docs: Annotated[
        Path | None, typer.Option(help="Also write the documentation of the models here.")
    ] = None,
) -> None:
    """Build and test the dbt models. dbt runs in an environment of its own."""

    import tempfile

    from investment_signals.plugins.investing.portfolio import PortfolioError
    from investment_signals.web.analytics import AnalyticsError, build
    from investment_signals.web.paths import default_paths, demo_root, ensure_demo_files

    with tempfile.TemporaryDirectory() as folder:
        try:
            if example:
                root = Path(folder)
                (root / "examples").symlink_to(demo_root())
                paths = default_paths(root)
                out = out or Path("build") / "analytics"
            else:
                paths = default_paths()
                out = out or paths.portfolio_path.parent / "analytics"
            ensure_demo_files(paths)
            build(paths, out, docs=docs)
        except (AnalyticsError, PortfolioError, ValueError, OSError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    typer.echo(f"Built and tested: {out / 'analytics.duckdb'}")


@app.command("check-data")
def check_data() -> None:
    """Check the saved prices, rates, dividends, and trades. No network call.

    The exit code is 0 when there is no error, 1 when there is one, and 2 when
    the files cannot be read. A warning does not change it.
    """

    from investment_signals.web.data_quality import load_quality_page
    from investment_signals.web.paths import default_paths, ensure_demo_files

    try:
        paths = default_paths()
        ensure_demo_files(paths)
    except (FileNotFoundError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    view = load_quality_page(paths)
    if view.error:
        typer.echo(view.error, err=True)
        raise typer.Exit(code=2)
    for item in (*view.errors, *view.warnings):
        day = f" {item.day}" if item.day else ""
        typer.echo(f"{item.rule.severity.upper()} {item.subject}{day}: {item.detail}")
    typer.echo(f"{len(view.errors)} errors, {len(view.warnings)} warnings.")
    if view.errors:
        raise typer.Exit(code=1)


@security_app.command("lei")
def securities_lei(
    file: Annotated[Path, typer.Argument(help="GLEIF's ISIN-to-LEI file, zipped or not.")],
) -> None:
    """Add the LEI of each issuer from a file you have downloaded. No network call."""

    from investment_signals.plugins.investing.security_sources import isins, read_lei_file

    store, wanted = _security_isins(isins)
    _save_codes(store, "LEI", len(wanted), lambda: read_lei_file(file, wanted))


@security_app.command("figi")
def securities_figi(
    yes: Annotated[bool, typer.Option("--yes", help="Send the ISINs without asking.")] = False,
) -> None:
    """Ask OpenFIGI for the FIGI of each ISIN. Sends the ISINs, never amounts or names."""

    import httpx

    from investment_signals.plugins.investing.security_sources import ask_openfigi, isins

    store, wanted = _security_isins(isins)
    if wanted and not yes:
        typer.confirm(
            f"This sends {len(wanted)} ISINs to api.openfigi.com, so the service learns which "
            "securities you follow. Amounts and names are not sent. Continue?",
            abort=True,
        )
    with httpx.Client(timeout=30) as client:
        _save_codes(store, "FIGI", len(wanted), lambda: ask_openfigi(wanted, client))


def _security_isins(
    isins: Callable[["Register"], list[str]],
) -> "tuple[SecurityRegister, list[str]]":
    from investment_signals.plugins.investing.portfolio import PortfolioError
    from investment_signals.plugins.investing.security_store import RegisterError
    from investment_signals.web.paths import default_paths, ensure_demo_files
    from investment_signals.web.securities import register_of, synced

    try:
        paths = default_paths()
        ensure_demo_files(paths)
        return register_of(paths), isins(synced(paths))
    except (FileNotFoundError, PortfolioError, RegisterError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


def _save_codes(
    store: "SecurityRegister", label: str, asked: int, find: Callable[[], list["Found"]]
) -> None:
    from investment_signals.plugins.investing.security_store import RegisterError

    try:
        found = find()
        store.sync(found)
    except (RegisterError, sqlite3.Error, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"{label} found for {len(found)} of {asked} ISINs.")


@watch_app.command("list")
def watch_list(
    file: Annotated[
        Path | None, typer.Option("--file", help="Watchlist YAML. Defaults to the private file.")
    ] = None,
) -> None:
    """Print the watchlist."""

    from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist

    path = _watch_file(file)
    try:
        items = load_watchlist(path)
    except WatchlistError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if not items:
        typer.echo("Watchlist is empty.")
        return
    for item in items:
        target = "" if item.target_price is None else f" target={item.target_price}"
        note = f" note={item.note}" if item.note else ""
        typer.echo(f"{item.ticker}{target}{note}")


@watch_app.command("add")
def watch_add(
    ticker: Annotated[str, typer.Argument(help="Ticker to follow.")],
    note: Annotated[str, typer.Option(help="Optional note, at most 200 characters.")] = "",
    target: Annotated[
        float | None, typer.Option(help="Optional target price in the listing currency.")
    ] = None,
    file: Annotated[Path | None, typer.Option("--file", help="Watchlist YAML.")] = None,
) -> None:
    """Add a ticker to the watchlist."""

    from investment_signals.plugins.investing.watchlist import WatchlistError, add_watch

    try:
        add_watch(_watch_file(file), ticker, note=note, target_price=target)
    except WatchlistError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"added {ticker.strip().upper()}")


@watch_app.command("remove")
def watch_remove(
    ticker: Annotated[str, typer.Argument(help="Ticker to remove.")],
    file: Annotated[Path | None, typer.Option("--file", help="Watchlist YAML.")] = None,
) -> None:
    """Remove a ticker from the watchlist."""

    from investment_signals.plugins.investing.watchlist import WatchlistError, remove_watch

    try:
        remove_watch(_watch_file(file), ticker)
    except WatchlistError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"removed {ticker.strip().upper()}")


@app.command("mcp")
def mcp() -> None:
    """Serve read-only portfolio tools on stdin and stdout. No network port."""

    from investment_signals.mcp_server import serve
    from investment_signals.web.paths import default_paths, ensure_demo_files

    _load_env_file()
    try:
        paths = default_paths()
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    ensure_demo_files(paths)
    serve(paths)


@app.command("weekly")
def weekly() -> None:
    """Write the week's brief and print a short message about it, for a scheduler to send."""

    from investment_signals.web.paths import default_paths, ensure_demo_files
    from investment_signals.web.weekly import weekly_message

    _load_env_file()
    try:
        paths = default_paths()
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    ensure_demo_files(paths)
    # The output is the message, so whatever a library prints goes to the error stream.
    with contextlib.redirect_stdout(sys.stderr):
        message, written = weekly_message(paths)
    typer.echo(message)
    if not written:
        raise typer.Exit(code=1)


@app.command("alerts")
def alerts(
    everything: Annotated[
        bool, typer.Option("--all", help="Print every crossed limit and remember nothing.")
    ] = False,
) -> None:
    """Check the price and risk limits, and print only what is new, for a scheduler to send."""

    from investment_signals.plugins.forest.listings import ForestError
    from investment_signals.plugins.investing.alerts import AlertError
    from investment_signals.web.alerts import alert_message, remember
    from investment_signals.web.forest_page import new_forest_alerts
    from investment_signals.web.paths import default_paths, ensure_demo_files

    _load_env_file()
    try:
        paths = default_paths()
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    ensure_demo_files(paths)
    # The output is the message, so whatever a library prints goes to the error stream.
    with contextlib.redirect_stdout(sys.stderr):
        run = alert_message(paths, everything=everything)
    if run.text:
        typer.echo(run.text)
    # Remembered only after it is printed: a crash repeats an alert and does not lose it.
    try:
        remember(paths, run)
    except (AlertError, OSError) as exc:
        typer.echo(f"The sent alerts could not be remembered: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    try:
        text, remember_forest = new_forest_alerts(paths, everything=everything)
        if text:
            typer.echo(f"\n{text}" if run.text else text)
        remember_forest()
    except (ForestError, OSError) as exc:
        typer.echo(f"The forest listings were not checked: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if not run.done:
        raise typer.Exit(code=1)


@app.command("health")
def health(
    unit: Annotated[
        list[str] | None,
        typer.Option(help="A systemd unit of yours to check too. Can be given many times."),
    ] = None,
    port: Annotated[int, typer.Option(help="Port of the dashboard.")] = 8000,
    everything: Annotated[
        bool, typer.Option("--all", help="Print the state in any case and remember nothing.")
    ] = False,
) -> None:
    """Check that the dashboard answers, and print only what is new, for a scheduler to send."""

    from investment_signals.web.health import HealthMemory, check_health, load_health, save_health
    from investment_signals.web.paths import default_paths, health_path

    try:
        path = health_path(default_paths())
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    memory = HealthMemory() if everything else load_health(path)
    run = check_health(port, unit or [], memory, everything=everything)
    if run.text:
        typer.echo(run.text)
    if not everything:
        # Remembered only after it is printed: a crash repeats a message and does not lose it.
        try:
            save_health(path, run.memory)
        except OSError as exc:
            typer.echo(f"The message could not be remembered: {exc}", err=True)
            raise typer.Exit(code=1) from exc
    if not run.well:
        raise typer.Exit(code=1)


@app.command("version")
def version() -> None:
    """Print the package version."""

    typer.echo(__version__)


def _example_config(provider: str) -> BriefConfig:
    """The fictional example, with a throwaway run log."""

    from investment_signals.web.paths import demo_root

    examples = demo_root()
    directory = Path(tempfile.mkdtemp(prefix="investment-signals-"))
    return BriefConfig(
        portfolio_path=examples / "portfolio.yaml",
        provider=provider,
        market="fixture",
        market_dir=examples / "market",
        news_dir=examples / "news",
        reports_dir=examples / "reports",
        transactions_path=examples / "transactions.csv",
        db_path=directory / "signals.db",
    )


def _watch_file(file: Path | None) -> Path:
    if file is not None:
        return file
    from investment_signals.web.paths import default_paths

    return default_paths().watchlist_path


def _requested_model(provider: str) -> str:
    if provider == "poe":
        return os.getenv("POE_MODEL", "Claude-Haiku-5.5")
    return "fake"


def _load_env_file(path: Path = Path(".env")) -> None:
    """Load KEY=VALUE lines that are not already set. Values are never logged."""

    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
