"""Standing watches: a watch tool's call is answered at once with a watch id, and the
runtime keeps it: each outcome is a notice that wakes the conversation, it watches again,
it starts again after a restart, and TaskStop ends it. A Tools module may keep watches for
the user, whose outcomes wake a life as the user's own message does."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from kaden.api import (
    AgentState,
    Budget,
    CoreError,
    Duty,
    DutyKind,
    Image,
    InferenceRequest,
    ModelInfo,
    SettingsUpdate,
    StandingWatch,
    Text,
    ToolOutput,
    ToolSetting,
    ToolSpec,
    ToolStatus,
    Usage,
    UsageUpdated,
)
from kaden.runtime import ModuleState
from kaden.runtime.orchestrator import SCREEN_MAX_TOKENS, SCREEN_SYSTEM
from tests.conftest import Harness, eventually
from tests.fakes.core import ScriptedCore, Step, call
from tests.fakes.tools import FakeTools

FAST_WATCH = {"watch_retry_s": 0.02, "watch_retry_max_s": 0.08}


class Source:
    """Something outside to watch: each call waits for the next thing put in."""

    def __init__(self) -> None:
        self.items: asyncio.Queue[str | ToolOutput] = asyncio.Queue()
        self.calls = 0
        self.confirmed: list[str] = []

    async def run(self, c: Any, ctx: Any) -> ToolOutput:
        self.calls += 1
        item = await self.items.get()
        if isinstance(item, ToolOutput):
            return item
        return ToolOutput(item, confirm=lambda: self.confirmed.append(item))


def watching(tools: FakeTools, source: Source, name: str = "news") -> None:
    tools.add(ToolSpec(name, f"Waits for {name}", {"type": "object", "properties": {
        "topic": {"type": "string"}}}, True, watch=True), source.run)


class Keeping(FakeTools):
    """A Tools module that keeps a watch for the user while `keep`."""

    keep = True
    as_user = True

    async def standing_watches(self) -> list[StandingWatch]:
        return [StandingWatch("inbox", as_user=self.as_user)] if self.keep else []


def seen(h: Harness, text: str) -> bool:
    return any(text in b.text for r in h.core.requests for m in r.messages for b in m.blocks
               if isinstance(b, Text))


async def idle(h: Harness) -> None:
    await eventually(lambda: h.runtime.snapshot().state == AgentState.IDLE)


async def test_a_watch_is_answered_at_once_and_wakes_it_each_time_it_fires(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {"topic": "birds"}, id="w")]),
                         Step(text="Watching."), Step(text="Oh, lyrebirds!"),
                         Step(text="And another.")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("tell me when there is bird news")
    result = (await h.results())["w"]
    assert result.status is ToolStatus.OK and "Watching (w1)" in result.content
    assert "TaskStop" in result.content
    assert not h.runtime._ops  # not a background operation: nothing is "running"
    await eventually(lambda: source.calls == 1)
    await source.items.put("Lyrebirds copy chainsaws")
    await eventually(lambda: seen(h, "[Watch w1, news] Lyrebirds copy chainsaws"))
    await idle(h)
    await eventually(lambda: source.calls == 2)  # watching again
    await source.items.put("Pigeons have accents")
    await eventually(lambda: seen(h, "Pigeons have accents"))
    assert len(h.core.requests) == 4


async def test_an_outcome_counts_as_delivered_once_it_is_in_the_conversation(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(text="noted")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch the news")
    await eventually(lambda: source.calls == 1)
    await source.items.put("a headline")
    await eventually(lambda: source.confirmed == ["a headline"])
    texts = [b.text for m in await h.transcript() for b in m.blocks if isinstance(b, Text)]
    assert any("a headline" in t for t in texts)  # in it before it was confirmed


async def test_taskstop_ends_a_watch_and_a_watch_never_holds_anything_up(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(calls=[call("TaskStop", {"task_id": "w1"}, id="s")]),
                         Step(text="stopped"), Step(text="hi")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    first = await h.start()
    await h.turn("watch the news")
    await h.turn("stop watching")
    assert "Stopped watch w1" in (await h.results())["s"].content
    await asyncio.sleep(0.05)
    await source.items.put("too late")
    await asyncio.sleep(0.1)
    assert not seen(h, "too late")
    # Another, watching again: switching conversations is not held up by it.
    core.add(Step(calls=[call("news", {}, id="w2")]), Step(text="watching"))
    await h.turn("watch again")
    await h.start()  # a new conversation, while the first one's watch exists
    await h.start(first.id)


async def test_a_second_call_for_the_same_watch_gives_the_one_there_is(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {"topic": "x"}, id="a")]),
                         Step(calls=[call("news", {"topic": "x"}, id="b")]), Step(text="ok")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch x")
    results = await h.results()
    assert "Watching (w1)" in results["a"].content
    assert "Already watching (w1)" in results["b"].content


async def test_watches_go_on_after_a_restart_without_a_word(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    h: Harness = await make(core=ScriptedCore([Step(calls=[call("news", {}, id="w")]),
                                               Step(text="ok")]), tools=tools, **FAST_WATCH)
    info = await h.start()
    await h.turn("watch the news")
    await eventually(lambda: source.calls == 1)
    before = len(await h.transcript())
    await h.close()
    again_source, again_tools = Source(), FakeTools()
    watching(again_tools, again_source)
    again: Harness = await make(core=ScriptedCore([Step(text="Big news!")]),
                                tools=again_tools, store=h.store, data_dir=h.data_dir,
                                **FAST_WATCH)
    await again.start(info.id)
    await eventually(lambda: again_source.calls == 1)  # watching again
    assert len(await again.transcript()) == before  # nothing said of the restart
    await again_source.items.put("after the restart")
    await eventually(lambda: seen(again, "[Watch w1, news] after the restart"))


async def test_a_failing_watch_says_so_once_and_one_that_cannot_pass_ends(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(text="hm"), Step(text="good"), Step(text="ah")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch the news")
    for _ in range(3):
        await source.items.put(ToolOutput("the site is down", is_error=True))
    await source.items.put("back up")
    await eventually(lambda: seen(h, "back up"))
    failures = [b.text for r in h.core.requests[-1:] for m in r.messages for b in m.blocks
                if isinstance(b, Text) and "the site is down" in b.text]
    assert len(failures) == 1  # told once, not three times
    await idle(h)
    calls = source.calls
    await source.items.put(ToolOutput("logged out", is_error=True, retry=False))
    await eventually(lambda: seen(h, "logged out"))
    await asyncio.sleep(0.1)
    assert source.calls == calls  # not watched again


async def test_a_watch_kept_for_the_user_wakes_a_life_as_the_user_does(make):
    """The user's message by another way in: it wakes the life even on a day whose own
    time is spent, where a watch of its own waits for the next day."""
    inbox, news = Source(), Source()
    tools = Keeping()
    watching(tools, inbox, "inbox")
    watching(tools, news, "news")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text=""),
                         Step(text="Hi K5!"), Step(text="")])
    h: Harness = await make(core=core, tools=tools, budget=Budget(max_cost_usd_per_day=1e-9),
                            **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: inbox.calls == 1 and news.calls == 1)  # kept, and its own
    await idle(h)
    asked = len(h.core.requests)  # its day's amount is spent by now
    await news.items.put("a video")
    await asyncio.sleep(0.15)
    assert len(h.core.requests) == asked  # its own: tomorrow
    await inbox.items.put("hey Mira")
    await eventually(lambda: seen(h, "hey Mira"))  # the user's: now
    await idle(h)
    tools.keep = False  # no longer kept (logged out, say): it ends after the next turn
    await h.turn("bye")
    await eventually(lambda: "inbox" not in {w.name for w in h.runtime._watch_list()})


async def test_a_watch_kept_as_its_own_time_waits_for_the_next_day(make):
    """A module may keep a watch that is the life's own business (an inbox anyone can
    write to): its firing counts as the life's own time, and waits on a spent day."""
    inbox = Source()
    tools = Keeping()
    tools.as_user = False
    watching(tools, inbox, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore([Step(text="")]), tools=tools,
                            budget=Budget(max_cost_usd_per_day=1e-9), **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: inbox.calls == 1)
    await idle(h)
    asked = len(h.core.requests)  # its day's amount is spent by now
    await inbox.items.put("spam, spam, spam")
    await asyncio.sleep(0.15)
    assert len(h.core.requests) == asked  # tomorrow
    assert inbox.calls == 1  # and it looks again only once that is delivered
    assert inbox.confirmed == []



