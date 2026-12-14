"""Command line for briefs, tax sketches, and the plugin list."""

import asyncio
import os
from pathlib import Path
from typing import Annotated

import typer

from fi_tax import calculate_taxes, load_transactions, render_tax_report
from fi_tax.errors import TaxInputError
from investment_signals import __version__
from investment_signals.core.llm import ProviderError
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.pipeline import BriefConfig, BriefError, run_brief
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.registry import list_plugins

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def main() -> None:
    """Research briefs for a personal portfolio. Figures come from code, not the model."""


@app.command()
def brief(
    portfolio: Annotated[Path, typer.Option(help="YAML or CSV portfolio.")],
    provider: Annotated[
        str, typer.Option(help="auto, fake, poe, openai, anthropic, or ollama.")
    ] = "auto",
    market: Annotated[str, typer.Option(help="fixture or yfinance.")] = "fixture",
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
    config = BriefConfig(
        portfolio_path=portfolio,
        provider=provider,
        market=market,
        market_dir=market_dir,
        news_dir=news,
        reports_dir=reports,
        transactions_path=transactions,
        db_path=db,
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


@app.command()
def web(port: Annotated[int, typer.Option(help="Port on 127.0.0.1.")] = 8000) -> None:
    """Open the local dashboard. It does not listen on the network."""

    import uvicorn

    from investment_signals.web.app import create_app
    from investment_signals.web.paths import default_paths, ensure_demo_files

    _load_env_file()
    paths = default_paths()
    if not paths.example_portfolio.exists() or not paths.market_dir.exists():
        typer.echo("Run this from the repository root so examples/ is available.", err=True)
        raise typer.Exit(code=1)
    ensure_demo_files(paths)
    typer.echo(f"http://127.0.0.1:{port}")
    uvicorn.run(create_app(paths), host="127.0.0.1", port=port, log_level="info")


@app.command("version")
def version() -> None:
    """Print the package version."""

    typer.echo(__version__)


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
