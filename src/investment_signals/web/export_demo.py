"""Write a static demo of the fictional example portfolio.

The output is HTML and CSS. It does not include ``data/private/`` or any
API key. GitHub Pages publishes this directory.

The dashboard figures always come from code. The brief, its timeline, and its
cost come from ``examples/live/demo_run.json`` when that file was recorded for
the same example portfolio and date. Otherwise the fake provider writes them,
and :func:`export_demo` says so.
"""

import asyncio
import json
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

from investment_signals import __version__
from investment_signals.core.storage import RunStore
from investment_signals.plugins.forest.note import NoteConfig, write_note
from investment_signals.plugins.investing.benchmarks import BENCHMARKS
from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.recorded_run import load_recorded_run
from investment_signals.settings import StoredSettings
from investment_signals.web import periods
from investment_signals.web.app import templates
from investment_signals.web.charts import load_charts
from investment_signals.web.forest_page import ForestFiles, load_forest_page
from investment_signals.web.import_api import create_import_api, describe
from investment_signals.web.links import stock_href
from investment_signals.web.paths import WebPaths, demo_root, ensure_demo_files
from investment_signals.web.performance import load_performance
from investment_signals.web.render import brief_sections, render_brief_html
from investment_signals.web.snapshot import load_dashboard
from investment_signals.web.stock import load_stock
from investment_signals.web.suggestions import build_fixture_day, load_suggestions
from investment_signals.web.summary import ai_summary
from investment_signals.web.timeline import build_timeline_chart
from investment_signals.web.watch import load_watch_rows

_STATIC = Path(__file__).resolve().parent / "static"


def export_demo(out: Path, recorded: Path | None = None) -> str:
    """Render the example dashboard and brief into ``out``.

    Returns the provider of the brief that was published: ``poe`` for a
    recorded live run, ``fake`` when there is none or it is out of date.
    """

    examples = demo_root()
    recorded = recorded if recorded is not None else examples / "live" / "demo_run.json"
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
            watchlist_path=root / "watchlist.yaml",
            settings_path=root / "settings.yaml",
            example_watchlist=examples / "watchlist.yaml",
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
            spans = store.span_records(result.run_id)
        finally:
            store.close()
        if recorded.exists():
            live, live_spans = load_recorded_run(recorded)
            if (live.portfolio_name, live.as_of) == (record.portfolio_name, record.as_of):
                record, spans = live, live_spans
        timeline = build_timeline_chart(spans)
        summary = ai_summary(record.brief_markdown, spans)
        shared: dict[str, object] = {"version": __version__, "static_mode": True, "sub": ""}
        figures = load_dashboard(paths)
        rows, watch_error = load_watch_rows(paths)
        views = {
            ticker: view
            for ticker in dict.fromkeys(
                [row.ticker for row in figures.rows] + [row.ticker for row in rows]
            )
            if (view := load_stock(paths, ticker)) is not None
        }
        # Only these pages are written, so only these names are links.
        shared["stock_pages"] = views
        charts = load_charts(paths, stock_pages=views, static=True)
        # The lists of the example's last two sessions, so an earlier day is there to open.
        demo_day = date.fromisoformat(str(record.as_of)[:10])
        build_fixture_day(paths, demo_day - timedelta(days=1))
        suggestions = load_suggestions(paths, today=demo_day)
        demo_settings = StoredSettings()
        brief_html = render_brief_html(record.brief_markdown, stock_pages=views, static=True)

        def render(template: str, **context: object) -> str:
            return str(templates.env.get_template(template).render({**shared, **context}))

        # One dashboard page per period, so the chips work without a server.
        period_pages: dict[str, str] = {}
        for item in periods.PERIODS:
            if item.code == periods.DEFAULT:
                continue
            period_pages[f"index-{item.code}.html"] = render(
                "dashboard.html",
                title="Portfolio",
                nav="portfolio",
                figures=load_dashboard(paths, item.code),
                charts=load_charts(paths, item.code, stock_pages=views, static=True),
                performance=load_performance(paths, item.code),
                latest=record,
                summary=summary,
                brief_href="brief.html",
                periods=periods.PERIODS,
                default_period=periods.DEFAULT,
            )

        stock_pages = {
            stock_href(ticker, static=True): render(
                "stock.html",
                title=f"{view.ticker} indicators",
                nav="portfolio",
                stock=view,
                missing="",
            )
            for ticker, view in views.items()
        }

        # A copy, because the note is saved next to the listings.
        forest = ForestFiles(root / "forest")
        shutil.copytree(examples / "forest", forest.folder)
        asyncio.run(
            write_note(
                NoteConfig(
                    listings_path=forest.listings,
                    statistics_path=forest.statistics,
                    brochures_dir=forest.folder / "brochures",
                    db_path=forest.runs,
                    today=demo_day,
                )
            )
        )

        api_schema = create_import_api(paths).openapi()
        written = {
            "forest.html": render(
                "forest.html",
                title="Forest",
                nav="forest",
                view=load_forest_page(forest),
                error="",
            ),
            "index.html": render(
                "dashboard.html",
                title="Portfolio",
                nav="portfolio",
                figures=figures,
                charts=charts,
                performance=load_performance(paths),
                latest=record,
                summary=summary,
                brief_href="brief.html",
                periods=periods.PERIODS,
                default_period=periods.DEFAULT,
            ),
            "brief.html": render(
                "brief.html",
                title="Brief",
                nav="runs",
                record=record,
                brief_html=brief_html,
                sections=brief_sections(brief_html),
                chart=timeline,
                cost=record.cost_usd,
            ),
            "runs.html": render(
                "runs.html",
                title="Runs",
                nav="runs",
                runs=[record],
                chart=timeline,
            ),
            "watchlist.html": render(
                "watchlist.html",
                title="Watchlist",
                nav="watchlist",
                rows=rows,
                error=watch_error,
                suggestions=suggestions,
                theme_default="dark",
                csrf="",
            ),
            "settings.html": render(
                "settings.html",
                title="Settings",
                nav="settings",
                stored=demo_settings,
                benchmarks=BENCHMARKS,
                overrides={},
                api_key_set=False,
                error="",
                saved=False,
                theme_default="dark",
                csrf="",
            ),
            "api.html": render(
                "api.html",
                title="Import API",
                nav="settings",
                calls=describe(api_schema),
                keys=[],
                error="",
                deliveries=[],
            ),
            "openapi.json": json.dumps(api_schema, indent=1) + "\n",
            **stock_pages,
            **period_pages,
        }
    for name, text in written.items():
        (out / name).write_text(text, encoding="utf-8")
    styles = out / "static"
    styles.mkdir(exist_ok=True)
    shutil.copyfile(_STATIC / "app.css", styles / "app.css")
    shutil.copyfile(_STATIC / "theme.js", styles / "theme.js")
    shutil.copyfile(_STATIC / "chart.js", styles / "chart.js")
    shutil.copyfile(_STATIC / "info.js", styles / "info.js")
    return record.provider
