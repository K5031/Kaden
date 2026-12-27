---
name: kaden-commit
description: Commit a change to Kaden. Use before every commit in this repository - a fresh-agent review when the change is large or reviews are due, the tests and ruff, then the commit itself.
---

# Committing to Kaden

1. **Review, when due.** A fresh subagent reviews (`/code-review`, or an agent given the
   diff alone, not your conclusions) for bugs, redundant or dead code, patches that work
   around a problem instead of fixing it, and breaks of the rules in `AGENTS.md`. It is
   due when either holds:
   - **The change is large:** more than 400 lines changed outside Markdown
     (`git diff --numstat HEAD -- . ':!*.md'`, staged and unstaged). It reviews this diff.
   - **Nine commits went by unreviewed,** so this is the tenth. It reviews everything
     since the last reviewed commit (`git diff <that commit>`), this change included.
   A reviewed commit ends its message with the line `Reviewed: fresh agent`, before the
   attribution; find the last with `git log -1 --grep='^Reviewed: fresh agent'`. Where
   none carries it, count from `a1382eb`, the last commit reviewed under the earlier
   every-commit rule. The user can ask for a review at any time.
2. **Fix what holds up.** Check each finding against the code before acting on it; a
   finding about behavior gets a test that fails without the fix.
3. **Tests and lint.** A commit that changes only Markdown runs
   `uv run pytest -q tests/test_agent_notes.py` (note format and links) and nothing else.
   Any other commit runs both, and both must pass:
   ```bash
   set -o pipefail; QT_QPA_PLATFORM=offscreen uv run pytest -q 2>&1 | tail -3
   uv run ruff check
   ```
   `pipefail` matters: without it a piped `tail` hides a failing suite. If a desktop
   test fails at teardown with "no current event loop", run the suite again; if it keeps
   failing, check whether it fails on the last commit too before calling it unrelated.
4. **Commit** only when the user has said to, with a message that says what changed for
   the user, and the attribution lines the harness gives. Push to `origin main` only when
   the user says so.
5. **Summary.** Say whether a review ran, and if not, how many commits until the next.
   Name the review's findings you did not fix, and why.
