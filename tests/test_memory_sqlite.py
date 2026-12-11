import asyncio
import json
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from kaden.api import (
    PROFILE,
    ContextRequest,
    InstancePaths,
    Memory,
    Message,
    OpaqueBlock,
    Reasoning,
    Role,
    Text,
    ToolCall,
    ToolResult,
    ToolStatus,
)
from kaden.memory.sqlite import SCHEMA_VERSION, CompactionConfig, SqliteMemory, factory
from kaden.runtime.budget import estimate_tokens
from tests.conformance.memory_suite import (
    TOKEN_RE,
    WINDOW,
    FakeCompletion,
    MemoryConformance,
    MemoryFactory,
    active,
    addendum,
    assert_archived,
    assert_well_formed,
    context,
    count_tokens,
    text_message,
    tokens,
    tool_exchange,
)

CONFIG = CompactionConfig(trigger_fraction=0.75, remove_fraction=0.5, summary_fraction=0.05,
                          long_term_fraction=0.05)
SUMMARY_TOKENS = CONFIG.summary_fraction * WINDOW
_FACT_RE = re.compile(r"remember: ([a-z ]+)")


def tagged(kept: list[str], text: str) -> str:
    """A summary for compaction; for the pass after an answer, each "remember: …" fact not
    yet in the profile, appended to it."""
    if not text.startswith("You keep the long-term memory"):
        return f"<summary>\nSummary: {' '.join(kept)}\n</summary>"
    profile = text.split("The profile:")[1].split("Notes shown in full:")[0]
    exchange = text.split("Other notes (title: description):")[1]
    facts = [f for f in dict.fromkeys(_FACT_RE.findall(exchange)) if f not in profile]
    return "".join(f'<append title="{PROFILE}">{f}</append>' for f in facts)


def answer(token: str = "done") -> Message:
    return text_message(token, Role.ASSISTANT)


class TestSqliteMemory(MemoryConformance):
    @pytest.fixture
    def memory_factory(self, tmp_path: Path):
        return lambda: SqliteMemory(tmp_path / "memory.db", CONFIG)

    @pytest.fixture
    def completion(self) -> FakeCompletion:
        return FakeCompletion(render=tagged)

    # The built-in Memory's own: a fixed profile and topic notes.

    async def test_the_profile_is_seen_in_full_other_notes_by_title(
            self, open_memory: MemoryFactory):
        memory = open_memory()
        await self.editable(memory)
        [profile] = await memory.notes()
        assert profile.title == PROFILE and profile.text == ""
        conv = await memory.create_conversation(title="test")
        await memory.append(conv.id, [text_message("tok0001")])
        await memory.save_note(PROFILE, "", "Lives in Oslo.")
        note = await memory.save_note("Kaden", "The user's AI agent project",
                                      "Written in Python; the user pushes to main.")
        assert note.source_conversation_id is None
        text = await addendum(memory, conv.id)
        assert "Lives in Oslo." in text and "Kaden" in text
        assert "The user's AI agent project" in text and "pushes to main" not in text
        await memory.aclose()

        memory = open_memory()
        renamed = await memory.save_note("Kaden app", "", "Python.", note_id=note.id)
        assert (renamed.id, renamed.description) == (note.id, "The user's AI agent project")
        same = await memory.save_note("kaden APP", "", "Python 3.13.")  # case ignored
        assert same.id == note.id and same.text == "Python 3.13."
        assert [n.title for n in await memory.notes()] == [PROFILE, "Kaden app"]
        with pytest.raises(ValueError):
            await memory.save_note("Other", "", "x", note_id=profile.id)  # keeps its title
        with pytest.raises(ValueError):
            await memory.delete_note(profile.id)
        await memory.delete_note(note.id)
        assert [n.title for n in await memory.notes()] == [PROFILE]
        assert "Kaden" not in await addendum(memory, conv.id)
        with pytest.raises(KeyError):
            await memory.delete_note(note.id)

    async def test_memories_outlive_the_conversation_they_came_from(self, memory: Memory):
        doomed = await memory.create_conversation()
        try:
            await memory.save_note("Diet", "What the user eats", "Is vegetarian",
                                   conversation_id=doomed.id)
            await memory.delete_conversation(doomed.id)
        except NotImplementedError:
            pytest.skip("editing memories and deleting conversations are optional")
        kept = [n for n in await memory.notes() if n.title == "Diet"]
        assert [(n.text, n.source_conversation_id) for n in kept] == [("Is vegetarian", None)]
        with pytest.raises(KeyError):
            await memory.save_note("x", "", "y", conversation_id="missing")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "memory.db"


@pytest.fixture
async def open_store(db: Path):
    opened: list[SqliteMemory] = []

    def open_(config: CompactionConfig = CONFIG) -> SqliteMemory:
        opened.append(SqliteMemory(db, config))
        return opened[-1]

    yield open_
    for memory in opened:
        await memory.aclose()


async def fill(memory: SqliteMemory, conversation_id: str, toks: list[str]) -> list[Message]:
    messages = [text_message(t) for t in toks]
    await memory.append(conversation_id, messages)
    return messages


async def maintain(memory: SqliteMemory, conversation_id: str, completion,
                   window: int = WINDOW) -> bool:
    return await memory.maintain(conversation_id, completion, context(conversation_id, window))


async def test_factory_uses_the_instance_data_dir(tmp_path: Path):
    memory = factory({"trigger_fraction": 0.5}, InstancePaths(tmp_path))
    try:
        assert isinstance(memory, SqliteMemory)
        await memory.create_conversation(title="test")
        assert (tmp_path / "memory.db").exists()
    finally:
        await memory.aclose()
    with pytest.raises(TypeError):
        factory({"no_such_option": 1}, InstancePaths(tmp_path))


@pytest.mark.parametrize("fraction", [0.25, 0.5, 0.75])
async def test_remove_fraction_controls_how_much_is_compacted(open_store, fraction: float):
    memory = open_store(CompactionConfig(remove_fraction=fraction))
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))  # equal-sized messages
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    removed = len(messages) - len(await active(memory, conv.id))
    assert removed == round(len(messages) * fraction)


