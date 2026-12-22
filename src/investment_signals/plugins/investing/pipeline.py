"""The weekly brief, as orchestrator stages.

Market data and risk run in code, through the tool registry. Three commentary
agents then run concurrently, and the coordinator writes the summary. The
assembler stitches the markdown. The model never supplies a figure.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from investment_signals.core.guardrails import accept_or_replace, injection_phrase, strip_figures
from investment_signals.core.interfaces import TextCompleter, VectorStore
from investment_signals.core.llm import (
    OutputError,
    ScriptLibrary,
    build_completer,
    interpret,
    resolve_provider,
)
from investment_signals.core.memory import LanceVectorStore, chunk_text, read_text_file
from investment_signals.core.observability import CostLog, Tracer, build_exporter
from investment_signals.core.orchestrator import Orchestrator, Stage
from investment_signals.core.poe_usage import PoeCapError, enforce_monthly_point_cap
from investment_signals.core.storage import RunRecord, RunStore
from investment_signals.core.tools import Tool, ToolError, ToolRegistry
from investment_signals.plugins.investing.agents import (
    COORDINATOR_SYSTEM,
    DATA_SYSTEM,
    FALLBACK_COORDINATOR,
    FALLBACK_SECTION,
    NEWS_SYSTEM,
    RISK_SYSTEM,
    TAX_SYSTEM,
    WATCHLIST_SYSTEM,
    script_library,
)
from investment_signals.plugins.investing.brief import render_brief
from investment_signals.plugins.investing.company_feed import (
    CompanyFeed,
    CompanyRelease,
    build_company_feed,
    read_feeds,
)
from investment_signals.plugins.investing.feed_fetch import refresh_feeds
from investment_signals.plugins.investing.feeds import FeedError, SavedFeed, load_feeds
from investment_signals.plugins.investing.instruments import grouping_sector
from investment_signals.plugins.investing.lookthrough import portfolio_exposure
from investment_signals.plugins.investing.manual_prices import (
    blank_fundamentals,
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError, build_market
from investment_signals.plugins.investing.models import (
    Bar,
    CoordinatorDraft,
    Fundamentals,
    FxBar,
    Holding,
    PolicyRate,
    Portfolio,
    RiskReport,
    SectionCommentary,
)
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.price_store import PriceStore
from investment_signals.plugins.investing.risk import RiskError, compute_risk, situation_notes
from investment_signals.plugins.investing.tax_view import (
    TaxView,
    build_tax_view,
    tax_situation_notes,
)
from investment_signals.plugins.investing.watchlist import (
    WatchItem,
    WatchlistError,
    WatchSnapshot,
    load_watchlist,
    quote_watchlist,
)

logger = logging.getLogger(__name__)
_DOCUMENT_SUFFIXES = {".md", ".txt", ".markdown", ".pdf"}


class BriefError(RuntimeError):
    """The brief could not be assembled."""


@dataclass(frozen=True)
class BriefConfig:
    """Inputs for one brief. Paths are explicit so tests stay off the network."""

    portfolio_path: Path
    provider: str = "fake"
    market: str = "fixture"
    market_dir: Path = Path("examples/market")
    news_dir: Path | None = None
    reports_dir: Path | None = None
    transactions_path: Path | None = None
    db_path: Path = Path("data/private/signals.db")
    model: str | None = None
    include_watchlist: bool = False
    # Dates and releases of the companies. Off uses only the owner's own files.
    company_feed: bool = True
    # Feed addresses. None is ``feeds.yaml`` next to the portfolio.
    feeds_path: Path | None = None
    holdings_from_transactions: bool = False
    watchlist_path: Path | None = None
    web_search: bool | None = None
    reasoning_effort: str | None = None
    point_limit: int | None = None


@dataclass
class BriefResult:
    """The markdown brief plus the run's cost and trace."""

    markdown: str
    run_id: str
    provider: str
    model: str
    cost: CostLog
    trace: dict[str, object]
    rejected_documents: list[str]
    guardrail_notes: list[str]


