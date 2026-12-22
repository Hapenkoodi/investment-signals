"""The brief that is written when the dashboard starts.

It uses Poe, so it spends points. It is written at most once a day, and only
when a key and a monthly point cap are set.
"""

from datetime import date, datetime

from investment_signals.core.llm import poe_model_choices
from investment_signals.core.storage import RunRecord, RunStore
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.settings import SettingsError, effective_settings, load_stored
from investment_signals.web.jobs import JobBook
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import view_portfolio


def start_daily_brief(jobs: JobBook, paths: WebPaths, *, today: date | None = None) -> str:
    """Start the day's Poe brief when it is due. Returns a line for the terminal, or nothing."""

    try:
        stored = load_stored(paths.settings_path)
        chosen = effective_settings(stored)
    except SettingsError as exc:
        return f"No brief was started. {exc}"
    if chosen.provider != "poe" or not chosen.brief_on_start or not jobs.poe_ready():
        return ""
    if chosen.monthly_point_limit is None:
        return "No brief was started, because the monthly Poe point cap is not set in Settings."
    try:
        name = view_portfolio(paths).name
    except PortfolioError as exc:
        return f"No brief was started. {exc}"
    if poe_brief_of(paths, name, today or date.today()) is not None:
        return "Today's brief is already written. Start another one on the New run page."
    names = poe_model_choices(stored_models=stored.poe_models, stored_model=stored.poe_model)
    try:
        job = jobs.start("poe", names[0] if names else "")
    except ValueError as exc:
        return f"No brief was started. {exc}"
    return f"Writing today's brief with Poe ({job.model})."


def poe_brief_of(paths: WebPaths, portfolio: str, day: date) -> RunRecord | None:
    """The newest Poe brief of this portfolio finished on ``day``, in local time."""

    if not paths.db_path.exists():
        return None
    store = RunStore(paths.db_path)
    try:
        for run in store.list_runs():
            if (
                run.provider == "poe"
                and run.portfolio_name == portfolio
                and datetime.fromisoformat(run.created_at).astimezone().date() == day
            ):
                return run
        return None
    finally:
        store.close()
