"""Suggested next messages: the maintenance model's guess at what the user will send next,
for a frontend to offer (.agents/notes/implemented/2026-11-29-suggested-next-messages.md)."""

from __future__ import annotations

import pytest

from kaden.api import InferenceRequest, RuntimeStateError, Text
from kaden.runtime.orchestrator import SUGGEST_SYSTEM
from tests.conftest import Harness
from tests.fakes.core import ScriptedCore, Step


class Guesser:
    """The maintenance model, as suggest asks it: answers with `guess`."""

    def __init__(self, guess: str) -> None:
        self.guess = guess
        self.asked: list[str] = []

    def __call__(self, request: InferenceRequest) -> Step:
        if request.system != SUGGEST_SYSTEM:
            return Step(text="")  # other upkeep
        self.asked.append("".join(b.text for m in request.messages for b in m.blocks
                                  if isinstance(b, Text)))
        return Step(text=self.guess)


async def test_it_guesses_the_users_next_message_from_the_end_of_the_conversation(make):
    guesser = Guesser('"Yes, run the tests"\n')
    core = ScriptedCore([Step(text="The fix is in. Shall I run the tests?")],
                        maintenance=guesser)
    h: Harness = await make(core=core)
    await h.start()
    await h.turn("fix the parser")
    assert await h.runtime.suggest() == "Yes, run the tests"  # one line, unquoted
    [asked] = guesser.asked
    assert "fix the parser" in asked and "Shall I run the tests?" in asked
    request = [r for r in h.core.requests if r.system == SUGGEST_SYSTEM][-1]
    assert request.maintenance


async def test_the_users_words_are_seen_past_the_agents_steps(make):
    """A working turn's tool calls and results do not push the user's message out of what
    the guess is made from."""
    from tests.fakes.core import call

    guesser = Guesser("Commit it")
    core = ScriptedCore([Step(calls=[call("look", {}), call("look", {}), call("look", {})]),
                         Step(calls=[call("look", {})]), Step(calls=[call("look", {})]),
                         Step(calls=[call("look", {})]), Step(text="Done. Commit it?")],
                        maintenance=guesser)
    h: Harness = await make(core=core)
    h.tools.instant("look", "fine")
    await h.start()
    await h.turn("fix the parser please")
    assert await h.runtime.suggest() == "Commit it"
    [asked] = guesser.asked
    assert "fix the parser please" in asked and "Done. Commit it?" in asked


async def test_no_guess_worth_offering_is_none(make):
    core = ScriptedCore([Step(text="Done.")], maintenance=Guesser("  "))
    h: Harness = await make(core=core)
    await h.start()
    assert await h.runtime.suggest() == ""  # nothing said yet: not even asked
    await h.turn("hi")
    assert await h.runtime.suggest() == ""


async def test_a_spent_budget_suggests_nothing(make, monkeypatch):
    guesser = Guesser("go on")
    core = ScriptedCore([Step(text="Done.")], maintenance=guesser)
    h: Harness = await make(core=core)
    await h.start()
    await h.turn("hi")
    monkeypatch.setattr(h.runtime._budget, "exhausted", lambda: "the spending limit")
    assert await h.runtime.suggest() == "" and not guesser.asked


async def test_there_is_nothing_to_suggest_before_start(make):
    h: Harness = await make()
    with pytest.raises(RuntimeStateError):
        await h.runtime.suggest()
