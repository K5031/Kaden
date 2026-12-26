# Agent Note: A minimal frontend

Status: implemented — Air, a window frontend for Ambient only and the default: everyday use is one input box whose replies fade, and the depth is in its settings window

Related: [desktop app](2026-11-07-desktop-app.md), [continuous](2026-11-23-continuous.md),
[a floating bar](../rejected/2026-11-12-floating-bar.md),
[one Settings window](2026-12-17-one-settings-window.md),
[a desktop mascot](2026-11-21-a-desktop-mascot.md),
[swappable modules](2026-11-08-swappable-modules-in-app.md),
[a global shortcut](2026-12-26-a-global-shortcut.md)

## Problem

The user finds the desktop app bloated and cliché for daily use: a maximized window with
a chat list, bubbles, cards, a title bar of switches and a theme of its own. Kaden is
meant to be "like air" while the user games, and what they do day to day is talk with
Ambient, not manage chats. They asked for a strong contrast: a full settings screen where
everything can be configured, and everyday use that shows nothing but an input box.

## Decision

A new frontend module, `frontends/air/` (entry point `air`, kind `window`), is the
default frontend (`__main__.DEFAULT_FACTORIES`, `LAUNCHER_FRONTENDS`). The desktop app
stays installed; Air's settings switch to it.

- **Ambient only.** Air hosts the life (`frontends/life.Life`) as the desktop app does,
  and talks only to it, through a `Controller` on the life's runtime. There is no chat
  list and no work chat; Ambient's own recent messages unfold on request (below). The
  instance's own runtime only hosts the life and holds the settings. Air offers no tools
  to it (no sub-sessions: no work chats use them).
- **It follows the life's process.** A new `Controller` (and the voice, with
  `VoiceMode.use`) is made for each process the life runs in, once it has attached
  (`Air._follow_life`, on the life's listeners): after Restart now, the box talks to the
  new one. When the process ends by itself, the box says so; what is written next starts
  it again and is sent to it (`Box.start_wanted`).
- **The box** (`box.Box`): a frameless window with one line of input. Enter sends to the
  life; Escape hides; Ctrl+, opens the settings. Under the input, shown only when there
  is something to show: a grey status line (the running step, else `life_status`), the
  latest reply, and what waits on the user.
- **Replies stream, then fade**: the reply shows as it is written (the view model's
  streaming `AssistantItem`), and once committed fades after a reading time
  (`reading_time`: 4 s plus 1 s per 15 words), over `FADE_MS`; a stopped reply fades with
  what was written. The reply, like the history, is a `QTextBrowser` capped at
  `TEXT_HEIGHT` that scrolls, and a streamed piece is appended, not the whole text laid
  out again: a growing label resized the window for every piece, which froze a long
  reply. The pointer on a reply holds it. Only the latest shows. While nothing
  shows, no timer or animation runs (`Box.idle_work`).
- **Prompts** stay until answered: a permission (Allow, Always, Deny), questions one at a
  time with their options (the answers go together after the last), a plan (Go ahead,
  Not yet), a proposal (Do it, Dismiss); any other kind is answered in words. A prompt
  shows the box without taking the keyboard (`WA_ShowWithoutActivating`; the hotkey
  activates it explicitly).
- **History, on request.** Ctrl+H (by default) unfolds the conversation's messages under the box
  (`Box.history`, a `QTextBrowser`): the user's in grey, the agent's written replies,
  from the view model's items (the first `HISTORY_PAGE` and all since; no earlier pages
  are loaded). While it is open a reply joins it instead of fading, and it stays where
  the user scrolled unless at the newest. It is drawn again for a written message; a
  reply being written grows its own last paragraph in place (`Box._grow`), so streaming
  does not rebuild the history or clear a selection in it. Escape folds it before it hides the box, and hiding the
  box folds it. Folded, it is cleared, so nothing is kept or redrawn for it. The user
  first chose Ambient only with no past conversation, then missed reading back; a key
  keeps the box bare by default.
