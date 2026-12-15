"""FastAPI app for the local dashboard.

The process binds to 127.0.0.1. Portfolio files stay in the private folder.
"""

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from fi_tax import load_transactions
from fi_tax.errors import TaxInputError
from investment_signals import __version__
from investment_signals.core.llm import poe_model_choices
from investment_signals.core.storage import RunRecord, RunStore
from investment_signals.plugins.investing.imports import BrokerImportError, import_broker_text
from investment_signals.plugins.investing.models import Holding
from investment_signals.plugins.investing.models import Portfolio as PortfolioModel
from investment_signals.web.charts import load_charts
from investment_signals.web.format import account_label, action_label, instrument_label, money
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
from investment_signals.web.paths import WebPaths
from investment_signals.web.render import render_brief_html
from investment_signals.web.snapshot import load_dashboard
from investment_signals.web.timeline import build_timeline

_ROOT = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_ROOT / "templates"))


def _whole(value: object) -> object:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return value
    if number.is_integer():
        return int(number)
    return value


templates.env.filters["whole"] = _whole


def create_app(paths: WebPaths) -> FastAPI:
    """Build the app around one set of local files."""

    app = FastAPI(title="Investment Signals", version=__version__, docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(_ROOT / "static")), name="static")
    jobs = JobBook(paths)

    def page(request: Request, name: str, **context: Any) -> HTMLResponse:
        status = int(context.pop("status", 200))
        context.setdefault("version", __version__)
        context.setdefault("static_mode", False)
        context.setdefault("nav", "")
        context.setdefault("sub", "")
        return templates.TemplateResponse(request, name, context, status_code=status)

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request) -> HTMLResponse:
        figures = load_dashboard(paths)
        runs = _history(paths)
        latest = runs[0] if runs else None
        return page(
            request,
            "dashboard.html",
            title="Portfolio",
            nav="portfolio",
            sub="overview",
            figures=figures,
            charts=load_charts(paths),
            latest=latest,
            brief_href=f"/runs/{latest.id}" if latest else "",
        )

    @app.get("/holdings", response_class=HTMLResponse)
    def holdings(request: Request) -> HTMLResponse:
        return page(
            request,
            "holdings.html",
            title="Holdings",
            nav="portfolio",
            sub="holdings",
            error="",
            **_holding_context(paths),
        )

    @app.post("/holdings")
    async def create_holding(request: Request) -> Response:
        form, error = await _holding_form(request)
        if error or form is None:
            return page(
                request,
                "holdings.html",
                status=400,
                title="Holdings",
                nav="portfolio",
                sub="holdings",
                error=error or "Check the form.",
                **_holding_context(paths),
            )
        try:
            add_holding(paths.portfolio_path, form)
        except FormError as exc:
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
        return RedirectResponse("/holdings", status_code=303)

    @app.get("/holdings/{ticker}", response_class=HTMLResponse)
    def edit_holding(request: Request, ticker: str) -> HTMLResponse:
        portfolio = _portfolio_or_none(paths)
        current = _find(portfolio, ticker) if portfolio else None
        if current is None or portfolio is None:
            return page(request, "missing.html", status=404, title="Not found")
        return page(
            request,
            "holding_edit.html",
            title=current.ticker,
            nav="portfolio",
            sub="holdings",
            holding=current,
            cash=portfolio.cash_eur,
            error="",
        )

    @app.post("/holdings/{ticker}")
    async def save_holding(request: Request, ticker: str) -> Response:
        form, error = await _holding_form(request)
        portfolio = _portfolio_or_none(paths)
        current = _find(portfolio, ticker) if portfolio else None
        if current is None or portfolio is None:
            return page(request, "missing.html", status=404, title="Not found")
        if error or form is None:
            return page(
                request,
                "holding_edit.html",
                status=400,
                title=ticker,
                nav="portfolio",
                sub="holdings",
                holding=current,
                cash=portfolio.cash_eur,
                error=error or "Check the form.",
            )
        try:
            update_holding(paths.portfolio_path, ticker, form)
        except FormError as exc:
            return page(
                request,
                "holding_edit.html",
                status=400,
                title=ticker,
                nav="portfolio",
                sub="holdings",
                holding=current,
                cash=portfolio.cash_eur,
                error=str(exc),
            )
        return RedirectResponse("/holdings", status_code=303)

    @app.post("/holdings/{ticker}/delete")
    def remove_holding(ticker: str) -> RedirectResponse:
        try:
            delete_holding(paths.portfolio_path, ticker)
        except FormError:
            return RedirectResponse("/holdings?error=1", status_code=303)
        return RedirectResponse("/holdings", status_code=303)

    @app.post("/cash")
    async def save_cash(request: Request) -> RedirectResponse:
        form = await request.form()
        try:
            cash = float(str(form.get("cash_eur", "")).replace(",", ".").replace(" ", ""))
            update_cash(paths.portfolio_path, cash)
        except (FormError, ValueError):
            return RedirectResponse("/holdings?error=1", status_code=303)
        return RedirectResponse("/holdings", status_code=303)

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions(request: Request) -> HTMLResponse:
        imported = request.query_params.get("imported", "")
        notice = f"Imported {imported} transactions." if imported.isdigit() else ""
        return page(
            request,
            "transactions.html",
            title="Transactions",
            nav="portfolio",
            sub="transactions",
            trades=_trades(paths),
            error="",
            notice=notice,
            action_label=action_label,
        )

    @app.post("/transactions")
    async def create_trade(request: Request) -> Response:
        raw = await request.form()
        try:
            trade = TradeForm.model_validate(_trade_payload(raw))
            append_trade(paths.transactions_path, trade)
        except ValidationError as exc:
            return page(
                request,
                "transactions.html",
                status=400,
                title="Transactions",
                nav="portfolio",
                sub="transactions",
                trades=_trades(paths),
                error=explain(exc),
                action_label=action_label,
            )
        except FormError as exc:
            return page(
                request,
                "transactions.html",
                status=400,
                title="Transactions",
                nav="portfolio",
                sub="transactions",
                trades=_trades(paths),
                error=str(exc),
                action_label=action_label,
            )
        return RedirectResponse("/transactions", status_code=303)

    @app.post("/transactions/import")
    async def import_transactions(request: Request) -> Response:
        form = await request.form()
        upload = form.get("file")
        source = str(form.get("source", "")).strip()
        raw = await upload.read() if upload is not None and not isinstance(upload, str) else b""
        try:
            text = raw.decode("utf-8-sig")
            result = import_broker_text(
                source,
                text,
                paths.portfolio_path,
                paths.transactions_path,
            )
        except (BrokerImportError, UnicodeDecodeError) as exc:
            return page(
                request,
                "transactions.html",
                status=400,
                title="Transactions",
                nav="portfolio",
                sub="transactions",
                trades=_trades(paths),
                error=str(exc),
                notice="",
                action_label=action_label,
            )
        return RedirectResponse(f"/transactions?imported={result.imported}", status_code=303)

    @app.get("/watchlist", response_class=HTMLResponse)
    def watchlist(request: Request) -> HTMLResponse:
        return page(request, "watchlist.html", title="Watchlist", nav="watchlist")

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request) -> HTMLResponse:
        return page(request, "settings.html", title="Settings", nav="settings")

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
            timeline=_timeline(paths, latest.id if latest else ""),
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
            poe_models=poe_model_choices(),
            busy=jobs.busy(),
            error="",
        )

    @app.post("/runs")
    async def start_run(request: Request) -> Response:
        form = await request.form()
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
                poe_models=poe_model_choices(),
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
        return page(request, template, title="Run", nav="runs", job=job)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def brief_page(request: Request, run_id: str) -> HTMLResponse:
        store = RunStore(paths.db_path)
        try:
            record = store.get(run_id)
            timeline = build_timeline(store.span_records(run_id))
        except KeyError:
            store.close()
            return page(request, "missing.html", status=404, title="Not found")
        store.close()
        return page(
            request,
            "brief.html",
            title="Brief",
            nav="runs",
            record=record,
            brief_html=render_brief_html(record.brief_markdown),
            timeline=timeline,
            cost=record.cost_usd,
        )

    return app


