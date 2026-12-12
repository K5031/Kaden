"""Tools a frontend shows (ToolSpec.shown_in) are offered only where the frontend can show
them (FrontendInfo.shows); life-only tools only to a conversation with a life
(.agents/notes/implemented/2026-11-30-add-ons.md)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from kaden.api import Duty, DutyKind
from tests.conftest import Harness
from tests.fakes.core import ScriptedCore, Step


def offered(h: Harness) -> set[str]:
    return {spec.name for spec in h.core.requests[-1].tools}


async def test_a_tool_is_offered_only_where_its_display_is(make: Any) -> None:
    for shows, expected in (((), False), (("board",), True), (("expression",), False)):
        h: Harness = await make(core=ScriptedCore([Step(text="ok")]), shows=shows)
        h.tools.specs["Board"] = replace(h.tools.instant("Board"), shown_in="board")
        await h.start()
        await h.turn("hi")
        assert ("Board" in offered(h)) is expected, shows


async def test_a_life_only_tool_is_offered_to_a_life_only(make: Any) -> None:
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore([Step(text="ok")], default=Step(text="")))
    h.tools.specs["Board"] = replace(h.tools.instant("Board"), life_only=True)
    await h.start()
    await h.turn("hi")
    assert "Board" not in offered(h)
    await h.runtime.set_duty(life)
    await h.turn("hi again")
    assert "Board" in offered(h)
