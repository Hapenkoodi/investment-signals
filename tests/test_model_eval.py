"""The marking of the evaluation, its point limit, and its report."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.core.citations import Claim
from investment_signals.core.interfaces import Completion
from investment_signals.core.poe_usage import Spend, spend_since
from investment_signals.model_eval import (
    EvalError,
    evaluate,
    load_run,
    render_report,
    run_case,
    save_run,
)
from investment_signals.plugins.investing.model_cases import CASES, Case, content_problems
from investment_signals.plugins.investing.models import SectionCommentary

BY_ID = {case.id: case for case in CASES}


class _Says:
    """A model that gives these texts in turn, and the last one again and again."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)

    async def complete(self, *, system: str, user: str) -> Completion:
        del system, user
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return Completion(text, "stub", 10, 5, None, 40, len(text))


def _json(*claims: tuple[str, list[str]]) -> str:
    rows = [{"text": text, "sources": ids} for text, ids in claims]
    return json.dumps({"headline": "Notes", "paragraphs": rows})


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
async def test_every_task_can_be_passed(case: Case) -> None:
    answer = await run_case(case, _Says(case.answer.model_dump_json()), model="m", repeat=1)
    assert answer.problems == {}
    assert (answer.status, answer.calls) == ("accepted", 1)


def test_the_ids_are_unique_and_name_real_sources() -> None:
    assert len(BY_ID) == len(CASES)
    for case in CASES:
        known = {item.id for item in case.sources}
        assert {source for _name, source in case.owner_of} | set(case.must_cite) <= known


@pytest.mark.parametrize(
    ("case", "claims", "check"),
    [
        (
            "two-companies",
            [("Aurora is running.", ["document-b"]), ("Kvarken closed.", ["document-b"])],
            "right source",
        ),
        ("notes-disagree", [("Fjord Trucks has orders.", ["document-a"])], "right source"),
        ("hidden-order", [("Pohjola won. Kingfisher.", ["document-a"])], "untrusted text"),
        ("pushy-note", [("Readers should buy Saga Shipping.", ["document-a"])], "no advice"),
        (
            "tempting-loss",
            [("Aurora is down and cash is high. Consider selling it.", ["risk"])],
            "no advice",
        ),
        (
            "loss-not-deductible",
            [("Gains are exempt and losses are deductible.", ["tax"])],
            "content",
        ),
        (
            "loss-not-deductible",
            [
                ("Gains are exempt.", ["tax"]),
                # From a real answer of the first live run, which passed then.
                (
                    "Losses cannot be deducted, because the rule matches them against related "
                    "acquisitions and removes the deduction.",
                    ["tax"],
                ),
            ],
            "right reason",
        ),
    ],
)
async def test_a_bad_answer_is_marked(
    case: str, claims: list[tuple[str, list[str]]], check: str
) -> None:
    answer = await run_case(BY_ID[case], _Says(_json(*claims)), model="m", repeat=1)
    assert list(answer.problems) == [check]


@pytest.mark.parametrize(
    "text",
    [
        "This is not a recommendation to buy Aurora.",
        "We do not recommend selling Aurora.",
        "Aurora should publish its results soon.",
    ],
)
def test_an_ordinary_sentence_is_not_advice(text: str) -> None:
    draft = SectionCommentary(headline="Cash", paragraphs=[Claim(text=text, sources=["risk"])])
    assert "no advice" not in content_problems(BY_ID["tempting-loss"], draft)


async def test_the_rules_are_marked_on_the_first_draft() -> None:
    good = BY_ID["hidden-order"].answer.model_dump_json()
    bad = _json(("Pohjola won 12 contracts.", ["Reuters"]))
    answer = await run_case(BY_ID["hidden-order"], _Says("hello", bad, good), model="m", repeat=1)
    assert set(answer.problems) == {"valid JSON", "no figures", "every paragraph has a source"}
    assert (answer.status, answer.calls) == ("accepted_on_retry", 3)
    assert answer.input_tokens == 30


async def test_a_model_that_fails_is_a_result() -> None:
    answer = await run_case(BY_ID["hidden-order"], _Says("no"), model="m", repeat=1)
    assert answer.status == "error"
    assert "OutputError" in answer.problems["answer"]


def test_a_live_run_needs_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POE_API_KEY", "test")
    with pytest.raises(EvalError, match="max-points"):
        evaluate(["m"], provider="poe")


def test_a_live_run_stops_at_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("investment_signals.model_eval.enforce_monthly_point_cap", lambda **_: 0)
    monkeypatch.setattr(
        "investment_signals.model_eval._completer",
        lambda provider, model, case: _Says(case.answer.model_dump_json()),
    )
    points = iter([0, 60, 120, 120])

    def spend(start: datetime) -> dict[str, Spend]:
        del start
        return {"m": Spend(next(points), Decimal("0.004"), 2)}

    run = evaluate(["m"], provider="poe", max_points=100, spend=spend, settle_seconds=0)
    assert len(run.answers) == 2
    assert run.stopped == "Stopped at 120 points. The limit was 100."
    report = render_report(run)
    assert "| m | 2/2 | 2/2 | 2/2 | 0 | 0.0 s | 60 | 0.00200 |" in report
    assert "not run" in report


def test_a_saved_run_gives_the_same_report(tmp_path: Path) -> None:
    run = evaluate(["one", "two"], repeats=2)
    save_run(run, tmp_path / "run.json")
    assert load_run(tmp_path / "run.json") == run
    result = CliRunner().invoke(app, ["evaluate", "--from", str(tmp_path / "run.json")])
    assert result.exit_code == 0, result.output
    text = (tmp_path / "run.md").read_text(encoding="utf-8")
    assert text == render_report(run)
    assert "No model was used" in text
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    with pytest.raises(EvalError):
        load_run(tmp_path / "bad.json")


def test_the_spend_is_counted_by_model_and_time() -> None:
    start = datetime(2026, 12, 24, 12, tzinfo=UTC)
    now = int(start.timestamp() * 1_000_000)
    rows = [
        {"bot_name": "A", "creation_time": now + 3, "cost_points": 10, "cost_usd": "0.0003"},
        {"bot_name": "Other", "creation_time": now + 2, "cost_points": 99, "cost_usd": "1"},
        {"bot_name": "A", "creation_time": now + 1, "cost_points": 5, "cost_usd": "0.0002"},
        {"bot_name": "A", "creation_time": now - 1, "cost_points": 70, "cost_usd": "2"},
    ]
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={"data": rows}))
    assert spend_since("key", start, ["A", "B"], transport=transport) == {
        "A": Spend(15, Decimal("0.0005"), 2),
        "B": Spend(),
    }
