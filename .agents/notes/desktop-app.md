# Desktop app

The desktop app (`kaden.frontends.desktop`) is the full window frontend: work chats in a
sidebar, Continuous's view of the life, inline prompts, one Settings window, themes of
the user's own, and a tray that keeps Kaden running with the window closed. It shares
its view model, voice, mascot and Qt loop with [Air](air.md#one-box-for-ambient), the
default window frontend. Related: [voice](voice.md), [mascot](mascot.md).

## A Qt desktop app

Status: implemented — a PySide6 (Qt Widgets) frontend on a qasync event loop, packaged with Briefcase

### Problem

Kaden is meant for people who never open a terminal, and the user chose a desktop app as
the first graphical frontend, before any web frontend
([settings note](#settings-for-non-technical-users)). Without one, using Kaden
means installing Python and uv and working from a shell. Settings live in the runtime
(`RuntimeAPI.settings()` / `update_settings()`), so a frontend can offer them; what was
missing was an app a person can open by double-clicking, set up by pasting an API key, and
chat with.

The app has to meet the runtime's rules. The runtime runs on asyncio and must never be
blocked. Late-attach recovery follows the `RuntimeSnapshot` order. Loosening permissions
and raising or removing the spending limit need the user's confirmation first.

### Decision

#### Toolkit: PySide6 Qt Widgets on a qasync loop

The app (`kaden.frontends.desktop`) is built on PySide6 (LGPL-3.0) Qt Widgets; its
conversation needs no QtWebEngine, which only the board loads (the optional `board`
extra, set up before the application in `desktop/loop.py`). The asyncio loop is qasync's `QEventLoop`, so Qt and the runtime share one
loop on the main thread.

- **One loop, no threads.** The desktop app's `run_on_qt` (`desktop/loop.py`) sets up the
  `QApplication` with its theme through the window frontends' shared loop
  (`frontends/loop.py`: `loop.prepare`, then `loop.run`, which runs
  `asyncio.run(main, loop_factory=QtEventLoop)`); Qt is set up once per process, so a
  switch to Air starts a new one ([one box for Ambient](air.md#one-box-for-ambient)). Runtime tasks, Core streams,
  `asyncio.to_thread` and the shell tool's subprocesses run as under plain `asyncio.run`.
  Qt signals call into coroutines with `asyncio.create_task`.
- **`QtEventLoop`** is qasync's loop with fixes of Kaden's own (garbage collection on the
  Qt thread, callbacks left for the next run, the `context` argument on Python 3.15,
  timers killed on close); its docstring says why each is needed. Without the one on
  close, the test suite crashed about one full run in three.
- **Rich text without a web engine.** `QTextBrowser.setMarkdown` renders Markdown, tables
  and code blocks included, so the conversation needs no web engine.
- **Dependencies:** the `desktop` extra in `pyproject.toml`: PySide6 (essentials, and
  addons for the voice's audio), `qasync`, `pygments`, `markdown-it-py` and
  `mdit-py-plugins`, and the voice's `sherpa-onnx`, `sherpa-onnx-core` and `numpy`.

#### Launching

A GUI toolkit's loop must be the one that runs, so a frontend's factory may carry an
`event_loop`: a callable that runs a coroutine to completion (`api.Frontend`; the launcher
reads it with `frontend_loop`). The desktop factory's is `run_on_qt`.

- `kaden-desktop` (`kaden.window:main`), the window launcher, reads `config.toml` and
  `settings.toml` with the same `load_config` as `kaden` and runs the saved frontend when
  it is a window frontend, else [Air](air.md#one-box-for-ambient). `kaden` with a display hands over to
  `python -m kaden.window`.
- A Briefcase bundle runs `python -m kaden_desktop`, which calls the same `main`, or the
  command launcher when run as `kaden` or `kd`.
- The Tools start in the folder Kaden is started in, or the saved work folder; each new
  chat is then given a folder of its own
  ([a desktop chat is given its folder](conversations.md#a-desktop-chat-is-given-its-folder)).
- `setQuitOnLastWindowClosed(False)`: the runtime shuts down before the loop stops.
  Closing the window keeps Kaden in the tray ([close to tray](#close-to-tray)).
- A second launch shows the window already open (`frontends/single.py`).
- A failure to start shows in a dialog, since a double-clicked app has no visible stderr.

#### Talking to Kaden

The app is an ordinary `Frontend` with `interactive_permissions=True`. It has two layers:

- **A view model with no toolkit** (`frontends/viewmodel.py`, shared with other window
  frontends): it turns `EventEnvelope`s into
  conversation state (entries, the stream in progress, steps, prompts, status), and holds
  the recovery logic and the settings form. It is tested without a display, against the
  runtime with `ScriptedCore` and `FakeTools`, and is the part a web frontend could reuse.
  Toolkit-free helpers every frontend can use sit in `kaden.frontends.common`:
  permission labels, money formatting, `loosening()`, step sentences.
- **Qt widgets** render that state: `window.py` (the main window, load and save), with
  `widgets.py`, `sidebar.py`, `messages.py`, `prompts.py`, `frame.py`, `composer.py`,
  `conversation.py`, `dialogs.py` and `settings.py` beside it, and `theme.py` for the look;
  among the rest, `loop.py`, `tray.py`, `app_menu.py` and `syntax.py`; the voice
  (`frontends/voice/`) and the mascot (`frontends/mascot.py`) sit in `frontends/`.
  `single.py` sits in `frontends/`, free of Qt, as the terminal's `kaden` asks it whether
  the app is up.

A pump task copies `runtime.events()` into an inbox, and one consumer applies envelopes in
`seq` order. Runtime commands run as separate tasks, so a slow `stop()` or
`update_settings()` never freezes the window; their `RuntimeStateError` and `ValueError`
messages appear as inline notices. Dialogs use `open()` and signals, never `exec()`, which
would start a nested event loop inside the runtime's.

- **The transcript.** Replies stream, with Markdown re-rendered at most every 100 ms and at
  once on commit, and reasoning in a collapsed "Thinking" section. `ModelRetry` clears the
  partial reply. A queued message shows dimmed until its commit. Steps fold into groups
  with a plain sentence each ([step descriptions](progress.md#step-descriptions)); a
  running step has Cancel (`cancel_operation`). Compaction shows "Compacting
  conversation…", then "Conversation compacted". Failures show as banners; a budget
  failure points to Settings.
- **Prompts.** Permissions, questions, plans and proposals are inline cards settled by one
  command ([one way to answer the agent](asking-the-user.md#one-way-to-answer-the-agent)).
- **Busy and stop.** "Thinking…" shows while the agent works; Send becomes Stop (Esc)
  while a cycle runs, and a message typed meanwhile is queued.
- **Recovery** runs at startup and on any `seq` gap, in the `RuntimeSnapshot` order:
  subscribe, take `snapshot()` and drop envelopes up to its `seq`, load the newest 100
  messages of `history()` (de-duplicated by `Message.id`), then rebuild running steps,
  queued messages and open prompts from the snapshot. Scrolling up near the top pages
  back 100 at a time, keeping in place what was on screen.
- **Conversations.** A sidebar lists conversations, newest first, with New chat; a row
  shows the title, else the first message, else "New chat". At launch the app opens
  `--conversation`, else the most recently updated one, or starts one. The model menu
  lists `list_models()` and calls `select_model`.

#### Settings and first run

- **Settings** sends a `SettingsUpdate` with only the changed fields. Before sending, the
  app asks `loosening()` whether the change loosens anything: a permission later in
  `PermissionPolicy` order, a higher spending limit, or removing one. If so, a dialog names
  each loosening, and nothing is sent unless the user confirms.
- **First run** (`needs_welcome`): when Kaden could not start and the chosen provider needs
  a key that no provider has, a three-page welcome opens on the setup runtime: provider
  (with a "Get a key" link), key, then work folder and spending limit. It saves them all,
  then restarts Kaden, which builds the provider with its key.

#### Look

Qt's Fusion style with a palette and style sheet from `theme.py`, and a few custom-painted
widgets. One indigo accent (`#5B5BD6` light, `#8C8CF5` dark); the rest neutral gray. Light
and dark follow the system and switch live. Your messages are bubbles on the right; Kaden's
replies are plain text. Only the widget modules and `theme.py` know about the look.

The window has no title bar from the desktop (`FramelessWindowHint`): the header and the
sidebar's top row move the window (`startSystemMove`), the header ends with the window
buttons, and `WindowEdges` resizes from the border. It filters the window's own native
window, never the whole app: PySide makes a Python object of whatever an app-wide
filter's event goes to, and it crashed doing so for Qt's web engine (the board) on a
hover. `RoundedCorners`, an overlay that
lets the mouse through, rounds the corners (12 px, a hairline outline) by clearing what
lies outside them, and paints a shadow in a 24 px margin around the frame, because a
window without a title bar gets none from the desktop. Square and without the margin
while maximized or full screen.

#### Packaging

Briefcase builds the bundles (`[tool.briefcase]` in `pyproject.toml`). The release workflow
builds a system package for each Linux target
([releases](releases.md#releases-people-can-download)); each runs on its distribution's Python. The Flatpak
is configured (Secret Service access for the keychain) but not built. macOS and Windows
have notes of their own:
[macOS, the rest](platforms.md#macos-the-rest),
[Windows](platforms.md#windows).

### Alternatives considered

- **Toga (BeeWare).** Native widgets, an asyncio loop on the main thread and async
  handlers, so it fits the runtime best. It lost: it is pre-1.0, it has no rich-text or
  Markdown widget (the transcript would be HTML in a `WebView`, needing WebKitGTK on
  Linux), and its widget set is thin for steps and inline prompts. Briefcase, its
  packager, is used anyway.
- **pywebview with an HTML/JS UI.** High web reuse, but `webview.start()` must own the main
  thread, so the runtime would run in a second thread and every event and command would
  cross threads through a JS bridge; Linux needs PyGObject plus WebKit2GTK or QtWebEngine.
- **NiceGUI native mode.** Asyncio-native, and the same code becomes a web app. It serves
  the UI over a local HTTP port, so any local process could drive the runtime: answer
  prompts, loosen permissions (SPEC 3 warns about malicious frontends). It also opens
  pywebview in a separate process.
- **Flet.** Async-native with a web mode, but a Material or Cupertino look, `flet build`
  needs the Flutter SDK, and its 1.0 API was still settling.
- **QtAsyncio instead of qasync.** First-party, but a technical preview without
  subprocesses, sockets or transports, so the Core's HTTP client and the shell tool cannot
  run on it.
- **PySide6 with QtWebEngine for the transcript.** Reusable HTML, but it bundles Chromium,
  which multiplies the bundle size; `QTextBrowser` Markdown covers what a reply needs.
- **The platform's own widget style.** No styling code, but the user found it gray and
  dated for a chat app, and it looks different on every platform.
- **QML (Qt Quick).** Easier chat visuals, but a second UI technology beside Widgets; a
  style sheet reached the approved design with small widget changes.
- **PyQt6.** Same Qt and loop story, but a GPL or commercial license.
- **A window mask for the rounded corners.** Its edge is not smoothed.
- **A mask (on Wayland, the input region) that passes clicks on the shadow through.**
  Tried and taken out: at a display scale of 150 % it left part of the window itself deaf
  to clicks. The shadow takes clicks and does nothing with them.
- **Telling the compositor where the window is** (`xdg_surface.set_window_geometry`), so
  snapping and placement ignore the shadow's margin. Qt keeps that call in its private C++
  interface, which PySide6 does not expose, and KDE's shadow API has no Python binding.
- **A React UI in Electron or Tauri, with Kaden as a Python sidecar.** The most polished UI
  for the effort and the same UI for a later web frontend, but the UI cannot call
  `RuntimeAPI` directly: the runtime would be exposed over a local connection that has to
  be secured against other local processes, and the app becomes two processes, two
  languages and two runtimes per bundle. The user chose the single-process app.
- **Tauri or PyTauri.** A tiny shell on system web views, but PyTauri was unmaintained,
  it adds Rust and Node tooling, and bundling Python removes the size advantage.
- **Kivy, Dear PyGui.** GPU-drawn, non-native UIs with weak screen-reader support; Kivy had
  no Python 3.14 wheels.
- **The runtime in a worker thread under any toolkit.** Works with every toolkit, but every
  call and event would cross threads; qasync avoids that.
- **PyInstaller or `pyside6-deploy` (Nuitka).** Both freeze the app but build no signed
  installers, Flatpaks or notarized DMGs.

### Consequences

- One process, one thread, one loop: no cross-thread plumbing, but a slow paint (a very
  long Markdown reply) delays runtime tasks. Throttled re-rendering and paged history keep
  that small.
- qasync has had no release since 0.28.0 and needs Kaden's `QtEventLoop` fixes; the whole
  suite runs on it (`KADEN_TEST_LOOP=qasync`). If it is abandoned it can be vendored
  (BSD-2-Clause), or replaced by QtAsyncio once that supports subprocesses and sockets.
- PySide6 on Python 3.15 breaks lazily imported names read across modules; the app
  resolves the one asyncio needs, and others in the stdlib stay exposed.
- The bundle is large, mostly PySide6 (sizes in [releases](releases.md#releases-people-can-download)).
- A Linux desktop without a Secret Service cannot keep the key in a keychain; such a user
  must set an environment variable.
- The frameless window needs a compositing desktop for its corners and shadow. The
  desktop counts the shadow's margin as part of the window, so snapping and tiling are off
  by 24 px; a window tiled to half the screen keeps its corners, as Qt does not report
  tiling.
- A refusal is marked only while it is seen live (`MessageCommitted.stop`): `Message`
  keeps no stop reason, so after a restart or in older history the reply reads as ordinary
  text. Keeping it would take a schema change, not worth it for a display detail.
- The look is Kaden's own on every platform: it follows the system's font size and light or
  dark, not its accent color, widget shapes or high-contrast themes.
- Web reuse is limited to the view model and `frontends.common`; a web frontend needs its
  own rendering layer.

### Sources (checked 2026-11-07)

- PyPI JSON API for versions, dates and licenses: PySide6, qasync, toga, briefcase,
  pywebview, flet, nicegui, pyinstaller, nuitka.
- QtAsyncio status: https://doc.qt.io/qtforpython-6/PySide6/QtAsyncio/index.html
- qasync: https://github.com/CabbageDevelopment/qasync
- Toga event loop: https://toga.beeware.org/en/stable/reference/api/application/app/
- Briefcase platforms: https://briefcase.beeware.org/en/stable/reference/platforms/
- pywebview threading: https://pywebview.flowrl.com/guide/usage.html
- NiceGUI deployment:
  https://nicegui.io/documentation/section_configuration_deployment
- Flet 1.0: https://flet.dev/blog/flet-1-0
- PyTauri: https://github.com/pytauri/pytauri

## Settings for non-technical users

Status: implemented — the runtime owns user settings; every frontend changes them through `RuntimeAPI`

### Problem

Kaden should be usable by people who never open a terminal. Without this, every setting
lives in `~/.kaden/config.toml`, which names Python factories and nested option tables,
and every API key must be exported as an environment variable in a shell profile. A user who
wants a different provider, model, spending limit, permission level or set of instructions
has to edit files and restart, and no frontend can offer a settings screen.

### Decision

#### The settings

The user settings, in the terms a settings screen shows (`api.Settings`):

| Setting | Shown as | Underneath |
|---|---|---|
| Provider | "Claude", "DeepSeek", "OpenAI", or any installed Core | The Core module |
| API key | A password field, for the chosen provider | The OS keychain, under the key's variable name |
| Model, maintenance model | A list with names and prices (`list_models()`) | `model`, `maintenance_model` |
| Spending limit | "$10 in total", with spending so far (`snapshot().usage`) | `Budget` |
| Permissions | "Decide automatically, ask me in chat when unsure" and the stricter levels | `PermissionPolicy` |
| Instructions | A text box, prefilled with the built-in prompt | `system_prompt` |
| Folder for new chats | Not a field: the desktop app asks per chat | `work_folder`, handed to the Tools per conversation ([folders per conversation](conversations.md#a-folder-per-conversation)) |
| Tools | A list of the installed modules | The Tools module |
| Interface | Not in the desktop app: Air's settings list the installed window frontends ([its own settings window](air.md#its-own-settings-window)) | The Frontend module |
| Memory | Not a field: chosen in `config.toml` only, as another Memory module is another archive | The Memory module |

Model, maintenance model, spending limit, permissions, instructions and the folder for new
chats are runtime settings and apply live. Provider, key and the other modules are module
settings: saved at once, applied at the next start
([swappable modules](modules.md#swappable-modules-from-within-the-app)). Other module options
(profiles, prices, context windows) are not user settings. They ship built in (the DeepSeek
profile; `_PRICES` in the Anthropic Core); `config.toml` stays available for advanced
overrides.

#### The runtime owns them

- `RuntimeAPI.settings()` returns the current settings and, per module kind, the installed
  modules with the running and the chosen one (`ModuleChoice`, `ModuleInfo`: id, name, key
  name, whether a key is available).
- `RuntimeAPI.update_settings(SettingsUpdate)` applies a partial change: it validates
  everything, stores a key, saves, then applies, so a failing part changes nothing
  (`ValueError`; a failed save restores the keychain entry). It emits `SettingsChanged`,
  and `ModelSelected` when the model changes. Calls are serialized by a lock.
- Model, maintenance model, budget, permissions and system prompt apply in any state, from
  the next inference. Permissions are clamped to any inherited ceiling, and the exported
  ceiling follows the new policy.
- Module choices and the key are saved in any state and build nothing;
  `restart()` applies them. When the modules cannot be built, a setup runtime still shows
  and saves the settings, so a provider without a key yet can be configured in the app.
- Before `start()`, the Core is asked for its models only when a model must be checked.

#### Confirmation and logging

Frontends must ask the user to confirm before loosening permissions or raising a budget
limit (SPEC 16.5, `update_settings` docstring); the runtime cannot tell whether a person
confirmed. Each change is a `settings` record in the event log with the changed fields, the
new values except the key and prompt text, and `loosened` listing changes that needed
confirmation.

#### Keys

`update_settings` writes a key to the OS keychain (`keyring`; service `KEYCHAIN_SERVICE`,
entry = `ModuleInfo.key_name`, e.g. `ANTHROPIC_API_KEY`) and never to a file or the log.
Cores read the environment first, then the keychain (`core/_common.stored_key`), so keys
exported in a shell profile keep working.

#### Persistence and startup

`update_settings` merges the changed fields into `<data dir>/settings.toml`, replaced
atomically; module choices go under `[modules]`. `kaden` builds the instance from
`config.toml`, then `settings.toml`, then command-line flags, each overriding the previous;
`--show-config` notes when saved settings apply. A chosen module keeps `config.toml`'s
options when it is the module named there, so switching back keeps them.

Code: `api.py` (`Settings`, `SettingsUpdate`, `ModuleChoice`, `ModuleInfo`,
`SettingsChanged`, `KEYCHAIN_SERVICE`), `runtime/orchestrator.py` (`settings`,
`update_settings`), `runtime/modules.py`, `runtime/settings.py`, `__main__.py`. Tests:
`tests/test_settings.py`, `tests/test_modules.py`, `tests/test_e2e.py`, the Core suites.

### Alternatives considered

- **A host layer above the runtime** (the grown `kaden` launcher) owning settings, keys
  and restarts, with a second Settings API handed to frontends. Keeps the runtime free of
  settings, but adds a layer and a second contract for every frontend. The runtime already
  persists state in the data directory, and `restart()` hands the launcher only what to
  start next.
- **Frontends edit `config.toml` directly.** Ties every frontend to the file format and to
  running on the same machine; gives no validation and no live apply.
- **Rebuilding the Core or Tools live** for a provider, key or work-folder change, once
  nothing runs. Needed quiescence checks and rollback, and a second rule beside "module
  settings apply at the next start"; see the
  [swappable modules note](modules.md#swappable-modules-from-within-the-app).
- **Saving every setting, not only changed ones.** Would freeze defaults and hide later
  edits to `config.toml` behind `settings.toml`.
- **Keys in the settings file.** Plain-text secrets in the data directory; the OS keychain is
  the established place.
- **Module options in the settings screen** (profiles, prices). Meaningless to the target
  user and easy to get wrong.

### Consequences

- Every frontend gets settings through the contract it already uses. The desktop app's
  Settings window sends only the fields that changed, and asks before loosening
  permissions or raising or removing the spending limit. It edits only
  the cost limit; other budget dimensions stay as configured.
- The runtime is larger: settings persistence and module discovery.
- Any frontend, and whatever drives it, can loosen permissions or raise the budget; the
  confirmation rule binds well-behaved frontends only, and the event log records it.
- After a provider switch and restart, earlier reasoning comes from another model and is
  not replayed; the conversation continues without it.
- Headless Linux machines may have no keychain backend; there `update_settings` refuses a
  key with a message to set the environment variable instead.
- Built-in Claude prices are dated 2026-10-06 and nothing refreshes them; Haiku 5.5 uses its
  higher (over 100K tokens) rate.
- `keyring` is one more dependency.

## One Settings window

Status: implemented — the chats' settings, Ambient's and the app's are pages of one Settings window, in three groups

Related: [tool settings](tools.md#tool-settings),
[the life's own voice](the-life.md#the-lifes-own-voice),
[custom themes](#custom-themes), [what it made](progress.md#what-it-made),
[a desktop mascot](mascot.md#a-desktop-mascot)

### Problem

The chats and Ambient each had a Settings window of their own, opened from the view
showing. They looked different (the chats' drew its own title bar and corners, Ambient's
had the system's), and the app's settings, the look, the mascot and the voice provider,
showed in both, so the same setting sat in two places, and a user in one view had to
switch views to reach the other's settings.

### Decision

- **One window** (`settings.SettingsDialog`), with the chats' frame. Its side list has
  three groups, each under a heading that cannot be selected:
  - **Kaden**: what is the app's, for both: **Appearance** (theme, zoom, themes folder),
    **Voice** (the provider, the Chatterbox add-on, the chats' voice, Ambient's voice,
    Load voice at start) and **Mascot**.
  - **Chats**: General, Spending, Permissions, Instructions, Tools (when the Tools module
    declares settings), Memory, Tool servers.
  - **Ambient**: General (name, who they are, model, daily amount), Tools (the board
    add-on and its tools' settings), Saved answers, Memory (`settings.LifePages`).
- **Ambient's group is there while it runs** (`Life.running`) and answers. Its tool
  settings, saved answers and memory are read from its process, which the window does not
  start: Kaden stays light while Ambient is off. A process that does not answer leaves the
  group out, so the rest of Settings still opens (`MainWindow._life_settings`).
- **Its Memory page reads through its view's controller**, the one its view keeps; opened
  from the chats' view before Ambient was shown, that view is made then, as showing
  Ambient would make it.
- **It opens in the view's group**: the gear opens the group of the view showing, at its
  General page; `open_settings("Memory")` in Ambient's view opens Ambient's Memory.
  `SettingsDialog.show_page(name, group)` picks a page; with no group, the opening
  view's, then any group that has it.
- **One Save** sends what changed in both groups. The loosening reasons of both
  (`api.loosened`) are asked in one confirmation. The chats' change is sent first; if
  Ambient's then fails, the error shows and Save is enabled again.
- **One Restart now**, shown while either waits for a restart: it restarts what waits,
  the chats' runtime, Ambient's process or both. Each one's notice says what waits.
- The app's rows apply at once without Save, as before.

### Alternatives considered

- **Two windows with one frame**: the same title bar, size and footer, each with its own
  pages. Smaller, but the app's settings still show twice and each view reaches only its
  own.
- **Ambient's group always shown, waking Ambient to read it**: its process would start
  for a look at its name. A disabled group ("Turn Ambient on") was not wanted either: the
  page would hold nothing to change.
- **Tabs per group** instead of headings in one list: one more control to click through,
  and the pages of a group fit one list.

### Consequences

- A user reaches every setting from either view; the app's settings are in one place.
- Ambient's settings cannot be changed while it is off. Its name and daily amount are
  the app's own record and could be, but a group with some pages missing reads as broken.
- Save is one action over two runtimes, so a failure on the second leaves the first
  saved; the error says what failed, and a restart the first now waits for shows.
- Ambient's Memory page, opened from the chats' view, is read when shown, not as its
  notes change.

## Close to tray

Status: implemented — closing the window keeps Kaden running in the system tray; Quit quits

### Problem

Closing the desktop window quits Kaden, and with it everything that goes on by itself:
[Continuous](continuous.md#one-kaden-that-lives-continuously), a reminder, background work. The
user wants them to go on with the window closed.

### Decision

- In the desktop app, where the desktop has a system tray (`desktop/tray.py`), closing
  the window hides it:
  Kaden keeps running. A tray icon (Kaden's) brings it back with a click, and its menu
  has **Open Kaden** and **Quit**.
- **Quit** (☰ and the profile menu, Ctrl+Q, the tray menu) quits.
- The first close in a run says so once, as a tray message: Kaden is still running.
- Without a system tray, closing quits.
- Air closes to a tray of its own, with Show, Settings… and Quit
  ([one box for Ambient](air.md#one-box-for-ambient)).

### Alternatives considered

- **Only while something goes on by itself.** Closing would mean two things depending on what runs
  elsewhere in the app; background work needs Kaden running as much.
- **A setting.** One more choice for something with a clear default; Quit is always there.
- **Minimize instead of hide.** The window stays in the taskbar, which is not "closed".

### Consequences

- Continuous, reminders and background work go on with the window closed, which is what
  closing to the tray is for.
- A user who expects closing to quit finds Kaden still running: the one-time message and
  the icon say so.
- `MainWindow.close()` does not quit where there is a tray: what ends Kaden calls
  `quit()`.

## Custom themes

Status: implemented — a theme is a JSON file in the data folder's `themes/`, a base (light or dark) and colours over it, as Claude Code's custom themes

### Problem

The desktop app had two looks, light and dark (`theme.LIGHT`, `theme.DARK`), and the code
in replies a set of colours for each (`syntax.colors`). The user wants other looks, their
own or ones others made, without editing Kaden's code.

### Decision

As Claude Code does it (`~/.claude/themes/<slug>.json`):

- **A theme is a file**, `<data dir>/themes/<slug>.json` (`theme.THEMES_DIR`); the file
  name without `.json` is its slug. Fields, all optional: `name` (the slug when left out),
  `base` (`"light"` or `"dark"`, default `"dark"`) and `overrides`, colours by name. A
  name left out keeps the base's.
- **The names** are the app's own: each colour field of `theme.Palette` (`theme.COLOURS`,
  21), and the code colours as `code.<kind>` for each kind in `syntax.colors`. `dark` is
  not a colour: it comes from `base`, and tells icons, Qt's palette and the code colours
  which way the theme leans.
- **Colours** are `#rrggbb` or `#rgb`, kept as `#rrggbb`. `theme.read_themes` skips an
  unknown name, a colour that does not parse, a `base` it does not know or a file that is
  not a JSON object, and lists each in `CustomTheme.problems`, which the theme's menu item
  shows as its tooltip and the Appearance page under the theme: one typo does not cost
  the rest.
- **Choosing one**: View → Theme lists System, Light, Dark, then the custom themes by name;
  so does Settings' **Appearance** page (in the app's group of the
  [one Settings window](#one-settings-window)), with the zoom and **Open themes folder**, all applied at once without Save
  (`settings.AppearanceRows`, given `theme.Appearance` by the window). The page was added
  because users look for the look in Settings; the menu stays as the quick way.
  The choice is saved in `desktop.json` as `custom:<slug>` (`theme.CUSTOM`); a saved slug
  whose file is gone is System. `theme.code_colours()` is the theme in use's code colours
  over the base's; zooming restyles with the theme in use (`theme._style`).
- **Live**: the desktop frontend makes `themes/` and reads it before the saved theme is
  chosen (`window.load_themes`); the window watches the folder and each theme file read
  (`QFileSystemWatcher`). A burst of changes (one save can change a file and the folder)
  starts one read 150 ms on, off the event loop; a read that finishes after a newer one
  is dropped. Each read makes the folder again if it was deleted, the new files are then
  watched too, and the app restyles only if the chosen theme changed (another theme or a
  stray file leaves the look alone). Closing the window stops the watching.
- **Sharing** is the file. `docs/desktop-app.md` lists the names with what each colours.
- Continuous's view uses the window's theme.

A theme may also name a picture for Continuous's view ([a picture behind
Continuous](continuous.md#a-picture-behind-continuous)).

### Alternatives considered

- **Qt style sheets (`.qss`) as themes.** Full control, but a theme would depend on Kaden's
  widget names and break when they change, and the custom-painted widgets read the palette,
  not the style sheet.
- **A theme editor in Settings** (Claude Code has "New custom theme…"). Friendlier, but a
  colour picker per name is a feature of its own; a file and live reload come first.
- **VS Code theme files.** Many exist, but their names describe an editor (sidebar,
  activity bar, tokens by TextMate scope); a mapping onto Kaden's names would be guesswork
  for most of them.
- **Themes as an installable kind of module** (a plugin). Kaden's modules are runtime
  parts; a theme is a frontend's look and needs no code.

### Consequences

- Any look is a file away, and themes others make can be shared as files.
- Every colour name is something users rely on: renaming a `Palette` field breaks their
  themes, so the names change rarely and the docs list them.
- A theme with poor contrast makes text unreadable; Kaden does not check contrast.

## A view that feels lived in

Status: implemented — Continuous's view says what the life is doing at every moment and is lit from above in the theme's accent, so it reads as someone's place rather than a chat

### Problem

Continuous's view ([Continuous](continuous.md#one-kaden-that-lives-continuously)) is the work chats' view without
the chat list: a transcript, a message box, the life's name. The user found it bland.
Nothing on it said that someone lives there: the status line beside the name showed the
step under way or "Busy" while the life worked, and nothing at all while it rested, which
is most of the time; and it looked exactly like a work chat.

The bigger answers are on the todo list (a visual avatar, its world in a side panel); its
day as a timeline came after ([Continuous as a day](continuous.md#continuous-as-a-day)). This is the first, small step: what is already known, said, and a look
of its own.

### Decision

- **Presence, always.** In the life's view, the status line beside its name says what it
  is doing (`common.life_status`): "Thinking" while the model is asked or Memory's upkeep
  runs, the step under way while it runs tools (`MainWindow._doing`, "Busy" when no step
  is known), "Waiting for you" while a prompt holds it (over the step that asked),
  "Resting" while it is idle, nothing while it is not running (stopping, stopped,
  failed) or while its view is still waking. It follows the view, not the conversation's
  `Duty`. Never when it wakes next: a schedule on show would make it a timer. The work
  chats' status line is `duty_status`, as before: a reminder's time, or nothing.
- **A backdrop of its own.** The window's main area (`MainWindow.main_area`, `#main`, a
  `widgets.Backdrop`) has the property `life` in the life's view; the style sheet (`theme.style_sheet`) paints it
  with a radial glow of the theme's accent from above the top edge, fading into the
  theme's background (alpha `LIFE_GLOW_DARK` 56 or `LIFE_GLOW_LIGHT` 30 of 255), and makes
  the transcript's scroll area, its viewport and the transcript transparent over it. It is
  drawn from the current theme's colours, so every theme, custom ones too, gets its own;
  the work chats' background stays flat. A property change restyles only the widget it is
  set on, so turning the view on or off polishes the main area's descendants again.

### Alternatives considered

- **The avatar first** (the todo's "visual avatar"). Changes the feel most, but needs a
  character, art and a rendering stack; this made the page better now and leaves room
  for it.
- **An image as the backdrop.** Richer, but an asset to make and ship, and one image
  suits one theme; the gradient follows every theme. A theme may add the user's own
  picture instead ([a picture behind Continuous](continuous.md#a-picture-behind-continuous)).
- **When it chose to wake in the status line** ("Resting until 14:30"). Accurate, but a schedule on
  show is what the user asked to remove.

### Consequences

- The view always says something about the life, and looks like a place of its own, at
  the cost of one style rule and a word for each state.
- "Resting" also covers a life idle while its background work runs: true enough for the
  user, who sees it is not doing anything now.
- Turning the view on restyles every widget in the transcript: noticeable only with a very
  long one, and only at the switch.
