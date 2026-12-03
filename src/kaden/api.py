"""Kaden v1 module API contracts (Draft 3).

Four module classes: Core, Memory, Tools, Frontend. The Runtime owns
orchestration and is the only component that talks to modules; modules never
call each other. Everything async; cancellation is plain asyncio cancellation.

Message conventions:
- ASSISTANT messages hold Text, Reasoning, ToolCall and ServerToolUse blocks.
- TOOL messages hold only ToolResult blocks. The runtime appends exactly one per turn,
  directly after the assistant message, with one result per call (placeholders and
  refusals included). A ToolResult may carry the pictures and PDFs its tool returned
  (attachments: Image and Document).
- USER messages hold Text and OperationResult blocks (OperationResult carries the
  late outcome of a backgrounded call; Cores render it as text for providers), and what
  the user attached: Image, Document and File blocks, after the Text.
- A USER message says who wrote it (Message.author): the user, Kaden itself, for
  the model (an activation, a life's wake-up, a due step, a sub-session's report,
  background outcomes), or the instance's launcher (a parent's task, RuntimeAPI.send's
  for_user), which is a request but not the user's words. Its stored text is what was written and nothing else; in a
  request the runtime starts a message of Kaden's with "[Runtime notice] ", so the
  model can tell them apart. Frontends show Kaden's as a notice, never as something
  the user said, and nothing for a hidden one (Message.hidden).
- Message ids are unique within a conversation. Core assigns the id of the assistant
  message it returns in Completed; the runtime assigns all others.

Runtime guarantees to modules:
- Durability order: an assistant message is appended before any of its tool calls
  starts; each ToolResult is appended before its ToolFinished event; a user message
  is appended before its MessageCommitted event. If append fails, the runtime emits
  Failure(INTERNAL) and starts nothing further until an append succeeds: the agent is
  FAILED, failed messages wait in memory and are re-appended (idempotently) before any
  later append, and activate() retries. When an assistant message failed, a TOOL
  message with ERROR "Not run" results for its calls waits behind it, so the replayed
  transcript stays well formed. Duplicate call or message ids get no special handling;
  a collision surfaces as an append failure.
- Mutating Memory calls (append, maintain) are serialized per conversation. maintain
  runs before every inference (the first of a cycle included, after the user message
  is appended), after a turn's results are appended and before the next assemble, and
  once after a cycle's last answer is appended, before the agent goes idle (the state is
  FINISHING meanwhile); never
  concurrently with inference or appends. Stop cancels it; the runtime re-checks the
  budget after it returns. Inference, maintain and built-in Memory calls get Stop's
  grace period like operations; one that does not stop in time is reported as
  Failure(INTERNAL) and Stop proceeds without it.
- Resume repair: before the first inference of a resumed conversation the runtime
  reads the full transcript via Memory.history and appends ToolResult(INTERRUPTED)
  for every ToolCall without a ToolResult, and OperationResult(INTERRUPTED) for every
  BACKGROUNDED call without an OperationResult: the ToolResults as one TOOL message at
  the tail, then the OperationResults as one USER message.
- Tool calls are validated (known name, arguments match the schema) before they
  start; violations are answered with ToolResult(ERROR) and the tool is not run. A
  known name is one offered in this turn's request: the runtime's built-ins, then Memory's
  tools, then the Core's (which its provider runs), then each Tools module's in configured
  order (several may run at once), each listed once per request, and once more as a
  conversation opens (for the tools' titles, ToolTitles). A name already offered
  (a reserved one included) is dropped from the later module's offer and logged; each
  call goes to the module that offered its name. If a list_tools fails,
  Failure(INTERNAL) is emitted and the turn (or that listing) offers the others only.
- Every module call is wrapped: an exception becomes a Failure event (an ERROR
  ToolResult for a tool), never a crash. An unexpected exception from Core.stream is
  treated as a permanent CoreError. A failed maintain is Failure(MODEL) for CoreError
  and Failure(INTERNAL) otherwise; BudgetExhausted is reported by the budget re-check,
  not as a maintain failure.
- One inference cycle runs at a time per runtime. Triggers (user message, wake-up)
  only set flags that the cycle loop consumes.
- Turn boundary: reached once the current turn's foreground ToolResults are appended.
  At a boundary the runtime appends, in order: foreground ToolResults; results of
  background operations that terminated (OperationResult, in one USER message);
  queued user messages (one USER message each, in send order). A turn without tool
  calls ends the cycle, unless queued user messages are delivered at that boundary: they
  authorize the next turn and the cycle continues. A message queued after a cycle's last
  boundary starts the next cycle when that one ends, however it ended, unless Stop ended
  it, an append failed or a budget is exhausted. The wake set (every operation
  outstanding then) is computed at that boundary: when all of them have terminated (in
  a life, the first of them), the runtime starts the next cycle by itself, so the agent can
  report on work it started. A life also wakes it at the times it chose (see Duty).
- Budgets: a tool start checks every dimension and counts the call in one atomic step.
  Inference checks every dimension before it starts (nothing is reserved, since its cost
  is unknown) and is cancelled as soon as in-flight usage exhausts one.
"""

from __future__ import annotations

import abc
import os
import re
import shlex
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, fields
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

type JSON = dict[str, Any]
type ConversationId = str
type CallId = str  # also the operation id of a backgrounded call
type TokenCounter = Callable[[str | Sequence[Message]], int]  # fast local estimate

PERMISSION_CEILING_ENV = "KADEN_PERMISSION_CEILING"
# The data folders of the Kaden instances a Kaden was started under (Continuous, a
# sub-session), joined by os.pathsep: protected as its own (review.protected). A runtime
# exports them with its own added, for what it launches, as it does the ceiling.
PROTECTED_FOLDERS_ENV = "KADEN_PROTECTED_FOLDERS"
# OS keychain service under which API keys are stored, one entry per key name
# (ModuleInfo.key_name). Cores read their key from the environment first, then from here.
KEYCHAIN_SERVICE = "kaden"


def read_key(name: str) -> str | None:
    """A key from the environment variable `name`, else from the OS keychain's entry
    `name` under KEYCHAIN_SERVICE; None when neither has it or there is no keychain.
    Blocks (the keychain): call it off the event loop, or at construction."""
    if value := os.environ.get(name):
        return value
    import keyring
    import keyring.errors

    try:
        return keyring.get_password(KEYCHAIN_SERVICE, name)
    except keyring.errors.KeyringError:
        return None


@dataclass(frozen=True, slots=True)
class InstancePaths:
    """Passed to every module factory: factory(options: dict, paths: InstancePaths)."""

    data_dir: Path
    # The configuration file the instance was started with (`--config`, else the one in
    # data_dir, which may not exist): what a frontend gives the instances it starts.
    config_file: Path | None = None


# ── Shared types ──────────────────────────────────────────────────────────


class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ToolStatus(StrEnum):
    """Tools produce only OK or ERROR; the rest are assigned by the runtime."""

    OK = "ok"
    ERROR = "error"
    BACKGROUNDED = "backgrounded"  # placeholder: the call is still running
    CANCELLED = "cancelled"  # stopped, termination confirmed (or never started: Stop)
    ABANDONED = "abandoned"  # cancel or timeout not confirmed in time; may still have effects
    TIMED_OUT = "timed_out"  # stalled or over its hard timeout
    INTERRUPTED = "interrupted"  # process died while the call was in flight
    REFUSED = "refused"  # never started: permission denied or budget exhausted


@dataclass(frozen=True, slots=True)
class Text:
    text: str


@dataclass(frozen=True, slots=True)
class Reasoning:
    text: str
    state: JSON | None = None  # opaque provider data (signatures); Core round-trips it
    # Producing model; Cores drop state from other models. None (blocks persisted before
    # this field) counts as another model, so such reasoning is never replayed.
    model: str | None = None
    # How long the model thought in this message, measured by the runtime on its first
    # Reasoning block; a Core leaves it None.
    seconds: float | None = None


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: CallId
    name: str
    arguments: JSON
    raw_arguments: str | None = None  # set when the model's arguments did not parse


@dataclass(frozen=True, slots=True)
class ToolResult:
    call_id: CallId
    status: ToolStatus
    content: str
    # Pictures and PDFs the tool returned with it (ToolOutput.attachments). A Core sends
    # them inside the result where the provider takes that, else after it or as text.
    attachments: Sequence[Image | Document] = ()


@dataclass(frozen=True, slots=True)
class OperationResult:
    """Final outcome of a call whose ToolResult was a BACKGROUNDED placeholder."""

    call_id: CallId
    status: ToolStatus
    content: str


@dataclass(frozen=True, slots=True)
class ServerToolUse:
    """A tool the provider ran itself during the turn (Core.list_tools), call and outcome in
    one block of the assistant message; no ToolResult follows. `summary` says in a line
    what it did ("Searched the web for …") and `content` what it found, readable: both
    are shown, searched and given as text to other providers. `state` is opaque provider
    data its Core replays to that provider."""

    id: str
    name: str
    input: JSON
    summary: str
    content: str = ""
    is_error: bool = False
    state: JSON | None = None


@dataclass(frozen=True, slots=True)
class Image:
    """A picture the user attached to their message (RuntimeAPI.send). Cores send it as the
    provider's image content; one whose provider or model cannot see images sends
    attachment_text in its place."""

    media_type: str  # image/png, image/jpeg, image/gif or image/webp
    data: str  # the file's bytes, base64
    name: str = ""  # its file name
    # Absolute, where the user attached it from; Cores tell the model, as for any other
    # file, so the agent can copy or open it. Empty for a picture a tool returned.
    path: str = ""


@dataclass(frozen=True, slots=True)
class File:
    """A file the user attached to their message. `text` is its content when it reads as
    text and is small enough to include; None when it is binary or too large, so the agent
    only learns where it is. Cores send attachment_text."""

    path: str  # absolute
    text: str | None = None


@dataclass(frozen=True, slots=True)
class Document:
    """A PDF the user attached to their message. A Core whose provider reads PDFs sends the
    file itself, so the model sees every page as it looks; any other sends
    attachment_text, its extracted text."""

    path: str  # absolute
    data: str  # the file's bytes, base64
    text: str  # the text of its pages; empty for a scan
    pages: int


type Attachment = Image | File | Document


def attached_at(block: Image | Document) -> str:
    """The line that tells the model a picture or a PDF the user attached, and where it is:
    sent with it, as a file's path is sent with the file."""
    if isinstance(block, Image):
        return f"[Image attached: {block.path or block.name or block.media_type}]"
    return (f"[File attached: {block.path} (PDF, {block.pages} "
            f"page{'s' if block.pages != 1 else ''})]")


def attachment_text(block: Attachment) -> str:
    """An attachment as text: a file for the model, either for a summary or a search hit,
    an image or a PDF for a model that cannot take it."""
    if isinstance(block, Image):
        return attached_at(block)
    if isinstance(block, Document):
        head = attached_at(block)
        return f"{head}\n{block.text}" if block.text else (
            f"{head}\n[No text could be read from it: it may be a scan.]")
    if block.text is None:
        return (f"[File attached: {block.path}. Its content is not included (it is binary "
                "or too large); open it with your tools if you need it.]")
    return f"[File attached: {block.path}]\n{block.text}"


@dataclass(frozen=True, slots=True)
class OpaqueBlock:
    """A persisted block whose type this version doesn't know (for example a removed
    plugin's). Memory returns it for unresolvable tags and re-encodes it unchanged;
    Cores skip it."""

    type: str
    data: JSON


type Block = (Text | Reasoning | ToolCall | ToolResult | OperationResult | ServerToolUse
              | Image | File | Document | OpaqueBlock)

# Stable on-disk tags. Memory persists blocks as {"type": tag, "data": {...}} with these
# tags, never Python import paths, so renaming a class doesn't break an archive.
BLOCK_TYPES: Mapping[str, type] = {
    "text": Text,
    "reasoning": Reasoning,
    "tool_call": ToolCall,
    "tool_result": ToolResult,
    "operation_result": OperationResult,
    "server_tool_use": ServerToolUse,
    "image": Image,
    "file": File,
    "document": Document,
}


class Author(StrEnum):
    """Who wrote a USER message."""

    USER = "user"
    KADEN = "kaden"  # the runtime, or a frontend through RuntimeAPI.notify
    # The agent or program that launched this instance (a parent's task, its SendMessage),
    # through RuntimeAPI.send's for_user: a request, but not the user's words.
    LAUNCHER = "launcher"


