"""Toolkit-free state of the desktop app: the transcript as items, permission prompts and
what the agent is doing, built from runtime events. Widgets render it; nothing here imports Qt.

`ConversationModel` is pure state: `apply` takes one event, `load` rebuilds from a
snapshot and a history page. `Controller` connects it to a RuntimeAPI: it subscribes,
applies envelopes in seq order, recovers on a gap, and runs commands as separate tasks so
a slow command never blocks event handling.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from kaden.api import (
    AgentState,
    Attachment,
    Budget,
    CompactionFinished,
    CompactionStarted,
    ConversationDeleted,
    ConversationInfo,
    ConversationUpdated,
    Document,
    DutyScheduled,
    EventEnvelope,
    Failure,
    FailureKind,
    File,
    Image,
    InstanceLockedError,
    MemoriesChanged,
    MemoryNote,
    Message,
    MessageCommitted,
    MessageQueued,
    ModelRetry,
    ModelSelected,
    OperationResult,
    Panel,
    PanelsChanged,
    PermissionPolicy,
    PermissionRule,
    PlanItem,
    PlanModeChanged,
    Prompt,
    PromptClosed,
    PromptOpened,
    Reasoning,
    ReasoningDelta,
    Refusal,
    Role,
    RuntimeAPI,
    RuntimeEvent,
    RuntimeSnapshot,
    RuntimeStateError,
    ServerToolUse,
    Settings,
    SettingsChanged,
    SettingsUpdate,
    ShuttingDown,
    StartOptions,
    StateChanged,
    StopReason,
    StopStalled,
    TextDelta,
    ToolBackgrounded,
    ToolCall,
    ToolCallDelta,
    ToolFinished,
    ToolProgress,
    ToolResult,
    ToolSetting,
    ToolStarted,
    ToolStatus,
    ToolTitles,
    ToolValue,
    UsageSnapshot,
    UsageUpdated,
    WatchesChanged,
    WatchInfo,
)
from kaden.api import Text as TextBlock
from kaden.frontends.common import (
    CARD_TOOLS,
    COMPACTED,
    COMPACTING,
    RESULT_LABELS,
    Card,
    call_parts,
    card_of,
    duration,
    group_title,
    money,
    notice_of,
    past_tense,
    plan_steps,
    provider_step,
    result_text,
    tool_sentence,
)
from kaden.frontends.sessions import SubSessions

HISTORY_PAGE = 100
MAX_ARGS_CHARS = 120
LABEL_CHARS = 60  # a conversation's label in the sidebar

BUSY_STATES = (AgentState.THINKING, AgentState.RUNNING_TOOLS, AgentState.AWAITING_PERMISSION,
               AgentState.FINISHING, AgentState.STOPPING)


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


LIMIT_WARNING = 0.8  # of the spending limit: one notice when it is passed


SHOW_RUNNING_S = 3.0  # a step running longer says for how long, as Claude Code's commands


class Phase(StrEnum):
    PREPARING = "preparing"  # the model is still writing the call
    WAITING = "waiting"  # written, not started: a permission prompt or review, earlier calls
    RUNNING = "running"
    BACKGROUND = "in the background"
    DONE = "done"
    NOT_RUN = "not run"


# ── transcript items (compared by identity: a widget tracks its item) ─────


@dataclass(eq=False)
class UserItem:
    text: str
    message_id: str | None = None
    queued: bool = False
    attachments: tuple[Attachment, ...] = ()  # what the user attached to it


@dataclass(eq=False)
class AssistantItem:
    text: str = ""
    reasoning: str = ""
    thought_s: float | None = None  # how long the model thought, once committed
    thinking_since: float | None = None  # time.monotonic() when its thinking began to stream
    final: bool = False  # committed; False while streaming
    created_at: float | None = None  # when its message was committed
    interrupted: bool = False  # the cycle ended before it was committed
    refused: bool = False
    # Thinking only, while what follows it streams: the stream's line stands in for it, and
    # the committed message is joined to it (ConversationModel._thinking).
    hidden: bool = False

    @property
    def shown(self) -> bool:
        """Whether there is anything of it to draw: a turn can carry thinking with no
        readable text and only call tools."""
        return not self.hidden and bool(
            self.text or self.reasoning or self.refused or self.interrupted)


@dataclass(eq=False)
class ToolItem:
    call_id: str
    name: str
    arguments: str = ""  # JSON text, or raw chunks while streaming
    phase: Phase = Phase.WAITING
    progress: str = ""
    status: ToolStatus | None = None
    content: str = ""
    duration_s: float | None = None
    running_since: float | None = None  # time.time() when it started to run
    created_at: float | None = None  # when its message was committed
    pictures: tuple[Image, ...] = ()  # what the tool returned to be looked at
    # The tools' titles by name (ToolSpec.title): the model's, shared, so titles learned
    # later name the steps already shown.
    titles: Mapping[str, str] = field(default_factory=dict, repr=False)
    icons: Mapping[str, str] = field(default_factory=dict, repr=False)  # ToolSpec.icon, shared

    @property
    def icon(self) -> str | None:
        """Its tool's icon (ToolSpec.icon), if it declares one."""
        return self.icons.get(self.name)

    @property
    def sentence(self) -> str:
        """What the call does, in words: the model's own description of it, else what
        Claude would show for the tool (common.tool_sentence); never its raw input."""
        headline = self._parts()[0]
        if not headline:
            try:
                arguments = json.loads(self.arguments)
            except ValueError:  # still arriving
                arguments = None
            headline = tool_sentence(self.name, arguments if isinstance(arguments, dict)
                                     else None, self.titles.get(self.name))
        return clip(headline, MAX_ARGS_CHARS)

    @property
    def summary(self) -> str:
        """The call's sentence, in the past tense once it succeeded; once it failed, what
        it could not do."""
        sentence = self.sentence
        if self.status is ToolStatus.OK:
            return past_tense(sentence)
        if self.status is ToolStatus.ERROR and past_tense(sentence) != sentence:
            return f"Couldn't {sentence[0].lower()}{sentence[1:]}"  # a verb Kaden knows
        return sentence

    @property
    def detail(self) -> str:
        """What runs: a command as it is, other arguments as "name: value" lines (text
        with its own line breaks); while they stream, the text as it came."""
        return self._parts()[1]

    def _parts(self) -> tuple[str | None, str]:
        try:
            return call_parts(json.loads(self.arguments))
        except ValueError:  # still streaming
            return None, self.arguments

    @property
    def state_label(self) -> str:
        """Its state; while it runs, past a few seconds, for how long ("running · 12s")."""
        if self.status is not None:
            return RESULT_LABELS.get(self.status, self.status.value)
        if self.running and self.running_since is not None:
            elapsed = time.time() - self.running_since
            if elapsed >= SHOW_RUNNING_S:
                return f"{self.phase.value} · {duration(elapsed)}"
        return self.phase.value

    @property
    def running(self) -> bool:
        return self.status is None and self.phase in (Phase.RUNNING, Phase.BACKGROUND)

    @property
    def problem(self) -> str:
        """The state worth pointing out once ended: '' when it went fine."""
        return "" if self.status is ToolStatus.OK else self.state_label

    @property
    def cancellable(self) -> bool:
        return self.running


