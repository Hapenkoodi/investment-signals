"""Swappable ports. Domain code depends on these, not on a vendor SDK.

PydanticAI is the default agent runtime. A test or a future provider implements
the same ``TextCompleter`` protocol. Market data, embeddings, and trace export
are ports for the same reason: the brief flow should not care whether prices
came from a fixture or from yfinance, or whether a span ended in SQLite or in
Langfuse.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Completion:
    """One model response, plus the usage the provider reported."""

    text: str
    model_name: str
    input_tokens: int
    output_tokens: int
    provider_cost_usd: str | None
    prompt_chars: int
    output_chars: int


@dataclass(frozen=True)
class Chunk:
    """A piece of source text stored for retrieval."""

    id: str
    source: str
    text: str


@dataclass(frozen=True)
class SearchHit:
    """A retrieved chunk and its cosine score."""

    source: str
    text: str
    score: float


class TextCompleter(Protocol):
    """The only model operation the pipeline needs: text in, text out."""

    async def complete(self, *, system: str, user: str) -> Completion:
        """Return the model's text. Structured output is validated by the caller."""


class Embedder(Protocol):
    """Turn texts into vectors. The default is a local hashing embedder."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one unit vector per text."""


class VectorStore(Protocol):
    """Retrieval port. LanceDB is the brief's store. SQLite is the small reference."""

    def clear(self) -> None:
        """Drop every stored chunk."""

    def add(self, chunks: list[Chunk]) -> None:
        """Store chunks."""

    def query(self, text: str, k: int) -> list[SearchHit]:
        """Return the ``k`` nearest chunks, best first."""

    def close(self) -> None:
        """Release the store."""


class SpanExporter(Protocol):
    """Receives one OpenTelemetry-style trace at the end of a run."""

    def export(self, trace: dict[str, object]) -> None:
        """Export the trace. Failures are the caller's to isolate."""
