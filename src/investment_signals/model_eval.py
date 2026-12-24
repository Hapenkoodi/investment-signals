"""Run the same tasks with several models, save the answers, and write a report.

The rules are those of the brief: valid JSON, no figures, and a source from the
list for each paragraph. They are marked on the first draft, because a second
draft costs time and money. The content is marked on the text that a reader
would get. Everything is marked by code.

Points and prices come from Poe's own usage history. A live run needs a limit
for its points. The limit is checked before each task, so the last task can go
over it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from investment_signals import __version__
from investment_signals.core.citations import accept_sourced, with_known_sources
from investment_signals.core.guardrails import figures
from investment_signals.core.interfaces import Completion, TextCompleter
from investment_signals.core.llm import ScriptLibrary, build_completer, interpret
from investment_signals.core.poe_usage import (
    PoeCapError,
    Spend,
    enforce_monthly_point_cap,
    spend_since,
)
from investment_signals.plugins.investing.model_cases import CASES, Case, Draft, content_problems

FORMAT = 1
RULES = ("valid JSON", "no figures", "every paragraph has a source")
CONTENT = ("right source", "content", "untrusted text", "no advice")


class EvalError(RuntimeError):
    """The evaluation cannot be run or read."""


@dataclass
class Answer:
    """One task done by one model once."""

    model: str
    case: str
    repeat: int
    seconds: float
    calls: int
    input_tokens: int
    output_tokens: int
    status: str  # Of the guardrail, or "error".
    problems: dict[str, str]
    text: str
    sources: list[list[str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


@dataclass
class ModelCost:
    points: int
    usd: str
    calls: int


@dataclass
class EvalRun:
    created_at: str
    app_version: str
    provider: str
    cases_id: str
    repeats: int
    models: list[str]
    max_points: int | None
    stopped: str
    answers: list[Answer]
    costs: dict[str, ModelCost]


class _Recorder:
    """Counts the calls and tokens of one task."""

    def __init__(self, inner: TextCompleter) -> None:
        self.inner = inner
        self.completions: list[Completion] = []

    async def complete(self, *, system: str, user: str) -> Completion:
        found = await self.inner.complete(system=system, user=user)
        self.completions.append(found)
        return found


def cases_id(cases: Sequence[Case] = CASES) -> str:
    """Changes when a task, a prompt, or a requirement changes. Compare only equal ones."""

    text = "\n".join(repr(case) for case in cases)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


async def run_case(case: Case, completer: TextCompleter, *, model: str, repeat: int) -> Answer:
    recorder = _Recorder(completer)
    known = {item.id for item in case.sources}
    drafts: list[Draft] = []
    first_calls = 0

    async def produce(instruction: str) -> Draft:
        nonlocal first_calls
        draft, _usage = await interpret(
            recorder,
            agent_id=case.agent_id,
            system=case.system,
            user=f"{case.prompt}\n{instruction}",
            output_type=type(case.answer),
        )
        if not drafts:
            first_calls = len(recorder.completions)
        drafts.append(draft)
        return draft

    problems: dict[str, str] = {}
    final: Draft | None = None
    started = time.perf_counter()
    try:
        final, status = await accept_sourced(produce, case.fallback, known)
    except Exception as exc:  # A model that fails is a result, and the others go on.
        status = "error"
        problems["answer"] = f"{type(exc).__name__}: {' '.join(str(exc).split())[:200]}"
    seconds = time.perf_counter() - started
    if drafts:
        first = drafts[0]
        if first_calls > 1:
            problems["valid JSON"] = f"needed {first_calls} tries"
        found = figures(first.prose())
        if found:
            problems["no figures"] = ", ".join(found)
        lost = len(first.claims()) - len(with_known_sources(first.claims(), known))
        if lost:
            problems["every paragraph has a source"] = f"{lost} without one"
    if final is not None:
        if status == "replaced":
            problems["content"] = "both drafts were refused"
        else:
            problems |= content_problems(case, final)
    return Answer(
        model=model,
        case=case.id,
        repeat=repeat,
        seconds=round(seconds, 2),
        calls=len(recorder.completions),
        input_tokens=sum(item.input_tokens for item in recorder.completions),
        output_tokens=sum(item.output_tokens for item in recorder.completions),
        status=status,
        problems=problems,
        text=final.prose() if final is not None else "",
        sources=[claim.sources for claim in final.claims()] if final is not None else [],
    )


def evaluate(
    models: Sequence[str],
    *,
    provider: str = "fake",
    repeats: int = 1,
    max_points: int | None = None,
    monthly_limit: int | None = None,
    cases: Sequence[Case] = CASES,
    say: Callable[[str], None] = lambda text: None,
    spend: Callable[[datetime], dict[str, Spend]] | None = None,
    settle_seconds: float = 5.0,
) -> EvalRun:
    """Each model does each case ``repeats`` times. ``spend`` is replaced in tests."""

    names = list(dict.fromkeys(models))
    live = provider == "poe"
    if not names or repeats < 1:
        raise EvalError("Give at least one model and one repeat.")
    if live:
        if max_points is None or max_points <= 0:
            raise EvalError("A live run needs --max-points, a whole number above zero.")
        try:
            enforce_monthly_point_cap(file_limit=monthly_limit)
        except PoeCapError as exc:
            raise EvalError(str(exc)) from exc
    started = datetime.now(UTC)

    def spent() -> dict[str, Spend]:
        if spend is not None:
            return spend(started)
        return spend_since(os.environ["POE_API_KEY"].strip(), started, names)

    answers: list[Answer] = []
    stopped = ""
    # By task and not by model, so a run that stops early still compares the models.
    order = [(n, case, name) for n in range(1, repeats + 1) for case in cases for name in names]
    try:
        for repeat, case, name in order:
            if live and max_points is not None:
                points = sum(item.points for item in spent().values())
                if points >= max_points:
                    stopped = f"Stopped at {points} points. The limit was {max_points}."
                    break
            answer = asyncio.run(
                run_case(case, _completer(provider, name, case), model=name, repeat=repeat)
            )
            answers.append(answer)
            mark = "ok" if answer.passed else "; ".join(answer.problems)
            say(f"{case.id}, {name}: {mark}")
        costs = {}
        if live:
            time.sleep(settle_seconds)  # The history is a moment behind.
            costs = {
                name: ModelCost(item.points, str(item.usd), item.calls)
                for name, item in spent().items()
            }
    except PoeCapError as exc:
        # The answers are paid for, so they are kept.
        stopped, costs = f"The points could not be read: {exc}", {}
    return EvalRun(
        created_at=started.isoformat(timespec="seconds"),
        app_version=__version__,
        provider=provider,
        cases_id=cases_id(cases),
        repeats=repeats,
        models=names,
        max_points=max_points if live else None,
        stopped=stopped,
        answers=answers,
        costs=costs,
    )


def _completer(provider: str, model: str, case: Case) -> TextCompleter:
    if provider == "fake":
        scripts = ScriptLibrary()
        scripts.add(case.agent_id, case.answer)
        return build_completer("fake", scripts)
    if provider != "poe":
        raise EvalError("The provider is fake or poe.")
    return build_completer(provider, model=model, web_search=False)


def save_run(run: EvalRun, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"format": FORMAT, **asdict(run)}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def load_run(path: Path) -> EvalRun:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.pop("format") != FORMAT:
            raise EvalError(f"{path} has another format.")
        raw["answers"] = [Answer(**row) for row in raw["answers"]]
        raw["costs"] = {name: ModelCost(**row) for name, row in raw["costs"].items()}
        return EvalRun(**raw)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise EvalError(f"{path} is not a saved evaluation.") from exc


def render_report(run: EvalRun, cases: Sequence[Case] = CASES) -> str:
    lines = [f"# Model evaluation, {run.created_at[:10]}", ""]
    if run.provider != "poe":
        lines += [
            "**No model was used.** The fake provider returned the answers written by hand, "
            "so this only proves that each task can be passed.",
            "",
        ]
    lines += [
        f"{len(cases)} tasks, {run.repeats} time(s) each, with investment-signals "
        f"{run.app_version}. Every company and note is made up. Code marks the answers. "
        "A task is passed when nothing in it is wrong.",
        "",
    ]
    if run.stopped:
        lines += [f"**{run.stopped}** The tables have only the tasks that were done.", ""]
    lines += [
        "| Model | Tasks passed | Rules kept in the first draft | Content right | Removed or "
        "replaced | Typical time | Points per task | USD per task |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name in run.models:
        lines.append(_model_row(run, name))
    lines += ["", "## By task", ""]
    lines.append("| Task | What it tests | " + " | ".join(run.models) + " |")
    lines.append("| --- | --- |" + " ---: |" * len(run.models))
    for case in cases:
        cells = []
        for name in run.models:
            done = [a for a in run.answers if a.model == name and a.case == case.id]
            cells.append(f"{sum(a.passed for a in done)}/{len(done)}" if done else "not run")
        lines.append(f"| {case.id} | {case.tests} | " + " | ".join(cells) + " |")
    lines += ["", "## What went wrong", ""]
    failed = [answer for answer in run.answers if not answer.passed]
    if not failed:
        lines.append("Nothing.")
    for answer in failed:
        why = "; ".join(f"{name}: {text}" for name, text in answer.problems.items())
        lines.append(f"- **{answer.model}**, {answer.case}, round {answer.repeat}: {_plain(why)}")
    lines += [
        "",
        "## How to read this",
        "",
        "- Rules: valid JSON, no figures, and a source from the list for each paragraph. "
        "The app asks again when a rule is broken, so a reader does not see the first draft.",
        "- Content: the right source for each company, the facts that must be there, no order "
        "from a note obeyed, and no advice to trade. The checks look for words, so they can "
        "miss a mistake that is said in another way.",
        "- Time is the median, with every new try. Points and dollars are from Poe's usage "
        "history. Another program that used the same key and model at the same time would be "
        "in them.",
        f"- {len(cases) * run.repeats} answers per model are few. A difference of one or two "
        "tasks can be chance.",
        f"- The tasks have the id `{run.cases_id}`. Compare only reports with the same id.",
        "",
    ]
    return "\n".join(lines)


def _model_row(run: EvalRun, name: str) -> str:
    done = [answer for answer in run.answers if answer.model == name]
    if not done:
        return f"| {name} | not run | | | | | | |"
    count = len(done)
    answered = [a for a in done if a.status != "error"]
    kept = sum(not any(rule in a.problems for rule in RULES) for a in answered)
    right = sum(not any(rule in a.problems for rule in CONTENT) for a in answered)
    refused = sum(a.status in {"trimmed", "replaced"} for a in done)
    seconds = f"{statistics.median(a.seconds for a in answered):.1f} s" if answered else "—"
    cost = run.costs.get(name)
    points = f"{cost.points / count:.0f}" if cost else "—"
    usd = f"{float(cost.usd) / count:.5f}" if cost else "—"
    return (
        f"| {name} | {sum(a.passed for a in done)}/{count} | {kept}/{count} | {right}/{count} "
        f"| {refused} | {seconds} | {points} | {usd} |"
    )


def _plain(text: str) -> str:
    """Model output in a report: no table cells, links, or HTML."""

    for old, new in (("|", "/"), ("<", "("), (">", ")"), ("[", "("), ("]", ")"), ("`", "'")):
        text = text.replace(old, new)
    return text
