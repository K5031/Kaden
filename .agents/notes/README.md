# Agent Notes

Design decisions live here as **Agent Notes**: the why and what was given up, which code
and docs can't carry. There is one note per feature, named after it (`air.md`,
`voice.md`), so the reasons behind a feature are found by opening its note. `.agents/`
keeps no running log beside them: a note is rewritten when its facts change, so it stays
as long as the decisions need, and nothing grows by history.

## When to write
- Only for lasting decision rationale that code, tests and docs don't explain. Skip
  mechanical or local changes. Small choices (a default, a format, a timeout) are stated
  by the code and its tests; where one needs its reason kept, it goes in the decision it
  belongs to.
- For a new feature or a change of approach, write the proposed decision before coding,
  in the note of its feature. A new note only for a feature no note covers.
- A place where `SPEC.md` or `api.py` is ambiguous, contradictory or wrong is a proposed
  decision too, in the note of the feature it touches: what, where, what the code assumes
  meanwhile, and the proposed fix. When the spec settles it, the decision is deleted (the
  spec now says it) or, if the fix needed a decision of its own, becomes implemented.
- A decision that spans features sits in the note of the feature that owns its mechanism;
  the other notes link to its section.
- Before changing architecture, adding a dependency or switching approach, read the note
  of the feature. If the change contradicts an implemented decision, flag it and ask.

## Layout
`.agents/notes/<feature>.md`. No index file: the folder's list of names is the index.
Link between notes with relative markdown links to a decision's section
(`air.md#a-global-shortcut`).

## Format
```markdown
# <Feature>

<What the feature is, in a few lines.>

## <Decision>

Status: implemented | proposed | rejected — <one-line reason>

### Problem
### Decision          (proposed: "### Proposal")
### Alternatives considered
### Consequences      (proposed: "### Acceptance criteria" and "### Risks")
```
- Every `##` section is one decision, and opens with its `Status:` line.
- `### Problem` is the motivation, readable without the solution.
- `### Decision` is present tense and describes what shipped.
- `### Alternatives considered` is mandatory: each real alternative and why it lost.
  Never invent alternatives.
- `### Consequences` records what the trade-off cost and what it bought.
- A rejected decision needs only Problem and Alternatives considered. Keep it only if it
  prevents a tempting mistake, otherwise delete it.
- Add bespoke `###` sections between these as needed.

## Keeping notes current
- When code changes a fact a note states (path, name, default), update the note in the
  same change. Rewrite in place, don't append history.
- Never edit a decision into a different one. Write the new decision, link both ways, and
  set the old one's status accordingly.
- A decision changing status rewrites it to the new skeleton and updates its `Status:`
  line in the same change.
- State current facts only. No "previously" or "no longer", no commit or PR history.
- `tests/test_agent_notes.py` checks each note's name and title, each decision's status
  line and the sections its status needs (an implemented one has no proposal sections or
  plan), and that relative links and their anchors in `.agents/`, `docs/` and the
  top-level files resolve.