async def test_a_compaction_summarizes_all_but_the_newest_tenth_by_default(open_store):
    """Most of it, as Claude Code (which summarizes all of it), for about a quarter less
    sent each step; the newest tenth stays word for word, the work under way with it."""
    import inspect

    from kaden.memory.files import FilesMemory
    from kaden.memory.sqlite import COMPACTION

    assert CompactionConfig().remove_fraction == COMPACTION.remove_fraction == 0.9

    for module in (SqliteMemory, FilesMemory):
        assert inspect.signature(module).parameters["config"].default == COMPACTION
    memory = open_store(CompactionConfig())
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    assert len(await active(memory, conv.id)) == 4  # of 40


async def test_trigger_is_a_fraction_of_the_window(open_store):
    conv_messages = [text_message(t) for t in tokens(0, 40)]
    window = 2 * count_tokens(conv_messages)
    for fraction, compacts in ((0.75, False), (0.25, True)):
        memory = open_store(CompactionConfig(trigger_fraction=fraction))
        conv = await memory.create_conversation(title="test")
        await memory.append(conv.id, conv_messages)
        completion = FakeCompletion(render=tagged)
        assert await maintain(memory, conv.id, completion, window) is compacts
        assert bool(completion.calls) is compacts


async def test_compaction_starts_at_ninety_percent_by_default(open_store):
    """The context is used nearly to the full; a margin covers token-count estimates."""
    conv_messages = [text_message(t) for t in tokens(0, 40)]
    size = count_tokens(conv_messages)
    for window, compacts in ((int(size / 0.88), False), (int(size / 0.92), True)):
        memory = open_store(CompactionConfig())
        conv = await memory.create_conversation(title="test")
        await memory.append(conv.id, conv_messages)
        assert await maintain(memory, conv.id, FakeCompletion(render=tagged), window) is compacts


def with_topics(*topics: str) -> Callable[[list[str], str], str]:
    def render(kept: list[str], text: str) -> str:
        listed = "\n".join(f"- {t}" for t in topics)
        return f"<summary>\nSummary: {' '.join(kept)}\n</summary>\n<topics>\n{listed}\n</topics>"
    return render


async def test_the_summary_ends_with_the_topics_covered(open_store):
    """One line per topic survives every rewrite, so the agent knows what to search for."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    assert await maintain(memory, conv.id, FakeCompletion(
        render=with_topics("Backup script (Nov 3)")))
    summary = await addendum(memory, conv.id)
    assert "Topics so far" in summary and "- Backup script (Nov 3)" in summary
    assert summary.index("Summary:") < summary.index("Topics so far")

    await fill(memory, conv.id, tokens(40, 80))
    completion = FakeCompletion(render=with_topics("Backup script (Nov 3)",
                                                   "Hosting (Nov 4)"))
    assert await maintain(memory, conv.id, completion)
    prompt = completion.calls[0]["system"]
    assert "every topic" in prompt and "- Backup script (Nov 3)" in prompt
    assert "- Hosting (Nov 4)" in await addendum(memory, conv.id)


async def test_an_overlong_summary_loses_prose_before_topics(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    words = " ".join(f"word{i}" for i in range(int(SUMMARY_TOKENS) * 2))

    def render(kept: list[str], text: str) -> str:
        return f"<summary>{words}</summary><topics>\n- Postgres backup script\n</topics>"

    assert await maintain(memory, conv.id, FakeCompletion(render=render))
    state = await memory.inspect(conv.id)
    assert state is not None and state.summary.endswith("- Postgres backup script")
    assert count_tokens(state.summary) <= SUMMARY_TOKENS


async def test_a_long_task_from_one_message_is_compacted_between_its_steps(open_store):
    """One message, then many tool steps: compaction cuts between finished steps, and the
    message the task started from stays in view so the agent keeps its wording."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    task = text_message("tok9999")
    steps = [m for t in tokens(0, 20) for m in tool_exchange(t)]
    await memory.append(conv.id, [task, *steps])
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    view = await active(memory, conv.id)
    assert view[0] == task and view[1].role is Role.ASSISTANT
    assert 0 < len(view) - 1 < len(steps) and view[1:] == steps[len(steps) - len(view) + 1:]
    assert_well_formed(view)
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))  # and again
    again = await active(memory, conv.id)
    assert again[0] == task and len(again) < len(view) and again[1].role is Role.ASSISTANT


async def test_turns_are_still_cut_at_a_message_when_one_is_far_enough_back(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    first = [text_message("tok9998"), *(m for t in tokens(0, 12) for m in tool_exchange(t))]
    second = [text_message("tok9999"), *(m for t in tokens(12, 4) for m in tool_exchange(t))]
    await memory.append(conv.id, [*first, *second])
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    assert (await active(memory, conv.id))[0] == second[0]


async def test_compaction_uses_light_model_and_summary_budget(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged)
    await maintain(memory, conv.id, completion)
    [call] = completion.calls
    assert call["light"] is True
    assert call["max_tokens"] >= SUMMARY_TOKENS
    assert "tok0000" in call["messages"][0].blocks[0].text
    assert "tok0039" not in call["messages"][0].blocks[0].text


async def test_the_idle_pass_compacts_below_the_threshold_in_the_conversation(open_store):
    """The runtime's idle pass (ContextRequest.idle): what the next compaction would cut is
    compacted now, by a request that continues the conversation's own, so the provider's
    cache covers it. The model sees the whole conversation and summarizes it whole, as
    Claude Code's compaction does; the newer part stays word for word all the same.
    Nothing else of maintain runs (no title for this untitled one)."""
    memory = open_store()
    conv = await memory.create_conversation()
    messages = await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged)
    idle = replace(context(conv.id, 10_000_000), idle=True)  # far below the threshold
    assert await memory.maintain(conv.id, completion, idle)
    [call] = completion.calls
    assert (call["in_conversation"], call["compacting"], call["light"]) == (True, True, False)
    assert len(await active(memory, conv.id)) == len(messages) // 2
    request = call["system"] + "".join(b.text for m in call["messages"] for b in m.blocks)
    assert "tok0000" not in request  # no transcript: the model has the conversation
    [info] = await memory.list_conversations()
    assert info.title is None


