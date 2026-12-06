"""Tests for document (page) commands."""

from __future__ import annotations

import base64
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from planecli.commands.documents import _enrich_doc
from planecli.utils.body_html import body_to_html


def test_enrich_doc_strips_html_to_text():
    data = _enrich_doc({"id": "p1", "name": "Doc", "description_html": "<p>hi<br/>there</p>"})
    assert data["content_text"] == "hithere"


def test_enrich_doc_empty_description():
    data = _enrich_doc({"id": "p1", "name": "Doc", "description_html": None})
    assert data["content_text"] == ""


def test_body_to_html_blank_lines_split_paragraphs():
    assert body_to_html("one\n\n\ntwo") == "<p>one</p><p>two</p>"


def test_body_to_html_single_newline_becomes_br():
    assert body_to_html("one\ntwo") == "<p>one<br/>two</p>"


def test_body_to_html_linkifies_bare_urls():
    html = body_to_html("see https://example.com/a, ok")
    assert html == '<p>see <a href="https://example.com/a">https://example.com/a</a>, ok</p>'


def test_body_to_html_linkify_keeps_trailing_punctuation_outside_anchor():
    html = body_to_html("visit https://plane.so.")
    assert html == '<p>visit <a href="https://plane.so">https://plane.so</a>.</p>'


def test_body_to_html_backticks_become_code():
    assert body_to_html("run `make test` now") == "<p>run <code>make test</code> now</p>"


def test_body_to_html_inline_code_is_escaped_and_not_linkified():
    html = body_to_html("use `https://x.io <b>` here")
    assert html == "<p>use <code>https://x.io &lt;b&gt;</code> here</p>"


def test_body_to_html_fenced_block_becomes_pre_code():
    html = body_to_html("before\n\n```py\nprint('<x>')\n```\n\nafter")
    assert html == "<p>before</p><pre><code>print(&#x27;&lt;x&gt;&#x27;)</code></pre><p>after</p>"


# ---------------------------------------------------------------- content input


def test_markdown_to_html_keeps_structure_compact():
    from planecli.utils.markdown_html import markdown_to_html

    html = markdown_to_html("# Title\n\n- a\n- b\n\n**x** `c`")
    assert html == (
        "<h1>Title</h1><ul><li>a</li><li>b</li></ul><p><strong>x</strong> <code>c</code></p>"
    )


def test_markdown_to_html_code_block_keeps_newlines():
    from planecli.utils.markdown_html import markdown_to_html

    html = markdown_to_html("```\n<a>\n<b>\n```")
    assert "&lt;a&gt;\n&lt;b&gt;" in html


def test_markdown_to_html_empty_is_empty_paragraph():
    from planecli.utils.markdown_html import markdown_to_html

    assert markdown_to_html("  \n") == "<p></p>"


def test_read_body_html_flag_passes_html_through():
    from planecli.commands.documents import _read_body

    assert _read_body("<h2>x</h2>", None, True) == "<h2>x</h2>"


def test_read_body_rejects_content_and_file():
    from planecli.commands.documents import _read_body
    from planecli.exceptions import ValidationError

    with pytest.raises(ValidationError):
        _read_body("a", "f.md", False)


def test_read_body_reads_file(tmp_path):
    from planecli.commands.documents import _read_body

    f = tmp_path / "doc.md"
    f.write_text("## Hi")
    assert _read_body(None, str(f), False) == "<h2>Hi</h2>"


# ---------------------------------------------------------------- token backend


def _token_backend():
    from planecli.api.pages import TokenPages

    config = MagicMock(base_url="https://plane.example.com", api_key="key", workspace="ws")
    with patch("planecli.api.client.get_config", return_value=config):
        return TokenPages()


def _resp(status=200, body=None):
    r = MagicMock(status_code=status, content=b"x" if body is not None else b"")
    r.json.return_value = body
    r.text = ""
    return r


