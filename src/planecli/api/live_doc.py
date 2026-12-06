"""Write a page through Plane's collaboration (live) server, as one more editor would.

Plane's editor keeps a page as a Yjs document held by the live server (Hocuspocus
2.x) while anyone has it open, and saves that document to the database itself. A
write that goes to the database directly is overwritten by the next save of an open
editor. This module joins the page's collaboration session over its websocket,
replaces the body (``default`` fragment) and the title (``title`` fragment) in one
Yjs transaction, and sends that as a normal update: open editors receive it live,
and the live server saves it like any other edit. See ADR-0010.

Wire format (Hocuspocus 2.15): every message is ``varString(documentName)``,
``varUint(messageType)``, then a payload. Auth (2): ``Token=0 + varString(token)``
from the client; ``PermissionDenied=1 + reason`` or ``Authenticated=2 + scope`` from
the server. Sync (0): y-protocols ``step1=0 + stateVector``, ``step2=1 + update``,
``update=2 + update``. SyncStatus (8): ``varUint(1|0)``, the server's ack of an update.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlparse

from planecli.exceptions import APIError

MSG_SYNC = 0
MSG_AUTH = 2
MSG_SYNC_STATUS = 8
SYNC_STEP1 = 0
SYNC_STEP2 = 1
SYNC_UPDATE = 2
AUTH_TOKEN = 0
AUTH_DENIED = 1
AUTH_OK = 2

_TIMEOUT = 20


class LiveServerUnavailable(Exception):
    """The collaboration server could not be reached or did not speak the protocol."""


# ------------------------------------------------------------------ encoding


def _write_var_uint(out: bytearray, n: int) -> None:
    while n > 0x7F:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    out.append(n)


def _write_var_bytes(out: bytearray, data: bytes) -> None:
    _write_var_uint(out, len(data))
    out.extend(data)


def _write_var_string(out: bytearray, text: str) -> None:
    _write_var_bytes(out, text.encode())


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def var_uint(self) -> int:
        n = shift = 0
        while True:
            b = self.data[self.pos]
            self.pos += 1
            n |= (b & 0x7F) << shift
            if b < 0x80:
                return n
            shift += 7

    def var_bytes(self) -> bytes:
        size = self.var_uint()
        chunk = self.data[self.pos : self.pos + size]
        self.pos += size
        return bytes(chunk)

    def var_string(self) -> str:
        return self.var_bytes().decode()


def encode_message(document: str, msg_type: int, *parts: int | bytes | str) -> bytes:
    """``document``, ``msg_type`` then each part: int as varUint, bytes/str length-prefixed."""
    out = bytearray()
    _write_var_string(out, document)
    _write_var_uint(out, msg_type)
    for part in parts:
        if isinstance(part, int):
            _write_var_uint(out, part)
        elif isinstance(part, str):
            _write_var_string(out, part)
        else:
            _write_var_bytes(out, part)
    return bytes(out)


# ------------------------------------------------------------------ Yjs content


def _copy_children(source: Any, target: Any) -> None:
    """Append deep copies of ``source``'s XML children to ``target`` (both integrated)."""
    from pycrdt import XmlElement, XmlText

    for child in source.children:
        if isinstance(child, XmlText):
            text = target.children.append(XmlText())
            for content, attrs in child.diff():
                if isinstance(content, str):
                    text.insert(len(text), content, attrs)
                else:
                    text.insert_embed(len(text), content, attrs)
        else:
            element = target.children.append(XmlElement(child.tag, dict(child.attributes)))
            _copy_children(child, element)


def replace_content(doc: Any, body_update: bytes | None, title: str | None) -> None:
    """Replace the body and/or title fragments of ``doc`` inside one transaction.

    ``body_update`` is a whole Yjs document (from /live/convert-document/) whose
    ``default`` fragment becomes the new body. The title fragment holds one level-1
    heading, as Plane's editor writes it.
    """
    from pycrdt import Doc, XmlElement, XmlFragment, XmlText

    source = None
    if body_update is not None:
        src_doc = Doc()
        src_doc.apply_update(body_update)
        source = src_doc.get("default", type=XmlFragment)

    with doc.transaction():
        if source is not None:
            body = doc.get("default", type=XmlFragment)
            del body.children[0 : len(body.children)]
            _copy_children(source, body)
        if title is not None:
            fragment = doc.get("title", type=XmlFragment)
            del fragment.children[0 : len(fragment.children)]
            heading = fragment.children.append(XmlElement("heading", {"level": 1.0}))
            if title:
                heading.children.append(XmlText(title))


def _tree(node: Any) -> list:
    from pycrdt import XmlText

    out: list = []
    for child in node.children:
        if isinstance(child, XmlText):
            out.append(("text", [(c, a or {}) for c, a in child.diff()]))
        else:
            out.append((child.tag, dict(child.attributes), _tree(child)))
    return out


def fragment_tree(doc: Any, name: str) -> list:
    """One fragment of a Yjs document as plain data, comparable regardless of encoding order."""
    from pycrdt import XmlFragment

    return _tree(doc.get(name, type=XmlFragment))


