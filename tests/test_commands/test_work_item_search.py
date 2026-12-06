"""Tests for wi search."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from planecli.commands.work_items import search


def _hit(n: int, project_id: str, ident: str) -> dict:
    return {
        "id": f"wi-{n}",
        "name": f"Login bug {n}",
        "sequence_id": n,
        "project_id": project_id,
        "project__identifier": ident,
    }


async def _search(**kwargs):
    """Run wi search against a fake server; return (rows, client)."""
    client = MagicMock()
    client.work_items._get.return_value = {
        "issues": [_hit(1, "p-fe", "FE"), _hit(2, "p-be", "BE")]
    }
    with (
        patch("planecli.commands.work_items.get_client", return_value=client),
        patch("planecli.commands.work_items.get_workspace", return_value="ws"),
        patch(
            "planecli.commands.work_items._resolve_project_id_async",
            AsyncMock(return_value="p-be"),
        ),
        patch("planecli.commands.work_items.output") as out,
    ):
        await search("login", **kwargs)
    return out.call_args[0][0], client


async def test_search_returns_the_hits_with_their_identifiers():
    rows, _ = await _search()
    assert [r["sequence_id"] for r in rows] == ["FE-1", "BE-2"]


async def test_search_sends_the_parameter_plane_reads_and_a_limit():
    _, client = await _search(limit=40)
    assert client.work_items._get.call_args.args == ("ws/work-items/search",)
    params = client.work_items._get.call_args.kwargs["params"]
    # Plane reads `search`; the SDK's `q` is kept for servers that read it.
    assert params == {"search": "login", "q": "login", "limit": 40}


async def test_search_honours_the_project():
    rows, client = await _search(project="Backend")
    assert [r["sequence_id"] for r in rows] == ["BE-2"]
    params = client.work_items._get.call_args.kwargs["params"]
    assert params["project_id"] == "p-be"
    assert params["workspace_search"] == "false"