@patch("requests.request")
async def test_token_update_patches_v1_url(mock_request):
    backend = _token_backend()
    mock_request.return_value = _resp(body={"id": "p1", "name": "Doc"})

    await backend.update_page("proj-1", "doc-uuid", "Doc", "<p>a</p>")

    method, url = mock_request.call_args[0]
    assert method == "PATCH"
    assert url == "https://plane.example.com/api/v1/workspaces/ws/projects/proj-1/pages/doc-uuid/"
    assert mock_request.call_args.kwargs["json"] == {"name": "Doc", "description_html": "<p>a</p>"}


@patch("requests.request")
async def test_token_workspace_page_url(mock_request):
    backend = _token_backend()
    mock_request.return_value = _resp(body={"id": "p1"})

    await backend.get_page(None, "doc-uuid")

    assert (
        mock_request.call_args[0][1]
        == "https://plane.example.com/api/v1/workspaces/ws/pages/doc-uuid/"
    )


@patch("requests.request")
async def test_token_delete_archives_before_deleting(mock_request):
    """The API refuses to delete un-archived pages and silently ignores
    unknown fields on the archive request, so delete must PATCH archived_at,
    verify it came back set, and only then DELETE."""
    backend = _token_backend()
    today = date.today().isoformat()
    mock_request.side_effect = [_resp(body={"archived_at": today}), _resp()]

    await backend.delete_page(None, "doc-uuid")

    (m1, u1), (m2, u2) = (c[0] for c in mock_request.call_args_list)
    assert (m1, m2) == ("PATCH", "DELETE")
    assert u1 == u2 == "https://plane.example.com/api/v1/workspaces/ws/pages/doc-uuid/"
    assert mock_request.call_args_list[0].kwargs["json"] == {"archived_at": today}


@patch("requests.request")
async def test_token_delete_refuses_when_archive_not_applied(mock_request):
    from planecli.exceptions import APIError

    backend = _token_backend()
    mock_request.return_value = _resp(body={"archived_at": None})

    with pytest.raises(APIError):
        await backend.delete_page(None, "doc-uuid")
    assert mock_request.call_count == 1


@patch("requests.request")
async def test_token_404_points_to_session_login(mock_request):
    from planecli.exceptions import PlaneCLIError

    backend = _token_backend()
    mock_request.return_value = _resp(404, {"error": "Page not found."})

    with pytest.raises(PlaneCLIError) as exc:
        await backend.list_pages("proj-1")
    assert "session login" in exc.value.hint


def _cursor_page(ids, cursor, more):
    return _resp(
        body={
            "results": [{"id": i, "name": i} for i in ids],
            "next_cursor": cursor,
            "next_page_results": more,
        }
    )


def _queries(mock_request):
    from urllib.parse import parse_qs, urlsplit

    return [parse_qs(urlsplit(c[0][1]).query) for c in mock_request.call_args_list]


@pytest.mark.parametrize("batches", [[["a"], ["b"]], [["a"], ["b"], ["c"]]])
@patch("requests.request")
async def test_token_list_follows_cursor(mock_request, batches):
    backend = _token_backend()
    last = len(batches) - 1
    mock_request.side_effect = [
        _cursor_page(ids, f"100:{n + 1}:0", n < last) for n, ids in enumerate(batches)
    ]

    pages = await backend.list_pages("proj-1")

    assert [p["id"] for p in pages] == [i for ids in batches for i in ids]
    assert _queries(mock_request) == [{"per_page": ["100"]}] + [
        {"per_page": ["100"], "cursor": [f"100:{n}:0"]} for n in range(1, len(batches))
    ]


@pytest.mark.parametrize("body", [[{"id": "a"}], {"results": [{"id": "a"}]}])
@patch("requests.request")
async def test_token_list_unpaginated_response(mock_request, body):
    backend = _token_backend()
    mock_request.return_value = _resp(body=body)

    assert await backend.list_pages("proj-1") == [{"id": "a"}]
    assert mock_request.call_count == 1


@patch("requests.request")
async def test_token_list_stops_on_endless_cursor(mock_request):
    """A partial list would hide pages from title lookup, so the cap raises."""
    from planecli.exceptions import APIError

    backend = _token_backend()
    mock_request.return_value = _cursor_page(["a"], "100:1:0", True)

    with pytest.raises(APIError, match="did not end"):
        await backend.list_pages("proj-1")
    assert mock_request.call_count == 100


