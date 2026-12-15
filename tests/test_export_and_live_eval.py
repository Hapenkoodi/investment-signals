"""The static demo and the live-eval report stay on the fictional example."""

import os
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
