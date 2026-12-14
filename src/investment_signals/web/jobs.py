"""One local brief at a time, with the stage name the page can poll."""

import asyncio
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief
from investment_signals.web.paths import WebPaths

STAGE_FI = {
    "load_portfolio": "Luetaan salkku",
    "market_data": "Haetaan markkinadata",
    "tax": "Lasketaan verot",
    "retrieve": "Haetaan asiakirjat",
    "commentaries": "Kirjoitetaan kommentit",
    "coordinator": "Kootaan yhteenveto",
    "assemble": "Kootaan katsaus",
    "persist": "Tallennetaan ajo",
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

    def start(self, provider: str) -> JobView:
        if provider not in {"fake", "poe"}:
            raise ValueError("Tuntematon malli.")
        if provider == "poe" and not self.poe_ready():
            raise ValueError("POE_API_KEY puuttuu, joten Poe-ajo ei ole käytössä.")
        with self._lock:
            if self._busy:
                raise ValueError("Edellinen ajo on vielä kesken.")
            self._busy = True
            job = JobView(
                id=uuid.uuid4().hex[:12],
                provider=provider,
                status="running",
                stage="load_portfolio",
                stage_label=STAGE_FI["load_portfolio"],
                error="",
                run_id="",
                started_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            self._jobs[job.id] = job
        threading.Thread(target=self._worker, args=(job.id,), daemon=True).start()
        return job

    def _worker(self, job_id: str) -> None:
        job = self.get(job_id)
        if job is None:
            return
        config = BriefConfig(
            portfolio_path=self.paths.portfolio_path,
            provider=job.provider,
            market="fixture",
            market_dir=self.paths.market_dir,
            news_dir=self.paths.news_dir,
            reports_dir=self.paths.reports_dir,
            transactions_path=self.paths.transactions_path
            if self.paths.transactions_path.exists()
            else None,
            db_path=self.paths.db_path,
        )

        def on_stage(name: str) -> None:
            self._update(
                job_id,
                stage=name,
                stage_label=STAGE_FI.get(name, name),
            )

        try:
            result = asyncio.run(run_brief(config, on_stage=on_stage))
        except Exception as exc:
            self._update(job_id, status="failed", error=str(exc), stage_label="Ajo epäonnistui")
        else:
            self._update(
                job_id,
                status="done",
                run_id=result.run_id,
                stage="done",
                stage_label="Valmis",
            )
        finally:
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
