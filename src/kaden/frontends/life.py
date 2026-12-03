"""Continuous: one Kaden that lives its own life, hosted by the app as sub-sessions are.
A headless Kaden process in its own data folder (<data dir>/life), on one conversation
whose duty is a life (DutyKind.LIFE). Its memory, conversations, usage and settings are
its own, so it never sees the user's conversations and they never see its life. The app
starts it with itself; it goes on after a restart on the same conversation. No UI code
here.

What it writes in a turn the user did not start is a message to the user
(`take_messages`); its replies to the user are not.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import jiter

from kaden.api import (
    PERMISSION_CEILING_ENV,
    AgentState,
    Duty,
    DutyKind,
    EventEnvelope,
    MessageCommitted,
    Prompt,
    PromptOpened,
    Refusal,
    Role,
    RuntimeSnapshot,
    RuntimeStateError,
    SettingsUpdate,
    StartOptions,
    StateChanged,
    Text,
    ToolCallDelta,
    ToolFinished,
    ToolStarted,
    ToolTitles,
)
from kaden.frontends import child
from kaden.frontends.remote import RemoteRuntime
from kaden.runtime.config import TOOL_FACTS

FOLDER = "life"
RECORD = "life.json"
HOME = "home"  # its own work folder, in its data folder
# A life's conversation never ends, and each wake after the prompt cache has expired sends
# all of it again: what is sent is kept to this many tokens (about half a day of it stays
# word for word).
COMPACT_WINDOW = 150_000
# Idle compaction from this size: Claude Code's default, 200K, is over its window.
IDLE_COMPACTION = 100_000
NAME = "Kaden"  # until the user names it
OWN = "You run continuously on the user's computer."
UNSAID = "Who you are is yours to decide."  # when the user says no more
# Its base prompt, in place of the work chats' (an assistant's) and the user's
# instructions for them: who it is comes from its life (Life.who).
PROMPT = ("You have this computer's tools: its shell, files, the web. Your folder is your "
          "own, and the user can see what is in it. Self-contained "
          "side work (a search across many pages, reading something long, independent "
          "parts at once) you can hand to a helper with Agent, on a cheaper model for "
          "searching and reading, and keep only its reply in mind; it is paid from your "
          "daily amount too, so not for what a few steps of your own would do. You can "
          "make tools for yourself: scripts in your folder, skills (a SKILL.md in a folder "
          "of .claude/skills), and watches of your own with Monitor, a command you write "
          "that wakes you only when it prints something, so what counts as news is "
          "yours to decide.\n"
          + TOOL_FACTS)
# Its shortest wait between turns, and the furthest ahead a time it chooses to wake at may
# be (a due time in its plan). Nothing else of Kaden's wakes it.
PACE_S = (60.0, 86_400.0)
DAILY_USD = 1.0  # what its own time may cost a day, unless the user says otherwise
# Its settings that the app keeps when it writes the rest from the chats'.
OWN_SETTINGS = ("tool_settings", "always_allow", "never_allow")


class Life:
    """Starts, keeps and listens to the process its life runs in. `listeners` are called on
    every change (its state, a message for the user)."""

    def __init__(self, data_dir: Path, *, daily_usd: float | None = DAILY_USD,
                 pace_s: tuple[float, float] = PACE_S,
                 command: Sequence[str] = (sys.executable, "-m", "kaden"),
                 config_file: Path | None = None, shows: Sequence[str] = ()) -> None:
        """`shows`: what the app shows of its tool calls (FrontendInfo.shows), which its
        process is told, so it is offered the tools shown there."""
        self.folder = data_dir / FOLDER
        self.parent_dir = data_dir
        self.config_file = config_file  # the parent's, given to its process
        self.shows = tuple(shows)
        self.daily_usd, self.pace_s, self.command = daily_usd, pace_s, command
        self.listeners: list[Callable[[], None]] = []
        self.replies: list[str] = []  # what it said answering the user, this session
        self.said: list[str] = []  # its words to the user, answering or not, this session
        self._messages: list[str] = []  # what it said by itself, not yet taken
        self._questions: list[Prompt] = []  # what it waits on the user for, not yet taken
        # Its calls of tools the app shows (display, arguments), not yet taken.
        self._shown: list[tuple[str, Mapping[str, Any]]] = []
        self._displays: dict[str, str] = {}  # its tools the app shows, by name (ToolTitles)
        # Calls being written: their name, and for a board call its JSON so far (None for
        # any other: a long Write's is not kept).
        self._streams: dict[str, tuple[str | None, str | None]] = {}
        self._asked = False  # the turn under way was started by the user
        self._live: RemoteRuntime | None = None
        self._starting: asyncio.Task[None] | None = None
        self._closing: set[asyncio.Task[int]] = set()  # processes that ended by themselves
        self._own_model: str | None = None  # the user's cheaper model, for its own time
        self._started_model: str | None = None  # `model` as its process started
        record = self._read()
        self.name: str = record.get("name", NAME)
        self.about: str = record.get("about", "")  # who it is, in the user's words
        self.conversation_id: str | None = record.get("conversation_id")
        # What its own time may cost a day, as the user set it (None: no limit).
        self.daily_usd: float | None = record.get("daily_usd", self.daily_usd)
        # The model all it does runs on, as the user chose it (None: as the chats').
        self.model: str | None = record.get("model")

    @property
    def runtime(self) -> RemoteRuntime:
        assert self._live is not None, "start() first"
        return self._live

    @property
    def who(self) -> str:
        """Its instruction: its name, that it runs continuously on the user's computer,
        and who the user says it is (else that it is its own to decide)."""
        return f"You are {self.name}. {OWN} {self.about or UNSAID}"

    @property
    def running(self) -> bool:
        return self._live is not None

    @property
    def model_waits(self) -> bool:
        """It runs and its model was changed since its process started: the change
        applies when it restarts."""
        return self.running and self.model != self._started_model

    @property
    def has_lived(self) -> bool:
        """It was started before: the app starts it with itself from then on."""
        return self.conversation_id is not None

    @property
    def snapshot(self) -> RuntimeSnapshot | None:
        live = self._live
        return live.snapshot() if live is not None and live.attached else None

    @property
    def home(self) -> Path:
        """Its own folder, its work folder: what it keeps there, the user can see."""
        return self.folder / HOME

    def take_shown(self) -> list[tuple[str, Mapping[str, Any]]]:
        """Its calls of tools the app shows (ToolSpec.shown_in), each with the display it
        is shown in (an expression on the mascot, the board), since this was last
        called."""
        shown, self._shown = self._shown, []
        return shown

    def _display_of(self, tool: str) -> str | None:
        """Where the app shows a tool of its: as last said, or as its snapshot has it
        when it attached."""
        snapshot = self.snapshot
        attached = snapshot.shown_tools if snapshot else {}
        return self._displays.get(tool) or attached.get(tool)

    def take_questions(self) -> list[Prompt]:
        """What it began to wait on the user for (a permission, a question) since this was
        last called."""
        questions, self._questions = self._questions, []
        return questions

    def take_messages(self) -> list[str]:
        """What it said to the user by itself since this was last called."""
        messages, self._messages = self._messages, []
        return messages

    async def start(self) -> None:
        """Start its process: a new life the first time, else the same one again. Called
        while it starts, it waits for that start; once it runs, it does nothing."""
        if self._starting is None or (self._starting.done() and self._live is None):
            self._starting = asyncio.create_task(self._start())
        starting = self._starting
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            if not starting.cancelled():  # this caller was cancelled, not the start
                raise
            raise RuntimeStateError(f"{self.name} was closed while it started",
                                    Refusal.UNAVAILABLE) from None

    async def _start(self) -> None:
        await asyncio.to_thread(self._prepare)
        # Without the ceiling the app's runtime sets for what it starts: that is for a
        # Kaden an agent starts, whose saved answers an agent could have written. The life
        # is the user's, and so are its answers; its permission level follows theirs.
        env = {k: v for k, v in os.environ.items() if k != PERMISSION_CEILING_ENV}
        live = self._live = await child.spawn(
            self.command, self.folder, cwd=self.home,
            conversation_id=self.conversation_id, env=env, on_event=self._event,
            flags=("--subagents",  # its own, unattended (kaden.frontends.headless)
                   *((f"--shows={','.join(self.shows)}",) if self.shows else ())))
        try:
            if self.conversation_id is None:
                self.conversation_id = (await live.start(StartOptions())).id
                await asyncio.to_thread(self._write)
            # Its life as the app has it now (pace, model, who it is): a new one starts it.
            await live.set_duty(self._life())
            await live.attach()
        except BaseException:  # failed or closed: its process goes, and it does not run
            if self._live is live:
                self._live = None
            live.detach()
            await asyncio.shield(live.channel.close(child.STOP_GRACE_S))
            raise
        self._changed()

    async def set_identity(self, name: str, about: str) -> None:
        """Its name and who it is, in the user's words: kept, and its life's instruction
        from then on (at once, if it lives)."""
        self.name, self.about = name.strip() or NAME, about.strip()
        await asyncio.to_thread(self._write)
        if self._live is not None:
            await self._live.set_duty(self._life())

    async def set_daily_usd(self, usd: float | None) -> None:
        """What its own time may cost a day (None: no limit): kept, and at once if it
        lives."""
        self.daily_usd = usd
        await asyncio.to_thread(self._write)
        if self._live is not None:
            budget = (await self._live.settings()).budget
            await self._live.update_settings(SettingsUpdate(
                budget=replace(budget, max_cost_usd_per_day=usd)))

    async def set_model(self, model: str | None) -> None:
        """The model all it does runs on (None: as the chats'): kept, from its next start."""
        self.model = model
        await asyncio.to_thread(self._write)

    async def restart(self) -> None:
        """Its process closed and started again, on the same life: what was saved in its
        folder (its tool settings) applies."""
        await self.aclose()
        await self.start()

    async def aclose(self) -> None:
        if (starting := self._starting) is not None and not starting.done():
            starting.cancel()  # it closes its own process
            await asyncio.gather(starting, return_exceptions=True)
        live, self._live = self._live, None
        if live is not None:
            live.detach()
            await live.channel.close(child.STOP_GRACE_S)
        if self._closing:
            await asyncio.wait(self._closing)

    def _life(self) -> Duty:
        return Duty(self.who, DutyKind.LIFE, self.pace_s[0], self.pace_s[1],
                    model=self._own_model)

    def _event(self, envelope: EventEnvelope | None) -> None:
        if envelope is None:  # its process ended by itself
            self._ended()
        if envelope is not None and isinstance(envelope.event, PromptOpened):
            self._questions.append(envelope.event.prompt)
        if envelope is not None and isinstance(envelope.event, ToolTitles):
            self._displays = dict(envelope.event.shown)
        if envelope is not None and isinstance(envelope.event, ToolCallDelta):
            self._streamed(envelope.event)
        if envelope is not None and isinstance(envelope.event, ToolFinished):
            self._withdraw(envelope.event.result.call_id)  # refused before it ran
        if envelope is not None and isinstance(envelope.event, StateChanged) and (
                envelope.event.state in (AgentState.IDLE, AgentState.STOPPED,
                                         AgentState.FAILED)):
            for call_id in list(self._streams):  # stopped while written
                self._withdraw(call_id)
        if envelope is not None and isinstance(envelope.event, ToolStarted):
            self._streams.pop(envelope.event.call.id, None)
            if (display := self._display_of(envelope.event.call.name)) is not None:
                self._shown.append((display, envelope.event.call.arguments))
        if envelope is not None and isinstance(envelope.event, MessageCommitted):
            message = envelope.event.message
            text = "".join(b.text for b in message.blocks if isinstance(b, Text)).strip()
            if message.role is Role.USER and text:  # who started this turn
                self._asked = message.from_user
            elif message.role is Role.ASSISTANT and text:
                (self.replies if self._asked else self._messages).append(text)
                self.said.append(text)
        self._changed()

    def _streamed(self, delta: ToolCallDelta) -> None:
        """A board call as it is written: its text so far, from the JSON so far, in place
        of the one before (the board follows the writing, not each piece of it)."""
        name, written = self._streams.get(delta.call_id, (None, ""))
        name = name or delta.name
        if name is not None and self._display_of(name) != "board":
            self._streams[delta.call_id] = (name, None)  # not followed: not kept
            return
        written = (written or "") + delta.arguments_chunk
        self._streams[delta.call_id] = (name, written)
        if name is None:
            return
        try:
            so_far = jiter.from_json(written.encode(), partial_mode="trailing-strings")
        except ValueError:  # not JSON (yet): nothing to show
            return
        if not isinstance(so_far, dict) or not isinstance(text := so_far.get("text"), str):
            return
        shown: tuple[str, Mapping[str, Any]] = ("board", {"text": text, "streaming": True})
        if self._shown and self._shown[-1][1].get("streaming"):
            self._shown[-1] = shown
        else:
            self._shown.append(shown)

    def _withdraw(self, call_id: str) -> None:
        """A call that will not run: a board call's writing goes, the board shows what it
        showed before."""
        name, written = self._streams.pop(call_id, (None, None))
        if written is not None and name is not None and self._display_of(name) == "board":
            self._shown.append(("board", {"withdrawn": True}))

    def _ended(self) -> None:
        live, self._live = self._live, None
        self._displays = {}  # a process of its to come says its own
        self._streams = {}
        if live is None:
            return
        live.detach()
        task = asyncio.create_task(live.channel.close(child.STOP_GRACE_S))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    def _changed(self) -> None:
        for listener in list(self.listeners):
            listener()

    # ── Its data folder ───────────────────────────────────────────────────

    def _prepare(self) -> None:
        """Its data folder: the app's configuration, its daily amount, its own home."""
        self.home.mkdir(parents=True, exist_ok=True)
        settings = child.settings_of(self.parent_dir, self.folder, self.config_file)
        # What the user said in its own view is its own (saved in its folder), not the
        # chats': its tool settings, and what it may always or never do.
        mine = child.read_settings(self.folder / "settings.toml")
        for key in OWN_SETTINGS:
            settings.pop(key, None)
            if key in mine:
                settings[key] = mine[key]
        self._started_model = self.model
        if self.model is not None:  # a model of its own, for all it does, upkeep too
            settings["model"] = settings["maintenance_model"] = self.model
            self._own_model = self.model
        else:  # as the chats', its own time on the model chosen for upkeep: the cheaper
            self._own_model = settings.get("maintenance_model") or None
        settings["budget"] = ({} if self.daily_usd is None
                              else {"max_cost_usd_per_day": self.daily_usd})
        settings["work_folder"] = str(self.home)
        settings["base_prompt"] = PROMPT  # in place of the chats' guidance
        # The user's instructions, here or in config.toml, are for their chats: none here.
        settings["system_prompt"] = ""
        settings["compact_window"] = COMPACT_WINDOW
        settings["idle_compaction"] = IDLE_COMPACTION
        child.write_settings(self.folder / "settings.toml", settings)

    def _read(self) -> dict[str, Any]:
        path = self.folder / RECORD
        return json.loads(path.read_text()) if path.exists() else {}

    def _write(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / RECORD).write_text(json.dumps(
            {"conversation_id": self.conversation_id, "name": self.name,
             "about": self.about, "daily_usd": self.daily_usd, "model": self.model}))