@dataclass(eq=False)
class DayItem:
    """Where a day begins in a life's view (ConversationModel(days=True))."""

    day: datetime.date
    label: str  # "Today", "Yesterday", the weekday within a week, else the date


def day_label(day: datetime.date, today: datetime.date | None = None) -> str:
    """A day as a divider names it."""
    days = ((today or datetime.date.today()) - day).days
    if days <= 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    if days < 7:
        return day.strftime("%A")
    date = f"{day.day} {day.strftime('%B')}"
    return date if day.year == (today or datetime.date.today()).year else f"{date} {day.year}"


@dataclass(eq=False)
class NoticeItem:
    text: str
    severity: str = "info"  # info | warning | error
    link: str | None = None  # a link after the text: "memory" opens the Memory window


@dataclass(eq=False)
class ShownItem:
    """Pictures Kaden showed the agent in a note of its own (a watch's: the user's screen),
    so the user sees that it was shown them, and what."""

    pictures: tuple[Image, ...]
    created_at: float


@dataclass(eq=False)
class ChecklistItem:
    """The plan as the agent last wrote it (its TodoWrite calls), shown under the newest
    message while the agent works and gone when it stops."""

    steps: tuple[PlanItem, ...]


type Item = (UserItem | AssistantItem | ToolItem | NoticeItem | ShownItem | ChecklistItem
             | DayItem)
type Segment = Item | list[Item]


def _in_steps(item: Item) -> bool:
    return isinstance(item, ToolItem) or (
        isinstance(item, AssistantItem) and not item.text and not item.refused)


def step_segments(items: Sequence[Item], *, gap_s: float | None = None) -> list[Segment]:
    """Items as shown: each run of steps, with the thinking before and between them, as one
    group (a list); every other item on its own. Thinking after a run's last step stays out
    until another step follows it, so a reply's thinking is never folded away. `gap_s`: a
    step that came more than that long after the one before begins a run of its own (a
    life's next wake, which nothing the user sees divides from the last)."""
    segments: list[Segment] = []
    run: list[Item] = []
    last_at: float | None = None

    def flush() -> None:
        last = max((i for i, item in enumerate(run) if isinstance(item, ToolItem)), default=-1)
        if last >= 0:
            segments.append(run[: last + 1])
        segments.extend(run[last + 1:])
        run.clear()

    for item in items:
        if _in_steps(item):
            if isinstance(item, ToolItem) and gap_s is not None and item.created_at is not None:
                steps = [i for i, each in enumerate(run) if isinstance(each, ToolItem)]
                if steps and last_at is not None and item.created_at - last_at > gap_s:
                    # The run so far ends at its last step; the thinking since is this one's.
                    segments.append(run[: steps[-1] + 1])
                    del run[: steps[-1] + 1]
                last_at = item.created_at
            run.append(item)
        else:
            flush()
            segments.append(item)
    flush()
    return segments


def repeats(segment: Sequence[Item]) -> list[list[ToolItem]]:
    """The runs of a group's steps that are one line: the same tool, words and ending,
    one after another (thinking not shown between them), each ended and without pictures."""
    runs: list[list[ToolItem]] = []
    run: list[ToolItem] = []
    for item in segment:
        if isinstance(item, AssistantItem) and not item.shown:
            continue
        if (isinstance(item, ToolItem) and item.status is not None and not item.pictures
                and run and (run[-1].name, run[-1].summary, run[-1].status)
                == (item.name, item.summary, item.status)):
            run.append(item)
            continue
        if len(run) > 1:
            runs.append(run)
        run = ([item] if isinstance(item, ToolItem) and item.status is not None
               and not item.pictures else [])
    if len(run) > 1:
        runs.append(run)
    return runs


def group_heading(steps: Sequence[ToolItem]) -> tuple[str, str, ToolItem | None]:
    """A group's title, its state, and the step still under way (None when all ended)."""
    title, state, active = group_title([  # a failure's words: the state says it failed
        (s.sentence if s.status is ToolStatus.ERROR else s.summary, s.problem,
         s.state_label if s.status is None and s.phase is not Phase.NOT_RUN else None)
        for s in steps])
    return title, state, None if active is None else steps[active]


# ── change notifications for the widget layer ─────────────────────────────


@dataclass(frozen=True)
class Reset:
    """Everything changed: rebuild from model.items and model.prompts."""


@dataclass(frozen=True)
class Inserted:
    index: int
    item: Item


@dataclass(frozen=True)
class Updated:
    item: Item


@dataclass(frozen=True)
class Removed:
    item: Item


@dataclass(frozen=True)
class PromptsChanged:
    pass


@dataclass(frozen=True)
class StatusChanged:
    pass


@dataclass(frozen=True)
class Closed:
    reason: str


@dataclass(frozen=True)
class ConversationListChanged:
    """A conversation was renamed, archived or deleted: re-read the
    list."""


@dataclass(frozen=True)
class MemoryListChanged:
    """Long-term memory entries changed: re-read them."""


type Change = (Reset | Inserted | Updated | Removed | PromptsChanged | StatusChanged | Closed
               | ConversationListChanged | MemoryListChanged)


def _from_its_call(page: Sequence[Message], has_earlier: bool) -> Sequence[Message]:
    """The page without the results it begins with, when a page before it is still to
    come: their calls are there, and they are loaded again with it."""
    if not has_earlier:
        return page
    first = next((i for i, m in enumerate(page) if m.role is not Role.TOOL), len(page))
    return page[first:] if first < len(page) else page


