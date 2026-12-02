"""Idle compaction: a long conversation left idle is compacted just before the provider's
prompt cache expires, by a request that continues the conversation's own (see
.agents/notes/implemented/2026-11-28-claude-code-style-idle-compaction.md)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from typing import Any

import pytest

from kaden.api import (
    AgentState,
    CompactionFinished,
    CompactionStarted,
    Completion,
    Message,
    Role,
    Text,
    Usage,
)
from kaden.runtime import orchestrator
from tests.conftest import Harness, eventually
from tests.fakes.core import DEFAULT_MODELS, ScriptedCore, Step

TTL = 2.0  # the fake model's cache, in seconds: compaction is due TTL / 2 after a turn
CACHED = (replace(DEFAULT_MODELS[0], cache_ttl_s=TTL), *DEFAULT_MODELS[1:])
BIG = Usage(5_000, 10)  # a turn's prompt over the threshold below

def committed(complete: Any, summary: str) -> bool:
    """As a Memory does: a summary given is committed, and the runtime told so."""
    if summary:
        complete.compacted()
    return bool(summary)



@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """An hour's cache and five minutes' margin, scaled down."""
    monkeypatch.setattr(orchestrator, "IDLE_MIN_TTL_S", TTL)
    monkeypatch.setattr(orchestrator, "IDLE_MARGIN_S", TTL / 2)
    monkeypatch.setattr(orchestrator, "IDLE_LEAST_LEFT_S", TTL / 20)
    monkeypatch.setattr(orchestrator, "IDLE_PASS_LIMIT_S", 30.0)  # never in a test


def idle_memory(h: Harness, summary: str = "<summary>s</summary>") -> list[Any]:
    """Memory that compacts in the idle pass only, recording what each call asked."""
    calls: list[Any] = []

    async def maintain(complete: Completion) -> bool:
        if not h.memory.contexts[-1].idle:
            return False
        calls.append(complete)
        return committed(complete, await complete("Summarize up to here.",
                                   [Message("m", Role.USER, (Text("now"),), 0.0)],
                                   max_tokens=20, compacting=True, in_conversation=True))

    h.memory.maintain_override = maintain
    return calls


def decisions(h: Harness) -> list[dict[str, Any]]:
    log = h.data_dir / "events.jsonl"
    return [d for d in map(json.loads, log.read_text().splitlines()) if "decision" in d]


async def test_an_idle_conversation_is_compacted_before_its_cache_expires(make: Any) -> None:
    core = ScriptedCore(models=CACHED, default=lambda r: Step(
        text="<summary>s</summary>" if r.messages[-1].blocks[0].text.endswith("now")
        else "ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    calls = idle_memory(h)
    conv = await h.start()
    await h.turn("go")
    [turn] = core.requests
    await eventually(lambda: len(core.requests) == 2, timeout=3)
    idle = core.requests[1]
    # The conversation's own request, as the next turn would send it, and Memory's ask.
    assert (idle.model, idle.system, idle.tools, idle.maintenance) == (
        turn.model, turn.system, turn.tools, False)
    assert idle.messages[:len(turn.messages)] == turn.messages
    assert idle.messages[len(turn.messages)].role == Role.ASSISTANT  # the answer
    [ask] = idle.messages[len(turn.messages) + 1:]
    assert ask.role == Role.USER
    assert "Summarize up to here." in ask.blocks[0].text and "now" in ask.blocks[0].text
    assert idle.max_output_tokens == turn.max_output_tokens
    await eventually(lambda: h.rec.of(CompactionFinished), timeout=3)
    assert len(calls) == 1
    assert h.rec.of(CompactionStarted) == [CompactionStarted(conv.id)]
    assert h.rec.of(CompactionFinished) == [CompactionFinished(conv.id, True)]
    assert h.runtime.snapshot().state == AgentState.IDLE
    assert len(await h.transcript()) == 2  # no turn: nothing was said
    await eventually(lambda: any(d["decision"] == "idle_compaction" for d in decisions(h)))
    await asyncio.sleep(TTL * 0.75)
    assert len(core.requests) == 2  # once per idle time


@pytest.mark.parametrize("case", ["small", "short cache", "no cache", "off"])
async def test_no_idle_compaction_without_its_conditions(make: Any, case: str) -> None:
    models = ((replace(DEFAULT_MODELS[0], cache_ttl_s=TTL / 2), *DEFAULT_MODELS[1:])
              if case == "short cache" else DEFAULT_MODELS if case == "no cache" else CACHED)
    core = ScriptedCore(models=models, default=Step(
        text="ok", usage=Usage(500, 10) if case == "small" else BIG))
    h: Harness = await make(core=core, idle_compaction=0 if case == "off" else 1_000)
    idle_memory(h)
    await h.start()
    await h.turn("go")
    await asyncio.sleep(TTL * 0.75)  # past when it would be due
    assert len(core.requests) == 1


async def test_a_message_meanwhile_puts_it_off(make: Any) -> None:
    core = ScriptedCore(models=CACHED, default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    calls = idle_memory(h)
    await h.start()
    await h.turn("go")
    await asyncio.sleep(TTL / 4)
    await h.turn("again")  # the cache is read again: the idle time starts over
    await asyncio.sleep(TTL * 0.3)  # past when the first turn's would have come
    assert not calls
    await eventually(lambda: calls, timeout=3)


async def test_not_after_a_compaction_since_the_last_turn(make: Any) -> None:
    """The cache holds the request before that compaction: nothing to reuse."""
    core = ScriptedCore(models=CACHED, default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    passes = 0

    async def maintain(complete: Completion) -> bool:
        nonlocal passes
        passes += 1
        if passes == 2:  # after the answer
            return committed(complete, await complete("Summarize.",
                                       [Message("m", Role.USER, (Text("x"),), 0.0)],
                                       max_tokens=20, light=True, compacting=True))
        return False

    h.memory.maintain_override = maintain
    await h.start()
    await h.turn("go")
    await asyncio.sleep(TTL * 0.75)
    assert not any(c.idle for c in h.memory.contexts)


async def test_not_when_the_request_changed_since_it_was_cached(make: Any) -> None:
    """Another system prompt (the user's instructions, a note saved after the answer)
    comes before the messages: nothing of the conversation would be read from the cache."""
    from kaden.api import SettingsUpdate

    core = ScriptedCore(models=CACHED, default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    calls = idle_memory(h)
    await h.start()
    await h.turn("go")
    await h.runtime.update_settings(SettingsUpdate(system_prompt="Be brief."))
    await asyncio.sleep(TTL)
    assert not calls and len(core.requests) == 1
    assert any(d.get("outcome", "").startswith("skipped") for d in decisions(h))


async def test_an_answer_that_calls_a_tool_is_no_summary(make: Any) -> None:
    from tests.fakes.core import call

    def step(request: Any) -> Step:
        if "Summarize up to here." in request.messages[-1].blocks[0].text:
            return Step(text="Let me check first.", calls=[call("read")], usage=BIG)
        return Step(text="ok", usage=BIG)

    core = ScriptedCore(models=CACHED, default=step)
    h: Harness = await make(core=core, idle_compaction=1_000)
    outputs: list[str] = []

    async def maintain(complete: Completion) -> bool:
        if not h.memory.contexts[-1].idle:
            return False
        outputs.append(await complete("Summarize up to here.", [], max_tokens=20,
                                      compacting=True, in_conversation=True))
        return False

    h.memory.maintain_override = maintain
    await h.start()
    await h.turn("go")
    await eventually(lambda: outputs, timeout=3)
    assert outputs == [""]


async def test_not_once_the_cache_has_expired_by_the_clock(make: Any,
                                                           monkeypatch: pytest.MonkeyPatch
                                                           ) -> None:
    """A sleeping computer stops the timer's clock, not the provider's."""
    import time

    core = ScriptedCore(models=CACHED, default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    calls = idle_memory(h)
    await h.start()
    await h.turn("go")
    real = time.time
    monkeypatch.setattr(orchestrator.time, "time", lambda: real() + TTL)  # asleep meanwhile
    await asyncio.sleep(TTL * 0.75)
    assert not calls and len(core.requests) == 1
    assert any(d.get("reason") == "the cache has expired" for d in decisions(h))


async def test_stop_ends_an_idle_pass(make: Any) -> None:
    def step(request: Any) -> Step:
        if "Summarize up to here." in request.messages[-1].blocks[0].text:
            return Step(hang=True)
        return Step(text="ok", usage=BIG)

    core = ScriptedCore(models=CACHED, default=step)
    h: Harness = await make(core=core, idle_compaction=1_000)
    idle_memory(h)
    conv = await h.start()
    await h.turn("go")
    await eventually(lambda: h.rec.of(CompactionStarted), timeout=5)
    await h.runtime.stop()
    await eventually(lambda: h.rec.of(CompactionFinished), timeout=5)
    assert h.rec.of(CompactionFinished) == [CompactionFinished(conv.id, False)]
    assert core.cancelled  # its request was cancelled


def hanging_pass(request: Any) -> Step:
    if "Summarize up to here." in request.messages[-1].blocks[0].text:
        return Step(hang=True)
    return Step(text="ok", usage=BIG)


async def test_a_message_during_the_pass_ends_it(make: Any) -> None:
    """Its reply reads the conversation from the cache as it was: the pass would rewrite it."""
    core = ScriptedCore(models=CACHED, default=hanging_pass)
    h: Harness = await make(core=core, idle_compaction=1_000)
    idle_memory(h)
    conv = await h.start()
    await h.turn("go")
    await eventually(lambda: h.rec.of(CompactionStarted), timeout=5)
    await h.turn("back")
    assert h.rec.of(CompactionFinished) == [CompactionFinished(conv.id, False)]
    assert [m.blocks[0].text for m in await h.transcript()][-1] == "ok"


async def test_a_refused_start_keeps_the_open_conversations_pass(make: Any) -> None:
    from kaden.api import StartOptions

    core = ScriptedCore(models=CACHED, default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, idle_compaction=1_000)
    calls = idle_memory(h)
    await h.start()
    await h.turn("go")
    with pytest.raises(ValueError, match="fixed folder"):  # its tools take no folder
        await h.runtime.start(StartOptions(folder=str(h.data_dir)))
    await eventually(lambda: calls, timeout=5)


async def test_an_operation_that_finishes_during_the_pass_ends_it(make: Any) -> None:
    """Its result, and the wake-up it brings, do not wait for the summary."""
    from tests.fakes.core import call
    from tests.fakes.tools import FakeTools

    tools = FakeTools()
    tools.slow("work", TTL * 0.8)
    core = ScriptedCore([Step(calls=[call("work")], usage=BIG), Step(text="ok", usage=BIG)],
                        models=CACHED, default=hanging_pass)
    h: Harness = await make(core=core, tools=tools, idle_compaction=1_000,
                            initial_wait_s=0.01)
    idle_memory(h)
    conv = await h.start()
    await h.turn("go")
    await eventually(lambda: h.rec.of(CompactionStarted), timeout=5)
    await eventually(lambda: h.rec.of(CompactionFinished), timeout=5)
    assert h.rec.of(CompactionFinished) == [CompactionFinished(conv.id, False)]
    await eventually(lambda: any(d.get("outcome") == "ended" for d in decisions(h)))


async def test_a_result_that_wakes_nothing_keeps_the_pass(make: Any) -> None:
    """One of two background calls finishes: the agent waits for the other, and the pass
    still comes (the result follows what the cache holds)."""
    from tests.fakes.core import call
    from tests.fakes.tools import FakeTools

    tools = FakeTools()
    tools.slow("quick", TTL / 10)
    tools.slow("long", TTL * 5)
    core = ScriptedCore([Step(calls=[call("quick"), call("long")], usage=BIG),
                         Step(text="ok", usage=BIG)], models=CACHED,
                        default=Step(text="ok", usage=BIG))
    h: Harness = await make(core=core, tools=tools, idle_compaction=1_000,
                            initial_wait_s=0.01)
    calls = idle_memory(h)
    await h.start()
    await h.turn("go")
    await eventually(lambda: calls, timeout=5)


def turn_memory(h: Harness) -> list[tuple[bool, bool]]:
    """Memory that compacts in a cycle when the conversation can be continued, recording
    (continues, idle) for each maintain."""
    seen: list[tuple[bool, bool]] = []

    async def maintain(complete: Completion) -> bool:
        context = h.memory.contexts[-1]
        seen.append((complete.continues, context.idle))
        if not complete.continues or context.idle:
            return False
        return committed(complete, await complete("Summarize up to here.",
                                   [Message("m", Role.USER, (Text("now"),), 0.0)],
                                   max_tokens=20, compacting=True, in_conversation=True))

    h.memory.maintain_override = maintain
    return seen


async def test_a_compaction_in_a_turn_continues_the_conversation_while_its_cache_is_warm(
        make: Any) -> None:
    """As Claude Code's: the main model writes the summary from the conversation's own
    cached request, not the maintenance model from a fresh one."""
    core = ScriptedCore(models=CACHED, default=lambda r: Step(
        text="<summary>s</summary>" if r.messages[-1].blocks[0].text.endswith("now")
        else "ok"))
    h: Harness = await make(core=core, idle_compaction=0)
    seen = turn_memory(h)
    await h.start()
    await h.turn("go")
    first = core.requests[0]
    assert seen[0] == (False, False)  # nothing sent yet: nothing to continue
    await h.turn("again")
    assert (True, False) in seen
    compacting = next(r for r in core.requests
                      if r.messages[-1].blocks[0].text.endswith("now"))
    assert (compacting.model, compacting.system, compacting.maintenance) == (
        first.model, first.system, False)
    assert compacting.messages[:len(first.messages)] == first.messages


async def test_with_its_cache_gone_the_maintenance_model_summarizes(make: Any) -> None:
    core = ScriptedCore(default=Step(text="ok"))  # a model that keeps no cache
    h: Harness = await make(core=core, idle_compaction=0)
    seen = turn_memory(h)
    await h.start()
    await h.turn("go")
    await h.turn("again")
    assert seen and all(continues is False for continues, _ in seen)
