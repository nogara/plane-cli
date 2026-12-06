"""Tests for the description input of wi create and wi update."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

from planecli.commands.work_items import create, update


@contextmanager
def _wi_commands(existing_html: str = ""):
    """Patch everything around wi create/update; yield the fake client."""
    client = MagicMock()
    item = MagicMock()
    item.model_dump.return_value = {"id": "wi-1", "name": "T", "sequence_id": 1}
    client.work_items.create.return_value = item
    client.work_items.update.return_value = item
    existing = ({"id": "wi-1", "name": "T", "description_html": existing_html}, "p-1")
    wi = "planecli.commands.work_items"
    with (
        patch(f"{wi}.get_client", return_value=client),
        patch(f"{wi}.get_workspace", return_value="ws"),
        patch(f"{wi}._resolve_project_id_async", AsyncMock(return_value="p-1")),
        patch(f"{wi}.resolve_work_item_across_projects_async", AsyncMock(return_value=existing)),
        patch(f"{wi}.output_single"),
        patch("planecli.cache.invalidate_resource", AsyncMock()),
        patch("planecli.commands.attachments.require_file", side_effect=str),
        patch("planecli.commands.attachments.upload_embed_image", AsyncMock(return_value="a1")),
    ):
        yield client


MARKDOWN = "## Steps\n\n- open `app`\n- click"
CONVERTED = "<h2>Steps</h2><ul><li>open <code>app</code></li><li>click</li></ul>"
IMG = '<p><img src="a1" /></p>'


def _sent_on_create(client) -> str:
    return client.work_items.create.call_args.args[2].description_html


def _sent_on_update(client) -> str:
    return client.work_items.update.call_args.args[3].description_html


async def test_create_converts_markdown():
    with _wi_commands() as client:
        await create("T", project="P", description=MARKDOWN)
    assert _sent_on_create(client) == CONVERTED


async def test_create_stores_block_html_as_given():
    html = "<h2>T</h2>\n\n    <p>indented</p>"
    with _wi_commands() as client:
        await create("T", project="P", description=html)
    assert _sent_on_create(client) == html


async def test_create_with_an_image_sends_the_description_first():
    with _wi_commands() as client:
        await create("T", project="P", description="**hi**", image=["x.png"])
    assert _sent_on_create(client) == "<p><strong>hi</strong></p>"
    assert _sent_on_update(client) == "<p><strong>hi</strong></p>" + IMG


async def test_update_converts_markdown():
    with _wi_commands() as client:
        await update("P-1", description=MARKDOWN)
    assert _sent_on_update(client) == CONVERTED


async def test_update_with_an_empty_description_clears_it():
    with _wi_commands() as client:
        await update("P-1", description="")
    assert _sent_on_update(client) == "<p></p>"


async def test_update_appending_an_image_drops_the_server_div_wrapper():
    with _wi_commands("<div><div><p>Old</p></div></div>") as client:
        await update("P-1", image=["x.png"])
    assert _sent_on_update(client) == "<p>Old</p>" + IMG


async def test_update_appending_an_image_keeps_sibling_divs():
    with _wi_commands("<div><p>a</p></div><div><p>b</p></div>") as client:
        await update("P-1", image=["x.png"])
    assert _sent_on_update(client) == "<div><p>a</p></div><div><p>b</p></div>" + IMG
