"""The static demo and the live-eval report stay on the fictional example."""

import os
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.live_eval import (
    DEFAULT_MODELS,
    LiveRow,
    render_comparison,
    render_live_report,
)
from investment_signals.plugins.investing.pipeline import BriefConfig
from investment_signals.web.export_demo import export_demo

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner()


def test_export_demo_is_the_fictional_portfolio_only(tmp_path: Path) -> None:
    export_demo(tmp_path)
    index = (tmp_path / "index.html").read_text(encoding="utf-8")
    brief = (tmp_path / "brief.html").read_text(encoding="utf-8")
    assert "Example Nordic and US Portfolio" in index
    assert "Sectors" in index
    assert "Total value" in index
    assert "<svg" in index
    assert "Public demo" in index
    assert "figures from code" in index
    assert "numbers from the model" in index
    assert "fake" not in index.lower()
    assert (tmp_path / "static" / "chart.js").exists()
    assert "data/private" not in index
    assert "POE_API_KEY" not in index
    assert "Weekly portfolio brief" in brief
    assert "Rejected input" in brief
    assert "prompt_injection.txt" in brief
    watchlist = (tmp_path / "watchlist.html").read_text(encoding="utf-8")
    settings = (tmp_path / "settings.html").read_text(encoding="utf-8")
    assert "KESKO.HE" in watchlist
    assert "21.40" in watchlist
    assert "Demo defaults" in settings
    assert "Not set" in settings
    assert (tmp_path / "static" / "app.css").exists()
    assert (tmp_path / "static" / "theme.js").exists()
    assert not (tmp_path / "portfolio.yaml").exists()


def test_live_eval_with_the_fake_provider_names_itself(tmp_path: Path) -> None:
    out = tmp_path / "live-eval.md"
    result = RUNNER.invoke(
        app,
        ["live-eval", "--provider", "fake", "--out", str(out)],
    )
    assert result.exit_code == 0, result.stderr
    text = out.read_text(encoding="utf-8")
    assert "not a live Poe measurement" in text
    assert "prompt_injection.txt" in text
    assert "Cost USD: 0" in text


def test_comparison_table_refuses_to_look_like_a_live_result() -> None:
    rows = [
        LiveRow(
            requested_model=model,
            provider="fake",
            model="function:fake",
            runtime_seconds=0.2,
            cost_usd="0.000000",
            input_tokens=1,
            output_tokens=1,
            guardrail_rejections=("prompt_injection.txt",),
            status="ok",
        )
        for model in DEFAULT_MODELS
    ]
    text = render_comparison(rows)
    assert "not a comparison of live Poe models" in text
    assert text.count("prompt_injection.txt") == 3
    assert len(DEFAULT_MODELS) == 3
    report = render_live_report(rows[0])
    assert "not a live Poe measurement" in report


def test_compare_models_sets_poe_model_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def fake_recorded(config: BriefConfig, *, requested_model: str) -> LiveRow:
        del config
        seen.append(os.environ.get("POE_MODEL", ""))
        return LiveRow(
            requested_model=requested_model,
            provider="poe",
            model=requested_model,
            runtime_seconds=0.0,
            cost_usd="0",
            input_tokens=0,
            output_tokens=0,
            guardrail_rejections=(),
            status="ok",
        )

    monkeypatch.setattr("investment_signals.live_eval.run_recorded", fake_recorded)
    monkeypatch.setenv("POE_MODEL", "unset")
    from investment_signals.live_eval import compare_models

    rows = compare_models(
        BriefConfig(portfolio_path=tmp_path / "missing.yaml", provider="poe"),
        ("one", "two", "three"),
    )
    assert [row.requested_model for row in rows] == ["one", "two", "three"]
    assert seen == ["one", "two", "three"]


def _recorded_fake_run(tmp_path: Path) -> Path:
    """A fake run saved with record_run, relabelled as a live Poe run."""

    import asyncio
    import json

    from investment_signals.plugins.investing.pipeline import run_brief
    from investment_signals.recorded_run import record_run

    examples = ROOT / "examples"
    config = BriefConfig(
        portfolio_path=examples / "portfolio.yaml",
        provider="fake",
        market="fixture",
        market_dir=examples / "market",
        news_dir=examples / "news",
        reports_dir=examples / "reports",
        transactions_path=examples / "transactions.csv",
        db_path=tmp_path / "signals.db",
    )
    result = asyncio.run(run_brief(config))
    out = tmp_path / "demo_run.json"
    record_run(config.db_path, result.run_id, out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    payload["run"].update(provider="poe", model="Claude-Haiku-5.5", cost_usd="0.001665")
    out.write_text(json.dumps(payload), encoding="utf-8")
    return out


def test_export_demo_shows_a_recorded_live_run(tmp_path: Path) -> None:
    recorded = _recorded_fake_run(tmp_path)
    site = tmp_path / "site"
    assert export_demo(site, recorded) == "poe"
    brief = (site / "brief.html").read_text(encoding="utf-8")
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "Claude-Haiku-5.5" in brief
    assert "0.001665" in brief
    assert "Rejected input" in brief
    assert "Claude-Haiku-5.5" in index
    assert " UTC" in index
    assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", index + brief) is None


def test_export_demo_falls_back_when_the_recording_is_out_of_date(tmp_path: Path) -> None:
    import json

    recorded = _recorded_fake_run(tmp_path)
    payload = json.loads(recorded.read_text(encoding="utf-8"))
    payload["run"]["as_of"] = "2020-01-01"
    recorded.write_text(json.dumps(payload), encoding="utf-8")
    site = tmp_path / "site"
    assert export_demo(site, recorded) == "fake"
    assert "Claude-Haiku-5.5" not in (site / "brief.html").read_text(encoding="utf-8")


def test_committed_recording_is_a_live_run_without_secrets() -> None:
    from investment_signals.recorded_run import load_recorded_run

    path = ROOT / "examples" / "live" / "demo_run.json"
    record, spans = load_recorded_run(path)
    assert record.provider == "poe"
    assert record.portfolio_name == "Example Nordic and US Portfolio"
    assert spans
    text = path.read_text(encoding="utf-8")
    assert "sk-" not in text
    assert "/home/" not in text


def test_record_needs_the_poe_provider(tmp_path: Path) -> None:
    result = RUNNER.invoke(
        app,
        [
            "live-eval",
            "--provider",
            "fake",
            "--out",
            str(tmp_path / "live-eval.md"),
            "--record",
            str(tmp_path / "run.json"),
        ],
    )
    assert result.exit_code == 1
    assert "--record needs --provider poe" in result.stderr
    assert not (tmp_path / "run.json").exists()


def test_timestamps_render_in_a_readable_form() -> None:
    from investment_signals.web.app import templates

    when = templates.env.filters["when"]
    assert when("2026-12-15T14:59:48.814212+00:00") == "15 Dec 2026, 14:59 UTC"
    assert when("not a date") == "not a date"


def test_live_comparison_says_how_cost_is_priced() -> None:
    row = LiveRow(
        requested_model="Claude-Sonnet-5.5",
        provider="poe",
        model="Claude-Sonnet-5.5",
        runtime_seconds=10.0,
        cost_usd="0.001008",
        input_tokens=1,
        output_tokens=1,
        guardrail_rejections=(),
        status="ok",
    )
    text = render_comparison([row])
    assert "compares token use, not each model's price" in text
