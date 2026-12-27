---
name: kaden-commit
description: Commit or push a change to Kaden. Use before every commit and every push in this repository - the tests and ruff, then the commit; before a push, a fresh-agent review of everything not yet pushed.
---

# Committing to Kaden

## A commit

1. **Tests and lint.** A commit that changes only Markdown runs
   `uv run pytest -q tests/test_agent_notes.py` (note format and links) and nothing else.
   Any other commit runs both, and both must pass:
   ```bash
   set -o pipefail; QT_QPA_PLATFORM=offscreen uv run pytest -q 2>&1 | tail -3
   uv run ruff check
   ```
   `pipefail` matters: without it a piped `tail` hides a failing suite. If a desktop
   test fails at teardown with "no current event loop", run the suite again; if it keeps
   failing, check whether it fails on the last commit too before calling it unrelated.
2. **Commit** only when the user has said to, with a message that says what changed for
   the user, and the attribution lines the harness gives. A commit is not reviewed.

## A push

Push to `origin main` only when the user says so, and review first:

1. **Review.** `git fetch`, then a fresh subagent reviews what the push sends:
   `git diff origin/main...HEAD`, with `git log origin/main..HEAD` for the commits
   (`/code-review origin/main`, or an agent given that diff alone, not your conclusions),
   for bugs, redundant or dead code, patches that work around a problem instead of fixing
   it, and breaks of the rules in `AGENTS.md`. Text-only changes too. Keep it scoped to
   what changed.
2. **Fix what holds up.** Check each finding against the code before acting on it; a
   finding about behavior gets a test that fails without the fix. The fixes are a commit
   of their own, with the checks above; the user's go-ahead to push covers it, and it is
   not reviewed again.
3. **Push**, then the summary: name the review's findings you did not fix, and why.
