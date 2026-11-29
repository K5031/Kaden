# Agent Note: Subagents for Continuous

Status: implemented — the life has the chats' `Agent` and `SendMessage`, its subagents never wait on a prompt, and what they spend counts toward its day

## Problem

Continuous ([Continuous as a day](2026-11-29-continuous-as-a-day.md)) had no subagents:
only the desktop app offered `Agent`, to the chats it hosts ([subagents on the agent's own
judgment](2026-11-28-subagents-on-their-own.md)). The life's own context filled with side
work a helper would do, and its conversation never ends, so all of it is sent again on
every wake. The user wants the life to hand work off as the chats do, with the same tool,
rather than through a `kaden -p` command from its shell ([a print
mode](../proposed/2026-11-28-a-print-mode.md)).

Three things stood in the way. The life is a headless Kaden child the app drives
(`frontends/life.py`), and its process offered no `Agent`. Its user is usually away, and
a subagent's prompts wait for the user where the child is open in the app. And a child
pays for itself, outside the life's daily amount (`Budget.max_cost_usd_per_day`).

## Decision

- **The life's process hosts its subagents.** The headless frontend runs `SubSessions`
  when launched with `--subagents` (`Frontend.tools`), as the desktop frontend does for
  its chats, and gives it the views of its runtime the desktop gives (`list_models`,
  `current_model`) plus `day_left`, what is left of its day. A helper's model by default
  is the life's own (`Duty.model`, the cheaper one its own time runs on), else the
  conversation's. `Life` starts its process
  with `--subagents`. The children are separate processes, in `<life folder>/sessions/`,
  so a crashed or runaway helper cannot take the life down; they run on the life's
  settings, as a chat's run on the chats'. A headless host shows no children, so its
  `SubSessions` is unattended.
- **Nobody answers an unattended child.** An unattended `SubSessions` starts its children
  with `--unattended`, whose headless frontend declares no interactive permissions
  (`FrontendInfo.interactive_permissions=False`). The runtime puts no prompt before the
  person (SPEC 16.5): a call that needs permission is refused, AskUserQuestion and
  ExitPlanMode are answered at once as unanswerable (`Runtime._reply`), and `propose` and
  a wrap-up option with a call are refused (`_make_proposal`). The child goes on and says
  in its reply what it could not do.
- **Words that fit the life.** An unattended host's `Agent` description
  (`SubSessions.list_tools`) drops "the user can open and talk to each" and "billed
  apart", and says instead that nobody answers a helper, so `prompt` must hold all it
  needs and it skips what needs approval, and that its spending comes out of the life's
  daily amount, at most what is left of the day; `budget_usd` names the day, not the
  user's limit per sub-session. The life's base prompt (`life.PROMPT`) says it can hand
  self-contained side work to a helper, on a cheaper model for searching and reading,
  and that helpers are paid from its daily amount, so not for what a few steps of its own
  would do; without it, a life framed as living rather than working might never reach
  for the tool.
- **Its spending counts toward the life, as it goes.** `ToolContext.charge(usd)` counts
  what a call spends beyond Kaden's own inference; the runtime adds it to its usage as
  inference is (`Runtime._charge_call`, logged as `call_charged`), to the day's cost when
  the call was started in a life's own time. An unattended `SubSessions` charges a child's
  spending to the first call waiting on it (`SubSession.payers`, from the call's start
  until the child's process has quit), on each `UsageUpdated`; what it spent while no
  call waited is kept and charged to the next one. Nobody else talks to an unattended
  child, and it is closed once done.
- **Its day is a ceiling.** A child starts with a limit of at most the day left (with
  `budget_usd` and the user's limit per sub-session, as in the chats); once the day is
  spent, `Agent` and `SendMessage` are refused, and every running child is stopped,
  its result saying the day's amount is spent.
- **As in the chats otherwise:** `model`, `run_in_background`, `budget_usd`, `isolation`,
  the user's limit per sub-session, and the permission ceiling (the life's own policy).
- **Not shown in the app.** The app sees only the life's steps: the `Agent` call and its
  progress line, the child's current step. Listing the helpers in the life's view needs
  its process to expose its `SubSessions` over the channel; later.

## Alternatives considered

- **A print mode** (`kaden -p` from the life's shell, [a print
  mode](../proposed/2026-11-28-a-print-mode.md)). Also unattended and charged back, but it
  needs a new launcher mode, limits passed down by environment and a report file read
  back, and the life would drive helpers through Bash instead of the chats' tool. It stays
  proposed for scripts and agents with only a shell.
- **The app hosts the life's subagents.** Its desktop `SubSessions` could list them, but
  the life's tools run in its own process, and a tool there cannot reach the app's
  module: modules never call each other, and the channel carries RuntimeAPI only.
- **The parent answers its children's prompts.** The life's `SubSessions` could reply to
  each `PromptOpened` with a refusal; but a question or plan has no refusing reply, and the
  prompt would still have opened.
- **Charging once, when the call ends** (a cost on `ToolOutput`). Simpler, but the day
  would not see what running children spend, so several could each spend all of it.
- **A limit only, no charge.** Each child capped at the day left; the life's day would
  still not count what they spent, and the next ones would get the same amount again.
- **Charging the chats' subagents too.** The same mechanism would count them toward a
  chat's budget, but there the user talks to children outside any call, so their
  spending would be counted only in part; not asked for, and left as it is.

## Consequences

- The life hands self-contained work to helpers on a model it picks, and its own context
  keeps only their replies.
- A helper that needed the user does less, and says so; the life can tell the user.
- Its day covers its helpers. Children working at once may overshoot it by a request
  each, as the runtime's own limits do; a request in flight when a child is stopped is
  not heard, so not counted.
- Only the day is a ceiling: the parent's `max_cost_usd`, where it has one, counts the
  helpers' spending but does not cap or stop them (a life has none of its own).
- A helper of a turn the user started is held to the day too, though that turn does not
  count toward it, and runs on the life's cheaper model unless the call names one:
  `SubSessions` cannot tell whose turn a call is in.
- Each helper starts a process (a few seconds) and keeps a data folder in the life's.
- The user cannot open a helper or see its work beyond the step line.
