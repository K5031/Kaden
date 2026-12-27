"""What every frontend shows the same way, independent of its toolkit: how steps read
(their sentence and input, past tense, results, folded groups), permission and settings
texts, restart notices and formatting. The loosening check is here too, so the rule that
loosening needs the user's confirmation (api.py update_settings) has one implementation."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from kaden.api import (
    DESCRIPTION_ARG,
    PLAN_STATUS,
    SUGGESTION_TOOLS,
    AgentState,
    Author,
    Document,
    Duty,
    File,
    Image,
    McpServer,
    Message,
    MessageQueued,
    ModelInfo,
    ModuleChoice,
    OperationResult,
    PermissionPolicy,
    PlanItem,
    PlanStatus,
    Prompt,
    ServerToolUse,
    Settings,
    SettingsUpdate,
    Text,
    ToolCall,
    ToolResult,
    ToolStatus,
    loosened,
)

PERMISSION_LABELS = {
    PermissionPolicy.AUTO: "Decide automatically, ask me in chat when unsure",
    PermissionPolicy.ALLOW_WORKSPACE: "Work freely in the work folder, ask before anything else",
    PermissionPolicy.ALLOW_READ_ONLY: "Read freely, ask before changes",
    PermissionPolicy.ASK: "Ask me before every action",
    PermissionPolicy.DENY: "Never run tools",
}


@dataclass(frozen=True, slots=True)
class Card:
    """What a SUGGESTION_TOOLS call shows under the answer. `action` is the index of the
    option that runs a call: the card's PROPOSAL prompt, with id `call_id`, while it is open."""

    call_id: str
    recap: str
    question: str
    options: tuple[str, ...]
    action: int | None

    def runs(self, index: int, pending: Container[str]) -> bool:
        """Whether choosing option `index` approves its call rather than sending its label."""
        return index == self.action and self.call_id in pending


def card_of(call: ToolCall) -> Card | None:
    """The card a call shows, or None."""
    args = call.arguments

    def text(key: str) -> str:
        value = args.get(key)
        return value if isinstance(value, str) else ""

    if call.name not in SUGGESTION_TOOLS:
        return None
    raw = [o for o in args.get("options") or ()
           if isinstance(o, dict) and isinstance(o.get("label"), str) and o["label"]]
    options = tuple(o["label"] for o in raw)
    action = next((i for i, o in enumerate(raw) if "call" in o), None)
    if not options:
        return None
    return Card(call.id, text("recap"), text("question"), options, action)


def notice_of(message: Message | MessageQueued) -> str | None:
    """What a message Kaden wrote for the model (api.Author.KADEN) says, to show as a
    notice; None for any other message, "" for one that shows nothing (Message.hidden, or
    one without text: background outcomes)."""
    if message.author is not Author.KADEN:
        return None
    if isinstance(message, MessageQueued):
        return message.text.strip()
    if message.hidden:
        return ""
    return "".join(b.text for b in message.blocks if isinstance(b, Text)).strip()


def proposal_parts(proposal: Prompt) -> tuple[str, str]:
    """A PROPOSAL prompt for its card: the headline ("Kaden proposes: …") and the call's
    other arguments."""
    call = proposal.call
    if call is None:
        return f"Kaden proposes: {proposal.text}", ""
    headline, detail = call_parts(call.arguments)
    if call.name == "Agent":
        headline = headline or (
            f"Start a subagent: {call.arguments.get('description') or call.arguments.get('prompt')}")
        detail = ""
    headline = headline or tool_sentence(call.name, call.arguments,
                                         proposal.details.get("title"))
    return f"Kaden proposes: {headline}", detail


PERMISSION_SHORT = {  # for a picker: a word or two
    PermissionPolicy.AUTO: "Auto",
    PermissionPolicy.ALLOW_WORKSPACE: "Work folder",
    PermissionPolicy.ALLOW_READ_ONLY: "Read only",
    PermissionPolicy.ASK: "Ask first",
    PermissionPolicy.DENY: "No tools",
}