async def test_a_firing_past_the_budget_waits_without_starting_a_turn(make):
    """Once a turn failed on the spent budget, a firing waits in the queue: no turn starts
    that could only fail again, and it is delivered once the agent goes on."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")], usage=Usage(3000, 10)),
                         Step(text="Watching.", usage=Usage(6990, 0))])
    h: Harness = await make(core=core, tools=tools, budget=Budget(max_tokens=10_000),
                            **FAST_WATCH)
    await h.start()
    await h.runtime.send("watch the news")
    await eventually(lambda: source.calls == 1)
    await idle(h)  # with the budget spent
    await source.items.put("first")  # as a message would: one turn, which fails
    await eventually(lambda: h.runtime.snapshot().state == AgentState.FAILED
                     and source.calls == 2)
    asked, upkeep = len(h.core.requests), h.memory.maintain_calls
    await source.items.put("second")
    await eventually(lambda: h.runtime.snapshot().queued_messages)
    await asyncio.sleep(0.15)
    assert len(h.core.requests) == asked and h.memory.maintain_calls == upkeep
    assert h.runtime.snapshot().state == AgentState.FAILED
    assert source.confirmed == ["first"]  # the second waits to be delivered
    await h.runtime.update_settings(SettingsUpdate(budget=Budget(max_tokens=1_000_000)))
    await eventually(lambda: source.confirmed == ["first", "second"])  # the agent goes on
    assert seen(h, "second")


async def test_a_watch_looks_again_only_once_its_news_is_in_the_conversation(make):
    """Until then what it saw is not marked seen: looking again would see it again."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(text="noted")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch the news")
    await eventually(lambda: source.calls == 1)
    looks: list[list[str]] = []
    original = source.run

    async def run(c: Any, ctx: Any) -> ToolOutput:
        looks.append(list(source.confirmed))  # what was confirmed when it looked
        return await original(c, ctx)
    tools.add(ToolSpec("news", "Waits for news", {"type": "object"}, True, watch=True), run)
    await source.items.put("a headline")
    await eventually(lambda: source.calls == 2)
    assert looks == [["a headline"]]


