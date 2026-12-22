"""One local brief at a time, with the stage name the page can poll."""

import asyncio
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.settings import SettingsError, effective_settings, try_stored
from investment_signals.web.paths import WebPaths, document_dirs, feeds_path

STAGE_LABELS = {
    "load_portfolio": "Reading the portfolio",
    "market_data": "Loading market data",
    "tax": "Calculating tax",
    "company_feed": "Reading company dates and releases",
    "retrieve": "Retrieving documents",
    "commentaries": "Writing commentaries",
    "coordinator": "Writing the summary",
    "assemble": "Assembling the brief",
    "persist": "Saving the run",
}


@dataclass
class JobView:
    id: str
    provider: str
    status: str
    stage: str
    stage_label: str
    error: str
    run_id: str
    started_at: str
    model: str = ""


class JobBook:
    """In-memory progress. Finished briefs stay in SQLite."""

    def __init__(self, paths: WebPaths) -> None:
        self.paths = paths
        self._lock = threading.Lock()
        self._jobs: dict[str, JobView] = {}
        self._busy = False

    def poe_ready(self) -> bool:
        return bool(os.getenv("POE_API_KEY", "").strip())

    def busy(self) -> bool:
        with self._lock:
            return self._busy

    def get(self, job_id: str) -> JobView | None:
        with self._lock:
            return self._jobs.get(job_id)

    def latest(self) -> JobView | None:
        """The run started last since the dashboard was opened."""

        with self._lock:
            return next(reversed(self._jobs.values()), None)

    def start(self, provider: str, model: str = "") -> JobView:
        if provider not in {"fake", "poe"}:
            raise ValueError("Unknown provider.")
        if provider == "poe" and not self.poe_ready():
            raise ValueError("POE_API_KEY is not set, so a Poe run is unavailable.")
        if provider == "poe" and not model.strip():
            raise ValueError("Choose a Poe bot or type its name.")
        chosen = model.strip() if provider == "poe" else ""
        with self._lock:
            if self._busy:
                raise ValueError("The previous run is still going.")
            self._busy = True
            job = JobView(
                id=uuid.uuid4().hex[:12],
                provider=provider,
                status="running",
                stage="load_portfolio",
                stage_label=STAGE_LABELS["load_portfolio"],
                error="",
                run_id="",
                started_at=datetime.now(UTC).isoformat(timespec="seconds"),
                model=chosen,
            )
            self._jobs[job.id] = job
        threading.Thread(target=self._worker, args=(job.id,), daemon=True).start()
        return job

    def _worker(self, job_id: str) -> None:
        job = self.get(job_id)
        if job is None:
            return
        stored, _message = try_stored(self.paths.settings_path)
        try:
            chosen = effective_settings(stored)
        except SettingsError:
            chosen = None
        stored_market = chosen.market if chosen is not None else "fixture"
        include = chosen.include_watchlist if chosen is not None else False
        company_feed = chosen.company_feed if chosen is not None else True
        from_trades = chosen.holdings_from_transactions if chosen is not None else False
        news_dir, reports_dir = document_dirs(self.paths)
        config = BriefConfig(
            portfolio_path=self.paths.portfolio_path,
            provider=job.provider,
            market=stored_market,
            market_dir=self.paths.market_dir,
            news_dir=news_dir,
            reports_dir=reports_dir,
            transactions_path=self.paths.transactions_path
            if self.paths.transactions_path.exists()
            else None,
            db_path=self.paths.db_path,
            model=job.model or None,
            include_watchlist=include,
            company_feed=company_feed,
            feeds_path=feeds_path(self.paths),
            holdings_from_transactions=from_trades,
            watchlist_path=self.paths.watchlist_path,
            web_search=stored.web_search,
            reasoning_effort=stored.reasoning_effort,
            point_limit=stored.monthly_point_limit,
        )
        previous = os.environ.get("POE_MODEL")
        if job.provider == "poe" and job.model:
            os.environ["POE_MODEL"] = job.model

        def on_stage(name: str) -> None:
            self._update(
                job_id,
                stage=name,
                stage_label=STAGE_LABELS.get(name, name),
            )

        try:
            result = asyncio.run(run_brief(config, on_stage=on_stage))
        except Exception as exc:
            self._update(job_id, status="failed", error=str(exc), stage_label="Run failed")
        else:
            self._update(
                job_id,
                status="done",
                run_id=result.run_id,
                stage="done",
                stage_label="Done",
            )
        finally:
            if job.provider == "poe" and job.model:
                if previous is None:
                    os.environ.pop("POE_MODEL", None)
                else:
                    os.environ["POE_MODEL"] = previous
            with self._lock:
                self._busy = False

    def _update(self, job_id: str, **changes: str) -> None:
        with self._lock:
            current = self._jobs.get(job_id)
            if current is None:
                return
            data = current.__dict__.copy()
            data.update(changes)
            self._jobs[job_id] = JobView(**data)