@dataclass(frozen=True, slots=True)
class Message:
    id: str
    role: Role
    blocks: tuple[Block, ...]
    created_at: float  # unix seconds
    author: Author = Author.USER  # of a USER message; see from_user
    hidden: bool = False  # one of Kaden's for the model alone (how to behave, why it woke)
    spoken: bool = False  # its reply is read aloud to the user (RuntimeAPI.send)

    @property
    def from_user(self) -> bool:
        """Whether the user wrote this message: the one test that tells their words from
        everything else in a conversation."""
        return self.role is Role.USER and self.author is Author.USER

    @property
    def is_request(self) -> bool:
        """Whether this message was sent to the agent to act on: the user's, or its
        launcher's. Kaden's own notices are not."""
        return self.role is Role.USER and self.author in (Author.USER, Author.LAUNCHER)


@dataclass(frozen=True, slots=True)
class Usage:
    """input_tokens includes cached_tokens."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float | None = None  # None when the provider doesn't report it
    # What the provider charges beyond the token prices (its own tools' uses, the premium
    # for writing its prompt cache), added to the cost whether or not cost_usd is reported.
    extra_cost_usd: float = 0.0


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: JSON  # JSON Schema object
    read_only: bool = False  # consecutive read-only calls run concurrently; others are barriers
    stall_timeout: float | None = None  # seconds without progress() before the run is
    #                                     treated as hung; None = no stall detection
    timeout: float | None = None  # hard wall-clock limit; None = runtime default
    #                               (suggested 1 h); math.inf = no limit
    foreground: bool = False  # True: a call is not backgrounded by the initial wait. It
    #   runs until it ends, unless its `run_in_background` argument is true, which
    #   backgrounds it at once (Claude Code's Bash and Agent). Unless `timeout` is math.inf
    #   it ends at foreground_timeout(arguments) at the latest, the cancel grace after; the
    #   tool may end it itself then, with what it has.
    deferrable: bool = False  # True (a tool server's): offered by name only, and loaded
    #   with ToolSearch, once such tools together would take much of the request
    deferred: bool = False  # True: always offered by name only, and loaded with ToolSearch
    #   (or by being called), however few tools there are: a rarely used built-in, as
    #   Claude Code defers its own
    watch: bool = False  # True: a call waits for something outside and finishes with what
    #   happened. The runtime answers it at once with a watch id and keeps it: it runs the
    #   call again each time it finishes, delivers each outcome as a notice that wakes the
    #   conversation, starts it again after a restart, and ends it on TaskStop with the
    #   id. Usually read-only; one that runs what the agent wrote (Monitor) is not.
    #   (Spec 16: standing watches.)
    answers_prompt: bool = False  # True: a call with a `prompt` argument (Claude Code's
    #   WebFetch) gets, in place of a successful output, the model's answer to the prompt
    #   from that output, from the maintenance model.
    ends_turn: bool = False  # True: a call of it is the agent's last word (LangChain's
    #   return_direct): once it succeeds, with every other call of its message, the turn
    #   ends and no request follows. A message to the user, wrap_up.
    title: str | None = None  # a short name for people ("Add numbers"), which frontends
    #   show for a call that has no sentence of its own (DESCRIPTION_ARG): a tool
    #   server's own title for its tool. Never sent to the model.
    icon: str | None = None  # one of TOOL_ICONS, which frontends may draw beside its calls
    #   (Continuous's timeline); None, or one a frontend does not know: a plain mark.
    shown_in: str | None = None  # one of DISPLAYS: a frontend shows its calls there, and
    #   it is offered only to a frontend that has that display (FrontendInfo.shows).
    #   "expression": a call names an expression of the agent (its `expression`
    #   argument) for a drawn agent, such as a desktop mascot. Frontends learn which
    #   tools these are from RuntimeSnapshot.shown_tools.
    life_only: bool = False  # True: offered only on a conversation with a life
    #   Never sent to the model.


# What a tool may declare as its icon (ToolSpec.icon): what kind of thing a call of it does.
TOOL_ICONS = ("message", "video", "write", "read", "web", "memory", "command", "screen")


FOREGROUND_TIMEOUT_S = 120.0  # a foreground call's limit unless its `timeout` says
FOREGROUND_MAX_TIMEOUT_S = 600.0


def foreground_timeout(arguments: Mapping[str, Any]) -> float:
    """Seconds a ToolSpec.foreground call may run: its `timeout` in milliseconds, held to
    FOREGROUND_MAX_TIMEOUT_S; FOREGROUND_TIMEOUT_S when it gives none that is valid."""
    ms = arguments.get("timeout")
    if isinstance(ms, bool) or not isinstance(ms, int | float) or ms <= 0:
        return FOREGROUND_TIMEOUT_S
    return min(ms / 1000, FOREGROUND_MAX_TIMEOUT_S)


# ── Core ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    name: str
    context_window: int | None  # None = unknown; the runtime then requires configuration
    max_output_tokens: int | None = None
    # Needed to enforce max_cost_usd when the provider doesn't report cost.
    input_usd_per_mtok: float | None = None
    output_usd_per_mtok: float | None = None
    cached_input_usd_per_mtok: float | None = None
    # How long the provider keeps a turn's request cached after it was sent, so a request
    # that repeats it is read at the cached price; None = no prompt cache.
    cache_ttl_s: float | None = None
    # False: the Core sends a picture as a line of text (attachment_text), so the model
    # cannot look at one.
    sees_images: bool = True


@dataclass(frozen=True, slots=True)
class InferenceRequest:
    model: str
    system: str
    messages: Sequence[Message]
    tools: Sequence[ToolSpec]
    max_output_tokens: int | None = None
    # Set on the runtime's own one-shot requests (Memory maintenance through Completion,
    # permission reviews), never on a turn.
    maintenance: bool = False


class StopReason(StrEnum):
    END_TURN = "end_turn"
    TOOL_USE = "tool_use"
    MAX_TOKENS = "max_tokens"  # a truncated tool call is answered with ERROR
    # Model declined; treated like END_TURN, shown distinctly. The runtime runs a turn's
    # tool calls whatever its stop reason, so a refusal that carries calls still gets
    # their results.
    REFUSAL = "refusal"


@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ReasoningDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ToolCallDelta:
    """Optional: Cores that can't stream tool arguments simply never emit it."""

    call_id: CallId
    name: str | None  # known from the first delta on
    arguments_chunk: str  # raw fragment of the JSON arguments; not parseable alone


@dataclass(frozen=True, slots=True)
class UsageReport:
    """Cumulative usage for this request, emitted whenever the provider reports it."""

    usage: Usage


@dataclass(frozen=True, slots=True)
class Completed:
    """Always the last event. `message` is the full assistant turn, tool calls included."""

    message: Message
    usage: Usage
    stop: StopReason


type CoreEvent = TextDelta | ReasoningDelta | ToolCallDelta | UsageReport | Completed


class CoreError(Exception):
    """Failure from Core. Permanent (never retried) unless it is a TransientCoreError."""


class TransientCoreError(CoreError):
    """Rate limit, timeout, 5xx. The runtime retries with backoff; Core must not."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class ContextOverflowError(CoreError):
    """The request exceeded the model's context window. The runtime re-assembles with
    90% of the assembled-context budget (not of the window) and retries once before
    failing; that retry emits ModelRetry (delay 0) and does not count as a transient
    retry. Providers have no dedicated error for this, so Cores recognise it from known
    codes and message fragments on 400/413 responses; an unrecognised wording stays a
    permanent CoreError."""


class Core(abc.ABC):
    """Model component. Tool calling is mandatory."""

    @abc.abstractmethod
    async def list_models(self) -> Sequence[ModelInfo]: ...

    @abc.abstractmethod
    def stream(self, request: InferenceRequest) -> AsyncIterator[CoreEvent]:
        """Implement as an async generator (it must support aclose()). Cancel by
        cancelling the consuming task.

        Emit UsageReport as soon as the provider reports usage. Reports may lag far
        behind the stream (many providers report output only at the end), so if the
        request is cancelled or fails before Completed, the runtime charges, per
        dimension, the larger of the last report and its own estimate (input plus
        streamed output). A failure before the first stream event is not charged; a
        cancellation (Stop, duration budget) always is, since the provider may have
        started processing. The runtime iterates with contextlib.aclosing. An empty
        ToolCallDelta chunk is allowed, to announce a call before its arguments."""

    async def list_tools(self) -> Sequence[ToolSpec]:
        """Optional: tools the provider runs during a request itself (its web search, for
        example). The runtime offers them after its own and Memory's and before the Tools
        modules', sends them in the request (the Core turns each into the provider's own
        tool by name), and never runs, gates or counts them: they touch nothing on this
        computer. Each use comes back in Completed as a ServerToolUse block; what the
        provider charges for it, in Usage.extra_cost_usd."""
        return ()

    async def count_tokens(self, request: InferenceRequest) -> int | None:
        """Optional exact count. The runtime only uses it to calibrate its own sync
        estimator; return None if the provider has no counting endpoint."""
        return None

    async def aclose(self) -> None:
        pass


# ── Memory ────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ConversationInfo:
    """Conversation metadata. Not part of the append-only transcript archive."""

    id: ConversationId
    title: str | None  # None = not set yet; Memory writes one during maintain
    created_at: float
    updated_at: float
    archived: bool = False  # hidden from list_conversations() and recall(scope="all")
    seed_from: ConversationId | None = None  # "Continue from" source; None once deleted
    preview: str | None = None  # start of the first message the user wrote, for display
    folder: str | None = None  # work folder, an absolute path; None = the Tools' default
    duty: Duty | None = None  # its life: the conversation goes on by itself
    plan: Sequence[PlanItem] = ()  # kept when the life ends


class DutyKind(StrEnum):
    # The agent's own time, not work: someone's life (Continuous). Woken again when its
    # conversation is resumed (a restart does not pause it); held to
    # Budget.max_cost_usd_per_day.
    LIFE = "life"


@dataclass(frozen=True, slots=True)
class Duty:
    """A life (Continuous): a conversation with one goes on by itself. Only a person sets
    one (RuntimeAPI.set_duty). While the agent is idle it wakes on the first operation to
    finish (not the whole batch), on a message, and at a time it chose (a due open plan
    item, held to max_interval_s ahead), at the earliest min_interval_s after the cycle
    ends; with no time chosen, time does not wake it."""

    instruction: str
    kind: DutyKind = DutyKind.LIFE
    min_interval_s: float = 60.0
    max_interval_s: float = 3600.0
    # The model of the cycles the life starts by itself (None: the conversation's); a
    # message from the user is answered with the conversation's model. One the Core does
    # not offer is not used.
    model: str | None = None


class PlanStatus(StrEnum):
    TODO = "todo"
    DOING = "doing"
    DONE = "done"
    DROPPED = "dropped"  # set by the user; the agent leaves a step out of the list instead


# A plan step's status as TodoWrite (Claude Code's) names it, and back.
TODO_STATUS: Mapping[PlanStatus, str] = {
    PlanStatus.TODO: "pending", PlanStatus.DOING: "in_progress", PlanStatus.DONE: "completed",
    PlanStatus.DROPPED: "dropped"}
PLAN_STATUS: Mapping[str, PlanStatus] = {v: k for k, v in TODO_STATUS.items()
                                         if k != PlanStatus.DROPPED}


@dataclass(frozen=True, slots=True)
class PlanItem:
    """One step of a conversation's plan, which the agent keeps with TodoWrite and the
    user edits (RuntimeAPI.set_plan). Every request has the whole plan in view: the agent's
    own call, or the system prompt when the messages do not show it."""

    text: str
    status: PlanStatus = PlanStatus.TODO
    due: float | None = None  # Unix time; an open item due wakes the agent
    note: str = ""


@dataclass(frozen=True, slots=True)
class ContextRequest:
    conversation_id: ConversationId
    # Budget for the assembled context: window minus the output reserve (the model's
    # max_output_tokens or the runtime default, capped at a quarter of the window; also
    # sent as InferenceRequest.max_output_tokens), at most the runtime's compact window,
    # minus base system prompt and tool schemas. Memory compacts within it.
    max_tokens: int
    count_tokens: TokenCounter
    # The runtime's idle pass, outside any turn, shortly before the provider's cache of the
    # conversation expires: Memory compacts now what its next compaction would cut, below
    # its threshold too, with Completion(in_conversation=True), and does nothing else.
    idle: bool = False
    # The user asked (RuntimeAPI.compact): Memory compacts now what its next compaction
    # would cut, below its threshold too, its summary keeping `focus` (the user's words on
    # what to keep, "" for none) in particular, and does nothing else.
    compact: bool = False
    focus: str = ""


@dataclass(frozen=True, slots=True)
class AssembledContext:
    system_addendum: str  # rolling summary + long-term memory, rendered for the prompt
    messages: Sequence[Message]  # recent verbatim tail


@dataclass(frozen=True, slots=True)
class ArchiveHit:
    conversation_id: ConversationId
    message: Message
    score: float | None = None


PROFILE = "About you"  # the built-in Memory's note every request sees in full


@dataclass(frozen=True, slots=True)
class Skill:
    """Instructions for one kind of task, which the model loads when the task comes up
    (SKILL_TOOL) or the user asks for by writing /name as a message. A folder with a
    SKILL.md in Claude Code's format: Kaden's own, the user's in <data dir>/skills, a
    project's in <work folder>/.claude/skills; a later one replaces an earlier one of the
    same name."""

    name: str  # lowercase letters, digits and hyphens
    description: str  # one line: what it does and when to use it


@dataclass(frozen=True, slots=True)
class MemoryNote:
    """One entry of long-term memory, as the Memory module keeps it: the built-in Memory's
    notes (a profile, titled PROFILE, and one note per topic), or another module's (a file
    of a project's memory folder). Frontends list them by title and description and edit
    all three; what each request sees of them is the module's."""

    id: str
    title: str  # unique, case ignored
    description: str  # one line: what the note is about, for the index
    text: str
    # The conversation that last wrote it; None = written by the user, or its conversation
    # was deleted.
    source_conversation_id: ConversationId | None
    updated_at: float
    fixed: bool = False  # cannot be renamed or deleted, only emptied (the built-in profile)
    # Its text is in every request already (the built-in profile, the files module's
    # index): the runtime does not recall it.
    always_shown: bool = False


