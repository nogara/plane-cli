"""Tests for auto-linking work item identifiers in document Markdown."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from planecli.utils.markdown_html import markdown_to_html, work_item_prefixes

BASE = "https://plane.example.com/acme/browse/"


def render(text: str) -> str:
    return markdown_to_html(text, projects={"ARC", "A2B"}, browse_url=BASE)


def link(identifier: str) -> str:
    return f'<a href="{BASE}{identifier}/">{identifier}</a>'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ARC-162", f"<p>{link('ARC-162')}</p>"),
        ("see ARC-1, A2B-2.", f"<p>see {link('ARC-1')}, {link('A2B-2')}.</p>"),
        ("(ARC-1/ARC-2)", f"<p>({link('ARC-1')}/{link('ARC-2')})</p>"),
        ("**ARC-3**", f"<p><strong>{link('ARC-3')}</strong></p>"),
        ("## ARC-4", f"<h2>{link('ARC-4')}</h2>"),
        ("- ARC-5", f"<ul><li>{link('ARC-5')}</li></ul>"),
    ],
)
def test_links_identifiers_of_known_projects(text, expected):
    assert render(text) == expected


def test_links_inside_table_cells():
    assert f"<td>{link('ARC-9')}</td>" in render("| a |\n|---|\n| ARC-9 |")


@pytest.mark.parametrize(
    "text",
    [
        # not a project of the workspace
        "UTF-8 and ISO-9001",
        # not an identifier
        "arc-1 ARC-0 ARC-007 XARC-1 ARC-1a ARC-1-fix re-ARC-1 ARC-1.pdf",
        # code
        "`ARC-1`",
        "```\nARC-1\n```",
        "    ARC-1",
        # existing links and images
        "[ARC-1](https://x.io)",
        "[see **ARC-1** here](https://x.io)",
        "[ref ARC-1][r]\n\n[r]: https://x.io",
        "![ARC-1](https://x.io/a.png)",
        "<https://x.io/ARC-1>",
        # bare URLs
        "https://x.io/browse/ARC-1/",
        "https://x.io/?q=ARC-1",
        "www.x.io/ARC-1",
        "x.io/browse/ARC-1",
        # raw HTML
        '<a href="https://x.io">ARC-1</a>',
        "text <code>ARC-1</code>",
        "<div>\nARC-1\n</div>",
    ],
)
def test_leaves_everything_else_alone(text):
    assert render(text) == markdown_to_html(text)


def test_links_after_a_closed_link_or_html_anchor():
    assert link("ARC-2") in render("[x](https://x.io) ARC-2")
    assert link("ARC-2") in render('<a href="https://x.io">x</a> ARC-2')


def test_links_on_consecutive_lines_stay_separate_words():
    assert render("ARC-1\nARC-2") == f"<p>{link('ARC-1')} {link('ARC-2')}</p>"
    assert markdown_to_html("**a**\n**b**") == "<p><strong>a</strong> <strong>b</strong></p>"


def test_without_projects_nothing_is_linked():
    assert markdown_to_html("ARC-1") == "<p>ARC-1</p>"


def test_work_item_prefixes_lists_only_linkable_candidates():
    assert work_item_prefixes("ARC-1 UTF-8 `COD-1` [LNK-1](u) https://x.io/URL-1") == {
        "ARC",
        "UTF",
    }
    assert work_item_prefixes("no ids here") == set()


# ---------------------------------------------------------------- commands


def _backend(identifiers=("ARC",)):
    backend = MagicMock()
    backend.workspace = "acme"
    backend.base_url = "https://plane.example.com"
    backend.project_identifiers = AsyncMock(return_value=set(identifiers))
    backend.resolve_project = AsyncMock(return_value={"id": "proj"})
    backend.create_page = AsyncMock(return_value={"id": "p1", "name": "T"})
    backend.get_page = AsyncMock(return_value={"id": "p1", "name": "T"})
    backend.update_page = AsyncMock(return_value={"id": "p1", "name": "T"})
    return backend


PAGE = "11111111-1111-1111-1111-111111111111"


async def _create(backend, **kwargs):
    from planecli.commands.documents import create

    with patch("planecli.commands.documents.get_pages_backend", return_value=backend):
        await create(title="T", project="ARC", json=True, **kwargs)
    return backend.create_page.call_args.args[2]


async def test_create_links_by_default():
    assert await _create(_backend(), content="ARC-1") == f"<p>{link('ARC-1')}</p>"


async def test_update_links_by_default():
    from planecli.commands.documents import update

    backend = _backend()
    with patch("planecli.commands.documents.get_pages_backend", return_value=backend):
        await update(PAGE, content="ARC-1", project="ARC", json=True)
    assert backend.update_page.call_args.args[3] == f"<p>{link('ARC-1')}</p>"


async def test_no_autolink_leaves_text_and_skips_the_project_list():
    backend = _backend()
    assert await _create(backend, content="ARC-1", autolink=False) == "<p>ARC-1</p>"
    backend.project_identifiers.assert_not_called()


async def test_html_content_is_passed_through():
    backend = _backend()
    assert await _create(backend, content="<p>ARC-1</p>", html=True) == "<p>ARC-1</p>"
    backend.project_identifiers.assert_not_called()


async def test_no_candidate_costs_no_request():
    backend = _backend()
    await _create(backend, content="plain text")
    backend.project_identifiers.assert_not_called()


# ---------------------------------------------------------------- backends


async def test_token_backend_reads_the_cached_project_list():
    from planecli.api.pages import TokenPages

    backend = TokenPages.__new__(TokenPages)
    backend.workspace = "acme"
    cached = AsyncMock(return_value=[{"identifier": "ARC"}, {"identifier": None}])
    with patch("planecli.cache.cached_list_projects", cached):
        assert await backend.project_identifiers() == {"ARC"}
    cached.assert_awaited_once_with("acme")


@pytest.mark.parametrize(
    ("configured", "web"),
    [
        ("https://plane.example.com", "https://plane.example.com"),
        ("https://api.plane.so", "https://app.plane.so"),
    ],
)
def test_token_backend_links_to_the_web_app(configured, web):
    from planecli.api.pages import TokenPages

    config = MagicMock(base_url=configured, workspace="acme")
    with patch("planecli.api.client.get_config", return_value=config):
        assert TokenPages().base_url == web


async def test_session_backend_fetches_the_project_list_once():
    from planecli.api.pages import SessionPages
    from planecli.session import StoredSession

    stored = MagicMock(spec=StoredSession)
    stored.workspace = "acme"
    stored.base_url = "https://plane.example.com"
    with patch("planecli.session.SessionClient") as client_cls:
        client = client_cls.return_value
        client.get.return_value = [{"id": "proj", "identifier": "ARC", "name": "Arc"}]
        backend = SessionPages(stored)
        await backend.resolve_project("ARC")
        assert await backend.project_identifiers() == {"ARC"}
    client.get.assert_called_once_with("/api/workspaces/acme/projects/")
