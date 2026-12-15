"""A brief recorded with a live model, kept in the repository for the demo.

CI has no API key, so the static demo cannot call a model. ``live-eval
--record`` writes one Poe run of the fictional example to JSON, and
``export-demo`` shows that run instead of a fake one while it still matches
the example portfolio. The file holds the brief, its token counts, and its
spans. It never holds a key.
"""

import json
from dataclasses import asdict
from pathlib import Path

from investment_signals.core.storage import RunRecord, RunStore, SpanRecord

FORMAT = 1


class RecordedRunError(ValueError):
    """The recorded run is missing a field or has another format."""


def record_run(db_path: Path, run_id: str, out: Path) -> None:
    """Copy one stored run and its spans from SQLite into ``out``."""

    store = RunStore(db_path)
    try:
        record = store.get(run_id)
        spans = store.span_records(run_id)
    finally:
        store.close()
    payload = {
        "format": FORMAT,
        "run": asdict(record),
        "spans": [asdict(span) for span in spans],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_recorded_run(path: Path) -> tuple[RunRecord, list[SpanRecord]]:
    """Read a run written by :func:`record_run`."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("format") != FORMAT:
            raise RecordedRunError(f"{path} has format {payload.get('format')!r}, not {FORMAT}")
        record = RunRecord(**payload["run"])
        spans = [SpanRecord(**span) for span in payload["spans"]]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RecordedRunError(f"{path} is not a recorded run: {exc}") from exc
    return record, spans
