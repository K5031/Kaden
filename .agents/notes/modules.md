# Modules

How Kaden's modules are found, chosen and extended: installed Core, Memory, Tools and
Frontend modules picked by id, add-ons that bring optional dependencies, panels a Tools
module shows, and the headless frontend and print mode through which other programs
drive Kaden.

## Swappable modules from within the app

Status: implemented — installed Core, Tools and Frontend modules are chosen by id (in the app: the Core and Tools in the desktop app's settings, the Core and the frontend in Air's), applied at the next start; Memory only in config.toml

### Problem

Kaden's architecture makes Core, Memory, Tools and Frontend swappable, and users should be
able to write their own modules, frontends included. A different module meant editing
`[core]`, `[memory]`, `[tools]` or `[frontend]` in `config.toml` with a Python import path,
which a non-technical user cannot do, and Kaden could not list what is installed. The
settings screen offered only a fixed list of providers, and a frontend could not be chosen
at all, since a frontend cannot replace itself while it runs.

### Decision

#### Rule: runtime settings apply live, module settings at the next start

A setting is a **runtime setting** if the runtime itself reads it while running: model,
maintenance model, system prompt, budget, permissions. These apply live. A
setting is a **module setting** if it is only passed into a module's factory or read when
the module is built: which module of each kind, the API key, the Tools' starting `root`,
profiles, prices, context windows, base URLs, compaction options. These are saved
at once and apply at the next start of Kaden; the running instance keeps its modules until
then, so the user keeps working. There are no exceptions: nothing rebuilds a module while
Kaden runs, so module settings save in any state.

The per-model context window is a Core option (its `models` option); the runtime has no
copy of it.

#### Discovery: entry points

Installed modules are Python entry points, one group per kind: `kaden.cores`,
`kaden.memories`, `kaden.tools`, `kaden.frontends`. The entry point's name is the
module's id; its target is the factory, `factory(options, paths)`. Kaden's own modules
register the same way in `pyproject.toml`:

| Group | Built-in ids |
|---|---|
| `kaden.cores` | `anthropic`, `deepseek`, `openai` |
| `kaden.memories` | `sqlite` |
| `kaden.tools` | `shell-files` |
| `kaden.frontends` | `air`, `desktop` |

A provider is a Core entry: the DeepSeek and OpenAI profiles have their own factories
(`kaden.core.openai_compat:deepseek_factory`, `openai_factory`). A factory may carry
`display_name`; a Core factory `key_name` (its key's environment variable and keychain
entry); a frontend factory `kind`, `"terminal"` (the default) or `"window"`. Only entry
points whose package imports are listed (`runtime/modules.py`, `installed()`). Air's and
the desktop frontend's packages import PySide6 and qasync at the top, so they are listed
only where the `desktop` extra is installed.

#### Settings

- `Settings.modules` holds, per kind, a `ModuleChoice`: the id running now, the id chosen
  for the next start, and the installed modules (`ModuleInfo`: id, name, key name and
  whether a key is set, frontend kind). A module named by import path in `config.toml` has
  no id.
- `Settings.restart_needed` says saved module settings differ from the running instance;
  `restart_frontend` names the frontend Restart now brings up; `startup_error` says why the
  modules could not be built, and `already_open` marks the case where another Kaden holds
  the data folder, so frontends say to close it rather than to fix the settings.
  `work_folder` is the saved one.
- `SettingsUpdate.modules` maps kinds to installed ids (`ValueError` otherwise). Choices
  are saved under `[modules]` in `settings.toml`. A Core change also saves `model = ""`
  and `maintenance_model = ""`, so the new Core starts on its first model; model changes
  made while another Core waits apply live and are not saved.
- `api_key` goes to the keychain for the chosen Core and applies at the next start.
- `ModuleSettings` (`runtime/modules.py`) validates, saves and tracks this part for both
  runtimes.

#### Startup

- `kaden` builds the config from `config.toml`, then `settings.toml`, then command-line
  flags. A chosen module keeps `config.toml`'s options only when it is the module named
  there. Import paths in `config.toml` keep working.
