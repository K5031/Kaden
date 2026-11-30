"""The agent's expressions: a tool whose calls a frontend drawing the agent shows
(.agents/notes/implemented/2026-11-30-the-lifes-expressions.md)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from kaden.api import ToolCall
from kaden.tools.shell_files import ShellFilesTools, expression


def test_the_tool_offers_a_fixed_list_of_expressions(tmp_path: Path):
    specs = {s.name: s for s in asyncio.run(ShellFilesTools(tmp_path).list_tools())}
    spec = specs[expression.NAME]
    assert spec.shown_in == "expression" and spec.read_only and spec.deferred
    choices = spec.parameters["properties"]["expression"]["enum"]
    assert choices == list(expression.EXPRESSIONS)
    assert {"happy", "surprised", "pouting", "embarrassed", "laughing", "waving"} <= set(choices)


async def test_a_call_is_shown_by_the_frontend_and_answered_at_once(tmp_path: Path):
    tools = ShellFilesTools(tmp_path)
    output = await tools.execute(ToolCall("1", expression.NAME, {"expression": "happy"}),
                                 None)  # type: ignore[arg-type]
    assert not output.is_error
    wrong = await tools.execute(ToolCall("2", expression.NAME, {"expression": "smug"}),
                                None)  # type: ignore[arg-type]
    assert wrong.is_error and "happy" in wrong.content
    await tools.aclose()


async def test_an_expression_runs_without_asking(tmp_path: Path):
    """It touches nothing: no permission card, no review (which would also make the
    mascot ask instead), as web reading."""
    tools = ShellFilesTools(tmp_path)
    assert await tools.confined(ToolCall("1", expression.NAME, {"expression": "happy"}))
    await tools.aclose()