async def test_the_idle_pass_compacts_one_long_task(open_store):
    """A task and its many tool calls, with no later message of the user's: cut between
    steps, as any compaction is."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = [text_message("tok9999"), *(m for t in tokens(0, 30) for m in tool_exchange(t))]
    await memory.append(conv.id, messages)
    completion = FakeCompletion(render=tagged)
    assert await memory.maintain(conv.id, completion, replace(context(conv.id), idle=True))
    assert len(await active(memory, conv.id)) < len(messages) * 0.6


async def test_an_idle_answer_without_its_summary_compacts_nothing(open_store):
    """The model was mid-task: an answer of its work is no summary."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=lambda kept, text: "Let me check the tests first.")
    assert not await memory.maintain(conv.id, completion,
                                     replace(context(conv.id), idle=True))
    assert len(await active(memory, conv.id)) == len(messages)


async def test_without_the_idle_pass_compaction_never_continues_the_conversation(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged)
    assert await maintain(memory, conv.id, completion)
    assert [c["in_conversation"] for c in completion.calls] == [False]


@pytest.mark.parametrize("output", [
    "", "   \n", "<summary>  </summary>\n<long_term>\n- likes tea\n</long_term>"])
async def test_an_empty_summary_compacts_nothing(open_store, output: str):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))
    assert not await maintain(memory, conv.id, FakeCompletion(render=lambda kept, text: output))
    view = await memory.assemble(context(conv.id, 10_000_000))
    assert [m.id for m in view.messages] == [m.id for m in messages]
    assert view.system_addendum == ""
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))  # a later pass works


