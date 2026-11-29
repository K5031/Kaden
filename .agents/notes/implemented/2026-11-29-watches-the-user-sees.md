# Agent Note: Watches the user sees

Status: implemented — the runtime tells frontends its open conversation's watches, and the desktop lists them, read-only, in the Tools pane

## Problem

A conversation's standing watches ([standing watches](2026-11-25-standing-watches.md),
[watches it writes itself](2026-11-29-watches-it-writes-itself.md)) were known to the
agent only: its prompt lists them, `TaskStop` ends one. The user saw a watch start as a
step in the transcript, and nothing after. Ahri's first watch replaced the due steps of
her plan, which showed in her view, with a script that wakes her at 09:30 and 19:00: her
routine moved from where the user could see it into a file. A watch runs unattended for
days, so the user should be able to see what is watching and how often it has woken the
agent, without asking it (a turn, and in Ambient an interruption of its own time).

## Decision

- **Contract (api.py).** `WatchInfo(id, tool, about, kept, fired, last_fired_at)`: its
  id, its tool's name, what the call said it watches (Monitor's `description`; None for
  a tool without one), whether a Tools module keeps it, and how often and when it last
  fired since this runtime started (what it saw: its failures and its end are
  not counted). `RuntimeSnapshot.watches` and a `WatchesChanged`
  event carry the open conversation's, as `panels` and `PanelsChanged` carry panels:
  emitted when one starts, ends or fires, and when another conversation opens, each time
  only if the list differs from the last one said (`_watches_changed`).
  `RemoteRuntime._applied` follows it, so the life's and a sub-session's snapshots have
  them.
- **Read-only.** The agent changes its watches; the user who wants one stopped asks it
  ([the agent owns its working state](2026-11-29-the-agent-owns-its-working-state.md)).
  `watch_ended` is logged with `by`: `model` (TaskStop), `tools` (a module no longer keeps
  it) or `itself` (its tool said it cannot go on).
- **Counts are not kept on disk.** `watches.json` stays at its version; after a restart
  a watch shows "Not fired yet" until it fires.
- **Desktop.** The Tools pane (`desktop.panels.PanelsPane`) shows a "Watches" section
  first, above the modules' panels, folding as theirs do: a row per watch with `about`,
  or else its tool's title, as its text, "Fired 2 times, last at 19:00" (another day:
  "last on Nov 28 at 19:00"; never: "Not fired yet"; a kept one adds "kept by its
  tools") under it. The
  Tools button shows while the view's runtime has panels or watches, in chats and in
  Ambient's view alike.

## Alternatives considered

- **Watches as a panel the runtime declares.** No new contract, but panels are the Tools
  modules' (read-only, by module), and buttons on them were declined
  ([panel buttons](../rejected/2026-11-29-panel-buttons.md)): they would change the
  agent's tools behind its back.
- **Back to the plan.** Ask the agent to keep a due step for each watch, so the plan
  shows its routine. It overrides how the agent chose to wake, and a watch on a feed has
  no time to show.
- **The counts kept in `watches.json`.** They would survive a restart, but the file's
  version would change, and Kaden refuses a store of another version, so every kept
  watch would be lost once.
- **A stop button on each watch**, telling the agent at its next turn (built first). A
  watch is the agent's choice of what to attend to; stopping it, even with a notice, is
  changing its working state behind its back, which the user declined for panel buttons
  too. A runaway watch is already ended at 20 firings an hour.

## Consequences

- The user sees the agent's routine again without a turn (`tests/test_watches.py`,
  `tests/test_desktop_window.py`); to end a watch, they ask the agent.
- The contract grew by two dataclasses, one event and one snapshot field.
- The pane redraws at each firing, at most 20 an hour per watch.
- After a restart the counts start over, so "Not fired yet" can stand for a watch that
  fired yesterday.
