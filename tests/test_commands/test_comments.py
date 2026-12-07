"""Tests for work item comment commands."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from plane.errors import PlaneError

from planecli.commands.comments import _enrich_comment


async def _posted(body: str, command: str = "create") -> str:
    """The comment_html that comment create/update sends for a --body value."""
    from planecli.commands import comments

    sdk = AsyncMock(return_value=MagicMock(model_dump=lambda: {"id": "c1"}))
    resolve = AsyncMock(return_value=({"id": "item-1"}, "p1"))
    with (
        patch.object(comments, "get_client"),
        patch.object(comments, "get_workspace", return_value="ws"),
        patch.object(comments, "resolve_work_item_across_projects_async", resolve),
        patch.object(comments, "run_sdk", sdk),
        patch.object(comments, "run_sdk_once", sdk),
        patch("planecli.cache.invalidate_resource", new_callable=AsyncMock),
    ):
        if command == "create":
            await comments.create("ABC-1", body=body)
        else:
            await comments.update("c1", issue="ABC-1", body=body)
    return sdk.await_args.args[-1].comment_html


def _a(url: str) -> str:
    return f'<a href="{url}">{url}</a>'


@pytest.mark.parametrize("command", ["create", "update"])
@pytest.mark.parametrize(
    "body, expected",
    [
        ("[texto](https://a/1)", '<p><a href="https://a/1">texto</a></p>'),
        ("**https://a/1**", f"<p><strong>{_a('https://a/1')}</strong></p>"),
        ("**bold**", "<p><strong>bold</strong></p>"),
        ("- a\n- https://b/2", f"<ul><li>a</li><li>{_a('https://b/2')}</li></ul>"),
        ("1. a\n2. b", "<ol><li>a</li><li>b</li></ol>"),
        ("``a ` b``", "<p><code>a ` b</code></p>"),
        ("~~~\nx < y\n~~~", "<pre><code>x &lt; y\n</code></pre>"),
        ("one\ntwo", "<p>one two</p>"),
    ],
)
async def test_comment_body_is_markdown(command, body, expected):
    assert await _posted(body, command) == expected


@pytest.mark.parametrize(
    "body, expected",
    [
        ("see https://a/1, ok", f"<p>see {_a('https://a/1')}, ok</p>"),
        ("见 https://a/1。下一条", f"<p>见 {_a('https://a/1')}。下一条</p>"),
        (
            "https://a/x_y_z?p=1&q=2",
            f"<p>{_a('https://a/x_y_z?p=1&amp;q=2')}</p>",
        ),
        ("<https://a/1>", f"<p>{_a('https://a/1')}</p>"),
        ("`https://a/1`", "<p><code>https://a/1</code></p>"),
        ("```\nhttps://a/1\n```", "<pre><code>https://a/1\n</code></pre>"),
        (
            "[see https://y](https://x)",
            '<p><a href="https://x">see https://y</a></p>',
        ),
        (
            '<a href="https://x">x</a> and https://y',
            f'<p><a href="https://x">x</a> and {_a("https://y")}</p>',
        ),
        ("ABC-123", "<p>ABC-123</p>"),
    ],
)
async def test_comment_body_links_bare_urls_only_in_prose(body, expected):
    assert await _posted(body) == expected


def _linked(url: str, href: str | None = None) -> str:
    return f'<a href="{href or url}">{url}</a>'


_WIKI = "https://en.wikipedia.org/wiki/Foo_(bar)"
_SP = "https://pt.wikipedia.org/wiki/São_Paulo"
_SP_HREF = "https://pt.wikipedia.org/wiki/S%C3%A3o_Paulo"


@pytest.mark.parametrize(
    "body, expected",
    [
        # balanced brackets belong to the URL, the sentence's do not
        (_WIKI, f"<p>{_a(_WIKI)}</p>"),
        (f"(see {_WIKI}).", f"<p>(see {_a(_WIKI)}).</p>"),
        ("(see https://x.io/a_(b))", f"<p>(see {_a('https://x.io/a_(b)')})</p>"),
        ("[at https://x.io/?q[0]]", f"<p>[at {_a('https://x.io/?q[0]')}]</p>"),
        # non-ASCII: written as typed, percent-encoded in href
        (_SP, f"<p>{_linked(_SP, _SP_HREF)}</p>"),
        (
            "https://x.io/ação?q=é%20#fim.",
            f"<p>{_linked('https://x.io/ação?q=é%20#fim', 'https://x.io/a%C3%A7%C3%A3o?q=%C3%A9%20#fim')}.</p>",
        ),
        # punctuation around a non-ASCII URL stays out
        *[
            (f"{_SP}{mark}", f"<p>{_linked(_SP, _SP_HREF)}{mark}</p>")
            for mark in [*".,;:!?。，；：！？）】、」』》…’", "”"]
        ],
        (f"（{_SP}）下一条", f"<p>（{_linked(_SP, _SP_HREF)}）下一条</p>"),
        (f"“{_SP}” «{_SP}»", f"<p>“{_linked(_SP, _SP_HREF)}” «{_linked(_SP, _SP_HREF)}»</p>"),
        (f"{_SP}\u200bfim", f"<p>{_linked(_SP, _SP_HREF)}\u200bfim</p>"),
        # explicit links and code are left alone
        (f"[a (b)]({_WIKI})", f'<p><a href="{_WIKI}">a (b)</a></p>'),
        (f"[ç]({_SP})", f'<p><a href="{_SP_HREF}">ç</a></p>'),
        (f"`{_SP}_(x)`", f"<p><code>{_SP}_(x)</code></p>"),
        (f"```\n{_SP}_(x)\n```", f"<pre><code>{_SP}_(x)\n</code></pre>"),
    ],
)
async def test_comment_body_links_the_whole_url(body, expected):
    assert await _posted(body) == expected


@pytest.mark.parametrize(
    "body",
    [
        "<p>**kept** https://a/1</p>",
        '<ul>\n<li><a href="https://x">https://y</a></li>\n</ul>',
    ],
)
async def test_comment_body_in_block_html_is_stored_as_given(body):
    assert await _posted(f"  {body}\n") == body


@pytest.mark.parametrize(
    "body",
    [
        '<a href="https://x">see https://y</a>',
        '<a href="https://x">\nhttps://y</a>',
        '<img alt="from https://y" src="a1">',
    ],
)
async def test_comment_body_never_links_inside_a_link_or_a_tag(body):
    assert (await _posted(body)).count("<a ") == body.count("<a ")


def test_enrich_comment_resolves_actor_name_from_members_map():
    members_map = {"user-1": "Alice"}
    result = _enrich_comment({"actor": "user-1", "comment_html": "<p>hello</p>"}, members_map)
    assert result["actor_name"] == "Alice"
    assert result["body_markdown"] == "hello"


def test_enrich_comment_falls_back_to_uuid_without_map():
    result = _enrich_comment({"actor": "user-1", "comment_html": "<p>hi</p>"})
    assert result["actor_name"] == "user-1"


def test_enrich_comment_falls_back_to_uuid_when_member_missing():
    result = _enrich_comment({"actor": "user-x", "comment_html": ""}, {"user-1": "Alice"})
    assert result["actor_name"] == "user-x"
    assert result["body_markdown"] == ""


@patch("planecli.cache.cached_list_members", new_callable=AsyncMock)
@patch("planecli.cache.cached_list_comments", new_callable=AsyncMock)
async def test_fetch_issue_comments_sorts_and_resolves(mock_comments, mock_members):
    from planecli.commands.comments import fetch_issue_comments

    mock_members.return_value = [
        {"id": "u1", "display_name": "Alice"},
        {"id": "u2", "display_name": "Bob"},
    ]
    # Returned out of order; helper must sort oldest -> newest
    mock_comments.return_value = [
        {
            "id": "c2",
            "actor": "u2",
            "comment_html": "<p>later</p>",
            "created_at": "2026-02-11T10:00:00Z",
        },
        {
            "id": "c1",
            "actor": "u1",
            "comment_html": "<p>earlier</p>",
            "created_at": "2026-02-10T10:00:00Z",
        },
    ]

    result = await fetch_issue_comments("ws", "p1", "item-1")

    assert [c["id"] for c in result] == ["c1", "c2"]  # chronological
    assert result[0]["actor_name"] == "Alice"
    assert result[0]["body_markdown"] == "earlier"
    assert result[1]["actor_name"] == "Bob"


@patch("planecli.cache.cached_list_members", new_callable=AsyncMock)
@patch("planecli.cache.cached_list_comments", new_callable=AsyncMock)
async def test_fetch_issue_comments_returns_all(mock_comments, mock_members):
    from planecli.commands.comments import fetch_issue_comments

    mock_members.return_value = []
    mock_comments.return_value = [
        {
            "id": f"c{i}",
            "actor": "u1",
            "comment_html": "<p>x</p>",
            "created_at": f"2026-02-{i:02d}T00:00:00Z",
        }
        for i in range(1, 31)
    ]

    result = await fetch_issue_comments("ws", "p1", "item-1")
    assert len(result) == 30  # no truncation


@patch("planecli.cache.cached_list_members", new_callable=AsyncMock)
@patch("planecli.cache.cached_list_comments", new_callable=AsyncMock)
async def test_fetch_issue_comments_raises_on_failure(mock_comments, mock_members):
    from planecli.commands.comments import fetch_issue_comments

    mock_members.return_value = []
    mock_comments.side_effect = PlaneError("boom")

    with pytest.raises(PlaneError):
        await fetch_issue_comments("ws", "p1", "item-1")


@patch("planecli.cache.cached_list_members", new_callable=AsyncMock)
@patch("planecli.cache.cached_list_comments", new_callable=AsyncMock)
async def test_fetch_issue_comments_degrades_when_members_fail(mock_comments, mock_members):
    """A members-list failure is a secondary-enrichment concern: it must not
    take down comments that already loaded successfully (names fall back to
    the raw actor UUID, same as the no-map case)."""
    from planecli.commands.comments import fetch_issue_comments

    mock_members.side_effect = PlaneError("members unavailable")
    mock_comments.return_value = [
        {
            "id": "c1",
            "actor": "u1",
            "comment_html": "<p>hi</p>",
            "created_at": "2026-02-10T10:00:00Z",
        },
    ]

    result = await fetch_issue_comments("ws", "p1", "item-1")

    assert len(result) == 1
    assert result[0]["actor_name"] == "u1"  # fell back to raw UUID


@patch("planecli.commands.comments.output")
@patch("planecli.commands.comments.fetch_issue_comments", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_ls_tail_slices_most_recent(
    mock_client, mock_ws, mock_resolve, mock_fetch, mock_output
):
    from planecli.commands.comments import list_

    mock_resolve.return_value = ({"id": "item-1"}, "p1")
    mock_fetch.return_value = [
        {"id": "c1", "created_at": "t1"},
        {"id": "c2", "created_at": "t2"},
        {"id": "c3", "created_at": "t3"},
    ]

    await list_("ABC-1", limit=2)

    mock_fetch.assert_awaited_once_with("ws", "p1", "item-1")
    data = mock_output.call_args[0][0]
    assert [c["id"] for c in data] == ["c2", "c3"]  # most recent 2, still chronological


@pytest.mark.parametrize("limit", [0, -2])
@patch("planecli.commands.comments.output")
@patch("planecli.commands.comments.fetch_issue_comments", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_ls_non_positive_limit_returns_none(
    mock_client, mock_ws, mock_resolve, mock_fetch, mock_output, limit
):
    """--limit 0 or negative means "no results", matching `wi ls`'s
    `data[:limit]` semantics (where limit=0 also yields an empty list) —
    not "all comments" (0 is falsy) and not a nonsensical reversed slice."""
    from planecli.commands.comments import list_

    mock_resolve.return_value = ({"id": "item-1"}, "p1")
    mock_fetch.return_value = [
        {"id": "c1", "created_at": "t1"},
        {"id": "c2", "created_at": "t2"},
        {"id": "c3", "created_at": "t3"},
    ]

    await list_("ABC-1", limit=limit)

    data = mock_output.call_args[0][0]
    assert data == []


@patch("planecli.commands.comments.output")
@patch("planecli.commands.comments.fetch_issue_comments", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_ls_hard_fails_on_plane_error(
    mock_client, mock_ws, mock_resolve, mock_fetch, mock_output
):
    from planecli.commands.comments import list_
    from planecli.exceptions import PlaneCLIError

    mock_resolve.return_value = ({"id": "item-1"}, "p1")
    mock_fetch.side_effect = PlaneError("boom")

    with pytest.raises(PlaneCLIError):
        await list_("ABC-1", limit=50)
    mock_output.assert_not_called()


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.comments.run_sdk_once", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_create_invalidates_cache(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_invalidate
):
    from planecli.commands.comments import create

    mock_resolve.return_value = ({"id": "item-1"}, "p1")
    mock_run_sdk.return_value = MagicMock(
        model_dump=lambda: {"id": "c1", "comment_html": "<p>x</p>", "actor": "u1"}
    )

    await create("ABC-1", body="hello")

    mock_invalidate.assert_awaited_once_with("comments", "ws", "p1", "item-1")


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.comments.run_sdk", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_update_invalidates_cache(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_invalidate
):
    from planecli.commands.comments import update

    mock_resolve.return_value = ({"id": "item-1"}, "p1")
    mock_run_sdk.return_value = MagicMock(
        model_dump=lambda: {"id": "c1", "comment_html": "<p>x</p>", "actor": "u1"}
    )

    await update("comment-1", issue="ABC-1", body="edited")

    mock_invalidate.assert_awaited_once_with("comments", "ws", "p1", "item-1")


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.comments.run_sdk", new_callable=AsyncMock)
@patch(
    "planecli.commands.comments.resolve_work_item_across_projects_async",
    new_callable=AsyncMock,
)
@patch("planecli.commands.comments.get_workspace", return_value="ws")
@patch("planecli.commands.comments.get_client")
async def test_comment_delete_invalidates_cache(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_invalidate
):
    from planecli.commands.comments import delete

    mock_resolve.return_value = ({"id": "item-1"}, "p1")

    await delete("comment-1", issue="ABC-1")

    mock_invalidate.assert_awaited_once_with("comments", "ws", "p1", "item-1")


def test_enrich_comment_adds_markdown_body():
    result = _enrich_comment({"actor": "u", "comment_html": "<p>a</p><ul><li><p>b</p></li></ul>"})
    assert result["body_markdown"] == "a\n\n- b"


def test_comment_columns_html_swaps_body_column():
    from planecli.commands.comments import COMMENT_COLUMNS, comment_columns

    assert comment_columns() == COMMENT_COLUMNS
    keys = [k for k, _ in comment_columns("html")]
    assert "comment_html" in keys and "body_markdown" not in keys


def test_enrich_comment_carries_the_text_once_and_decoded():
    result = _enrich_comment(
        {
            "comment_html": "<p>a <code>&lt;div&gt;</code> &amp; more</p>",
            "comment_stripped": "a <div> & more",
        }
    )
    assert result["body_markdown"] == "a `<div>` & more"
    assert "body_text" not in result
    assert "comment_stripped" not in result