async def test_compaction_of_one_huge_message_is_truncated_to_fit(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    huge = Message("huge", Role.USER, (Text("tok0001 " + "word " * 20_000),), time.time())
    await memory.append(conv.id, [huge, *[text_message(t) for t in tokens(2, 3)]])
    completion = FakeCompletion(render=tagged, input_tokens=2_000)
    assert await maintain(memory, conv.id, completion)
    [call] = completion.calls
    sent = count_tokens(call["system"]) + count_tokens(call["messages"])
    assert sent + call["max_tokens"] <= 2_000
    assert (await memory.history(conv.id))[0] == huge


async def test_summary_is_held_to_its_budget(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    await maintain(memory, conv.id, FakeCompletion(render=lambda k, t: "word " * 10_000))
    view = await memory.inspect(conv.id)
    assert 0 < count_tokens(view.summary) <= SUMMARY_TOKENS
    assert view.long_term == [""]  # an empty profile, no notes


async def test_what_an_exchange_teaches_is_saved_for_every_conversation(open_store):
    memory = open_store()
    first = await memory.create_conversation(title="test")
    second = await memory.create_conversation(title="test")
    fact = Message("fact", Role.USER, (Text("remember: user prefers green tea."),), time.time())
    await memory.append(first.id, [fact, answer()])
    completion = FakeCompletion(render=tagged)
    assert await maintain(memory, first.id, completion)  # after the answer

    [profile] = await memory.notes()
    assert profile.text == "user prefers green tea" and profile.source_conversation_id == first.id
    assert "user prefers green tea" in await addendum(memory, second.id)

    # Said again elsewhere, it is not saved twice; the profile survives a reopen.
    again = Message("fact2", Role.USER, fact.blocks, time.time())
    await memory.append(second.id, [again, answer()])
    assert not await maintain(memory, second.id, completion)
    await memory.aclose()
    reopened = open_store()
    assert (await reopened.inspect(second.id)).long_term == ["user prefers green tea"]


async def test_the_pass_reads_each_exchange_once_and_never_mid_turn(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    completion = FakeCompletion(render=tagged)
    await memory.append(conv.id, [text_message("remember: likes jazz")])
    await maintain(memory, conv.id, completion)  # the user's message: no answer yet
    await memory.append(conv.id, tool_exchange("tok0001")[:1])  # an answer that calls a tool
    await maintain(memory, conv.id, completion)
    assert completion.calls == []
    await memory.append(conv.id, [*tool_exchange("tok0001")[1:], answer()])
    assert await maintain(memory, conv.id, completion)
    assert len(completion.calls) == 1 and "likes jazz" in repr(completion.calls[0]["messages"])
    assert not await maintain(memory, conv.id, completion)  # nothing new since
    assert len(completion.calls) == 1


async def test_the_pass_appends_to_notes_it_is_shown_by_title_only(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.save_note("Big", "A long note", "y " * 20_000)  # past what the pass is shown
    await memory.save_note("Small", "A short note", "fits")
    completion = FakeCompletion(input_tokens=100_000, render=lambda kept, text: (
        '<append title="Big">one more line</append>'
        '<save title="Trip" description="The Oslo trip">Leaves on Friday.</save>'))
    await memory.append(conv.id, [text_message("tok0001"), answer()])
    assert await maintain(memory, conv.id, completion)
    shown = completion.calls[0]["system"]
    assert "fits" in shown and "y y y" not in shown and "- Big: A long note" in shown
    notes = {n.title: n for n in await memory.notes()}
    assert notes["Big"].text.endswith("y\none more line")
    assert notes["Big"].description == "A long note"  # appending keeps it
    assert (notes["Trip"].description, notes["Trip"].text) == ("The Oslo trip", "Leaves on Friday.")


async def test_a_failed_pass_reads_the_exchange_after_the_next_answer(open_store):
    from kaden.api import CoreError

    class Failing(FakeCompletion):
        async def __call__(self, system, messages, *, max_tokens, light=False,
                       compacting=False, in_conversation=False):
            raise CoreError("overloaded")

    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.append(conv.id, [text_message("remember: likes jazz"), answer()])
    assert not await maintain(memory, conv.id, Failing())
    await memory.append(conv.id, [text_message("remember: lives in oslo"), answer()])
    completion = FakeCompletion(render=tagged)
    assert await maintain(memory, conv.id, completion)
    assert (await memory.notes())[0].text == "likes jazz\nlives in oslo"


async def test_long_term_rendering_is_a_fraction_of_the_budget(open_store, db: Path):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.append(conv.id, [text_message("tok0001")])
    for i in range(100):
        await memory.save_note(f"note number {i}", "x" * 100, "the text is never shown")
    budget = 4_000
    rendered = (await memory.assemble(context(conv.id, budget))).system_addendum
    assert "note number 99" in rendered and "note number 0:" not in rendered  # newest first
    assert "the text is never shown" not in rendered
    assert count_tokens(rendered) <= CONFIG.long_term_fraction * budget + 10
    assert len((await memory.inspect(conv.id)).long_term) == 101  # the profile and 100


async def test_untagged_output_becomes_the_summary(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    await maintain(memory, conv.id, FakeCompletion(render=lambda k, t: "  plain summary  "))
    assert (await memory.inspect(conv.id)).summary == "plain summary"


async def test_compaction_never_strands_a_pending_tool_call(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    before = await fill(memory, conv.id, tokens(0, 5))
    call = Message("call", Role.ASSISTANT, (ToolCall("c1", "slow_job", {}),), time.time())
    await memory.append(conv.id, [call])
    after = await fill(memory, conv.id, tokens(5, 40))
    await maintain(memory, conv.id, FakeCompletion(render=tagged))
    # The cut must precede the call and land on a USER message.
    assert await active(memory, conv.id) == [before[-1], call, *after]

    result = Message("res", Role.TOOL, (ToolResult("c1", ToolStatus.OK, "done"),), time.time())
    await memory.append(conv.id, [result])
    await maintain(memory, conv.id, FakeCompletion(render=tagged))
    tail = await active(memory, conv.id)
    assert (call in tail) == (result in tail)
    await assert_archived(memory, conv.id, before)


async def test_assemble_trims_whole_tool_exchanges(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    ask = Message("ask", Role.USER, (Text("read it"),), time.time())
    call = Message("call", Role.ASSISTANT, (ToolCall("c1", "read", {}),), time.time())
    result = Message(
        "res", Role.TOOL, (ToolResult("c1", ToolStatus.OK, "x" * 400),), time.time()
    )
    thanks = Message("thanks", Role.USER, (Text("thanks"),), time.time())
    final = Message("final", Role.ASSISTANT, (Text("done"),), time.time())
    await memory.append(conv.id, [ask, call, result, thanks, final])
    budget = count_tokens([result, thanks, final])
    ctx = await memory.assemble(context(conv.id, budget))
    assert list(ctx.messages) == [thanks, final]


async def test_conflicting_append_is_atomic(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    first = text_message("tok0001")
    await memory.append(conv.id, [first])
    changed = Message(first.id, Role.USER, (Text("tok0009"),), first.created_at)
    with pytest.raises(ValueError):
        await memory.append(conv.id, [text_message("tok0002"), changed])
    assert await memory.history(conv.id) == [first]


async def test_archive_is_append_only(open_store, db: Path):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 2))
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        columns = [row[1] for row in conn.execute("PRAGMA table_info(messages)")]
        assert "format" not in columns  # never read: blocks carry their own tags
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE messages SET blocks = '[]'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM messages")


async def test_unsupported_schema_version_is_refused(open_store, db: Path):
    memory = open_store()
    await memory.create_conversation(title="test")
    await memory.aclose()
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="schema version 99"):
        await open_store().list_conversations()


def _raw_blocks(db: Path) -> list[list[dict]]:
    with sqlite3.connect(db) as conn:
        return [json.loads(r[0]) for r in conn.execute("SELECT blocks FROM messages ORDER BY seq")]


async def test_stored_tags_are_stable_names(open_store, db: Path):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.append(conv.id, [Message("m", Role.ASSISTANT, (
        Text("a"), Reasoning("r"), ToolCall("c", "t", {})), 1.0)])
    assert [b["type"] for b in _raw_blocks(db)[0]] == ["text", "reasoning", "tool_call"]


async def test_history_returns_the_full_transcript(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))
    await maintain(memory, conv.id, FakeCompletion(render=tagged))
    assert len(await active(memory, conv.id)) < len(messages)
    assert await memory.history(conv.id) == messages


async def test_history_before_unknown_message_raises(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 2))
    with pytest.raises(KeyError):
        await memory.history(conv.id, before="nope")


_CRASH_SCRIPT = """
import asyncio, os, sys
from kaden.api import ContextRequest
from kaden.memory.sqlite import SqliteMemory

class Complete:
    continues = False

    def compacted(self):
        pass

    def __init__(self, memory):
        self.memory = memory

    def max_input_tokens(self, *, light=False):
        return 10**9

    async def __call__(self, system, messages, *, max_tokens, light=False,
                       compacting=False, in_conversation=False):
        def arm(conn):
            # Die as the compaction transaction starts to commit, after its writes ran.
            conn.set_trace_callback(lambda sql: sql == "COMMIT" and os._exit(17))
        await self.memory._run(arm)
        return "<summary>never committed</summary>"

async def main(path, conversation_id):
    memory = SqliteMemory(path)
    count = lambda v: len(v) // 4 if isinstance(v, str) else sum(len(repr(m)) // 4 for m in v)
    await memory.maintain(conversation_id, Complete(memory),
                          ContextRequest(conversation_id, 1000, count))

asyncio.run(main(*sys.argv[1:]))
"""


async def test_process_crash_inside_compaction_transaction(open_store, db: Path):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))
    await memory.aclose()

    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", _CRASH_SCRIPT, str(db), conv.id
    )
    assert await proc.wait() == 17

    reopened = open_store()
    view = await reopened.inspect(conv.id)
    assert view.summary == "" and view.long_term == [""]
    assert await active(reopened, conv.id) == messages
    await assert_archived(reopened, conv.id, messages)