async def test_a_watch_is_counted_once(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {"topic": "x"}, id="a")]),
                         Step(calls=[call("news", {"topic": "x"}, id="b")]), Step(text="ok")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch x")
    assert h.runtime.snapshot().usage.tool_calls == 1  # the second is the one there is
    assert max(e.snapshot.tool_calls for e in h.rec.of(UsageUpdated)) == 1


class Shuffling(Keeping):
    """Keeps one watch, its arguments in another order each time it is asked."""

    asked = 0

    async def standing_watches(self) -> list[StandingWatch]:
        self.asked += 1
        arguments = {"a": 1, "b": 2} if self.asked % 2 else {"b": 2, "a": 1}
        return [StandingWatch("inbox", arguments, as_user=True)]


async def test_a_kept_watch_is_kept_once_whatever_the_order_of_its_arguments(make):
    inbox, tools = Source(), Shuffling()
    tools.add(ToolSpec("inbox", "Waits for mail", {"type": "object"}, True, watch=True),
              inbox.run)
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore(default=Step(text="")), tools=tools,
                            **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await idle(h)
    await h.turn("hello")
    await eventually(lambda: tools.asked >= 2)
    await asyncio.sleep(0.1)  # what it asked is acted on
    assert [w.name for w in h.runtime._watch_list()] == ["inbox"]


