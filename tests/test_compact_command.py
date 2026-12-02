"""/compact: the user compacts the conversation now, saying what to keep, as in Claude Code
(.agents/notes/implemented/2026-12-02-compaction-as-claude-codes.md)."""

from __future__ import annotations

from typing import Any

import pytest

from kaden.api import (
    AgentState,
    CompactionFinished,
    CompactionStarted,
    Completion,
    Message,
    Refusal,
    Role,
    RuntimeStateError,
    Text,
)
from tests.conftest import Harness, eventually
from tests.fakes.core import ScriptedCore, Step


def committed(complete: Any, summary: str) -> bool:
    """As a Memory does: a summary given is committed, and the runtime told so."""
    if summary:
        complete.compacted()
    return bool(summary)



async def test_compact_compacts_now_with_what_to_keep(make: Any) -> None:
    h: Harness = await make(core=ScriptedCore(default=Step(text="<summary>s</summary>")))
    asked: list[str] = []

    async def maintain(complete: Completion) -> bool:
        context = h.memory.contexts[-1]
        if not context.compact:
            return False
        asked.append(context.focus)
        return committed(complete, await complete("Summarize.", [Message("m", Role.USER, (Text("x"),), 0)],
                                   max_tokens=20, compacting=True))
    h.memory.maintain_override = maintain
    await h.start()
    await h.turn("hi")
    await h.runtime.compact("keep the auth bug")
    assert asked == ["keep the auth bug"]
    await h.rec.wait_for(lambda r: r.of(CompactionFinished))
    assert h.rec.of(CompactionStarted)
    assert h.runtime.snapshot().state == AgentState.IDLE  # no turn: nothing said


async def test_compact_is_refused_while_the_agent_works(make: Any) -> None:
    h: Harness = await make(core=ScriptedCore([Step(text="", hang=True)]))
    await h.start()
    await h.runtime.send("go")
    await eventually(lambda: h.runtime.snapshot().state == AgentState.THINKING)
    with pytest.raises(RuntimeStateError) as refused:
        await h.runtime.compact()
    assert refused.value.reason is Refusal.BUSY
    await h.runtime.stop()


async def test_slash_compact_in_the_message_box_compacts_and_sends_nothing(make: Any) -> None:
    """/compact, or /compact and what to keep: the command, not a message to the agent."""
    import asyncio

    from kaden.frontends.desktop.viewmodel import Controller, ConversationModel

    h: Harness = await make()
    await h.start()
    compacted: list[str] = []
    sent: list[str] = []

    async def compact(focus: str = "") -> None:
        compacted.append(focus)

    async def send(text: str, files=(), *, spoken: bool = False, **kw) -> None:
        sent.append(text)
    h.runtime.compact = compact  # type: ignore[method-assign]
    h.runtime.send = send  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    for text in ("/compact", "  /compact   keep the auth bug ", "/compactly speaking"):
        controller.send(text)
    await asyncio.sleep(0.05)
    assert compacted == ["", "keep the auth bug"]
    assert sent == ["/compactly speaking"]  # not the command


async def test_after_a_compaction_the_tools_put_back_what_it_was_working_on(make: Any) -> None:
    """Each Tools module's after_compaction, within a share of the context, as a notice
    the model sees and the user's view does not; nothing when nothing was compacted."""
    h: Harness = await make(core=ScriptedCore(default=Step(text="<summary>s</summary>")))
    budgets: list[int] = []

    async def after_compaction(conversation_id: str, max_tokens: int) -> str:
        budgets.append(max_tokens)
        return "Files you were working on, as they are now:\n\napp.py:\n```\nx = 1\n```"
    h.tools.after_compaction = after_compaction  # type: ignore[method-assign]
    compacts = [False, True]

    async def maintain(complete: Completion) -> bool:
        if not h.memory.contexts[-1].compact:
            return False
        if not compacts.pop(0):
            return False
        return committed(complete, await complete("Summarize.", [Message("m", Role.USER, (Text("x"),), 0)],
                                   max_tokens=20, compacting=True))
    h.memory.maintain_override = maintain
    conv = await h.start()
    await h.turn("hi")
    await h.runtime.compact()  # Memory compacted nothing
    assert budgets == []
    await h.runtime.compact()
    assert budgets and 0 < budgets[0] < h.memory.contexts[-1].max_tokens
    [back] = [m for m in await h.memory.history(conv.id)
              if any("as they are now" in getattr(b, "text", "") for b in m.blocks)]
    assert back.hidden and back.role is Role.USER


async def test_a_new_chat_has_nothing_to_compact(make: Any) -> None:
    h: Harness = await make()
    await h.start()
    with pytest.raises(RuntimeStateError, match="nothing to compact"):
        await h.runtime.compact()


async def test_a_refused_slash_compact_keeps_its_text_and_takes_a_new_line(make: Any) -> None:

    from kaden.frontends.desktop.viewmodel import Controller, ConversationModel

    h: Harness = await make()
    await h.start()
    focuses: list[str] = []

    async def compact(focus: str = "") -> None:
        focuses.append(focus)
        raise RuntimeStateError("There is nothing to compact yet.", Refusal.NOT_PENDING)
    h.runtime.compact = compact  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    refused: list[bool] = []
    controller.send("/compact\nkeep the auth bug", refused=lambda: refused.append(True))
    await eventually(lambda: refused)
    assert focuses == ["keep the auth bug"]


async def test_a_message_of_attachments_alone_is_sent(make: Any) -> None:
    """No text to read a /compact in: the files go as ever."""
    import asyncio

    from kaden.frontends.desktop.viewmodel import Controller, ConversationModel

    h: Harness = await make()
    await h.start()
    sent: list[list[str]] = []

    async def send(text: str, files=(), *, spoken: bool = False, **kw) -> None:
        sent.append(list(files))
    h.runtime.send = send  # type: ignore[method-assign]
    Controller(h.runtime, ConversationModel()).send("", ["a.png"])
    await asyncio.sleep(0.05)
    assert sent == [["a.png"]]


async def test_stop_ends_a_compaction_the_user_asked_for_and_a_second_waits_none(
        make: Any) -> None:
    """/compact is kept as the idle pass is: Stop ends it; it is not run twice at once."""
    import asyncio

    h: Harness = await make()
    started, ended = asyncio.Event(), asyncio.Event()

    async def maintain(complete: Completion) -> bool:
        if not h.memory.contexts[-1].compact:
            return False
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.set()
        return False
    h.memory.maintain_override = maintain
    await h.start()
    await h.turn("hi")
    compacting = asyncio.create_task(h.runtime.compact())
    await asyncio.wait_for(started.wait(), 5)
    await h.runtime.stop()
    await asyncio.wait_for(ended.wait(), 15)
    await asyncio.wait_for(compacting, 5)
