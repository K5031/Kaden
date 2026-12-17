# Agent Note: One Settings window

Status: implemented — the chats' settings, Ambient's and the app's are pages of one Settings window, in three groups

Related: [tool settings](2026-11-25-tool-settings.md),
[the life's own voice](2026-11-30-the-lifes-own-voice.md),
[custom themes](2026-11-28-custom-themes.md), [what it made](2026-11-29-what-it-made.md),
[a desktop mascot](2026-11-21-a-desktop-mascot.md)

## Problem

The chats and Ambient each had a Settings window of their own, opened from the view
showing. They looked different (the chats' drew its own title bar and corners, Ambient's
had the system's), and the app's settings, the look, the mascot and the voice provider,
showed in both, so the same setting sat in two places, and a user in one view had to
switch views to reach the other's settings.

## Decision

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

## Alternatives considered

- **Two windows with one frame**: the same title bar, size and footer, each with its own
  pages. Smaller, but the app's settings still show twice and each view reaches only its
  own.
- **Ambient's group always shown, waking Ambient to read it**: its process would start
  for a look at its name. A disabled group ("Turn Ambient on") was not wanted either: the
  page would hold nothing to change.
- **Tabs per group** instead of headings in one list: one more control to click through,
  and the pages of a group fit one list.

## Consequences

- A user reaches every setting from either view; the app's settings are in one place.
- Ambient's settings cannot be changed while it is off. Its name and daily amount are
  the app's own record and could be, but a group with some pages missing reads as broken.
- Save is one action over two runtimes, so a failure on the second leaves the first
  saved; the error says what failed, and a restart the first now waits for shows.
- Ambient's Memory page, opened from the chats' view, is read when shown, not as its
  notes change.