def _timeline(paths: WebPaths, run_id: str) -> list[object]:
    if not run_id or not paths.db_path.exists():
        return []
    store = RunStore(paths.db_path)
    try:
        return list(build_timeline(store.span_records(run_id)))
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


def _holding_context(paths: WebPaths) -> dict[str, Any]:
    portfolio = _portfolio_or_none(paths)
    holdings: list[Holding] = []
    cash = 0.0
    if portfolio is not None:
        holdings = list(portfolio.holdings)
        cash = portfolio.cash_eur
    return {
        "portfolio": portfolio,
        "holdings": holdings,
        "cash": cash,
        "money": money,
        "account_label": account_label,
        "instrument_label": instrument_label,
    }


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


async def _holding_form(request: Request) -> tuple[HoldingForm | None, str]:
    raw = await request.form()
    try:
        shares = float(str(raw.get("shares", "")).replace(",", ".").replace(" ", ""))
        cost = float(str(raw.get("cost_basis_eur", "")).replace(",", ".").replace(" ", ""))
        price_text = str(raw.get("price_eur", "")).strip().replace(",", ".").replace(" ", "")
        price = float(price_text) if price_text else None
        day_text = str(raw.get("price_date", "")).strip()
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


def _trades(paths: WebPaths) -> list[object]:
    if not paths.transactions_path.exists():
        return []
    try:
        return list(load_transactions(paths.transactions_path))
    except TaxInputError:
        return []


def _wants_partial(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"
