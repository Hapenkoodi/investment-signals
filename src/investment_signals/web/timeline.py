"""Turn SQLite spans into the rows the dashboard shows."""

from dataclasses import dataclass

from investment_signals.core.storage import SpanRecord

_LABELS = {
    "stage.load_portfolio": "Portfolio loaded",
    "stage.market_data": "Market data",
    "stage.tax": "Tax calculation",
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
    "guardrail.injection": "Rejected input",
    "guardrail.digit": "Figure rule",
    "memory.index": "Index",
    "storage.save": "Saved",
}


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


def _kind(name: str) -> str:
    for prefix in ("stage.", "agent.", "tool.", "guardrail."):
        if name.startswith(prefix):
            return prefix[:-1]
    return "other"


def _detail(record: SpanRecord) -> str:
    if record.name == "guardrail.injection":
        return record.attributes.get("document", "")
    if record.name == "guardrail.digit":
        return record.attributes.get("agent", "")
    if record.name.startswith("tool."):
        for key in ("ticker", "currency", "query"):
            if key in record.attributes:
                value = record.attributes[key]
                return value if len(value) <= 80 else value[:77] + "..."
    return ""
