"""API values survive the headless channel's JSON both ways."""

from __future__ import annotations

import json

import pytest

from kaden.api import (
    AgentState,
    Budget,
    ConversationInfo,
    Decision,
    Duty,
    DutyKind,
    EventEnvelope,
    Message,
    MessageCommitted,
    ModelInfo,
    OperationInfo,
    OperationResult,
    PermissionPolicy,
    PlanItem,
    PlanStatus,
    Prompt,
    PromptOpened,
    Reasoning,
    Role,
    RuntimeSnapshot,
    ServerToolUse,
    Settings,
    SettingsUpdate,
    StartOptions,
    StateChanged,
    Text,
    ToolCall,
    ToolResult,
    ToolStatus,
    Usage,
    UsageSnapshot,
)
from kaden.frontends.wire import from_json, to_json

CALL = ToolCall("c1", "search", {"type": "Text", "query": "x"})  # arguments stay a dict
MESSAGE = Message("m1", Role.ASSISTANT, (
    Text("hi"), Reasoning("hmm", state={"sig": "s"}, model="m"), CALL,
    ToolResult("c1", ToolStatus.OK, "found"), OperationResult("c2", ToolStatus.ERROR, "no"),
    ServerToolUse("s1", "web_search", {"q": "x"}, "Searched", "pages")), 1.5)
INFO = ConversationInfo("conv", "Title", 1.0, 2.0, folder="/w",
                        duty=Duty("Watch", DutyKind.LIFE, model="m"),
                        plan=(PlanItem("Read", PlanStatus.DOING, 3.0, "n"),))


@pytest.mark.parametrize("value", [
    MESSAGE, INFO,
    StateChanged(AgentState.THINKING, 2),
    MessageCommitted(MESSAGE),
    PromptOpened(Prompt("r1", "permission", "write", CALL, {"read_only": False, "reason": "why"})),
    RuntimeSnapshot(
        seq=4, state=AgentState.IDLE, conversation=INFO, config=None, model="m",
        usage=UsageSnapshot(Usage(1, 2, cost_usd=0.5), 3, 4.0, {"max_cost_usd": 1.0}),
        operations=(OperationInfo(CALL, 1.0, "half", True),),
        queued_messages=(), duty_wake_at=9.0),
    SettingsUpdate(budget=Budget(max_cost_usd=2.0), permissions=PermissionPolicy.ASK),
    StartOptions(conversation_id="c"),
    ModelInfo("m", "M", context_window=10),
])
def test_values_round_trip(value):
    assert from_json(json.loads(json.dumps(to_json(value)))) == value


def test_free_json_that_looks_like_an_api_value_stays_as_it_is():
    """A tool's arguments are whatever the model wrote: a "type" key in them names
    nothing of the API."""
    call = ToolCall("c1", "render", {"block": {"type": "Text", "text": "x"},
                                     "stop": {"type": "ToolCall"}})
    assert from_json(to_json(call)) == call
    assert from_json(to_json(call)).arguments["block"] == {"type": "Text", "text": "x"}


def test_an_envelope_and_enums_by_hint():
    envelope = EventEnvelope(3, StateChanged(AgentState.IDLE))
    assert from_json(to_json(envelope)) == envelope
    assert from_json("allow_once", Decision) is Decision.ALLOW_ONCE


def test_settings_round_trip():
    from tests.fakes.settings import settings

    value: Settings = settings()
    decoded = from_json(json.loads(json.dumps(to_json(value))))
    assert isinstance(decoded, Settings)
    assert to_json(decoded) == to_json(value)  # lists come back as tuples


async def test_a_message_that_cannot_be_read_does_not_end_the_channel():
    """The child still runs: one bad line, or a listener that fails, is dropped and said
    in the log, and what follows is heard."""
    import asyncio
    from types import SimpleNamespace

    from kaden.frontends.remote import Channel

    out, err = asyncio.StreamReader(), asyncio.StreamReader()
    channel = Channel(SimpleNamespace(stdout=out, stderr=err, stdin=None))  # type: ignore[arg-type]
    heard: list[EventEnvelope | None] = []
    channel.listeners.append(heard.append)
    good = {"method": "event", "params": {"seq": 2, "event": to_json(StateChanged(AgentState.IDLE))}}
    out.feed_data(b"not json\n")
    out.feed_data(json.dumps({"method": "event", "params": {"seq": 1}}).encode() + b"\n")
    out.feed_data(json.dumps(good).encode() + b"\n")
    for _ in range(20):
        await asyncio.sleep(0)
    assert heard == [EventEnvelope(2, StateChanged(AgentState.IDLE))]
    assert not channel.ended.is_set()
    out.feed_eof()
    err.feed_eof()
    await channel.ended.wait()
    assert heard[-1] is None


def test_tool_icons_cross_the_channel():
    from kaden.api import ToolTitles

    said = ToolTitles({"look": "Look around"}, {"look": "web"}, {"face": "expression"})
    assert from_json(json.loads(json.dumps(to_json(said)))) == said
    older = {"type": "ToolTitles", "titles": {"look": "Look around"}}  # a child before icons
    assert from_json(older) == ToolTitles({"look": "Look around"}, {})


def test_panels_cross_the_channel():
    from kaden.api import Panel, PanelRow, PanelsChanged

    said = PanelsChanged((Panel("0:follows", "Bilibili", (PanelRow("Nature Notes", "birds"),),
                                note="Following 1"),))
    assert from_json(json.loads(json.dumps(to_json(said)))) == said


def test_watches_cross_the_channel():
    from kaden.api import WatchesChanged, WatchInfo

    said = WatchesChanged((WatchInfo("w3", "Monitor", "daily clock", False, 2, 1795976903.0),
                           WatchInfo("w1", "BiliWatchMessages", None, True, 0, None)))
    assert from_json(json.loads(json.dumps(to_json(said)))) == said
