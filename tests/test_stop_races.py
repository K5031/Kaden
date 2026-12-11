"""Stop arriving between a call's checks: nothing new is asked or started."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from kaden.api import AgentState, PermissionPolicy, ToolStatus
from kaden.runtime.hooks import Hook
from tests.conftest import Harness, asked, eventually
from tests.fakes.core import ScriptedCore, Step, call
from tests.fakes.tools import FakeTools


def slow_hook(tmp_path: Path, when: str, seconds: float) -> Hook:
    path = tmp_path / "slow.py"
    path.write_text("import pathlib, time\n"
                    f"pathlib.Path({str(tmp_path / 'ran')!r}).touch()\n"
                    f"time.sleep({seconds})\n")
    return Hook(when, f"exec {sys.executable} {path}")


async def stopped(h: Harness) -> None:
    await eventually(lambda: h.runtime.snapshot().state == AgentState.STOPPED, timeout=3)


async def test_stop_during_a_before_hook_ends_it_and_asks_nothing(make: Any, tmp_path):
    tools = FakeTools()
    tools.instant("write", "written", read_only=False)
    h: Harness = await make(core=ScriptedCore([Step(calls=[call("write", id="a")])]),
                            tools=tools, permissions=PermissionPolicy.ASK,
                            hooks=(slow_hook(tmp_path, "before", 30),))
    await h.start()
    await h.runtime.send("go")
    await eventually(lambda: (tmp_path / "ran").exists())
    await h.runtime.stop()
    await stopped(h)
    assert asked(h.rec) == [] and tools.started == []
    assert (await h.results())["a"].status == ToolStatus.CANCELLED


async def test_stop_during_an_after_hook_keeps_the_result(make: Any, tmp_path):
    tools = FakeTools()
    tools.instant("read", "the text")
    h: Harness = await make(core=ScriptedCore([Step(calls=[call("read", id="a")])]),
                            tools=tools, hooks=(slow_hook(tmp_path, "after", 30),))
    await h.start()
    await h.runtime.send("go")
    await eventually(lambda: (tmp_path / "ran").exists())
    await h.runtime.stop()
    await stopped(h)
    result = (await h.results())["a"]
    assert (result.status, result.content) == (ToolStatus.OK, "the text")


async def test_stop_during_an_earlier_call_leaves_a_proposal_unmade(make: Any):
    tools = FakeTools()
    tools.hanging("wait")
    tools.instant("write", "written", read_only=False)
    proposal = {"call": {"name": "write"}, "reason": "Messy"}
    h: Harness = await make(core=ScriptedCore([Step(calls=[
        call("wait", id="a"), call("propose", proposal, id="p")])]), tools=tools,
        initial_wait_s=30)
    await h.start()
    await h.runtime.send("go")
    await eventually(lambda: tools.started == ["a"])
    await h.runtime.stop()
    await stopped(h)
    assert asked(h.rec, "proposal") == []
    assert (await h.results())["p"].status == ToolStatus.CANCELLED
