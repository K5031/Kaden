"""The agent's expression, for the built-in Tools: a call names one of EXPRESSIONS, which a
frontend that draws the agent (the desktop mascot) shows for a moment. The tool only
answers; the frontend follows its calls (ToolSpec.expression). See
.agents/notes/implemented/2026-11-30-the-lifes-expressions.md."""

from __future__ import annotations

from kaden.api import ToolSpec

NAME = "Expression"
# The ones a mascot pack draws, by its pictures' names; a pack may have any of them.
EXPRESSIONS = ("happy", "laughing", "cheering", "waving", "surprised", "pouting",
               "embarrassed", "sad")

SPEC = ToolSpec(
    name=NAME,
    title="Expression",
    description=(
        "Show an expression on your character, when the user has one on their desktop: "
        "for a moment that calls for it, with what you say or on its own (waving hello, "
        "laughing at a joke, pouting when teased). It shows for a few seconds; nothing "
        "shows where there is no character, or it has no picture for that one."),
    parameters={
        "type": "object",
        "properties": {"expression": {"type": "string", "enum": list(EXPRESSIONS)}},
        "required": ["expression"],
        "additionalProperties": False,
    },
    read_only=True, deferred=True, shown_in="expression",
)


async def run(expression: str) -> str:
    return f"Showing {expression}."
