"""Convert Markdown written for a document into the HTML Plane's editor stores.

Documents are long-form: headings, lists, tables and code blocks matter, so
they go through a CommonMark parser instead of the paragraph-only
``body_to_html`` used for comments. ``html_to_markdown`` is the reverse.

Work item identifiers (ABC-123) of known projects can be turned into links to
the web app. This happens on the parsed tokens, so code, links and raw HTML are
never rewritten. Only the project prefix is checked, not that the number exists.
"""

from __future__ import annotations

import re
from typing import Any, Collection, Iterator

_BETWEEN_TAGS = re.compile(r">\s*\n\s*<")
_PRE = re.compile(r"(<pre[\s>].*?</pre>)", re.DOTALL)


# Not glued to a word, a hyphenated name or a file extension.
_IDENTIFIER = re.compile(r"(?<![\w.-])([A-Z0-9]*[A-Z][A-Z0-9]*)-[1-9][0-9]*(?![\w-]|\.\w)")
# linkify is off, so a bare URL is ordinary text: find it, to leave it alone.
_URL = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9+.-]*://|\bwww\.|\bmailto:"
    r"|(?<![\w-])(?:[\w-]+\.)+[A-Za-z]{2,}(?::\d+)?[/?#])\S*"
)
# Raw HTML elements whose text must stay as written.
_RAW_TAG = re.compile(r"<(/?)(?:a|code|pre)(?=[\s>/])", re.IGNORECASE)


def _parser() -> Any:
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark", {"linkify": False}).enable(["table", "strikethrough"])


def _prose(children: list[Any]) -> Iterator[tuple[Any, bool]]:
    """Each inline token, and whether it is prose that may receive a link."""
    depth = 0
    for token in children:
        if token.type == "link_open":
            depth += 1
        elif token.type == "link_close":
            depth -= 1
        elif token.type == "html_inline":
            tag = _RAW_TAG.match(token.content)
            if tag and not token.content.endswith("/>"):
                depth = max(0, depth + (-1 if tag[1] else 1))
        yield token, token.type == "text" and depth == 0


def _identifiers(text: str) -> list[re.Match[str]]:
    urls = [m.span() for m in _URL.finditer(text)]
    return [
        m
        for m in _IDENTIFIER.finditer(text)
        if not any(start <= m.start() < end for start, end in urls)
    ]


def work_item_prefixes(text: str) -> set[str]:
    """Project prefixes of the identifiers in the Markdown that could become links."""
    return {
        match[1]
        for block in _parser().parse(text)
        for token, prose in _prose(block.children or [])
        if prose
        for match in _identifiers(token.content)
    }


def _link(token: Any, projects: Collection[str], browse_url: str) -> list[Any]:
    """Split a text token around the identifiers of known projects."""
    from markdown_it.token import Token

    def text(content: str) -> Any:
        return Token("text", "", 0, content=content)

    out: list[Any] = []
    done = 0
    for match in _identifiers(token.content):
        if match[1] not in projects:
            continue
        out += [
            text(token.content[done : match.start()]),
            Token("link_open", "a", 1, attrs={"href": f"{browse_url}{match[0]}/"}),
            text(match[0]),
            Token("link_close", "a", -1),
        ]
        done = match.end()
    return [*out, text(token.content[done:])] if out else [token]


def markdown_to_html(text: str, *, projects: Collection[str] = (), browse_url: str = "") -> str:
    """CommonMark with tables and strikethrough to compact HTML; empty text: one empty paragraph.

    An identifier whose prefix is in ``projects`` becomes a link to
    ``browse_url`` followed by the identifier.
    """
    if not text.strip():
        return "<p></p>"
    md = _parser()
    env: dict[str, Any] = {}
    tokens = md.parse(text, env)
    for block in tokens:
        if block.children is None:
            continue
        children: list[Any] = []
        for token, prose in _prose(block.children):
            if token.type == "softbreak":
                # A newline between two tags would be dropped below, gluing words.
                token.type, token.content = "text", " "
            children += _link(token, projects, browse_url) if prose and projects else [token]
        block.children = children
    html = md.renderer.render(tokens, md.options, env).strip()
    # Newlines between block tags are not content; the editor would keep some
    # of them as stray whitespace. Code blocks keep theirs.
    parts = _PRE.split(html)
    return "".join(p if p.startswith("<pre") else _BETWEEN_TAGS.sub("><", p) for p in parts)
