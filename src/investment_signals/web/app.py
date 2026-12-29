"""FastAPI app for the local dashboard.

The process binds to 127.0.0.1. Portfolio files stay in the private folder.
"""

import contextlib
import html
import os
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from fi_tax import load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from investment_signals import __version__
from investment_signals.core.llm import poe_model_choices
from investment_signals.core.storage import RunRecord, RunStore, SpanRecord
from investment_signals.plugins.investing.alerts import AlertError, move_limits
from investment_signals.plugins.investing.benchmarks import BENCHMARKS
from investment_signals.plugins.investing.benchmarks import DEFAULT as DEFAULT_BENCHMARK
from investment_signals.plugins.investing.feeds import FeedError
from investment_signals.plugins.investing.import_preview import (
    commit_upload,
    preview_upload,
    reminder_due,
)
from investment_signals.plugins.investing.imports import BrokerImportError
from investment_signals.plugins.investing.lookthrough import format_weight_text, parse_weight_text
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.models import Holding
from investment_signals.plugins.investing.models import Portfolio as PortfolioModel
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.plugins.investing.security_store import RegisterError
from investment_signals.plugins.investing.suggestions import SuggestionError
from investment_signals.plugins.investing.targets import TargetError, move_target
from investment_signals.plugins.investing.watchlist import (
    WatchlistError,
    add_watch,
    add_watches,
    load_watchlist,
    remove_watch,
)
from investment_signals.settings import (
    SettingsError,
    StoredSettings,
    effective_settings,
    save_stored,
    try_stored,
)
from investment_signals.web.alerts import (
    WHOLE_LIMITS,
    crossed_count,
    load_alerts_page,
    save_alert_form,
)
from investment_signals.web.analysis_page import load_analysis
from investment_signals.web.api_keys import API_PREFIX, ApiGuard, ApiKeyError, load_keys
from investment_signals.web.calendar_page import (
    load_calendar_page,
    refresh_company_feeds,
    save_feed_form,
)
from investment_signals.web.charts import load_charts
from investment_signals.web.csrf import COOKIE, issue_token, matches
from investment_signals.web.data_quality import load_quality_page, mark, open_count, take_back
from investment_signals.web.figures import NAMES as FIGURE_NAMES
from investment_signals.web.figures import load_figure
from investment_signals.web.forest_page import add_forest_routes
from investment_signals.web.format import (
    account_label,
    action_label,
    instrument_label,
    money,
    share_count,
)
from investment_signals.web.gauges import load_gauges
from investment_signals.web.import_api import create_import_api, describe
from investment_signals.web.import_trades import load_deliveries, sent_by
from investment_signals.web.jobs import JobBook
from investment_signals.web.ledger import (
    FormError,
    HoldingForm,
    TradeForm,
    add_holding,
    append_trade,
    delete_holding,
    explain,
    update_cash,
    update_holding,
)
from investment_signals.web.links import StockPages, stock_href, stock_link
from investment_signals.web.login import COOKIE as SESSION_COOKIE
from investment_signals.web.login import Login, LoginGate, TooManyTries, safe_next, set_session
from investment_signals.web.mentions import cached_marks, load_mention
from investment_signals.web.paths import (
    WebPaths,
    alerts_path,
    api_keys_path,
    api_log_path,
    password_path,
    targets_path,
)
from investment_signals.web.performance import load_performance
from investment_signals.web.periods import DEFAULT as DEFAULT_PERIOD
from investment_signals.web.periods import PERIODS
from investment_signals.web.prices_page import load_prices_page
from investment_signals.web.pricing import (
    CombineError,
    PriceEntry,
    link_ticker,
    save_manual_prices,
)
from investment_signals.web.render import brief_sections, render_brief_html
from investment_signals.web.review_file import ReviewError, build_review
from investment_signals.web.sale_page import load_sale_page
from investment_signals.web.securities import (
    load_securities_page,
    load_security,
    register_of,
)
from investment_signals.web.snapshot import holdings_from_trades, load_dashboard
from investment_signals.web.stock import IndicatorRow, load_stock
from investment_signals.web.suggest_page import load_suggest_page
from investment_signals.web.suggestions import (
    load_suggestions,
    owned_tickers,
    suggested_tickers,
)
from investment_signals.web.summary import ai_summary
from investment_signals.web.targets_page import group_of, load_targets_page, save_target_form
from investment_signals.web.tax_page import load_tax_year
from investment_signals.web.timeline import build_timeline_chart
from investment_signals.web.watch import load_watch_rows

_ROOT = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_ROOT / "templates"))

# The fields of the two forms, with the choices a new row starts from.
_NEW_HOLDING = {
    "ticker": "",
    "name": "",
    "instrument": "stock",
    "account": "arvo-osuustili",
    "shares": "",
    "cost_basis_eur": "",
    "currency": "EUR",
    "isin": "",
    "price_eur": "",
    "price_date": "",
    "ongoing_charge_pct": "",
    "ongoing_charge_date": "",
    "sector_weights": "",
    "country_weights": "",
    "allocation_date": "",
    "annual_dividend": "",
    "dividend_date": "",
}
_HOLDING_FIELDS = tuple(_NEW_HOLDING)
_NEW_TRADE = {
    "trade_date": "",
    "ticker": "",
    "action": "buy",
    "account": "arvo-osuustili",
    "quantity": "",
    "unit_price": "",
    "gross_amount": "",
    "currency": "EUR",
    "fee": "0",
    "fx_rate_to_eur": "1",
}
# The rest of a long history is behind a link on the page.
_RECENT_TRADES = 25
# A password of the greatest length, the token, and the address to return to fit well in this.
_LOGIN_FORM_BYTES = 16 * 1024


def _whole(value: object) -> object:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return value
    if number.is_integer():
        return int(number)
    return value


def _when(value: object) -> object:
    """``2026-12-15T14:59:48.814212+00:00`` becomes ``15 Dec 2026, 14:59 UTC``."""

    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC)
    return f"{moment.day} {moment:%b %Y, %H:%M} UTC"


