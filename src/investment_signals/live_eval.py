"""Record one brief, or compare Poe bot names.

``POE_API_KEY`` is optional here. Without it, pass ``--provider fake``.
A fake-provider report says so in the first paragraph. It is not a live
measurement and it is not a model comparison.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path

from investment_signals.plugins.investing.pipeline import BriefConfig, run_brief

DEFAULT_MODELS = ("Claude-Haiku-5.5", "Claude-Sonnet-5.5", "Gemini-3.8-Flash")


@dataclass(frozen=True)
class LiveRow:
    """One recorded brief. Cost and rejections come from the run, not the model."""

    requested_model: str
    provider: str
    model: str
    runtime_seconds: float
    cost_usd: str
    input_tokens: int
    output_tokens: int
    guardrail_rejections: tuple[str, ...]
    status: str
    run_id: str = ""


def run_recorded(config: BriefConfig, *, requested_model: str) -> LiveRow:
    """Time one brief and collect its cost and guardrail rejections."""

    started = time.perf_counter()
    try:
        result = asyncio.run(run_brief(config))
    except Exception as exc:
        return LiveRow(
            requested_model=requested_model,
            provider=config.provider,
            model=requested_model,
            runtime_seconds=time.perf_counter() - started,
            cost_usd="",
            input_tokens=0,
            output_tokens=0,
            guardrail_rejections=(),
            status=str(exc),
        )
    rejections = list(result.rejected_documents)
    rejections.extend(result.guardrail_notes)
    return LiveRow(
        requested_model=requested_model,
        provider=result.provider,
        model=result.model,
        runtime_seconds=time.perf_counter() - started,
        cost_usd=str(result.cost.cost_usd),
        input_tokens=result.cost.input_tokens,
        output_tokens=result.cost.output_tokens,
        guardrail_rejections=tuple(rejections),
        status="ok",
        run_id=result.run_id,
    )


def compare_models(
    config: BriefConfig,
    models: tuple[str, ...] = DEFAULT_MODELS,
) -> list[LiveRow]:
    """Run the same brief once per Poe bot name.

    For the fake provider the bot name is only a label. For Poe, ``POE_MODEL``
    is set for that run. The monthly point cap still applies inside ``run_brief``.
    """

    rows: list[LiveRow] = []
    for model in models:
        scoped = config
        if config.provider == "poe":
            os.environ["POE_MODEL"] = model
            scoped = replace(config, model=model)
        rows.append(run_recorded(scoped, requested_model=model))
    return rows


def render_live_report(row: LiveRow) -> str:
    """Markdown for one run. A fake provider is named as such."""

    lines = ["# Live eval", ""]
    if row.provider != "poe":
        lines.append("This run used the fake provider. It is not a live Poe measurement.")
        lines.append("")
    lines.extend(
        [
            f"- Requested model: {row.requested_model}",
            f"- Provider: {row.provider}",
            f"- Model reported: {row.model}",
            f"- Status: {row.status}",
            f"- Runtime seconds: {row.runtime_seconds:.3f}",
            f"- Cost USD: {row.cost_usd or 'n/a'}",
            f"- Input tokens: {row.input_tokens}",
            f"- Output tokens: {row.output_tokens}",
            f"- Guardrail rejections: {_rejections(row)}",
            "",
        ]
    )
    return "\n".join(lines)


def render_comparison(rows: list[LiveRow]) -> str:
    """A markdown table. Fake rows are labeled and are not a model comparison."""

    lines = ["# Model comparison", ""]
    if any(row.provider != "poe" for row in rows):
        lines.append(
            "These rows used the fake provider. They are not a comparison of live Poe models."
        )
        lines.append("")
    else:
        lines.append(
            "Cost USD applies `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION` "
            "to every row, so it compares token use, not each model's price. "
            "Poe's usage history has the cost per model."
        )
        lines.append("")
    header = (
        "| Requested model | Provider | Reported model | Runtime s | "
        "Cost USD | Guardrail rejections | Status |"
    )
    lines.append(header)
    lines.append("| --- | --- | --- | ---: | ---: | --- | --- |")
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(row.requested_model),
                    _cell(row.provider),
                    _cell(row.model),
                    f"{row.runtime_seconds:.3f}",
                    _cell(row.cost_usd or "n/a"),
                    _cell(_rejections(row)),
                    _cell(row.status),
                ]
            )
            + " |"
        )
    lines.append("")
    return "\n".join(lines)


def write_report(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rejections(row: LiveRow) -> str:
    return ", ".join(row.guardrail_rejections) if row.guardrail_rejections else "none"


def _cell(value: str) -> str:
    return value.replace("|", "/")
