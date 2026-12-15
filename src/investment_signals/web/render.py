"""Turn a generated brief into HTML the page can show."""

import re

import markdown
import nh3
from markupsafe import Markup

_TAGS = {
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
_CELL = re.compile(r"<td(?:\s[^>]*)?>(.*?)</td>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


def render_brief_html(source: str) -> Markup:
    """Render our own markdown and drop anything that is not a document tag."""

    text = _COMMENT.sub("", source)
    html = markdown.markdown(text, extensions=["tables", "sane_lists"])
    clean = nh3.clean(html, tags=_TAGS, attributes={"td": {"data-label"}, "th": {"data-label"}})
    return Markup(_label_cells(clean))


def _label_cells(html: str) -> str:
    """Add column names so a narrow layout can stack each cell."""

    def one(table: re.Match[str]) -> str:
        body = table.group(0).replace("<table>", '<table class="cards-on-narrow">', 1)
        headers = [_plain(header) for header in _HEADER.findall(body)]
        if not headers:
            return body
        cursor = {"n": 0}

        def cell(match: re.Match[str]) -> str:
            label = headers[cursor["n"] % len(headers)]
            cursor["n"] += 1
            return f'<td data-label="{_attr(label)}">{match.group(1)}</td>'

        return _CELL.sub(cell, body)

    return _TABLE.sub(one, html)


def _plain(value: str) -> str:
    return _TAG.sub("", value).strip()


def _attr(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
