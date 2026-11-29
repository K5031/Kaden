"""A frontend that cannot answer prompts (FrontendInfo.interactive_permissions=False): the
runtime puts none before the person, and the agent goes on without; and a tool that
spends beyond Kaden's own inference (ToolContext.charge) is counted."""

from __future__ import annotations

import asyncio
from typing import Any

from kaden.api import (
    Budget,
    Duty,
    DutyKind,
    PromptOpened,
    ToolCall,
    ToolContext,
    ToolOutput,
    ToolSpec,
    ToolStatus,
)
from tests.conftest import Harness, eventually
from tests.fakes.core import ScriptedCore, Step, call

DB = {"question": "Which database?", "header": "Database", "multiSelect": False,
      "options": [{"label": "SQLite", "description": "One file"},
                  {"label": "Postgres", "description": "A server"}]}


async def unattended(make: Any, *steps: Step) -> Harness:
    h: Harness = await make(core=ScriptedCore(list(steps)), interactive=False)
    h.tools.instant("write", read_only=False)
    await h.start()
    return h


async def test_a_question_is_answered_as_unanswerable_at_once(make):
    h = await unattended(make, Step(calls=[call("AskUserQuestion", {"questions": [DB]},
                                                id="q")]),
                         Step(text="Went with SQLite."))
    await asyncio.wait_for(h.turn("set it up"), 10)
    result = (await h.results())["q"]
    assert "Nobody can answer" in result.content and "Go on without" in result.content
    assert not h.rec.of(PromptOpened)
    assert len(h.core.requests) == 2  # it went on in the same turn


async def test_a_plan_is_not_approved_and_nothing_waits(make):
    h = await unattended(make, Step(calls=[call("ExitPlanMode", {"plan": "1. Do it"},
                                                id="x")]),
                         Step(text="I could not get the plan approved."))
    await h.runtime.set_plan_mode(True)
    await asyncio.wait_for(h.turn("plan it"), 10)
    result = (await h.results())["x"]
    assert result.status == ToolStatus.REFUSED and "Nobody can answer" in result.content
    assert h.runtime.snapshot().plan_mode
    assert not h.rec.of(PromptOpened)


async def test_a_proposal_is_refused_as_nobody_could_approve_it(make):
    h = await unattended(make, Step(calls=[call("propose", {
        "call": {"name": "write", "arguments": {}}, "reason": "Tidy"}, id="p")]),
        Step(text="Not proposed."))
    await asyncio.wait_for(h.turn("go"), 10)
    result = (await h.results())["p"]
    assert result.status == ToolStatus.ERROR and "Nobody" in result.content
    assert not h.rec.of(PromptOpened) and not h.runtime.snapshot().operations


def paying(h: Harness, usd: float) -> None:
    async def pay(call: ToolCall, ctx: ToolContext) -> ToolOutput:
        ctx.charge(usd)
        return ToolOutput("paid")

    h.tools.add(ToolSpec("pay", "pay tool", {"type": "object"}, read_only=True), pay)


async def test_what_a_tool_charges_counts_as_spending(make):
    h: Harness = await make(core=ScriptedCore([Step(calls=[call("pay", id="c")]),
                                               Step(text="ok")]))
    paying(h, 0.25)
    await h.start()
    await h.turn("go")
    assert h.runtime.snapshot().usage.usage.cost_usd >= 0.25
    assert h.runtime._budget.day_cost() == 0.0  # not a life's own time


async def test_what_a_tool_charges_in_a_lifes_own_time_counts_toward_its_day(make):
    h: Harness = await make(core=ScriptedCore([Step(calls=[call("pay", id="c")]),
                                               Step(text="")]),
                            budget=Budget(max_cost_usd_per_day=10.0))
    paying(h, 0.25)
    await h.start()
    await h.runtime.set_duty(Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30,
                                  max_interval_s=60))
    await eventually(lambda: h.runtime._budget.day_cost() >= 0.25)
    assert h.runtime.snapshot().usage.budget_remaining["max_cost_usd_per_day"] <= 9.75
