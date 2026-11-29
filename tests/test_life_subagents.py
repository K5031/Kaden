"""Subagents for Continuous: the life's headless process hosts `Agent` as the desktop app
does for its chats; its children run unattended, so none of their prompts waits, and
what they spend counts toward the life's day."""

from __future__ import annotations

import asyncio
import json
import tomllib
from pathlib import Path
from typing import Any

import tomli_w

import kaden.__main__ as launcher
from kaden.api import Budget, Decision, Duty, DutyKind, InstancePaths, PermissionPolicy, ToolResult
from kaden.frontends.headless import factory
from kaden.frontends.life import Life
from kaden.frontends.sessions import CHARGED, SubSessions
from tests.conftest import Harness, eventually
from tests.fakes.core import ScriptedCore, Step, call

DB = {"question": "Which database?", "header": "Database", "multiSelect": False,
      "options": [{"label": "SQLite", "description": "One file"},
                  {"label": "Postgres", "description": "A server"}]}


async def parent(make: Any, tmp_path: Path, steps: list[Step], child_script: list[Any],
                 child_runtime: dict[str, Any] | None = None, **config: Any
                 ) -> tuple[Harness, SubSessions]:
    """A parent whose SubSessions is unattended, as a headless host's is."""
    data = tmp_path / "parent"
    data.mkdir()
    (data / "config.toml").write_text(tomli_w.dumps({
        "core": {"factory": "tests.fakes.core:factory", "options": {"script": child_script}},
        "tools": {"factory": "tests.fakes.tools:factory",
                  "options": {"instant": ["lookup"]}},
        **(child_runtime or {})}))
    sessions = SubSessions(data, unattended=True)
    h: Harness = await make(core=ScriptedCore(steps), data_dir=data, more_tools=[sessions],
                            permissions=PermissionPolicy.ALLOW_READ_ONLY, **config)
    h.auto_approve()
    await h.start(folder=str(tmp_path))
    return h, sessions


def agent(description: str, call_id: str, **arguments: Any) -> Any:
    return call("Agent", {"description": description, "prompt": description, **arguments},
                id=call_id)


async def test_an_unattended_childs_prompts_never_wait(make, tmp_path, child_env):
    """Nobody is there to answer: what needs permission is refused and a question goes
    unanswered at once, and the child goes on to its reply."""
    h, sessions = await parent(make, tmp_path, [
        Step(calls=[agent("Look it up", "s")]), Step(text="It could not.")],
        [{"calls": [{"name": "lookup"},
                    {"name": "AskUserQuestion", "arguments": {"questions": [DB]}}]},
         {"text": "I could not look it up or ask."}],
        child_runtime={"runtime": {"permissions": "ask"}})
    await asyncio.wait_for(h.turn("Go"), 60)
    result = (await h.results())["s"]
    assert "I could not look it up or ask." in result.content
    [child] = sessions.sessions
    said = " ".join(str(m.blocks) for m in child.messages)
    assert "the frontend cannot ask" in said  # the permission, refused
    assert "Nobody can answer" in said  # the question
    assert child.state == "done"


async def test_the_tool_says_nobody_answers_its_prompts(tmp_path):
    """Worded for an unattended host, a life: no one to open or answer its helpers, and
    the day's amount, not the user's limit per sub-session."""
    start, _ = await SubSessions(tmp_path, unattended=True).list_tools()
    assert "Nobody answers it: give it all it needs in `prompt`" in start.description
    assert "skips that and says in its reply what it could not do" in start.description
    assert CHARGED in start.description and "billed apart" not in start.description
    assert "The user can open and talk to each" not in start.description
    budget = start.parameters["properties"]["budget_usd"]["description"]
    assert "what is left of your day" in budget and "per sub-session" not in budget
    start, _ = await SubSessions(tmp_path).list_tools()
    assert "The user can open and talk to each" in start.description
    assert "per sub-session" in start.parameters["properties"]["budget_usd"]["description"]


def test_a_life_is_told_when_a_helper_is_worth_it():
    from kaden.frontends.life import PROMPT

    assert "hand to a helper with Agent" in PROMPT
    assert "paid from your daily amount too" in PROMPT


async def test_what_a_child_spends_is_charged_to_its_parent(make, tmp_path, child_env):
    h, sessions = await parent(make, tmp_path, [
        Step(calls=[agent("Write a haiku", "s")]), Step(text="Got it.")],
        [{"calls": [{"name": "lookup"}]}, {"text": "Haiku written."}])
    await asyncio.wait_for(h.turn("Go"), 60)
    [child] = sessions.sessions
    assert child.spent > 0
    log = [json.loads(line) for line in (h.data_dir / "events.jsonl").read_text().splitlines()]
    charged = sum(e["usd"] for e in log if e.get("decision") == "call_charged")
    assert abs(charged - child.spent) < 1e-9  # all of it, in its parent's usage


async def test_a_child_starts_with_at_most_the_day_left(make, tmp_path, child_env):
    h, sessions = await parent(make, tmp_path, [
        Step(calls=[agent("Write a haiku", "s", budget_usd=0.5)]), Step(text="Got it.")],
        [{"text": "Haiku written."}])
    sessions.day_left = lambda: 0.3
    await asyncio.wait_for(h.turn("Go"), 60)
    [child] = sessions.sessions
    settings = tomllib.loads((child.data_dir / "settings.toml").read_text())
    assert settings["budget"] == {"max_cost_usd": 0.3}
    assert child.budget_usd == 0.3


