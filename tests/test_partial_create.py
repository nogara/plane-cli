"""wi create must not leave the caller to retry and duplicate (and POSTs are not retried)."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from plane.errors import HttpError
from tenacity import wait_none

from planecli.api.async_sdk import run_sdk
from planecli.commands.work_items import create
from planecli.exceptions import APIError, ResourceNotFoundError

WI = "planecli.commands.work_items"


@pytest.fixture(autouse=True)
def _fast_retry():
    original = run_sdk.retry.wait
    run_sdk.retry.wait = wait_none()
    yield
    run_sdk.retry.wait = original


def _client() -> MagicMock:
    client = MagicMock()
    item = MagicMock()
    item.model_dump.return_value = {"id": "wi-uuid", "name": "T", "sequence_id": 7}
    client.work_items.create.return_value = item
    return client


async def _create(client, resolve_module=None, **kwargs):
    with (
        patch(f"{WI}.get_client", return_value=client),
        patch(f"{WI}.get_workspace", return_value="ws"),
        patch(f"{WI}._resolve_project_id_async", AsyncMock(return_value="p-1")),
        patch(
            f"{WI}.resolve_module_async",
            resolve_module or AsyncMock(return_value={"id": "m-1", "name": "Auth"}),
        ),
        patch(f"{WI}.output_single"),
        patch("planecli.cache.invalidate_resource", AsyncMock()),
        patch(
            "planecli.cache.cached_list_projects",
            AsyncMock(return_value=[{"id": "p-1", "identifier": "FE"}]),
        ),
    ):
        await create("T", project="P", **kwargs)


async def test_failed_module_step_says_the_item_exists():
    client = _client()
    client.modules.add_work_items.side_effect = HttpError("slow down", status_code=429)
    with pytest.raises(APIError) as error:
        await _create(client, module="Auth")
    assert "FE-7 (wi-uuid) was created" in error.value.message
    assert "Do not run create again" in error.value.message
    assert error.value.exit_code == 4
    assert client.modules.add_work_items.call_count == 1


async def test_unknown_module_fails_before_the_item_is_created():
    client = _client()
    missing = AsyncMock(side_effect=ResourceNotFoundError("Module", "x"))
    with pytest.raises(ResourceNotFoundError):
        await _create(client, resolve_module=missing, module="x")
    client.work_items.create.assert_not_called()


async def test_create_is_not_retried_on_429():
    client = _client()
    client.work_items.create.side_effect = HttpError("slow down", status_code=429)
    with pytest.raises(APIError):
        await _create(client)
    assert client.work_items.create.call_count == 1


def test_no_post_goes_through_the_retrying_wrapper():
    posts = {"create", "_post", "post", "_app_post_json", "add_work_items", "transfer_work_items"}
    offenders = []
    for path in Path("src/planecli").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "run_sdk"):
                continue
            target = node.args[0] if node.args else None
            name = getattr(target, "attr", getattr(target, "id", ""))
            # Removing a relation is a POST that is safe to repeat.
            removal = "/remove" in ast.unparse(node)
            if name in posts and not removal:
                offenders.append(f"{path}:{node.lineno}")
    assert offenders == []
