"""Write a static demo of the fictional example portfolio.

The output is HTML and CSS. It does not include ``data/private/`` or any
API key. GitHub Pages publishes this directory.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path

from investment_signals import __version__
from investment_signals.core.storage import RunStore
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.web.app import templates
from investment_signals.web.charts import load_charts
from investment_signals.web.paths import WebPaths, demo_root, ensure_demo_files
from investment_signals.web.render import render_brief_html
from investment_signals.web.snapshot import load_dashboard
from investment_signals.web.timeline import build_timeline

_STATIC = Path(__file__).resolve().parent / "static"


def export_demo(out: Path) -> None:
    """Render the example dashboard and brief into ``out``."""

    examples = demo_root()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        paths = WebPaths(
            portfolio_path=root / "portfolio.yaml",
            transactions_path=root / "transactions.csv",
            db_path=root / "signals.db",
            market_dir=examples / "market",
            news_dir=examples / "news",
            reports_dir=examples / "reports",
            example_portfolio=examples / "portfolio.yaml",
            example_transactions=examples / "transactions.csv",
        )
        ensure_demo_files(paths)
        result = asyncio.run(
            run_brief(
                BriefConfig(
                    portfolio_path=paths.portfolio_path,
                    provider="fake",
                    market="fixture",
                    market_dir=paths.market_dir,
                    news_dir=paths.news_dir,
                    reports_dir=paths.reports_dir,
                    transactions_path=paths.transactions_path,
                    db_path=paths.db_path,
                )
            )
        )
        store = RunStore(paths.db_path)
        try:
            record = store.get(result.run_id)
            timeline = build_timeline(store.span_records(result.run_id))
        finally:
            store.close()
        shared: dict[str, object] = {"version": __version__, "static_mode": True, "sub": ""}
        figures = load_dashboard(paths)
        charts = load_charts(paths)

        def render(template: str, **context: object) -> str:
            return str(templates.env.get_template(template).render({**shared, **context}))

        written = {
            "index.html": render(
                "dashboard.html",
                title="Portfolio",
                nav="portfolio",
                figures=figures,
                charts=charts,
                latest=record,
                brief_href="brief.html",
            ),
            "brief.html": render(
                "brief.html",
                title="Brief",
                nav="runs",
                record=record,
                brief_html=render_brief_html(record.brief_markdown),
                timeline=timeline,
                cost=record.cost_usd,
            ),
            "runs.html": render(
                "runs.html",
                title="Runs",
                nav="runs",
                runs=[record],
                timeline=timeline,
            ),
            "watchlist.html": render("watchlist.html", title="Watchlist", nav="watchlist"),
            "settings.html": render("settings.html", title="Settings", nav="settings"),
        }
    for name, text in written.items():
        (out / name).write_text(text, encoding="utf-8")
    styles = out / "static"
    styles.mkdir(exist_ok=True)
    shutil.copyfile(_STATIC / "app.css", styles / "app.css")
    shutil.copyfile(_STATIC / "theme.js", styles / "theme.js")
