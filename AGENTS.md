# Kaden

Modular AI agent application. It is built to work without supervision, also headless and
driven by another program. Read before coding:
- `SPEC.md`: product requirements: what Kaden does.
- `src/kaden/api.py`: normative module contracts (Core, Memory, Tools, Frontend, RuntimeAPI). Spec section 16 summarizes the behavior it cannot express.

## Stack
Python 3.14 (`requires-python >= 3.12`), asyncio, uv, pytest + pytest-asyncio, ruff. SQLite (stdlib, FTS5) for the Memory archive.

## Rules
- Define expected behavior as a test before implementing it.
- The runtime owns orchestration; modules never call each other.
- No speculative abstractions, no features the user has not asked for, no unrequested refactoring.
- No migration or compatibility code for older data folders, settings or flags. A store of another schema version is refused.
- Prefer established libraries over custom mechanisms.
- Modules must never block the event loop.
- Memory archive: append-only, full-fidelity, schema-versioned. The exceptions are deletion the user explicitly asks for, and long-term memory notes, which the agent may also delete (with their revisions) when they are no longer true: a note is the agent's own working knowledge, and a wrong one kept would mislead every later conversation. Messages stay either way.
- Each instance writes a JSONL event log of runtime decisions (state changes, tool starts, stops, budget checks).

## Ambiguity
If the spec or `api.py` is ambiguous, contradictory or wrong, do not silently work around it. Record it as a proposed decision in the Agent Note of its feature (what, where, proposed fix) and continue with the most reasonable reading.

## Documentation
`docs/` is the user wiki: concise, plain language, organized by what a reader wants to do. When a change alters user-facing behavior (commands, keys, settings, defaults, limits), update the affected page in the same change. Working records go in `.agents/`, never in `docs/`.

## Agent Notes
Design decisions live in `.agents/notes/` as **Agent Notes**, one per feature (`air.md`, `voice.md`): the why and what was given up, which code and docs can't carry. Read `.agents/notes/README.md` before writing or changing one. Before changing architecture, adding a dependency or switching approach, read the note of the feature; if the change contradicts an implemented decision, flag it and ask.

`.agents/` holds only the notes, `skills/` (workflows, also at `.claude/skills/`) and `todo.md` (what is wanted and not started). No running logs: a choice that needs its reason kept goes in the note of its feature.

## Layout
Each module is a folder named after it in the folder for its kind (`src/kaden/<kind>/<module>/`, `__init__.py` exports `factory`). Code shared by several modules of a kind sits in the kind folder, not in a module. See `docs/development.md#layout`.

## Code style
Professional, typed, concise. Comments only where needed to understand the code.

## Committing and pushing
Follow the `kaden-commit` skill (`.agents/skills/kaden-commit/SKILL.md`): before a commit, the checks (the full suite and ruff; only the notes test for a Markdown-only change); before a push, a fresh subagent reviews everything not yet pushed. In your summary after a push, name findings you did not fix and why.

## Commands
- `uv run pytest`
- `uv run ruff check`