class ConversationModel:
    def __init__(self, on_change: Callable[[Change], None] = lambda change: None, *,
                 days: bool = False) -> None:
        """`days`: divided by day (DayItem), as a life's view is."""
        self.on_change = on_change
        self.days = days
        self._last_day: datetime.date | None = None  # of the newest divider shown
        self._page_day: datetime.date | None = None  # within an earlier page being added
        # The day of the message being rendered, when it is another than the divider's
        # before it: its divider comes with the first item it shows, so none stands over a
        # message that shows nothing (a hidden notice).
        self._due_day: datetime.date | None = None
        self.items: list[Item] = []
        self.prompts: dict[str, Prompt] = {}  # what waits on the person, by id
        self.plan_mode = False  # the agent only looks around until its plan is approved
        self.card: Card | None = None  # the agent's wrap-up card under its answer
        self.last_seq = -1
        self.state = AgentState.NOT_STARTED
        self.conversation: ConversationInfo | None = None
        self.model: str | None = None
        self.usage: UsageSnapshot | None = None
        self.duty_wake_at: float | None = None
        self.permissions: PermissionPolicy | None = None  # what the agent may do
        self.failure: Failure | None = None  # shown as a banner until the next cycle
        # time.monotonic() when the model was last asked for its next step (THINKING):
        # its seconds count from here, before any of its thinking streams.
        self.thinking_since: float | None = None
        self.has_earlier = False
        self.closed = False
        self.titles: dict[str, str] = {}  # the tools' titles by name (ToolSpec.title)
        self.icons: dict[str, str] = {}  # and their icons (ToolSpec.icon)
        self.panels: tuple[Panel, ...] = ()  # the Tools modules' (Tools.panels)
        self.watches: tuple[WatchInfo, ...] = ()  # the conversation's (WatchesChanged)
        # The runtime's quick switches (ToolSetting.quick), with their values: Settings'.
        self.switches: tuple[ToolSetting, ...] = ()
        self._tools: dict[str, ToolItem] = {}
        self._cards: set[str] = set()  # calls shown as the card or the checklist, not as steps
        self._stream: list[AssistantItem | ToolItem] = []  # not yet committed
        self._queued: dict[str, UserItem] = {}
        self._seen: set[str] = set()  # message ids rendered
        self._oldest_id: str | None = None
        self._insert_at: int | None = None  # where the next item goes; None: at the end
        self._plan: ChecklistItem | None = None  # the checklist, the last item while shown
        self._compaction: NoticeItem | None = None  # the line of a running compaction
        self._closed_card: str | None = None  # the card the user put away

    # ── status ────────────────────────────────────────────────────────────

    @property
    def busy(self) -> bool:
        """A cycle runs: Send becomes Stop and messages are queued."""
        return self.state in BUSY_STATES

    @property
    def waiting(self) -> bool:
        """The model is asked for its next step and nothing of it shows yet: before the
        first token, which a thinking model can take long to send."""
        return self.state is AgentState.THINKING and not self._stream

    @property
    def limit_share(self) -> float | None:
        """How much of the spending limit is spent, 0 to 1; None without a limit."""
        if self.usage is None:
            return None
        remaining = self.usage.budget_remaining.get("max_cost_usd")
        if remaining is None:
            return None
        spent = self.usage.usage.cost_usd or 0.0
        return spent / (spent + remaining) if spent + remaining > 0 else 1.0

    @property
    def spending_text(self) -> str:
        if self.usage is None:
            return ""
        spent = self.usage.usage.cost_usd or 0.0
        remaining = self.usage.budget_remaining.get("max_cost_usd")
        if remaining is None:
            return f"{money(spent)} spent"
        return f"{money(spent)} of {money(spent + remaining)} spent"

    # ── recovery ──────────────────────────────────────────────────────────

    def load(self, snapshot: RuntimeSnapshot, history: Sequence[Message], *,
             page: int = HISTORY_PAGE) -> None:
        """Rebuild from a snapshot and the newest history page (RuntimeSnapshot order: the
        caller subscribed first and drops envelopes at or below snapshot.seq)."""
        self.items.clear()
        self._plan = None
        self.titles.clear()
        self.titles.update(snapshot.tool_titles)
        self.icons.clear()
        self.icons.update(snapshot.tool_icons)
        self.panels = tuple(snapshot.panels)
        self.watches = tuple(snapshot.watches)
        self.prompts = {prompt.id: prompt for prompt in snapshot.prompts}
        self.plan_mode = snapshot.plan_mode
        self.card = None
        self._tools.clear()
        self._cards.clear()
        self._stream.clear()
        self._queued.clear()
        self._seen.clear()
        self._last_day = self._due_day = None
        self.last_seq = snapshot.seq
        self.state = snapshot.state
        # Opened while it thinks: counted from now, since when it began is not known.
        self.thinking_since = time.monotonic() if snapshot.state is AgentState.THINKING else None
        self.conversation = snapshot.conversation
        self.model = snapshot.model
        self.usage = snapshot.usage
        self.duty_wake_at = snapshot.duty_wake_at
        self.permissions = snapshot.config.permissions if snapshot.config else None
        self.failure = None
        self.has_earlier = len(history) >= page
        history = _from_its_call(history, self.has_earlier)
        self._oldest_id = history[0].id if history else None
        for message in history:
            self._render(message)
            self._follow(message)
        if not self.busy:
            self._drop_plan()
        for op in snapshot.operations:
            if not self._shows(op.call):
                continue
            item = self._tools.get(op.call.id) or self._add_tool(op.call)
            item.phase = Phase.BACKGROUND if op.backgrounded else Phase.RUNNING
            item.running_since = op.started_at or item.running_since
            item.progress = op.last_progress or item.progress
        for queued in snapshot.queued_messages:
            self._queue(queued)
        self.on_change(Reset())

    @property
    def oldest_id(self) -> str | None:
        return self._oldest_id

    def prepend(self, page: Sequence[Message], *, page_size: int = HISTORY_PAGE) -> None:
        """Add an earlier history page above what is shown."""
        self.has_earlier = len(page) >= page_size
        page = _from_its_call(page, self.has_earlier)
        self._insert_at, self._page_day = 0, None
        due, self._due_day = self._due_day, None  # the shown part's, kept for it
        try:
            for message in page:
                self._render(message)
            following = self._insert_at
        finally:
            self._insert_at, self._due_day = None, due
        if (following < len(self.items) and isinstance(day := self.items[following], DayItem)
                and day.day == self._page_day):  # the page ends on the shown part's first day
            del self.items[following]
            self.on_change(Removed(day))
        if page:
            self._oldest_id = page[0].id
        self.on_change(StatusChanged())

    # ── events ────────────────────────────────────────────────────────────

    def apply(self, event: RuntimeEvent) -> None:
        match event:
            case StateChanged(state=state):
                if state is AgentState.THINKING and self.state is not AgentState.THINKING:
                    self.failure = None
                    self.thinking_since = time.monotonic()
                self.state = state
                if not self.busy:
                    self._drop_plan()
                if state in (AgentState.IDLE, AgentState.STOPPED, AgentState.FAILED):
                    self._end_stream()
            case TextDelta(text=text):
                self._stream_text(text, reasoning=False)
            case ReasoningDelta(text=text):
                self._stream_text(text, reasoning=True)
            case ToolCallDelta(call_id=call_id, name=name, arguments_chunk=chunk):
                item = self._tools.get(call_id)
                if item is None and self._shows(ToolCall(call_id, name or "tool", {})):
                    item = self._add_tool(ToolCall(call_id, name or "tool", {}), streaming=True)
                    item.phase = Phase.PREPARING
                    self._stream.append(item)
                if item is not None:
                    item.arguments += chunk
                    self.on_change(Updated(item))
            case MessageQueued():
                self._queue(event)
            case MessageCommitted(message=message, stop=stop):
                self._commit(message, stop)
            case ToolStarted(call=call) if self._shows(call):
                item = self._tools.get(call.id) or self._add_tool(call)
                item.arguments = json.dumps(call.arguments, ensure_ascii=False)
                item.phase = Phase.RUNNING
                item.running_since = time.time()
                if item in self._stream:
                    self._stream.remove(item)
                self.on_change(Updated(item))
            case ToolProgress(call_id=call_id, text=text):
                if (item := self._tools.get(call_id)) and text:
                    item.progress = text
                    self.on_change(Updated(item))
            case ToolBackgrounded(call_id=call_id):
                if item := self._tools.get(call_id):
                    item.phase = Phase.BACKGROUND
                    self.on_change(Updated(item))
            case ToolFinished(result=result, duration_s=duration):
                self._finish(result, duration)
            case ToolTitles(titles=titles, icons=icons):
                self.learn_titles(titles, icons)
            case PanelsChanged(panels=panels):
                self.panels = tuple(panels)
                self.on_change(StatusChanged())
            case WatchesChanged(watches=watches):
                self.watches = tuple(watches)
                self.on_change(StatusChanged())
            case PromptOpened(prompt=prompt):
                self.prompts[prompt.id] = prompt
                self.on_change(PromptsChanged())
            case PromptClosed(prompt_id=prompt_id):
                if self.prompts.pop(prompt_id, None) is not None:
                    self.on_change(PromptsChanged())
            case PlanModeChanged(on=on):
                self.plan_mode = on
                self.on_change(StatusChanged())
            case ModelRetry():
                self._discard_stream()
            case ModelSelected(model_id=model_id):
                self.model = model_id
            case SettingsChanged(settings=settings):
                self.model = settings.model or self.model
                self.permissions = settings.permissions
                self.switches = quick_switches(settings)
                self.on_change(StatusChanged())
            case CompactionStarted():
                self._compaction = self._add(NoticeItem(COMPACTING))
            case CompactionFinished(compacted=compacted):
                if (line := self._compaction) is not None and line in self.items:
                    if compacted:
                        line.text = COMPACTED
                        self.on_change(Updated(line))
                    else:
                        self._remove(line)
                self._compaction = None
            case StopStalled(call_ids=call_ids):
                self._add(NoticeItem(
                    f"{len(call_ids)} task{'s' if len(call_ids) != 1 else ''} did not confirm "
                    "that they stopped and may still be running.", "warning"))
            case UsageUpdated(snapshot=snapshot):
                before = self.limit_share
                self.usage = snapshot
                after = self.limit_share
                if before is not None and after is not None and before < LIMIT_WARNING <= after:
                    spent = snapshot.usage.cost_usd or 0.0
                    limit = spent + snapshot.budget_remaining["max_cost_usd"]
                    self._add(NoticeItem(f"You have spent {money(spent)} of your {money(limit)} "
                                         "limit. Kaden stops when it is reached; raise it in "
                                         "Settings.", "warning"))
            case ConversationUpdated(info=info):
                if self.conversation is not None and info.id == self.conversation.id:
                    self.conversation = info
                    self.on_change(StatusChanged())
                self.on_change(ConversationListChanged())
            case DutyScheduled(wake_at=wake_at):
                self.duty_wake_at = wake_at
                self.on_change(StatusChanged())
            case ConversationDeleted():
                self.on_change(ConversationListChanged())
            case MemoriesChanged(saved=saved):
                if saved:  # Memory saved on its own after the answer: say so, as Claude does
                    self._add(NoticeItem(f"Memory updated: {', '.join(saved)}", link="memory"))
                self.on_change(MemoryListChanged())
            case Failure():
                self.failure = event
                self._add(NoticeItem(event.message, "error"))
            case ShuttingDown(reason=reason):
                self.close(reason)
        self.on_change(StatusChanged())

    def close(self, reason: str) -> None:
        if not self.closed:
            self.closed = True
            self._add(NoticeItem(f"Kaden is closing: {reason}", "warning"))
            self.on_change(Closed(reason))

    def notify(self, text: str, severity: str = "error") -> None:
        """An inline notice from the app itself, such as a refused command."""
        self._add(NoticeItem(text, severity))

    # ── internals ─────────────────────────────────────────────────────────

    def _add[I: Item](self, item: I) -> I:
        if self._due_day is not None and not isinstance(item, DayItem):
            day, self._due_day = self._due_day, None
            self._add(DayItem(day, day_label(day)))
            if self._insert_at is None:
                self._last_day = day
            else:
                self._page_day = day
        index = self._next
        if self._insert_at is not None:
            self._insert_at += 1
        self.items.insert(index, item)
        self.on_change(Inserted(index, item))
        return item

    @property
    def _next(self) -> int:
        """Where the next item goes: in the page being prepended, else at the end, above
        the checklist, which stays under the newest message."""
        if self._insert_at is not None:
            return self._insert_at
        return len(self.items) - (self._plan is not None)

    def _follow(self, message: Message) -> None:
        """The card and the checklist as `message`, now the conversation's last, leaves
        them: both belong to the turn under way."""
        if message.role is Role.USER:
            if any(isinstance(b, (Image, File, Document)) or (isinstance(b, TextBlock) and b.text)
                   for b in message.blocks):
                self._drop_plan()  # a new turn
                if message.is_request:
                    self._set_card(None)  # answered: results and notices leave it up
            return
        for block in message.blocks:
            if isinstance(block, ToolCall):
                if card := card_of(block):
                    self._set_card(card)
                if block.name == "TodoWrite":
                    self._show_plan(plan_steps(block.arguments))

    def _show_plan(self, steps: tuple[PlanItem, ...]) -> None:
        """The checklist of the work under way, as the agent's newest TodoWrite call
        leaves it."""
        if self._plan is None or not steps:
            self._drop_plan()
            if steps:
                self._plan = self._add(ChecklistItem(steps))
            return
        self._plan.steps = steps
        self.on_change(Updated(self._plan))

    def _drop_plan(self) -> None:
        """The agent stopped, or a new turn begins: the checklist leaves the conversation."""
        if self._plan is not None:
            self._remove(self._plan)
            self._plan = None

    def _remove(self, item: Item) -> None:
        self.items.remove(item)
        self.on_change(Removed(item))

    def _shows(self, call: ToolCall) -> bool:
        """Whether a call is a step. One shown as the card or the checklist is not, and
        what is later said of it by its id alone (its result) is passed over."""
        if call.name in CARD_TOOLS:
            self._cards.add(call.id)
        return call.id not in self._cards

    def learn_titles(self, titles: Mapping[str, str], icons: Mapping[str, str]) -> None:
        """The tools' titles and icons (ToolSpec.title, icon), all of them, for the steps
        shown and to come; steps whose title or icon changed are redrawn."""
        changed = {name for old, new in ((self.titles, titles), (self.icons, icons))
                   for name in {*old, *new} if old.get(name) != new.get(name)}
        if not changed:
            return
        self.titles.clear()  # in place: the steps share them
        self.titles.update(titles)
        self.icons.clear()
        self.icons.update(icons)
        for item in self._tools.values():
            if item.name in changed:
                self.on_change(Updated(item))

    def _add_tool(self, call: ToolCall, *, streaming: bool = False) -> ToolItem:
        arguments = "" if streaming else json.dumps(call.arguments, ensure_ascii=False)
        item = self._tools[call.id] = self._add(
            ToolItem(call.id, call.name, arguments, titles=self.titles, icons=self.icons))
        return item

    def _set_card(self, card: Card | None) -> None:
        if card is not None and card.call_id == self._closed_card:
            card = None  # put away: reloading the history does not bring it back
        if card != self.card:
            self.card = card
            self.on_change(PromptsChanged())

    def close_card(self) -> None:
        """The user put the card away; typing an answer still works."""
        if self.card is not None:
            self._closed_card = self.card.call_id
        self._set_card(None)

    def _queue(self, event: MessageQueued) -> None:
        if notice_of(event) is not None:
            return  # shown once it is committed, as a notice
        self._set_card(None)
        if event.message_id not in self._queued and event.message_id not in self._seen:
            self._queued[event.message_id] = self._add(
                UserItem(event.text, event.message_id, queued=True,
                         attachments=tuple(event.attachments)))

    def _stream_text(self, text: str, *, reasoning: bool) -> None:
        tail = self._stream[-1] if self._stream else None
        if not isinstance(tail, AssistantItem):
            if not self._stream and (before := self._thinking()) is not None:
                before.hidden = True
                self.on_change(Updated(before))
            self._stream.append(self._add(
                AssistantItem(reasoning=text, thinking_since=self._thought_from())
                if reasoning else AssistantItem(text)))
            return
        if reasoning:
            if not tail.reasoning:
                tail.thinking_since = self._thought_from()
            tail.reasoning += text
        else:
            tail.text += text
        self.on_change(Updated(tail))

    def _thought_from(self) -> float:
        """When the thinking now streaming began: when the model was asked, if it was."""
        return self.thinking_since if self.thinking_since is not None else time.monotonic()

    def _thinking(self) -> AssistantItem | None:
        """The committed thinking, without a reply, that the next item would follow: what
        the agent says next belongs with it. Only something not shown as a step (a plan
        update) can lie between the two, so on screen they would be two Thinking lines one
        under the other."""
        for item in reversed(self.items[: self._next]):
            if item in self._stream:
                continue
            if (isinstance(item, AssistantItem) and item.final and item.reasoning
                    and not item.text and not item.refused and not item.interrupted):
                return item
            return None
        return None

    def _show_thinking(self) -> None:
        for item in self.items:
            if isinstance(item, AssistantItem) and item.hidden:
                item.hidden = False
                self.on_change(Updated(item))

    def _discard_stream(self) -> None:
        for item in self._stream:
            if isinstance(item, ToolItem):
                self._tools.pop(item.call_id, None)
            self._remove(item)
        self._stream.clear()
        self._show_thinking()

    def _end_stream(self) -> None:
        """The cycle ended without committing what streamed (Stop or a failure)."""
        self._show_thinking()
        for item in self._stream:
            if isinstance(item, AssistantItem):
                item.interrupted = True
            else:
                item.phase = Phase.NOT_RUN
            self.on_change(Updated(item))
        self._stream.clear()

    def _commit(self, message: Message, stop: StopReason | None) -> None:
        if message.id in self._seen:
            return
        self._follow(message)
        if (queued := self._queued.pop(message.id, None)) is not None:
            self._seen.add(message.id)
            queued.queued = False
            day = datetime.date.fromtimestamp(message.created_at)
            if self.days and day != self._last_day:  # shown before it was sent: its divider
                index = self.items.index(queued)
                divider = DayItem(day, day_label(day))
                self.items.insert(index, divider)
                self.on_change(Inserted(index, divider))
                self._last_day = day
            self.on_change(Updated(queued))
            return
        if message.role is Role.ASSISTANT:
            self._discard_stream()  # replaced by the committed message
        last = self._render(message)
        if stop is StopReason.REFUSAL:
            last = last or self._add(AssistantItem(final=True))
            last.refused = True
            self.on_change(Updated(last))

    def _render(self, message: Message) -> AssistantItem | None:
        """Add a message's items; returns its last assistant text item, if any."""
        self._seen.add(message.id)
        if self.days:
            self._divide(datetime.date.fromtimestamp(message.created_at))
        if message.role is Role.USER:
            text = "".join(b.text for b in message.blocks if isinstance(b, TextBlock))
            attached = tuple(b for b in message.blocks
                             if isinstance(b, (Image, File, Document)))
            if (notice := notice_of(message)) is not None:
                if notice:
                    self._add(NoticeItem(notice, "info"))
                if pictures := tuple(b for b in message.blocks if isinstance(b, Image)):
                    self._add(ShownItem(pictures, message.created_at))
            elif text or attached:
                self._add(UserItem(text, message.id, attachments=attached))
            for block in message.blocks:
                if isinstance(block, OperationResult):
                    self._finish(block, None)
            return None
        last = None
        current = self._thinking()
        joined = current is not None
        for block in message.blocks:
            match block:
                case TextBlock(text=text):
                    current = current or self._add(
                        AssistantItem(final=True, created_at=message.created_at))
                    current.text += text
                    current.created_at = message.created_at  # the reply's, when joined
                    last = current
                    self.on_change(Updated(current))
                case Reasoning(text=text, seconds=seconds):
                    current = current or self._add(
                        AssistantItem(final=True, created_at=message.created_at))
                    if seconds:
                        current.thought_s = (current.thought_s or 0.0) + seconds
                    if joined and text:
                        current.reasoning += "\n\n"
                        joined = False
                    current.reasoning += text
                    self.on_change(Updated(current))
                case ToolCall() as call:
                    if self._shows(call) and call.id not in self._tools:
                        self._add_tool(call)
                    if (step := self._tools.get(call.id)) is not None:
                        step.created_at = message.created_at
                    current = None
                case ToolResult() as result:
                    self._finish(result, None)
                    current = None
                case ServerToolUse() as use:  # the provider ran it: a finished step
                    call, result = provider_step(use)
                    if call.id not in self._tools:
                        self._add_tool(call)
                    self._tools[call.id].created_at = message.created_at
                    self._finish(result, None)
                    current = None
        return last

    def _divide(self, day: datetime.date) -> None:
        """A divider is due before a message on another day than the one before it: the
        shown part's newest, or within an earlier page being added above it. _add puts it
        in with the message's first item."""
        before = self._page_day if self._insert_at is not None else self._last_day
        self._due_day = day if day != before else None

    def _finish(self, result: ToolResult | OperationResult, duration: float | None) -> None:
        if result.call_id in self._cards:
            return
        item = self._tools.get(result.call_id)
        if item is None:
            item = self._add_tool(ToolCall(result.call_id, "tool", {}))
        if result.status is ToolStatus.BACKGROUNDED:  # placeholder: still running
            if item.status is None:
                item.phase = Phase.BACKGROUND
        else:
            item.phase = Phase.DONE
            item.status = result.status
            item.content = result_text(result)
            item.pictures = tuple(a for a in getattr(result, "attachments", ())
                                  if isinstance(a, Image))
            item.duration_s = duration if duration is not None else item.duration_s
        if item in self._stream:
            self._stream.remove(item)
        self.on_change(Updated(item))