@dataclass(frozen=True, slots=True)
class MemoryView:
    """Read-only, display-oriented snapshot of what Memory currently holds."""

    summary: str
    long_term: Sequence[str]  # the profile, then the index: what every request sees


class BudgetExhausted(Exception):
    """Raised by Completion once a hard budget is spent; Memory should abort cleanly."""


class Completion(Protocol):
    """Metered one-shot inference handed to Memory by the runtime.

    Counts against the instance budget. Raises BudgetExhausted when a hard budget is
    spent, or CoreError if the model fails after the runtime's own retries.
    light=True asks for the runtime's cheaper maintenance model (falls back to the
    main model if none is configured); Memory never names a model itself. max_tokens is
    capped at that model's output limit. Requests carry no tools and maintenance=True.
    Transient errors are retried with the runtime's backoff but emit no ModelRetry
    (nothing streams to frontends). The first call of a maintain emits MaintenanceStarted;
    MaintenanceFinished follows when maintain returns. compacting=True marks the call that
    summarizes older messages out of the active context, so frontends can show it:
    CompactionStarted when it starts, CompactionFinished when maintain returns. The result
    may be empty (a model that spends its whole output limit on reasoning); Memory must then
    change nothing.

    in_conversation=True, only when `continues` and with compacting=True: the request is the
    conversation's next one as a turn would send it (its system prompt, tools and assembled
    context, on its model, maintenance=False), with `system` and `messages` as one user
    message at the end, so the provider's cache covers the conversation. Memory's text then
    asks about the conversation the model sees; light is ignored, max_tokens is at least a
    turn's, and an answer that calls a tool comes back empty.
    """

    def compacted(self) -> None:
        """Memory calls it once a compaction's summary is committed: the conversation was
        compacted (CompactionFinished.compacted; the Tools put back what it worked on).
        Output alone does not say so: it may be no summary."""

    @property
    def continues(self) -> bool:
        """Whether in_conversation calls are offered: in the idle pass, and in a cycle while
        the provider still caches the conversation's last request, which the next one
        continues. Memory then writes its summary from the conversation, as Claude Code
        does, on the main model at cache prices; without, from what it sends itself."""

    def max_input_tokens(self, *, light: bool = False) -> int:
        """Context window of the model that serves the given kind of call, so Memory
        can size what it compacts."""

    async def __call__(
        self,
        system: str,
        messages: Sequence[Message],
        *,
        max_tokens: int,
        light: bool = False,
        compacting: bool = False,
        in_conversation: bool = False,
    ) -> str: ...


class Memory(abc.ABC):
    """Owns transcripts, context assembly, compaction, archive, long-term memory.

    Persist blocks generically using BLOCK_TYPES tags, never assuming the current Block variants
    are the only ones, so new block types round-trip without a storage migration.

    Every method that takes a conversation id raises KeyError for an unknown one, and
    every method that takes a memory entry id raises KeyError for an unknown entry.
    Long-term memory is one list per store, shared by every conversation.
    The archive is append-only except for delete_conversation, which the user asks for.
    """

    @abc.abstractmethod
    async def create_conversation(
        self,
        *,
        title: str | None = None,
        seed_from: ConversationId | None = None,
        folder: str | None = None,
        conversation_id: ConversationId | None = None,
    ) -> ConversationInfo:
        """seed_from (KeyError if unknown) starts a conversation that continues another:
        on its first maintain, Memory writes its initial rolling summary from the
        source's current summary and verbatim tail. The source is not changed. folder is
        stored as given (ConversationInfo.folder). conversation_id: the id to use (the
        runtime names a new chat before storing it); ValueError if it exists. None: Memory
        picks one."""

    @abc.abstractmethod
    async def list_conversations(
        self, *, include_archived: bool = False
    ) -> Sequence[ConversationInfo]:
        """Newest activity first."""

    @abc.abstractmethod
    async def update_conversation(
        self,
        conversation_id: ConversationId,
        *,
        title: str | None = None,
        archived: bool | None = None,
    ) -> ConversationInfo:
        """Change metadata; None leaves a field as it is. A title is stripped of surrounding
        whitespace; an empty one clears it, so an automatic title follows. Returns the
        updated info."""

    @abc.abstractmethod
    async def append(
        self, conversation_id: ConversationId, messages: Sequence[Message]
    ) -> None:
        """Durable and crash-safe on return. Also feeds the permanent archive.

        Idempotent by message id: re-appending an identical message is a no-op (a
        cancelled append may have landed); the same id with different content raises
        ValueError and nothing from the batch is appended."""

    @abc.abstractmethod
    async def history(
        self,
        conversation_id: ConversationId,
        *,
        before: str | None = None,
        limit: int | None = None,
        after: str | None = None,
    ) -> Sequence[Message]:
        """Full transcript from the archive, in append order, regardless of compaction.

        With `before` (a message id), only messages preceding it; with `after`, only
        messages following it (KeyError for an unknown id). With `limit`, only the last
        `limit` of those, or with `after` the first: reading on from a message."""

    @abc.abstractmethod
    async def assemble(self, request: ContextRequest) -> AssembledContext:
        """Read-only, no inference. Must fit request.max_tokens (addendum included)
        even if maintenance was deferred, by trimming the verbatim tail, never the
        archive. The returned messages are a suffix of the transcript that never splits a
        ToolCall from its ToolResult, always includes the newest message, and starts at a
        USER message when one qualifies (else at the latest message that splits no call).
        A single oversized message is truncated in this view only (the stored copy is
        untouched), with a marker naming the message id and recall: Reasoning blocks are
        dropped, Text and result bodies are cut, ToolCall blocks stay whole. If even the
        newest exchange, truncated, exceeds the budget, it is returned anyway: including it
        wins over fitting, and the Core's ContextOverflowError handles the rest."""

    @abc.abstractmethod
    async def maintain(
        self,
        conversation_id: ConversationId,
        complete: Completion,
        context: ContextRequest,
    ) -> bool:
        """Compaction / consolidation / forgetting. Memory decides whether to act and
        returns whether it did. `context` gives the current window so thresholds can be
        fractions of it (the model may change mid-conversation). The call after a cycle's
        last answer is where Memory saves what the exchange taught it.

        Called by the runtime only inside an authorized inference cycle, or in its idle
        pass (ContextRequest.idle), which only compacts, so it can never restart an agent by
        itself. Archive writes and compaction-state updates must
        be atomic: the only copy of a message is never removed. BudgetExhausted must
        propagate with no state change.

        Also writes the initial summary of a seeded conversation (see
        create_conversation) and, once the first user message is in, a title for a
        conversation that has none (light model, at most 20 output tokens). A failed or
        empty title call leaves the title empty, to be retried by a later maintain; a
        title that is set is never overwritten.
        """

    @abc.abstractmethod
    async def search(
        self,
        query: str,
        *,
        conversation_ids: Collection[ConversationId] | None = None,
        limit: int = 5,
    ) -> Sequence[ArchiveHit]:
        """Read-only archive search; backs recall() and RuntimeAPI.search_archive().

        `query` is plain text with no operator syntax. conversation_ids limits the search
        to those conversations (None = every conversation). Higher score is better and is
        comparable only within one result set."""

    async def inspect(self, conversation_id: ConversationId) -> MemoryView | None:
        """Optional. Return None to expose nothing to frontends."""
        return None

    # Optional: tools the model can call to work with memory (kaden.memory.tools has
    # recall, remember and forget, built on this contract). They run without permission
    # prompts and outside the tool-call budget: they read and change only Kaden's own
    # memory, which the user manages in the Memory window. ctx.conversation_id is the open
    # conversation. After a tool that is not read_only, the runtime emits MemoriesChanged.

    async def list_tools(self) -> Sequence[ToolSpec]:
        """Called once per request and as a conversation opens, like Tools.list_tools."""
        return ()

    async def execute(self, call: ToolCall, ctx: ToolContext) -> ToolOutput:
        raise NotImplementedError

    # Optional: long-term memory notes the user can see and change. The base class raises
    # NotImplementedError; the runtime then reports that memory cannot be edited.

    # `folder` is the project the notes belong to (a conversation's work folder, None for
    # none), for a module that keeps memory per project; a module with one memory for all
    # conversations ignores it.

    async def notes(self, *, folder: str | None = None) -> Sequence[MemoryNote]:
        """In the order the module shows them: fixed notes first."""
        raise NotImplementedError

    async def save_note(self, title: str, description: str, text: str, *,
                        note_id: str | None = None,
                        conversation_id: ConversationId | None = None,
                        folder: str | None = None) -> MemoryNote:
        """Write a note: the one `note_id` names (KeyError if unknown; its title may
        change), else the one with this title, else a new one. ValueError for an empty or
        invalid title, a title another note has, or renaming a fixed note.
        `conversation_id` is where the agent wrote it; None, the user."""
        raise NotImplementedError

    async def delete_note(self, note_id: str, *, folder: str | None = None) -> None:
        """Erase a note (with its revisions, where kept). KeyError if unknown; ValueError for
        a fixed note, which can only be emptied."""
        raise NotImplementedError

    async def save_duty(self, conversation_id: ConversationId, duty: Duty | None,
                        plan: Sequence[PlanItem]) -> ConversationInfo:
        """Optional. Replace the conversation's duty and plan (ConversationInfo.duty, plan),
        stored as metadata. KeyError if unknown. create_conversation never copies them from
        seed_from."""
        raise NotImplementedError

    async def delete_conversation(self, conversation_id: ConversationId) -> None:
        """Optional. Erase a conversation: messages, summaries, search index entries,
        and metadata. Notes it wrote stay, with no source conversation: they are managed in
        long-term memory (delete_note).
        Conversations seeded from it keep their own summaries; their seed_from becomes
        None. The runtime never calls it for the open conversation."""
        raise NotImplementedError

    async def aclose(self) -> None:
        pass


# ── Tools ─────────────────────────────────────────────────────────────────

_TASK_ID = {"type": "string", "description": "The id of the background task: the call's id."}

_QUESTION = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "minLength": 1,
                     "description": "The question, clear and ending with a question mark."},
        "header": {"type": "string", "minLength": 1, "maxLength": 12,
                   "description": "A very short label for it: \"Database\", \"Approach\"."},
        "options": {"type": "array", "minItems": 2, "maxItems": 4, "items": {
            "type": "object",
            "properties": {"label": {"type": "string", "minLength": 1, "maxLength": 40},
                           "description": {"type": "string"}},
            "required": ["label", "description"]}},
        "multiSelect": {"type": "boolean",
                        "description": "Whether the user may choose more than one."},
    },
    "required": ["question", "header", "options", "multiSelect"],
}

