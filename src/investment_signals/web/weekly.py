"""The weekly brief as a short message for a phone.

This module writes the brief and the text of the message. It sends nothing: a
scheduler runs ``investment-signals weekly`` and delivers what it prints. The
message leaves this machine, so it has no amounts, weights, or returns.
"""

import asyncio
import logging
import re
from datetime import date, timedelta

from investment_signals.core.guardrails import injection_phrase
from investment_signals.core.llm import poe_model_choices
from investment_signals.core.poe_usage import PoeCapError
from investment_signals.plugins.investing.pipeline import run_brief
from investment_signals.settings import SettingsError, effective_settings, load_stored
from investment_signals.web.jobs import brief_config
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import view_portfolio
from investment_signals.web.start_brief import poe_brief_of
from investment_signals.web.summary import ai_summary

logger = logging.getLogger(__name__)

AHEAD_DAYS = 7
MAX_DATES = 8
_LINE = 400
# A chat app makes a link of a bare host name too, and OpenClaw attaches the file of a MEDIA line.
_ACTIVE = re.compile(
    r"\b[\w-]+\.[a-z]{2,}\b|(?i:://|\bwww\.|\bmedia\s*:|\w\.(?:com|net|org|info|io|app|xyz)\b)"
)
_MARKUP = str.maketrans("", "", "*`[]<>|~\\")
_CELL = re.compile(r"(?<!\\)\|")
_ALERT = re.compile(r"^- \*\*(warning|watch|info)\*\* `", re.MULTILINE)
_ALERT_WORDS = (("warning", "warning", "warnings"), ("watch", "to watch", "to watch"))
# This app wrote their text. Another error can quote the model or a value of the portfolio.
_OWN_ERRORS = (SettingsError, PoeCapError)


def weekly_message(paths: WebPaths, *, today: date | None = None) -> tuple[str, bool]:
    """The message, and whether there is a brief. A failure is a message too."""

    try:
        return _write(paths, today or date.today()), True
    except Exception as exc:
        logger.exception("the weekly brief was not written")
        own = next((item for item in (exc, exc.__cause__) if isinstance(item, _OWN_ERRORS)), None)
        reason = str(own) if own is not None else "The reason is in the log of the scheduled run."
        return f"The weekly brief was not written.\n\n{reason}", False


def _write(paths: WebPaths, today: date) -> str:
    stored = load_stored(paths.settings_path)
    chosen = effective_settings(stored)
    model = ""
    if chosen.provider == "poe":
        # A brief already written today is sent as it is, so a repeated run spends no points.
        saved = poe_brief_of(paths, view_portfolio(paths).name, today)
        if saved is not None:
            return compose(
                saved.brief_markdown, saved.id, saved.provider, today, chosen.dashboard_url
            )
        names = poe_model_choices(stored_models=stored.poe_models, stored_model=stored.poe_model)
        model = names[0] if names else ""
    result = asyncio.run(run_brief(brief_config(paths, chosen.provider, model)))
    return compose(result.markdown, result.run_id, result.provider, today, chosen.dashboard_url)


def compose(markdown: str, run_id: str, provider: str, today: date, address: str = "") -> str:
    """The message of one brief. Dates and counts are read from the parts that code wrote."""

    # The example market stands still, so its week starts from the date of the brief.
    day = _as_of(markdown) or today if "**Market data:** fixture" in markdown else today
    parts = [f"Weekly brief {day.isoformat()}"]
    summary = ai_summary(markdown, []) if provider != "fake" else None
    if summary is not None:
        parts.append(plain(summary.headline))
        parts.append(" ".join(text for line in summary.sentences if (text := plain(line))))
    else:
        parts.append("No AI model wrote a summary for this brief.")
    parts.append(_alerts(markdown))
    parts.append(_dates(markdown, day))
    if address:
        parts.append(f"Read the brief: {address}/runs/{run_id}")
    parts.append("Not financial advice.")
    return "\n\n".join(part for part in parts if part)


def plain(text: str) -> str:
    """One line of plain words. Text with a link, a file, or an instruction is left out."""

    line = " ".join(text.replace("&lt;", "").replace("&gt;", "").split()).translate(_MARKUP)
    if _ACTIVE.search(line) or injection_phrase(line):
        return ""
    return line if len(line) <= _LINE else line[: _LINE - 1].rstrip() + "…"


def _as_of(markdown: str) -> date | None:
    found = re.search(r"^\*\*As of:\*\* (\d{4}-\d{2}-\d{2})", markdown, re.MULTILINE)
    return date.fromisoformat(found.group(1)) if found else None


def _alerts(markdown: str) -> str:
    levels = _ALERT.findall(_part(markdown, "## Alerts"))
    counts = []
    for level, one, many in _ALERT_WORDS:
        count = levels.count(level)
        if count:
            counts.append(f"{count} {one if count == 1 else many}")
    return f"Alerts: {', '.join(counts) or 'none'}."


def _dates(markdown: str, day: date) -> str:
    section = _part(markdown, "## Calendar and releases")
    if not section:
        # The section is turned off in Settings.
        return ""
    rows = []
    for line in section.split("\n### Releases", 1)[0].splitlines():
        cells = [cell.strip() for cell in _CELL.split(line)[1:-1]]
        if len(cells) != 5 or not re.match(r"\d{4}-\d{2}-\d{2}", cells[0]):
            continue
        if day <= date.fromisoformat(cells[0][:10]) <= day + timedelta(days=AHEAD_DAYS):
            name = plain(cells[2]) or plain(cells[1]) or "A company"
            rows.append(f"- {cells[0]} {name}: {plain(cells[3])}")
    if not rows:
        return f"No known company dates in the next {AHEAD_DAYS} days."
    shown = rows[:MAX_DATES]
    if len(rows) > MAX_DATES:
        shown.append(f"- and {len(rows) - MAX_DATES} more")
    return "\n".join([f"Dates in the next {AHEAD_DAYS} days:", *shown])


def _part(markdown: str, heading: str) -> str:
    """The text under one ``##`` heading."""

    found = re.search(
        rf"^{re.escape(heading)}\n(.*?)(?=^## |\Z)", markdown, re.MULTILINE | re.DOTALL
    )
    return found.group(1) if found else ""