async def test_repeated_consolidation(open_store, capsys):
    """Many compaction cycles: what the summary keeps versus what only the archive holds."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    completion = FakeCompletion(keep=6, render=tagged)
    anchor = Message(
        "anchor", Role.USER, (Text("tok9000 remember: deploy target is staging."),), time.time()
    )
    await memory.append(conv.id, [anchor])
    messages = [anchor]
    summary_tokens = []
    for cycle in range(50):
        messages += await fill(memory, conv.id, tokens(cycle * 20, 20))
        if cycle % 10 == 9:  # the user keeps bringing up one topic
            messages += await fill(memory, conv.id, ["tok9001"])
        await maintain(memory, conv.id, completion)
        summary_tokens.append(count_tokens((await memory.inspect(conv.id)).summary))

    view = await memory.inspect(conv.id)
    tail = await active(memory, conv.id)
    in_summary = set(TOKEN_RE.findall(view.summary))
    archive_only = [
        m for m in messages[: len(messages) - len(tail)]
        if not set(TOKEN_RE.findall(repr(m.blocks))) & in_summary
    ]
    assert len(completion.calls) == 50  # compactions only: no answer, so no saving
    assert max(summary_tokens) <= SUMMARY_TOKENS
    assert await memory.history(conv.id) == messages
    await assert_archived(memory, conv.id, archive_only)
    with capsys.disabled():
        print(
            f"\n[repeated consolidation] cycles=50 messages={len(messages)} tail={len(tail)}"
            f" summary_tokens={sorted(in_summary)}"
            f" archive_only={len(archive_only)} max_summary_tokens={max(summary_tokens)}"
        )


async def test_replayed_reasoning_counts_against_the_context_budget(open_store):
    """DeepSeek needs reasoning replayed, so the runtime's estimator must count it."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    thinking = Reasoning("x" * 4000, model="m")
    older = Message("a1", Role.ASSISTANT, (thinking, Text("ok")), 1.0)
    messages = [Message("u1", Role.USER, (Text("first"),), 0.0), older,
                Message("u2", Role.USER, (Text("second"),), 2.0)]
    await memory.append(conv.id, messages)
    assert estimate_tokens([older]) >= 1000

    roomy = await memory.assemble(ContextRequest(conv.id, 2000, estimate_tokens))
    assert thinking in next(m for m in roomy.messages if m.id == "a1").blocks

    tight = await memory.assemble(ContextRequest(conv.id, 500, estimate_tokens))
    assert [m.id for m in tight.messages] == ["u2"]
    assert estimate_tokens(tight.messages) <= 500


# ── Erasure ──────────────────────────────────────────────────────────────


def on_disk(db: Path) -> bytes:
    """Everything SQLite keeps for this store: the database file and its write-ahead log."""
    return b"".join(p.read_bytes() for p in (db, db.with_name(db.name + "-wal")) if p.exists())


async def test_secure_delete_is_on(open_store, db: Path):
    memory = open_store()
    await memory.create_conversation(title="test")
    assert await memory._run(lambda conn: conn.execute("PRAGMA secure_delete").fetchone()[0]) == 1


async def test_deleted_conversation_leaves_nothing_on_disk(open_store, db: Path):
    memory = open_store()
    kept = await memory.create_conversation(title="kept")
    doomed = await memory.create_conversation(title="quokkatitle")
    await fill(memory, kept.id, tokens(0, 3))
    secret = Message("s", Role.USER, (Text("remember: password is zanzibarquux"),), time.time())
    big = Message("b", Role.TOOL, (ToolResult("c", ToolStatus.OK, "wombatblob " * 2000),),
                  time.time())
    await memory.append(doomed.id, [secret, big])
    await fill(memory, doomed.id, tokens(100, 40))
    await memory.append(doomed.id, [answer()])
    await maintain(memory, doomed.id, FakeCompletion(render=lambda kept_, text: tagged(
        [*kept_, "summarysecretword"], text)))
    assert (await memory.notes())[0].text == "password is zanzibarquux"
    for word in (b"zanzibarquux", b"wombatblob", b"summarysecretword", b"quokkatitle"):
        assert word in on_disk(db)

    await memory.delete_conversation(doomed.id)
    for word in (b"wombatblob", b"summarysecretword", b"quokkatitle", doomed.id.encode()):
        assert word not in on_disk(db), word
    [profile] = await memory.notes()  # notes stay until deleted
    assert profile.text == "password is zanzibarquux"
    assert profile.source_conversation_id is None
    assert len(await memory.history(kept.id)) == 3
    with sqlite3.connect(db) as conn, pytest.raises(sqlite3.IntegrityError,
                                                    match="append-only"):
        conn.execute("DELETE FROM messages")  # the archive guard is back in force


async def test_a_deleted_note_leaves_nothing_on_disk(open_store, db: Path):
    memory = open_store()
    await memory.create_conversation(title="test")
    note = await memory.save_note("Locker", "The gym locker", "The code is marmalade.")
    await memory.save_note("Locker", "", "The code is pumpernickel.")
    with sqlite3.connect(db) as conn:  # the edit kept the earlier revision
        texts = [r[0] for r in conn.execute("SELECT text FROM note_revisions WHERE note_id = ?"
                                            " ORDER BY id", (int(note.id),))]
    assert texts == ["The code is marmalade.", "The code is pumpernickel."]
    await memory.delete_note(note.id)
    assert b"marmalade" not in on_disk(db) and b"pumpernickel" not in on_disk(db)


async def test_an_empty_seed_is_retried_rather_than_lost(open_store):
    """Continue from: when the seed summary comes back empty, a compaction must not
    write the first summary, or the source would never reach the conversation."""
    memory = open_store()
    source = await memory.create_conversation(title="source")
    await fill(memory, source.id, tokens(0, 30))
    seeded = await memory.create_conversation(title="seeded", seed_from=source.id)
    await fill(memory, seeded.id, tokens(500, 40))  # enough to compact on its own

    def empty_seed(kept: list[str], text: str) -> str:
        return "" if "tok0029" in text else tagged(kept, text)

    await maintain(memory, seeded.id, FakeCompletion(render=empty_seed))
    assert (await memory.inspect(seeded.id)).summary == ""
    # keep=200: the compaction that follows the seed keeps the source's tokens
    assert await maintain(memory, seeded.id, FakeCompletion(keep=200, render=tagged))
    assert "tok0001" in await addendum(memory, seeded.id)