# Runtime built-ins, about the runtime's own operations. Never gated by permissions; they
# don't count as tool calls for budgets.
# TaskOutput and TaskStop answer ERROR for an unknown or finished id; operations from
# before a restart are unknown, their outcome is the INTERRUPTED OperationResult from
# resume repair. TaskStop waits for termination (bounded by the grace period) and
# reports the final status; the outcome still arrives as an OperationResult.
BUILTIN_TOOLS: Mapping[str, ToolSpec] = {
    "TaskOutput": ToolSpec(
        "TaskOutput",
        "Get the output of a background task (a call that runs in the background) by its "
        "id: its outcome once it has finished, else that it is running and its last "
        "progress. With block (the default) it waits for the task to finish, at most "
        "timeout milliseconds (30000 unless set, at most 600000).",
        {
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "block": {"type": "boolean", "default": True},
                "timeout": {"type": "number", "minimum": 0, "maximum": 600_000,
                            "default": 30_000},
            },
            "required": ["task_id"],
        },
        read_only=True,
    ),
    "TaskStop": ToolSpec(
        "TaskStop",
        "Stop a running background task by its id, or withdraw a proposal.",
        {"type": "object", "properties": {"task_id": _TASK_ID}, "required": ["task_id"]},
        deferred=True,  # rarely needed, as Claude Code defers it
    ),
    # A proposal is an operation with the propose call's id, and a PROPOSAL prompt.
    "propose": ToolSpec(
        "propose",
        "Propose a tool call that is your own idea and that the user may not want, rather "
        "than making it (a cleanup, a message to someone): the user sees it with your "
        "reason and approves or dismisses it. It returns at once; "
        "carry on or end your turn. If approved, exactly this call runs and you are woken "
        "with its result; if dismissed, you are woken with that. Call tools the user asked "
        "for directly instead.",
        {
            "type": "object",
            "properties": {
                "call": {
                    "type": "object",
                    "properties": {"name": {"type": "string"},
                                   "arguments": {"type": "object", "default": {}}},
                    "required": ["name"],
                    "description": "The tool call to run if the user approves.",
                },
                "reason": {"type": "string", "minLength": 1,
                           "description": "One line: why it is worth doing."},
            },
            "required": ["call", "reason"],
        },
    ),
    # Waits for the user's answers (a QUESTION prompt) and returns them.
    "AskUserQuestion": ToolSpec(
        "AskUserQuestion",
        "Ask the user one to four questions when you need their decision or preference to "
        "go on, each with two to four options; they may also answer in their own words. "
        "The call waits for their answers and returns them. Put a recommended option "
        "first and add \"(Recommended)\" to its label.",
        {"type": "object",
         "properties": {"questions": {"type": "array", "minItems": 1, "maxItems": 4,
                                      "items": _QUESTION}},
         "required": ["questions"]},
    ),
    # Plan mode (RuntimeAPI.set_plan_mode): only read-only calls and PLAN_MODE_TOOLS run.
    "EnterPlanMode": ToolSpec(
        "EnterPlanMode",
        "Use it before a non-trivial implementation task (a new feature, several valid "
        "approaches, changes across several files, unclear requirements) to get the "
        "user's sign-off on your approach before you change anything. It turns on plan "
        "mode: you may then only read and look around (find files, search, read them), "
        "and you design an approach; ask with AskUserQuestion where the approach is "
        "open, then present your plan with ExitPlanMode. Skip it for small, clear tasks "
        "and for pure research.",
        {"type": "object", "properties": {}},
        deferred=True,  # occasional, as Claude Code defers it
    ),
    # Waits for the user's approval (a PLAN prompt).
    "ExitPlanMode": ToolSpec(
        "ExitPlanMode",
        "In plan mode, when your plan is ready: present it for the user's approval. It "
        "waits for their answer: approved, plan mode ends and you carry out the plan; sent "
        "back, you stay in plan mode with their feedback. Only for planning the steps of "
        "a task that changes things, not for research. Don't ask \"Is this plan okay?\" "
        "with AskUserQuestion: this is that question.",
        {"type": "object",
         "properties": {"plan": {"type": "string", "minLength": 1,
                                 "description": "The plan, in markdown: concise, the steps "
                                                "and the files they touch."}},
         "required": ["plan"]},
        deferred=True,  # occasional, as Claude Code defers it
    ),
    # Called alone in its message (the runtime refuses it otherwise), it ends the turn;
    # frontends show it as a card from the transcript (see SUGGESTION_TOOLS). An option
    # with a call is a PROPOSAL prompt with card true and the wrap_up call's id.
    "wrap_up": ToolSpec(
        "wrap_up",
        "Only when your turn leaves the user a decision (go ahead or not, which option): end "
        "it with a card. question: one short sentence. options: 1 to 3 buttons that answer "
        "it, your recommendation first, each label written as the user would say it (\"Yes, "
        "push\", \"Fix the first one\", \"Not now\"); a click sends it as their message. At "
        "most one option may carry a call: clicking it runs exactly that call, and you are "
        "woken with its result. recap, optional: one or two sentences on what is done and "
        "not done, when the decision needs it. Call wrap_up alone, last, after your other "
        "work: your turn ends with it.",
        {
            "type": "object",
            "properties": {
                "recap": {"type": "string", "minLength": 1, "maxLength": 400},
                "question": {"type": "string", "minLength": 1, "maxLength": 100},
                "options": {
                    "type": "array", "minItems": 1, "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "minLength": 1, "maxLength": 40},
                            "call": {
                                "type": "object",
                                "properties": {"name": {"type": "string"},
                                               "arguments": {"type": "object", "default": {}}},
                                "required": ["name"],
                                "description": "A tool call to run when this option is clicked.",
                            },
                        },
                        "required": ["label"],
                    },
                },
            },
            "required": ["question", "options"],
        },
        ends_turn=True,
    ),
}

_PLAN_ITEM = {
    "type": "object",
    "properties": {
        "content": {"type": "string", "minLength": 1,
                    "description": "The step, in the imperative: \"Run the tests\"."},
        "status": {"type": "string", "enum": list(PLAN_STATUS)},
        "activeForm": {"type": "string", "minLength": 1,
                       "description": "The step as it is being done: \"Running the tests\"."},
        "due": {"type": "string", "description":
                "When it falls due, ISO 8601 (e.g. 2026-11-12T09:00), local time unless an "
                "offset is given. You are woken at that time."},
        "due_in_minutes": {"type": "number", "minimum": 0,
                           "description": "Instead of due: minutes from now."},
        "note": {"type": "string"},
    },
    "required": ["content", "status", "activeForm"],
}

# Runtime built-ins offered with an open conversation (TodoWrite). Like BUILTIN_TOOLS, never
# gated and not counted.
DUTY_TOOLS: Mapping[str, ToolSpec] = {
    "TodoWrite": ToolSpec(
        "TodoWrite",
        "Replace your todo list with this whole list; the user sees it as a checklist. "
        "Every task that edits files, runs more than one command or has several steps gets "
        "one: write it with your very first tool call, alongside that call, before any "
        "other work, then mark each step in_progress and completed as you go, in the same "
        "call as other work; one step in_progress at a time. Only a plain answer or a "
        "single action needs none. When a new task starts, replace the old list. Never end "
        "your turn with the list out of date: when the work is finished, every step is "
        "completed, and a step no longer needed is left out. Your last update stays in "
        "view. An open step that falls due wakes you: give a step a due time to do it, or "
        "to remind the user, later.",
        {"type": "object",
         "properties": {"todos": {"type": "array", "items": _PLAN_ITEM}},
         "required": ["todos"]},
    ),
}

# The runtime built-in offered while there are skills (Skill): it answers with a skill's
# instructions and the folder its files are in. Every request's system prompt lists the
# skills by name and description. Never gated and not counted.
SKILL_TOOL = ToolSpec(
    "Skill",
    "Load a skill's instructions by its name, then follow them. Use it when a task fits a "
    "listed skill, or when the user's message starts with /name.",
    {"type": "object",
     "properties": {
         "skill": {"type": "string", "minLength": 1},
         "args": {"type": "string",
                  "description": "What the user wrote after /name, or what the "
                                 "skill should work on."}},
     "required": ["skill"]},
    read_only=True,
)

# The runtime built-in offered while some tools are deferred (ToolSpec.deferrable): it
# answers with the matching tools' definitions, which are offered from then on in the
# conversation. A deferred tool called without it is loaded the same way.
TOOL_SEARCH = ToolSpec(
    "ToolSearch",
    "Load deferred tools, which the system prompt lists by name, so that you can call "
    "them. query \"select:a,b\" loads those by name; other words are matched against "
    "names and descriptions, \"+word\" requiring it in the name. Answers with the "
    "definitions of the tools loaded.",
    {"type": "object",
     "properties": {"query": {"type": "string", "minLength": 1},
                    "max_results": {"type": "integer", "minimum": 1, "default": 5}},
     "required": ["query"]},
    read_only=True,
)

# Calls frontends show as a card under the answer (wrap_up: recap, question, options),
# while no user message follows it. A click on an option
# sends its label as the user's message, or approves its call's PROPOSAL prompt.
SUGGESTION_TOOLS = frozenset({"wrap_up"})

# What runs in plan mode besides read-only tools: the runtime's built-ins that change
# nothing outside the conversation.
PLAN_MODE_TOOLS = frozenset({"EnterPlanMode", "ExitPlanMode", "AskUserQuestion", "TodoWrite",
                             "wrap_up", "TaskStop"})

# No module may declare these names.
RESERVED_TOOL_NAMES = (frozenset(BUILTIN_TOOLS) | frozenset(DUTY_TOOLS)
                       | {SKILL_TOOL.name, TOOL_SEARCH.name})

# A tool whose input says little to the user declares this optional argument in its own
# schema (DESCRIPTION_SCHEMA): a few plain words the model writes about what the call
# does, which frontends show in place of the tool and its input. The runtime adds it to no
# tool and passes it on as any argument; the tool ignores it. The permission review and
# permission rules judge the call without it. The name is one no tool needs for anything
# else, so frontends can show it as the step's sentence wherever it appears.
DESCRIPTION_ARG = "step_summary"
DESCRIPTION_SCHEMA: JSON = {
    "type": "string",
    "description": "What this step does, in a few plain words the user understands without "
                   "knowing the tool, e.g. \"Read your trip notes\". The user sees this "
                   "instead of the tool and its input.",
}


class ToolContext(Protocol):
    call_id: CallId
    conversation_id: ConversationId  # the open conversation
    confined: bool  # what Tools.confined answered for this call; False where it was not asked

    def progress(self, text: str) -> None:
        """Report progress. Also counts as liveness for stall detection. Safe to call
        from any thread. An empty string is a silent heartbeat: liveness only, nothing
        displayed."""

    def charge(self, usd: float) -> None:
        """Count what the call spends beyond Kaden's own inference (a subagent's, as it
        goes) in the instance's usage, as inference is: toward max_cost_usd, and toward
        max_cost_usd_per_day when the call was started in a life's own time. Safe to call
        from any thread."""


@dataclass(frozen=True, slots=True)
class ToolOutput:
    content: str
    is_error: bool = False
    # Pictures and PDFs for the model to look at, with the text: what a file tool read.
    attachments: Sequence[Image | Document] = ()
    # A watch's (ToolSpec.watch): called, off the event loop, once the outcome is in the
    # conversation, so the module marks it delivered only then and gives it again after a
    # crash. Blocking.
    confirm: Callable[[], None] | None = None
    # A watch's error: False when trying again cannot help (a login that is gone), which
    # ends the watch; True to try again later.
    retry: bool = True
    # A watch's: called, off the event loop, in place of `confirm` when the watch ends
    # before the outcome is delivered (stopped, its conversation closed, shutdown), so
    # the module can end what it keeps running for the watch. Blocking.
    release: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class PanelRow:
    text: str
    detail: str = ""  # a quieter line under it


@dataclass(frozen=True, slots=True)
class Panel:
    """What a Tools module keeps, for frontends to show beside the conversation
    (Tools.panels): read-only, plain data. Its id is the module's own; the runtime prefixes
    it with the module's place, so two modules' never clash."""

    id: str
    title: str
    rows: Sequence[PanelRow] = ()
    note: str = ""  # a line beside the title ("Following 9")
    icon: str | None = None  # one of TOOL_ICONS, beside the title