@dataclass
class _State:
    config: BriefConfig
    provider: str
    portfolio: Portfolio | None = None
    risk: RiskReport | None = None
    fundamentals: list[Fundamentals] = field(default_factory=list)
    policy: PolicyRate | None = None
    tax: TaxView | None = None
    excerpts: list[tuple[str, str]] = field(default_factory=list)
    company_feed: CompanyFeed | None = None
    rejected: list[str] = field(default_factory=list)
    data_notes: SectionCommentary | None = None
    risk_notes: SectionCommentary | None = None
    news_notes: SectionCommentary | None = None
    tax_notes: SectionCommentary | None = None
    coordinator: CoordinatorDraft | None = None
    guardrail_notes: list[str] = field(default_factory=list)
    skipped_tickers: list[str] = field(default_factory=list)
    watch_rows: list[WatchSnapshot] = field(default_factory=list)
    watch_notes: SectionCommentary | None = None
    markdown: str = ""
    run_id: str = ""
    model_name: str = ""


async def run_brief(
    config: BriefConfig,
    scripts: ScriptLibrary | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> BriefResult:
    """Run the investing pipeline and persist the run."""

    provider = resolve_provider(config.provider)
    if provider == "poe":
        try:
            enforce_monthly_point_cap(file_limit=config.point_limit)
        except PoeCapError as exc:
            raise BriefError(str(exc)) from exc
    market = build_market(config.market, config.market_dir)
    library = scripts if scripts is not None else script_library()
    completer = build_completer(
        provider,
        library if provider == "fake" else None,
        model=config.model,
        web_search=config.web_search,
        reasoning_effort=config.reasoning_effort,
    )
    tracer = Tracer()
    cost = CostLog()
    vectors = LanceVectorStore(config.db_path.with_name(config.db_path.stem + ".lance"))
    runs = RunStore(config.db_path)
    registry = _registry(market, vectors)
    state = _State(config=config, provider=provider)
    try:
        stages = _stages(
            state=state,
            market=market,
            completer=completer,
            cost=cost,
            registry=registry,
            vectors=vectors,
            runs=runs,
            tracer=tracer,
        )
        await Orchestrator(tracer).run(stages, on_stage=on_stage)
    finally:
        vectors.close()
        runs.close()
    if not state.markdown or not state.run_id:
        raise BriefError("the pipeline finished without a brief")
    trace = tracer.to_dict()
    try:
        build_exporter().export(trace)
    except Exception:
        logger.warning("trace export failed", exc_info=True)
    return BriefResult(
        markdown=state.markdown,
        run_id=state.run_id,
        provider=provider,
        model=state.model_name or provider,
        cost=cost,
        trace=trace,
        rejected_documents=list(state.rejected),
        guardrail_notes=list(state.guardrail_notes),
    )


def _stages(
    *,
    state: _State,
    market: MarketData,
    completer: TextCompleter,
    cost: CostLog,
    registry: ToolRegistry,
    vectors: VectorStore,
    runs: RunStore,
    tracer: Tracer,
) -> list[Stage]:
    async def load() -> None:
        try:
            state.portfolio = load_portfolio(state.config.portfolio_path)
        except PortfolioError as exc:
            raise BriefError(str(exc)) from exc
        if state.config.holdings_from_transactions:
            from fi_tax.errors import TaxInputError
            from investment_signals.plugins.investing.positions import (
                from_transactions,
                read_trades,
            )

            try:
                state.portfolio = from_transactions(
                    state.portfolio, read_trades(state.config.transactions_path)
                )
            except TaxInputError as exc:
                raise BriefError(f"holdings from transactions: {exc}") from exc

    async def market_data() -> None:
        portfolio = _require_portfolio(state)
        prices: dict[str, list[Bar]] = {}
        fx: dict[str, list[FxBar]] = {}
        fundamentals: list[Fundamentals] = []
        priced: list[Holding] = []
        skipped: list[str] = []
        euro_marks: dict[str, float] = {}
        book = load_manual_prices(manual_prices_path(state.config.portfolio_path))
        mark_as_of = None
        for holding in portfolio.holdings:
            history = None
            mark = None
            try:
                history = _call(tracer, registry, "get_price_history", ticker=holding.ticker)
            except BriefError:
                marked = euro_mark(holding, book)
                if marked is None:
                    mark = None
                else:
                    mark_as_of = marked[0]
                    mark = marked[1]
            if history is None and mark is None:
                skipped.append(holding.ticker)
                continue
            if holding.currency != "EUR" and history is not None and holding.currency not in fx:
                try:
                    fx[holding.currency] = _call(
                        tracer, registry, "get_fx_rate", currency=holding.currency
                    )
                except BriefError:
                    skipped.append(holding.ticker)
                    continue
            try:
                fund = _call(tracer, registry, "get_fundamentals", ticker=holding.ticker)
            except BriefError:
                fund = blank_fundamentals(holding.ticker)
            if holding.instrument in {"etf", "fund"} and (
                not fund.sector or fund.sector == "Unknown"
            ):
                fund = blank_fundamentals(holding.ticker)
            fundamentals.append(fund)
            priced.append(holding)
            if history is not None:
                prices[holding.ticker] = history
            elif mark is not None:
                euro_marks[holding.ticker] = mark
        policy = _call(tracer, registry, "get_policy_rate")
        if not priced:
            missing = ", ".join(skipped) or "none"
            raise BriefError(f"no priced holdings in the market adapter ({missing})")
        covered = Portfolio(
            name=portfolio.name,
            base_currency=portfolio.base_currency,
            cash_eur=portfolio.cash_eur,
            holdings=priced,
        )
        sectors = {
            holding.ticker: grouping_sector(holding.instrument, fund.sector)
            for holding, fund in zip(priced, fundamentals, strict=True)
        }
        try:
            state.risk = compute_risk(
                covered,
                prices,
                fx,
                sectors,
                euro_marks=euro_marks,
                mark_as_of=mark_as_of,
                missing=skipped,
            )
            exposure = portfolio_exposure(state.risk.holdings, priced, sectors, market)
            state.risk = compute_risk(
                covered,
                prices,
                fx,
                sectors,
                euro_marks=euro_marks,
                mark_as_of=mark_as_of,
                missing=skipped,
                sector_weights=list(exposure.sectors),
                country_weights=list(exposure.countries),
            )
        except RiskError as exc:
            raise BriefError(str(exc)) from exc
        state.fundamentals = fundamentals
        state.policy = policy
        state.skipped_tickers = skipped

    async def tax_stage() -> None:
        from fi_tax import calculate_taxes, load_transactions
        from fi_tax.errors import TaxInputError

        risk = _require_risk(state)
        report = None
        if state.config.transactions_path is not None:
            try:
                report = calculate_taxes(load_transactions(state.config.transactions_path))
            except TaxInputError as exc:
                raise BriefError(str(exc)) from exc
        state.tax = build_tax_view(
            as_of=risk.as_of,
            holdings=risk.holdings,
            report=report,
            extra_warnings=_holding_warnings(state.portfolio),
        )

    async def company_feed() -> None:
        names, funds = _followed(state, market)
        path = state.config.feeds_path or state.config.portfolio_path.parent / "feeds.yaml"
        store_path = state.config.db_path.parent / "prices.sqlite"
        live = state.config.market != "fixture"
        feeds: dict[str, SavedFeed] = {}
        problem = ""
        try:
            if live:
                addresses = {
                    ticker: address
                    for ticker, address in load_feeds(path).items()
                    if ticker in names
                }
                if addresses:
                    with tracer.span("tool.fetch_feeds", feeds=str(len(addresses))):
                        await asyncio.to_thread(refresh_feeds, PriceStore(store_path), addresses)
            feeds = read_feeds(state.config.market, state.config.market_dir, store_path, path)
        except FeedError as exc:
            # The rest of the brief does not need the feeds.
            problem = str(exc)
        found = build_company_feed(
            names,
            market,
            feeds,
            date.today() if live else _require_risk(state).as_of,
            funds=funds,
            problem=problem,
        )
        for ticker in found.dropped:
            with tracer.span("guardrail.injection", document=f"{ticker} company feed"):
                logger.warning("dropped a release from the feed of %s", ticker)
            state.rejected.append(f"{ticker} company feed")
        state.company_feed = found

    async def retrieve() -> None:
        portfolio = _require_portfolio(state)
        documents = _load_documents(state.config.news_dir) + _load_documents(
            state.config.reports_dir
        )
        kept: list[tuple[str, str]] = []
        for name, text in documents:
            phrase = injection_phrase(text)
            if phrase is not None:
                state.rejected.append(name)
                with tracer.span("guardrail.injection", document=name, phrase=phrase):
                    logger.warning("dropped %s because it contained %r", name, phrase)
                continue
            kept.append((name, text))
        state.rejected.sort()
        chunks = [chunk for name, text in kept for chunk in chunk_text(name, text)]
        with tracer.span("memory.index", documents=str(len(kept))):
            vectors.clear()
            vectors.add(chunks)
        query = " ".join(holding.name for holding in portfolio.holdings) + " portfolio weekly"
        hits = _call(tracer, registry, "search_documents", query=query, k=4)
        state.excerpts = [(hit.source, _excerpt(hit.text)) for hit in hits]

    async def commentaries() -> None:
        agents = [_data_agent(), _news_agent(), _risk_agent(), _tax_agent()]
        if state.config.include_watchlist:
            state.watch_rows = quote_watchlist(_watch_items(state), market)
            agents.append(_watch_agent())
        await asyncio.gather(*agents)

    async def _watch_agent() -> None:
        with tracer.span("agent.watchlist_reader"):
            state.watch_notes = await _comment(
                completer,
                cost,
                tracer,
                agent_id="watchlist_reader",
                system=WATCHLIST_SYSTEM,
                user=_watch_prompt(state),
            )

    async def _data_agent() -> None:
        with tracer.span("agent.data_analyst"):
            state.data_notes = await _comment(
                completer,
                cost,
                tracer,
                agent_id="data_analyst",
                system=DATA_SYSTEM,
                user=_data_prompt(state),
            )

    async def _news_agent() -> None:
        agent_id = "news_reader" if state.excerpts or _releases(state) else "news_reader:empty"
        with tracer.span("agent.news_reader"):
            state.news_notes = await _comment(
                completer,
                cost,
                tracer,
                agent_id=agent_id,
                system=NEWS_SYSTEM,
                user=_news_prompt(state),
            )

    async def _risk_agent() -> None:
        with tracer.span("agent.risk_analyst"):
            state.risk_notes = await _comment(
                completer,
                cost,
                tracer,
                agent_id="risk_analyst",
                system=RISK_SYSTEM,
                user=_risk_prompt(state),
            )

    async def _tax_agent() -> None:
        with tracer.span("agent.tax_commentator"):
            state.tax_notes = await _comment(
                completer,
                cost,
                tracer,
                agent_id="tax_commentator",
                system=TAX_SYSTEM,
                user=_tax_prompt(state),
            )

    async def coordinate() -> None:
        with tracer.span("agent.coordinator"):
            state.coordinator = await _coordinate(completer, cost, tracer, state)

    async def assemble() -> None:
        risk = state.risk
        policy = state.policy
        if (
            risk is None
            or policy is None
            or state.data_notes is None
            or state.risk_notes is None
            or state.news_notes is None
            or state.tax_notes is None
            or state.tax is None
            or state.coordinator is None
            or state.portfolio is None
        ):
            raise BriefError("a stage finished without its output")
        state.markdown = render_brief(
            portfolio_name=state.portfolio.name,
            provider=state.provider,
            market_source=market.source,
            risk=risk,
            fundamentals=state.fundamentals,
            policy=policy,
            data_notes=state.data_notes,
            risk_notes=state.risk_notes,
            news_notes=state.news_notes,
            tax_notes=state.tax_notes,
            tax=state.tax,
            coordinator=state.coordinator,
            excerpts=state.excerpts,
            skipped_tickers=state.skipped_tickers,
            rejected_documents=state.rejected,
            guardrail_notes=state.guardrail_notes,
            watchlist=state.watch_rows if state.config.include_watchlist else None,
            watch_notes=state.watch_notes if state.config.include_watchlist else None,
            company_feed=state.company_feed,
        )

    async def persist() -> None:
        portfolio = _require_portfolio(state)
        risk = state.risk
        if risk is None or not state.markdown:
            raise BriefError("nothing to persist")
        state.run_id = uuid.uuid4().hex
        reported = cost.events[-1].model if cost.events else state.provider
        state.model_name = state.config.model or reported
        record = RunRecord(
            id=state.run_id,
            created_at=datetime.now(UTC).isoformat(),
            plugin="investing",
            provider=state.provider,
            model=state.model_name,
            portfolio_name=portfolio.name,
            as_of=risk.as_of.isoformat(),
            status="ok",
            input_tokens=cost.input_tokens,
            output_tokens=cost.output_tokens,
            cost_usd=str(cost.cost_usd),
            brief_markdown=state.markdown,
        )
        with tracer.span("storage.save"):
            runs.save(record, tracer, cost)

    stages = [
        Stage("load_portfolio", load),
        Stage("market_data", market_data),
        Stage("tax", tax_stage),
        Stage("retrieve", retrieve),
        Stage("commentaries", commentaries),
        Stage("coordinator", coordinate),
        Stage("assemble", assemble),
        Stage("persist", persist),
    ]
    if state.config.company_feed:
        stages.insert(3, Stage("company_feed", company_feed))
    return stages


def _registry(market: MarketData, vectors: VectorStore) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        Tool(
            "get_price_history",
            "Daily closes for one ticker from the market adapter.",
            lambda ticker: market.history(str(ticker)),
        )
    )
    registry.register(
        Tool(
            "get_fundamentals",
            "Fundamentals for one ticker from the market adapter.",
            lambda ticker: market.fundamentals(str(ticker)),
        )
    )
    registry.register(
        Tool(
            "get_fx_rate",
            "Euros per unit of a foreign currency.",
            lambda currency: market.fx(str(currency)),
        )
    )
    registry.register(
        Tool(
            "get_policy_rate",
            "The reference policy rate, or an unavailable rate.",
            lambda: market.policy_rate(),
        )
    )
    registry.register(
        Tool(
            "search_documents",
            "Nearest stored chunks for a query.",
            lambda query, k: vectors.query(str(query), int(k)),
        )
    )
    return registry


