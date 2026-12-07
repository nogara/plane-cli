"""Tests for intake commands."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from planecli.commands.intake import (
    INTAKE_PRIORITIES,
    _enrich_intake,
    _normalize_priority,
)
from planecli.exceptions import ValidationError


@pytest.mark.parametrize("priority", INTAKE_PRIORITIES)
def test_normalize_priority_canonical_values(priority: str) -> None:
    """Canonical priorities pass through unchanged."""
    assert _normalize_priority(priority) == priority


@pytest.mark.parametrize(
    ("value", "expected"),
    [("URGENT", "urgent"), ("  High ", "high"), ("None", "none")],
)
def test_normalize_priority_casing_and_whitespace(value: str, expected: str) -> None:
    assert _normalize_priority(value) == expected


@pytest.mark.parametrize("value", ["urgnet", "1", "", "critical"])
def test_normalize_priority_invalid_raises(value: str) -> None:
    """Invalid priorities raise ValidationError listing the valid values."""
    with pytest.raises(ValidationError) as exc:
        _normalize_priority(value)
    assert "urgent" in (exc.value.hint or "")


def test_enrich_intake_flattens_issue_detail_and_maps_status() -> None:
    data = {
        "id": "intake-1",
        "issue": "issue-1",
        "status": -2,
        "issue_detail": {"id": "issue-1", "name": "Bug report", "priority": "high"},
    }
    result = _enrich_intake(data)
    assert result["name"] == "Bug report"
    assert result["priority"] == "high"
    assert result["issue_id"] == "issue-1"
    assert result["status"] == "pending"


@pytest.mark.parametrize(
    ("code", "label"),
    [(-2, "pending"), (-1, "rejected"), (0, "snoozed"), (1, "accepted"), (2, "duplicate")],
)
def test_enrich_intake_status_labels(code: int, label: str) -> None:
    assert _enrich_intake({"status": code, "issue_detail": {"name": "x"}})["status"] == label


def test_enrich_intake_handles_missing_issue_detail_and_unknown_status() -> None:
    result = _enrich_intake(
        {"id": "intake-1", "issue": "issue-1", "status": 99, "issue_detail": None}
    )
    assert result["name"] == ""
    assert result["priority"] == "none"
    assert result["issue_id"] == "issue-1"  # falls back to top-level `issue`
    assert result["status"] == "99"  # unknown code is shown raw, not hidden


def test_enrich_intake_issue_id_falls_back_to_issue_detail_id() -> None:
    result = _enrich_intake({"issue": None, "issue_detail": {"id": "issue-9", "name": "n"}})
    assert result["issue_id"] == "issue-9"


def test_enrich_intake_none_status_renders_empty() -> None:
    assert _enrich_intake({"status": None, "issue_detail": None})["status"] == ""


def _intake_model(**overrides) -> MagicMock:
    """A fake IntakeWorkItem: only `.model_dump()` is used by the commands."""
    payload = {
        "id": "intake-1",
        "issue": "issue-1",
        "status": -2,
        "created_at": "2026-08-18T10:00:00Z",
        "issue_detail": {"id": "issue-1", "name": "Bug report", "priority": "high"},
    }
    payload.update(overrides)
    m = MagicMock()
    m.model_dump.return_value = payload
    return m


@patch("planecli.commands.intake.output")
@patch("planecli.commands.intake.paginate_all_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_ls_paginates_and_enriches(
    mock_client, mock_ws, mock_resolve, mock_paginate, mock_output
):
    from planecli.commands.intake import INTAKE_COLUMNS, list_

    mock_resolve.return_value = {"id": "p1", "identifier": "ABC", "intake_view": True}
    mock_paginate.return_value = [_intake_model(), _intake_model(id="intake-2", issue="issue-2")]

    await list_(project="ABC", json=True)

    mock_paginate.assert_awaited_once_with(mock_client.return_value.intake.list, "ws", "p1")
    data, columns = mock_output.call_args[0]
    assert columns is INTAKE_COLUMNS
    assert [d["issue_id"] for d in data] == ["issue-1", "issue-2"]
    assert data[0]["status"] == "pending"
    assert mock_output.call_args[1]["as_json"] is True


@patch("planecli.commands.intake.output")
@patch("planecli.commands.intake.paginate_all_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_ls_empty_queue_still_outputs_empty_list(
    mock_client, mock_ws, mock_resolve, mock_paginate, mock_output
):
    """No client-side intake_view gate: an empty API result renders as [] (JSON), not skipped."""
    from planecli.commands.intake import list_

    mock_resolve.return_value = {"id": "p1", "identifier": "ABC", "intake_view": False}
    mock_paginate.return_value = []

    await list_(project="ABC", json=True)

    mock_paginate.assert_awaited_once()
    assert mock_output.call_args[0][0] == []
    assert mock_output.call_args[1]["as_json"] is True


@patch("planecli.commands.intake.output")
@patch("planecli.commands.intake.paginate_all_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_ls_api_error_becomes_planecli_error(
    mock_client, mock_ws, mock_resolve, mock_paginate, mock_output
):
    from plane.errors import HttpError

    from planecli.commands.intake import list_
    from planecli.exceptions import PlaneCLIError

    mock_resolve.return_value = {"id": "p1", "identifier": "ABC"}
    mock_paginate.side_effect = HttpError("Not Found", 404)

    with pytest.raises(PlaneCLIError) as exc:
        await list_(project="ABC")
    assert exc.value.exit_code == 4
    mock_output.assert_not_called()


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.run_sdk_once", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_create_builds_sdk_payload_and_invalidates(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_output_single, mock_invalidate
):
    from plane.models.intake import CreateIntakeWorkItem

    from planecli.commands.intake import INTAKE_FIELDS, create

    mock_resolve.return_value = {"id": "p1", "identifier": "ABC"}
    mock_run_sdk.return_value = _intake_model()

    await create("Bug <b>&</b> report", project="ABC", description="a < b & c", priority="High")

    args = mock_run_sdk.call_args[0]
    assert args[0] is mock_client.return_value.intake.create
    assert args[1:3] == ("ws", "p1")
    payload = args[3]
    assert isinstance(payload, CreateIntakeWorkItem)
    assert payload.issue.name == "Bug <b>&</b> report"  # name is plain text, not escaped
    assert payload.issue.priority == "high"
    assert payload.issue.description_html == "<p>a &lt; b &amp; c</p>"
    mock_invalidate.assert_awaited_once_with("work_items", "ws", "p1")
    data, fields = mock_output_single.call_args[0]
    assert fields is INTAKE_FIELDS
    assert data["issue_id"] == "issue-1"


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.run_sdk_once", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_create_defaults_priority_none_and_no_description(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_output_single, mock_invalidate
):
    from planecli.commands.intake import create

    mock_resolve.return_value = {"id": "p1"}
    mock_run_sdk.return_value = _intake_model()

    await create("Plain", project="ABC")

    payload = mock_run_sdk.call_args[0][3]
    assert payload.issue.priority == "none"
    assert payload.issue.description_html is None


@pytest.mark.parametrize("priority", ["urgnet", "", "  ", "2"])
@patch("planecli.commands.intake.run_sdk", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_create_invalid_priority_fails_before_api_call(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, priority
):
    """An explicit --priority always reaches the validator, empty string included."""
    from planecli.commands.intake import create

    with pytest.raises(ValidationError):
        await create("x", project="ABC", priority=priority)
    mock_run_sdk.assert_not_awaited()


@pytest.mark.parametrize(
    ("command_name", "expected_status"),
    [("accept", 1), ("decline", -1)],
)
@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.run_sdk", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_accept_decline_patch_status_by_issue_id(
    mock_client,
    mock_ws,
    mock_resolve,
    mock_run_sdk,
    mock_output_single,
    mock_invalidate,
    command_name,
    expected_status,
):
    from plane.models.intake import UpdateIntakeWorkItem

    from planecli.commands import intake

    command = getattr(intake, command_name)
    mock_resolve.return_value = {"id": "p1"}
    mock_run_sdk.return_value = _intake_model(status=expected_status)

    await command("issue-1", project="ABC", json=True)

    args = mock_run_sdk.call_args[0]
    assert args[0] is mock_client.return_value.intake.update
    assert args[1:4] == ("ws", "p1", "issue-1")
    assert isinstance(args[4], UpdateIntakeWorkItem)
    assert args[4].status == expected_status
    mock_invalidate.assert_awaited_once_with("work_items", "ws", "p1")
    data = mock_output_single.call_args[0][0]
    assert data["status"] == ("accepted" if expected_status == 1 else "rejected")
    assert mock_output_single.call_args[1]["as_json"] is True


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.run_sdk", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_accept_api_error_does_not_invalidate_or_print(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_output_single, mock_invalidate
):
    from plane.errors import HttpError

    from planecli.commands.intake import accept
    from planecli.exceptions import PlaneCLIError

    mock_resolve.return_value = {"id": "p1"}
    mock_run_sdk.side_effect = HttpError("Not Found", 404)

    with pytest.raises(PlaneCLIError) as exc:
        await accept("bad-id", project="ABC")
    assert exc.value.exit_code == 4
    mock_invalidate.assert_not_awaited()
    mock_output_single.assert_not_called()


@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.console")
@patch("planecli.commands.intake.run_sdk", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_delete_by_issue_id_and_invalidates(
    mock_client, mock_ws, mock_resolve, mock_run_sdk, mock_console, mock_invalidate
):
    from planecli.commands.intake import delete

    mock_resolve.return_value = {"id": "p1"}
    mock_run_sdk.return_value = None

    await delete("issue-1", project="ABC")

    mock_run_sdk.assert_awaited_once_with(
        mock_client.return_value.intake.delete, "ws", "p1", "issue-1"
    )
    mock_invalidate.assert_awaited_once_with("work_items", "ws", "p1")
    assert "issue-1" in mock_console.print.call_args[0][0]


@pytest.mark.parametrize(("intake_view", "expected"), [(True, True), (False, False), (None, False)])
@patch("planecli.commands.intake.console")
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_enabled_json_always_emits_a_bool(
    mock_client, mock_ws, mock_resolve, mock_output_single, mock_console, intake_view, expected
):
    from planecli.commands.intake import enabled

    mock_resolve.return_value = {"id": "p1", "name": "Frontend", "intake_view": intake_view}

    await enabled("Frontend", json=True)

    data = mock_output_single.call_args[0][0]
    assert data == {"project": "Frontend", "project_id": "p1", "intake_enabled": expected}
    assert mock_output_single.call_args[1]["as_json"] is True
    mock_console.print.assert_not_called()


@patch("planecli.commands.intake.console")
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_enabled_table_mode_prints_human_message(
    mock_client, mock_ws, mock_resolve, mock_output_single, mock_console
):
    from planecli.commands.intake import enabled

    mock_resolve.return_value = {"id": "p1", "name": "Frontend", "intake_view": False}

    await enabled("Frontend")

    mock_output_single.assert_not_called()
    assert "NOT enabled" in mock_console.print.call_args[0][0]


@pytest.mark.parametrize("command_name", ["accept", "decline"])
@patch("planecli.cache.invalidate_resource", new_callable=AsyncMock)
@patch("planecli.commands.intake.output_single")
@patch("planecli.commands.intake.run_sdk", new_callable=AsyncMock)
@patch("planecli.commands.intake.resolve_project_async", new_callable=AsyncMock)
@patch("planecli.commands.intake.get_workspace", return_value="ws")
@patch("planecli.commands.intake.get_client")
async def test_intake_triage_unchanged_status_is_an_error_not_a_success(
    mock_client,
    mock_ws,
    mock_resolve,
    mock_run_sdk,
    mock_output_single,
    mock_invalidate,
    command_name,
):
    """A 200 with the status untouched (non-admin caller) must not be reported as success."""
    from planecli.commands import intake
    from planecli.exceptions import PlaneCLIError

    mock_resolve.return_value = {"id": "p1"}
    mock_run_sdk.return_value = _intake_model(status=-2)  # still pending

    with pytest.raises(PlaneCLIError) as exc:
        await getattr(intake, command_name)("issue-1", project="ABC")

    assert exc.value.exit_code == 4
    assert "pending" in exc.value.message
    assert "Admin" in exc.value.message
    mock_output_single.assert_not_called()
    mock_invalidate.assert_not_awaited()


def test_enrich_intake_does_not_mutate_its_argument() -> None:
    original = {"issue": "issue-1", "status": -2, "issue_detail": {"name": "Bug"}}
    enriched = _enrich_intake(original)

    assert enriched["status"] == "pending"
    assert original["status"] == -2  # caller's dict keeps the machine-readable code
    assert "name" not in original