def request_note(request: Prompt) -> str:
    """What a call that asks for permission (a PERMISSION prompt) does, and why it asks."""
    details = request.details
    read_only, reason = bool(details.get("read_only")), details.get("reason")
    if details.get("confined"):
        note = ("It only reads, inside the work folder." if read_only
                else "It may change things inside the work folder.")
    else:
        note = ("It only reads, but can reach outside the work folder." if read_only
                else "It may change things, and can reach outside the work folder.")
    return f"{note} Why it asks: {reason}" if reason else note


# Verbs a step description starts with, as the model writes them (imperative), and their
# past tense. A sentence starting with any other word is shown as written.
_IRREGULAR = {
    "build": "built", "buy": "bought", "choose": "chose", "do": "did", "draw": "drew",
    "find": "found", "forget": "forgot", "get": "got", "give": "gave", "go": "went", "keep": "kept",
    "leave": "left", "make": "made", "put": "put", "read": "read", "rerun": "reran",
    "run": "ran", "see": "saw", "send": "sent", "set": "set", "show": "showed",
    "take": "took", "tell": "told", "think": "thought", "undo": "undid",
    "understand": "understood", "write": "wrote", "rewrite": "rewrote", "split": "split",
    "backup": "backed up",
}
_DOUBLED = {"stop": "stopped", "plan": "planned", "drop": "dropped", "commit": "committed",
            "submit": "submitted", "ship": "shipped", "zip": "zipped", "unzip": "unzipped",
            "tag": "tagged", "log": "logged", "pin": "pinned", "map": "mapped",
            "debug": "debugged", "scan": "scanned", "trim": "trimmed", "grep": "grepped",
            "format": "formatted"}
_REGULAR = frozenset({
    "message", "add", "analyse", "analyze", "append", "apply", "archive", "ask", "back",
    "calculate", "cancel", "change", "check", "clean", "clear", "clone", "close", "collect",
    "combine", "compare", "compile", "compress", "configure", "confirm", "convert", "copy",
    "count", "crawl", "create", "decrypt", "delete", "deploy", "describe", "disable",
    "download", "draft", "edit", "enable", "encrypt", "estimate", "execute", "explain",
    "export", "extract", "fetch", "fill", "filter", "fix", "gather", "generate",
    "inspect", "install", "launch", "list", "load", "locate", "look", "merge", "move",
    "name", "open", "organise", "organize", "parse", "paste", "patch", "pause", "ping", "play",
    "prepare", "print", "process", "pull", "push", "query", "remember", "remove", "rename",
    "render", "reorganise", "reorganize", "replace", "reply", "report", "request", "research",
    "resize", "restart", "restore", "retry", "review", "save", "schedule", "scrape",
    "search", "select", "sort", "start", "summarise", "summarize", "sync", "test",
    "track", "transcribe", "translate", "try", "type", "update", "upgrade", "upload",
    "use", "validate", "verify", "view", "visit", "wait", "watch",
})


def past_tense(sentence: str) -> str:
    """A finished step's description: its first word in the past tense when it is a verb
    Kaden knows ("Search the web" -> "Searched the web"), else the sentence as written."""
    first, _, rest = sentence.partition(" ")
    verb = first.lower()
    if verb in _IRREGULAR:
        past = _IRREGULAR[verb]
    elif verb in _DOUBLED:
        past = _DOUBLED[verb]
    elif verb in _REGULAR:
        if verb.endswith("e"):
            past = verb + "d"
        elif verb.endswith("y") and verb[-2:-1] not in ("a", "e", "o", "u"):
            past = verb[:-1] + "ied"
        else:
            past = verb + "ed"
    else:
        return sentence
    if first[:1].isupper():
        past = past[0].upper() + past[1:]
    return f"{past} {rest}" if rest else past


RESULT_LABELS = {  # how a step ended, in words
    ToolStatus.OK: "done",
    ToolStatus.ERROR: "failed",
    ToolStatus.REFUSED: "declined",
    ToolStatus.CANCELLED: "cancelled",
    ToolStatus.TIMED_OUT: "timed out",
    ToolStatus.ABANDONED: "abandoned, may still be running",
    ToolStatus.INTERRUPTED: "interrupted",
}


def step_problems(labels: Iterable[str]) -> str:
    """'2 failed, 1 declined' from each step's problem label ('' for a step that went fine)."""
    counts = Counter(label for label in labels if label)
    return ", ".join(f"{n} {label}" for label, n in counts.items())