def _call(tracer: Tracer, registry: ToolRegistry, name: str, **kwargs: object) -> Any:
    attributes = {key: str(value) for key, value in kwargs.items()}
    with tracer.span(f"tool.{name}", **attributes):
        try:
            return registry.invoke(name, **kwargs)
        except (MarketDataError, ToolError) as exc:
            raise BriefError(str(exc)) from exc


async def _comment(
    completer: TextCompleter,
    cost: CostLog,
    tracer: Tracer,
    *,
    agent_id: str,
    system: str,
    user: str,
) -> SectionCommentary:
    async def produce(instruction: str) -> SectionCommentary:
        try:
            draft, event = await interpret(
                completer,
                agent_id=agent_id,
                system=system,
                user=f"{user}\n{instruction}",
                output_type=SectionCommentary,
            )
        except OutputError as exc:
            raise BriefError(f"{agent_id} did not return valid commentary: {exc}") from exc
        cost.add(event)
        return draft

    draft, status = await accept_or_replace(produce, FALLBACK_SECTION)
    if status == "replaced":
        with tracer.span("guardrail.digit", agent=agent_id, status=status):
            logger.warning("replaced %s commentary because it contained a figure", agent_id)
    return draft


async def _coordinate(
    completer: TextCompleter,
    cost: CostLog,
    tracer: Tracer,
    state: _State,
) -> CoordinatorDraft:
    async def produce(instruction: str) -> CoordinatorDraft:
        try:
            draft, event = await interpret(
                completer,
                agent_id="coordinator",
                system=COORDINATOR_SYSTEM,
                user=f"{_coordinator_prompt(state)}\n{instruction}",
                output_type=CoordinatorDraft,
            )
        except OutputError as exc:
            raise BriefError(f"coordinator did not return a valid draft: {exc}") from exc
        cost.add(event)
        return draft

    draft, status = await accept_or_replace(produce, FALLBACK_COORDINATOR)
    if status != "accepted":
        state.guardrail_notes.append(f"coordinator draft status: {status}.")
        with tracer.span("guardrail.digit", agent="coordinator", status=status):
            logger.warning("replaced coordinator draft because it contained a figure")
    return draft