async def _no_panels() -> AsyncIterator[Sequence[Panel]]:
    return
    yield  # an async generator that yields nothing


@dataclass(frozen=True, slots=True)
class StandingWatch:
    """A watch a Tools module keeps on a conversation with a life (Tools.standing_watches):
    its tool and arguments. `as_user`: its outcomes are the user's own messages by another
    way in, which wake the conversation as the user's message does; otherwise they count
    as the life's own time (an inbox anyone can write to)."""

    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    as_user: bool = False


class Tools(abc.ABC):
    """Tool provider. One coroutine per call; the runtime owns everything else.

    The runtime runs execute() as a task, backgrounds it (the model gets the call id
    as the operation id) if it outlives the initial wait, or as ToolSpec.foreground says,
    and polls or cancels via task state. Consecutive read-only calls in a turn run concurrently; a non-read-only call
    is a barrier: it starts once every earlier call has finished or been backgrounded,
    and later calls wait for it likewise. Tools only need to handle
    asyncio.CancelledError by cleaning up promptly.

    Never block the event loop: blocking work goes through asyncio.to_thread or a
    subprocess. A blocked loop freezes Stop for the whole instance. A thread cannot be
    cancelled, so thread work must be short or cooperatively cancellable; prefer a
    subprocess for long blocking work.

    After cancellation execute() must return within the runtime's cancel grace period
    (default 5 s) or the call is abandoned. Keep results reasonably small; the runtime
    does not truncate them. The runtime puts the last progress text into the content of
    CANCELLED, TIMED_OUT and ABANDONED results. A call that returns normally after
    cancellation was requested keeps its real OK or ERROR result: its effect happened.

    Tools that launch subprocesses must pass PERMISSION_CEILING_ENV and
    PROTECTED_FOLDERS_ENV through unmodified, or launched Kaden instances escape the
    ceiling, or change the data folders of the instances above them. They may leave out other variables, such
    as secrets from commands that run unasked.
    """

    @abc.abstractmethod
    async def list_tools(self) -> Sequence[ToolSpec]:
        """Called each cycle, and as a conversation opens, so the set may change."""

    @abc.abstractmethod
    async def execute(self, call: ToolCall, ctx: ToolContext) -> ToolOutput: ...

    def panels(self) -> AsyncIterator[Sequence[Panel]]:
        """Optional: the module's panels, all of them, yielded again whenever they change
        (after a login, a follow, a poll). The runtime reads it from start to close in a
        task of its own; a failure is logged and costs this module's panels only. None by
        default."""
        return _no_panels()

    async def standing_watches(self) -> Sequence[StandingWatch]:
        """Optional: watches (of its ToolSpec.watch tools) the module keeps on a
        conversation with a life, whatever the conversation does: an
        account's inbox, say. Read when a conversation opens and after each cycle; the
        runtime starts each named one that is not running and ends one no longer named.
        StandingWatch.as_user says how their outcomes wake it."""
        return ()

    async def after_compaction(self, conversation_id: ConversationId, max_tokens: int) -> str:
        """Optional: what the agent of `conversation_id` should see again after Memory
        compacted its context, within `max_tokens` (about four characters a token), "" for
        nothing (the default). The runtime adds it as a hidden notice. The built-in Tools
        give the files the conversation read or wrote most recently, as they are now, those
        in the work folder only, opened as a confined Read opens them; not recorded as
        read."""
        return ""

    async def apply_setting(self, name: str, value: ToolValue) -> None:
        """Optional: the new value of a setting that applies at once (ToolSetting.live),
        saved already, from now on; after a quick switch the runtime reads
        standing_watches() again. Every module is told: one that did not declare `name`
        ignores it (the default)."""

    async def use_folder(self, folder: Path | None) -> None:
        """Optional. Make `folder` the work folder of the calls that follow, creating it
        when missing; None = the module's own default. The runtime calls it whenever it
        opens a conversation, with no call running. Raises OSError when the folder cannot
        be used. NotImplementedError (the default): the module has one fixed folder."""
        raise NotImplementedError

    async def attach(self, path: Path) -> Attachment:
        """Optional. Read a file the user attached to their message (RuntimeAPI.send) into
        the block the message carries: an Image, a Document, or a File with its content or,
        when it cannot be included, without. It is the user's own act, so no permission is
        asked and the file may lie outside the work folder. ValueError when it cannot be
        read. NotImplementedError (the default): the runtime asks the next Tools module,
        and with none attaches the file by its path alone."""
        raise NotImplementedError

    async def confined(self, call: ToolCall) -> bool:
        """True when this call can read and change nothing on this computer outside the
        module's work folder (a web request reads nothing on it). Optional: False (the
        default) makes the runtime ask under ALLOW_WORKSPACE and review the call under AUTO.
        Called before the permission decision; an exception counts as False.

        If the call then runs, execute() is told the answer (ToolContext.confined), so a
        module can hold execution to what it judged here without remembering the call,
        which may also never run (denied, stopped, over budget)."""
        return False

    async def aclose(self) -> None:
        pass


# ── Frontend ──────────────────────────────────────────────────────────────


class AgentState(StrEnum):
    NOT_STARTED = "not_started"  # before start()
    IDLE = "idle"  # background ops may still run; see StateChanged.pending_ops
    THINKING = "thinking"  # the model is asked for its next step, or is about to be
    RUNNING_TOOLS = "running_tools"
    AWAITING_PERMISSION = "awaiting_permission"  # a permission prompt or a question open;
    #                                              other ops keep running
    # The cycle's last answer is appended and the model is asked nothing more: Memory's
    # upkeep runs (see the module docstring), then the agent is IDLE. Commands as in THINKING.
    FINISHING = "finishing"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class Decision(StrEnum):
    ALLOW_ONCE = "allow_once"
    ALLOW_CONVERSATION = "allow_conversation"  # in memory only; keyed by tool name
    ALLOW_ALWAYS = "allow_always"  # saved: PermissionRule.for_calls, in every conversation
    DENY = "deny"
    DENY_ALWAYS = "deny_always"  # saved: calls like it are refused without asking


# Programs that run what they are given (code, other commands): a rule for one is the
# whole command, since "python" alone would allow everything.
_RUNS_CODE = frozenset({
    ".", "awk", "bash", "bun", "dash", "deno", "doas", "env", "eval", "exec", "find",
    "fish", "gawk", "make", "node", "npx", "parallel", "perl", "php", "python", "python3",
    "ruby", "sed", "sh", "source", "ssh", "su", "sudo", "uv", "watch", "xargs", "zsh"})
_CHAINED = re.compile(r"[;&|`\n<>]|\$\(")  # what joins or feeds commands, for a refusal
# What a command is not read with certainty with: no allow covers it (a second command
# after a newline, a comment, a substitution, a subshell, a here-doc).
_UNREAD = re.compile(r"[\n#`()]|<<")
_SEPARATORS = frozenset({"&&", "||", ";", "|", "|&", "&"})
_TO_NOWHERE = frozenset({">", ">>", "&>", "&>>"})  # allowed only into /dev/null
_WRAPPERS = frozenset({"time", "nohup", "command", "nice"})  # skipped when bare
_RULES_KEPT = 5  # at most this many answers from one "always"
# Programs whose second word says what they do (`git status`, `npm run`): an "always"
# keeps both; for any other program, the program.
_SUBCOMMANDS = frozenset({
    "apt", "apt-get", "brew", "bundle", "cargo", "composer", "conda", "docker", "dotnet",
    "flatpak", "gcloud", "gh", "git", "go", "gradle", "helm", "hg", "just", "kubectl",
    "mix", "mvn", "nix", "npm", "pip", "pip3", "pnpm", "podman", "poetry", "rustup",
    "snap", "svn", "systemctl", "terraform", "yarn"})


def _command_parts(command: str) -> list[list[str]] | None:
    """A shell command's parts, each its words without wrappers or harmless redirections;
    None when it is not read with certainty (Claude Code's limits, and stricter)."""
    if _UNREAD.search(command):
        return None
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    parts: list[list[str]] = [[]]
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in _SEPARATORS:
            parts.append([])
        elif token in _TO_NOWHERE:
            if tokens[i + 1:i + 2] != ["/dev/null"]:
                return None
            if parts[-1] and parts[-1][-1].isdigit():
                parts[-1].pop()  # 2> /dev/null: the stream's number
            i += 1
        elif token == ">&":
            if not tokens[i + 1:i + 2] or not tokens[i + 1].isdigit():
                return None
            if parts[-1] and parts[-1][-1].isdigit():
                parts[-1].pop()
            i += 1
        elif set(token) <= set("();<>|&"):
            return None  # an operator not read here
        else:
            parts[-1].append(token)
        i += 1
    words_of = [_unwrapped(part) for part in parts]
    if any(not words for words in words_of):
        return None
    return words_of  # type: ignore[return-value]


def _unwrapped(words: list[str]) -> list[str] | None:
    """The words without leading wrappers; None for what is not read here (a variable
    set in front, a wrapper's options)."""
    while words:
        first = words[0]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", first):
            return None
        if first == "timeout":
            if len(words) < 2 or not re.fullmatch(r"\d+(\.\d+)?[smhd]?", words[1]):
                return None
            words = words[2:]
        elif first in _WRAPPERS:
            if len(words) > 1 and words[1].startswith("-"):
                return None
            words = words[1:]
        else:
            return words
    return None


def _kept(words: list[str]) -> str:
    """What an "always" keeps for one command: its program and subcommand (`git status`),
    its program, or all of it where the program runs what it is given."""
    program = words[0]
    if program in _RUNS_CODE or (program == "git" and len(words) > 1
                                 and words[1].startswith("-")):
        return " ".join(w if re.fullmatch(r"[\w@%+=:,./{}-]+", w) else shlex.quote(w)
                        for w in words)
    if program in _SUBCOMMANDS and len(words) > 1 and re.fullmatch(r"[a-z][\w-]*", words[1]):
        return f"{program} {words[1]}"
    return program


@dataclass(frozen=True, slots=True)
class PermissionRule:
    """A saved answer: calls of `tool` (a shell command: one that is `prefix`, or starts
    with its words) run without asking (`allow`) or are refused without asking. An allow
    covers a chain of commands only with every part covered (PermissionRule.allows)."""

    tool: str
    prefix: str | None = None
    allow: bool = True

    @classmethod
    def for_calls(cls, call: ToolCall, *, allow: bool = True,
                  have: Sequence[PermissionRule] = ()) -> tuple[PermissionRule, ...]:
        """What an "always" (`allow`) or "never" answer to `call` saves: for a shell
        command, one answer per part not yet allowed (`have`), at most five, none for a
        command not read with certainty; a "never" keeps the whole of a chain. Other
        tools: the tool."""
        command = call.arguments.get("command")
        if call.name != "Bash" or not isinstance(command, str) or not command.split():
            return (cls(call.name, allow=allow),)
        parts = _command_parts(command)
        if not allow:
            whole = parts is None or len(parts) > 1
            return (cls(call.name, command.strip() if whole else _kept(parts[0]), False),)
        if parts is None:
            return ()
        rules: list[PermissionRule] = []
        for words in parts:
            rule = cls(call.name, _kept(words))
            if rule not in rules and not any(r.allow and r._covers(words) for r in have):
                rules.append(rule)
        return tuple(rules) if len(rules) <= _RULES_KEPT else ()

    @staticmethod
    def allows(rules: Sequence[PermissionRule], call: ToolCall) -> bool:
        """Whether saved allows cover `call`: a shell command only when every part of it
        is covered, or the command is exactly what one of them says."""
        mine = [r for r in rules if r.allow and r.tool == call.name]
        if any(r.prefix is None for r in mine):
            return True
        command = call.arguments.get("command")
        if not mine or not isinstance(command, str):
            return False
        if any(r.prefix == command.strip() for r in mine):
            return True
        parts = _command_parts(command)
        return parts is not None and all(any(r._covers(words) for r in mine)
                                         for words in parts)

    def _covers(self, words: list[str]) -> bool:
        try:
            mine = shlex.split(self.prefix or "")
        except ValueError:
            return False
        return bool(mine) and words[:len(mine)] == mine

    def matches(self, call: ToolCall) -> bool:
        """Whether the rule covers `call`: an allow as `allows` with it alone; a refusal
        covers any part of a chain, split on every joining character."""
        if self.allow:
            return PermissionRule.allows((self,), call)
        if call.name != self.tool:
            return False
        if self.prefix is None:
            return True
        command = call.arguments.get("command")
        if not isinstance(command, str):
            return False
        return any(part.strip() == self.prefix or part.strip().startswith(self.prefix + " ")
                   for part in [command.strip(), *_CHAINED.split(command)])

    def __str__(self) -> str:
        return f"{self.tool}: {self.prefix}" if self.prefix is not None else self.tool

    @classmethod
    def parse(cls, text: str, *, allow: bool) -> PermissionRule:
        """The rule `str` wrote: "tool" or "tool: prefix"."""
        tool, sep, prefix = text.partition(": ")
        return cls(tool.strip(), prefix.strip() if sep else None, allow)


