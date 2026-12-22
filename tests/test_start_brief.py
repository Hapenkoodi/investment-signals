"""The Poe default, and the brief that is written when the dashboard starts."""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient

from investment_signals import cli
from investment_signals.plugins.investing.pipeline import BriefConfig
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.settings import (
    StoredSettings,
    effective_settings,
    load_stored,
    save_stored,
)
from investment_signals.web import start_brief
from investment_signals.web.app import create_app
from investment_signals.web.jobs import JobBook
from investment_signals.web.paths import WebPaths, default_paths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[BriefConfig]:
    """Runs that were started. No model is called."""

    runs: list[BriefConfig] = []

    async def fake_run(config: BriefConfig, **_kwargs: object) -> SimpleNamespace:
        runs.append(config)
        return SimpleNamespace(run_id="made-up")

    monkeypatch.setattr("investment_signals.web.jobs.run_brief", fake_run)
    for name in ("INVESTMENT_PROVIDER", "INVESTMENT_BRIEF_ON_START", "POE_MODEL", "POE_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("POE_MONTHLY_POINT_LIMIT", raising=False)
    monkeypatch.setenv("POE_API_KEY", "made-up-key")
    return runs


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    found = default_paths(tmp_path)
    ensure_demo_files(found)
    save_stored(found.settings_path, StoredSettings(monthly_point_limit=1000))
    return found


def _finish(jobs: JobBook) -> None:
    deadline = time.monotonic() + 10
    while jobs.busy() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not jobs.busy()


def _saved_run(
    monkeypatch: pytest.MonkeyPatch, paths: WebPaths, provider: str, when: datetime
) -> None:
    run = SimpleNamespace(
        provider=provider,
        portfolio_name=load_portfolio(paths.portfolio_path).name,
        created_at=when.isoformat(),
    )
    paths.db_path.touch()
    store = SimpleNamespace(list_runs=lambda: [run], close=lambda: None)
    monkeypatch.setattr(start_brief, "RunStore", lambda _path: store)


def test_automatic_is_poe_only_with_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVESTMENT_PROVIDER", raising=False)
    assert effective_settings(StoredSettings()).provider == "fake"
    monkeypatch.setenv("POE_API_KEY", "made-up-key")
    assert effective_settings(StoredSettings()).provider == "poe"
    assert effective_settings(StoredSettings(brief_provider="fake")).provider == "fake"
    monkeypatch.setenv("INVESTMENT_PROVIDER", "auto")
    assert effective_settings(StoredSettings(brief_provider="fake")).provider == "poe"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("provider: fake", "auto"),  # every save wrote it, chosen or not
        ("provider: poe", "poe"),
        ("brief_provider: fake", "fake"),
        ("provider: poe\nbrief_provider: fake", "fake"),
    ],
)
def test_an_older_settings_file_is_read(tmp_path: Path, text: str, expected: str) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text(text + "\n", encoding="utf-8")
    assert load_stored(path).brief_provider == expected


@pytest.mark.usefixtures("started")
def test_the_run_form_starts_from_poe_when_the_key_is_set(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app(paths))
    assert '<option value="poe" selected' in client.get("/runs/new").text
    monkeypatch.delenv("POE_API_KEY")
    assert '<option value="fake" selected' in client.get("/runs/new").text


def test_a_start_writes_one_poe_brief(paths: WebPaths, started: list[BriefConfig]) -> None:
    jobs = JobBook(paths)
    assert "Writing today's brief with Poe" in start_brief.start_daily_brief(jobs, paths)
    _finish(jobs)
    assert [run.provider for run in started] == ["poe"]


def test_a_second_start_on_the_same_day_spends_nothing(
    paths: WebPaths, started: list[BriefConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    today = now.astimezone().date()
    _saved_run(monkeypatch, paths, "poe", now)
    line = start_brief.start_daily_brief(JobBook(paths), paths, today=today)
    assert "already written" in line
    assert started == []
    for provider, when in (("fake", now), ("poe", now - timedelta(days=1))):
        _saved_run(monkeypatch, paths, provider, when)
        jobs = JobBook(paths)
        assert "Writing" in start_brief.start_daily_brief(jobs, paths, today=today)
        _finish(jobs)
    assert len(started) == 2


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (StoredSettings(monthly_point_limit=None), "point cap is not set"),
        (StoredSettings(monthly_point_limit=1000, brief_on_start=False), ""),
        (StoredSettings(monthly_point_limit=1000, brief_provider="fake"), ""),
    ],
)
def test_a_start_without_a_cap_or_poe_or_consent_writes_nothing(
    paths: WebPaths, started: list[BriefConfig], settings: StoredSettings, message: str
) -> None:
    save_stored(paths.settings_path, settings)
    line = start_brief.start_daily_brief(JobBook(paths), paths)
    assert message in line if message else line == ""
    assert started == []


def test_creating_the_app_alone_starts_nothing(paths: WebPaths, started: list[BriefConfig]) -> None:
    client = TestClient(create_app(paths))
    assert client.get("/").status_code == 200
    assert started == []


def test_the_serve_command_starts_the_brief_before_the_server(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    order: list[str] = []

    def brief(jobs: JobBook, _paths: WebPaths) -> str:
        assert isinstance(jobs, JobBook)
        order.append("brief")
        return "Writing today's brief."

    def run(self: uvicorn.Server, sockets: object = None) -> None:
        del sockets
        order.append("server")
        self.started = True

    monkeypatch.setattr("investment_signals.web.paths.default_paths", lambda: paths)
    monkeypatch.setattr(start_brief, "start_daily_brief", brief)
    monkeypatch.setattr(cli, "_load_env_file", lambda: None)
    monkeypatch.setattr(cli, "listen_sockets", lambda _config: order.append("bind") or [])
    monkeypatch.setattr(uvicorn.Server, "run", run)
    cli.serve_local(port=8000, open_browser=False)
    assert order == ["bind", "brief", "server"]
    assert "Writing today's brief." in capsys.readouterr().out


@pytest.mark.usefixtures("started")
def test_the_portfolio_page_follows_the_run_and_shows_a_failure(
    paths: WebPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(paths)
    client = TestClient(app)
    jobs: JobBook = app.state.jobs

    async def failing(_config: BriefConfig, **_kwargs: object) -> None:
        raise RuntimeError("The monthly cap is reached.")

    job = jobs.start("poe", "Example-Bot")
    _finish(jobs)
    note = client.get(f"/runs/jobs/{job.id}?view=note").text
    assert "A new brief is ready." in note
    assert "<html" not in note
    jobs._update(job.id, status="running")
    page = client.get("/").text
    assert "A new brief is being written with Example-Bot." in page
    assert f"/runs/jobs/{job.id}?view=note" in page

    monkeypatch.setattr("investment_signals.web.jobs.run_brief", failing)
    jobs.start("poe", "Example-Bot")
    _finish(jobs)
    assert "The monthly cap is reached." in client.get("/").text


def test_the_settings_page_saves_both_choices(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    text = client.get("/settings").text
    token = text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    data = {"csrf": token, "brief_provider": "poe", "brief_on_start": "false"}
    assert client.post("/settings", data=data).status_code == 200
    stored = load_stored(paths.settings_path)
    assert (stored.brief_provider, stored.brief_on_start) == ("poe", False)