def _data_prompt(state: _State) -> str:
    portfolio = _require_portfolio(state)
    risk = _require_risk(state)
    names = ", ".join(holding.name for holding in portfolio.holdings)
    lines = [f"Companies: {names}", "Situation:"]
    lines.extend(situation_notes(risk))
    lines.append("Write a headline and two short paragraphs.")
    return "\n".join(lines)


def _risk_prompt(state: _State) -> str:
    risk = _require_risk(state)
    lines = ["Situation:"]
    lines.extend(situation_notes(risk))
    lines.append("Alert codes: " + ", ".join(alert.code for alert in risk.alerts))
    lines.append("Write a headline and two short paragraphs.")
    return "\n".join(lines)


def _tax_prompt(state: _State) -> str:
    if state.tax is None:
        raise BriefError("tax was not computed")
    lines = ["Situation:"]
    lines.extend(tax_situation_notes(state.tax))
    lines.append("Write a headline and two short paragraphs.")
    return "\n".join(lines)


def _news_prompt(state: _State) -> str:
    releases = _releases(state)
    if not state.excerpts and not releases:
        return "DOCUMENT_STATE: empty\nNo source documents were indexed."
    lines = ["DOCUMENT_STATE: ready", "Sources:"]
    for source, text in state.excerpts:
        lines.append(f"- {source}: {strip_figures(text)}")
    for row in releases:
        words = strip_figures(f"{row.release.title}. {row.release.summary}")
        lines.append(f"- Release of {row.name}: {words}")
    lines.append("Write a headline and two short paragraphs about the background only.")
    return "\n".join(lines)