@patch("requests.request")
async def test_token_exact_title_found_on_second_batch(mock_request):
    from planecli.api.pages import resolve_page

    backend = _token_backend()
    mock_request.side_effect = [
        _cursor_page(["a"], "100:1:0", True),
        _cursor_page(["b"], "100:2:0", False),
        _resp(body={"id": "b", "name": "b"}),
    ]

    assert (await resolve_page(backend, "proj-1", "b", exact=True))["id"] == "b"


# ---------------------------------------------------------------- session backend

def _session_backend():
    from planecli.api.pages import SessionPages
    from planecli.session import StoredSession

    stored = StoredSession(
        workspace="ws",
        base_url="https://plane.example.com",
        cookie_name="session-id",
        cookie_value="secret",
        email="me@example.com",
        created_at="2026-12-06T00:00:00+00:00",
    )
    backend = SessionPages(stored)
    backend.client = MagicMock()
    return backend


def _ydoc(body: str, title: str | None = None):
    from pycrdt import Doc, XmlElement, XmlFragment, XmlText

    doc = Doc()
    para = doc.get("default", type=XmlFragment).children.append(XmlElement("paragraph", {}))
    para.children.append(XmlText(body))
    if title is not None:
        h = doc.get("title", type=XmlFragment).children.append(
            XmlElement("heading", {"level": 1.0})
        )
        h.children.append(XmlText(title))
    return doc


def _wire_session(backend, *, page=None, stored=b""):
    """client.get answers /users/me/ and the page; get_bytes answers the stored doc."""
    page = page or {"id": "p1", "name": "Doc", "is_locked": False, "archived_at": None}

    def get(path, **kw):
        return {"id": "u1"} if path == "/api/users/me/" else page

    backend.client.get.side_effect = get
    backend.client.get_bytes.return_value = stored
    backend._convert = MagicMock(
        return_value={
            "description_binary": base64.b64encode(_ydoc("new").get_update()).decode(),
            "description_json": {"type": "doc"},
        }
    )


async def test_session_update_goes_through_live_server():
    from planecli.api.live_doc import LiveWriteResult, fragment_tree

    backend = _session_backend()
    saved = _ydoc("new", "T")
    _wire_session(backend, stored=saved.get_update())
    result = LiveWriteResult(
        state=saved.get_update(),
        body=fragment_tree(saved, "default"),
        title=fragment_tree(saved, "title"),
    )
    backend.client.get.side_effect = lambda path, **kw: (
        {"id": "u1"} if path == "/api/users/me/" else {"id": "p1", "name": "T"}
    )
    with patch("planecli.api.live_doc.write_page", return_value=result) as live:
        await backend.update_page("proj-1", "p1", "T", "<p>new</p>")

    kw = live.call_args.kwargs
    assert kw["cookie"] == "session-id=secret"
    assert kw["user_id"] == "u1"
    assert kw["title"] == "T"
    assert kw["page_id"] == "p1" and kw["project_id"] == "proj-1"
    assert fragment_tree(_load(kw["body_update"]), "default") == fragment_tree(
        _ydoc("new"), "default"
    )
    # no direct body PATCH: the live server saves the document itself
    assert all("description/" not in c[0][0] for c in backend.client.patch.call_args_list)


def _load(update: bytes):
    from pycrdt import Doc

    doc = Doc()
    doc.apply_update(update)
    return doc


async def test_session_update_fails_when_live_change_not_persisted():
    """ADR-0007: an acked change that never reaches the saved document is an error."""
    from planecli.api.live_doc import LiveWriteResult, fragment_tree
    from planecli.exceptions import APIError

    backend = _session_backend()
    backend.persist_timeout = 0
    _wire_session(backend, stored=_ydoc("old").get_update())
    acked = _ydoc("new")
    result = LiveWriteResult(
        state=acked.get_update(), body=fragment_tree(acked, "default"), title=[]
    )
    with patch("planecli.api.live_doc.write_page", return_value=result):
        with pytest.raises(APIError, match="does not hold it"):
            await backend.update_page("proj-1", "p1", None, "<p>new</p>")


