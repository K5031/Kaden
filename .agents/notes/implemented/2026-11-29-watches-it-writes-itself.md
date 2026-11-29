# Agent Note: Watches it writes itself

Status: implemented — Claude Code's `Monitor` as a standing watch: a command the agent wrote runs in the background, and each burst of its output wakes the conversation

## Problem

[Continuous](2026-11-23-continuous.md) is woken from outside only by
[standing watches](2026-11-25-standing-watches.md), and the only ones were Bilibili's.
Built-in watches on web pages and feeds
([following web pages and feeds](../rejected/2026-11-24-following-web-pages-and-feeds.md))
were declined by the user as too noisy: a page changes on every load, and only the life
knows which part of it it cares about.

The life already writes code (a shell, files, a folder of its own). What it could not do
was have its code wake it: a script ran only while it was awake to run it, so checking
something cost a wake per look, and a look between wakes missed what happened.

Claude Code has the tool for this, `Monitor`: a command runs in the background, and each
line it prints becomes a notification. Models used with Kaden know it.

## Decision

### `Monitor`, a watch tool of the built-in module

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

### Stopping: `ToolOutput.release`

`TaskStop` with the watch id ends it, and the process must end with it. While a call
runs, ending the watch cancels it, and the module ends the process. Between a firing and
its delivery no call runs, so `ToolOutput.release` (api.py) is called, off the event loop,
in place of `confirm` when the watch's task ends before its outcome is delivered
(stopped, the conversation closed, shutdown), and a released firing is not delivered.
`Monitor` ends its process there; a new watch with the same command then starts its own,
even before the old one has ended. `Tools.aclose` ends any left.

### Listing: `## Watches`

A conversation's watches are a section of its system prompt, after the plan's:
`- w3 Monitor: <description>`, another tool's watch with its arguments, a module's with
"(kept by its tools)". A watch's id is said once, when it starts, and compaction takes
that away. So, as the plan is left out while the `TodoWrite` call that wrote it is in
view, a watch is left out while the call that started it (same tool, same arguments) is
among the messages sent, and listed once compaction has removed it. Starting or stopping
a watch never changes the system prompt between compactions, which rewrite the context
anyway, so the prompt cache stays; one stopped while its start is in view never enters the
list. A module's watches have no starting call, so they are listed from the start.

### Skills it writes, and its prompt

`skills.folders` reads `<work folder>/.claude/skills/`, and a life's work folder is
`<data>/life/home`: a `SKILL.md` folder it writes in `home/.claude/skills/` is listed from
the next request on. Nothing needed changing. `life.PROMPT` says it can make tools for
itself: scripts in its folder, skills, and watches of its own with `Monitor`.

## Alternatives considered

- **Built-in watches on pages and feeds**
  ([following web pages and feeds](../rejected/2026-11-24-following-web-pages-and-feeds.md)).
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

## Consequences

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
  the due steps of her plan. The user sees it, and can stop it, in the Tools pane
  ([watches the user sees](2026-11-29-watches-the-user-sees.md)).
