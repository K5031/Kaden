"""The board: a tool whose calls the desktop shows in a window of the life's
(.agents/notes/the-board.md#the-life-writes-on-a-board)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from kaden.api import ToolCall
from kaden.tools.shell_files import ShellFilesTools, board


def test_the_board_is_shown_on_a_board_and_only_a_lifes(tmp_path: Path):
    specs = {s.name: s for s in asyncio.run(ShellFilesTools(tmp_path).list_tools())}
    spec = specs[board.NAME]
    assert spec.shown_in == "board" and spec.life_only
    assert spec.read_only and spec.deferred
    assert set(spec.parameters["properties"]) == {"text", "close"}
    assert "$$" in spec.description  # how to write math


async def test_a_call_is_shown_by_the_desktop_and_answered_at_once(tmp_path: Path):
    tools = ShellFilesTools(tmp_path)
    shown = await tools.execute(ToolCall("1", board.NAME, {"text": "$e^{i\\pi}+1=0$"}),
                                None)  # type: ignore[arg-type]
    closed = await tools.execute(ToolCall("2", board.NAME, {"close": True}),
                                 None)  # type: ignore[arg-type]
    assert not shown.is_error and not closed.is_error and "close" in closed.content.lower()
    neither = await tools.execute(ToolCall("3", board.NAME, {}), None)  # type: ignore[arg-type]
    assert neither.is_error
    assert await tools.confined(ToolCall("4", board.NAME, {"text": "x"}))  # never asks
    await tools.aclose()
