"""Turn SQLite spans into the rows the dashboard shows."""

from dataclasses import dataclass

from investment_signals.core.storage import SpanRecord

_LABELS = {
    "stage.load_portfolio": "Salkku luettu",
    "stage.market_data": "Markkinadata",
    "stage.tax": "Verolaskenta",
    "stage.retrieve": "Asiakirjat",
    "stage.commentaries": "Kommentit",
    "stage.coordinator": "Yhteenveto",
    "stage.assemble": "Katsaus koottu",
    "stage.persist": "Tallennus",
    "agent.data_analyst": "Data-analyytikko",
    "agent.news_reader": "Uutisten lukija",
    "agent.risk_analyst": "Riskianalyytikko",
    "agent.tax_commentator": "Verokommentaattori",
    "agent.coordinator": "Koordinaattori",
    "tool.get_price_history": "Hintahistoria",
    "tool.get_fundamentals": "Perustiedot",
    "tool.get_fx_rate": "Valuuttakurssi",
    "tool.get_policy_rate": "Ohjauskorko",
    "tool.search_documents": "Haku",
    "guardrail.injection": "Torjuttu syöte",
    "guardrail.digit": "Numeroton sääntö",
    "memory.index": "Hakemisto",
    "storage.save": "Tallennus",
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