def duration(seconds: float) -> str:
    """"4s", "1m 5s"."""
    minutes, rest = divmod(max(1, round(seconds)), 60)
    return f"{minutes}m {rest}s" if minutes else f"{rest}s"


def group_title(steps: Sequence[tuple[str, str, str | None]]) -> tuple[str, str, int | None]:
    """A folded group of steps, each (sentence, problem, state while under way or None):
    the title, the state beside it, and the index of the step under way. That is the
    latest step under way; else, as Claude shows a finished run, the last step's sentence,
    with the problems counted."""
    active = next((i for i in range(len(steps) - 1, -1, -1) if steps[i][2] is not None), None)
    if active is not None:
        sentence, _, state = steps[active]
        return sentence, state or "", active
    return steps[-1][0], step_problems(problem for _, problem, _ in steps), None


def _file(path: Any) -> str:
    return Path(path).name or str(path) if isinstance(path, str) and path else "a file"


def _quoted(value: Any) -> str:
    return f"“{value}”" if isinstance(value, str) and value else ""


def _host(url: Any) -> str:
    return (urlsplit(url).hostname or url) if isinstance(url, str) and url else "a page"


# What a call of each of Claude Code's tools does, in words, as Claude shows it: while its
# input still arrives (the first), and from its arguments once they have.
_PHRASES: dict[str, tuple[str, Callable[[Mapping[str, Any]], str]]] = {
    "Bash": ("Run a command", lambda a: "Run a command"),
    "Read": ("Read a file", lambda a: f"Read {_file(a.get('file_path'))}"),
    "Write": ("Write a file", lambda a: f"Write {_file(a.get('file_path'))}"),
    "Edit": ("Edit a file", lambda a: f"Edit {_file(a.get('file_path'))}"),
    "NotebookEdit": ("Edit a notebook", lambda a: f"Edit {_file(a.get('notebook_path'))}"),
    "Glob": ("Find files", lambda a: f"Find files matching {a.get('pattern') or '*'}"),
    "Grep": ("Search files", lambda a: f"Search for {_quoted(a.get('pattern')) or 'text'}"
             + (f" in {a['path']}" if isinstance(a.get("path"), str) and a["path"] else "")),
    "WebSearch": ("Search the web", lambda a: "Search the web" + (
        f" for {_quoted(a.get('query'))}" if a.get("query") else "")),
    "WebFetch": ("Fetch a page", lambda a: f"Fetch {_host(a.get('url'))}"),
    "Agent": ("Start a subagent", lambda a: "Start a subagent" + (
        f": {a['description']}" if isinstance(a.get("description"), str) else "")),
    "Monitor": ("Start a watch", lambda a: "Start a watch" + (
        f": {a['description']}" if isinstance(a.get("description"), str) else "")),
    "SendMessage": ("Message a subagent", lambda a: "Message a subagent"),
    "TaskOutput": ("Check a background task", lambda a: "Check a background task"),
    "TaskStop": ("Stop a background task", lambda a: "Stop a background task"),
    "Skill": ("Load a skill", lambda a: f"Load the {a.get('skill') or 'a'} skill"),
    "ToolSearch": ("Load tools", lambda a: "Load tools"),
    "AskUserQuestion": ("Ask you", lambda a: "Ask you"),
    "EnterPlanMode": ("Enter plan mode", lambda a: "Enter plan mode"),
    "ExitPlanMode": ("Present the plan", lambda a: "Present the plan"),
    "TodoWrite": ("Update the plan", lambda a: "Update the plan"),
    "screenshot": ("Look at the screen", lambda a: "Look at the screen"),
    "recall": ("Search earlier conversations", lambda a: "Search earlier conversations"
               + (f" for {_quoted(a.get('query'))}" if a.get("query") else "")),
    "read_around": ("Read an earlier conversation", lambda a: "Read an earlier conversation"),
    "memory": ("Check memory", lambda a: "Check memory"),
}


