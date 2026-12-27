# Watches

A watch is a task the runtime keeps for a conversation: a tool call that waits for
something outside, runs again after each firing and after a restart, and wakes the
conversation with what happened. Modules keep some (Bilibili's inbox, Spectator), the
agent starts others, including commands it wrote (`Monitor`), and the user sees them in
the Tools pane. Related: [Continuous](continuous.md#one-kaden-that-lives-continuously),
[Spectator](spectator.md#watching-the-users-screen),
[a Bilibili account of its own](spectator.md#a-bilibili-account-of-its-own).

## Standing watches

Status: implemented — a watch the runtime keeps, apart from operations: run again after each firing and after a restart, each firing a notice that wakes the conversation

### Problem

Continuous needs input from the world ([Following things](../todo.md),
[a Bilibili account of its own](spectator.md#a-bilibili-account-of-its-own)): new videos
from the channels it follows, and the user's messages to its Bilibili account. Without
watches, the only way something outside wakes it is a tool call that waits (a feed read
until a new video, an inbox until a message), runs in the background, and wakes it when
it finishes.

That makes watching the life's chore, and it loses things:

- A wait ends when it fires: until the life starts another, nothing is watched.
- A wait ends when Kaden quits (the runtime marks it interrupted on resume), and Kaden
  restarts about daily: every watch dies within a day unless the life notices and starts
  it again.
- The user writing to it on Bilibili wakes it only if it happens to be waiting. In the
  app, the user writing always wakes it ("the user writing wakes you" is one of the facts
  of its life); the same message by another door should too.

### Decision

#### Watches are the runtime's, not background operations

A background operation is work that ends: the runtime will not switch conversations while
one runs (`start` refuses), sends back or closes a plan only once none does, counts them
in its state, and bills their time against a duration limit. A watch never ends, so it
is kept apart from operations (`_ops`) altogether: a **watch** is a task the runtime runs
for a conversation, with a stable id (`w1`, `w2`, …).

- **A watch tool** (`ToolSpec.watch`) is a call that waits for something outside and
  finishes with what happened (as `BiliWatchFeed` and `BiliWatchMessages` do). It is
  usually read-only; `Monitor`, which runs a command the agent wrote
  ([watches it writes itself](#watches-it-writes-itself)), is not. Calling one goes through the usual path (validation, hooks, the permission
  gate, the tool-call budget), but the runtime does not run it as an operation: it answers
  at once, `Watching (w3): BiliFeed`, and from then on runs the call in the watch's own
  task, again each time it finishes. A second call with the same tool and arguments answers
  the watch that is already there.
- **A firing** goes into the conversation as a notice of Kaden's (`notify`'s path):
  `[Watch w3, BiliFeed] New videos: …`. It wakes the conversation:
  - a watch the life started, as its own time (a new cause, `duties.WATCH`): within
    its daily amount, held to the next day once the day's share is spent;
  - a watch a module keeps for the user (below), as the user's own message does: at once,
    and not its own time.
- **Delivered only when delivered:** the tool's output carries a confirmation
  (`ToolOutput.confirm`), which the runtime calls once the notice is in the conversation;
  only then does the tool mark what it gave as delivered (its mark in the data folder). A
  firing lost to a crash is given again. The watch calls its tool again only after that:
  looking before the mark moved would see the same thing again, and fire it again.
- **Stopping:** `TaskStop` with the watch id ends it for good. The user's Stop ends the
  turn under way, not watches. Shutdown ends their tasks silently: nothing is written.
  A watch whose task ends while its outcome waits to be delivered calls the tool's
  `ToolOutput.release` in place of `confirm`, so a module can end what it keeps running
  for it.
- **Failures:** a call that fails is tried again after a wait that doubles from a minute
  to an hour, and the conversation is told once. One that says it cannot pass
  (`ToolOutput(retry=False)`, as when the Bilibili login is gone) ends the watch, and the
  conversation is told why.
- **After a restart:** each conversation's watches are kept in `<data dir>/watches.json`
  (versioned, written whole through a temporary file; another version is refused): id,
  tool, arguments, who keeps it. When the conversation is opened again they start again
  silently, without a second permission check (the call was judged when the watch
  started): nothing in the conversation says they stopped.
  The conversation store does not change.
- **What it knows:** what it started (`Watching (w3)`), what it stopped, and each firing
  are in its conversation. Once compaction has taken a watch's start away, its system
  prompt lists it (`## Watches`, by id, tool and description or arguments), as the plan
  is listed once its `TodoWrite` call is out of view, so the prompt changes only with
  compaction and the provider's cache stays.

#### Watches a module keeps

- A Tools module may name watches it keeps on a conversation with a life, whatever the conversation does (`Tools.standing_watches()`), read when a
  conversation is opened and after each cycle, as `list_tools` is. The runtime starts each
  named one that is not running and stops one the module no longer names.
- `StandingWatch.as_user` says how one wakes it: as the user's own message (at once, not
  the life's own time), for the user's messages by another way in; otherwise as the life's
  own time, within its day.
- The built-in module keeps `BiliWatchMessages`, the account's inbox, while the
  instance is logged in to Bilibili, as the life's own time: anyone can write to an
  account; and `ScreenWatch` while the user lets the life watch their screen
  ([Spectator](spectator.md#watching-the-users-screen)).
- Follows stay the life's to choose: it starts `BiliWatchFeed` when it wants it. The
  plain `BiliFeed` and `BiliMessages` look once.

#### Unchanged

- Waiting costs nothing; a firing is one wake. Bursts are batched by the tool (the feed
  waits 5 minutes after the first new video).
- The runtime knows nothing of Bilibili: a module says which tools are watches and which
  watches it keeps for the user; the runtime runs them and wakes the conversation.
- A conversation's watches run while it is open in the process; the life always is.

#### The contract

`ToolSpec.watch`, `ToolOutput.confirm`, `retry` and `release`, `StandingWatch` and
`Tools.standing_watches()` are in `api.py`; the watch id answered for a watch call and
taken by `TaskStop`, and `duties.WATCH`, are the runtime's; Spec section 16.4 states the
behaviour.

### Alternatives considered

- **Watches as standing background operations** (re-armed operations in `_ops`). Written
  first: the runtime would never switch conversations while one ran, never close a plan,
  and would bill its time against a duration limit; each re-arm would get a new operation
  id the life was never told, and a restart would leave "cancelled" results.
- **Every firing as the life's own time.** Simple, but a module could not say that a
  watch carries the user's own messages, which should reach the life as their message in
  the app does (`as_user`).
- **The life starts its waits again** (a background call that waits, started anew by
  the life after each firing and restart). Nothing to build, but every firing and
  every restart costs it a turn spent re-arming, and the user's messages miss it whenever
  it forgot.
- **Watches in the conversation store** (with the plan). One place for a conversation's
  state, but a new field is a new schema version, and Kaden refuses a store of another
  version: the user's chats and the life's archive would no longer open.
- **The runtime polls on the module's behalf** (a `poll()` the module answers, the
  runtime's timer). The runtime would own the timing of every kind of watch; a call that
  waits keeps each kind's own timing (a minute for messages, ten for the feed, a burst's
  wait) in the module that knows it.
- **A separate watcher process** (outside Kaden, waking it over its headless channel).
  Survives Kaden's restarts by itself, but a second program to run, and it would hold the
  Bilibili login too.

### Consequences

- A watch fires, wakes the conversation with what happened and watches again without the
  life doing anything; it never holds up switching conversations, a plan or Stop, since it
  is no operation (`tests/test_watches.py`).
- After a restart a conversation's watches run again and its conversation shows nothing
  of it; a firing lost to a crash before it reached the conversation is given again
  (`ToolOutput.confirm`).
- A Bilibili message wakes the life within 5 seconds while a conversation is going, else
  within 30 (`MESSAGE_ACTIVE_S`, `MESSAGE_CHECK_S`); like a channel it
  follows, on a day its own time is spent it waits for the next.
- More runtime: a task per watch, `watches.json`, back-off, and five additions to the
  contract. A conversation's watches run only while it is open; the life always is.
- Checked with stand-ins only: the real Bilibili feed and messages are tried once the life
  is logged in.

## Watches it writes itself

Status: implemented — Claude Code's `Monitor` as a standing watch: a command the agent wrote runs in the background, and each burst of its output wakes the conversation

### Problem

[Continuous](continuous.md#one-kaden-that-lives-continuously) is woken from outside only by
[standing watches](#standing-watches), and the only ones were Bilibili's.
Built-in watches on web pages and feeds
([following web pages and feeds](spectator.md#following-web-pages-and-feeds))
were declined by the user as too noisy: a page changes on every load, and only the life
knows which part of it it cares about.

The life already writes code (a shell, files, a folder of its own). What it could not do
was have its code wake it: a script ran only while it was awake to run it, so checking
something cost a wake per look, and a look between wakes missed what happened.

Claude Code has the tool for this, `Monitor`: a command runs in the background, and each
line it prints becomes a notification. Models used with Kaden know it.

### Decision

#### `Monitor`, a watch tool of the built-in module

`Monitor` (`tools/shell_files/monitor.py`) is a `ToolSpec.watch` of the shell-and-files
module, `deferred` as Claude Code defers it, `timeout=math.inf`, not read-only (its script
writes its own state), so plan mode refuses it.

| Argument | Claude Code | Kaden |
|---|---|---|
| `command` | shell command; each stdout line is an event; exit ends the watch | the same |
| `description` | shown in every notification | the same: the firing reads `[Watch w3, Monitor: <description>] <lines>`, and the step reads "Start a watch: <description>" |
| `timeout_ms` | required; kills it after at most 30 minutes, to be re-armed | left out: a watch stands until stopped, also across restarts |
| `ws` | a WebSocket's frames as events | left out: a script does it (`websocat`, Python) |

- **It runs as `Bash` runs:** `sh -c` in the work folder (always the work folder, not
  where the conversation's shell last ended, so a restart runs it in the same place), in
  the sandbox where `Bash` has one, stdin closed, its own process group. There is no
  `dangerouslyDisableSandbox`, as Claude Code's `Monitor` has none: it runs unattended.
  `Tools.confined` answers true where the sandbox is, so the permission policy lets it
  through as a sandboxed `Bash`; elsewhere the policy judges it when it starts.
- **Events are stdout lines.** Lines within 200 ms of each other are one firing (Claude
  Code's batching), at most 4,000 characters, the lines past that cut and counted. Lines
  that come while a firing waits to be delivered (the life is in a turn, or its day is
  spent) wait, under the same cap, and come as the next. stderr is not an event; its
  last 20 lines are in the exit notice.
- **Exit ends the watch** (`retry=False`): "the command exited with code 1", with
  stderr's end. That wakes it as a firing does.
- **Too many firings end it:** one that would be the 21st within an hour ends the watch,
  with "too many events: tighten the filter and start it again". Claude Code also stops
  a monitor that produces too many events.
- **A schedule is the script's own** (`while true; …; sleep 1800; done`), as in Claude
  Code's examples. What counts as a change is the script's to decide.
- **Watching costs nothing; a firing is a wake,** counted as the life's own time within
  its daily amount (`duties.WATCH`), a hidden notice in a life, as every watch.
- **After a restart it starts again,** as every watch: the command runs anew. Lines
  printed but not delivered before the restart are lost, so a script that must not miss
  anything keeps its own state.

#### Stopping: `ToolOutput.release`

`TaskStop` with the watch id ends it, and the process must end with it. While a call
runs, ending the watch cancels it, and the module ends the process. Between a firing and
its delivery no call runs, so `ToolOutput.release` (api.py) is called, off the event loop,
in place of `confirm` when the watch's task ends before its outcome is delivered
(stopped, the conversation closed, shutdown), and a released firing is not delivered.
`Monitor` ends its process there; a new watch with the same command then starts its own,
even before the old one has ended. `Tools.aclose` ends any left.

#### Listing: `## Watches`

A conversation's watches are a section of its system prompt, after the plan's:
`- w3 Monitor: <description>`, another tool's watch with its arguments, a module's with
"(kept by its tools)". A watch's id is said once, when it starts, and compaction takes
that away. So, as the plan is left out while the `TodoWrite` call that wrote it is in
view, a watch is left out while the call that started it (same tool, same arguments) is
among the messages sent, and listed once compaction has removed it. Starting or stopping
a watch never changes the system prompt between compactions, which rewrite the context
anyway, so the prompt cache stays; one stopped while its start is in view never enters the
list. A module's watches have no starting call, so they are listed from the start.

#### Skills it writes, and its prompt

`skills.folders` reads `<work folder>/.claude/skills/`, and a life's work folder is
`<data>/life/home`: a `SKILL.md` folder it writes in `home/.claude/skills/` is listed from
the next request on. Nothing needed changing. `life.PROMPT` says it can make tools for
itself: scripts in its folder, skills, and watches of its own with `Monitor`.

### Alternatives considered

- **Built-in watches on pages and feeds**
  ([following web pages and feeds](spectator.md#following-web-pages-and-feeds)).
  Declined by the user: too noisy, since what changes on a page is mostly not what the
  life cares about.
- **A command Kaden runs on a schedule** (`every_minutes`: Kaden runs a command that
  exits, and any output fires). No process kept alive, and no `release`, since the process
  lives only inside a call; but it is not Claude Code's tool, and `tail -f` or a socket
  would not work. The user chose the long-running command.
- **Ending with Kaden**, as Claude Code's monitors end with the session. Every restart
  (about daily) would cost the life a turn spent starting its watches again, the problem
  standing watches solved for Bilibili.
- **The list through `TaskOutput`** (no id, or an unknown one, lists the watches). No
  change to the prompt, but the life has to think to ask. The user chose the prompt.
- **Bash `run_in_background` with a loop that exits on a change.** Worked already, but it
  wakes once and ends, is an operation (it holds up switching conversations and plans,
  and is billed against a duration limit), and dies at every restart.
- **A judge on each firing** (the maintenance model decides whether output matters).
  Second-guesses the filter the life wrote, and costs a call per firing.

### Consequences

- The life can follow anything a script can reach, and only what its script prints
  wakes it (`tests/test_monitor.py`, `tests/test_watches.py`).
- One process per watch, alive all day; a stuck script that prints nothing costs a
  process and nothing else.
- A busy script is bounded three ways: 4,000 characters a firing, 20 firings an hour,
  and the daily amount.
- A restart loses lines that were printed and not yet delivered.
- A watch started where there is no sandbox was judged by the permission policy once, at
  its start; after a restart it runs again unasked, as every watch does.
- The contract grew by `ToolOutput.release`, and a watch is no longer always read-only.
- Ahri's first is a daily clock: a script that prints at 09:30 and 19:00, in place of
  the due steps of her plan. The user sees it in the Tools pane
  ([watches the user sees](#watches-the-user-sees)).

## Watches the user sees

Status: implemented — the runtime tells frontends its open conversation's watches, and the desktop lists them, read-only, in the Tools pane

### Problem

A conversation's standing watches ([standing watches](#standing-watches),
[watches it writes itself](#watches-it-writes-itself)) were known to the
agent only: its prompt lists them, `TaskStop` ends one. The user saw a watch start as a
step in the transcript, and nothing after. Ahri's first watch replaced the due steps of
her plan, which showed in her view, with a script that wakes her at 09:30 and 19:00: her
routine moved from where the user could see it into a file. A watch runs unattended for
days, so the user should be able to see what is watching and how often it has woken the
agent, without asking it (a turn, and in Ambient an interruption of its own time).

### Decision

- **Contract (api.py).** `WatchInfo(id, tool, about, kept, fired, last_fired_at)`: its
  id, its tool's name, what the call said it watches (Monitor's `description`; None for
  a tool without one), whether a Tools module keeps it, and how often and when it last
  fired since this runtime started (what it saw: its failures and its end are
  not counted). `RuntimeSnapshot.watches` and a `WatchesChanged`
  event carry the open conversation's, as `panels` and `PanelsChanged` carry panels:
  emitted when one starts, ends or fires, and when another conversation opens, each time
  only if the list differs from the last one said (`_watches_changed`).
  `RemoteRuntime._applied` follows it, so the life's and a sub-session's snapshots have
  them.
- **Read-only.** The agent changes its watches; the user who wants one stopped asks it
  ([the agent owns its working state](continuous.md#the-agent-owns-its-working-state)).
  `watch_ended` is logged with `by`: `model` (TaskStop), `tools` (a module no longer keeps
  it) or `itself` (its tool said it cannot go on).
- **Counts are not kept on disk.** `watches.json` stays at its version; after a restart
  a watch shows "Not fired yet" until it fires.
- **Desktop.** The Tools pane (`desktop.panels.PanelsPane`) shows a "Watches" section
  first, above the modules' panels, folding as theirs do: a row per watch with `about`,
  or else its tool's title, as its text, "Fired 2 times, last at 19:00" (another day:
  "last on Nov 28 at 19:00"; never: "Not fired yet"; a kept one adds "kept by its
  tools") under it. The
  Tools button shows while the view's runtime has panels or watches, in chats and in
  Ambient's view alike.

### Alternatives considered

- **Watches as a panel the runtime declares.** No new contract, but panels are the Tools
  modules' (read-only, by module), and buttons on them were declined
  ([panel buttons](modules.md#panel-buttons)): they would change the
  agent's tools behind its back.
- **Back to the plan.** Ask the agent to keep a due step for each watch, so the plan
  shows its routine. It overrides how the agent chose to wake, and a watch on a feed has
  no time to show.
- **The counts kept in `watches.json`.** They would survive a restart, but the file's
  version would change, and Kaden refuses a store of another version, so every kept
  watch would be lost once.
- **A stop button on each watch**, telling the agent at its next turn (built first). A
  watch is the agent's choice of what to attend to; stopping it, even with a notice, is
  changing its working state behind its back, which the user declined for panel buttons
  too. A runaway watch is already ended at 20 firings an hour.

### Consequences

- The user sees the agent's routine again without a turn (`tests/test_watches.py`,
  `tests/test_desktop_window.py`); to end a watch, they ask the agent.
- The contract grew by two dataclasses, one event and one snapshot field.
- The pane redraws at each firing, at most 20 an hour per watch.
- After a restart the counts start over, so "Not fired yet" can stand for a watch that
  fired yesterday.
