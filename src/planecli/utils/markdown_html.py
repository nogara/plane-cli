"""Convert Markdown written for Plane into the HTML its editor stores.

The API stores HTML verbatim and parses no Markdown, so documents, work item
descriptions and comments are converted here by a CommonMark parser.
``html_to_markdown`` is the reverse.

Work item identifiers (ABC-123) of known projects, and bare http(s) URLs, can be
turned into links. This happens on the parsed tokens, so code, links and raw HTML
are never rewritten. Only the project prefix is checked, not that the number
exists.
"""

from __future__ import annotations

import re
from typing import Any, Collection, Iterator
from urllib.parse import quote

_BETWEEN_TAGS = re.compile(r">\s*\n\s*<")
_PRE = re.compile(r"(<pre[\s>].*?</pre>)", re.DOTALL)


# Not glued to a word, a hyphenated name or a file extension.
_IDENTIFIER = re.compile(r"(?<![\w.-])([A-Z0-9]*[A-Z][A-Z0-9]*)-[1-9][0-9]*(?![\w-]|\.\w)")
# linkify is off, so a bare URL is ordinary text: find it, to leave it alone.
_URL = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9+.-]*://|\bwww\.|\bmailto:"
    r"|(?<![\w-])(?:[\w-]+\.)+[A-Za-z]{2,}(?::\d+)?[/?#])\S*"
)
# A bare URL that gets linked: URL punctuation in ASCII, and any other non-ASCII
# character except space, invisible characters and the quotes, brackets and CJK
# punctuation of the surrounding prose. _URL above matches all of these and more.
_HTTP_URL = re.compile(
    r"https?://(?:[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]"
    r"|[^\x00-\x9f\s\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff"
    r"«»“”„。、，．；：！？（）［］｛｝【】〔〕〈〉《》「」『』])+"
)
# Trailing punctuation is the sentence's, and so is a closing bracket with no partner.
_URL_TRAIL = ".,;:!?)]}…‘’"
_BRACKETS = {")": "(", "]": "[", "}": "{"}
_NON_ASCII = re.compile(r"[^\x00-\x7f]+")
# Text that opens with a block tag is editor HTML already.
_BLOCK_HTML = re.compile(r"<(p|h[1-6]|ul|ol|div|table|pre|blockquote|hr|img|figure)[\s/>]", re.I)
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


def _link(token: Any, links: list[tuple[int, str, str]]) -> list[Any]:
    """Split a text token around the (start, text, href) links found in it."""
    from markdown_it.token import Token

    def text(content: str) -> Any:
        return Token("text", "", 0, content=content)

    out: list[Any] = []
    done = 0
    for start, label, href in links:
        out += [
            text(token.content[done:start]),
            Token("link_open", "a", 1, attrs={"href": href}),
            text(label),
            Token("link_close", "a", -1),
        ]
        done = start + len(label)
    return [*out, text(token.content[done:])] if out else [token]


def _trim_url(url: str) -> str:
    """The URL without the punctuation that follows it in the sentence."""
    while url[-1] in _URL_TRAIL:
        opener = _BRACKETS.get(url[-1])
        if opener and url.count(opener) >= url.count(url[-1]):
            break
        url = url[:-1]
    return url


def _links(
    text: str, projects: Collection[str], browse_url: str, link_urls: bool
) -> list[tuple[int, str, str]]:
    """The links to make in a run of prose, in order."""
    links = [
        (m.start(), m[0], f"{browse_url}{m[0]}/") for m in _identifiers(text) if m[1] in projects
    ]
    if link_urls:
        for match in _HTTP_URL.finditer(text):
            url = _trim_url(match[0])
            # Only non-ASCII is encoded: the ASCII in the URL stays as typed.
            href = _NON_ASCII.sub(lambda m: quote(m[0]), url)
            links.append((match.start(), url, href))
    return sorted(links)


def markdown_to_html(
    text: str,
    *,
    projects: Collection[str] = (),
    browse_url: str = "",
    link_urls: bool = False,
) -> str:
    """CommonMark with tables and strikethrough to compact HTML; empty text: one empty paragraph.

    An identifier whose prefix is in ``projects`` becomes a link to
    ``browse_url`` followed by the identifier. ``link_urls`` links bare URLs.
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
            if prose:
                children += _link(token, _links(token.content, projects, browse_url, link_urls))
            else:
                children.append(token)
        block.children = children
    html = md.renderer.render(tokens, md.options, env).strip()
    # Newlines between block tags are not content; the editor would keep some
    # of them as stray whitespace. Code blocks keep theirs.
    parts = _PRE.split(html)
    return "".join(p if p.startswith("<pre") else _BETWEEN_TAGS.sub("><", p) for p in parts)


def editor_html(text: str, *, link_urls: bool = False) -> str:
    """The editor HTML for text a user typed: block HTML as given, else from Markdown."""
    stripped = text.strip()
    if _BLOCK_HTML.match(stripped):
        return stripped
    return markdown_to_html(text, link_urls=link_urls)