# ------------------------------------------------------------------ session


@dataclass
class LiveWriteResult:
    """The full state after the write, as the live server holds it."""

    state: bytes
    body: list
    title: list


def live_url(base_url: str, workspace: str, project_id: str) -> str:
    parsed = urlparse(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    query = urlencode(
        {"documentType": "project_page", "projectId": project_id, "workspaceSlug": workspace}
    )
    return f"{scheme}://{parsed.netloc}/live/collaboration?{query}"


def write_page(
    *,
    base_url: str,
    workspace: str,
    project_id: str,
    page_id: str,
    user_id: str,
    cookie: str,
    body_update: bytes | None,
    title: str | None,
) -> LiveWriteResult:
    """Join the page's collaboration session, apply the change, and wait for the ack.

    Raises LiveServerUnavailable when the websocket or handshake fails before any
    change was sent (the caller may fall back), and APIError when the server refuses
    the write (read-only access, denied, or no ack).
    """
    from pycrdt import Doc
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    # The live server reads the cookie from the token and calls Plane's API with it.
    token = json.dumps({"id": user_id, "cookie": cookie})
    url = live_url(base_url, workspace, project_id)
    live: _LiveDoc | None = None
    try:
        with connect(
            url,
            additional_headers={"Cookie": cookie, "Origin": base_url},
            user_agent_header="planecli",
            open_timeout=_TIMEOUT,
            max_size=None,
        ) as ws:
            live = _LiveDoc(ws, page_id, Doc())
            live.send(MSG_AUTH, AUTH_TOKEN, token)
            live.await_auth()
            live.send(MSG_SYNC, SYNC_STEP1, live.doc.get_state())
            live.await_sync()

            before = live.doc.get_state()
            replace_content(live.doc, body_update, title)
            live.send_update(live.doc.get_update(before))
            live.sent_change = True
            live.await_acks()
            doc = live.doc
    except (OSError, TimeoutError, WebSocketException) as e:
        if live is None or not live.sent_change:
            raise LiveServerUnavailable(str(e)) from e
        raise APIError(f"the live server connection broke after the change was sent ({e}).")
    return LiveWriteResult(
        state=doc.get_update(),
        body=fragment_tree(doc, "default"),
        title=fragment_tree(doc, "title"),
    )


class _LiveDoc:
    """One document's side of the conversation, counting the acks still owed.

    The server acks (SyncStatus) every step-2 and update the client sends, in order,
    so the change is accepted once every ack owed has arrived and all were positive.
    """

    def __init__(self, ws: Any, page_id: str, doc: Any) -> None:
        self.ws = ws
        self.page_id = page_id
        self.doc = doc
        self.acks_owed = 0
        self.sent_change = False

    def send(self, msg_type: int, *parts: int | bytes | str) -> None:
        self.ws.send(encode_message(self.page_id, msg_type, *parts))

    def send_update(self, update: bytes) -> None:
        self.send(MSG_SYNC, SYNC_UPDATE, update)
        self.acks_owed += 1

    def messages(self):
        """Yield (type, reader) for this document's messages, with a deadline."""
        deadline = time.monotonic() + _TIMEOUT
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for the live server")
            raw = self.ws.recv(timeout=remaining)
            if isinstance(raw, str):
                continue
            reader = _Reader(raw)
            if reader.var_string() != self.page_id:
                continue
            msg_type = reader.var_uint()
            if msg_type == MSG_SYNC_STATUS:
                self.acks_owed -= 1
                if reader.var_uint() != 1:
                    raise APIError("the live server did not accept the change (read-only?).")
            yield msg_type, reader

    def await_auth(self) -> None:
        for msg_type, reader in self.messages():
            if msg_type != MSG_AUTH:
                continue
            kind = reader.var_uint()
            if kind == AUTH_DENIED:
                raise APIError(f"the live server refused the session: {reader.var_string()}.")
            if kind == AUTH_OK:
                if reader.var_string() != "read-write":
                    raise APIError("the live server gave read-only access to this document.")
                return

    def handle_sync(self, reader: _Reader) -> int:
        """Handle one sync message; return its sync type."""
        sync_type = reader.var_uint()
        payload = reader.var_bytes()
        if sync_type == SYNC_STEP1:
            # The server asks for what we have that it lacks.
            self.send(MSG_SYNC, SYNC_STEP2, self.doc.get_update(payload))
            self.acks_owed += 1
        elif payload:
            self.doc.apply_update(payload)
        return sync_type

    def await_sync(self) -> None:
        for msg_type, reader in self.messages():
            if msg_type == MSG_SYNC and self.handle_sync(reader) == SYNC_STEP2:
                return

    def await_acks(self) -> None:
        if self.acks_owed <= 0:
            return
        for msg_type, reader in self.messages():
            if msg_type == MSG_SYNC:
                self.handle_sync(reader)  # concurrent edits from open editors
            if self.acks_owed <= 0:
                return
