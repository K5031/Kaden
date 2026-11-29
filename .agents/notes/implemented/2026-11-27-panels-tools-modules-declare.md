# Agent Note: Panels a Tools module declares

Status: implemented — a Tools module describes panels as plain data, the runtime carries them as events and in the snapshot, and a frontend draws them; read-only, buttons proposed apart

## Problem

What a Tools module keeps was visible only through the agent. The Bilibili account keeps
a login and followed channels: to see whom the life follows, the user had to ask it, which
costs a turn and tokens, and in Continuous interrupts its own time. Other apps let an
extension show its state beside the main view: VS Code has tree views (`contributes.views`
and a `TreeDataProvider` whose `onDidChangeTreeData` refreshes them). Kaden's frontends
know no tool by name, so a module had no way to show anything of its own.

## Decision

- **Contract (api.py).** `Panel(id, title, rows, note)` with `PanelRow(text, detail)`:
  plain data, so the headless wire carries it with no new code. `Tools.panels()`, an async
  iterator, optional (none by default): each item the module yields replaces all its
  panels, and it yields again whenever they change, as it decides (after a login, a
  follow, a poll).
- **Runtime.** From the first `start()` to close, one task per Tools module reads its
  panels (`_follow_panels`); ids are prefixed with the module's place, so two never
  clash. A change emits `PanelsChanged` (all panels, in module order) and is kept in
  `RuntimeSnapshot.panels`, as `ToolTitles` and `tool_titles` are. A failure is logged
  (`panels_failed`) and costs that module's panels only. Closing cancels the tasks and
  waits for them at most `cancel_grace_s`, as for watches; a runtime closed while it
  started starts none. Panels are per instance, not per
  conversation: a module's state, an account, outlives conversations.
- **Remote.** `RemoteRuntime._applied` follows `PanelsChanged`, so a child's cached
  snapshot (the life's, a sub-session's) has its panels.
- **Whose panels a view shows: those of the runtime it shows.** Continuous's World panel
  ([its world](2026-11-29-its-world.md)) shows the life runtime's, one section per panel
  (its title and note, then its rows; two of one title stay two), redrawn when they
  change. The work chats show none yet.
- **First user: the Bilibili account** (`bili_account.Account.panels`, through
  `ShellFilesTools.panels`): a "Bilibili" panel of the channels it follows (the first 50,
  each with its sign as the detail) and "Following N", read when the runtime starts
  reading, again after a follow, a login, a log out or a login Bilibili stopped taking,
  and every ten minutes (`FOLLOWS_S`); none without a login. A read that fails, an answer
  that is not JSON included, leaves the last one shown.
- Read-only. Buttons that run the module's own tools need the permission design kept in
  [panel buttons](../proposed/2026-11-29-panel-buttons.md).

## Alternatives considered

- **Webviews** (a panel as HTML in a browser engine, as VS Code webviews and MCP Apps'
  `ui://` resources). Any look is possible, but only the desktop has a browser engine,
  and Qt's adds a large dependency.
- **The runtime asks each module for its panels after every cycle**, as with
  `standing_watches`. No push, but a panel would go stale while Kaden is idle, when the
  user is most likely to look.
- **The module pushes through a callback the runtime hands it.** The same as the iterator,
  but a second way in beside `list_tools` and `execute`; the iterator also ends cleanly at
  close.
- **The whole design at once, buttons included.** Buttons run tools outside the agent and
  need the permission system's answer for a press; the user asked to see the life's
  subscriptions, which read-only panels give.

## Consequences

- A module can show its state without a turn; the life's follows show in its World panel.
- The contract grows by two dataclasses, one method, one event and one snapshot field.
- Rows have no picture or link yet; each part is added when a module needs it.
