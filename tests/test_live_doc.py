"""Tests for writing a page through the live (collaboration) server (ADR-0010)."""

from __future__ import annotations

import pytest
from pycrdt import Doc, XmlElement, XmlFragment, XmlText

from planecli.api import live_doc
from planecli.api.live_doc import (
    MSG_AUTH,
    MSG_SYNC,
    MSG_SYNC_STATUS,
    SYNC_STEP1,
    SYNC_STEP2,
    SYNC_UPDATE,
    _Reader,
    encode_message,
    fragment_tree,
    replace_content,
)
from planecli.exceptions import APIError


def _doc_with(body: str, title: str | None = None) -> Doc:
    doc = Doc()
    frag = doc.get("default", type=XmlFragment)
    para = frag.children.append(XmlElement("paragraph", {}))
    text = para.children.append(XmlText())
    text.insert(0, body)
    if title is not None:
        tf = doc.get("title", type=XmlFragment)
        h = tf.children.append(XmlElement("heading", {"level": 1.0}))
        h.children.append(XmlText(title))
    return doc


def _converted(heading: str) -> bytes:
    doc = Doc()
    frag = doc.get("default", type=XmlFragment)
    h = frag.children.append(XmlElement("heading", {"level": 2.0}))
    t = h.children.append(XmlText())
    t.insert(0, heading)
    p = frag.children.append(XmlElement("paragraph", {}))
    t2 = p.children.append(XmlText())
    t2.insert(0, "bold", {"bold": {}})
    return doc.get_update()


def test_var_uint_round_trip():
    msg = encode_message("doc-1", 300, 70000, b"\x01\x02", "hé")
    r = _Reader(msg)
    assert r.var_string() == "doc-1"
    assert r.var_uint() == 300
    assert r.var_uint() == 70000
    assert r.var_bytes() == b"\x01\x02"
    assert r.var_string() == "hé"


def test_replace_content_swaps_body_and_title_keeping_formatting():
    doc = _doc_with("old body", "Old")
    replace_content(doc, _converted("New"), "New title")
    assert fragment_tree(doc, "default") == [
        ("heading", {"level": 2.0}, [("text", [("New", {})])]),
        ("paragraph", {}, [("text", [("bold", {"bold": {}})])]),
    ]
    assert fragment_tree(doc, "title") == [
        ("heading", {"level": 1.0}, [("text", [("New title", {})])])
    ]


def test_replace_content_title_only_keeps_body():
    doc = _doc_with("keep me", "Old")
    replace_content(doc, None, "T")
    assert fragment_tree(doc, "default") == [("paragraph", {}, [("text", [("keep me", {})])])]


def test_replace_merges_into_a_concurrent_editor():
    """The update the CLI sends, applied by an editor holding the same document,
    yields the new content there too (not a duplicate or a merge of both)."""
    server = _doc_with("old", "Old")
    editor = Doc()
    editor.apply_update(server.get_update())
    cli = Doc()
    cli.apply_update(server.get_update())
    before = cli.get_state()
    replace_content(cli, _converted("New"), "New")
    editor.apply_update(cli.get_update(before))
    assert fragment_tree(editor, "default") == fragment_tree(cli, "default")
    assert fragment_tree(editor, "title") == fragment_tree(cli, "title")


class FakeServer:
    """Answers like Hocuspocus 2.15: auth, sync step2 + step1, then acks."""

    def __init__(self, page_id: str, server_doc: Doc, scope: str = "read-write", ack: int = 1):
        self.page_id = page_id
        self.doc = server_doc
        self.scope = scope
        self.ack = ack
        self.outbox: list[bytes] = []
        self.received_updates: list[bytes] = []

    def send(self, raw: bytes) -> None:
        r = _Reader(raw)
        assert r.var_string() == self.page_id
        kind = r.var_uint()
        p = self.page_id
        if kind == MSG_AUTH:
            assert r.var_uint() == 0
            token = r.var_string()
            assert '"cookie": "session-id=c"' in token
            self.outbox.append(encode_message(p, MSG_AUTH, 2, self.scope))
        elif kind == MSG_SYNC:
            sync = r.var_uint()
            payload = r.var_bytes()
            if sync == SYNC_STEP1:
                self.outbox.append(
                    encode_message(p, MSG_SYNC, SYNC_STEP2, self.doc.get_update(payload))
                )
                self.outbox.append(encode_message(p, MSG_SYNC, SYNC_STEP1, self.doc.get_state()))
            elif sync in (SYNC_STEP2, SYNC_UPDATE):
                if payload:
                    self.doc.apply_update(payload)
                if sync == SYNC_UPDATE:
                    self.received_updates.append(payload)
                self.outbox.append(encode_message(p, MSG_SYNC_STATUS, self.ack))

    def recv(self, timeout=None):
        return self.outbox.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _write(monkeypatch, server: FakeServer, **kw):
    monkeypatch.setattr(
        "websockets.sync.client.connect", lambda url, **kwargs: server, raising=True
    )
    return live_doc.write_page(
        base_url="https://plane.example.com",
        workspace="ws",
        project_id="proj",
        page_id=server.page_id,
        user_id="u1",
        cookie="session-id=c",
        **kw,
    )


def test_write_page_applies_change_on_server(monkeypatch):
    server = FakeServer("p1", _doc_with("old", "Old"))
    result = _write(monkeypatch, server, body_update=_converted("New"), title="New")
    assert len(server.received_updates) == 1
    assert fragment_tree(server.doc, "default") == result.body
    assert fragment_tree(server.doc, "title") == result.title
    assert fragment_tree(server.doc, "title")[0][2] == [("text", [("New", {})])]


def test_write_page_read_only_scope_fails(monkeypatch):
    server = FakeServer("p1", _doc_with("old"), scope="readonly")
    with pytest.raises(APIError, match="read-only"):
        _write(monkeypatch, server, body_update=_converted("x"), title=None)


def test_write_page_negative_ack_fails(monkeypatch):
    server = FakeServer("p1", _doc_with("old"), ack=0)
    with pytest.raises(APIError, match="did not accept"):
        _write(monkeypatch, server, body_update=_converted("x"), title=None)


def test_write_page_unreachable_is_live_server_unavailable(monkeypatch):
    def refuse(url, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr("websockets.sync.client.connect", refuse)
    with pytest.raises(live_doc.LiveServerUnavailable):
        live_doc.write_page(
            base_url="https://plane.example.com",
            workspace="ws",
            project_id="proj",
            page_id="p1",
            user_id="u1",
            cookie="session-id=c",
            body_update=None,
            title="x",
        )


def test_live_url():
    assert live_doc.live_url("https://plane.example.com", "ws", "proj") == (
        "wss://plane.example.com/live/collaboration?"
        "documentType=project_page&projectId=proj&workspaceSlug=ws"
    )
