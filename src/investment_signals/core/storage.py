"""SQLite run log: the brief, its spans, and its token cost."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from investment_signals.core.observability import CostLog, Tracer


@dataclass(frozen=True)
class RunRecord:
    """One persisted brief."""

    id: str
    created_at: str
    plugin: str
    provider: str
    model: str
    portfolio_name: str
    as_of: str
    status: str
    input_tokens: int
    output_tokens: int
    cost_usd: str
    brief_markdown: str


class RunStore:
    """Create-and-read access to the run tables."""

    def __init__(self, path: Path) -> None:
        self.path = path
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                plugin TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                portfolio_name TEXT NOT NULL,
                as_of TEXT NOT NULL,
                status TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_usd TEXT NOT NULL,
                brief_markdown TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS spans (
                run_id TEXT NOT NULL,
                span_id TEXT NOT NULL,
                parent_span_id TEXT,
                name TEXT NOT NULL,
                start_time_unix_nano INTEGER NOT NULL,
                end_time_unix_nano INTEGER NOT NULL,
                attributes_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS usage_events (
                run_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_usd TEXT NOT NULL,
                estimated_tokens INTEGER NOT NULL,
                cost_source TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def save(
        self,
        record: RunRecord,
        tracer: Tracer,
        cost: CostLog,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO runs (
                id, created_at, plugin, provider, model, portfolio_name, as_of,
                status, input_tokens, output_tokens, cost_usd, brief_markdown
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.created_at,
                record.plugin,
                record.provider,
                record.model,
                record.portfolio_name,
                record.as_of,
                record.status,
                record.input_tokens,
                record.output_tokens,
                record.cost_usd,
                record.brief_markdown,
            ),
        )
        self._conn.executemany(
            """
            INSERT INTO spans (
                run_id, span_id, parent_span_id, name,
                start_time_unix_nano, end_time_unix_nano, attributes_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    record.id,
                    span.span_id,
                    span.parent_span_id,
                    span.name,
                    span.start_ns,
                    span.end_ns or span.start_ns,
                    json.dumps(span.attributes),
                )
                for span in tracer.spans
            ],
        )
        self._conn.executemany(
            """
            INSERT INTO usage_events (
                run_id, agent, model, input_tokens, output_tokens,
                cost_usd, estimated_tokens, cost_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    record.id,
                    event.agent,
                    event.model,
                    event.input_tokens,
                    event.output_tokens,
                    str(event.cost_usd),
                    int(event.estimated_tokens),
                    event.cost_source,
                )
                for event in cost.events
            ],
        )
        self._conn.commit()

    def get(self, run_id: str) -> RunRecord:
        row = self._conn.execute(
            """
            SELECT id, created_at, plugin, provider, model, portfolio_name, as_of,
                   status, input_tokens, output_tokens, cost_usd, brief_markdown
            FROM runs WHERE id = ?
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise KeyError(run_id)
        return RunRecord(*row)

    def list_runs(self) -> list[RunRecord]:
        """Newest runs first. The markdown is included so a page can render it."""

        rows = self._conn.execute(
            """
            SELECT id, created_at, plugin, provider, model, portfolio_name, as_of,
                   status, input_tokens, output_tokens, cost_usd, brief_markdown
            FROM runs
            ORDER BY created_at DESC
            """
        ).fetchall()
        return [RunRecord(*row) for row in rows]

    def spans_for(self, run_id: str) -> list[tuple[str, int, int]]:
        rows = self._conn.execute(
            """
            SELECT name, start_time_unix_nano, end_time_unix_nano
            FROM spans
            WHERE run_id = ?
            ORDER BY start_time_unix_nano
            """,
            (run_id,),
        ).fetchall()
        return [(str(name), int(start), int(end)) for name, start, end in rows]

    def usage_agents(self, run_id: str) -> list[str]:
        rows = self._conn.execute(
            "SELECT agent FROM usage_events WHERE run_id = ? ORDER BY rowid",
            (run_id,),
        ).fetchall()
        return [str(row[0]) for row in rows]

    def close(self) -> None:
        self._conn.close()