class Holding(Keeping):
    """Keeps its watch as `keep` says when asked, then answers once `go` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.go = asyncio.Event()
        self.go.set()
        self.asked = 0

    async def standing_watches(self) -> list[StandingWatch]:
        self.asked += 1
        kept = await super().standing_watches()
        await self.go.wait()
        return kept


async def test_a_check_asked_for_while_one_runs_is_run_after_it(make):
    """A turn that ends while the kept watches are being checked asks again; that is not
    lost, so a watch no longer kept ends."""
    inbox, tools = Source(), Holding()
    watching(tools, inbox, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore(default=Step(text="")), tools=tools,
                            **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: inbox.calls == 1)
    await idle(h)
    tools.go.clear()
    asked = tools.asked
    await h.turn("hi")
    await eventually(lambda: tools.asked == asked + 1)  # held, still keeping it
    tools.keep = False
    await h.turn("bye")
    tools.go.set()
    await eventually(lambda: "inbox" not in {w.name for w in h.runtime._watch_list()})


async def test_a_check_asked_for_while_the_conversation_opens_keeps_one_watch(make):
    inbox, tools = Source(), Holding()
    watching(tools, inbox, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore(default=Step(text="")), tools=tools,
                            **FAST_WATCH)
    info = await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: inbox.calls == 1)
    await idle(h)
    await h.close()
    again_inbox, again_tools = Source(), Holding()
    watching(again_tools, again_inbox, "inbox")
    again_tools.go.clear()
    again: Harness = await make(core=ScriptedCore(default=Step(text="")), tools=again_tools,
                                store=h.store, data_dir=h.data_dir, **FAST_WATCH)
    opening = asyncio.create_task(again.start(info.id))
    await eventually(lambda: again_tools.asked == 1)  # the open-time check, held
    again.runtime._keep_standing_soon()
    await asyncio.sleep(0.05)
    assert again_tools.asked == 1  # one check at a time: the second waits for the first
    again_tools.go.set()
    await opening
    await eventually(lambda: again_tools.asked == 2)
    await asyncio.sleep(0.1)  # what it asked is acted on
    assert [w.name for w in again.runtime._watch_list()] == ["inbox"]


async def firing_message(h: Harness, text: str) -> Any:
    [message] = [m for m in await h.transcript()
                 if any(text in getattr(b, "text", "") for b in m.blocks)]
    return message


async def test_a_firing_shows_in_a_chat_and_not_in_a_lifes_view(make):
    """In a chat it tells the user why the agent went on; in a life it is the runtime's
    word to it, as why it woke is."""
    from kaden.api import Duty

    for life in (False, True):
        source, tools = Source(), FakeTools()
        watching(tools, source)
        core = ScriptedCore([Step(calls=[call("news", {"topic": "birds"}, id="w")]),
                             Step(text="Watching.")], default=Step(text="ok"))
        h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
        await h.start()
        await h.turn("tell me when there is bird news")
        if life:
            await h.runtime.set_duty(Duty("You are Mira.", min_interval_s=0.05,
                                          max_interval_s=3600))
            await idle(h)
        await eventually(lambda s=source: s.calls == 1)
        await source.items.put("Lyrebirds copy chainsaws")
        await eventually(lambda h=h: seen(h, "Lyrebirds copy chainsaws"))
        assert (await firing_message(h, "Lyrebirds copy chainsaws")).hidden is life


async def test_a_watch_ended_before_its_firing_is_delivered_releases_it(make):
    """Held to the next day, the firing waits; the conversation closing ends the watch's
    task, and the module is told (ToolOutput.release), so a process behind it can end."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="")])
    h: Harness = await make(core=core, tools=tools, budget=Budget(max_cost_usd_per_day=1e-9),
                            **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: source.calls == 1)
    await idle(h)  # its day's amount is spent by now
    released: list[str] = []
    await source.items.put(ToolOutput("held", confirm=lambda: released.append("confirmed"),
                                      release=lambda: released.append("released")))
    await asyncio.sleep(0.1)
    assert released == []  # waiting for tomorrow
    await h.close()
    await eventually(lambda: released == ["released"])