async def test_session_falls_back_to_stored_document_when_live_unreachable():
    from planecli.api.live_doc import LiveServerUnavailable, fragment_tree

    backend = _session_backend()
    _wire_session(backend, stored=_ydoc("old", "Old").get_update())
    sent = {}

    def patch_(path, payload):
        if path.endswith("description/"):
            sent.update(payload)
            backend.client.get_bytes.return_value = base64.b64decode(payload["description_binary"])

    backend.client.patch.side_effect = patch_
    backend.client.get.side_effect = lambda path, **kw: (
        {"id": "u1"} if path == "/api/users/me/" else {"id": "p1", "name": "New"}
    )
    with patch("planecli.api.live_doc.write_page", side_effect=LiveServerUnavailable("down")):
        await backend.update_page("proj-1", "p1", "New", "<p>new</p>")

    written = _load(base64.b64decode(sent["description_binary"]))
    assert fragment_tree(written, "default") == fragment_tree(_ydoc("new"), "default")
    assert fragment_tree(written, "title") == fragment_tree(_ydoc("x", "New"), "title")
    assert sent["description_html"] == "<p>new</p>"


async def test_session_update_refuses_locked_page():
    from planecli.exceptions import APIError

    backend = _session_backend()
    _wire_session(backend, page={"id": "p1", "is_locked": True})
    with pytest.raises(APIError, match="locked"):
        await backend.update_page("proj-1", "p1", None, "<p>x</p>")


async def test_session_create_posts_title_then_writes_body():
    backend = _session_backend()
    backend.client.post.return_value = {"id": "p9"}
    backend.client.get.return_value = {"id": "p9", "name": "T"}
    backend._write = AsyncMock()

    page = await backend.create_page("proj-1", "T", "<p>x</p>")

    assert page["id"] == "p9"
    assert backend.client.post.call_args[0] == (
        "/api/workspaces/ws/projects/proj-1/pages/",
        {"name": "T", "description_html": "<p></p>"},
    )
    backend._write.assert_awaited_once_with("proj-1", "p9", None, "<p>x</p>")


async def test_session_get_skips_visit_tracking():
    backend = _session_backend()
    backend.client.get.return_value = {"id": "p1"}

    await backend.get_page("proj-1", "p1")

    assert backend.client.get.call_args[0][0].endswith("/pages/p1/?track_visit=false")


async def test_session_delete_archives_then_deletes():
    backend = _session_backend()
    backend.client.get.return_value = {"id": "p1", "archived_at": "2026-12-06"}

    await backend.delete_page("proj-1", "p1")

    assert backend.client.post.call_args[0][0].endswith("/pages/p1/archive/")
    backend.client.delete.assert_called_once_with("/api/workspaces/ws/projects/proj-1/pages/p1/")


async def test_session_requires_project():
    from planecli.exceptions import ValidationError

    backend = _session_backend()
    with pytest.raises(ValidationError):
        await backend.get_page(None, "p1")


async def test_resolve_page_by_exact_title():
    from planecli.api.pages import resolve_page

    backend = _session_backend()
    backend.client.get.side_effect = [
        [{"id": "a", "name": "Roadmap"}, {"id": "b", "name": "Road trip"}],
        {"id": "a", "name": "Roadmap"},
    ]

    page = await resolve_page(backend, "proj-1", "roadmap")

    assert page["id"] == "a"


async def test_resolve_page_duplicate_titles_fail():
    from planecli.api.pages import resolve_page
    from planecli.exceptions import PlaneCLIError

    backend = _session_backend()
    backend.client.get.return_value = [{"id": "a", "name": "Notes"}, {"id": "b", "name": "Notes"}]

    with pytest.raises(PlaneCLIError, match="Several documents"):
        await resolve_page(backend, "proj-1", "Notes")


