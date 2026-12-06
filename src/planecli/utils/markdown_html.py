"""Convert Markdown written for a document into the HTML Plane's editor stores.

Documents are long-form: headings, lists, tables and code blocks matter, so
they go through a CommonMark parser instead of the paragraph-only
``body_to_html`` used for comments. ``html_to_markdown`` is the reverse.
"""

from __future__ import annotations

import re

_BETWEEN_TAGS = re.compile(r">\s*\n\s*<")
_PRE = re.compile(r"(<pre[\s>].*?</pre>)", re.DOTALL)


def markdown_to_html(text: str) -> str:
    """CommonMark with tables and strikethrough to compact HTML; empty text: one empty paragraph."""
    from markdown_it import MarkdownIt

    if not text.strip():
        return "<p></p>"
    md = MarkdownIt("commonmark", {"linkify": False}).enable(["table", "strikethrough"])
    html = md.render(text).strip()
    # Newlines between block tags are not content; the editor would keep some
    # of them as stray whitespace. Code blocks keep theirs.
    parts = _PRE.split(html)
    return "".join(p if p.startswith("<pre") else _BETWEEN_TAGS.sub("><", p) for p in parts)