async def test_only_the_newest_summary_is_kept(open_store, db: Path):
    """Old summaries are derived state that nothing reads; the messages stay."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    await fill(memory, conv.id, tokens(40, 40))
    assert await maintain(memory, conv.id, FakeCompletion(render=tagged))
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT conversation_id, through_seq FROM summaries").fetchall()
        assert len(rows) == 1 and rows[0][0] == conv.id
        assert rows[0][1] > 40  # the second summary's
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 80


async def test_long_tool_output_is_shortened_for_the_summary_not_the_archive(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    log = "BUILDSTART " + "x" * 50_000 + " BUILDEND"
    body = "PAGESTART " + "y" * 50_000
    exchange = [
        Message("call", Role.ASSISTANT, (ToolCall("c1", "Write",
                                                  {"path": "a", "content": body}),), time.time()),
        Message("res", Role.TOOL, (ToolResult("c1", ToolStatus.OK, log),), time.time()),
    ]
    await fill(memory, conv.id, tokens(0, 2))
    await memory.append(conv.id, exchange)
    await fill(memory, conv.id, tokens(2, 40))
    completion = FakeCompletion(render=tagged)
    await maintain(memory, conv.id, completion)
    [summarized] = completion.calls
    sent = summarized["messages"][0].blocks[0].text
    assert "BUILDSTART" in sent and "BUILDEND" in sent and "PAGESTART" in sent
    assert "characters left out" in sent and len(sent) < 20_000
    stored = await memory.history(conv.id)
    assert ToolResult("c1", ToolStatus.OK, log) in [b for m in stored for b in m.blocks]


async def test_the_saving_pass_is_told_what_not_to_keep(open_store):
    """Notes hold what stays true and cannot be found again: not news of recent work, not
    what the files or the history already say, and a stale note is rewritten."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.append(conv.id, [text_message("remember: likes jazz"), answer()])
    completion = FakeCompletion(render=tagged)
    await maintain(memory, conv.id, completion)
    prompt = " ".join(completion.calls[0]["system"].split())
    for rule in ("news", "recent work", "files", "history", "no longer true"):
        assert rule in prompt, rule


async def test_the_title_request_names_the_first_message_and_does_not_obey_it(open_store):
    """A conversation may open with an instruction; the light model is to name it, not
    carry it out."""
    from kaden.api import Text

    memory = open_store()
    conv = await memory.create_conversation()
    await memory.append(conv.id, [text_message(
        "Check the mail every hour and tell me what is new")])
    titler = FakeCompletion(render=lambda _kept, _text: "Hourly mail check")
    assert await maintain(memory, conv.id, titler)
    [call] = titler.calls
    assert "never a request to you" in call["system"]
    [asked] = call["messages"]
    [block] = asked.blocks
    assert isinstance(block, Text)  # the message is quoted
    assert block.text.startswith("<message>\nCheck the mail every hour")
    assert block.text.endswith("\n</message>\n\nWrite the title.")


def test_a_summary_and_a_search_hit_say_which_words_are_kadens():
    """What the summarizing model and recall read names a notice as one: its stored text
    carries no mark."""
    from kaden.api import Author
    from kaden.memory.sqlite.memory import _render_transcript
    from kaden.memory.tools import _line

    said = Message("u", Role.USER, (Text("Watch my inbox"),), 0.0)
    notice = Message("n", Role.USER, (Text("A step in your plan is due."),), 60.0,
                     Author.KADEN)
    assert _render_transcript([said, notice]).splitlines() == [
        "[1970-01-01 00:00 user] Watch my inbox",
        "[1970-01-01 00:01 notice from Kaden, not the user] A step in your plan is due."]
    assert " user " in _line("c", said) and " notice " in _line("c", notice)


async def test_the_pass_leaves_a_note_changed_while_it_ran(open_store):
    """The pass after an answer rewrites a note from the text it was shown. Edited
    meanwhile (by the user, or the agent's save_note), the note keeps that edit: the pass's
    save of it is skipped. Its other changes still apply."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await memory.save_note("Trip", "The Oslo trip", "Leaves Friday.")

    class EditsMeanwhile(FakeCompletion):
        async def __call__(self, system, messages, *, max_tokens, light=False,
                           compacting=False, in_conversation=False):
            await memory.save_note("Trip", "", "Leaves Saturday, by train.")
            return ('<save title="Trip" description="The trip">Leaves Friday.</save>'
                    '<save title="Tea" description="Drinks">Green tea.</save>')

    await memory.append(conv.id, [text_message("tok0001"), answer()])
    assert await maintain(memory, conv.id, EditsMeanwhile())
    notes = {n.title: n for n in await memory.notes()}
    assert notes["Trip"].text == "Leaves Saturday, by train."
    assert notes["Tea"].text == "Green tea."


async def test_the_pass_does_not_overwrite_a_note_written_while_it_ran(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")

    class SavesMeanwhile(FakeCompletion):
        async def __call__(self, system, messages, *, max_tokens, light=False,
                           compacting=False, in_conversation=False):
            await memory.save_note("Trip", "The Oslo trip", "Leaves Saturday.")
            return '<save title="Trip" description="The trip">Leaves Friday.</save>'

    await memory.append(conv.id, [text_message("tok0001"), answer()])
    await maintain(memory, conv.id, SavesMeanwhile())
    assert [n.text for n in await memory.notes() if n.title == "Trip"] == ["Leaves Saturday."]


async def test_a_tool_result_with_an_opaque_attachment_is_stored(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    result = ToolResult("c", ToolStatus.OK, "shot", (OpaqueBlock("hologram", {"v": 1}),))
    message = Message("m", Role.TOOL, (result,), 1.0)
    await memory.append(conv.id, [message])
    [stored] = await memory.history(conv.id)
    assert stored == message
    other = await memory.create_conversation(title="other")
    await memory.append(other.id, [stored])  # what was read goes back as it came
    assert await memory.history(other.id) == [message]


async def test_arguments_with_type_and_data_properties_are_stored(open_store):
    """A tool's arguments may look like an encoded block, e.g. a schema of two properties
    named type and data."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    arguments = {"properties": {"type": {"type": "string"}, "data": {"enum": ["zebra"]}},
                 "other": {"type": ["a"], "data": "b"}}
    message = Message("m", Role.ASSISTANT, (ToolCall("c", "t", arguments),), 1.0)
    await memory.append(conv.id, [message])
    assert await memory.history(conv.id) == [message]
    assert [h.message for h in await memory.search("zebra")] == [message]
    await memory.delete_conversation(conv.id)
    assert await memory.search("zebra") == []


