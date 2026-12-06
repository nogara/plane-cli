"""User data must reach the terminal as written, not as Rich markup."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from planecli.commands.work_items import delete
from planecli.formatters import console, error_console, output


async def _delete(name: str) -> None:
    item = ({"id": "wi-1", "name": name}, "p-1")
    wi = "planecli.commands.work_items"
    with (
        patch(f"{wi}.get_client", return_value=MagicMock()),
        patch(f"{wi}.get_workspace", return_value="ws"),
        patch(f"{wi}.resolve_work_item_across_projects_async", AsyncMock(return_value=item)),
        patch("planecli.cache.invalidate_resource", AsyncMock()),
    ):
        await delete("ABC-1")


@pytest.mark.parametrize("name", ["[draft] plan", "closing [/x] tag"])
async def test_success_message_shows_the_name_as_written(name):
    with console.capture() as captured:
        await _delete(name)
    assert name in captured.get()


@pytest.mark.parametrize("as_title", ["Search Results: '[draft]'", "closing [/x] tag"])
def test_table_title_shows_user_text_as_written(as_title):
    with console.capture() as captured:
        output([{"a": "1"}], [("a", "A long enough column header here ok")], title=as_title)
    assert as_title in captured.get()


def test_error_and_hint_show_user_text_as_written():
    from planecli.app import main
    from planecli.exceptions import ValidationError

    error = ValidationError("No state '[draft]'.", hint="closing [/x] tag")
    with (
        patch("planecli.app.app", side_effect=error),
        patch("planecli.cache.setup_cache"),
        patch("sys.argv", ["planecli"]),
        error_console.capture() as captured,
        pytest.raises(SystemExit),
    ):
        main()
    assert "[draft]" in captured.get()
    assert "[/x]" in captured.get()


def test_every_value_printed_with_markup_is_escaped():
    offenders = []
    for path in Path("src/planecli").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and getattr(node.func, "attr", "") == "print"
                and getattr(getattr(node.func, "value", None), "id", "").endswith("console")
            ):
                continue
            if any(k.arg == "markup" for k in node.keywords):
                continue
            for value in (v for a in node.args for v in ast.walk(a)):
                if isinstance(value, ast.FormattedValue):
                    if getattr(getattr(value.value, "func", None), "id", "") != "escape":
                        offenders.append(f"{path}:{value.lineno}")
    assert offenders == []