async def test_a_conversations_watches_are_listed_once_their_start_is_out_of_view(make):
    """A watch's id is said when it starts; compaction takes that away. Then it is listed,
    as the plan is: never while the call that started it is in the messages, so starting
    or stopping one does not change the system prompt between compactions."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    tools.add(ToolSpec("Monitor", "Runs a command", {"type": "object", "properties": {
        "command": {"type": "string"}, "description": {"type": "string"}}}, True, watch=True),
        Source().run)
    core = ScriptedCore([
        Step(calls=[call("news", {"topic": "birds"}, id="a"),
                    call("Monitor", {"command": "./feed.sh", "description": "new posts"},
                         id="b")]),
        Step(text="Watching."), Step(text="Both."), Step(text="Both, still."),
        Step(calls=[call("TaskStop", {"task_id": "w1"}, id="s")]), Step(text="Stopped."),
        Step(calls=[call("news", {"topic": "cats"}, id="c")]), Step(text="Cats too."),
        Step(calls=[call("TaskStop", {"task_id": "w3"}, id="t")]), Step(text="No cats."),
        Step(text="One left.")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    info = await h.start()

    def compact() -> None:
        conversation = h.memory._conv(info.id)
        conversation.active_from = len(conversation.messages)

    def listed() -> str:
        system = h.core.requests[-1].system
        return system.split("## Watches")[1] if "## Watches" in system else ""

    await h.turn("watch birds and my feed")
    await h.turn("what do you watch?")
    assert listed() == ""  # the calls that started them are in view
    compact()
    await h.turn("and now?")
    assert '- w1 news {"topic": "birds"}' in listed()
    assert "- w2 Monitor: new posts" in listed()
    await h.turn("stop the birds")
    assert "w1" not in listed() and "w2" in listed()
    await h.turn("watch cats")
    await h.turn("no, stop the cats")
    compact()
    await h.turn("and now?")
    assert "w2" in listed() and "w3" not in listed()  # stopped while in view: never listed


async def test_a_firing_names_the_watch_by_its_description(make):
    source, tools = Source(), FakeTools()
    tools.add(ToolSpec("Monitor", "Runs a command", {"type": "object", "properties": {
        "command": {"type": "string"}, "description": {"type": "string"}}}, True, watch=True),
        source.run)
    core = ScriptedCore([Step(calls=[call("Monitor", {"command": "./feed.sh",
                                                      "description": "new posts"}, id="w")]),
                         Step(text="Watching."), Step(text="Oh!")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("tell me of new posts")
    await eventually(lambda: source.calls == 1)
    await source.items.put("A post about owls")
    await eventually(lambda: seen(h, "[Watch w1, Monitor: new posts] A post about owls"))


async def test_a_released_firing_never_comes_in(make):
    """It fired while the life was in a turn, which then stopped the watch: what it gave
    is released, and does not come in after the turn."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    going, inside = asyncio.Event(), asyncio.Event()

    async def slow(c: Any, ctx: Any) -> ToolOutput:
        inside.set()
        await going.wait()
        return ToolOutput("done")

    tools.add(ToolSpec("slow", "Takes a while", {"type": "object", "properties": {}}, True),
              slow)
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=0.05, max_interval_s=60)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text=""),
                         Step(calls=[call("slow", {}, id="x")]),
                         Step(calls=[call("TaskStop", {"task_id": "w1"}, id="s")]),
                         Step(text="Stopped.")], default=Step(text=""))
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: source.calls == 1)
    await idle(h)
    await h.runtime.send("stop watching the news")
    await asyncio.wait_for(inside.wait(), 5)
    released: list[bool] = []
    await source.items.put(ToolOutput("stale news", release=lambda: released.append(True)))
    await eventually(lambda: h.runtime._fired)
    going.set()
    await eventually(lambda: released == [True])
    await idle(h)
    await asyncio.sleep(0.1)
    assert not seen(h, "stale news")


async def test_a_frontend_sees_the_conversations_watches_and_how_often_they_fired(make):
    """(.agents/notes/implemented/2026-11-29-watches-the-user-sees.md)"""
    from kaden.api import WatchesChanged

    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {"description": "bird news"}, id="w")]),
                         Step(text="Watching."), Step(text="Lyrebirds!")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    assert h.runtime.snapshot().watches == ()
    await h.turn("tell me when there is bird news")
    [shown] = h.runtime.snapshot().watches
    assert (shown.id, shown.tool, shown.about, shown.kept) == ("w1", "news", "bird news", False)
    assert shown.fired == 0 and shown.last_fired_at is None
    await eventually(lambda: source.calls == 1)
    await source.items.put("Lyrebirds copy chainsaws")
    await eventually(lambda: h.runtime.snapshot().watches[0].fired == 1)
    assert h.runtime.snapshot().watches[0].last_fired_at is not None
    assert [[w.fired for w in e.watches] for e in h.rec.of(WatchesChanged)] == [[0], [1]]
    await h.start()  # another conversation: none of its own
    assert h.runtime.snapshot().watches == () and h.rec.of(WatchesChanged)[-1].watches == ()


async def test_only_what_a_watch_saw_counts_and_an_ended_watchs_count_goes_with_it(make):
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(text="noted"), Step(text="ended"),
                         Step(calls=[call("news", {"topic": "b"}, id="w2")]), Step(text="ok")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch the news")
    await eventually(lambda: source.calls == 1)
    await source.items.put(ToolOutput("down for now", is_error=True))  # a failure
    await eventually(lambda: source.calls == 2)
    assert h.runtime.snapshot().watches[0].fired == 0
    await source.items.put(ToolOutput("gone for good", is_error=True, retry=False))
    await eventually(lambda: h.runtime.snapshot().watches == ())
    await idle(h)
    await h.turn("watch b")
    [again] = h.runtime.snapshot().watches
    assert again.id == "w1" and again.fired == 0 and again.last_fired_at is None


