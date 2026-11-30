# Agent Note: Spectator watches Kaden's screen

Status: implemented — with more than one screen, Spectator watches only the one Kaden's window is on, which the desktop app keeps the Tools told of

Related: [Spectator](2026-11-23-spectator.md),
[tool settings](2026-11-25-tool-settings.md).

## Problem

[Spectator](2026-11-23-spectator.md) captured the whole desktop: with two screens side by
side, both went to the provider, and shrunk to 1568 px on the long edge each got about
half the width, so text on either was hard to read. The user wants it to watch one
screen: the one Kaden's window is on. Only the desktop app knows where its window is; the
watch runs in the life's Tools, in another process, and modules never call each other.

## Decision

- **A setting type for it:** `ToolSetting.type == "screen"` (in `TOOL_SETTING_TYPES`): the
  screen a frontend's window is on. A frontend that knows it keeps it current; no one
  types it, so settings screens do not show it (`ToolSettingRows` skips it). Its value is
  a string, `"x y w h W H"`: the window's screen and the whole desktop in the frontend's
  logical pixels; `""` (the default) for the whole desktop.
- **Applied at once, quietly:** as a quick switch is (`ToolSetting.live`,
  `ModuleSettings.take_live`, `Tools.apply_setting`), but the life is not told and
  standing watches are not read again: it changes what a watch sees, not whether it runs.
  A value that is not `""` or six finite numbers with sizes above 0 is refused
  (`modules.takes`).
- **The desktop app** sends it through `update_settings` to each runtime whose Tools
  declare one, the chats' and the life's (`MainWindow._tell_screen`): when the window
  first shows, when a process of the life's starts (shown or not), when its view comes
  up, and whenever the window moves to another screen (`QWindow.screenChanged`). It knows
  the type, not the setting, sends only a changed value, one send at a time so a quick
  move back is not lost, and only logs a failure (a runtime closing meanwhile).
- **The built-in Tools** declare `spectator_screen`. `ScreenWatch.screen` crops each
  capture before comparing or sending (`spectator._screen_of`): the screen's share of the
  desktop, applied to the picture. When the picture's proportions are more than 2 % from
  the desktop's (`SAME_SHAPE`: a capture of one display only, as macOS's), it keeps the
  whole picture.
- **After a move** the first look compares the new screen with the last one given, so it
  counts as a change, and the life sees the screen Kaden moved to once it settles.
- The `screenshot` tool is unchanged: asked for, it shows every screen.

## Alternatives considered

- **A choice of screen in the life's settings** (by name, from `kscreen-doctor`). Static,
  KDE-only, and a change waits for a restart.
- **The screen Kaden's window is not on** (Kaden as a companion on one screen). The user
  chose Kaden's own screen.
- **The frontend writing `spectator_screen` by name.** The frontend would know a tool.
- **The Tools asking the window manager where Kaden's window is.** Wayland has no common
  way to ask.
- **A `RuntimeAPI` command for the window's screen.** Every program driving Kaden would
  carry it; `update_settings` already carries tool settings.

## Consequences

- One screen goes to the provider, at about twice the detail it had beside another
  (`tests/test_tools_spectator.py`); the setting applies with no restart and no word to
  the life (`tests/test_watches.py`); the window sends it (`tests/test_desktop_window.py`).
- The crop assumes the portal's picture is the logical layout scaled evenly: true on the
  user's two screens at 1.5 (5121 × 1601 for a 3414 × 1067 layout). With screens of
  different scale factors it may not be, and the crop would be off.
- Each move to another screen writes `settings.toml` once, in each runtime.
- The contract grows by a setting type and `ToolSetting.live`; `RuntimeAPI` gains nothing.