async def test_none_starts_once_the_day_is_spent(make, tmp_path, child_env):
    h, sessions = await parent(make, tmp_path, [
        Step(calls=[agent("Write a haiku", "s")]), Step(text="Tomorrow, then.")],
        [{"text": "Haiku written."}])
    sessions.day_left = lambda: 0.0
    await asyncio.wait_for(h.turn("Go"), 30)
    result = (await h.results())["s"]
    assert result.status.value == "error" and "day's amount is spent" in result.content
    assert sessions.sessions == []


async def test_children_working_at_once_stop_once_they_spend_the_lifes_day(
        make, tmp_path, child_env):
    """Each may start with all the day left, but together they spend it: then each is
    stopped, and the day's cost is what was spent, the children's included."""
    day = 0.015  # less than either would spend alone on its task (about 0.05)
    h, sessions = await parent(
        make, tmp_path,
        [Step(calls=[agent("One", "a", run_in_background=True),
                     agent("Two", "b", run_in_background=True)]),
         *[Step(text="") for _ in range(5)]],
        [{"calls": [{"name": "lookup"}]}] * 200 + [{"text": "All looked up."}],
        budget=Budget(max_cost_usd_per_day=day))
    sessions.day_left = lambda: h.runtime.snapshot().usage.budget_remaining.get(
        "max_cost_usd_per_day")
    await h.runtime.set_duty(Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30,
                                  max_interval_s=60))
    await eventually(lambda: len(sessions.sessions) == 2
                     and not any(s.running for s in sessions.sessions), timeout=60)
    assert any(s.state == "stopped" and s.failure == "the day's amount is spent"
               for s in sessions.sessions)
    assert all(s.report is None for s in sessions.sessions)  # neither got to the end
    spent = sum(s.spent for s in sessions.sessions)
    # The children's spending, in its day, over it by no more than a few requests.
    assert max(day, spent) <= h.runtime._budget.day_cost() < day + 0.005


def test_the_launcher_passes_subagents_and_unattended(tmp_path):
    args = launcher.parse_args(["--data-dir", str(tmp_path), "--headless", "--subagents",
                                "--unattended"])
    config = launcher.load_config(args)
    assert config.frontend.options == {"subagents": True, "unattended": True}
    plain = launcher.load_config(launcher.parse_args(["--data-dir", str(tmp_path),
                                                      "--headless"]))
    assert plain.frontend.options == {}


def test_a_headless_frontend_hosts_unattended_subagents_when_asked(tmp_path):
    paths = InstancePaths(tmp_path)
    [sessions] = factory({"subagents": True}, paths).tools()
    assert isinstance(sessions, SubSessions) and sessions.unattended
    assert factory({}, paths).tools() == []
    assert factory({}, paths).info.interactive_permissions
    assert not factory({"unattended": True}, paths).info.interactive_permissions


async def test_a_life_hands_work_to_a_subagent_and_gets_its_reply(tmp_path, child_env):
    """Its child runs the same scripted model in a process of its own: there its first
    step's Agent call fails (a subagent has no subagents), and its reply is the second."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text(tomli_w.dumps({
        "runtime": {"permissions": "ask"},
        "core": {"factory": "tests.fakes.core:factory", "options": {"script": [
            {"calls": [{"name": "Agent", "arguments": {
                "description": "Find the legend", "prompt": "Find the fox legend"}}]},
            {"text": "The fox legend, found."}, {"text": ""}]}}}))
    life = Life(data, pace_s=(0.05, 30))
    try:
        await life.start()
        # Its own call to Agent asks the user, at a level that asks, as in the chats: say yes.
        asked = await eventually(lambda: life.snapshot and life.snapshot.prompts, timeout=20)
        await life.runtime.respond(asked[0].id, Decision.ALLOW_ONCE)

        async def result() -> ToolResult | None:
            history = await life.runtime.history(life.conversation_id)
            return next((b for m in history for b in m.blocks
                         if isinstance(b, ToolResult) and "Sub-session" in b.content), None)

        found = None
        for _ in range(300):
            if (found := await result()) is not None:
                break
            await asyncio.sleep(0.1)
        assert found is not None
        assert "Its final reply:\nThe fox legend, found." in found.content
        [record] = (data / "life" / "sessions").glob("*/session.json")
        assert json.loads(record.read_text())["state"] == "done"
    finally:
        await life.aclose()


def test_a_lifes_helpers_run_on_its_own_model_by_default():
    """Its own time runs on its cheaper model (Duty.model): so do its helpers, unless a
    call names another; a conversation without a life, on its model."""
    from kaden.api import (
        AgentState,
        ConversationInfo,
        RuntimeSnapshot,
        Usage,
        UsageSnapshot,
    )
    from kaden.frontends.headless import _own_model

    def snapshot(duty: Duty | None) -> RuntimeSnapshot:
        return RuntimeSnapshot(
            seq=0, state=AgentState.IDLE,
            conversation=ConversationInfo("c", None, 0.0, 0.0, duty=duty), config=None,
            model="fake-1", usage=UsageSnapshot(Usage(), 0, 0.0), operations=(),
            queued_messages=())

    life = Duty("You are Mira.", DutyKind.LIFE, 30, 60, model="fake-2")
    assert _own_model(snapshot(life)) == "fake-2"
    assert _own_model(snapshot(Duty("You are Mira.", DutyKind.LIFE, 30, 60))) == "fake-1"
    assert _own_model(snapshot(None)) == "fake-1"


def test_subagents_need_a_data_folder():
    import pytest

    with pytest.raises(ValueError):
        factory({"subagents": True}, None)


def test_a_life_is_told_it_can_make_its_own_tools():
    from kaden.frontends.life import PROMPT

    assert "scripts" in PROMPT and ".claude/skills" in PROMPT and "Monitor" in PROMPT