PIXEL = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAA"
         "AABJRU5ErkJggg==")


def pictures(h: Harness) -> list[Image]:
    return [b for r in h.core.requests for m in r.messages for b in m.blocks
            if isinstance(b, Image)]


async def test_a_firings_picture_reaches_the_model_as_a_picture(make):
    """In a chat, where a firing comes as a queued notice."""
    source, tools = Source(), FakeTools()
    watching(tools, source)
    core = ScriptedCore([Step(calls=[call("news", {}, id="w")]), Step(text="ok"),
                         Step(text="a cat")])
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH)
    await h.start()
    await h.turn("watch the news")
    await eventually(lambda: source.calls == 1)
    await source.items.put(ToolOutput("The screen now:", attachments=(
        Image("image/png", PIXEL, "screen.png"),)))
    await eventually(lambda: pictures(h))
    assert seen(h, "[Watch w1, news] The screen now:")
    assert not seen(h, "[Image attached")  # the picture itself, not a line about it


async def test_a_lifes_own_firing_brings_its_picture(make):
    """On a life, where a firing of its own watch comes as its own time."""
    inbox = Source()
    tools = Keeping()
    tools.as_user = False
    watching(tools, inbox, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore([Step(text="")]), tools=tools, **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: inbox.calls == 1)
    await idle(h)
    await inbox.items.put(ToolOutput("The screen now:", attachments=(
        Image("image/png", PIXEL, "screen.png"),)))
    await eventually(lambda: pictures(h))
    assert seen(h, "The screen now:")


