"""Tests for the project commands module."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from plane.errors import HttpError

from planecli.commands.projects import _default_identifier, create
from planecli.exceptions import ValidationError


class TestDefaultIdentifier:
    def test_derives_from_name(self):
        assert _default_identifier("Frontend App") == "FRONT"

    def test_strips_punctuation(self):
        assert _default_identifier("My Backend API!") == "MYBAC"

    def test_strips_spaces_in_short_names(self):
        assert _default_identifier("My Project") == "MYPRO"

    def test_keeps_short_name(self):
        assert _default_identifier("FE") == "FE"

    def test_uppercases(self):
        assert _default_identifier("backend") == "BACKE"


def test_default_identifier_drops_digits_so_work_item_ids_still_parse():
    assert _default_identifier("Q4 Plan") == "QPLAN"


def test_default_identifier_strips_accents():
    assert _default_identifier("Ágora Médica") == "AGORA"


async def test_create_rejects_a_name_with_no_ascii_letters():
    with pytest.raises(ValidationError, match="identifier"):
        await create("2026")


async def _create_with_409(**kwargs):
    client = MagicMock()
    client.projects.create.side_effect = HttpError("conflict", status_code=409)
    with (
        patch("planecli.commands.projects.get_client", return_value=client),
        patch("planecli.commands.projects.get_workspace", return_value="ws"),
    ):
        await create("Frontend", **kwargs)


async def test_create_explains_a_taken_identifier():
    with pytest.raises(ValidationError, match="'FRONT' is already taken"):
        await _create_with_409()


async def test_create_explains_a_conflict_with_an_explicit_identifier():
    with pytest.raises(ValidationError, match="'FE' is already taken"):
        await _create_with_409(identifier="fe")
