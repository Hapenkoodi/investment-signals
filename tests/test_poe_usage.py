"""The Poe point cap uses the Usage API and never runs when the month is full."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from investment_signals.core.llm import poe_model_choices, poe_request_settings
from investment_signals.core.poe_usage import PoeCapError, enforce_monthly_point_cap
from investment_signals.plugins.investing.pipeline import BriefConfig, BriefError, run_brief

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 6, 15, tzinfo=UTC)
NOW_US = int(NOW.timestamp() * 1_000_000)
OLD_US = int(datetime(2026, 5, 31, tzinfo=UTC).timestamp() * 1_000_000)


def test_poe_requests_disable_web_search_and_default_reasoning_to_low(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("POE_REASONING_EFFORT", raising=False)
    body = poe_request_settings()["extra_body"]
    assert body["web_search"] is False
    assert body["reasoning_effort"] == "low"
    monkeypatch.setenv("POE_REASONING_EFFORT", "")
    assert "reasoning_effort" not in poe_request_settings()["extra_body"]
    monkeypatch.delenv("POE_MODELS", raising=False)
    monkeypatch.delenv("POE_MODEL", raising=False)
    assert poe_model_choices()[0] == "Claude-Haiku-5.5"


def test_points_this_month_are_summed_and_older_rows_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.setenv("POE_MONTHLY_POINT_LIMIT", "100")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        if request.url.params.get("starting_after") == "new":
            return httpx.Response(
                200,
                json={
                    "has_more": False,
                    "data": [
                        {"creation_time": OLD_US, "cost_points": 900, "query_id": "old"},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "has_more": True,
                "data": [
                    {"creation_time": NOW_US, "cost_points": 40, "query_id": "new"},
                ],
            },
        )

    used = enforce_monthly_point_cap(
        now=NOW,
        transport=httpx.MockTransport(handler),
    )
    assert used == 40


def test_a_full_month_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.setenv("POE_MONTHLY_POINT_LIMIT", "40")

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "has_more": False,
                "data": [{"creation_time": NOW_US, "cost_points": 40, "query_id": "new"}],
            },
        )

    with pytest.raises(PoeCapError, match="The run was not started"):
        enforce_monthly_point_cap(now=NOW, transport=httpx.MockTransport(handler))


def test_a_missing_limit_stops_before_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.delenv("POE_MONTHLY_POINT_LIMIT", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        raise AssertionError("the usage API should not be called")

    with pytest.raises(PoeCapError, match="POE_MONTHLY_POINT_LIMIT"):
        enforce_monthly_point_cap(now=NOW, transport=httpx.MockTransport(handler))


def test_unauthorized_is_a_clear_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.setenv("POE_MONTHLY_POINT_LIMIT", "100")

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(401, json={"error": "nope"})

    with pytest.raises(PoeCapError, match="rejected POE_API_KEY"):
        enforce_monthly_point_cap(now=NOW, transport=httpx.MockTransport(handler))


def test_a_poe_brief_stops_on_the_cap_without_calling_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE_API_KEY", "test-key")
    monkeypatch.setenv("POE_MONTHLY_POINT_LIMIT", "10")
    monkeypatch.setattr(
        "investment_signals.core.poe_usage.points_spent_this_month",
        lambda *args, **kwargs: 10,
    )
    with pytest.raises(BriefError, match="The run was not started"):
        asyncio.run(
            run_brief(
                BriefConfig(
                    portfolio_path=ROOT / "examples" / "portfolio.yaml",
                    provider="poe",
                    market="fixture",
                    market_dir=ROOT / "examples" / "market",
                    db_path=tmp_path / "signals.db",
                )
            )
        )