- **A normal window and a hotkey.** It does not place itself, and it stays above other
  windows only when the user turns that on (Ctrl+P, or **Settings → Kaden**; `air.json`
  `box_on_top`, off by default): its title becomes "Kaden (on top)", which the mascot's
  KWin script follows on KDE Wayland (`kwin_windows.js`; the script follows a window only
  once its title says on top, so the desktop app's window, also titled "Kaden", is left
  alone), and elsewhere the stay-on-top hint. The global shortcut
  ([a global shortcut](2026-12-26-a-global-shortcut.md)) and a second launch
  (`single.py`) call `Box.toggle`: shown and focused, or hidden when in front. Closing
  hides it; Kaden goes on in the tray, whose menu has Show, Settings… and Quit. A message while the box is hidden shows
  as a tray notification, unless the mascot says it.
- **Settings** (`settings.SettingsWindow`): pages Ambient (name, who they are, model,
  daily amount), Permissions (the level, from Kaden's runtime, which the life takes at
  its start; and the life's own saved answers, read from and saved to its process),
  Provider (AI provider, API key, model), Voice, Mascot, Keys (the box's keys and the
  global one), Kaden (the installed window frontends, by display name). Voice, Mascot
  and Keys apply at once; the rest on Save, which sends only what changed and asks first
  about what loosens (`common.loosening`, a raised daily amount). Restart now restarts
  the life for a model or permission change and Kaden for a module change. When the life
  cannot start (no key), the status line says so and the settings open on Provider.
- **Look** (`look.py`): two colours and a grey per scheme, following the system's light
  or dark; hairlines, no cards, bubbles or icons.
- **Shared with the desktop app**, moved to the `frontends/` kind folder as the layout
  rule wants: the view model (`viewmodel.py`), the voice (`voice/`), the mascot
  (`mascot.py`, `kwin.py`), the Qt event loop (`loop.py`, each frontend adding its own
  look in its `run_on_qt` through `loop.prepare`; Qt is set up once per process, the
  desktop app's web engine before the application, so a switch between Air and the
  desktop app starts a new process through `addons.relaunch`), the second launch's
  hand-over (`loop.hand_over`) and the app-menu entry and icon (`app_menu.py`). The mascot
  takes its colours from the application palette, which each frontend's look sets.
  Speech models and mascot packs sit in the same data folders, so both frontends use
  them. Air's own choices (voice, mascot) are kept in `air.json`.
- **A model change on Provider** is Ambient's from its next start while it has no model
  of its own, so it offers Restart now too.
- **Spec:** SPEC 16.5 says the launchers open Air and that Air offers the choice of
  frontend.

## The floating-bar note

The rejected [floating bar](../rejected/2026-11-12-floating-bar.md) had two objections.
It would have been a second interface beside the window, to keep in step with every
change to steps, cards and voice; here the box is Air's only interface, and the desktop
app is another frontend. And Wayland cannot pin or place a window; the box is an
ordinary window, brought up by a launch.

## Alternatives considered

- **A minimal mode inside the desktop app**: the user asked for a new module, and a mode
  inside the desktop app keeps all of its weight and its code paths.
- **A terminal frontend**: lighter still, but it needs a terminal open while gaming.
- **A local web page**: needs a server, and the browser's footprint counts.
- **Replies that stay and grow the box, or stay until the next message**: the user chose
  fading by reading time. The mascot's bubble made the other choice (until clicked,
  since a long message would go before it was read); the hold under the pointer is what
  answers that here.
- **Reusing the desktop app's Settings window**: its Chats pages have nothing to change
  here, and the user wanted the settings to match the new look. Voice and mascot were
  reused instead of rewritten: they carry most of the logic.
- **Always on top, with no choice**: a box over a game all the time would be in its way;
  the hotkey brings it up, and keeping it above is the user's switch.

## Consequences

- Everyday use is one line of text; Ambient's words come and go, and the archive keeps
  them.
- Work chats, sub-sessions, the board, panels, memory editing and themes are in the
  desktop app only. The desktop app's settings have no frontend choice, so going back to
  Air from it means editing `settings.toml`.
- The voice, mascot, loop and view model are shared code: a change there reaches both
  frontends, and both test suites cover it.
