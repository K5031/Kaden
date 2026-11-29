# Agent Note: Watches the user sees

Status: implemented — the runtime tells frontends its open conversation's watches, and the desktop lists them in the Tools pane with a stop button each

## Problem

A conversation's standing watches ([standing watches](2026-11-25-standing-watches.md),
[watches it writes itself](2026-11-29-watches-it-writes-itself.md)) were known to the
agent only: its prompt lists them, `TaskStop` ends one. The user saw a watch start as a
step in the transcript, and nothing after. Ahri's first watch replaced the due steps of
her plan, which showed in her view, with a script that wakes her at 09:30 and 19:00: her
routine moved from where the user could see it into a file. A watch runs unattended for
days, so the user should be able to see what is watching, how often it has woken the
agent, and stop it, without asking the agent (a turn, and in Ambient an interruption of
its own time).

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
- **`RuntimeAPI.stop_watch(watch_id)`**, the user's `TaskStop`: ends a watch the
  conversation started (KeyError for an unknown id, ValueError for one a module keeps,
  which ends when its module stops keeping it). A notice, "The user stopped watch w3
  (Monitor: daily clock).", goes into the conversation at once (hidden in a life's view,
  where the user did it), or once a turn under way ends (`_said_after_turn`, written
  before the conversation is left): the agent reads it at its next turn, which it does
  not start, so stopping one never costs a turn by itself. `watch_ended` is logged with `by`: `user`, `model` (TaskStop), `tools`
  (a module no longer keeps it) or `itself` (its tool said it cannot go on). The headless
  wire carries the command with no new code, as every RuntimeAPI command.
- **Counts are not kept on disk.** `watches.json` stays at its version; after a restart
  a watch shows "Not fired yet" until it fires.
- **Desktop.** The Tools pane (`desktop.panels.PanelsPane`) shows a "Watches" section
  first, above the modules' panels, folding as theirs do: a row per watch with `about`,
  or else its tool's title, as its text, "Fired 2 times, last at 19:00" (another day:
  "last on Nov 28 at 19:00"; never: "Not fired yet"; a kept one adds "kept by its
  tools") under it, and a stop button (`PaneRow.action`) unless a module keeps it. The
  Tools button shows while the view's runtime has panels or watches, in chats and in
  Ambient's view alike.

## Alternatives considered

- **Watches as a panel the runtime declares.** No new contract, but panels are the Tools
  modules' (read-only, by module), and buttons on them were declined
  ([panel buttons](../rejected/2026-11-29-panel-buttons.md)): they would change the
  agent's tools behind its back. Stopping a watch tells the agent, and needs no
  permission, since it only takes something away.
- **Back to the plan.** Ask the agent to keep a due step for each watch, so the plan
  shows its routine. It overrides how the agent chose to wake, and a watch on a feed has
  no time to show.
- **The counts kept in `watches.json`.** They would survive a restart, but the file's
  version would change, and Kaden refuses a store of another version, so every kept
  watch would be lost once.
- **Telling the agent at once**, a notice that starts a turn. It would know sooner, but
  each stop would cost a turn, and in Ambient spend its day on what the user already did.

## Consequences

- The user sees the agent's routine again, and can end a watch without a turn
  (`tests/test_watches.py`, `tests/test_desktop_window.py`).
- The contract grew by two dataclasses, one event, one snapshot field and one command.
- The pane redraws at each firing, at most 20 an hour per watch.
- After a restart the counts start over, so "Not fired yet" can stand for a watch that
  fired yesterday.
