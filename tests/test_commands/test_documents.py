"""Tests for document (page) commands."""

from __future__ import annotations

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


# ---------------------------------------------------------------- session backend

BINARY_B64 = "AQID"  # bytes 01 02 03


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


def _convert_ok():
    return MagicMock(
        status_code=200,
        json=lambda: {"description_binary": BINARY_B64, "description_json": {"type": "doc"}},
    )


@patch("requests.post")
async def test_session_update_writes_binary_through_description_endpoint(mock_post):
    backend = _session_backend()
    mock_post.return_value = _convert_ok()
    backend.client.get_bytes.return_value = b"\x01\x02\x03"
    backend.client.get.return_value = {"id": "p1", "name": "Doc"}

    await backend.update_page("proj-1", "p1", None, "<p>hi</p>")

    assert mock_post.call_args[0][0] == "https://plane.example.com/live/convert-document/"
    assert mock_post.call_args.kwargs["json"] == {
        "description_html": "<p>hi</p>",
        "variant": "document",
    }
    path, payload = backend.client.patch.call_args[0]
    assert path == "/api/workspaces/ws/projects/proj-1/pages/p1/description/"
    assert payload == {
        "description_binary": BINARY_B64,
        "description_html": "<p>hi</p>",
        "description_json": {"type": "doc"},
    }


@patch("requests.post")
async def test_session_update_fails_when_stored_binary_differs(mock_post):
    """ADR-0007: the editor shows the binary, so a write whose binary did not
    land must fail, not report success."""
    from planecli.exceptions import APIError

    backend = _session_backend()
    mock_post.return_value = _convert_ok()
    backend.client.get_bytes.return_value = b"old"

    with pytest.raises(APIError, match="not saved"):
        await backend.update_page("proj-1", "p1", None, "<p>hi</p>")


async def test_session_update_title_verified():
    from planecli.exceptions import APIError

    backend = _session_backend()
    backend.client.get.return_value = {"id": "p1", "name": "Old"}

    with pytest.raises(APIError, match="title was not changed"):
        await backend.update_page("proj-1", "p1", "New", None)
    backend.client.patch.assert_called_once_with(
        "/api/workspaces/ws/projects/proj-1/pages/p1/", {"name": "New"}
    )


@patch("requests.post")
async def test_session_create_posts_title_then_writes_body(mock_post):
    backend = _session_backend()
    mock_post.return_value = _convert_ok()
    backend.client.post.return_value = {"id": "p9"}
    backend.client.get_bytes.return_value = b"\x01\x02\x03"
    backend.client.get.return_value = {"id": "p9", "name": "T"}

    page = await backend.create_page("proj-1", "T", "<p>x</p>")

    assert page["id"] == "p9"
    assert backend.client.post.call_args[0] == (
        "/api/workspaces/ws/projects/proj-1/pages/",
        {"name": "T", "description_html": "<p></p>"},
    )
    assert backend.client.patch.call_args[0][0].endswith("/pages/p9/description/")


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