def _indicator_table(rows: object) -> str:
    """Render indicator rows. The values were already formatted by code."""

    if not isinstance(rows, tuple):
        return ""
    body = [
        '<div class="table-wrap"><table class="cards-on-narrow indicators">',
        '<colgroup><col class="ind"><col class="val">'
        '<col class="src"><col class="when"></colgroup>',
        '<thead><tr><th>Indicator</th><th class="num">Value</th>'
        '<th>Source</th><th class="when">Date</th></tr></thead>',
        "<tbody>",
    ]
    for row in rows:
        if not isinstance(row, IndicatorRow):
            continue
        tone = f" {html.escape(row.tone)}" if row.tone else ""
        detail = html.escape(row.detail, quote=True)
        title = f' title="{detail}"' if row.detail else ""
        body.append(
            "<tr>"
            f'<td data-label="">{html.escape(row.label)}</td>'
            f'<td class="num{tone}" data-label="Value"><span>{html.escape(row.value)}</span></td>'
            f'<td class="detail" data-label="Source">'
            f"<span{title}>{html.escape(row.source)}</span></td>"
            f'<td class="when" data-label="Date"><span>{html.escape(row.as_of)}</span></td>'
            "</tr>"
        )
    body.append("</tbody></table></div>")
    return Markup("".join(body))


templates.env.filters["whole"] = _whole
templates.env.filters["when"] = _when
templates.env.filters["share_count"] = share_count
templates.env.filters["indicator_table"] = _indicator_table
templates.env.filters["sent_by"] = sent_by
templates.env.globals["stock_link"] = stock_link
templates.env.globals["stock_href"] = stock_href