class PermissionPolicy(StrEnum):
    """Declared strictest first, so declaration order is strictness order.

    DENY: every module tool is refused (ToolStatus.REFUSED), no prompts.
    ASK: every module tool prompts unless covered by a conversation grant.
    ALLOW_READ_ONLY: read_only tools run; the rest prompt.
    ALLOW_WORKSPACE: calls the Tools module reports as confined to its work folder
    (Tools.confined) run; the rest prompt, read_only ones included.
    AUTO: confined calls run; every other call is reviewed by one request to the
    maintenance model, which sees the text of the user's messages and the call (never tool
    results). A clear allow runs it; anything else, a failed review or an exhausted budget
    included, refuses it at once with the reviewer's reason in the result: no PERMISSION
    prompt opens under AUTO. Reviews are charged to the budget and cancelled by Stop.
    Conversation grants apply under ASK and looser. Built-in tools are never gated. With a
    non-interactive frontend, the calls that would have prompted are refused instead;
    automatic allows still apply.
    """

    DENY = "deny"
    ASK = "ask"
    ALLOW_READ_ONLY = "allow_read_only"
    ALLOW_WORKSPACE = "allow_workspace"
    AUTO = "auto"

    def clamp(self, ceiling: PermissionPolicy) -> PermissionPolicy:
        """The stricter of this policy and the ceiling (spec 10.4)."""
        order = list(PermissionPolicy)
        return order[min(order.index(self), order.index(ceiling))]

    @classmethod
    def inherited_ceiling(cls) -> PermissionPolicy | None:
        """The ceiling set by a parent Kaden. The runtime exports its own effective
        policy as the ceiling when it is constructed, before any tool can run."""
        value = os.environ.get(PERMISSION_CEILING_ENV)
        if not value:
            return None
        try:
            return cls(value)
        except ValueError:
            return cls.DENY  # fail closed on a garbled ceiling


class FailureKind(StrEnum):
    MODEL = "model"  # retries exhausted, or a permanent Core error
    BUDGET = "budget"
    INTERNAL = "internal"


class Refusal(StrEnum):
    """Why a command was refused (RuntimeStateError.reason)."""

    NOT_STARTED = "not_started"  # no conversation is open yet: start() first
    BUSY = "busy"  # a cycle runs, the agent is stopping, or operations are outstanding
    BUDGET = "budget"  # a hard budget is exhausted
    NOT_PENDING = "not_pending"  # the call, prompt or proposal named is not waiting (any more)
    CONVERSATION_OPEN = "conversation_open"  # not possible for the open conversation
    UNAVAILABLE = "unavailable"  # this runtime cannot do it: shut down, or not started up


class RuntimeStateError(Exception):
    """Command not valid in the current state (see RuntimeAPI). The message is a sentence
    for a person; `reason` is what code acts on."""

    def __init__(self, message: str, reason: Refusal) -> None:
        super().__init__(message)
        self.reason = reason


class InstanceLockedError(RuntimeError):
    """Another process uses this data directory. The message is written for the user."""


@dataclass(frozen=True, slots=True)
class Budget:
    """None = unlimited on that dimension.

    max_tokens counts input (cached included) plus output. max_cost_usd needs prices:
    start() and select_model raise ValueError for a model without input and output
    prices whenever it is set. max_duration_s is wall-clock time while at least one
    inference or tool operation runs (background included); permission waits and
    backoff don't count, and exhausting it also cancels running operations as Stop does.
    max_tool_calls excludes built-ins. Exhausting any dimension stops all chargeable
    execution, inference included. A budget belongs to the data dir; usage persists there
    in usage.json.

    A dimension is exhausted when used >= limit. Mid-stream, after every event, in-flight
    usage counts as the larger of the last UsageReport and the runtime's estimate. A
    request whose Completed pushes usage over the limit is still committed; the next
    check refuses. When a budget cuts inference off mid-stream, the streamed text is
    committed (text only, as with Stop) and the agent fails with Failure(BUDGET). An
    abandoned call stops counting toward max_duration_s when it is abandoned.

    max_cost_usd_per_day holds back only the cycles a life (Duty) starts by
    itself, and counts only theirs: once the day's cost of what the life started (local
    calendar day) reaches it, the life wakes again the next day. It exhausts nothing: a
    message from the user is answered, within the other dimensions.
    """

    max_tokens: int | None = None
    max_cost_usd: float | None = None
    max_duration_s: float | None = None
    max_tool_calls: int | None = None
    max_cost_usd_per_day: float | None = None


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """Read-only to frontends; budget and permissions come from the instance
    configuration. The model is separate: see RuntimeSnapshot.model."""

    budget: Budget
    permissions: PermissionPolicy  # effective: after clamping to any inherited ceiling


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    usage: Usage
    tool_calls: int
    elapsed_s: float
    budget_remaining: dict[str, float] = field(default_factory=dict)  # keyed by Budget field


class PromptKind(StrEnum):
    """What a prompt asks of the person, and the shape of their reply (RuntimeAPI.respond)."""

    PERMISSION = "permission"  # reply: a Decision; details: read_only, confined, reason,
    #                            title (the tool's ToolSpec.title, or None)
    QUESTION = "question"  # reply: {question: answer}; details: questions (AskUserQuestion's)
    PLAN = "plan"  # reply: {approve: bool, feedback?: str, permissions?: a PermissionPolicy};
    #                details: plan (markdown)
    PROPOSAL = "proposal"  # reply: true to run the call, false to dismiss it; details:
    #                        reason, card (an option of the wrap_up call `id`, shown on it),
    #                        title (the tool's ToolSpec.title, or None)


@dataclass(frozen=True, slots=True)
class Prompt:
    """Something that waits on the person: a permission, an AskUserQuestion, an
    ExitPlanMode's plan, a proposal. `kind` is a PromptKind value; a frontend that has no
    card for a kind shows `text` and takes a reply in words. `call` is the tool call it
    is about; `details` is the kind's own data (PromptKind). `words`: a message the person
    sends meanwhile answers it in their own words, and is kept as their message. While a
    prompt other than a proposal is open the state is AWAITING_PERMISSION; a proposal
    waits beside the agent's work."""

    id: str
    kind: str
    text: str
    call: ToolCall | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    words: bool = False


@dataclass(frozen=True, slots=True)
class OperationInfo:
    call: ToolCall  # call.id is the operation id
    started_at: float
    last_progress: str | None = None
    backgrounded: bool = False  # past the initial wait; the model got a placeholder


@dataclass(frozen=True, slots=True)
class StartOptions:
    """conversation_id None = a new conversation, else resume that one (KeyError if
    unknown). seed_from and folder apply to a new conversation only (ValueError with
    conversation_id); seed_from must name an existing conversation. folder is the new
    conversation's work folder (ValueError if it is not a folder, or no Tools module takes
    one; each module that takes folders gets it); without it, seed_from's folder, else Settings.work_folder."""

    conversation_id: ConversationId | None = None
    model: str | None = None
    seed_from: ConversationId | None = None
    folder: str | None = None


MODULE_KINDS = ("core", "memory", "tools", "frontend")


@dataclass(frozen=True, slots=True)
class ModuleInfo:
    """An installed module: an entry point in the group kaden.cores, kaden.memories,
    kaden.tools or kaden.frontends whose package imports cleanly. The entry point's name
    is the id, its target the factory. A factory may carry display_name; a Core factory
    key_name, a Frontend factory kind, a Tools factory user_config (ToolSetting) and
    work_folder_option (the option it takes its work folder in)."""

    id: str  # e.g. "anthropic"
    name: str  # for display, e.g. "Claude"; the id without display_name
    key_name: str | None = None  # Cores: the key's environment variable and keychain entry
    has_key: bool = False  # a key is available from the environment or the keychain
    kind: str | None = None  # Frontends: "terminal" or "window" (FrontendInfo.kind)


@dataclass(frozen=True, slots=True)
class ModuleChoice:
    """One kind of module. running and chosen are None for a module given in config.toml
    by import path, which has no id."""

    running: str | None  # the module running now
    chosen: str | None  # the module used from the next start
    installed: Sequence[ModuleInfo]


@dataclass(frozen=True, slots=True)
class McpServer:
    """An MCP server whose tools Kaden offers: exactly one of `command` (a command line
    Kaden starts) and `url`. `name` (letters, digits, - and _) names its tools
    (mcp__<name>__<tool>). `env` maps the variables the server gets to their values,
    which the OS keychain keeps, never a file: in Settings every value is "" (never
    returned); in SettingsUpdate a value replaces the saved one and "" keeps it."""

    name: str
    command: str | None = None
    url: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)


TOOL_SETTING_TYPES = ("boolean", "string", "choice", "number", "screen")

type ToolValue = bool | str | float  # a ToolSetting's value: a "number" is an int or a float


@dataclass(frozen=True, slots=True)
class ToolSetting:
    """A setting a Tools module declares for the user: its factory's `user_config`, a
    sequence of these. type is one of TOOL_SETTING_TYPES; a "choice" is one of `choices`
    (value -> label, in order); a "number" is at least `minimum`, when one is given. The
    factory receives the saved value under `name` among its
    options, only when one is saved; else the option from config.toml, if any, else it
    uses `default`. In Settings, `value` is the one saved (the default when none is).

    A "boolean" with an `icon` is a quick switch: a frontend may show it beside the
    conversation, and a change applies at once (Tools.apply_setting), the conversation's
    standing watches read again. A "screen" is the screen a frontend's window is on, which
    a frontend that knows it keeps current and no settings screen shows: a string
    "x y w h W H", that screen and the whole desktop in the frontend's logical pixels, ""
    for the whole desktop; a change applies at once too, with nothing read again. Any
    other applies at the next start."""

    name: str  # letters, digits and _; unique in the module
    title: str  # for display
    type: str
    default: ToolValue
    description: str = ""
    choices: Mapping[str, str] = field(default_factory=dict)
    value: ToolValue | None = None
    minimum: float | None = None  # a "number"'s least value
    icon: str | None = None  # one of TOOL_ICONS: a quick switch, when a "boolean"

    @property
    def quick(self) -> bool:
        return self.type == "boolean" and self.icon is not None

    @property
    def live(self) -> bool:
        """Whether a change applies at once: a quick switch, or a "screen"."""
        return self.quick or self.type == "screen"


@dataclass(frozen=True, slots=True)
class Settings:
    """The user settings, in the terms a settings screen shows. Models come from
    list_models(), spending so far from snapshot().usage.

    Runtime settings (model, maintenance model, budget, permissions, system prompt, work
    folder) apply live. Module settings (modules, the API key) are what module factories
    receive: they are saved at once and apply at the next start (restart())."""

    modules: Mapping[str, ModuleChoice]  # keyed by MODULE_KINDS
    model: str | None  # None before start() = the first model the Core lists
    maintenance_model: str | None  # None = the main model
    budget: Budget
    permissions: PermissionPolicy  # effective: clamped to any inherited ceiling
    system_prompt: str  # the user's own instructions, after Kaden's guidance; "" = none
    # The folder new conversations get (StartOptions.folder); None = the Tools have a fixed
    # one. Conversations keep theirs (ConversationInfo.folder).
    work_folder: str | None
    restart_needed: bool  # saved module settings differ from the running instance
    # The frontend restart() brings up: the chosen one, unless it cannot be shown from the
    # running one (a terminal frontend from a window frontend, a window frontend without a
    # display); then the running one, and the chosen one is used at the next launch of its
    # kind. None for a frontend from config.toml.
    restart_frontend: str | None
    # Set when the modules could not be built (no key yet, a module that is not installed,
    # bad options). Only settings and restart() work then; the frontend shows the settings
    # with this message so the user can fix it.
    startup_error: str | None = None
    # With startup_error: another process holds the data directory, so closing it, not
    # changing settings, is the fix.
    already_open: bool = False
    # Module settings: saved at once, started at the next start (one more Tools module).
    mcp_servers: Sequence[McpServer] = ()
    # What the user answered "always" or "never" to (a runtime setting, applied at once)
    permission_rules: Sequence[PermissionRule] = ()
    # Module settings: what the Tools module declares (ToolSetting), with the saved values.
    tool_settings: Sequence[ToolSetting] = ()