- `run_instance` builds the frontend first, then Core, Memory and Tools. When they cannot
  be built (no key for a Core that needs one, a saved id that is not installed, bad
  options), the frontend runs on a `SetupRuntime` (`runtime/setup.py`): `settings()`
  carries `startup_error`, module settings and the runtime settings that need no Core
  (budget, permissions, system prompt) are saved, `restart()` tries again, and every other
  command raises `RuntimeStateError`. A frontend that cannot be built is replaced by the
  launcher's own one, which shows the error.
- First run is that case: Air opens its settings on Provider, the desktop app shows its
  welcome. The key is stored before the Core is constructed, and Restart now builds it.

#### Restart

- `RuntimeAPI.restart()` shuts the instance down as on quit (running tools end as by
  Stop); the event stream ends, so the frontend's `run()` returns. `run_instance` returns
  a `Restart` (frontend id and kind, the open conversation unless the Memory changes), and
  `launch()` in `__main__.py` builds the next instance in the same process, with the
  frontend starting in that conversation.
- `FrontendInfo.kind` says where a frontend runs: a terminal frontend in the terminal
  `kaden` (also `kd`) is started in, a window frontend in the window launcher
  (`kaden.window`). Kaden's own frontends, Air (the default; see
  [its note](air.md)) and the desktop app, are window
  frontends; a terminal frontend is one the user installed. Neither launcher knows
  a toolkit: each runs a frontend on the event loop its factory names (`event_loop`,
  default `asyncio.run`; Air and the desktop app name Qt's through qasync,
  `frontends/loop.py`, each in its own look), and a Restart to a frontend on another loop leaves the
  current one and starts that one (`__main__.run_frontends`). Unless the chosen frontend
  is a terminal one, `kaden` hands over to the window launcher at launch (as for Restart
  now, below) and returns; without a display it prints that there is none and that
  `kaden --headless` runs it for another program, and exits with an error. The window
  launcher, run directly or by a bundle, opens Air even with a saved terminal
  frontend, since a window cannot open a terminal.
- From a terminal frontend to a window frontend, when a display is available, Restart now
  ends the terminal frontend and `kaden` starts the window launcher
  (`python -m kaden.window`) as a detached process on the same data directory,
  config file and conversation. Without a display, `restart_frontend` stays the running
  one, and the notice says the chosen frontend will be used the next time Kaden is started
  on a computer with a display. From a window frontend to a terminal one, the window
  frontend says that frontend will be used the next time `kaden` is run in a terminal;
  Restart now restarts the window frontend for any other pending change.
- Frontends offer Restart now in their settings and after saving a module setting;
  `kaden.frontends.common.restart_notice` words what waits for it.

#### The frontend is offered in Air only