def create_app(paths: WebPaths, *, host: str | None = None) -> FastAPI:
    """Build the app around one set of local files.

    ``host`` is the address it will listen on. It decides whether a password is a must.
    """

    app = FastAPI(title="Investment Signals", version=__version__, openapi_url=None)
    login = Login(password_path(paths), host=host)
    app.add_middleware(LoginGate, login=login, api=ApiGuard(api_keys_path(paths)))
    app.mount("/static", StaticFiles(directory=str(_ROOT / "static")), name="static")
    import_api = create_import_api(paths)
    app.mount(API_PREFIX.rstrip("/"), import_api, name="api")
    app.state.pending_imports = {}
    jobs = JobBook(paths)
    app.state.jobs = jobs

    def page(request: Request, name: str, **context: Any) -> HTMLResponse:
        status = int(context.pop("status", 200))
        context.setdefault("version", __version__)
        context.setdefault("static_mode", False)
        context.setdefault("nav", "")
        context.setdefault("sub", "")
        context.setdefault("from_watchlist", "")
        context.setdefault("stock_pages", StockPages(paths))
        token, fresh = issue_token(request)
        context["csrf"] = token
        context.setdefault("theme_default", _theme(paths))
        response = templates.TemplateResponse(request, name, context, status_code=status)
        if fresh:
            response.set_cookie(COOKIE, token, httponly=True, samesite="lax", path="/")
        return response

    def _expired(request: Request) -> HTMLResponse:
        return page(request, "expired.html", status=403, title="Form expired")

    @app.exception_handler(StarletteHTTPException)
    async def failed_request(request: Request, exc: StarletteHTTPException) -> Response:
        # An address typed wrong gets a page with a way back, not a line of JSON.
        if exc.status_code == 404 and "text/html" in request.headers.get("accept", ""):
            return page(request, "missing.html", status=404, title="Not found")
        return await http_exception_handler(request, exc)

    def login_page(request: Request, target: str, error: str = "", status: int = 200) -> Response:
        return page(
            request,
            "login.html",
            status=status,
            title="Log in",
            bare=True,
            next=safe_next(target),
            has_password=login.has_password(),
            error=error,
        )

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request) -> Response:
        target = request.query_params.get("next", "/")
        if not login.is_on() or login.is_valid(request.cookies.get(SESSION_COOKIE, "")):
            return RedirectResponse(safe_next(target), status_code=303)
        return login_page(request, target)

    @app.post("/login")
    async def log_in(request: Request) -> Response:
        # The only form that is open to anyone, so its size is checked before it is read.
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > _LOGIN_FORM_BYTES:
            return Response(status_code=413)
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        target = safe_next(str(form.get("next", "/")))
        address = request.client.host if request.client else ""
        try:
            token = await run_in_threadpool(login.start, address, str(form.get("password", "")))
        except TooManyTries as exc:
            minutes = -(-exc.seconds // 60)
            message = f"Too many wrong passwords. Try again in {minutes} min."
            response = login_page(request, target, message, status=429)
            response.headers["Retry-After"] = str(exc.seconds)
            return response
        if token is None:
            return login_page(request, target, "Wrong password.", status=401)
        response = RedirectResponse(target, status_code=303)
        set_session(request, response, token)
        return response

    @app.post("/logout")
    async def log_out(request: Request) -> Response:
        if not matches(request, await request.form()):
            return _expired(request)
        login.end(request.cookies.get(SESSION_COOKIE, ""))
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request) -> HTMLResponse:
        period = request.query_params.get("period", "")
        figures = load_dashboard(paths, period)
        runs = _history(paths)
        refresh_company_feeds(paths)
        # Only a brief about this portfolio. An older brief of the fictional
        # example would otherwise sit above the owner's own figures.
        latest = next((run for run in runs if run.portfolio_name == figures.name), None)
        spans = _spans(paths, latest.id if latest else "")
        stored, _settings_error = try_stored(paths.settings_path)
        return page(
            request,
            "dashboard.html",
            title="Portfolio",
            nav="portfolio",
            sub="overview",
            figures=figures,
            charts=load_charts(paths, period, stock_pages=StockPages(paths)),
            performance=load_performance(paths, period),
            periods=PERIODS,
            default_period=DEFAULT_PERIOD,
            latest=latest,
            summary=ai_summary(latest.brief_markdown, spans) if latest else None,
            brief_href=f"/runs/{latest.id}" if latest else "",
            job=jobs.latest(),
            import_reminder=reminder_due(
                stored.last_nordnet_import,
                date.today(),
                enabled=stored.import_reminder,
            ),
            mention_marks=cached_marks(paths),
            crossed_limits=crossed_count(paths),
            gauges=load_gauges(paths),
            data_findings=open_count(paths),
        )

    @app.get("/tax", response_class=HTMLResponse)
    def tax_year(request: Request, year: int | None = None) -> HTMLResponse:
        view = load_tax_year(paths, year)
        return page(
            request,
            "tax.html",
            title=f"Tax {view.year}",
            nav="portfolio",
            sub="tax",
            tax=view,
        )

    @app.get("/tax/simulate", response_class=HTMLResponse)
    def simulate(request: Request) -> HTMLResponse:
        # A plain GET: the page calculates and stores nothing.
        view = load_sale_page(paths, request.query_params)
        return page(
            request,
            "sale.html",
            title="Simulate a sale",
            nav="portfolio",
            sub="tax",
            status=400 if view.error and view.asked else 200,
            sale=view,
        )

    @app.get("/tax/suggestions", response_class=HTMLResponse)
    def suggestions(request: Request) -> HTMLResponse:
        view = load_suggest_page(paths, request.query_params)
        return page(
            request,
            "suggest.html",
            title="Sale suggestions",
            nav="portfolio",
            sub="tax",
            status=400 if view.error else 200,
            view=view,
        )

    @app.get("/tax.csv")
    def tax_csv(year: int | None = None) -> Response:
        view = load_tax_year(paths, year)
        filename = f"form-9a-{view.year}.csv"
        return Response(
            content=view.csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/stocks/{ticker}", response_class=HTMLResponse)
    def stock_page(request: Request, ticker: str) -> HTMLResponse:
        refresh_company_feeds(paths)
        view = load_stock(paths, ticker)
        if view is None:
            return page(
                request,
                "stock.html",
                status=404,
                title="Not found",
                nav="portfolio",
                stock=None,
                missing=ticker.strip().upper(),
            )
        mention = load_mention(paths, view.ticker, view.name)
        return page(
            request,
            "stock.html",
            title=f"{view.ticker} indicators",
            mention=mention,
            nav="portfolio",
            stock=view,
            missing="",
        )

    @app.get("/holdings", response_class=HTMLResponse)
    def holdings(request: Request) -> HTMLResponse:
        prefill = request.query_params.get("prefill", "").strip()
        return page(
            request,
            "holdings.html",
            title="Holdings",
            nav="portfolio",
            sub="holdings",
            **_holding_context(paths, prefill=prefill),
        )

    @app.post("/holdings")
    async def create_holding(request: Request) -> Response:
        posted = await request.form()
        if not matches(request, posted):
            return _expired(request)
        origin = str(posted.get("from_watchlist", "")).strip()
        form, error = await _holding_form(request)
        if form is not None:
            try:
                add_holding(paths.portfolio_path, form)
            except FormError as exc:
                error = str(exc)
            else:
                if origin:
                    with contextlib.suppress(WatchlistError):
                        remove_watch(paths.watchlist_path, origin)
                return RedirectResponse("/holdings", status_code=303)
        context = _holding_context(paths)
        context["fields"] = _posted(posted, _HOLDING_FIELDS)
        context["from_watchlist"] = origin
        return page(
            request,
            "holdings.html",
            status=400,
            title="Holdings",
            nav="portfolio",
            sub="holdings",
            form_error=error or "Check the form.",
            **context,
        )

    @app.get("/holdings/{ticker}", response_class=HTMLResponse)
    def edit_holding(request: Request, ticker: str) -> HTMLResponse:
        current = _find(_portfolio_or_none(paths), ticker)
        if current is None:
            return page(request, "missing.html", status=404, title="Not found")
        return page(
            request,
            "holding_edit.html",
            title=current.ticker,
            nav="portfolio",
            sub="holdings",
            holding=current,
            fields=_holding_fields(current),
            error="",
        )

    @app.post("/holdings/{ticker}")
    async def save_holding(request: Request, ticker: str) -> Response:
        posted = await request.form()
        if not matches(request, posted):
            return _expired(request)
        form, error = await _holding_form(request)
        current = _find(_portfolio_or_none(paths), ticker)
        if current is None:
            return page(request, "missing.html", status=404, title="Not found")
        if form is not None:
            try:
                update_holding(paths.portfolio_path, ticker, form)
            except FormError as exc:
                error = str(exc)
            else:
                return RedirectResponse("/holdings", status_code=303)
        return page(
            request,
            "holding_edit.html",
            status=400,
            title=ticker,
            nav="portfolio",
            sub="holdings",
            holding=current,
            fields=_posted(posted, _HOLDING_FIELDS),
            error=error or "Check the form.",
        )

    @app.post("/holdings/{ticker}/delete")
    async def remove_holding(request: Request, ticker: str) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        try:
            delete_holding(paths.portfolio_path, ticker)
        except FormError:
            return RedirectResponse("/holdings?error=1", status_code=303)
        return RedirectResponse("/holdings", status_code=303)

    @app.post("/holdings/{ticker}/watch")
    async def move_holding_to_watchlist(request: Request, ticker: str) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        portfolio = _portfolio_or_none(paths)
        current = _find(portfolio, ticker) if portfolio else None
        if current is None or portfolio is None:
            return page(request, "missing.html", status=404, title="Not found")
        if len(portfolio.holdings) <= 1:
            return page(
                request,
                "holdings.html",
                status=400,
                title="Holdings",
                nav="portfolio",
                sub="holdings",
                error="The portfolio must keep at least one holding.",
                **_holding_context(paths),
            )
        try:
            add_watch(paths.watchlist_path, current.ticker, note=current.name)
            delete_holding(paths.portfolio_path, current.ticker)
        except (WatchlistError, FormError) as exc:
            return page(
                request,
                "holdings.html",
                status=400,
                title="Holdings",
                nav="portfolio",
                sub="holdings",
                error=str(exc),
                **_holding_context(paths),
            )
        return RedirectResponse("/watchlist", status_code=303)

    def prices_page(
        request: Request, error: str = "", status: int = 200, **typed: Any
    ) -> HTMLResponse:
        return page(
            request,
            "prices.html",
            status=status,
            title="Prices",
            nav="portfolio",
            sub="prices",
            view=load_prices_page(paths, **typed),
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/prices", response_class=HTMLResponse)
    def prices(request: Request) -> HTMLResponse:
        return prices_page(request)

    @app.post("/prices/link")
    async def link_price_ticker(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)

        def text(name: str) -> str:
            return str(form.get(name, "")).strip()

        try:
            linked = link_ticker(
                paths.portfolio_path,
                paths.transactions_path,
                text("key"),
                text("ticker"),
                text("currency"),
                name=text("name"),
                combine=text("combine") == "yes",
            )
        except (FormError, PortfolioError) as exc:
            return prices_page(
                request,
                f"{text('key')}: {exc}",
                400,
                link={
                    "key": text("key"),
                    "ticker": text("ticker"),
                    "currency": text("currency"),
                    "name": text("name"),
                },
                ask_combine=isinstance(exc, CombineError),
            )
        # The link itself is done. A file that cannot be read says so on its own page.
        with contextlib.suppress(TargetError):
            move_target(targets_path(paths), text("key"), linked)
        with contextlib.suppress(AlertError):
            move_limits(alerts_path(paths), text("key"), linked)
        return RedirectResponse("/prices?done=linked", status_code=303)

    @app.post("/prices")
    async def save_prices(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        columns = [[str(item) for item in form.getlist(name)] for name in ("key", "price", "day")]
        if len({len(column) for column in columns}) != 1:
            return prices_page(request, "The form was incomplete. Nothing was saved.", 400)
        entries = [
            PriceEntry(key=key, price=price, day=day)
            for key, price, day in zip(*columns, strict=True)
        ]
        try:
            changed = save_manual_prices(paths.portfolio_path, paths.transactions_path, entries)
        except (FormError, PortfolioError) as exc:
            return prices_page(request, str(exc), 400, entries=entries)
        return RedirectResponse(
            "/prices?done=saved" if changed else "/prices?done=same", status_code=303
        )

    def securities_page(request: Request, error: str = "", status: int = 200) -> HTMLResponse:
        return page(
            request,
            "securities.html",
            status=status,
            title="Securities",
            nav="portfolio",
            sub="securities",
            view=load_securities_page(paths),
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/securities", response_class=HTMLResponse)
    def securities(request: Request) -> HTMLResponse:
        return securities_page(request)

    @app.get("/securities/{number}", response_class=HTMLResponse)
    def security(request: Request, number: int) -> HTMLResponse:
        try:
            view = load_security(paths, number)
        except (PortfolioError, RegisterError) as exc:
            return securities_page(request, str(exc), 500)
        if view is None:
            raise StarletteHTTPException(status_code=404)
        return page(
            request,
            "security.html",
            title=view.title,
            nav="portfolio",
            sub="securities",
            view=view,
        )

    @app.post("/securities/decide")
    async def decide_security(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        left, right, verdict = (str(form.get(name, "")) for name in ("left", "right", "verdict"))
        try:
            await run_in_threadpool(register_of(paths).decide, left, right, verdict)
        except RegisterError as exc:
            return securities_page(request, str(exc), 400)
        return RedirectResponse("/securities?done=decided", status_code=303)

    @app.post("/securities/undo")
    async def undo_security_decision(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        number = str(form.get("decision", ""))
        try:
            await run_in_threadpool(
                register_of(paths).undo, int(number) if number.isdecimal() else 0
            )
        except RegisterError as exc:
            return securities_page(request, str(exc), 400)
        return RedirectResponse("/securities?done=undone", status_code=303)

    @app.get("/analysis", response_class=HTMLResponse)
    def analysis(request: Request) -> HTMLResponse:
        return page(
            request,
            "analysis.html",
            title="Analysis",
            nav="portfolio",
            sub="analysis",
            view=load_analysis(paths, request.query_params.get("period", "")),
            periods=PERIODS,
        )

    def data_page(request: Request, error: str = "", status: int = 200) -> HTMLResponse:
        return page(
            request,
            "data.html",
            status=status,
            title="Data",
            nav="portfolio",
            sub="data",
            view=load_quality_page(paths),
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/data", response_class=HTMLResponse)
    def data_quality(request: Request) -> HTMLResponse:
        return data_page(request)

    @app.post("/data/{action}")
    async def decide_finding(request: Request, action: str) -> Response:
        if action not in {"mark", "undo"}:
            raise StarletteHTTPException(status_code=404)
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        change = mark if action == "mark" else take_back
        try:
            await run_in_threadpool(change, paths, str(form.get("finding", "")))
        except (PortfolioError, ValueError) as exc:
            return data_page(request, str(exc), 400)
        return RedirectResponse(f"/data?done={action}", status_code=303)

    @app.get("/figures/{name}", response_class=HTMLResponse)
    def figure(request: Request, name: str) -> HTMLResponse:
        if name not in FIGURE_NAMES:
            raise StarletteHTTPException(status_code=404)
        view, error = None, ""
        try:
            view = load_figure(paths, name, request.query_params.get("period", ""))
        except (PortfolioError, MarketDataError, RiskError, TaxInputError, ValueError) as exc:
            error = str(exc)
        return page(
            request,
            "figure.html",
            title=FIGURE_NAMES[name],
            nav="portfolio",
            sub="overview",
            view=view,
            error=error,
        )

    def targets_page(
        request: Request,
        by: str,
        amount: str,
        error: str = "",
        typed: dict[str, str] | None = None,
    ) -> HTMLResponse:
        view = load_targets_page(paths, by, amount, typed=typed)
        return page(
            request,
            "targets.html",
            status=400 if error or view.amount_error else 200,
            title="Targets",
            nav="portfolio",
            sub="targets",
            view=view,
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/targets", response_class=HTMLResponse)
    def targets(request: Request, by: str = "", amount: str = "") -> HTMLResponse:
        # The sum is only in the address: the calculator stores nothing.
        return targets_page(request, by, amount)

    @app.get("/review.md")
    def review_file(request: Request, by: str = "", amount: str = "", euros: str = "") -> Response:
        try:
            text = build_review(paths, by=group_of(by), amount=amount, euros=euros == "yes")
        except ReviewError as exc:
            # The Targets page tells about a bad sum itself.
            shown = load_targets_page(paths, by, amount)
            told = shown.amount_error or shown.error
            return targets_page(request, by, amount, "" if told else str(exc))
        filename = f"portfolio-review-{date.today().isoformat()}.md"
        return Response(
            content=text,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/targets")
    async def save_target_weights(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        by = group_of(str(form.get("by", "")))
        amount = str(form.get("amount", "")).strip()
        keys = [str(item) for item in form.getlist("key")]
        values = [str(item) for item in form.getlist("target")]
        if len(keys) != len(values):
            return targets_page(request, by, amount, "The form was incomplete. Nothing was saved.")
        try:
            save_target_form(targets_path(paths), by, keys, values)
        except TargetError as exc:
            return targets_page(request, by, amount, str(exc), dict(zip(keys, values, strict=True)))
        query = urlencode({"by": by, "done": "saved"} | ({"amount": amount} if amount else {}))
        return RedirectResponse(f"/targets?{query}", status_code=303)

    def alerts_page(
        request: Request, error: str = "", typed: dict[tuple[str, str], str] | None = None
    ) -> HTMLResponse:
        return page(
            request,
            "alerts.html",
            status=400 if error else 200,
            title="Alerts",
            nav="portfolio",
            sub="alerts",
            view=load_alerts_page(paths, typed=typed),
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/alerts", response_class=HTMLResponse)
    def alerts(request: Request) -> HTMLResponse:
        return alerts_page(request)

    @app.post("/alerts")
    async def save_alerts(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        keys, weights, drops, watched, prices = (
            [str(item) for item in form.getlist(name)]
            for name in ("key", "weight", "drop", "watched", "price")
        )
        if not len(keys) == len(weights) == len(drops) or len(watched) != len(prices):
            return alerts_page(request, "The form was incomplete. Nothing was saved.")
        # A form without these fields leaves the saved limits as they are.
        whole = {key: str(form.get(f"whole_{key}", "")) for key, _title in WHOLE_LIMITS}
        sent = any(f"whole_{key}" in form for key in whole)
        try:
            save_alert_form(
                paths,
                list(zip(keys, weights, drops, strict=True)),
                list(zip(watched, prices, strict=True)),
                whole if sent else None,
            )
        except (AlertError, WatchlistError) as exc:
            typed = {("weight", key): text for key, text in zip(keys, weights, strict=True)}
            typed |= {("drop", key): text for key, text in zip(keys, drops, strict=True)}
            typed |= {("target", key): text for key, text in zip(watched, prices, strict=True)}
            typed |= {("whole", key): text for key, text in whole.items()}
            return alerts_page(request, str(exc), typed)
        return RedirectResponse("/alerts?done=saved", status_code=303)

    def calendar_page(
        request: Request, error: str = "", typed: dict[str, str] | None = None
    ) -> HTMLResponse:
        return page(
            request,
            "calendar.html",
            status=400 if error else 200,
            title="Calendar",
            nav="portfolio",
            sub="calendar",
            view=load_calendar_page(paths, typed=typed),
            error=error,
            done=request.query_params.get("done", ""),
        )

    @app.get("/calendar", response_class=HTMLResponse)
    def calendar(request: Request) -> HTMLResponse:
        refresh_company_feeds(paths)
        return calendar_page(request)

    @app.post("/calendar/feeds")
    async def save_feed_addresses(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        keys = [str(item) for item in form.getlist("key")]
        values = [str(item) for item in form.getlist("feed")]
        try:
            save_feed_form(paths, keys, values)
        except FeedError as exc:
            return calendar_page(request, str(exc), dict(zip(keys, values, strict=False)))
        # The page that opens next starts the refresh.
        return RedirectResponse("/calendar?done=saved", status_code=303)

    @app.post("/cash")
    async def save_cash(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        try:
            cash = float(str(form.get("cash_eur", "")).replace(",", ".").replace(" ", ""))
            update_cash(paths.portfolio_path, cash)
        except (FormError, ValueError):
            return RedirectResponse("/holdings?error=1", status_code=303)
        return RedirectResponse("/holdings", status_code=303)

    def transactions_page(request: Request, **context: Any) -> HTMLResponse:
        trades = _trades(paths)
        context.setdefault("fields", dict(_NEW_TRADE))
        return page(
            request,
            "transactions.html",
            title="Transactions",
            nav="portfolio",
            sub="transactions",
            trades=trades[:_RECENT_TRADES],
            older=trades[_RECENT_TRADES:],
            action_label=action_label,
            **context,
        )

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions(request: Request) -> HTMLResponse:
        imported = request.query_params.get("imported", "")
        notice = f"Imported {imported} transactions." if imported.isdigit() else ""
        return transactions_page(request, notice=notice)

    @app.post("/transactions")
    async def create_trade(request: Request) -> Response:
        raw = await request.form()
        if not matches(request, raw):
            return _expired(request)
        try:
            trade = TradeForm.model_validate(_trade_payload(raw))
            append_trade(paths.transactions_path, trade)
        except (ValidationError, FormError) as exc:
            message = explain(exc) if isinstance(exc, ValidationError) else str(exc)
            return transactions_page(
                request, status=400, trade_error=message, fields=_posted(raw, tuple(_NEW_TRADE))
            )
        return RedirectResponse("/transactions", status_code=303)

    @app.post("/transactions/import")
    @app.post("/import/preview")
    async def preview_import(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        upload = form.get("file")
        source = str(form.get("source", "auto")).strip() or "auto"
        transfer_cost = str(form.get("transfer_cost", "none")).strip() or "none"
        raw = await upload.read() if upload is not None and not isinstance(upload, str) else b""
        try:
            preview = preview_upload(
                raw,
                source=source,
                portfolio_path=paths.portfolio_path,
                transactions_path=paths.transactions_path,
                transfer_cost=transfer_cost,
            )
        except BrokerImportError as exc:
            return transactions_page(request, status=400, import_error=str(exc))
        pending_id = uuid.uuid4().hex
        pending = app.state.pending_imports
        pending[pending_id] = {
            "raw": raw,
            "source": preview.source,
            "transfer_cost": preview.transfer_cost,
        }
        return page(
            request,
            "import_preview.html",
            title="Import preview",
            nav="portfolio",
            sub="transactions",
            preview=preview,
            pending_id=pending_id,
            action_label=action_label,
            error="",
        )

    @app.post("/import/confirm")
    async def confirm_import(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        pending_id = str(form.get("pending", ""))
        held = app.state.pending_imports.get(pending_id)
        if held is None:
            return transactions_page(
                request,
                status=400,
                import_error="The preview expired. Choose the file again.",
            )
        replace = str(form.get("replace", "")).lower() in {"true", "on", "1"}
        try:
            preview = preview_upload(
                held["raw"],
                source=held["source"],
                portfolio_path=paths.portfolio_path,
                transactions_path=paths.transactions_path,
                transfer_cost=held["transfer_cost"],
            )
            if preview.needs_replace and not replace:
                return page(
                    request,
                    "import_preview.html",
                    status=400,
                    title="Import preview",
                    nav="portfolio",
                    sub="transactions",
                    preview=preview,
                    pending_id=pending_id,
                    action_label=action_label,
                    error=(
                        "The Nordnet export is the full history. "
                        "Confirm that it replaces the current transactions."
                    ),
                )
            imported = commit_upload(
                held["raw"],
                source=held["source"],
                portfolio_path=paths.portfolio_path,
                transactions_path=paths.transactions_path,
                replace=replace,
                transfer_cost=held["transfer_cost"],
            )
        except BrokerImportError as exc:
            return transactions_page(request, status=400, import_error=str(exc))
        app.state.pending_imports.pop(pending_id, None)
        stored, _message = try_stored(paths.settings_path)
        save_stored(
            paths.settings_path,
            stored.model_copy(update={"last_nordnet_import": date.today()}),
        )
        return RedirectResponse(f"/transactions?imported={imported}", status_code=303)

    def watchlist_page(request: Request, error: str = "", **context: Any) -> HTMLResponse:
        rows, problem = load_watch_rows(paths)
        return page(
            request,
            "watchlist.html",
            title="Watchlist",
            nav="watchlist",
            rows=rows,
            error=error or problem,
            mention_marks=cached_marks(paths),
            suggestions=load_suggestions(paths),
            **context,
        )

    @app.get("/watchlist", response_class=HTMLResponse)
    def watchlist(request: Request) -> HTMLResponse:
        return watchlist_page(request, message=_added_message(request))

    @app.post("/watchlist")
    async def create_watch(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        ticker = str(form.get("ticker", ""))
        note = str(form.get("note", ""))
        raw_target = str(form.get("target_price", "")).strip().replace(",", ".").replace(" ", "")
        try:
            target = float(raw_target) if raw_target else None
            add_watch(paths.watchlist_path, ticker, note=note, target_price=target)
        except (WatchlistError, ValueError) as exc:
            return watchlist_page(request, str(exc), status=400)
        return RedirectResponse("/watchlist", status_code=303)

    @app.post("/watchlist/suggestions")
    async def add_suggestions(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        chosen = [str(value).strip().upper() for value in form.getlist("ticker")]
        try:
            if not chosen:
                raise WatchlistError("Select at least one suggestion first.")
            if not set(chosen) <= suggested_tickers(paths):
                raise WatchlistError("Only names on a saved suggestion list can be added here.")
            added, skipped = add_watches(paths.watchlist_path, chosen, owned=owned_tickers(paths))
        except (WatchlistError, SuggestionError) as exc:
            return watchlist_page(request, str(exc), status=400)
        return RedirectResponse(
            f"/watchlist?added={len(added)}&followed={len(skipped)}", status_code=303
        )

    @app.post("/watchlist/{ticker}/delete")
    async def delete_watch(request: Request, ticker: str) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        try:
            remove_watch(paths.watchlist_path, ticker)
        except WatchlistError as exc:
            return watchlist_page(request, str(exc), status=400)
        return RedirectResponse("/watchlist", status_code=303)

    add_forest_routes(app, paths, page, _expired)

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request) -> HTMLResponse:
        context = _settings_context(paths)
        context["saved"] = request.query_params.get("saved") == "1"
        context["login_on"] = login.is_on()
        return page(request, "settings.html", title="Settings", nav="settings", **context)

    @app.post("/settings")
    async def save_settings(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        try:
            stored = _settings_from_form(form, paths)
            save_stored(paths.settings_path, stored)
        except (SettingsError, ValidationError, ValueError) as exc:
            message = explain(exc) if isinstance(exc, ValidationError) else str(exc)
            context = _settings_context(paths)
            context["error"] = message
            context["saved"] = False
            context["login_on"] = login.is_on()
            return page(
                request,
                "settings.html",
                status=400,
                title="Settings",
                nav="settings",
                **context,
            )
        return RedirectResponse("/settings?saved=1", status_code=303)

    @app.get("/settings/api", response_class=HTMLResponse)
    def api_page(request: Request) -> HTMLResponse:
        keys, error = [], ""
        try:
            keys = load_keys(api_keys_path(paths))
        except ApiKeyError as exc:
            error = str(exc)
        return page(
            request,
            "api.html",
            title="Import API",
            nav="settings",
            calls=describe(import_api.openapi()),
            keys=keys,
            error=error,
            deliveries=load_deliveries(api_log_path(paths))[:20],
        )

    @app.get("/settings/api/openapi.json")
    def api_schema() -> JSONResponse:
        return JSONResponse(import_api.openapi())

    @app.get("/runs", response_class=HTMLResponse)
    def runs(request: Request) -> HTMLResponse:
        history = _history(paths)
        latest = history[0] if history else None
        return page(
            request,
            "runs.html",
            title="Runs",
            nav="runs",
            sub="list",
            runs=history,
            chart=build_timeline_chart(_spans(paths, latest.id if latest else "")),
        )

    @app.get("/runs/new", response_class=HTMLResponse)
    def new_run(request: Request) -> HTMLResponse:
        return page(
            request,
            "run_new.html",
            title="New run",
            nav="runs",
            sub="new",
            poe_ready=jobs.poe_ready(),
            poe_models=_poe_names(paths),
            poe_model=_poe_default(paths),
            provider=_default_provider(paths, jobs.poe_ready()),
            market=_market_label(paths),
            busy=jobs.busy(),
            error="",
        )

    @app.post("/runs")
    async def start_run(request: Request) -> Response:
        form = await request.form()
        if not matches(request, form):
            return _expired(request)
        provider = str(form.get("provider", "fake"))
        selected = str(form.get("model", "")).strip()
        typed = str(form.get("model_name", "")).strip()
        chosen = typed or selected
        try:
            job = jobs.start(provider, chosen)
        except ValueError as exc:
            return page(
                request,
                "run_new.html",
                status=400,
                title="New run",
                nav="runs",
                sub="new",
                poe_ready=jobs.poe_ready(),
                poe_models=_poe_names(paths),
                poe_model=_poe_default(paths),
                provider=_default_provider(paths, jobs.poe_ready()),
                market=_market_label(paths),
                busy=jobs.busy(),
                error=str(exc),
            )
        return RedirectResponse(f"/runs/jobs/{job.id}", status_code=303)

    @app.get("/runs/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str) -> HTMLResponse:
        job = jobs.get(job_id)
        if job is None:
            return page(request, "missing.html", status=404, title="Not found")
        template = "job_status.html" if _wants_partial(request) else "job.html"
        if request.query_params.get("view") == "note":
            template = "job_note.html"
        return page(request, template, title="Run", nav="runs", job=job)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def brief_page(request: Request, run_id: str) -> HTMLResponse:
        store = RunStore(paths.db_path)
        try:
            record = store.get(run_id)
            spans = store.span_records(run_id)
        except KeyError:
            store.close()
            return page(request, "missing.html", status=404, title="Not found")
        store.close()
        brief_html = render_brief_html(record.brief_markdown, stock_pages=StockPages(paths))
        return page(
            request,
            "brief.html",
            title="Brief",
            nav="runs",
            record=record,
            brief_html=brief_html,
            sections=brief_sections(brief_html),
            chart=build_timeline_chart(spans),
            cost=record.cost_usd,
        )

    return app


def _spans(paths: WebPaths, run_id: str) -> list[SpanRecord]:
    if not run_id or not paths.db_path.exists():
        return []
    store = RunStore(paths.db_path)
    try:
        return list(store.span_records(run_id))
    except KeyError:
        return []
    finally:
        store.close()


def _history(paths: WebPaths) -> list[RunRecord]:
    if not paths.db_path.exists():
        return []
    store = RunStore(paths.db_path)
    try:
        return store.list_runs()
    finally:
        store.close()


def _holding_context(paths: WebPaths, prefill: str = "") -> dict[str, Any]:
    portfolio = _portfolio_or_none(paths)
    holdings: list[Holding] = []
    cash = 0.0
    if portfolio is not None:
        holdings = list(portfolio.holdings)
        cash = portfolio.cash_eur
    fields, origin = _prefill(paths, prefill)
    return {
        "differences": _differences(paths, portfolio),
        "from_trades": holdings_from_trades(paths),
        "portfolio": portfolio,
        "holdings": holdings,
        "cash": cash,
        "fields": fields,
        "from_watchlist": origin,
        "money": money,
        "account_label": account_label,
        "instrument_label": instrument_label,
    }


def _differences(paths: WebPaths, portfolio: PortfolioModel | None) -> list[str]:
    """Where the trades and the portfolio file disagree, or why they cannot be compared."""

    from investment_signals.plugins.investing.positions import read_trades, reconcile

    trades = read_trades(paths.transactions_path)
    if portfolio is None or not trades:
        return []
    try:
        # A holding with no trades at all is usually held elsewhere. reconcile lists it.
        return [
            item.describe()
            for item in reconcile(portfolio, trades)
            if item.kind != "only_portfolio"
        ]
    except TaxInputError as exc:
        return [f"The trades could not be read as lots: {exc}"]


def _portfolio_or_none(paths: WebPaths) -> PortfolioModel | None:
    from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio

    try:
        return load_portfolio(paths.portfolio_path)
    except PortfolioError:
        return None


def _find(portfolio: PortfolioModel | None, ticker: str) -> Holding | None:
    if portfolio is None:
        return None
    key = ticker.strip().upper()
    for holding in portfolio.holdings:
        if holding.ticker == key:
            return holding
    return None


def _holding_fields(holding: Holding) -> dict[str, str]:
    """A saved holding as the text its form shows."""

    def text(value: object) -> str:
        if value is None:
            return ""
        return value.isoformat() if isinstance(value, date) else str(_whole(value))

    fields = {name: text(getattr(holding, name)) for name in _HOLDING_FIELDS}
    fields["sector_weights"] = format_weight_text(holding.sector_weights)
    fields["country_weights"] = format_weight_text(holding.country_weights)
    return fields


def _posted(form: Any, names: tuple[str, ...]) -> dict[str, str]:
    """What was typed, so a mistake in one field does not empty the others."""

    return {name: str(form.get(name, "")) for name in names}


async def _holding_form(request: Request) -> tuple[HoldingForm | None, str]:
    raw = await request.form()
    try:
        shares = float(str(raw.get("shares", "")).replace(",", ".").replace(" ", ""))
        cost = float(str(raw.get("cost_basis_eur", "")).replace(",", ".").replace(" ", ""))
        price_text = str(raw.get("price_eur", "")).strip().replace(",", ".").replace(" ", "")
        price = float(price_text) if price_text else None
        day_text = str(raw.get("price_date", "")).strip()
        charge_text = (
            str(raw.get("ongoing_charge_pct", "")).strip().replace(",", ".").replace(" ", "")
        )
        charge = float(charge_text) if charge_text else None
        charge_day = str(raw.get("ongoing_charge_date", "")).strip()
        sector_text = str(raw.get("sector_weights", "")).strip()
        country_text = str(raw.get("country_weights", "")).strip()
        sector_weights = parse_weight_text(sector_text) if sector_text else ()
        country_weights = parse_weight_text(country_text, sectors=False) if country_text else ()
        if sector_text and sector_weights is None:
            return None, "A sector split is names and percents that add up to about 100."
        if country_text and country_weights is None:
            return None, "A country split is names and percents that add up to about 100."
        allocation_day = str(raw.get("allocation_date", "")).strip()
        dividend_text = (
            str(raw.get("annual_dividend", "")).strip().replace(",", ".").replace(" ", "")
        )
        dividend = float(dividend_text) if dividend_text else None
        dividend_day = str(raw.get("dividend_date", "")).strip()
        form = HoldingForm.model_validate(
            {
                "ticker": raw.get("ticker", ""),
                "name": raw.get("name", ""),
                "shares": shares,
                "currency": raw.get("currency", ""),
                "cost_basis_eur": cost,
                "account": raw.get("account", ""),
                "instrument": raw.get("instrument", "stock"),
                "isin": raw.get("isin", ""),
                "price_eur": price,
                "price_date": day_text or None,
                "ongoing_charge_pct": charge,
                "ongoing_charge_date": charge_day or None,
                "sector_weights": sector_weights or (),
                "country_weights": country_weights or (),
                "allocation_date": allocation_day or None,
                "annual_dividend": dividend,
                "dividend_date": dividend_day or None,
            }
        )
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            return None, explain(exc)
        return None, "Quantity and cost basis are numbers."
    return form, ""


def _trade_payload(raw: object) -> dict[str, object]:
    def text(name: str) -> str:
        value = raw.get(name, "")  # type: ignore[attr-defined]
        return "" if value is None else str(value).strip()

    def decimal(name: str) -> str | None:
        value = text(name).replace(" ", "").replace(",", ".")
        return value or None

    return {
        "trade_date": text("trade_date"),
        "ticker": text("ticker"),
        "action": text("action"),
        "account": text("account"),
        "quantity": decimal("quantity") or "0",
        "unit_price": decimal("unit_price"),
        "gross_amount": decimal("gross_amount"),
        "currency": text("currency"),
        "fee": decimal("fee") or "0",
        "fx_rate_to_eur": decimal("fx_rate_to_eur") or "1",
    }


def _trades(paths: WebPaths) -> list[Transaction]:
    if not paths.transactions_path.exists():
        return []
    try:
        trades = load_transactions(paths.transactions_path)
    except TaxInputError:
        return []
    # Newest first. Of one day, the row added last comes first.
    return sorted(reversed(trades), key=lambda trade: trade.trade_date, reverse=True)


def _added_message(request: Request) -> str:
    """The result of adding suggestions, from the counts in the redirect."""

    def count(name: str) -> int:
        raw = request.query_params.get(name, "")
        return int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 4 else 0

    added, followed = count("added"), count("followed")
    parts: list[str] = []
    if added:
        parts.append(f"Added {added} {'name' if added == 1 else 'names'} to the watchlist.")
    if followed:
        parts.append(f"{followed} already followed, so not added again.")
    return " ".join(parts)


def _wants_partial(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _settings_context(paths: WebPaths) -> dict[str, Any]:
    stored, message = try_stored(paths.settings_path)
    try:
        resolved = effective_settings(stored)
    except SettingsError as exc:
        return {
            "stored": stored,
            "overrides": {},
            "api_key_set": bool(os.getenv("POE_API_KEY", "").strip()),
            "error": message or str(exc),
            "saved": False,
            "benchmarks": BENCHMARKS,
        }
    return {
        "stored": stored,
        "overrides": resolved.overrides,
        "api_key_set": resolved.api_key_set,
        "error": message,
        "saved": False,
        "benchmarks": BENCHMARKS,
    }


def _settings_from_form(form: Any, paths: WebPaths) -> StoredSettings:
    raw_limit = str(form.get("monthly_point_limit", "")).strip()
    limit = int(raw_limit) if raw_limit else None
    return StoredSettings.model_validate(
        {
            "brief_provider": form.get("brief_provider", "auto"),
            "brief_on_start": str(form.get("brief_on_start", "true")).lower() == "true",
            "poe_model": form.get("poe_model", ""),
            "poe_models": form.get("poe_models", ""),
            "monthly_point_limit": limit,
            "reasoning_effort": form.get("reasoning_effort", "low"),
            "web_search": str(form.get("web_search", "")).lower() == "true",
            "market": form.get("market", "fixture"),
            "include_watchlist": str(form.get("include_watchlist", "")).lower() == "true",
            "company_feed": str(form.get("company_feed", "true")).lower() == "true",
            "holdings_from_transactions": str(form.get("holdings_from_transactions", "")).lower()
            == "true",
            "theme": form.get("theme", "dark"),
            "base_currency": form.get("base_currency", "EUR"),
            "benchmark": form.get("benchmark", DEFAULT_BENCHMARK),
            "import_reminder": str(form.get("import_reminder", "")).lower() == "true",
            "last_nordnet_import": _last_import(paths),
            "mention_trend_source": form.get("mention_trend_source", "none"),
            "dashboard_url": form.get("dashboard_url", ""),
        }
    )


def _last_import(paths: WebPaths) -> date | None:
    stored, _message = try_stored(paths.settings_path)
    return stored.last_nordnet_import


def _resolved(paths: WebPaths) -> Any:
    stored, _message = try_stored(paths.settings_path)
    try:
        return effective_settings(stored)
    except SettingsError:
        return None


def _theme(paths: WebPaths) -> str:
    resolved = _resolved(paths)
    return resolved.theme if resolved is not None else "dark"


def _poe_names(paths: WebPaths) -> list[str]:
    stored, _message = try_stored(paths.settings_path)
    return poe_model_choices(stored_models=stored.poe_models, stored_model=stored.poe_model)


def _poe_default(paths: WebPaths) -> str:
    names = _poe_names(paths)
    return names[0] if names else ""


def _default_provider(paths: WebPaths, poe_ready: bool) -> str:
    resolved = _resolved(paths)
    provider = resolved.provider if resolved is not None else "fake"
    if provider == "poe" and not poe_ready:
        return "fake"
    return str(provider)


def _market_label(paths: WebPaths) -> str:
    resolved = _resolved(paths)
    return resolved.market if resolved is not None else "fixture"


def _prefill(paths: WebPaths, ticker: str) -> tuple[dict[str, str], str]:
    token = ticker.strip().upper()
    if not token:
        return dict(_NEW_HOLDING), ""
    try:
        items = load_watchlist(paths.watchlist_path)
    except WatchlistError:
        return dict(_NEW_HOLDING), ""
    match = next((item for item in items if item.ticker == token), None)
    if match is None:
        return dict(_NEW_HOLDING), ""
    name = match.ticker
    try:
        from investment_signals.plugins.investing.watchlist import WatchItem, quote_watchlist
        from investment_signals.web.snapshot import open_market

        quoted = quote_watchlist(
            [WatchItem(ticker=match.ticker, note=match.note, target_price=match.target_price)],
            open_market(paths),
        )
        if quoted and quoted[0].name:
            name = quoted[0].name
    except WatchlistError:
        name = match.ticker
    return {**_NEW_HOLDING, "ticker": match.ticker, "name": name}, match.ticker
