"""Bare URLs are linked by every Markdown writer: pages, work items and comments."""

from __future__ import annotations

import base64
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pycrdt import Doc, XmlElement, XmlFragment, XmlText

from planecli.api.live_doc import LiveServerUnavailable, fragment_tree, replace_content
from planecli.utils.markdown_html import markdown_to_html
from tests.test_autolink import _backend, _create, link
from tests.test_commands.test_documents import _session_backend, _wire_session
from tests.test_commands.test_work_item_description import (
    IMG,
    _sent_on_create,
    _sent_on_update,
    _wi_commands,
)

URL = "https://x.io/a"
LINKED = f'<p>see <a href="{URL}">{URL}</a></p>'


# ---------------------------------------------------------------- pages


async def test_doc_create_links_bare_urls():
    assert await _create(_backend(), content=f"see {URL}") == LINKED


async def test_doc_update_links_bare_urls():
    from planecli.commands.documents import update

    backend = _backend()
    page = "11111111-1111-1111-1111-111111111111"
    with patch("planecli.commands.documents.get_pages_backend", return_value=backend):
        await update(page, content=f"see {URL}", project="ARC", json=True)
    assert backend.update_page.call_args.args[3] == LINKED


async def test_doc_links_identifiers_and_urls_together():
    html = await _create(_backend(), content=f"ARC-1 see {URL}/ARC-2")
    assert html == f'<p>{link("ARC-1")} see <a href="{URL}/ARC-2">{URL}/ARC-2</a></p>'


async def test_doc_no_autolink_leaves_urls_as_text():
    html = await _create(_backend(), content=f"see {URL}", autolink=False)
    assert html == f"<p>see {URL}</p>"


async def test_doc_html_content_keeps_urls_as_text():
    assert await _create(_backend(), content=f"<p>{URL}</p>", html=True) == f"<p>{URL}</p>"


# ---------------------------------------------------------------- work items


async def test_wi_create_links_bare_urls():
    with _wi_commands() as client:
        from planecli.commands.work_items import create

        await create("T", project="P", description=f"see {URL}")
    assert _sent_on_create(client) == LINKED


@pytest.mark.parametrize("image", [None, ["x.png"]])
async def test_wi_update_links_bare_urls(image):
    with _wi_commands() as client:
        from planecli.commands.work_items import update

        await update("P-1", description=f"see {URL}", image=image)
    assert _sent_on_update(client) == LINKED + (IMG if image else "")


async def test_wi_block_html_keeps_urls_as_text():
    html = f"<p>see {URL}</p>"
    with _wi_commands() as client:
        from planecli.commands.work_items import create

        await create("T", project="P", description=html)
    assert _sent_on_create(client) == html


# ---------------------------------------------------------------- the page's Yjs document


def _fake_convert(html: str) -> dict:
    """Stands in for /live/convert-document/: one paragraph of text and link marks."""
    from html.parser import HTMLParser

    doc = Doc()
    paragraph = doc.get("default", type=XmlFragment).children.append(XmlElement("paragraph", {}))
    text = paragraph.children.append(XmlText())
    runs: list[tuple[str, dict]] = []

    class Runs(HTMLParser):
        href = None

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.href = dict(attrs)["href"]

        def handle_endtag(self, tag):
            if tag == "a":
                self.href = None

        def handle_data(self, data):
            runs.append((data, {"link": {"href": self.href}} if self.href else {}))

    Runs().feed(html)
    # Insert back to front so no run inherits the formatting of the one before it.
    for data, marks in reversed(runs):
        text.insert(0, data, marks or None)
    return {
        "description_binary": base64.b64encode(doc.get_update()).decode(),
        "description_json": {"type": "doc"},
    }


def _runs(body: bytes) -> list:
    doc = Doc()
    doc.apply_update(body)
    return fragment_tree(doc, "default")[0][2][0][1]


def _paragraph(*runs: tuple[str, str | None]) -> list:
    return [(text, {"link": {"href": href}} if href else {}) for text, href in runs]


# A bare URL and a [text](url) link, with prose around them; non-ASCII moves offsets.
MARKDOWN = "São https://x.io/São then [docs](https://x.io/d) end"
EXPECTED = _paragraph(
    ("São ", None),
    ("https://x.io/São", "https://x.io/S%C3%A3o"),
    (" then ", None),
    ("docs", "https://x.io/d"),
    (" end", None),
)


def test_replace_content_keeps_each_link_on_its_own_text():
    doc = Doc()
    body = base64.b64decode(_fake_convert(markdown_to_html(MARKDOWN))["description_binary"])
    replace_content(doc, body, None)
    assert _runs(doc.get_update()) == EXPECTED


def _page_backend(stored: bytes = b""):
    backend = _session_backend()
    _wire_session(backend, stored=stored)
    backend._convert = MagicMock(side_effect=_fake_convert)
    return backend


async def test_page_link_reaches_the_live_server(monkeypatch):
    from tests.test_live_doc import FakeServer

    server = FakeServer("p1", Doc())
    monkeypatch.setattr("websockets.sync.client.connect", lambda url, **kw: server)
    backend = _page_backend()
    backend.stored = replace(backend.stored, cookie_value="c")  # what FakeServer accepts
    backend._await_persisted = AsyncMock()

    await backend.update_page("proj-1", "p1", None, markdown_to_html(MARKDOWN))

    assert _runs(server.doc.get_update()) == EXPECTED


async def test_page_link_reaches_the_stored_document_without_the_live_server():
    backend = _page_backend()
    sent = {}

    def patch_(path, payload):
        sent.update(payload)
        backend.client.get_bytes.return_value = base64.b64decode(payload["description_binary"])

    backend.client.patch.side_effect = patch_
    html = markdown_to_html(MARKDOWN)
    with patch("planecli.api.live_doc.write_page", side_effect=LiveServerUnavailable("down")):
        await backend.update_page("proj-1", "p1", None, html)

    assert _runs(base64.b64decode(sent["description_binary"])) == EXPECTED
    assert sent["description_html"] == html