def tool_sentence(name: str, arguments: Mapping[str, Any] | None,
                  title: str | None = None) -> str:
    """What a call does, in words, as Claude shows a step: from its arguments, or from its
    name alone while they still arrive (None). A tool without a phrase here is its
    `title` (ToolSpec.title) where it has one; else a tool server's tool is its server and
    name ("Github: create issue"), and any other tool "Use <name>"."""
    if name in _PHRASES:
        arriving, done = _PHRASES[name]
        return arriving if arguments is None else done(arguments)
    if title:
        return title
    if name.startswith("mcp__") and name.count("__") >= 2:
        _, server, tool = name.split("__", 2)
        return f"{server.replace('_', ' ').capitalize()}: {tool.replace('_', ' ')}"
    return f"Use {name}"


def prompt_summary(prompt: Prompt) -> str:
    """What a waiting prompt asks, in one line, for a notification: a call as its card
    names it, with its one argument where it has one (a command)."""
    if prompt.call is None:
        return (prompt.text.strip().splitlines() or [""])[0][:120]
    headline, detail = call_parts(prompt.call.arguments)
    headline = headline or tool_sentence(prompt.call.name, prompt.call.arguments,
                                         prompt.details.get("title"))
    if detail and "\n" not in detail:
        return f"{headline}: {detail[:80]}"
    return headline


def call_parts(arguments: Any) -> tuple[str | None, str]:
    """A tool call for display: the plain-language description the model gave it
    (api.DESCRIPTION_ARG), if any, and the rest of its arguments: a single text argument as
    it is, several as "name: value" lines. Arguments still streaming (a string) are shown
    as they are."""
    if not isinstance(arguments, dict):
        return None, str(arguments)
    rest = {k: v for k, v in arguments.items() if k != DESCRIPTION_ARG}
    description = arguments.get(DESCRIPTION_ARG)
    headline = description.strip() if isinstance(description, str) else ""
    if len(rest) == 1 and isinstance(only := next(iter(rest.values())), str):
        detail = only  # a command, a fact to remember, a search query, a path
    else:
        detail = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v)}"
                            for k, v in rest.items())
    return headline or None, detail


def folder_path(folder: str) -> str:
    """A folder for display, with the home folder as ~."""
    path, home = Path(folder), Path.home()
    return f"~/{path.relative_to(home)}" if path.is_relative_to(home) and path != home else (
        "~" if path == home else folder)


def money(value: float) -> str:
    return f"${value:g}" if value == int(value) else f"${value:.2f}"


def dollars(value: float | None) -> str:
    return "no spending limit" if value is None else money(value)


def model_label(model: ModelInfo) -> str:
    if model.input_usd_per_mtok is None or model.output_usd_per_mtok is None:
        return model.name
    return (f"{model.name}  ({money(model.input_usd_per_mtok)} in / "
            f"{money(model.output_usd_per_mtok)} out per million tokens)")


# A Budget field's name, as it reads, and how its value does.
_LIMITS: dict[str, tuple[str, Callable[[Any], str]]] = {
    "max_tokens": ("token limit", lambda v: f"{v:,}"),
    "max_cost_usd": ("spending limit", lambda v: money(v)),
    "max_duration_s": ("time limit", lambda v: _duration(v)),
    "max_tool_calls": ("tool call limit", lambda v: f"{v:,}"),
    "max_cost_usd_per_day": ("daily amount", lambda v: money(v)),
}


def _duration(seconds: float) -> str:
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{seconds / 3600:g} h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds / 60:g} min"
    return f"{seconds:g} s"


def loosening(current: Settings, update: SettingsUpdate) -> list[str]:
    """What in `update` loosens `current` (api.loosened, the one rule), each as a phrase
    completing "This change …"; empty when nothing needs confirming."""
    reasons = []
    for item in loosened(current, update):
        if item.setting in _LIMITS:
            label, shown = _LIMITS[item.setting]
            reasons.append(f"raises the {label} from {shown(item.before)} to "
                           f"{shown(item.after)}" if item.after is not None else
                           f"removes the {shown(item.before)} {label}")
        elif item.setting == "permissions":
            reasons.append("lets the agent do more without asking: "
                           + PERMISSION_LABELS[item.after].lower())
        elif item.setting == "permission_rules":
            reasons.append("asks again about what you said never to: "
                           + ", ".join(str(rule) for rule in item.before))
    return reasons


