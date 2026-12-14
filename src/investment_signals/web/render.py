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


def render_brief_html(source: str) -> Markup:
    """Render our own markdown and drop anything that is not a document tag."""

    text = _COMMENT.sub("", source)
    html = markdown.markdown(text, extensions=["tables", "sane_lists"])
    clean = nh3.clean(html, tags=_TAGS)
    return Markup(clean)