def _releases(state: _State) -> tuple[CompanyRelease, ...]:
    return state.company_feed.releases if state.company_feed is not None else ()


def _followed(state: _State, market: MarketData) -> tuple[dict[str, str], set[str]]:
    """Names by ticker, and which of them are funds. The watchlist only when a brief has it."""

    holdings = _require_portfolio(state).holdings
    names = {item.ticker.upper(): item.name or item.ticker for item in holdings}
    funds = {item.ticker.upper() for item in holdings if item.instrument in {"etf", "fund"}}
    if state.config.include_watchlist:
        for item in _watch_items(state):
            if item.ticker.upper() not in names:
                known = market.fundamentals(item.ticker).name
                names[item.ticker.upper()] = known or item.ticker
    return names, funds


def _watch_items(state: _State) -> list[WatchItem]:
    path = state.config.watchlist_path or state.config.portfolio_path.parent / "watchlist.yaml"
    try:
        return load_watchlist(path)
    except WatchlistError as exc:
        raise BriefError(str(exc)) from exc


def _watch_prompt(state: _State) -> str:
    if not state.watch_rows:
        return "The watchlist is empty. Write a headline and two short paragraphs."
    names = ", ".join(row.ticker for row in state.watch_rows)
    return (
        "The watchlist table was computed in code for these tickers: "
        f"{names}. Do not restate any figure. "
        "Write a headline and two short paragraphs."
    )