@dataclass(frozen=True, slots=True)
class SettingsUpdate:
    """A partial change: None leaves a setting as it is. maintenance_model "" clears it.
    budget replaces the whole budget. modules maps kinds to installed ids. api_key is stored
    for the chosen Core (modules["core"] in this update, else the saved choice) and never
    returned. mcp_servers, like modules and api_key, applies at the next start, and so does
    tool_settings: names the Tools module declares to values of the declared type (None:
    back to the default), merged into the saved ones."""

    modules: Mapping[str, str] | None = None
    api_key: str | None = None
    model: str | None = None
    maintenance_model: str | None = None
    budget: Budget | None = None
    permissions: PermissionPolicy | None = None
    system_prompt: str | None = None  # the user's instructions; "" clears them
    work_folder: str | None = None
    mcp_servers: Sequence[McpServer] | None = None  # replaces the whole list
    permission_rules: Sequence[PermissionRule] | None = None  # replaces the whole list
    tool_settings: Mapping[str, Any] | None = None


class Loosenable(Protocol):
    """What a change is weighed against: Settings, or the runtime's own configuration."""

    @property
    def budget(self) -> Budget: ...

    @property
    def permissions(self) -> PermissionPolicy: ...

    @property
    def permission_rules(self) -> Sequence[PermissionRule]: ...


@dataclass(frozen=True, slots=True)
class Loosening:
    """One way a change gives the agent more room: `setting` is a Budget field raised or
    removed (None: no limit), "permissions" made looser, or "permission_rules" with a
    "never" taken back (`before`: the rules taken back, `after`: None)."""

    setting: str
    before: Any
    after: Any


def loosened(current: Loosenable, update: SettingsUpdate) -> list[Loosening]:
    """What in `update` loosens `current`: the one rule for what a frontend must confirm
    with the user first (RuntimeAPI.update_settings) and the runtime logs. Each Budget
    limit raised or removed, in Budget's field order; a looser permission level; a "never"
    rule taken back."""
    found = []
    if update.budget is not None:
        for f in fields(Budget):
            old, new = getattr(current.budget, f.name), getattr(update.budget, f.name)
            if old is not None and (new is None or new > old):
                found.append(Loosening(f.name, old, new))
    if update.permissions is not None:
        order = list(PermissionPolicy)
        if order.index(update.permissions) > order.index(current.permissions):
            found.append(Loosening("permissions", current.permissions, update.permissions))
    if update.permission_rules is not None:
        kept = set(update.permission_rules)
        if taken := tuple(r for r in current.permission_rules
                          if not r.allow and r not in kept):
            found.append(Loosening("permission_rules", taken, None))
    return found


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """Everything a late-attaching frontend needs. Recovery order: subscribe to
    events(), take snapshot(), drop envelopes with seq <= snapshot.seq, load history()
    and de-duplicate by Message.id."""

    seq: int  # last event already reflected here
    state: AgentState
    conversation: ConversationInfo | None  # None before start()
    config: AgentConfig | None  # None before start()
    model: str | None
    usage: UsageSnapshot
    operations: Sequence[OperationInfo]  # every running call, foreground included
    queued_messages: Sequence[MessageQueued]
    duty_wake_at: float | None = None  # see DutyScheduled
    prompts: Sequence[Prompt] = ()  # what waits on the person (PromptOpened)
    plan_mode: bool = False  # see PlanModeChanged
    # The offered tools' titles by name (ToolSpec.title), from the latest listing: what
    # frontends name a step without a sentence by. ToolTitles says when they change; a
    # permission or proposal prompt's details carry its tool's as "title".
    tool_titles: Mapping[str, str] = field(default_factory=dict)
    tool_icons: Mapping[str, str] = field(default_factory=dict)  # ToolSpec.icon, likewise
    shown_tools: Mapping[str, str] = field(default_factory=dict)  # ToolSpec.shown_in,
    #   likewise: tool name -> the display it is shown in
    panels: Sequence[Panel] = ()  # the Tools modules' (Tools.panels, PanelsChanged)
    watches: Sequence[WatchInfo] = ()  # the open conversation's (WatchesChanged)


# Runtime events. TextDelta / ReasoningDelta / ToolCallDelta are reused from Core's stream.


@dataclass(frozen=True, slots=True)
class StateChanged:
    """Emitted on any change of (state, pending_ops), so frontends see the background
    count move while IDLE; consecutive StateChanged(IDLE) events are not separate cycles.
    pending_ops is the number of running calls, foreground and background."""

    state: AgentState
    pending_ops: int = 0


@dataclass(frozen=True, slots=True)
class MessageQueued:
    """A message of the user's, or a notice, accepted mid-cycle or while stopping;
    delivered at the next turn boundary (or starts the next cycle). The committed Message
    reuses message_id."""

    message_id: str
    text: str
    attachments: Sequence[Attachment] = ()  # what the user attached to it
    spoken: bool = False  # its reply is read aloud (RuntimeAPI.send)
    author: Author = Author.USER  # KADEN: a notice (RuntimeAPI.notify); LAUNCHER: for_user


@dataclass(frozen=True, slots=True)
class MessageCommitted:
    """Emitted for every message appended to the transcript, of any role."""

    message: Message
    stop: StopReason | None = None  # set on assistant messages


@dataclass(frozen=True, slots=True)
class ToolStarted:
    call: ToolCall


@dataclass(frozen=True, slots=True)
class ToolProgress:
    call_id: CallId
    text: str


@dataclass(frozen=True, slots=True)
class ToolBackgrounded:
    call_id: CallId


@dataclass(frozen=True, slots=True)
class ToolFinished:
    """Final outcome. For foreground calls it is emitted right after the turn's TOOL
    message is committed (backgrounding bounds that wait). Not always preceded by
    ToolStarted (refused calls). For a
    backgrounded call it fires at termination, not for the placeholder. Every refused
    call gets a ToolResult(REFUSED) and a ToolFinished. A late
    completion of an ABANDONED call fires it again for the log only; nothing is
    appended."""

    result: ToolResult
    duration_s: float


@dataclass(frozen=True, slots=True)
class ModelRetry:
    """A model attempt failed and will be retried. Frontends discard TextDelta,
    ReasoningDelta and ToolCallDelta received since the last MessageCommitted.
    `attempt` is the 1-based number of the attempt that failed."""

    attempt: int
    max_attempts: int
    delay_s: float
    error: str


@dataclass(frozen=True, slots=True)
class ModelSelected:
    model_id: str


@dataclass(frozen=True, slots=True)
class SettingsChanged:
    settings: Settings


@dataclass(frozen=True, slots=True)
class ConversationUpdated:
    """A conversation's metadata changed: title (by the user or an automatic title) or
    archived. Emitted for any conversation, open or not."""

    info: ConversationInfo


@dataclass(frozen=True, slots=True)
class ConversationDeleted:
    conversation_id: ConversationId


@dataclass(frozen=True, slots=True)
class MemoriesChanged:
    """Long-term memory notes were added, edited or deleted; re-read notes(). `saved` names
    the notes Memory saved on its own after an answer, for frontends to mention ("Memory
    updated"); it is empty for changes the user or a tool made."""

    saved: Sequence[str] = ()

@dataclass(frozen=True, slots=True)
class DutyScheduled:
    """When the open conversation's agent is next woken by itself (Unix time): by its life,
    or without one for a step of its plan that falls due. None: it is not, because the
    agent is working, nothing is due, or the life is paused (Stop, a failure) until a
    person sends a message or activates it."""

    wake_at: float | None


@dataclass(frozen=True, slots=True)
class PromptOpened:
    """Something now waits on the person (RuntimeSnapshot.prompts); answer it with
    RuntimeAPI.respond."""

    prompt: Prompt


@dataclass(frozen=True, slots=True)
class PromptClosed:
    """The prompt is settled: the person's reply, or None when it ended unanswered (Stop,
    a withdrawn proposal, another conversation opened)."""

    prompt_id: str
    reply: Any


@dataclass(frozen=True, slots=True)
class PanelsChanged:
    """The Tools modules' panels changed (RuntimeSnapshot.panels): all of them, in module
    order."""

    panels: Sequence[Panel]


@dataclass(frozen=True, slots=True)
class WatchInfo:
    """A standing watch of the open conversation (ToolSpec.watch), for frontends to show."""

    id: str  # w1, w2, ...: what the agent's TaskStop takes
    tool: str  # its tool's name
    about: str | None  # what the call said it watches (Monitor's description)
    kept: bool  # a Tools module keeps it (Tools.standing_watches): not the user's to stop
    fired: int  # times it fired since this runtime started
    last_fired_at: float | None  # when it last did, since then


@dataclass(frozen=True, slots=True)
class WatchesChanged:
    """The open conversation's watches changed (RuntimeSnapshot.watches): one started,
    ended or fired, or another conversation opened. All of them, oldest first."""

    watches: Sequence[WatchInfo]


@dataclass(frozen=True, slots=True)
class ToolTitles:
    """The offered tools' titles, icons or displays changed (RuntimeSnapshot.tool_titles,
    tool_icons, shown_tools): a listing found a tool server's tools, at a request or soon
    after a conversation opened (a server may take a while to start). All whole."""

    titles: Mapping[str, str]
    icons: Mapping[str, str] = field(default_factory=dict)
    shown: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PlanModeChanged:
    """Plan mode turned on or off for the open conversation (set_plan_mode, EnterPlanMode,
    an approved plan). In it only read-only calls and PLAN_MODE_TOOLS run; the others are
    refused."""

    on: bool


@dataclass(frozen=True, slots=True)
class MaintenanceStarted:
    """Emitted when Memory first uses inference during maintain()."""

    conversation_id: ConversationId


@dataclass(frozen=True, slots=True)
class MaintenanceFinished:
    conversation_id: ConversationId


@dataclass(frozen=True, slots=True)
class CompactionStarted:
    """Memory started summarizing older messages of the conversation (a Completion call
    with compacting=True)."""

    conversation_id: ConversationId


@dataclass(frozen=True, slots=True)
class CompactionFinished:
    """Follows CompactionStarted when maintain returns. compacted: maintain succeeded, said
    it acted, and the summary it asked for was not empty."""

    conversation_id: ConversationId
    compacted: bool


@dataclass(frozen=True, slots=True)
class StopStalled:
    """Stop requested but these calls didn't confirm cancellation within the grace
    period; they are abandoned and the agent moves on to STOPPED. A single call
    abandoned through cancel_operation is reported by ToolFinished(ABANDONED) only."""

    call_ids: Sequence[CallId]


@dataclass(frozen=True, slots=True)
class UsageUpdated:
    """Emitted after each charge and each tool-call reservation; elapsed time alone does
    not trigger one."""

    snapshot: UsageSnapshot


@dataclass(frozen=True, slots=True)
class Failure:
    kind: FailureKind
    message: str


@dataclass(frozen=True, slots=True)
class ShuttingDown:
    reason: str


type RuntimeEvent = (
    StateChanged
    | TextDelta
    | ReasoningDelta
    | ToolCallDelta
    | MessageQueued
    | MessageCommitted
    | ToolStarted
    | ToolProgress
    | ToolBackgrounded
    | ToolFinished
    | ToolTitles
    | PanelsChanged
    | WatchesChanged
    | ModelRetry
    | ModelSelected
    | SettingsChanged
    | ConversationUpdated
    | ConversationDeleted
    | MemoriesChanged
    | DutyScheduled
    | PromptOpened
    | PromptClosed
    | PlanModeChanged
    | MaintenanceStarted
    | MaintenanceFinished
    | CompactionStarted
    | CompactionFinished
    | StopStalled
    | UsageUpdated
    | Failure
    | ShuttingDown
)


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    """seq is gapless per instance. Subscriber queues are bounded and drop the oldest
    envelope on overflow; a jump in seq tells the subscriber to recover."""

    seq: int
    event: RuntimeEvent