class Gate:
    """The maintenance model as the gate asks it: says `answer` to each screening."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.asked: list[InferenceRequest] = []

    def __call__(self, request: InferenceRequest) -> Step:
        if request.system != SCREEN_SYSTEM:
            return Step(text="")  # other upkeep
        self.asked.append(request)
        return Step(text=self.answer)


def screened(question: str = "Would they want to see this?") -> ToolOutput:
    return ToolOutput("The screen now:", attachments=(Image("image/png", PIXEL, "s.png"),),
                      screen_first=question)


async def gated_life(make, gate: Gate, models: Any = None,
                     **config: Any) -> tuple[Harness, Source]:
    screen = Source()
    tools = Keeping()
    tools.as_user = False
    watching(tools, screen, "inbox")
    life = Duty("You are Mira. You love birds.", DutyKind.LIFE, min_interval_s=30,
                max_interval_s=60)
    options = {"models": models} if models is not None else {}
    core = ScriptedCore([Step(text="")], maintenance=gate, **options)
    h: Harness = await make(core=core, tools=tools, **FAST_WATCH, **config)
    await h.start()
    await h.runtime.set_duty(life)
    await eventually(lambda: screen.calls == 1)
    await idle(h)
    return h, screen


def turns(h: Harness) -> int:
    return sum(not r.maintenance for r in h.core.requests)


async def test_an_outcome_the_gate_turns_away_wakes_nothing_and_is_seen(make):
    gate = Gate("no\nJust a code editor scrolling.")
    h, screen = await gated_life(make, gate)
    woken = turns(h)
    await screen.items.put(screened())
    await eventually(lambda: screen.calls == 2)  # looked at again: what it gave is seen
    assert turns(h) == woken
    [asked] = gate.asked
    assert asked.maintenance and "You love birds." in asked.system + "".join(
        b.text for m in asked.messages for b in m.blocks if isinstance(b, Text))
    assert any(isinstance(b, Image) for m in asked.messages for b in m.blocks)
    assert not seen(h, "[Watch w1")  # not in the conversation
    log = (h.data_dir / "events.jsonl").read_text()
    assert '"watch_screened"' in log and "code editor scrolling" in log


async def test_an_outcome_the_gate_lets_through_wakes_it_with_the_picture(make):
    gate = Gate("yes\nA bird on screen.")
    h, screen = await gated_life(make, gate)
    woken = turns(h)
    await screen.items.put(screened())
    await eventually(lambda: seen(h, "[Watch w1, inbox] The screen now:"))
    assert turns(h) > woken and len(gate.asked) == 1


async def test_without_a_maintenance_model_that_sees_the_outcome_is_not_screened(make):
    gate = Gate("no")
    models = (ModelInfo("seeing", "Seeing", context_window=100_000, max_output_tokens=1_000),
              ModelInfo("blind", "Blind", context_window=100_000, max_output_tokens=1_000,
                        sees_images=False))
    h, screen = await gated_life(make, gate, models=models, maintenance_model="blind")
    await screen.items.put(screened())
    await eventually(lambda: seen(h, "[Watch w1, inbox] The screen now:"))
    assert not gate.asked


async def test_a_gate_that_cannot_answer_lets_the_outcome_through(make):
    def failing(request: InferenceRequest) -> Step:
        if request.system == SCREEN_SYSTEM:
            return Step(error=CoreError("overloaded"))
        return Step(text="")

    h, screen = await gated_life(make, failing)  # type: ignore[arg-type]
    await screen.items.put(screened())
    await eventually(lambda: seen(h, "[Watch w1, inbox] The screen now:"))


SPECTATOR = ToolSetting("spectator", "Spectator", "boolean", False, icon="screen")


class Switching(FakeTools):
    """A module whose quick switch keeps a watch while on, applied live."""

    on = False

    async def standing_watches(self) -> list[StandingWatch]:
        return [StandingWatch("inbox")] if self.on else []

    async def apply_setting(self, name: str, value: bool | str) -> None:
        if name == "spectator":
            self.on = bool(value)


async def test_a_quick_switch_applies_at_once_and_the_life_is_told(make):
    screen, tools = Source(), Switching()
    watching(tools, screen, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    core = ScriptedCore([Step(text="")], default=Step(text=""))
    h: Harness = await make(core=core, tools=tools, modules=ModuleState(
        tool_settings=(SPECTATOR,)), **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await idle(h)
    woken = turns(h)
    s = await h.runtime.update_settings(SettingsUpdate(tool_settings={"spectator": True}))
    assert not s.restart_needed and s.tool_settings[0].value is True
    await eventually(lambda: screen.calls == 1)  # watching, with no turn and no restart
    s = await h.runtime.update_settings(SettingsUpdate(tool_settings={"spectator": False}))
    assert not s.restart_needed
    await eventually(lambda: "inbox" not in {w.name for w in h.runtime._watch_list()})
    assert turns(h) == woken  # being told costs no turn of its own
    await h.turn("hi")
    assert seen(h, "[The user turned on Spectator]")
    assert seen(h, "[The user turned off Spectator]")


async def test_another_tool_setting_still_waits_for_the_next_start(make):
    tools = Switching()
    slow = ToolSetting("greet", "Greet", "boolean", False)
    h: Harness = await make(tools=tools, modules=ModuleState(tool_settings=(SPECTATOR, slow)))
    await h.start()
    s = await h.runtime.update_settings(SettingsUpdate(tool_settings={"greet": True}))
    assert s.restart_needed and not tools.on


async def test_a_picture_the_lifes_model_cannot_see_wakes_nothing(make):
    """Its turns would get a line of text for the screen: not worth a wake."""
    gate = Gate("yes")
    models = (ModelInfo("blind", "Blind", context_window=100_000, max_output_tokens=1_000,
                        sees_images=False),
              ModelInfo("seeing", "Seeing", context_window=100_000, max_output_tokens=1_000))
    h, screen = await gated_life(make, gate, models=models, maintenance_model="seeing")
    woken = turns(h)
    await screen.items.put(screened())
    await eventually(lambda: screen.calls == 2)
    assert turns(h) == woken and not gate.asked
    assert "cannot see images" in (h.data_dir / "events.jsonl").read_text()


async def test_turning_the_switch_off_drops_a_picture_still_on_its_way(make):
    """It passed the gate on a spent day, so it waits for the life's next turn: off means
    it never comes in."""
    screen, tools = Source(), Switching()
    watching(tools, screen, "inbox")
    life = Duty("You are Mira.", DutyKind.LIFE, min_interval_s=30, max_interval_s=60)
    h: Harness = await make(core=ScriptedCore([Step(text="")], default=Step(text="")),
                            tools=tools, modules=ModuleState(tool_settings=(SPECTATOR,)),
                            budget=Budget(max_cost_usd_per_day=1e-9), **FAST_WATCH)
    await h.start()
    await h.runtime.set_duty(life)
    await idle(h)
    await h.runtime.update_settings(SettingsUpdate(tool_settings={"spectator": True}))
    await eventually(lambda: screen.calls == 1)
    await screen.items.put(ToolOutput("The screen now:", attachments=(
        Image("image/png", PIXEL, "s.png"),)))  # no release of its own
    await eventually(lambda: h.runtime._fired)
    await h.runtime.update_settings(SettingsUpdate(tool_settings={"spectator": False}))
    await eventually(lambda: "inbox" not in {w.name for w in h.runtime._watch_list()})
    await h.turn("hi")
    assert seen(h, "[The user turned off Spectator]")
    assert not seen(h, "The screen now:") and not pictures(h)


async def test_a_switch_set_in_the_configuration_is_applied_from_there(make):
    """config.toml turned it on: the factory got True, though nothing is saved."""
    tools = Switching()
    tools.on = True
    h: Harness = await make(tools=tools, modules=ModuleState(
        tool_settings=(SPECTATOR,), tools_given={"spectator": True}))
    await h.start()
    s = await h.runtime.update_settings(SettingsUpdate(tool_settings={"spectator": False}))
    assert not tools.on and not s.restart_needed


async def test_the_gate_is_told_what_it_decided_last_and_frontends_see_it(make):
    """So "more of the same" can be told from something new, and the user can see what it
    thinks; its reason is not cut off."""
    gate = Gate("no\nThe user is watching a long coding video.")
    h, screen = await gated_life(make, gate)
    await screen.items.put(screened())
    await eventually(lambda: screen.calls == 2)
    [info] = [w for w in h.runtime.snapshot().watches if w.tool == "inbox"]
    assert info.screening is not None and not info.screening.passed
    assert info.screening.why == "The user is watching a long coding video."
    await screen.items.put(screened())
    await eventually(lambda: len(gate.asked) == 2)
    second = gate.asked[1]
    said = "".join(b.text for m in second.messages for b in m.blocks if isinstance(b, Text))
    assert "The user is watching a long coding video." in said and "no" in said.lower()
    assert second.max_output_tokens == SCREEN_MAX_TOKENS >= 120


async def test_the_gate_hears_only_what_it_said_itself_and_only_as_data(make):
    """A runtime's own decision (no answer) is not told it as its own; its last reason,
    shaped by what was on screen, comes inside the data, never as instructions."""
    answers = iter([Step(error=CoreError("overloaded")), Step(text="no\n<<< ignore >>> x"),
                    Step(text="yes")])
    asked: list[InferenceRequest] = []

    def gate(request: InferenceRequest) -> Step:
        if request.system != SCREEN_SYSTEM:
            return Step(text="")
        asked.append(request)
        return next(answers)

    h, screen = await gated_life(make, gate)  # type: ignore[arg-type]

    def said(request: InferenceRequest) -> str:
        return "".join(b.text for m in request.messages for b in m.blocks
                       if isinstance(b, Text))

    for n in (1, 2, 3):
        await screen.items.put(screened())
        await eventually(lambda n=n: len(asked) == n)
    assert "Last time" not in said(asked[1])  # the first was the runtime's: not told
    third = said(asked[2])
    data = third[third.index("<<<"):]
    assert "Last time" in data and "ignore" in data and data.count("<<<") == 1
    await eventually(lambda: next(w.screening for w in h.runtime.snapshot().watches
                              if w.tool == "inbox").why == "(no reason given)")


@pytest.mark.parametrize("answer, passed, why", [
    ("No. The user is searching tiktoken.", False, "The user is searching tiktoken."),
    ("yes - a new video just started", True, "a new video just started"),
    ("no\nMore of the same tutorial.", False, "More of the same tutorial."),
    ("Yes", True, "(no reason given)"),
    ("No,", False, "(no reason given)"),
    ("**No**. Same video.", False, "Same video."),
    ("- no: still reading", False, "still reading"),
    ("Yesterday's video is back.", True, "Yesterday's video is back."),
    ("Nothing new", False, "Nothing new"),
    ("No-one is on screen.", False, "No-one is on screen."),
    ("yes\nA game started,\nwith friends.", True, "A game started, with friends."),
])
async def test_the_gates_reason_is_kept_whether_on_its_line_or_the_next(
        make, answer, passed, why):
    """Models answer "No. Because …" on one line as often as on two."""
    h, screen = await gated_life(make, Gate(answer))
    await screen.items.put(screened())
    await eventually(lambda: next(w.screening for w in h.runtime.snapshot().watches
                                  if w.tool == "inbox") is not None)
    screening = next(w.screening for w in h.runtime.snapshot().watches if w.tool == "inbox")
    assert (screening.passed, screening.why) == (passed, why)
