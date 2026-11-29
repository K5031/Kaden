# Agent Note: Panels a Tools module declares

Status: implemented — a Tools module describes panels as plain data, the runtime carries them as events and in the snapshot, and a frontend draws them; read-only (buttons declined)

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
- **Whose panels a view shows: those of the runtime it shows**, in a pane of their own
  (`desktop.panels.PanelsPane`): a **Tools** button in the header while the view's
  runtime has any (or watches: [watches the user sees](2026-11-29-watches-the-user-sees.md)), in a chat or in Continuous's view, opens it beside the conversation,
  one pane at a time with Made ([what it made](2026-11-29-what-it-made.md)). A collapsible section per panel (`PanelSection`): its
  icon (`Panel.icon`, one of `TOOL_ICONS`), title and note in a header that folds it, its
  rows under it; folding is kept by the panel's id while the app runs, and two of one
  title stay two; a click anywhere on a header folds it. Redrawn when they change. As VS
  Code stacks extensions' views in one sidebar, never a window per module. Switching
  between a chat and Continuous's view closes the pane, as Made, so it never shows one
  view's panels in the other's.
- **First user: the Bilibili account** (`bili_account.Account.panels`, through
  `ShellFilesTools.panels`): a "Bilibili" panel of the channels it follows (the first 50,
  each with its sign as the detail), "Following N" and the video icon, read when the runtime starts
  reading, again after a follow, a login, a log out or a login Bilibili stopped taking,
  and every ten minutes (`FOLLOWS_S`); none without a login. A read that fails, an answer
  that is not JSON included, leaves the last one shown.
- Read-only. Buttons that run the module's own tools were declined: they would act on
  the agent's tools behind its back ([panel buttons](../rejected/2026-11-29-panel-buttons.md)).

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
- **Module panels inside Continuous's World panel** (the first version). That panel
  is what the life made, and a chat's modules had nowhere to show.
- **A button and a pane per module**, as a window each. With several modules, as many
  buttons in the header; sections in one pane hold any number.
- **The whole design at once, buttons included.** Buttons run tools outside the agent and
  need the permission system's answer for a press; the user asked to see the life's
  subscriptions, which read-only panels give.

## Consequences

- A module can show its state without a turn; the life's follows show in its Tools pane.
- The contract grows by two dataclasses, one method, one event and one snapshot field.
- Rows have no picture or link yet; each part is added when a module needs it.
- The pane is as wide as Made (300 px); in a chat, beside the sidebar, a narrow window
  leaves the conversation less room while it is open.
- A section's icons take the theme's colours when drawn: after a theme change, at the
  panel's next change.
