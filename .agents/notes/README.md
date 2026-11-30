# Agent Notes

Design decisions live here as **Agent Notes**: the why and what was given up, which code
and docs can't carry. `.agents/` keeps no running log beside them: a note is rewritten
when its facts change, so it stays as long as the decision needs, and nothing grows by
history.

## When to write one
- Only for lasting decision rationale that code, tests and docs don't explain. Skip
  mechanical or local changes. Small choices (a default, a format, a timeout) are stated
  by the code and its tests; where one needs its reason kept, the note of that feature
  holds it.
- For a new feature or a change of approach, write the proposed note before coding.
- A place where `SPEC.md` or `api.py` is ambiguous, contradictory or wrong is a proposed
  note too: what, where, what the code assumes meanwhile, and the proposed fix. When the
  spec settles it, the note is deleted (the spec now says it) or, if the fix needed a
  decision of its own, becomes an implemented note.
- If a note already owns the decision, update it. Don't duplicate.
- Every new note, and every change that ships a proposed one, starts with a supersession
  check: search the notes for older ones on the same decision or mechanism, and update,
  move or cross-link them in the same change.
- Before changing architecture, adding a dependency or switching approach, search the
  notes. If the change contradicts an accepted decision, flag it and ask.

## Layout
`.agents/notes/{status}/yyyy-mm-dd-topic-title.md`, where the date is when the topic was
first proposed.
- `proposed/`: not built yet.
- `implemented/`: shipped. Kept current with the code.
- `rejected/`: declined. Keep only if it prevents a tempting mistake, otherwise delete.

The folder is the status. Moving a note means updating its `Status:` line, rewriting it
to the new skeleton, and fixing every link to it, in the same change. Link between notes
with relative markdown links. No index file.

## Format
```markdown
# Agent Note: <title>

Status: proposed | implemented | rejected — <one-line reason>

## Problem
## Decision          (proposed: "## Proposal")
## Alternatives considered
## Consequences      (proposed: "## Acceptance criteria" and "## Risks")
```
- `## Problem` is the motivation, readable without the solution.
- `## Decision` is present tense and describes what shipped.
- `## Alternatives considered` is mandatory: each real alternative and why it lost. Never
  invent alternatives.
- `## Consequences` records what the trade-off cost and what it bought.
- Add bespoke technical sections between these as needed.

## Keeping notes current
- When code changes a fact an implemented note states (path, name, default), update the
  note in the same change. Rewrite in place, don't append history.
- Never edit a note into a different decision. Write a new note, link both ways, and set
  the old one's status accordingly.
- State current facts only. No "previously" or "no longer", no commit or PR history.
- `tests/test_agent_notes.py` checks each note's file name, header, status against its
  folder and that folder's sections (an implemented note has no proposal sections or
  plan), and that relative links in `.agents/`, `docs/` and the top-level files resolve.