async def test_an_opaque_block_with_a_tag_this_version_knows_is_refused(open_store):
    """OpaqueBlock is for tags this version does not know: under a known tag, its data
    would be stored as a block it cannot read back."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    with pytest.raises(ValueError):
        await memory.append(conv.id, [Message("m", Role.USER, (
            OpaqueBlock("text", {"text": "hi", "lang": "en"}),), 1.0)])
    assert await memory.history(conv.id) == []


async def test_an_empty_source_is_read_once(open_store):
    """Continued from a conversation with nothing in it, there is nothing to seed: what the
    source gets later is not the conversation's."""
    memory = open_store()
    source = await memory.create_conversation(title="source")
    seeded = await memory.create_conversation(title="seeded", seed_from=source.id)
    await fill(memory, seeded.id, ["tok0500"])
    completion = FakeCompletion(keep=200, render=tagged)
    await maintain(memory, seeded.id, completion)
    await fill(memory, source.id, ["tok0777"])
    await fill(memory, seeded.id, tokens(501, 40))  # enough to compact
    await maintain(memory, seeded.id, completion)
    assert "tok0777" not in await addendum(memory, seeded.id)
    assert all("tok0777" not in repr(c["messages"]) for c in completion.calls)


async def test_a_seed_is_what_the_source_had_when_continued(open_store):
    memory = open_store()
    source = await memory.create_conversation(title="source")
    await fill(memory, source.id, ["tok0001"])
    seeded = await memory.create_conversation(title="seeded", seed_from=source.id)
    later = Message("later", Role.USER, (Text("tok0002 later"),), time.time() + 60)
    await memory.append(source.id, [later])
    await fill(memory, seeded.id, ["tok0500"])
    assert await maintain(memory, seeded.id, FakeCompletion(keep=200, render=tagged))
    text = await addendum(memory, seeded.id)
    assert "tok0001" in text and "tok0002" not in text


async def test_a_source_deleted_meanwhile_is_no_seed(open_store, monkeypatch):
    """The source can be deleted while the conversation continued from it is maintained."""
    from kaden.memory.sqlite import memory as module

    memory = open_store()
    source = await memory.create_conversation(title="source")
    await fill(memory, source.id, ["tok0001"])
    seeded = await memory.create_conversation(title="seeded", seed_from=source.id)
    await fill(memory, seeded.id, ["tok0500"])
    read_state = module._read_state
    deleted = []

    def deleted_after_read(conn, conversation_id, with_active=True):
        state = read_state(conn, conversation_id, with_active)
        if conversation_id == seeded.id and not deleted:  # the source goes in between
            deleted.append(source.id)
            conn.execute("INSERT INTO erasing VALUES (?)", (source.id,))
            conn.execute("DELETE FROM messages WHERE conversation_id = ?", (source.id,))
            conn.execute("UPDATE conversations SET seed_from = NULL WHERE seed_from = ?",
                         (source.id,))
            conn.execute("DELETE FROM conversations WHERE id = ?", (source.id,))
        return state

    monkeypatch.setattr(module, "_read_state", deleted_after_read)
    await maintain(memory, seeded.id, FakeCompletion(render=tagged))  # no KeyError
    assert (await memory.inspect(seeded.id)).summary == ""


async def test_recall_everywhere_skips_a_conversation_deleted_meanwhile(open_store):
    from kaden.api import ToolCall as Call
    from kaden.memory.tools import run_memory_tool

    memory = open_store()
    here = await memory.create_conversation(title="here")
    gone = await memory.create_conversation(title="gone")
    await fill(memory, here.id, ["tok0001"])
    listed = await memory.list_conversations()
    await memory.delete_conversation(gone.id)

    current = memory.list_conversations

    async def stale_once(*, include_archived: bool = False):
        memory.list_conversations = current  # type: ignore[method-assign]
        return listed  # as it was before the delete

    memory.list_conversations = stale_once  # type: ignore[method-assign]

    class Ctx:
        conversation_id = here.id
        call_id = "c"

    out = await run_memory_tool(memory, Call("r", "recall", {"query": "tok0001",
                                                              "scope": "all"}), Ctx())
    assert not out.is_error and "tok0001" in out.content


async def test_blocks_are_encoded_off_the_event_loop(open_store, monkeypatch):
    import threading

    from kaden.memory.sqlite import codec

    memory = open_store()
    conv = await memory.create_conversation(title="test")
    threads = []
    encode = codec.encode_blocks

    def recorded(blocks):
        threads.append(threading.current_thread())
        return encode(blocks)

    monkeypatch.setattr(codec, "encode_blocks", recorded)
    await memory.append(conv.id, [text_message("tok0001")])
    assert threads and threading.main_thread() not in threads


def test_a_schema_script_runs_statements_whole():
    """A trigger's body holds statements of its own, whatever its line breaks."""
    from kaden.memory.sqlite.memory import _execute_script

    conn = sqlite3.connect(":memory:", isolation_level=None)
    _execute_script(conn, "CREATE TABLE t (x INTEGER);\nCREATE TRIGGER no_update\n"
                          "BEFORE UPDATE ON t\nBEGIN\n  SELECT RAISE(ABORT, 'no;\nway');\n"
                          "END;\nINSERT INTO t VALUES (1);")
    assert conn.execute("SELECT x FROM t").fetchall() == [(1,)]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE t SET x = 2")


