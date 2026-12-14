"""Trace spans and a per-run token and cost log.

Spans follow the OpenTelemetry field names closely enough to export later:
trace id, span id, parent, start and end in unix nanoseconds, and attributes.
Langfuse is optional. SQLite always keeps the trace.

Prices for Poe are planning estimates in USD per million tokens. The fake
provider is priced at zero. A provider-reported cost wins over the table.
"""

import logging
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from investment_signals.core.interfaces import Completion, SpanExporter

logger = logging.getLogger(__name__)
_current_span: ContextVar[str | None] = ContextVar("investment_signals_span", default=None)


@dataclass
class Span:
    """One timed operation inside a run."""

    name: str
    span_id: str
    parent_span_id: str | None
    start_ns: int
    end_ns: int | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass
class UsageEvent:
    """Tokens and cost for one agent call, summed across validation retries."""

    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    estimated_tokens: bool
    cost_source: str


@dataclass
class CostLog:
    """Every model call in one run."""

    events: list[UsageEvent] = field(default_factory=list)

    def add(self, event: UsageEvent) -> None:
        self.events.append(event)

    @property
    def input_tokens(self) -> int:
        return sum(event.input_tokens for event in self.events)

    @property
    def output_tokens(self) -> int:
        return sum(event.output_tokens for event in self.events)

    @property
    def cost_usd(self) -> Decimal:
        return sum((event.cost_usd for event in self.events), Decimal("0"))


class Tracer:
    """In-process tracer for a single run."""

    def __init__(self) -> None:
        self.trace_id = uuid.uuid4().hex
        self.spans: list[Span] = []

    @contextmanager
    def span(self, name: str, **attributes: object) -> Iterator[Span]:
        span = Span(
            name=name,
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=_current_span.get(),
            start_ns=time.time_ns(),
            attributes={key: str(value) for key, value in attributes.items()},
        )
        self.spans.append(span)
        token = _current_span.set(span.span_id)
        try:
            yield span
        finally:
            span.end_ns = time.time_ns()
            _current_span.reset(token)

    def to_dict(self) -> dict[str, object]:
        return {
            "trace_id": self.trace_id,
            "spans": [
                {
                    "trace_id": self.trace_id,
                    "span_id": span.span_id,
                    "parent_span_id": span.parent_span_id,
                    "name": span.name,
                    "start_time_unix_nano": span.start_ns,
                    "end_time_unix_nano": span.end_ns,
                    "attributes": span.attributes,
                }
                for span in self.spans
            ],
        }


def price_usage(agent: str, completions: list[Completion]) -> UsageEvent:
    """Sum a call and its retries into one cost-log row."""

    model = completions[-1].model_name if completions else "unknown"
    input_tokens = sum(item.input_tokens for item in completions)
    output_tokens = sum(item.output_tokens for item in completions)
    estimated = False
    if input_tokens == 0 and output_tokens == 0 and completions:
        input_tokens = sum(max(1, item.prompt_chars // 4) for item in completions)
        output_tokens = sum(max(1, item.output_chars // 4) for item in completions)
        estimated = True
    reported = [item.provider_cost_usd for item in completions if item.provider_cost_usd]
    if reported:
        cost = sum((Decimal(item) for item in reported), Decimal("0"))
        source = "provider"
    else:
        input_price, output_price = _price_card(model)
        cost = (
            Decimal(input_tokens) * input_price + Decimal(output_tokens) * output_price
        ) / Decimal(1_000_000)
        source = "price_table"
    return UsageEvent(
        agent=agent,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost.quantize(Decimal("0.000001")),
        estimated_tokens=estimated,
        cost_source=source,
    )


class NullExporter:
    """Drops the trace. SQLite still stores it."""

    def export(self, trace: dict[str, object]) -> None:
        del trace


class MemoryExporter:
    """Keeps traces in memory. Used by tests and by local debugging."""

    def __init__(self) -> None:
        self.traces: list[dict[str, object]] = []

    def export(self, trace: dict[str, object]) -> None:
        self.traces.append(trace)


class LangfuseExporter:
    """Best-effort Langfuse export. Never required for a successful brief.

    The SDK's trace API has changed between major versions, so this calls the
    v2 ``trace`` method when it exists and otherwise records a generation-style
    event. Any failure is logged and swallowed by the caller.
    """

    def __init__(self, client: object) -> None:
        self._client = client

    def export(self, trace: dict[str, object]) -> None:
        spans = trace.get("spans")
        span_count = len(spans) if isinstance(spans, list) else 0
        trace_id = str(trace.get("trace_id", ""))
        creator = getattr(self._client, "trace", None)
        if callable(creator):
            creator(name="investment-signals", id=trace_id, metadata={"span_count": span_count})
            return
        generator = getattr(self._client, "start_observation", None)
        if callable(generator):
            generator(name="investment-signals", metadata={"trace_id": trace_id})


def build_exporter() -> SpanExporter:
    """Return a Langfuse exporter only when keys and the package are present."""

    if not os.getenv("LANGFUSE_PUBLIC_KEY") or not os.getenv("LANGFUSE_SECRET_KEY"):
        return NullExporter()
    try:
        from langfuse import Langfuse
    except ImportError:
        logger.warning("Langfuse keys are set but the langfuse package is not installed")
        return NullExporter()
    try:
        client = Langfuse()
    except Exception:
        logger.warning("Langfuse client could not be created", exc_info=True)
        return NullExporter()
    return LangfuseExporter(client)


def _price_card(model_name: str) -> tuple[Decimal, Decimal]:
    if model_name.startswith("function") or model_name == "fake":
        return Decimal("0"), Decimal("0")
    return _env_decimal("POE_INPUT_USD_PER_MILLION", "3"), _env_decimal(
        "POE_OUTPUT_USD_PER_MILLION", "15"
    )


def _env_decimal(name: str, default: str) -> Decimal:
    raw = os.getenv(name, default)
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a decimal amount, got {raw!r}") from exc