# The modules a settings screen lets the user choose. Memory is chosen in config.toml
# only: another Memory module is another archive, so a choice in the app would hide every
# conversation. The interface is not among them: every launcher opens Air unless another
# frontend is saved, which Air's own settings choose (frontends/air/settings.py).
MODULE_LABELS = {"core": "AI provider", "tools": "Tools"}
COMPACTING = "Compacting conversation…"
COMPACTED = "Conversation compacted"
AT_RESTART = "Changes to the AI provider, API key and modules take effect after a restart."


def module_options(choice: ModuleChoice) -> list[tuple[str, str]]:
    """(label, id) for a module list; a Core says whether its key is saved."""
    options = []
    for m in choice.installed:
        key = "" if m.key_name is None else "  (key saved)" if m.has_key else "  (no key yet)"
        options.append((m.name + key, m.id))
    if choice.chosen is not None and choice.chosen not in {m.id for m in choice.installed}:
        options.append((f"{choice.chosen}  (not installed)", choice.chosen))
    return options


def asks_for_key(choice: ModuleChoice, module_id: str | None) -> bool:
    """Whether the Core `module_id` takes a key (a local model takes none)."""
    return next((m.key_name is not None for m in choice.installed if m.id == module_id), True)


def module_name(choice: ModuleChoice, module_id: str | None) -> str:
    return next((m.name for m in choice.installed if m.id == module_id), module_id or "custom")


def delete_details(is_open: bool, sub_sessions: int = 0) -> str:
    """What deleting a conversation does, for its confirmation."""
    details = ("This permanently deletes the conversation. What Kaden remembered from it "
               "stays in Memory.")
    if sub_sessions == 1:
        details += " Its sub-session stops and is deleted too."
    elif sub_sessions:
        details += f" Its {sub_sessions} sub-sessions stop and are deleted too."
    return details + (" A new chat will open." if is_open else "")


def needs_restart(update: SettingsUpdate) -> bool:
    """Whether `update` holds module settings (modules, the key, MCP servers, tool
    settings), which apply at the next start."""
    return (bool(update.modules) or update.api_key is not None
            or update.mcp_servers is not None or bool(update.tool_settings))


def restart_notice(settings: Settings) -> str | None:
    """What waits for a restart, for a line next to Restart now; None when nothing does."""
    if settings.startup_error is not None:
        if settings.already_open:
            return "Close the other Kaden window, then press Restart now."
        return "Fix the settings above, then press Restart now."
    if not settings.restart_needed:
        return None
    frontend = settings.modules["frontend"]
    notice = "Your changes take effect after a restart."
    if frontend.chosen is not None and frontend.chosen != settings.restart_frontend:
        kind = next((m.kind for m in frontend.installed if m.id == frontend.chosen), None)
        where = ("the next time you start Kaden on a computer with a display"
                 if kind == "window" else "the next time you run kaden in a terminal")
        notice = f"{module_name(frontend, frontend.chosen)} will be used {where}. " + notice
    elif settings.restart_frontend != frontend.running:
        notice += (f" Restart now to switch to "
                   f"{module_name(frontend, settings.restart_frontend)}.")
    return notice


MCP_WARNING = ("An MCP server is someone else's program running with your permissions: add "
               "only servers you trust.")
MCP_VARIABLES_HINT = ("One per line, NAME=value. Kept in your keychain; leave a value empty "
                      "to keep it.")


def mcp_server(name: str, target: str, variables: str) -> McpServer:
    """A server from what the user typed: a URL (http or https) or else a command, and its
    variables as NAME=value lines. The runtime checks the rest."""
    env = {}
    for line in variables.splitlines():
        if not line.strip():
            continue
        variable, sep, value = line.partition("=")
        if not sep:
            raise ValueError(f"write each variable as NAME=value: {line.strip()!r}")
        env[variable.strip()] = value.strip()
    target = target.strip()
    if target.startswith(("http://", "https://")):
        return McpServer(name.strip(), url=target, env=env)
    return McpServer(name.strip(), command=target, env=env)


def mcp_target(server: McpServer) -> str:
    return server.command or server.url or ""


