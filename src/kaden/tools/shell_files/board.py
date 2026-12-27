"""The board, for the built-in Tools: a call's Markdown, math included, shows in a window on
the user's desktop, replacing what it showed; or the window closes. The tool only answers;
the desktop follows its calls (ToolSpec.shown_in). Only a life's. See
.agents/notes/the-board.md#the-life-writes-on-a-board."""

from __future__ import annotations

from kaden.api import ToolOutput, ToolSpec

NAME = "Board"

SPEC = ToolSpec(
    name=NAME,
    title="Board",
    description=(
        "Write on a board, a window on the user's desktop, to explain something better "
        "seen than heard: a derivation, formulas, steps, a small table, code (in a fenced "
        "block naming its language, for colours). `text` is "
        "Markdown, math as LaTeX between dollar signs that touch it: $a + b$ in a line, "
        "$$...$$ on lines of its own (not \\( \\) or \\[ \\]). Links show as text. Each call "
        "replaces what the board shows, so to add to it, write it all again with the "
        "addition. `close: true` takes the board away when you are done. Say what you "
        "write as well: the user may be looking elsewhere."),
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "All the board shows, as Markdown."},
            "close": {"type": "boolean", "description": "Close the board instead."},
        },
        "additionalProperties": False,
    },
    read_only=True, deferred=True, shown_in="board", life_only=True,
)


async def run(text: str | None = None, close: bool = False) -> str | ToolOutput:
    if close:
        return "The board is closed."
    if not text:
        return ToolOutput("Give the board's `text`, or `close: true`.", is_error=True)
    return "The board shows it."