async def test_a_summary_is_asked_for_in_sections_ending_with_the_work_under_way(open_store):
    """As Claude Code's: what the user asked, their words, what is pending, the work just
    before the summary and its next step, so the agent can go on from it mid-task. The
    idle pass asks for the same; the topic list stays after it."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged)
    assert await maintain(memory, conv.id, completion)
    await fill(memory, conv.id, tokens(40, 80))
    assert await memory.maintain(conv.id, completion, replace(context(conv.id), idle=True))
    for call in completion.calls[-2:]:
        system = call["system"]
        for heading in ("What the user asked for", "The user's messages", "Pending tasks",
                        "Current work", "Next step", "Files and code"):
            assert heading in system, heading
        assert "<topics>" in system
        # First: an overlong summary is cut at its end, and these matter most.
        assert system.index("Current work") < system.index("Next step") < system.index(
            "What the user asked for")
    assert "leave this section out" in completion.calls[-1]["system"]  # no invented step


async def test_a_lifes_summary_has_the_sections_of_a_life(open_store):
    """A life is not a project: what they are doing, what happened, who and what is in
    their life, and what they meant to do next."""
    from kaden.api import Duty, DutyKind

    memory = open_store()
    conv = await memory.create_conversation(title="Ahri")
    await memory.save_duty(conv.id, Duty("You are Ahri.", DutyKind.LIFE, 60, 86_400), ())
    await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged)
    assert await maintain(memory, conv.id, completion)
    await fill(memory, conv.id, tokens(40, 80))
    assert await memory.maintain(conv.id, completion, replace(context(conv.id), idle=True))
    for call in completion.calls[-2:]:  # the light model's and the idle pass's
        system = call["system"]
        for heading in ("What they are doing now", "What they meant to do next",
                        "What has happened", "People and things in their life"):
            assert heading in system, heading
        assert "Files and code" not in system
        assert "the agent's own life" in system  # "they" is the agent, not the user


async def test_a_compaction_continues_the_conversation_when_it_can(open_store):
    """Completion.continues: the main model summarizes from the conversation it sees,
    cached, not the maintenance model from a transcript sent afresh."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    completion = FakeCompletion(render=tagged, continues=True)
    assert await maintain(memory, conv.id, completion)
    [call] = [c for c in completion.calls if c["compacting"]]
    assert call["in_conversation"] and not call["light"] and call["messages"] == []


async def test_the_model_goes_through_the_conversation_before_it_summarizes(open_store):
    """As Claude Code's: an analysis first, in its own tags, with room for it; only the
    summary and the topics are kept."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))

    def analysed(kept: list[str], text: str) -> str:
        return ("<analysis>\nThe user asked for X; tok0 matters.\n</analysis>\n"
                + tagged(kept, text))
    completion = FakeCompletion(render=analysed)
    assert await maintain(memory, conv.id, completion)
    [call] = [c for c in completion.calls if c["compacting"]]
    assert "<analysis>" in call["system"]
    summary = (await memory.inspect(conv.id)).summary
    assert "The user asked for X" not in summary and "<analysis>" not in summary
    assert call["max_tokens"] > SUMMARY_TOKENS * 2  # room for the analysis too


async def test_an_analysis_never_becomes_the_summary(open_store):
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    output = "<analysis>thinking it over</analysis>\nSummary: tok1"  # no summary tags
    assert await maintain(memory, conv.id, FakeCompletion(render=lambda kept, text: output))
    summary = (await memory.inspect(conv.id)).summary
    assert "thinking it over" not in summary and "tok1" in summary


@pytest.mark.parametrize("output", [
    "<analysis>thinking it over and then the output ran o",  # cut off in the analysis
    "<analysis>a</analysis>\n<summary>\n## Current work\nhalf of it, then the output ran o",
])
async def test_a_summary_cut_off_by_the_output_limit_compacts_nothing(open_store, output):
    """Kept whole or not at all: a half-written one would lose its topics and its tags."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    messages = await fill(memory, conv.id, tokens(0, 40))
    assert not await maintain(memory, conv.id,
                              FakeCompletion(render=lambda kept, text: output))
    assert len(await active(memory, conv.id)) == len(messages)


async def test_a_summary_that_quotes_the_analysis_tag_keeps_all_of_it(open_store):
    """Kaden working on its own code: "<analysis>" in a file quoted in the summary."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))
    output = ("<analysis>a</analysis>\n<summary>\n- memory.py now asks for <analysis> "
              "before the summary\n</summary>\n<topics>\n- compaction (2026-12-02)\n</topics>")
    assert await maintain(memory, conv.id, FakeCompletion(render=lambda kept, text: output))
    summary = (await memory.inspect(conv.id)).summary
    assert "asks for <analysis> before the summary" in summary
    assert "compaction (2026-12-02)" in summary and "<summary>" not in summary


async def test_when_the_conversation_gives_no_summary_the_maintenance_model_writes_it(
        open_store):
    """The main model went on with its work, or had no room: the same compaction falls
    back to the maintenance model, not retried at main-model prices every step."""
    memory = open_store()
    conv = await memory.create_conversation(title="test")
    await fill(memory, conv.id, tokens(0, 40))

    def answer(kept: list[str], text: str) -> str:
        return "Let me run the tests first." if "Pause here" in text else tagged(kept, text)
    completion = FakeCompletion(render=answer, continues=True)
    assert await maintain(memory, conv.id, completion)
    compacting = [c for c in completion.calls if c["compacting"]]
    assert [c["in_conversation"] for c in compacting] == [True, False]
    assert compacting[1]["light"]


async def test_compacting_on_request_compacts_now_keeping_what_the_user_asked(open_store):
    """/compact: below the threshold too, the user's words on what to keep in the request,
    and nothing else (no title, no saving pass)."""
    memory = open_store()
    conv = await memory.create_conversation(title=None)
    await fill(memory, conv.id, tokens(0, 4))  # far below the threshold
    completion = FakeCompletion(render=tagged)
    asked = replace(context(conv.id), compact=True, focus="the auth bug")
    assert await memory.maintain(conv.id, completion, asked)
    [call] = completion.calls
    assert call["compacting"] and "the auth bug" in call["system"]
    assert len(await active(memory, conv.id)) < 4