class RuntimeAPI(Protocol):
    """What a Frontend can do. Implemented by the runtime, never by modules.

    Commands by state ("-" raises RuntimeStateError with its Refusal, "q" queues, "ok"
    allowed):

                        start  send  activate  stop   select_model
      not started       ok     -     -         no-op  ok
      IDLE              ok*    ok    ok**      no-op  ok
      THINKING/TOOLS*4  -      q     -         ok     ok
      AWAITING_PERM.    -      q     -         ok     ok
      STOPPING          -      q     -         no-op  ok
      STOPPED           ok*    ok    ok        no-op  ok
      FAILED            ok*    ok    ok***     no-op  ok

      *   only with no outstanding operations. One agent per process.
      **  this also drops a pending wake-up.
      *** not while FAILED because a hard budget is exhausted (send raises there too).
      *4  and FINISHING.

    notify follows send's column.

    respond is valid in any state while its prompt is open, and first-wins; an unknown or
    already-settled id raises RuntimeStateError. While a prompt that takes words is open,
    send (without files) answers it in the person's words: their message follows its
    result. set_plan_mode is valid
    in any state with a conversation open (NOT_STARTED raises). cancel_operation is valid in any state while the call is running
    and raises RuntimeStateError otherwise. suggest is valid in any state with a
    conversation open.
    stop is a no-op in IDLE, STOPPED and FAILED unless operations are outstanding, in
    which case it performs a full Stop.

    Conversation and memory management (rename_conversation, archive_conversation,
    delete_conversation, notes, save_note, delete_note) is allowed in any state.
    Changes apply from the next turn or assemble. Each emits ConversationUpdated,
    ConversationDeleted or MemoriesChanged and is logged without any text. The memory
    commands raise NotImplementedError ("this memory module cannot ...") when the Memory
    module does not support them; frontends then hide those controls.

    start() leaves the agent IDLE. A resumed conversation has no pending
    wake-up, so it never runs before the user sends a message, activates it or a step of
    its plan still ahead falls due; one with a life (Duty) is woken again on its schedule. The
    runtime is built holding the data dir lock, taken before any module is built and held
    until shutdown; where another process holds it (InstanceLockedError), the frontend
    runs on a runtime that only shows why. send() in IDLE authorizes a
    cycle and returns at once (the state is THINKING on return, so a second send
    queues); the message is appended at the start of that cycle, so it never lands
    between an assistant message and its TOOL message. Background results that arrive
    while FAILED are appended immediately but do not wake the agent. After ShuttingDown
    nothing more is appended or emitted: a late completion of an abandoned call is
    dropped.
    """

    # Observation

    def events(self) -> AsyncIterator[EventEnvelope]:
        """Independent subscription, registered when this method is called (not on the
        first __anext__). Deltas are not replayed; see RuntimeSnapshot for the recovery
        order. The stream ends after ShuttingDown."""

    def snapshot(self) -> RuntimeSnapshot: ...
    async def list_models(self) -> Sequence[ModelInfo]: ...
    async def list_tools(self) -> Sequence[ToolSpec]: ...
    async def list_conversations(
        self, *, include_archived: bool = False
    ) -> Sequence[ConversationInfo]: ...
    async def history(
        self,
        conversation_id: ConversationId,
        *,
        before: str | None = None,
        limit: int | None = None,
    ) -> Sequence[Message]: ...
    async def search_archive(
        self,
        query: str,
        *,
        conversation_id: ConversationId | None = None,
        limit: int = 10,
    ) -> Sequence[ArchiveHit]:
        """conversation_id None searches every conversation, archived ones included."""

    async def inspect_memory(self, conversation_id: ConversationId) -> MemoryView | None: ...
    async def notes(self) -> Sequence[MemoryNote]:
        """The open conversation's long-term memory (Memory.notes, its work folder)."""

    async def skills(self) -> Sequence[Skill]:
        """The skills the open conversation has, by name; without one, those of no
        project. A frontend with commands of its own sends /name as a message when name
        is one of them."""

    # Control

    async def start(self, options: StartOptions) -> ConversationInfo: ...

    async def select_model(self, model_id: str) -> None:
        """Validated against list_models(); ValueError if unknown. Applies from the next
        inference and emits ModelSelected."""

    async def settings(self) -> Settings: ...

    async def update_settings(self, update: SettingsUpdate) -> Settings:
        """Validate and apply a partial change, save it to <data dir>/settings.toml and
        emit SettingsChanged (and ModelSelected when the model changes). Nothing is applied
        if any part is invalid (ValueError).

        Model, maintenance model, budget, permissions and system prompt apply in any state,
        from the next inference; the work folder from the next new conversation.
        Permissions are clamped to any inherited ceiling. Module settings (modules,
        api_key, mcp_servers) are saved in any state and build nothing:
        they apply at the next start. A Core change also clears the saved model and
        maintenance model, so the new Core starts on its first model. Keys go to the OS
        keychain under key_name, never to a file.

        Frontends must ask the user to confirm before loosening permissions or raising a
        budget limit: what `loosened` names. A Memory change makes another archive current, so the conversations
        of the old one are not shown after the restart; frontends meant for non-technical
        users do not offer it. Every change is written to the event log,
        without key values."""

    async def restart(self) -> None:
        """Shut down as on quit, then start again with the saved settings and the frontend
        Settings.restart_frontend names, reopening the open conversation unless the Memory
        module changes. The event stream ends, so the frontend's run() returns."""

    async def send(self, text: str, files: Sequence[str] = (), *,
                   spoken: bool = False, for_user: Sequence[str] | None = None) -> None:
        """Submit a user message and authorize a cycle. While a cycle runs or the agent
        is stopping, the message is queued (MessageQueued) and delivered at the next
        turn boundary, or at the start of the cycle that follows this one.

        `for_user`, given, makes it the message of the agent that launched this instance
        (Author.LAUNCHER): a parent's task or follow-up, which is not the user's words.
        It lists what the user wrote in the launcher's conversation, newest last; from
        its delivery until the next such message, the automatic permission review counts
        those, with what the user writes in this conversation itself. Kept for the
        process only.

        `files` are paths of files the user attached. A Tools module reads each into a
        block of the message (Tools.attach): with the built-in one, an image (PNG, JPEG,
        GIF, WebP, up to 5 MB) becomes an Image, a PDF (up to 20 MB and 600 pages) a
        Document, a file that reads as text (up to 200 kB) or a Word, Excel or PowerPoint
        file a File with its content, any other a File without. ValueError for one that
        cannot be read; nothing is sent then. `text` may
        be empty when there are files.

        `spoken`: the user hears the reply read aloud, whether they said this or typed
        it, kept as Message.spoken. When it differs from the message the user
        wrote before, the runtime puts a hidden notice after this one that tells the
        agent, so that it answers in a way that can be listened to; the system prompt
        does not change."""

    async def notify(self, text: str) -> None:
        """Write a notice into the conversation as Kaden, for the model: something that
        happened outside it which the agent should know (a sub-session's report to its
        parent). Queued and delivered as send's message is, and authorizes a cycle the
        same way; stored with Author.KADEN, so nothing takes it for the user's words."""

    async def compact(self, focus: str = "") -> None:
        """Compact the conversation now, as Claude Code's /compact: Memory summarizes what
        its next compaction would (ContextRequest.compact), its summary keeping `focus`, the
        user's words on what to keep. While IDLE, STOPPED or FAILED, in a conversation with
        messages (else RuntimeStateError); a due idle pass is ended first. No turn follows,
        nothing is said. Returns once Memory is done; CompactionStarted and
        CompactionFinished show it as any compaction."""

    async def activate(self) -> None:
        """User-initiated cycle with no new message. If the transcript is empty or its
        newest message is an assistant message, the runtime first appends a short notice
        of its own as a USER message, so requests never end on an assistant message."""

    async def stop(self) -> None:
        """Idempotent; returns immediately. Cancels inference, maintenance and running
        calls, denies pending prompts, blocks wake-ups. After the grace period, calls
        that did not confirm cancellation are abandoned (StopStalled) and the state
        becomes STOPPED. Partial assistant text already streamed is committed (text
        only); reasoning and incomplete tool calls are dropped."""

    async def cancel_operation(self, call_id: CallId) -> None:
        """User-initiated cancel of one running call, with Stop's grace and abandon rules."""

    async def suggest(self) -> str:
        """The maintenance model's guess at the user's next message in the open
        conversation, from its last messages: one line, or "" when it has none worth
        offering or the budget is spent. Counted as maintenance; changes nothing in the
        conversation. Raises RuntimeStateError (NOT_STARTED) before start()."""

    async def rename_conversation(self, conversation_id: ConversationId, title: str) -> None:
        """An empty (or whitespace-only) title clears it, so an automatic title follows."""

    async def archive_conversation(
        self, conversation_id: ConversationId, archived: bool
    ) -> None:
        """Hide (or show again) a conversation in list_conversations() and
        recall(scope="all"). The open conversation stays open."""

    async def delete_conversation(self, conversation_id: ConversationId) -> None:
        """Erase a conversation for good (see Memory.delete_conversation).
        RuntimeStateError for the open conversation; switch away first. Frontends must
        ask the user to confirm and say it cannot be undone."""

    async def save_note(self, title: str, description: str, text: str, *,
                        note_id: str | None = None) -> MemoryNote:
        """Write a note as the user (see Memory.save_note)."""

    async def delete_note(self, note_id: str) -> None:
        """Erase the note with its revisions. The messages it came from stay until their
        conversation is deleted."""

    async def set_duty(self, duty: Duty | None) -> None:
        """Give the open conversation a life, change it, or end it (None); the plan stays.
        Allowed in any state after start(); a change during a cycle applies when it ends.
        Turning a life on in IDLE, STOPPED or FAILED (not by budget) starts a cycle.
        ValueError for an empty instruction or intervals that are not 0 < min <= max; a
        life needs no cost limit. Emits ConversationUpdated."""

    async def set_plan(self, plan: Sequence[PlanItem]) -> None:
        """Replace the open conversation's plan as the user. Emits ConversationUpdated."""

    async def respond(self, prompt_id: str, reply: Any) -> None:
        """Answer a prompt (Prompt, PromptKind gives the reply's shape); first answer wins.
        RuntimeStateError when it is not open, ValueError for a reply its kind does not
        take. Emits PromptClosed. A plan approved with `permissions` changes the permission
        setting first, as update_settings would (clamped to any ceiling), and ends plan
        mode; one sent back keeps it."""

    async def set_plan_mode(self, on: bool) -> None:
        """Turn plan mode on or off for the open conversation; another conversation opened
        starts without it. Turning it off while a plan waits approves the plan. Emits
        PlanModeChanged when it changes."""


# What a frontend can show of an agent's tool calls (ToolSpec.shown_in, FrontendInfo.shows).
DISPLAYS = ("expression", "board")


@dataclass(frozen=True, slots=True)
class FrontendInfo:
    name: str
    # False -> the runtime puts no prompt before the person instead of blocking on an
    # absent user: calls that would ask for permission are refused (see PermissionPolicy),
    # AskUserQuestion and ExitPlanMode are answered as unanswerable at once, and proposals
    # (propose, a wrap_up option with a call) are refused.
    interactive_permissions: bool = True
    # "terminal" (run by kaden in a terminal) or "window" (run by the window launcher,
    # which a double-clicked app starts; it needs a display).
    kind: str = "terminal"
    # The DISPLAYS it has: tools shown in another (ToolSpec.shown_in) are not offered.
    shows: Sequence[str] = ()


class Frontend(abc.ABC):
    """Owns the UI. Its factory may carry `event_loop`: a callable that runs a coroutine to
    completion on the loop the frontend needs (a GUI toolkit's, for example), as asyncio.run
    does, which is the default. Launchers run each frontend that way and know no toolkit;
    after a Restart to a frontend that names another loop, the next instance runs on that
    one. Launchers may pass these factory options: start (true: start right away),
    conversation_id, model; a frontend ignores the ones it does not use."""

    @property
    @abc.abstractmethod
    def info(self) -> FrontendInfo: ...

    @abc.abstractmethod
    async def run(self, runtime: RuntimeAPI) -> None:
        """Return when the user quits; the runtime then shuts the instance down. Running
        calls end as by Stop: CANCELLED when confirmed within the grace period, ABANDONED
        otherwise; only a crash produces INTERRUPTED."""

    def tools(self) -> Sequence[Tools]:
        """Optional: Tools modules the frontend runs, such as those only an interface can
        host (kaden.frontends.sessions). Asked for once, before the runtime is built; they
        are offered after every other module's and closed with them."""
        return ()

    async def aclose(self) -> None:
        pass