def _coordinator_prompt(state: _State) -> str:
    risk = _require_risk(state)
    notes = [
        state.data_notes.headline if state.data_notes else "",
        state.risk_notes.headline if state.risk_notes else "",
        state.news_notes.headline if state.news_notes else "",
        state.tax_notes.headline if state.tax_notes else "",
    ]
    alerts = ", ".join(f"{alert.severity} {alert.code}" for alert in risk.alerts) or "none"
    lines = ["Agent headlines:"]
    lines.extend(f"- {note}" for note in notes if note)
    lines.append(f"Alert codes: {alerts}")
    lines.extend(situation_notes(risk))
    lines.append("Write a headline, a short summary, and a reading order.")
    return "\n".join(lines)


def _holding_warnings(portfolio: Portfolio | None) -> list[str]:
    from fi_tax.models import is_equity_savings_account

    if portfolio is None:
        return []
    warnings: list[str] = []
    for holding in portfolio.holdings:
        if holding.instrument not in {"etf", "fund"}:
            continue
        if not is_equity_savings_account(holding.account):
            continue
        kind = "ETF" if holding.instrument == "etf" else "fund"
        warnings.append(
            f"{holding.ticker} is recorded as a {kind} on an equity savings account. "
            "That account may hold only listed shares, not fund units or ETFs."
        )
    return warnings


def _load_documents(directory: Path | None) -> list[tuple[str, str]]:
    if directory is None:
        return []
    if not directory.exists():
        raise BriefError(f"document directory does not exist: {directory}")
    documents: list[tuple[str, str]] = []
    paths = [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in _DOCUMENT_SUFFIXES
    ]
    for path in sorted(paths, key=lambda item: item.name):
        documents.append((path.name, read_text_file(path)))
    return documents


def _excerpt(text: str) -> str:
    # Drop Markdown heading and emphasis marks. In a blockquote, "# Title" would
    # render as a page-size heading.
    plain = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    plain = re.sub(r"[*_`]{1,3}", "", plain)
    collapsed = re.sub(r"\s+", " ", plain).strip()
    if len(collapsed) <= 400:
        return collapsed
    return collapsed[:397].rstrip() + "..."


def _require_portfolio(state: _State) -> Portfolio:
    if state.portfolio is None:
        raise BriefError("portfolio was not loaded")
    return state.portfolio


def _require_risk(state: _State) -> RiskReport:
    if state.risk is None:
        raise BriefError("risk was not computed")
    return state.risk
