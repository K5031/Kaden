# Agent Note: Subagents on the agent's own judgment

Status: implemented — the agent starts subagents when it judges them useful, as Claude Code's does, and may run one on a model it names

## Problem

A subagent ([sub-sessions](2026-11-11-sub-sessions.md)) started only when the user asked
for the work, and proposed ([proposals](2026-11-11-proposals.md)) when it was the agent's
own idea, as the Claude app asks before starting a session the agent thought of; not as
Claude Code, whose agent "automatically uses" its subagents "when appropriate"
(https://code.claude.com/docs/en/sub-agents): a search across many files, independent
parts of a task, bulky side work whose result is small. So the agent did that work
in its own context, which fills sooner and costs more per step, or stopped to ask about
something Claude Code would just do. The user prefers matching Claude Code's design where
there is one.

Claude Code controls what this costs with the model: a subagent's definition names one,
and the `Agent` call takes a `model` alias that overrides it (the call's model, then the
definition's, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the conversation's). Its built-in
Explore uses the conversation's model on the API, so cheap searches come from the agent
choosing a cheaper model, not from a default.

## Decision

- **The agent decides.** `Agent`'s description (`sessions.START`) says to start one on
  the agent's own judgment when it pays: self-contained work whose steps the conversation
  does not need (a search across many files, reading a large output, independent parts
  done at once), not what a few calls do; and that each is billed apart. `propose` stays
  for everything else the agent thinks of.
- **A `model` argument**, as Claude Code's per-call one: a model the runtime lists, by id
  or name (`RuntimeAPI.list_models`, which the desktop frontend hands `SubSessions` as
  `list_models`), listed in the argument's description, as Claude Code's aliases are in
  its schema; the argument is left out where nothing lists them. One the child could not
  start on (unknown, no known context window, no prices under a spending limit) is an
  error before anything starts. The description suggests a cheaper model for searching
  and reading, the conversation's for work that needs its judgment.
- **Without it, the conversation's model now** (`current_model`, from the frontend's
  snapshot), not the saved default: the model menu's choice is not saved. The child's
  settings, copied from the parent's, get the model (`SubSessions._prepare`, as it sets
  `budget`); with another than the conversation's, the child's maintenance model is the
  parent's, which without one of its own is the parent's main model. The model is in the
  sub-session's record.
- **Limits stay as they are:** the user's limit per sub-session, `budget_usd`, the
  permission ceiling, and prompts that wait for the user where the child is open.
- **Not for Continuous.** Only the desktop app offers `Agent`, to the chats it hosts; a
  life runs unattended, so its subagents' prompts would wait for a user who is away. A
  life is to hand work to Kaden from its shell instead ([a print
  mode](../proposed/2026-11-28-a-print-mode.md)).

## Alternatives considered

- **Keep proposing.** Nothing runs that the user did not see, but the agent
  either works in its own context or interrupts the user for routine side work.
- **Subagents it starts by itself always on the maintenance model.** Cheapest, but
  Claude Code has no such rule, and some side work needs the main model's judgment; the
  agent choosing per call is Claude Code's way.
- **Subagent types** (Explore and Plan: read-only, without the project's instruction
  files). Claude Code's, but a second mechanism beside the model; worth it only if the
  model argument is not enough.
- **Starting on its own only for read-only work.** Safer, but a rule Claude Code does not
  have, and the permission ceiling already bounds what a child may do.

## Consequences

- Side work a subagent does well no longer fills the conversation or waits on a card.
- **Cost the user did not approve.** Each subagent starts its own context and is billed
  apart from the conversation; a few on the conversation's model can cost more than the
  work saved. The user's limit per sub-session caps each, not how many, and a child's
  spending is not counted against the parent's budget.
- **Too eager or too shy** rests on the description's wording. The evaluations
  (`evals/`) run Kaden headless, where no frontend offers `Agent`, so none measures it;
  one needs the runner to host `SubSessions` first.
- [Sub-sessions](2026-11-11-sub-sessions.md) and [proposals](2026-11-11-proposals.md)
  say the agent starts one on its own judgment.
