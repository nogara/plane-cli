"""Attachment input and transport errors."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from planecli.commands.attachments import (
    _guess_mime,
    attach,
    get,
    upload_attachment,
    upload_embed_image,
)
from planecli.commands.work_items import create, update
from planecli.exceptions import APIError, ValidationError


@pytest.mark.parametrize("name", ["notes.md", "NOTES.MARKDOWN", "run.log"])
def test_text_files_are_sent_as_plain_text(name):
    # Some Plane servers answer 400 "Invalid file type." to text/markdown, and
    # a platform MIME table may claim either way.
    with patch("mimetypes.guess_type", return_value=("text/markdown", None)):
        assert _guess_mime(name) == "text/plain"


@pytest.mark.parametrize(
    "run",
    [
        lambda path: create("T", project="P", image=[path]),
        lambda path: update("P-1", image=[path]),
    ],
)
async def test_missing_image_fails_before_any_api_call(run):
    with (
        patch("planecli.commands.work_items.get_client") as client,
        pytest.raises(ValidationError, match="File not found"),
    ):
        await run("/definitely/not/here.png")
    client.assert_not_called()


async def test_attach_expands_the_home_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "a.txt").write_text("x")
    resolve = AsyncMock(side_effect=RuntimeError("reached the API"))
    with (
        patch("planecli.commands.attachments._resolve_item", resolve),
        pytest.raises(RuntimeError, match="reached the API"),
    ):
        await attach("ABC-1", "~/a.txt")


def _offline(*args, **kwargs):
    raise requests.ConnectionError("https://storage/x?X-Amz-Signature=secret")


async def test_upload_request_error_is_an_api_error_without_the_url(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x")
    client = MagicMock()
    client.work_items.attachments._get.return_value = []
    client.work_items.attachments._post.return_value = {
        "asset_id": "a1",
        "upload_data": {"url": "https://storage/x", "fields": {}},
    }
    with patch("requests.post", _offline), pytest.raises(APIError) as error:
        await upload_attachment(client, "ws", "p", "i", str(path))
    assert "Upload request failed: ConnectionError" in error.value.message
    assert "secret" not in error.value.message


async def test_image_upload_request_error_is_an_api_error(tmp_path):
    path = tmp_path / "a.png"
    path.write_text("x")
    with (
        patch("planecli.api.client.get_config", return_value=MagicMock(base_url="https://p")),
        patch("requests.post", _offline),
        pytest.raises(APIError, match="Upload request failed"),
    ):
        await upload_embed_image(MagicMock(), "ws", "p", "i", str(path))


async def test_download_request_error_is_an_api_error(tmp_path):
    client = MagicMock()
    client.work_items.attachments._get.return_value = [
        {"id": "a1", "attributes": {"name": "a.txt"}}
    ]
    with (
        patch(
            "planecli.commands.attachments._resolve_item",
            AsyncMock(return_value=({"id": "i"}, "p")),
        ),
        patch("planecli.commands.attachments.get_client", return_value=client),
        patch("planecli.commands.attachments.get_workspace", return_value="ws"),
        patch("planecli.api.client.get_config", return_value=MagicMock(base_url="https://p")),
        patch("requests.get", _offline),
        pytest.raises(APIError, match="Download request failed"),
    ):
        await get("ABC-1", dir=str(tmp_path))
