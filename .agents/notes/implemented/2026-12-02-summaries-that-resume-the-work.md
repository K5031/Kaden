# Agent Note: Summaries that resume the work

Status: implemented — a compaction summarizes all but the newest tenth of a conversation, in fixed sections that begin with the work under way and its next step, as Claude Code's summary carries it

Related: [compaction window](2026-11-27-compaction-window.md),
[Claude Code-style idle compaction](2026-11-28-claude-code-style-idle-compaction.md),
[segment summaries](../proposed/2026-11-11-segment-summaries.md).

## Problem

A compaction replaced the older half of a conversation with a rolling summary in one
block of prose ("goals, decisions, facts, open tasks and their status"), and kept the
newest half word for word. That half costs: a long chat sent about two thirds of its
window each step, against about half for Claude Code, which summarizes everything. The
user wanted Claude Code's saving. Summarizing more is only safe when the summary can
carry the work on, and the prose asked for neither what was being done nor what comes
next, nor for the user's own words. Claude Code's summary has fixed sections ending
with the current work and the next step; this project's own sessions resume from it
mid-task.

## Decision

- **All but the newest tenth is summarized** (`CompactionConfig.remove_fraction` 0.9,
  `memory.sqlite.COMPACTION`, both Memory modules' default): about a quarter less sent per
  step on a long chat, and compactions about half as often. The newest tenth, with the
  work under way, stays word for word, as `SPEC.md` §8.3 requires some does.
- **The light model reads the whole slice, or less of it.** The slice is about 81% of the
  window; a maintenance model whose window is smaller (say 200K under the 400K cap) is
  given the largest cut it can read (`_choose_cut`), which can be about half: then the
  saving does not come, and nothing fails. Kaden's defaults (the main model) and Claude's
  1M-window models read it whole.
- **Sections** inside `<summary>`, in Kaden's own words (Claude Code's structure, not its
  text), the work under way **first**, not last as in Claude Code: an overlong summary is
  cut at its end (`_parse_output`), and these sections matter most. A section with
  nothing in it is left out.
  - A chat (`_CHAT_SECTIONS`): the current work, where the summarized part ends; the next
    step, only when the user asked for something not done (else left out, so none is
    invented), with their latest instruction quoted; pending tasks; what the user asked
    for and why; their messages, the recent ones each and older ones where they changed
    what is wanted; key facts; files and code, with the lines worth keeping; errors and
    fixes; problems solved and open.
  - A life (`_LIFE_SECTIONS`, a conversation with a `duty`): what they are doing now;
    what they meant to do next; what has happened; the people and things in their life.
    "They" is said to be the agent. No files and code: a life's work is not a project's.
- **Both prompts**: the light model's (`_SYSTEM_PROMPT`, which says the excerpt is to be
  summarized, not answered, and that the messages after it stay word for word) and the
  idle pass's (`_IDLE_PROMPT`, which asks for where the work stands briefly, as its
  details stay in context). The topic list after the summary is unchanged: search
  needs it. The budget is unchanged (`summary_fraction`, 5% of the window: 20K tokens
  at the 400K cap).
- **Not checked on a real conversation first.** The plan was to read summaries the light
  model writes this way on real long conversations before moving `remove_fraction`; the
  user chose to move it at once. The tests check what the prompts ask for, not how well
  a model answers.

## Alternatives considered

- **Summarize everything, as Claude Code.** About a third cheaper per step than half
  (90%: about a quarter), but nothing of the work under way stays word for word, and
  `SPEC.md` §8.3 requires that some does. Claude Code can: its summary is written by the
  main model, and its work is in files it reads again; Ambient's life is not.
- **Half, as before.** The most kept word for word, at about a third more sent per step.
- **A thinking block first** (Claude Code has the model analyse before it writes). Better
  summaries from a weaker model, but output tokens on every compaction, and the light
  model's output budget is the summary's.
- **The main model for every summary.** Claude Code's quality, at the cost the change is
  to save; the idle pass already writes on the main model.
- **Prose, with "say what is being done" added.** Smaller, but a free-form summary
  rewritten every compaction drifts; fixed sections keep each kind of fact.

## Consequences

- Long conversations cost about a quarter less per step; each compaction summarizes more,
  so the light model reads more per compaction, and less of the past stays word for word:
  older detail lives in the summary, the archive and search (`tests/test_memory_sqlite.py`).
- Whether the light model fills the sections well is unverified: a thin or invented
  section now carries more, as less stays verbatim. Reading a real summary is the check.
- A small window's budget (6K at 128K) may be tight for every section; an overlong
  summary loses its last sections first, the least needed.
- A turn longer than the tenth is cut inside (`_cuts`' fallback, at an assistant message,
  its request kept in view as `_State.task`), which at half happened only for a turn
  longer than half. Its view stays well-formed; with a light model that cannot read the
  whole slice, the cut can fall inside an older turn, whose request is then the one
  kept in view.