# ── conversations ─────────────────────────────────────────────────────────


def conversation_label(info: ConversationInfo, *, full: bool = False) -> str:
    """Its title, else the start of its first message (all of it with `full`), else
    "New chat"."""
    if info.title:
        return info.title
    if info.preview and info.preview.strip():
        return info.preview.strip() if full else clip(info.preview, LABEL_CHARS)
    return "New chat"


def conversation_preview(info: ConversationInfo) -> str:
    """The sidebar's second line: the start of the first message, unless it is the label."""
    if not info.title or not info.preview or not info.preview.strip():
        return ""
    return clip(info.preview, LABEL_CHARS)


def relative_age(timestamp: float, now: float | None = None) -> str:
    """How long ago, as a person would say it: "just now", "5 minutes ago", "3 hours ago",
    then the date (relative_date)."""
    seconds = (time.time() if now is None else now) - timestamp
    if seconds < 60:
        return "just now"
    for unit, size in (("minute", 60), ("hour", 3600)):
        count = int(seconds // size)
        if seconds < size * (60 if unit == "minute" else 24):
            return f"{count} {unit}{'' if count == 1 else 's'} ago"
    return relative_date(timestamp, now)


def relative_date(timestamp: float, now: float | None = None) -> str:
    """The time today, "Yesterday", the weekday within a week, else the date."""
    when = time.localtime(timestamp)
    today = time.localtime(time.time() if now is None else now)
    days = (datetime.date(*today[:3]) - datetime.date(*when[:3])).days
    if days <= 0:
        return time.strftime("%H:%M", when)
    if days == 1:
        return "Yesterday"
    if days < 7:
        return time.strftime("%a", when)
    date = f"{when.tm_mday} {time.strftime('%b', when)}"
    return date if when.tm_year == today.tm_year else f"{date} {when.tm_year}"


def memory_source(note: MemoryNote) -> str:
    when = time.strftime("%d %b %Y", time.localtime(note.updated_at))
    if note.source_conversation_id is None:
        return f"Last written by you on {when}"
    return f"Last written in a conversation on {when}"


def newest_first(conversations: Sequence[ConversationInfo]) -> list[ConversationInfo]:
    return sorted(conversations, key=lambda c: c.updated_at, reverse=True)


def quick_switches(settings: Settings) -> tuple[ToolSetting, ...]:
    return tuple(t for t in settings.tool_settings if t.quick)


def needs_welcome(settings: Settings) -> bool:
    """First run: Kaden could not start and no AI provider has a key yet. Never for a
    Core from config.toml or one that needs no key."""
    cores = settings.modules["core"]
    current = next((m for m in cores.installed if m.id == cores.chosen), None)
    return (settings.startup_error is not None and current is not None
            and current.key_name is not None and not any(m.has_key for m in cores.installed))


# ── settings form ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SettingsForm:
    """What the settings window's fields hold, as plain values."""

    modules: Mapping[str, str | None]  # the chosen id per kind
    api_key: str
    model: str | None
    maintenance_model: str | None  # None = same as the main model
    spending_limit: str  # dollars as typed; empty = no limit
    permissions: PermissionPolicy
    instructions: str
    permission_rules: tuple[PermissionRule, ...] = ()  # the saved answers kept
    tool_settings: Mapping[str, ToolValue] = field(default_factory=dict)  # name -> value


def form_from(settings: Settings) -> SettingsForm:
    limit = settings.budget.max_cost_usd
    modules = {kind: choice.chosen for kind, choice in settings.modules.items()}
    return SettingsForm(modules, "", settings.model, settings.maintenance_model,
                        "" if limit is None else f"{limit:g}", settings.permissions,
                        settings.system_prompt, tuple(settings.permission_rules),
                        {t.name: t.value for t in settings.tool_settings if t.value is not None})


def settings_update(current: Settings, form: SettingsForm) -> SettingsUpdate:
    """Only the fields that changed. ValueError with a message for the user when a value
    is invalid. A provider switch leaves the models alone: the new provider picks its own."""
    changes: dict[str, Any] = {}
    modules = {kind: module_id for kind, module_id in form.modules.items()
               if module_id is not None and module_id != current.modules[kind].chosen}
    if modules:
        changes["modules"] = modules
    switching = "core" in modules
    if key := form.api_key.strip():
        changes["api_key"] = key
    if not switching:
        if form.model is not None and form.model != current.model:
            changes["model"] = form.model
        if form.maintenance_model != current.maintenance_model:
            changes["maintenance_model"] = form.maintenance_model or ""
    text = form.spending_limit.strip().lstrip("$")
    try:
        limit = float(text) if text else None
    except ValueError:
        limit = -1.0
    if limit is not None and limit < 0:
        raise ValueError("The spending limit must be an amount in dollars, like 10 or 2.50.")
    if limit != current.budget.max_cost_usd:
        changes["budget"] = replace(current.budget, max_cost_usd=limit)
    if form.permissions != current.permissions:
        changes["permissions"] = form.permissions
    if form.instructions != current.system_prompt:  # empty: no instructions of the user's
        changes["system_prompt"] = form.instructions
    if form.permission_rules != tuple(current.permission_rules):
        changes["permission_rules"] = list(form.permission_rules)
    if tools := tool_changes(current, form.tool_settings):
        changes["tool_settings"] = tools
    return SettingsUpdate(**changes)


def tool_changes(current: Settings, values: Mapping[str, ToolValue]) -> dict[str, ToolValue]:
    """The tool settings whose value is not the one saved."""
    return {t.name: values[t.name] for t in current.tool_settings
            if t.name in values and values[t.name] != t.value}


def limit_update(current: Settings, text: str) -> Budget:
    """The budget for a spending limit typed on the welcome page."""
    form = replace(form_from(current), spending_limit=text)
    return settings_update(current, form).budget or current.budget


# ── controller ────────────────────────────────────────────────────────────

BUSY_MESSAGE = "Finish or stop the current task first."
NO_DELETE_MESSAGE = "Deleting conversations is not available with this memory setup."
BUDGET_MESSAGE = "The spending limit is reached. Raise it in Settings to continue."
REFUSAL_MESSAGES = {Refusal.BUSY: BUSY_MESSAGE, Refusal.BUDGET: BUDGET_MESSAGE}


def user_message(error: Exception) -> str:
    """A refused command as the user should read it."""
    text = str(error.args[0] if isinstance(error, KeyError) and error.args else error)
    text = text or type(error).__name__
    if isinstance(error, InstanceLockedError):
        return f"{text}."
    if isinstance(error, RuntimeStateError):
        return REFUSAL_MESSAGES.get(error.reason, text)
    return text


COMPACT = "/compact"  # typed alone, or with what to keep: compacts the conversation now


class Controller:
    """Runs the event pump for one ConversationModel and issues runtime commands."""

    def __init__(self, runtime: RuntimeAPI, model: ConversationModel) -> None:
        self.runtime = runtime
        self.model = model
        self._stream = runtime.events()  # subscribed now, before any snapshot
        self._inbox: asyncio.Queue[EventEnvelope | Callable[[], Awaitable[None]] | None] = (
            asyncio.Queue())
        self._tasks: set[asyncio.Task[Any]] = set()
        self._loaded = asyncio.Event()  # run's first read of the conversation is done
        self._switching = asyncio.Lock()  # conversation switches, one after another
        self._wanted: StartOptions | None = None  # the newest switch asked for
        self.folder_picked = False  # the open chat is in a folder the user chose for it
        # A new chat here works nowhere until the user picks it a folder (the window's own
        # conversations; not a sub-session's or Continuous's).
        self.folder_required = False
        self.ask_for_folder: Callable[[], None] | None = None  # the host offers folders
        self.can_delete = True  # False once Memory said it cannot delete conversations
        self.sessions: SubSessions | None = None  # deleted with their conversation
        # Called with each event after the model took it (voice mode reads replies aloud).
        self.listeners: list[Callable[[RuntimeEvent], None]] = []

    async def run(self) -> None:
        """Until the event stream ends or ShuttingDown arrives."""
        pump = asyncio.create_task(self._pump())
        try:
            try:
                await self.recover()
            finally:
                self._loaded.set()
            while (item := await self._inbox.get()) is not None:
                if callable(item):
                    try:
                        await item()
                    except Exception as e:  # noqa: BLE001 - shown; the view keeps following
                        self.model.notify(user_message(e))
                    continue
                if item.seq <= self.model.last_seq:
                    continue
                if item.seq != self.model.last_seq + 1:
                    await self.recover()  # lagged: deltas are lost, history is authoritative
                    if item.seq <= self.model.last_seq:
                        continue
                self.model.last_seq = item.seq
                self.model.apply(item.event)
                for listener in self.listeners:
                    listener(item.event)
                if self.model.closed:
                    break
        finally:
            pump.cancel()
            self.model.close("the event stream ended")

    async def loaded(self) -> None:
        """Once `run` has read the conversation it shows (or failed to)."""
        await self._loaded.wait()

    @property
    def is_loaded(self) -> bool:
        return self._loaded.is_set()

    def caught_up(self, seq: int) -> bool:
        """For tests: every event up to `seq` has been applied."""
        return self.model.last_seq >= seq and self._inbox.empty()

    async def _pump(self) -> None:
        try:
            async for envelope in self._stream:
                await self._inbox.put(envelope)
        finally:
            await self._inbox.put(None)

    async def recover(self) -> None:
        snapshot = self.runtime.snapshot()
        history = (await self.runtime.history(snapshot.conversation.id, limit=HISTORY_PAGE)
                   if snapshot.conversation else ())
        self.model.switches = quick_switches(await self.runtime.settings())
        self.model.load(snapshot, history)

    def set_switch(self, name: str, on: bool) -> None:
        """A quick switch (ToolSetting.quick): saved, and applied at once."""
        self.command(self.runtime.update_settings(SettingsUpdate(tool_settings={name: on})))

    def load_earlier(self, done: Callable[[], None] | None = None) -> None:
        """The page before the oldest message shown, of the conversation shown now: none
        if another is shown by the time it is read. `done` follows, whatever came of it."""
        asked = self.model.conversation.id if self.model.conversation else None
        oldest = self.model.oldest_id

        async def load() -> None:
            try:
                conversation = self.model.conversation
                if (conversation is None or conversation.id != asked or oldest is None
                        or self.model.oldest_id != oldest):
                    return
                page = await self.runtime.history(conversation.id, before=oldest,
                                                  limit=HISTORY_PAGE)
                if self.model.conversation is conversation:
                    self.model.prepend(page)
            finally:
                if done is not None:
                    done()

        self._inbox.put_nowait(load)  # in order with events, so nothing is rendered twice

    def command(self, awaitable: Awaitable[Any],
                done: Callable[[Any], None] | None = None,
                failed: Callable[[Exception], None] | None = None) -> asyncio.Task[None]:
        """Run a runtime command as its own task; a refusal becomes an inline notice."""

        async def run() -> None:
            try:
                result = await awaitable
            except Exception as e:  # noqa: BLE001 - any refusal is shown, never fatal
                if failed is not None:
                    failed(e)
                else:
                    self.model.notify(user_message(e))
                return
            if done is not None:
                done(result)

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ── commands ──────────────────────────────────────────────────────────

    @property
    def needs_folder(self) -> bool:
        """The open chat is new and the user has not given it a folder: nothing is sent to
        it until they do."""
        model = self.model
        return (self.folder_required and not self.folder_picked
                and model.conversation is not None and model.conversation.folder is not None
                and not model.items and not model.has_earlier)

    def send(self, text: str, files: Sequence[str] = (), *, spoken: bool = False,
             refused: Callable[[], None] | None = None) -> None:
        """The user's message with the files they attached to it; `spoken` in a voice
        conversation. `refused` is called when it is not sent: the chat needs a folder
        (ask_for_folder is called), or the runtime refused it (its reason is noticed)."""
        if not (text.strip() or files):
            return
        command, *focus = text.split(None, 1) or [""]
        if command == COMPACT and not files:  # Claude Code's /compact, with what to keep
            def not_compacted(error: Exception) -> None:
                self.model.notify(user_message(error))
                if refused is not None:
                    refused()
            self.command(self.runtime.compact(focus[0].strip() if focus else ""),
                         failed=not_compacted)
            return
        if self.needs_folder:
            if self.ask_for_folder is not None:
                self.ask_for_folder()
            if refused is not None:
                refused()
            return

        def failed(error: Exception) -> None:
            self.model.notify(user_message(error))
            if refused is not None:
                refused()
        self.command(self.runtime.send(text.strip(), files=list(files), spoken=spoken),
                     failed=failed)

    def notify(self, text: str) -> None:
        """A notice for the agent, written into the conversation as Kaden."""
        self.command(self.runtime.notify(text))

    def stop(self) -> None:
        self.command(self.runtime.stop())

    def cancel(self, call_id: str) -> None:
        self.command(self.runtime.cancel_operation(call_id))

    def respond(self, prompt_id: str, reply: Any) -> None:
        """Answer something that waits on the person (RuntimeAPI.respond)."""
        self.command(self.runtime.respond(prompt_id, reply))

    def set_plan_mode(self, on: bool) -> None:
        self.command(self.runtime.set_plan_mode(on))

    def select_model(self, model_id: str) -> None:
        self.command(self.runtime.select_model(model_id))

    def open_conversation(self, conversation_id: str | None, *,
                          seed_from: str | None = None) -> asyncio.Task[None]:
        """Resume a conversation, or start a new one (None), continuing where `seed_from`
        left off when set."""
        return self._switch(StartOptions(conversation_id, seed_from=seed_from))

    def new_in_folder(self, folder: str) -> asyncio.Task[None]:
        """Start a new chat in `folder`."""
        return self._switch(StartOptions(folder=folder))

    def _switch(self, options: StartOptions) -> asyncio.Task[None]:
        """One after another, and only the newest asked for: a switch that another has
        taken the place of before its turn came is not made."""
        self._wanted = options

        async def start() -> None:
            async with self._switching:
                if self._wanted is not options:
                    return
                await self.runtime.start(options)
                self.folder_picked = options != StartOptions()
                await self._shown()

        return self.command(start())

    async def _shown(self) -> None:
        """Load the conversation now open, in order with events, and return once it is in
        the model: what runs after a switch (the sidebar) then sees the new one."""
        if self.model.closed:  # nothing reads the inbox any more
            return
        loaded: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        async def recover() -> None:
            try:
                await self.recover()
            finally:
                if not loaded.done():
                    loaded.set_result(None)

        await self._inbox.put(recover)
        await loaded

    async def conversations(self, *, include_archived: bool = False) -> list[ConversationInfo]:
        return newest_first(await self.runtime.list_conversations(
            include_archived=include_archived))

    def rename(self, conversation_id: str, title: str) -> asyncio.Task[None]:
        """An empty title lets Kaden name the conversation again."""
        return self.command(self.runtime.rename_conversation(conversation_id, title.strip()))

    def archive(self, conversation_id: str, archived: bool) -> asyncio.Task[None]:
        return self.command(self.runtime.archive_conversation(conversation_id, archived))

    def is_open(self, conversation_id: str) -> bool:
        return self.model.conversation is not None and conversation_id == self.model.conversation.id

    def delete(self, conversation_id: str) -> asyncio.Task[None]:
        """Erase for good; the caller has asked the user to confirm. The open conversation
        is first replaced by a new chat."""

        def failed(error: Exception) -> None:
            if isinstance(error, NotImplementedError):
                self.can_delete = False
                self.model.notify(NO_DELETE_MESSAGE)
            else:
                self.model.notify(user_message(error))

        async def erase() -> None:
            if self.is_open(conversation_id):
                await self.runtime.start(StartOptions())
                self.folder_picked = False
                await self._shown()
            await self.runtime.delete_conversation(conversation_id)
            if self.sessions is not None:
                await self.sessions.delete_of(conversation_id)

        return self.command(erase(), failed=failed)

    async def notes(self) -> list[MemoryNote] | None:
        """Long-term memory notes, the profile first; None when the Memory module cannot
        show them, so their controls are hidden."""
        try:
            return list(await self.runtime.notes())
        except NotImplementedError:
            return None

    def save_note(self, title: str, description: str, text: str,
                  note_id: str | None = None,
                  failed: Callable[[Exception], None] | None = None,
                  done: Callable[[Any], None] | None = None) -> asyncio.Task[None]:
        return self.command(self.runtime.save_note(title, description, text, note_id=note_id),
                            done=done, failed=failed)

    def delete_note(self, note_id: str) -> asyncio.Task[None]:
        return self.command(self.runtime.delete_note(note_id))

    def can_switch(self) -> str | None:
        """Why the conversation cannot change right now, or None."""
        snapshot = self.runtime.snapshot()
        if snapshot.operations or snapshot.state in BUSY_STATES:
            return BUSY_MESSAGE
        return None

    @property
    def failure_is_budget(self) -> bool:
        return self.model.failure is not None and self.model.failure.kind is FailureKind.BUDGET
