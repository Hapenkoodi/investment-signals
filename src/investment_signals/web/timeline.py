"""Turn SQLite spans into the rows the dashboard shows."""

from dataclasses import dataclass

from investment_signals.core.storage import SpanRecord

_LABELS = {
    "stage.load_portfolio": "Portfolio loaded",
    "stage.market_data": "Market data",
    "stage.tax": "Tax calculation",
    "stage.company_feed": "Company dates and releases",
    "stage.retrieve": "Documents",
    "stage.commentaries": "Commentaries",
    "stage.coordinator": "Summary",
    "stage.assemble": "Brief assembled",
    "stage.persist": "Saved",
    "agent.data_analyst": "Data analyst",
    "agent.news_reader": "News reader",
    "agent.risk_analyst": "Risk analyst",
    "agent.tax_commentator": "Tax commentator",
    "agent.coordinator": "Coordinator",
    "tool.get_price_history": "Price history",
    "tool.get_fundamentals": "Fundamentals",
    "tool.get_fx_rate": "FX rate",
    "tool.get_policy_rate": "Policy rate",
    "tool.search_documents": "Search",
    "tool.fetch_feeds": "Company feeds",
    "guardrail.injection": "Rejected input",
    "guardrail.digit": "Figure rule",
    "guardrail.draft": "Draft rules",
    "memory.index": "Index",
    "storage.save": "Saved",
}


@dataclass(frozen=True)
class TimelineBar:
    """One stage or agent drawn against the run's clock."""

    label: str
    kind: str
    start: float
    width: float
    ms: int
    parallel: bool


@dataclass(frozen=True)
class ToolGroup:
    """Tool calls under one stage, collapsed to a single row."""

    summary: str
    details: tuple[str, ...]


@dataclass(frozen=True)
class TimelineChart:
    """Stages as bars, parallel agents on the same clock, tools collapsed."""

    bars: tuple[TimelineBar, ...]
    tools: tuple[ToolGroup, ...]
    markers: tuple[str, ...]
    total_ms: int


@dataclass(frozen=True)
class TimelineRow:
    """One span in the order it started."""

    label: str
    detail: str
    ms: int
    kind: str
    parallel: bool
    depth: int


def build_timeline(records: list[SpanRecord]) -> list[TimelineRow]:
    """Label spans. Agents under the commentary stage are marked parallel."""

    by_id = {record.span_id: record for record in records}
    rows: list[TimelineRow] = []
    for record in records:
        parent = by_id.get(record.parent_span_id or "")
        kind = _kind(record.name)
        parallel = (
            parent is not None
            and parent.name == "stage.commentaries"
            and record.name.startswith("agent.")
        )
        if parent is None:
            depth = 0
        elif parent.parent_span_id is None:
            depth = 1
        else:
            depth = 2
        rows.append(
            TimelineRow(
                label=_LABELS.get(record.name, record.name),
                detail=_detail(record),
                ms=max(0, (record.end_ns - record.start_ns) // 1_000_000),
                kind=kind,
                parallel=parallel,
                depth=depth,
            )
        )
    return rows


def build_timeline_chart(records: list[SpanRecord]) -> TimelineChart:
    """Turn spans into bars. A zero-length run still lists the stages."""

    if not records:
        return TimelineChart(bars=(), tools=(), markers=(), total_ms=0)
    origin = min(record.start_ns for record in records)
    finish = max(record.end_ns for record in records)
    total = max(finish - origin, 1)
    by_id = {record.span_id: record for record in records}
    bars: list[TimelineBar] = []
    tools: list[ToolGroup] = []
    markers: list[str] = []
    for record in records:
        if record.name == "guardrail.injection":
            document = record.attributes.get("document", "")
            label = "Rejected input" if not document else f"Rejected input · {document}"
            markers.append(label)
            continue
        if record.name.startswith("tool."):
            continue
        if not record.name.startswith(("stage.", "agent.")):
            continue
        parent = by_id.get(record.parent_span_id or "")
        parallel = (
            parent is not None
            and parent.name == "stage.commentaries"
            and record.name.startswith("agent.")
        )
        start = max(0, record.start_ns - origin) / total * 100
        width = max(record.end_ns - record.start_ns, 0) / total * 100
        bars.append(
            TimelineBar(
                label=_LABELS.get(record.name, record.name),
                kind="agent" if record.name.startswith("agent.") else "stage",
                start=start,
                width=width,
                ms=max(0, (record.end_ns - record.start_ns) // 1_000_000),
                parallel=parallel,
            )
        )
        children = [
            child
            for child in records
            if child.parent_span_id == record.span_id and child.name.startswith("tool.")
        ]
        if children and record.name.startswith("stage."):
            stage = _LABELS.get(record.name, record.name)
            count = len(children)
            noun = "tool call" if count == 1 else "tool calls"
            details = tuple(
                f"{_LABELS.get(child.name, child.name)} · {_detail(child)}".rstrip(" ·")
                for child in children
            )
            tools.append(ToolGroup(summary=f"{stage} · {count} {noun}", details=details))
    total_ms = max(0, (finish - origin) // 1_000_000)
    return TimelineChart(
        bars=tuple(bars),
        tools=tuple(tools),
        markers=tuple(markers),
        total_ms=total_ms,
    )


def _kind(name: str) -> str:
    for prefix in ("stage.", "agent.", "tool.", "guardrail."):
        if name.startswith(prefix):
            return prefix[:-1]
    return "other"


def _detail(record: SpanRecord) -> str:
    if record.name == "guardrail.injection":
        return record.attributes.get("document", "")
    if record.name in {"guardrail.digit", "guardrail.draft"}:
        return record.attributes.get("agent", "")
    if record.name.startswith("tool."):
        for key in ("ticker", "currency", "query"):
            if key in record.attributes:
                value = record.attributes[key]
                return value if len(value) <= 80 else value[:77] + "..."
    return ""
