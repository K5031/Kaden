# Agent Note: Subagents on the agent's own judgment

Status: proposed — the agent starts subagents when it judges them useful, as Claude Code's does, and may run one on a cheaper model it names

## Problem

Kaden's `Agent` tool ([sub-sessions](../implemented/2026-11-11-sub-sessions.md)) may be
called only when the user asked for the work; when the subagent is the agent's own idea,
it proposes the call instead ([proposals](../implemented/2026-11-11-proposals.md)). That
copies the Claude app, which asks before starting a session the agent thought of, not
Claude Code, whose agent "automatically uses" its subagents "when appropriate"
(https://code.claude.com/docs/en/sub-agents): a search across many files, independent
parts of a task, bulky side work whose result is small. So Kaden's agent does that work
in its own context, which fills sooner and costs more per step, or stops to ask about
something Claude Code would just do. The user prefers matching Claude Code's design where
there is one.

Claude Code controls what this costs with the model: a subagent's definition names one,
and the `Agent` call takes a `model` alias that overrides it (the call's model, then the
definition's, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the conversation's). Its built-in
Explore uses the conversation's model on the API, so cheap searches come from the agent
choosing a cheaper model, not from a default.

## Proposal

- **The agent decides.** `Agent`'s description drops "Start one when the user asked for
  the work; when it is your own idea, propose it (propose) instead" and says when a
  subagent pays: self-contained work whose steps the conversation does not need (a search
  across many files, reading a large output, independent parts done at once), not what a
  few calls do. `propose` stays for everything else the agent thinks of.
- **A `model` argument**, as Claude Code's per-call one: one of the models the Core lists
  (the settings' names), else the conversation's model. The description suggests the
  maintenance model for searches and reading, the conversation's for work that needs its
  judgment. The child's settings, copied from the parent's, get that model in place of
  the parent's (`SubSessions`, as it sets `budget`); its maintenance model stays the
  parent's.
- **Limits stay as they are:** the user's limit per sub-session, `budget_usd`, the
  permission ceiling, and prompts that wait for the user where the child is open.

## Alternatives considered

- **Keep proposing** (what ships). Nothing runs that the user did not see, but the agent
  either works in its own context or interrupts the user for routine side work.
- **Subagents it starts by itself always on the maintenance model.** Cheapest, but
  Claude Code has no such rule, and some side work needs the main model's judgment; the
  agent choosing per call is Claude Code's way.
- **Subagent types** (Explore and Plan: read-only, without the project's instruction
  files). Claude Code's, but a second mechanism beside the model; worth it only if the
  model argument is not enough.
- **Starting on its own only for read-only work.** Safer, but a rule Claude Code does not
  have, and the permission ceiling already bounds what a child may do.

## Acceptance criteria

- Asked for a task where a subagent pays (find where something is used across a large
  repository), the agent starts one without asking and without a proposal card.
- An `Agent` call with `model` runs the child on that model; an unknown name is an error
  that lists the models; without it the child runs on the conversation's model.
- A subagent the agent started by itself shows in the sidebar and can be opened, stopped
  and answered as one the user asked for.
- An evaluation task (`evals/`) where delegating a search is the better move passes, and
  the existing ones stay passing.

## Risks

- **Cost the user did not approve.** Each subagent starts its own context and is billed
  apart from the conversation; on the conversation's model, a few of them can cost more
  than the work saved. The user's limit per sub-session caps each, not how many; a
  child's spending is not counted against the parent's budget.
- **Too eager or too shy.** Whether the agent delegates well rests on the description's
  wording; it needs an evaluation task, and wording tuned by its results.
- **Contradicts two accepted decisions** ([sub-sessions](../implemented/2026-11-11-sub-sessions.md),
  [proposals](../implemented/2026-11-11-proposals.md)): both are updated when this ships.
- **Not for Continuous.** Only the desktop app offers `Agent`, to the chats it hosts; a
  life runs unattended, so its subagents' prompts would wait for a user who is away. A
  life hands work to Kaden from its shell instead ([a print
  mode](2026-11-28-a-print-mode.md)).
