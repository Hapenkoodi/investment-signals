"""The front-page summary of a brief. Figures in the status line are counted."""

import re
from dataclasses import dataclass

from investment_signals.core.guardrails import figures
from investment_signals.core.storage import SpanRecord

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
# The start of the line that code writes under a paragraph.
SOURCES = "Sources: ["
_NOTE = re.compile(r"^### .*(notes|Notes)\s*$")


@dataclass(frozen=True)
class AiSummary:
    """Model prose plus counts taken from the run, not typed by hand."""

    headline: str
    sentences: tuple[str, ...]
    agents: int
    injections: int
    model_numbers: int

    @property
    def status(self) -> str:
        agents = "agent" if self.agents == 1 else "agents"
        blocked = "injection blocked" if self.injections == 1 else "injections blocked"
        numbers = "number from the model" if self.model_numbers == 1 else "numbers from the model"
        return (
            f"{self.agents} {agents} · {self.injections} {blocked} · {self.model_numbers} {numbers}"
        )


def ai_summary(markdown: str, spans: list[SpanRecord]) -> AiSummary | None:
    """Read the summary the model wrote and count agents, blocks, and figures."""

    headline, sentences = _summary(markdown)
    if not headline and not sentences:
        return None
    return AiSummary(
        headline=headline,
        sentences=tuple(sentences[:3]),
        agents=sum(1 for span in spans if span.name.startswith("agent.")),
        injections=sum(1 for span in spans if span.name == "guardrail.injection"),
        model_numbers=len(figures("\n".join(_model_lines(markdown)))),
    )


def _summary(markdown: str) -> tuple[str, list[str]]:
    lines = _section(markdown, "## Summary")
    headline = ""
    prose: list[str] = []
    for line in lines:
        if line.startswith("### "):
            headline = line[4:].strip()
        elif line.startswith("Reading order") or line.startswith("- "):
            continue
        elif line.strip() and not line.startswith(SOURCES):
            prose.append(line.strip())
    sentences: list[str] = []
    for paragraph in prose:
        for sentence in _SENTENCE.split(paragraph):
            text = sentence.strip()
            if text:
                sentences.append(text)
            if len(sentences) == 3:
                return headline, sentences
    return headline, sentences


def _model_lines(markdown: str) -> list[str]:
    """Prose the model wrote. Tables, quotes, and code lists are left out."""

    kept = list(_section(markdown, "## Summary"))
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        if _NOTE.match(lines[index]):
            index += 1
            while index < len(lines) and not lines[index].startswith("#"):
                kept.append(lines[index])
                index += 1
            continue
        index += 1
    return [
        line
        for line in kept
        if line.strip()
        and not line.startswith("|")
        and not line.startswith(">")
        and not line.startswith("- ")
        and not line.startswith("Reading order")
        and not line.startswith(SOURCES)
    ]


def _section(markdown: str, heading: str) -> list[str]:
    lines = markdown.splitlines()
    try:
        start = lines.index(heading) + 1
    except ValueError:
        return []
    body: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        body.append(line)
    return body
