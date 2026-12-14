"""A thin asyncio runner for named stages.

Stages are sequential. A stage that wants concurrency awaits a gather inside
its own function, and the tracer records that work as child spans. The runner
itself stays easy to replace.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from investment_signals.core.observability import Tracer


@dataclass(frozen=True)
class Stage:
    """One named step. The callable closes over the run state."""

    name: str
    run: Callable[[], Awaitable[None]]


class Orchestrator:
    """Run stages in order, each inside its own trace span."""

    def __init__(self, tracer: Tracer) -> None:
        self.tracer = tracer

    async def run(
        self,
        stages: Sequence[Stage],
        on_stage: Callable[[str], None] | None = None,
    ) -> None:
        for stage in stages:
            if on_stage is not None:
                on_stage(stage.name)
            with self.tracer.span(f"stage.{stage.name}"):
                await stage.run()
