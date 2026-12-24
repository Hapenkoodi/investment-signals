"""Turn a generated brief into HTML the page can show."""

import itertools
import re
from collections.abc import Container
from html import unescape

import markdown
import nh3
from markupsafe import Markup

from investment_signals.core.citations import heading_anchor
from investment_signals.web.links import linked

# A table with fewer columns than this fits a phone as it is.
_CARD_COLUMNS = 4

_TAGS = {
    "a",
    "h1",
    "h2",
    "h3",
    "h4",
    "p",
    "ul",
    "ol",
    "li",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "strong",
    "em",
    "blockquote",
    "code",
    "pre",
    "hr",
    "br",
}
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_TABLE = re.compile(r"<table>.*?</table>", re.DOTALL)
_HEADER = re.compile(r"<th(?:\s[^>]*)?>(.*?)</th>", re.DOTALL)
_CELL = re.compile(r"<td(\s[^>]*)?>(.*?)</td>", re.DOTALL)
_RIGHT = re.compile(r'(<t[hd]) style="text-align: right;">')
_TAG = re.compile(r"<[^>]+>")
_HEADING = re.compile(r"<h2>(.*?)</h2>", re.DOTALL)
_ANY_HEADING = re.compile(r"<(h[2-4])>(.*?)</\1>", re.DOTALL)
_LINK = re.compile(r'<a(?: href="#([^"]*)")?>(.*?)</a>', re.DOTALL)
_SECTION = re.compile(r'<h2 id="(section-\d+)">(.*?)</h2>', re.DOTALL)


def render_brief_html(
    source: str, *, stock_pages: Container[str] = (), static: bool = False
) -> Markup:
    """Render our own markdown and drop anything that is not a document tag.

    A link in the text is dropped too, unless it leads to a heading of the same
    brief, as the sources of a paragraph do. The other links are added here, from
    a Ticker column to the page of a security in ``stock_pages``.
    """

    text = _COMMENT.sub("", source)
    html = markdown.markdown(text, extensions=["tables", "sane_lists"])
    # The table syntax says which columns are figures. A style attribute is not let through.
    clean = nh3.clean(
        _RIGHT.sub(r'\1 class="num">', html),
        tags=_TAGS,
        attributes={"td": {"data-label"}, "th": {"data-label"}, "a": {"href"}},
        attribute_filter=_only_inside,
        link_rel=None,
        allowed_classes={"td": {"num"}, "th": {"num"}},
    )
    return Markup(_label_cells(_link_headings(_number_sections(clean)), stock_pages, static))


def brief_sections(brief_html: str) -> list[tuple[str, Markup]]:
    """The id and the title of each section of a rendered brief, for its contents list."""

    return [(anchor, Markup(title)) for anchor, title in _SECTION.findall(brief_html)]


def _number_sections(html: str) -> str:
    count = itertools.count(1)
    return _HEADING.sub(lambda h: f'<h2 id="section-{next(count)}">{h.group(1)}</h2>', html)


def _only_inside(tag: str, name: str, value: str) -> str | None:
    if tag == "a" and name == "href" and not value.startswith("#"):
        return None
    return value


def _link_headings(html: str) -> str:
    """Point each link at the id of its heading. A link without a heading becomes text."""

    wanted = {target for target, _text in _LINK.findall(html) if target}
    ids: dict[str, str] = {}
    for anchor, title in _SECTION.findall(html):
        ids.setdefault(heading_anchor(_words(title)), anchor)

    def name(match: re.Match[str]) -> str:
        tag, title = match.groups()
        slug = heading_anchor(_words(title))
        if slug not in wanted or slug in ids:
            return match.group(0)
        ids[slug] = f"source-{len(ids)}"
        return f'<{tag} id="{ids[slug]}">{title}</{tag}>'

    def link(match: re.Match[str]) -> str:
        target, text = match.groups()
        return f'<a href="#{ids[target]}">{text}</a>' if target in ids else text

    linked_html = _LINK.sub(link, _ANY_HEADING.sub(name, html))
    return linked_html.replace('<p>Sources: <a href="#', '<p class="sources">Sources: <a href="#')


def _words(title: str) -> str:
    return unescape(_plain(title))


def _label_cells(html: str, stock_pages: Container[str], static: bool) -> str:
    """Add column names so a narrow layout can stack each cell, and link the tickers."""

    def one(table: re.Match[str]) -> str:
        body = table.group(0)
        headers = [_plain(header) for header in _HEADER.findall(body)]
        if not headers:
            return body
        if len(headers) >= _CARD_COLUMNS:
            body = body.replace("<table>", '<table class="cards-on-narrow">', 1)
        cursor = {"n": 0}

        def cell(match: re.Match[str]) -> str:
            label = headers[cursor["n"] % len(headers)]
            cursor["n"] += 1
            text = match.group(2)
            figure = ' class="num"' if 'class="num"' in (match.group(1) or "") else ""
            if label == "Ticker" and text.strip() in stock_pages:
                text = linked(text, text.strip(), stock_pages, static=static)
            return f'<td{figure} data-label="{_attr(label)}">{text}</td>'

        return _CELL.sub(cell, body)

    return _TABLE.sub(one, html)


def _plain(value: str) -> str:
    return _TAG.sub("", value).strip()


def _attr(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
