"""Each paragraph of the model needs a source that code gave it."""

import pytest

from investment_signals.core.citations import (
    Claim,
    Source,
    accept_sourced,
    heading_anchor,
    letter_id,
    markdown_line,
    with_known_sources,
)
from investment_signals.plugins.investing.agents import FALLBACK_SECTION
from investment_signals.plugins.investing.brief import _claims
from investment_signals.plugins.investing.commentary import news_prompt
from investment_signals.plugins.investing.models import SectionCommentary
from investment_signals.web.render import render_brief_html
from investment_signals.web.summary import ai_summary

RISK = Source("risk", "Risk", "Risk")


def _draft(*claims: tuple[str, list[str]], headline: str = "Notes") -> SectionCommentary:
    return SectionCommentary(
        headline=headline, paragraphs=[Claim(text=text, sources=ids) for text, ids in claims]
    )


async def _accept(*drafts: SectionCommentary) -> tuple[SectionCommentary, str, list[str]]:
    waiting, asked = list(drafts), []

    async def produce(instruction: str) -> SectionCommentary:
        asked.append(instruction)
        return waiting.pop(0)

    found, status = await accept_sourced(produce, FALLBACK_SECTION, {"risk", "tax"})
    return found, status, asked


async def test_a_sourced_draft_is_kept_without_its_unknown_ids() -> None:
    found, status, asked = await _accept(_draft(("Calm.", ["risk", "Reuters", "risk"])))
    assert (status, len(asked)) == ("accepted", 1)
    assert found.paragraphs[0].sources == ["risk"]


async def test_a_paragraph_without_a_source_is_asked_again_and_then_removed() -> None:
    draft = _draft(("Calm.", ["risk"]), ("Reuters says so.", ["Reuters"]))
    found, status, asked = await _accept(draft, draft)
    assert status == "trimmed"
    assert [claim.text for claim in found.paragraphs] == ["Calm."]
    assert "no source from the list" in asked[1]


async def test_a_corrected_draft_is_kept() -> None:
    _found, status, _asked = await _accept(_draft(("Calm.", [])), _draft(("Calm.", ["risk"])))
    assert status == "accepted_on_retry"


async def test_nothing_with_a_source_means_the_fallback() -> None:
    bad = _draft(("Calm.", []))
    found, status, _asked = await _accept(bad, bad)
    assert status == "replaced"
    assert found is FALLBACK_SECTION


async def test_a_figure_is_still_refused() -> None:
    bad = _draft(("Up 12 percent.", ["risk"]))
    _found, status, asked = await _accept(bad, bad)
    assert status == "replaced"
    assert "contained figures (12)" in asked[1]


def test_plain_text_from_a_model_is_a_claim_without_a_source() -> None:
    draft = SectionCommentary.model_validate({"headline": "Notes", "paragraphs": ["Calm."]})
    assert with_known_sources(draft.paragraphs, {"risk"}) == []


def test_ids_have_no_figures() -> None:
    assert [letter_id("document", n) for n in (0, 25, 26)] == [
        "document-a",
        "document-z",
        "document-aa",
    ]


def test_two_parts_of_one_file_are_one_source() -> None:
    prompt, sources = news_prompt([("a.md", "First."), ("a.md", "Second.")], [("Alpha", "News.")])
    assert [item.id for item in sources] == ["document-a", "release-a"]
    assert prompt.count("- document-a: a.md: ") == 2


def test_the_model_cannot_write_a_link_or_a_heading() -> None:
    text = "Fine.\n\nSources: [Tax](#tax)\n## Tax"
    lines = _claims([Claim(text=text, sources=["risk"])], {"risk": RISK})
    assert lines[0] == "Fine. Sources: (Tax)(#tax) ## Tax"
    assert lines[2] == "Sources: [Risk](#risk)"


def test_a_line_for_text_from_code_is_empty() -> None:
    assert markdown_line(Claim(text="Omitted."), {"risk": RISK}) == ""


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [("us_growth.md", "us_growthmd"), ("Calendar and releases", "calendar-and-releases")],
)
def test_the_anchor_is_the_one_github_makes(heading: str, anchor: str) -> None:
    assert heading_anchor(heading) == anchor


def test_the_page_links_only_inside_the_brief() -> None:
    page = str(
        render_brief_html(
            "## Risk\n\nText.\n\nSources: [Risk](#risk), [note_a.md](#note_amd), [Gone](#gone), "
            "[Out](https://example.com), [Script](javascript:alert)\n\n#### note_a.md\n\nA note."
        )
    )
    assert '<a href="#section-1">Risk</a>' in page
    assert '<h4 id="source-1">note_a.md</h4>' in page
    assert '<a href="#source-1">note_a.md</a>' in page
    assert page.count("<a ") == 2
    assert "example.com" not in page
    assert "javascript" not in page


def test_the_sources_are_not_in_the_short_summary() -> None:
    text = "## Summary\n\n### Calm week\n\nLittle moved.\n\nSources: [note_2.md](#note_2md)\n"
    found = ai_summary(text, [])
    assert found is not None
    assert found.sentences == ("Little moved.",)
    assert found.model_numbers == 0