def mcp_variables(server: McpServer) -> str:
    """The saved variables for editing: their names, values left empty (kept)."""
    return "\n".join(f"{name}=" for name in server.env)


def provider_step(use: ServerToolUse) -> tuple[ToolCall, ToolResult]:
    """A tool the provider ran, as a step: its summary is the step's sentence."""
    call = ToolCall(use.id, use.name, {**use.input, DESCRIPTION_ARG: use.summary})
    status = ToolStatus.ERROR if use.is_error else ToolStatus.OK
    return call, ToolResult(use.id, status, use.content)


UNCHANGED: Any = object()  # in a form: a value the user left as it was


def raises_limit(old: float | None, new: float | None) -> bool:
    """Whether a spending limit goes up or away (None: no limit), which is confirmed
    first."""
    return old is not None and (new is None or new > old)


def duty_status(duty: Duty | None, wake_at: float | None, state: AgentState) -> str | None:
    """For a status line: without a life, when the agent is next woken for a due step,
    else None. A life's says what it is doing (a view shows the step under way for
    "Busy"), never when it wakes next: a schedule on show would make it a timer rather than
    someone living. None while it is not running."""
    if duty is None:
        return f"Reminder at {_when(wake_at)}" if wake_at is not None else None
    return life_status(state)


def life_status(state: AgentState) -> str | None:
    """What a life is doing, in a word or three; None while it is not running (stopping,
    stopped, failed, not started)."""
    return _LIFE_DOING.get(state)


_LIFE_DOING = {AgentState.IDLE: "Resting", AgentState.THINKING: "Thinking",
               AgentState.RUNNING_TOOLS: "Busy", AgentState.FINISHING: "Thinking",
               AgentState.AWAITING_PERMISSION: "Waiting for you"}


def _when(t: float) -> str:
    when = datetime.fromtimestamp(t)
    return when.strftime("%H:%M" if when.date() == datetime.now().date() else "%Y-%m-%d %H:%M")


MEMORY_HINT = "What Kaden remembers across conversations. You can edit it."
# The Ambient agent's own: its notes are its understanding, changed by telling it.
ITS_MEMORY_HINT = ("What they keep in mind across their life. You can read a note or delete "
                   "it; to change one, tell them.")

# Calls not shown as steps: the wrap-up card and the plan's checklist show them instead.
CARD_TOOLS = frozenset({"wrap_up", "TodoWrite"})


def checklist(plan: Sequence[PlanItem], working: bool) -> tuple[PlanItem, ...]:
    """The plan as frontends show it: a checklist while the agent works and a step is
    open. Empty once every step is done or dropped, and whenever the agent is not working:
    the checklist follows the work, it does not stay behind as a to-do list."""
    open_ = any(i.status in (PlanStatus.TODO, PlanStatus.DOING) for i in plan)
    return tuple(plan) if working and open_ else ()


def with_attachments(text: str, blocks: Iterable[object]) -> str:
    """A user's message for a frontend that shows text only: what they wrote, then a line
    for each thing they attached."""
    lines = [text] if text else []
    for block in blocks:
        if isinstance(block, Image):
            lines.append(f"[image: {block.name}]" if block.name else "[image]")
        elif isinstance(block, (File, Document)):
            lines.append(f"[file: {Path(block.path).name}]")
    return "\n".join(lines)


def result_text(result: ToolResult | OperationResult) -> str:
    """A tool's result as text: what it said, then a line for each picture or PDF it
    returned with it."""
    return with_attachments(result.content, getattr(result, "attachments", ()))


def plan_steps(arguments: Any) -> tuple[PlanItem, ...]:
    """The steps of a TodoWrite call, as a frontend shows them in the conversation: a step
    in progress by its activeForm; what cannot be read is left out."""
    steps = []
    items = arguments.get("todos") if isinstance(arguments, dict) else None
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and isinstance(item.get("content"), str) and item["content"]:
            status = PLAN_STATUS.get(item.get("status", "pending"))
            if status is None:
                continue
            active = item.get("activeForm")
            text = (active if status == PlanStatus.DOING and isinstance(active, str) and active
                    else item["content"])
            steps.append(PlanItem(text, status))
    return tuple(steps)