def test_get_pages_backend_prefers_stored_session(tmp_path, monkeypatch):
    from planecli import session as session_mod
    from planecli.api.pages import SessionPages, get_pages_backend

    monkeypatch.setattr(session_mod, "SESSION_FILE", tmp_path / "sessions")
    monkeypatch.setattr(
        "planecli.config.resolve_workspace_target", lambda: ("ws", "https://plane.example.com")
    )
    session_mod.save_session(_stored())

    assert isinstance(get_pages_backend(), SessionPages)


def _stored():
    from planecli.session import StoredSession

    return StoredSession(
        workspace="ws",
        base_url="https://plane.example.com",
        cookie_name="session-id",
        cookie_value="secret",
        email="me@example.com",
        created_at="2026-12-06T00:00:00+00:00",
    )


async def test_resolve_page_by_unique_part_of_long_title():
    from planecli.api.pages import resolve_page

    backend = _session_backend()
    backend.client.get.side_effect = [
        [
            {"id": "a", "name": "ARC · Radar de Contas · ABM para operações B2B (v2.3)"},
            {"id": "b", "name": "ARC · Radar Financeiro — Fase 2"},
        ],
        {"id": "a"},
    ]

    page = await resolve_page(backend, "proj-1", "radar de contas")

    assert page["id"] == "a"


# ---------------------------------------------------------------- delete takes UUID or exact title

PAGE_UUID = "11111111-2222-3333-4444-555555555555"

DELETE_PAGES = [
    {"id": "a", "name": "ARC · Radar de Contas (v2.3)"},
    {"id": "b", "name": "Roadmap"},
    {"id": "c", "name": "Notes"},
    {"id": "d", "name": "notes "},
    {"id": "e", "name": ""},
]


async def _run_delete(query: str) -> AsyncMock:
    """Run `doc delete` against DELETE_PAGES; return the backend."""
    from planecli.commands import documents

    backend = AsyncMock()
    backend.list_pages.return_value = DELETE_PAGES
    backend.get_page.side_effect = lambda project_id, page_id: {"id": page_id, "name": "x"}
    with patch.object(documents, "get_pages_backend", return_value=backend):
        await documents.delete(query)
    return backend


@pytest.mark.parametrize(
    ("query", "page_id"),
    [(PAGE_UUID, PAGE_UUID), ("Roadmap", "b"), ("  ROADMAP ", "b")],
)
async def test_delete_by_uuid_or_exact_title(query, page_id):
    backend = await _run_delete(query)

    backend.delete_page.assert_awaited_once_with(None, page_id)


@pytest.mark.parametrize(
    ("query", "candidates"),
    [
        ("Notes", ["c", "d"]),  # duplicate exact titles
        ("radar de contas", ["a"]),  # partial title
        ("Raodmap", ["b"]),  # fuzzy title
    ],
)
async def test_delete_refuses_inexact_title_and_lists_candidates(query, candidates):
    from planecli.commands import documents
    from planecli.exceptions import PlaneCLIError

    backend = AsyncMock()
    backend.list_pages.return_value = DELETE_PAGES
    with patch.object(documents, "get_pages_backend", return_value=backend):
        with pytest.raises(PlaneCLIError) as exc:
            await documents.delete(query)

    assert exc.value.exit_code == 5
    names = {p["id"]: p["name"] for p in DELETE_PAGES}
    for page_id in candidates:
        assert f'"{names[page_id]}" ({page_id})' in exc.value.message
    backend.delete_page.assert_not_awaited()


@pytest.mark.parametrize(("query", "exit_code"), [("zzzzqqqq", 3), ("", 5), ("   ", 5)])
async def test_delete_unknown_or_blank_title_deletes_nothing(query, exit_code):
    from planecli.commands import documents
    from planecli.exceptions import PlaneCLIError

    backend = AsyncMock()
    backend.list_pages.return_value = DELETE_PAGES
    with patch.object(documents, "get_pages_backend", return_value=backend):
        with pytest.raises(PlaneCLIError) as exc:
            await documents.delete(query)

    assert exc.value.exit_code == exit_code
    backend.delete_page.assert_not_awaited()