`kaden`, `kaden-desktop` and the app menu open the window launcher, which runs Air unless
another window frontend is saved; headless mode is for programs. Air's settings offer the
installed window frontends on their Kaden page
([its own settings window](air.md#its-own-settings-window)); the desktop app's settings
offer no frontend. A frontend
saved under `[modules]` in `settings.toml` or named in `config.toml` is still run by the
launchers and `restart()`, so a terminal frontend can be installed as a module.

#### Memory is not offered in the app

A different Memory module is a different archive: conversations and long-term memory of the
old one are not shown after the restart, and come back when the user switches back. That
is a choice of storage, not of how Kaden works, so the desktop app's settings offer the
Core and Tools only (`kaden.frontends.common.MODULE_LABELS`). Memory
stays a module: it is chosen with `[memory]` in `config.toml`, or by id through
`SettingsUpdate.modules` from any frontend that wants to offer it.

Code: `api.py` (`ModuleInfo`, `ModuleChoice`, `Settings`, `SettingsUpdate`,
`RuntimeAPI.restart`, `FrontendInfo.kind`), `runtime/modules.py`, `runtime/setup.py`,
`runtime/instance.py` (`run_instance`), `__main__.py` (`load_config`, `launch`,
`hand_over`, `run_frontends`), `window.py`, `frontends/loop.py`, `frontends/common.py`. Tests:
`tests/test_modules.py`, `tests/test_settings.py`, `tests/test_desktop_window.py`. User docs: `docs/settings.md`, `docs/desktop-app.md`,
`docs/development.md`.

### Alternatives considered

- **Offering Memory in the app too**, with a warning before saving. Built and removed:
  Kaden has one memory module, a switch only hides every conversation, and the warning
  had to explain why. Users who want another archive edit `config.toml`.
- **A terminal app shipped beside the desktop app,** chosen in Settings. Built and
  removed at the user's request: it was not used, and it was a second implementation of
  the conversation that had drifted from the one the desktop app and KFM share.
- **Swapping modules live, while running.** A frontend cannot replace itself, a different
  Memory under an open conversation has none of its messages, and the live Core swap needed
  quiescence checks and rollback. Restart-applied changes need none of that.
- **Rebuilding the running Core and Tools for a new key or work folder** (keeping them
  live as settings "of the running modules"). Two rules for module settings, and the live
  rebuild with its quiescence checks stays. The folder for new conversations applies live
  without a rebuild: the runtime hands each conversation's folder to the Tools when it
  opens it ([folders per conversation](conversations.md#a-folder-per-conversation)).
- **Typing an import path in the app** (`package.module:factory`). Works for any module
  with no registration, but non-technical users cannot know paths, and a typo is found only
  at the next start.
- **A plugin folder in the data directory** (drop `.py` files into `~/.kaden/plugins`).
  No packaging needed, but Kaden would execute whatever lands in that folder and has no
  dependency handling; entry points make installing the trust decision and resolve
  dependencies.
- **A supervisor process that restarts the instance.** Could restart without the launcher
  and open a terminal for a terminal frontend, but adds a process and a protocol.
- **Re-executing the launcher (`os.execv`) on restart.** Reloads changed module code, but
  needs the arguments rewritten to reopen the conversation and cannot be tested in-process;
  a loop in the launcher restarts the same way without leaving the process.
- **Stopping startup with a one-line message** when a module cannot be built. Fine for a
  developer, a dead end for a non-technical user who can only fix it in the app.
- **Keeping providers as a separate list beside Core modules.** Two ways to pick a Core
  confuse users and duplicate code; a provider is a Core with preset options.

### Consequences

- Any installed package can add a provider, Memory, Tools or interface that every frontend
  lists, with no config editing. Plugins are code: an installed module runs with the user's
  permissions, and listing only installed packages leaves the trust decision to
  installation, which users may not treat as one. The docs say so.
- Changing the provider or key needs a restart: a few seconds, and the
  conversation continues after it. A key is checked by the provider only after the
  restart, so the desktop welcome no longer rejects a bad key on the spot; the error shows
  when the conversation starts.
- The runtime lost the provider list, module rebuilding and quiescence checks, and gained
  a setup runtime and module discovery. `settings()` imports every installed module once
  per process, PySide6 included where the desktop extra is installed.
- Restarting in the same process keeps module code loaded at the first start; code
  changed on disk needs Kaden to be started again.
- Choosing Memory takes editing `config.toml`; nobody hides their conversations by
  picking from a list.
- A window frontend opens however Kaden is started where a display is, and a saved
  frontend never blocks a launch: the window launcher falls back to Air
  (`__main__.LAUNCHER_FRONTENDS`).
- The [settings note](desktop-app.md#settings-for-non-technical-users) describes the
  settings in these terms.

## Add-ons

Status: implemented — optional parts of Kaden the user installs and removes where they live in Settings, named as their tool, each bringing its dependencies and taking them with it

Related: [desktop app](desktop-app.md#a-qt-desktop-app),
[natural voice on the GPU](voice.md#a-natural-voice-on-the-gpu),
[the life's expressions](the-life.md#the-lifes-expressions),
[the board](the-board.md#the-life-writes-on-a-board),
[finding and installing tool servers](tools.md#finding-and-installing-tool-servers).

### Problem

Some of what Kaden can do is heavy and not everyone wants it: the natural voice needs
PyTorch (gigabytes), and the board, where Ahri writes out math, needs Qt's web engine
(Chromium, about 120 MB). As a Python extra alone, such a part is installed by hand
(`uv tool install … "Kaden[voice-gpu]"`), which a user who is not a developer cannot do
and cannot undo. The user wanted parts that declare their dependencies, and that can be
installed and removed with those dependencies following them.

An add-on is often two halves in two processes: a tool the agent calls (in the runtime's
process, which for Ambient is the life's own) and what the desktop app shows of it (the
board's window, in the desktop process). The heavy dependency is the second half's. The
two have to be present together, or the agent writes on a board nobody sees.

### Decision

#### What an add-on is

- **A declaration in Kaden** (`kaden.addons.ADDONS`): its name, which is its tool's
  (`Board`) or, without a tool, the name it already shows (`Chatterbox`, the voice
  provider); a one-line description of what it does (package names never show); the
  Python **extra** in `pyproject.toml` that holds its dependencies; an approximate
  download size; how to tell it is installed (a module that imports only with the extra,
  such as `PySide6.QtWebEngineWidgets`); and the least Python its packages install on.
- **Its tools and its display are Kaden's own code**, shipped always; only the
  dependencies are optional. A display is used only when its dependency loads; a tool is
  offered only where a display it needs is there (below).
- **Two add-ons:** **Chatterbox** (`voice-gpu`, the natural voice; Python 3.14) and
  **Board** (`board`: `pyside6-webengine`, pinned by it to Kaden's Qt; KaTeX is bundled
  as files, not a dependency).

#### Displays and tools in step

- A tool shown by the desktop names the display it needs: `ToolSpec.shown_in`
  (`"expression"`, `"board"`, one of `DISPLAYS`). The snapshot (`shown_tools`) and
  `ToolTitles.shown` carry what each tool is shown in.
- **A frontend says what it can show**: `FrontendInfo.shows`. The runtime offers a tool
  with `shown_in` only to a frontend that shows it. The desktop's displays are
  `desktop.shows()`: the expression always, the board once Qt's web engine loaded at
  start. The life's process is driven by the desktop, which starts it with them
  (`--shows`, validated against `DISPLAYS`). A headless Kaden shows nothing, and gets none
  of these tools, unless the program driving it declares displays with `--shows`.
- **Only for a life:** `ToolSpec.life_only`, offered only on a conversation with a life
  (the board is Ahri's).

#### Installing and removing

- **No page of its own: the button sits where the feature lives**, under its name with
  its download size (`settings.AddOnRow`): **Board** on the life's Tools page,
  **Chatterbox** under Voice provider on Settings' Voice page, as the provider is the
  app's. "Add-on" is Kaden's word, not shown.
- **The work is the window's** (`settings.AddOnWork`, kept by `MainWindow`), so closing
  Settings does not lose it: one at a time, uv's last line shown under a busy bar.
  **Cancel** while uv downloads; once it says "Prepared" (or "Uninstalled", "Installed")
  it is changing the environment and Cancel goes, as stopping then could leave it half done. A removal is never
  cancellable. Quitting while uv changes Kaden waits for it, then closes. Install or
  Remove follows the receipt's extras (`AddOnWork.has`), not what happens to import.
- **How**, by how Kaden was installed (`addons.found`, read when Settings opens):
  - **A uv tool from a checkout** (a `uv-receipt.toml` beside Kaden's environment naming
    an editable Kaden alone): `uv tool install` again with its source and Python, the
    extras changed and the app's own (`desktop`) always kept (`addons.command`); uv makes
    the environment match, so removing an add-on removes its packages too. uv is found on
    PATH or where it installs itself, which an app-menu start's PATH may lack.
  - **Too old a Python** for the add-on: the row says so; uv would install nothing of it.
  - **Anything else** (pip, PyPI, a packaged app, a receipt with `--with`, options or
    constraints): not offered; the row gives the command to run by hand. pip cannot take
    away what an extra brought, as uv does.
- **Restart Kaden**, once it is done, ends the app and starts it again as a new process
  (`addons.relaunch`, `kaden.window`'s `os.execv`): an install may also upgrade packages
  the app has loaded, which only a new process loads anew.
- **Nothing is run that the user did not click.** The agent cannot install an add-on.

### Alternatives considered

- **Extras installed by hand, documented.** No installer to keep; a non-developer cannot
  do it.
- **A Settings page listing the add-ons.** One place for all, but it separates a feature
  from where it is used, and there are few.
- **Named after their dependencies** (`pyside6-webengine`). Accurate, and meaningless to
  the user.
- **Every dependency always installed.** No installer, but gigabytes for a voice the user
  may not have the GPU for, and Chromium for a board they may not want.
- **Add-ons as separate packages from outside Kaden, with their own UI.** The general
  plugin system; a tool could bring its own window. Much larger: a UI plugin API for the
  desktop, versioning against Kaden. Kaden's own add-ons first.
- **The agent installs what it needs.** Convenient, but software installed on the user's
  machine without their click.
- **`uv pip install` into the tool's environment.** Simple, but outside uv's receipt: the
  next `uv tool upgrade` or reinstall drops it silently.

### Consequences

- On a uv install from a checkout, **Install** on the board adds `pyside6-webengine` to
  Kaden's environment and receipt; after **Restart Kaden** the desktop shows boards and
  Ahri has `Board`; **Remove** takes both away (`tests/test_addons.py`,
  `tests/test_desktop_window.py`, `tests/test_tool_displays.py`).
- An install from PyPI (`uv tool install "kaden[desktop]"`) cannot install add-ons from
  the app: its row gives the command. A receipt for a PyPI install could be reinstalled
  from the index too; not built.
- `uv tool install` rewrites the environment Kaden runs from while the app runs: nothing
  newly imported from it is safe until the restart, which the row asks for.
- The contract carries `ToolSpec.shown_in`, `ToolSpec.life_only` and
  `FrontendInfo.shows`.

## Panels a Tools module declares

Status: implemented — a Tools module describes panels as plain data, the runtime carries them as events and in the snapshot, and a frontend draws them; read-only (buttons declined)

### Problem

What a Tools module keeps was visible only through the agent. The Bilibili account keeps
a login and followed channels: to see whom the life follows, the user had to ask it, which
costs a turn and tokens, and in Continuous interrupts its own time. Other apps let an
extension show its state beside the main view: VS Code has tree views (`contributes.views`
and a `TreeDataProvider` whose `onDidChangeTreeData` refreshes them). Kaden's frontends
know no tool by name, so a module had no way to show anything of its own.

### Decision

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
  runtime has any (or watches: [watches the user sees](watches.md#watches-the-user-sees)), in a chat or in Continuous's view, opens it beside the conversation,
  one pane at a time with Made ([what it made](progress.md#what-it-made)). A collapsible section per panel (`PanelSection`): its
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
  the agent's tools behind its back ([panel buttons](#panel-buttons)).

### Alternatives considered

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

### Consequences

- A module can show its state without a turn; the life's follows show in its Tools pane.
- The contract grows by two dataclasses, one method, one event and one snapshot field.
- Rows have no picture or link yet; each part is added when a module needs it.
- The pane is as wide as Made (300 px); in a chat, beside the sidebar, a narrow window
  leaves the conversation less room while it is open.
- A section's icons take the theme's colours when drawn: after a theme change, at the
  panel's next change.

## Panel buttons

Status: rejected — acting on a module's state behind the agent's back leaves it believing what is no longer true; the user asks the agent instead (the user, 2026-11-29)

### Problem

Panels ([panels a Tools module declares](#panels-a-tools-module-declares))
show what a module keeps, read-only. To act on it (stop following a channel, log out),
the user asks the agent, which costs a turn and, in Ambient, interrupts its own time.

### Decision

Not built. The proposal was `PanelButton(id, label, tool, arguments, confirm)` on a
panel's rows, and `RuntimeAPI.press(panel_id, button_id)` running the module's own tool
outside the agent's turn, through the permission system (DENY, never-rules, a parent's
ceiling, protected paths and hooks as for any call; the press standing in for the
person's answer otherwise), unseen by the transcript. First users: Unfollow on a
Bilibili channel and Log out.

The user declined it. A module's tools are the agent's side of the world: a press
changes what the agent relies on (a channel it follows, a login its watches use) without
its knowing, so it goes on believing what is no longer true until something fails. Asking
the agent ("unfollow X") keeps what it knows true, for the cost of one turn, and the
actions in question are rare. The watches listed in the Tools pane are read-only for the
same reason ([the agent owns its working
state](continuous.md#the-agent-owns-its-working-state)).

It also cost more than it gave: every press needs the permission system's answer, since
RuntimeAPI is driven by programs too (headless, the wire, a parent Kaden), so a press is
no proof that a person clicked.

### Alternatives considered

- **Buttons that send the agent a message** ("Unfollow X") instead of calling a tool. The
  agent stays informed, but it is the same as typing the request, with a button's
  promise that it will happen.
- **Telling the agent of each press at its next turn.** It would learn of the change, but
  after the fact, and still a second way to act on its tools beside its own.
- **No gate for a press**, as a person clicked it. RuntimeAPI is also driven by programs,
  so a press is no proof that a person clicked.

## Headless units and the fleet bridge

Status: implemented — a headless frontend lets another program drive a Kaden instance over stdio; the fleet manager (KFM) is that program, a separate project not yet built

### Problem

The user's direction (2026-11-10) is a fleet of Kaden units, in ranks, that work without
supervision: supervisors spawn subordinates, give them work, verify it, and
escalate what they cannot resolve, up to a human at the top. A unit must be spawnable
headless, report back, keep to the budgets and permissions it is given, and be paused or
killed at any time. Communication may go through the KFM instead of directly between
units.

One Kaden already did a unit's work: it takes a task, keeps a plan and reports on work
it started ([duties](continuous.md#duties), since removed, gave it standing
work too). Running one from another program was not possible:

- **No way to drive it from outside.** The only frontend was the desktop window, for a
  person at a screen. Spawning `kd` as a subprocess gave the spawner no
  structured way to send a message, answer a prompt or stop it.
- **No way to watch it from outside.** A supervisor must verify work, which means reading
  the subordinate's plan, state and, when needed, its transcript, while it runs. The
  runtime API has all of this (`snapshot`, `history`, `events`), but only in-process.
- **Questions and prompts reached nobody.** The agent's questions and permission prompts waited
  for the person at the screen, and a non-interactive frontend refuses every call that
  would prompt.

### Decision

Kaden has one module for this, a headless frontend; everything about fleets belongs in
the KFM, a separate program that drives units through it. Kaden stays one agent per
process and knows nothing of ranks, teams or other units (SPEC 10.2).

#### The headless frontend

- `kaden.frontends.headless`, run by `kaden --headless`, which replaces the frontend
  for that run whatever is saved. It is not an installed frontend: a person never picks it
  in Settings and is left with a Kaden that ignores the keyboard.
- **Channel:** JSON-RPC 2.0, one message per line, on stdin and stdout. The framing MCP's
  stdio transport uses, so the KFM can use an existing JSON-RPC library and knows when a
  unit dies (its pipe closes). At start the frontend keeps the channel's file descriptors
  and points the process's own stdin at /dev/null and stdout at stderr, so no library
  print or subprocess can corrupt the channel.
- **Requests are RuntimeAPI's commands,** read from the protocol itself: a request names a
  command (every one but `events`, which are notifications, and `restart`), its
  parameters are decoded by the command's type hints, and it runs in its own task. The
  runtime's refusals are error -32000 with its message and the exception's class. A new
  command needs no channel code.
- **Events are notifications:** every `EventEnvelope`, with its `seq`, so a client
  recovers from a gap the way the desktop app does.
- **Encoding:** API dataclasses as JSON objects with their class name under `"type"`,
  enums as values, so a new field needs no protocol code.
- **Prompts are answered over the channel.** The frontend declares
  `interactive_permissions=True`: a permission prompt (`PromptOpened`) goes out as an event and the
  client answers with `respond`. With `--unattended` it declares none, and `--subagents`
  hosts sub-sessions ([subagents for Continuous](subagents.md#subagents-for-continuous)).
- **Launch options:** `--conversation` starts in that conversation; a client starts a
  new one with `start` and gives it its task with `send`, as the desktop app does its
  sub-sessions ([no duty mode](continuous.md#no-duty-mode)). A conversation that cannot
  open is reported on stderr and the unit quits. Budget, permissions and model come from
  the unit's `config.toml`, which the spawner writes into the unit's data folder, so they
  persist with the usage they limit.
- **Quitting:** stdin closing answers what was already asked, then shuts the instance
  down as on quit (running calls cancelled or abandoned, never interrupted).

The user page is `docs/headless.md`.

#### What the KFM does (a separate project, not built)

Recorded so the frontend covers it:

- **Spawning:** one process per unit, each with its own data folder and `config.toml`
  (model per rank or team, budget, permission policy clamped by the inherited ceiling).
- **Supervisor tools over MCP.** The KFM runs an MCP server per supervising unit, added
  to that unit as a tool server: `spawn_unit`, `list_units`, `read_plan`,
  `read_transcript`, `send_to_unit`, `answer_unit`, `stop_unit`. Kaden runs MCP servers
  already, so it needs nothing new. The KFM decides which tools a unit gets, which is
  where ranks are enforced (a K4 can only spawn and see K3s).
- **Watching, by three rules:**
  - **Read-only.** Reading a unit never changes what it does; changing it is a message,
    which the unit sees like any other.
  - **Plan first, transcript on demand.** `read_plan` is cheap and comes first;
    `read_transcript` costs the supervisor its own context and money, so it pages and is
    asked for only when the plan is not enough.
  - **Scoped by rank.** A supervisor sees the units below it; a human sees every unit.
- **Escalation.** A unit's questions and permission prompts go to its supervisor, which
  answers or escalates one rank up, to the human only at the top. Actions with real-world
  effect (publishing, payments, outbound messages) go to the human unless the human
  granted them explicitly.
- **Failure handling.** A unit that dies, stalls or fails is respawned, reassigned or
  escalated by its supervisor; the KFM tells the supervisor through its MCP server.
- **Pause and kill.** Pause is `stop`. Kill is `stop`, then closing stdin, then the
  process signal if it does not exit within the grace period.

### Alternatives considered

- **An HTTP server per unit** (REST or WebSocket). Reachable from anywhere, but every unit
  needs a port, authentication and a way to find it, and a local unit gains nothing from
  the network. Stdio ties the unit's life to the spawner's pipe.
- **A Unix socket per unit.** No ports, but the spawner still has to find the socket and
  notice when the unit dies; a pipe gives both.
- **Units talking to each other directly,** each a server and a client. No bridge to
  build, but every unit would need fleet logic (who it may talk to, escalation, ranks),
  and the runtime would have to know other units exist. The user's direction suggests the
  bridge.
- **Several units in one process,** one runtime each. Cheaper to start, but a crash takes
  down the fleet, kill depends on cooperative cancellation, and SPEC 4.3 has one agent per
  process.
- **The KFM as a Kaden module.** One install, but the runtime would carry fleet concepts
  every single-user Kaden pays for.
- **Supervisors launching `kd` with their shell tool** (SPEC 10.1, possible already). No
  new code, but no structured channel: the supervisor cannot read a plan, answer a prompt
  or tell a stalled unit from a busy one.
- **An installed `headless` frontend,** chosen like the others. One mechanism fewer, but
  Settings would offer it to people, and choosing it leaves a Kaden that answers only
  JSON.
- **Leaving stdio as it is.** Simpler, but any library that prints, or a subprocess that
  inherits stdin, would corrupt the channel or eat its requests.

### Consequences

- A program can run Kaden units without a screen, give them work, watch every
  step, answer their prompts and questions, and stop them (see also [a print
  mode](#a-print-mode-for-agents-and-scripts), for a script or an agent with a shell).
- **The protocol is a contract.** The KFM depends on it, so renaming an API type or field
  changes the wire format; additions stay compatible.
- **Prompts may wait forever** if the client does not answer them. Kaden waits as it does
  for a person; the KFM must route every one.
- **Cost multiplies with ranks.** Every supervisor reading plans and transcripts spends its
  own budget. Plan first and paging keep it bounded; the KFM should start with two ranks.
- Token deltas are sent too, which a supervisor rarely needs; on a local pipe the volume
  is small.

## A print mode, for agents and scripts

Status: proposed — `kaden -p "task"` runs one task and prints the final reply, as `claude -p` does, with the spending and permissions of the Kaden that started it passed down

### Problem

Another program can drive Kaden only through the headless frontend ([headless
units](#headless-units-and-the-fleet-bridge)): start it, speak JSON-RPC on its
stdin and stdout, start a conversation, send the task, follow its events, read the
reply, and answer its prompts, which wait until someone does. That suits a fleet manager or the desktop app, not a script, a cron job or an
agent that has only a shell. Claude Code covers that case with print mode: `claude -p
"task"` runs non-interactively and prints the result
(https://code.claude.com/docs/en/headless).

Continuous hands work to subagents with the chats' `Agent` tool ([subagents for
Continuous](subagents.md#subagents-for-continuous)); a script, a cron
job or another agent with only a shell still has no way in. Two things stand in the way
besides the command: a Kaden started from a shell pays for itself, outside the limits of
the Kaden that started it, and nothing bounds how deep such Kadens may start others.

### Proposal

- **`kaden -p TEXT`** (`--print`): a new conversation in the data folder (`--data-dir`,
  default as now), TEXT as its first message, run until the turn ends with no background
  work left, as a sub-session is done; the final reply on stdout, nothing else; exit 0, or
  non-zero with the failure on stderr (budget spent, model error, Stop by a signal). The
  options of a normal start apply (`--model`, `--permissions`, `--config`, and
  `--conversation ID` to continue one instead), and a new `--max-cost` sets its spending
  limit.
- **Nobody answers.** Print mode runs a frontend of its own that declares no interactive
  permissions (`FrontendInfo.interactive_permissions=False`, which makes the runtime deny
  what would prompt). AskUserQuestion, ExitPlanMode and the
  other prompts are answered as unanswerable, as Stop ends them, so the agent goes on
  without; the reply says what it could not do. `--unattended` does this today for the
  life's subagents; print mode implies it.
- **The parent's limits pass down**, by environment, as the permission ceiling does
  (`KADEN_PERMISSION_CEILING`): a Kaden started by a tool of another Kaden gets the
  parent's ceiling, at most the parent's spending left (its budget, or a life's daily
  amount left) as its own limit, and a depth one more than the parent's; past a depth of
  3 it refuses to start. The new variables are named in `api.py` beside
  `PERMISSION_CEILING_ENV`, and tools that launch subprocesses pass them through as they
  pass that one. A life's own process starts without the app's ceiling
  (`life.Life._prepare`), so what it starts gets the life's own policy as its ceiling.
- **The child's spending is charged to the parent.** The parent's runtime sets a report
  file in the child's environment; the child writes what it has spent there as it goes,
  and the parent charges it when the tool call that started the child ends (its own
  time, for a life's own turn), so a life's daily amount covers the Kadens it started.

### Alternatives considered

- **The `Agent` tool only.** What the life uses ([subagents for
  Continuous](subagents.md#subagents-for-continuous)), but only a Kaden
  can call it; a script or another program's agent cannot.
- **A script over `--headless`.** Works today with no change, but each agent writes its
  own JSON-RPC client, and the spending escapes the parent's limits all the same.
- **The fleet manager (KFM).** The place for ranks, verification and escalation between
  units ([headless units](#headless-units-and-the-fleet-bridge)), but a separate
  program not yet built; a print mode is useful without it, and the KFM can use it.
- **Leaving the spending uncounted, with `--max-cost` only.** Simpler, but a life could
  spend any amount by starting Kadens; its daily amount would mean nothing.

### Acceptance criteria

- `kaden -p "say hi"` prints the reply and exits 0; an exhausted budget, a model failure
  or a refused start exits non-zero with the reason on stderr and nothing on stdout.
- A call that would prompt is refused, and the run goes on to its reply.
- Started from a Kaden's Bash: the child's permissions are at most the parent's, its
  spending limit at most what the parent has left, and what it spent is charged to the
  parent once the call ends (a life's day included); a fourth level refuses to start.
- `docs/headless.md` (or a page of its own) shows the command for scripts and agents.

### Risks

- **A spec and contract change:** SPEC says launched instances "have their own
  independent budgets", and `api.py` names the variables tools must pass through; both
  change with this.
- **"Knows nothing of other units"** ([headless
  units](#headless-units-and-the-fleet-bridge)): passing limits down and charging
  spending back makes a Kaden aware of the Kadens it started, if only through its
  environment and a report file; the permission ceiling already does the first half.
- **Spending reported late or not at all:** a child killed before it writes its report,
  or one started in a way that drops the environment (`env -i`, a container), is not
  charged; the limit it was given still bounds it.
- **A slow, silent tool call:** a long task holds the shell call; Bash's timeout (10
  minutes at most) ends it, so long work goes in the background (`run_in_background`).
- Each child is a full Kaden process, with its own data folder: starting one costs
  seconds, and data folders pile up unless the caller removes them.
