# Air

Air (`frontends/air/`) is the default window frontend: one input box for Ambient whose
replies fade, with the depth in a separate settings window. Related:
[desktop app](desktop-app.md#a-qt-desktop-app),
[continuous](continuous.md#one-kaden-that-lives-continuously),
[one Settings window](desktop-app.md#one-settings-window),
[a desktop mascot](mascot.md#a-desktop-mascot),
[swappable modules](modules.md#swappable-modules-from-within-the-app).

## One box for Ambient

Status: implemented — Air, a window frontend for Ambient only and the default: everyday use is one input box, and the depth is in its settings window

### Problem

The user finds the desktop app bloated and cliché for daily use: a maximized window with
a chat list, bubbles, cards, a title bar of switches and a theme of its own. Kaden is
meant to be "like air" while the user games, and what they do day to day is talk with
Ambient, not manage chats. They asked for a strong contrast: a full settings screen where
everything can be configured, and everyday use that shows nothing but an input box.

### Decision

A new frontend module, `frontends/air/` (entry point `air`, kind `window`), is the
default frontend (`__main__.DEFAULT_FACTORIES`, `LAUNCHER_FRONTENDS`). The desktop app
stays installed; Air's settings switch to it.

- **Ambient only.** Air hosts the life (`frontends/life.Life`) as the desktop app does,
  and talks only to it, through a `Controller` on the life's runtime. There is no chat
  list and no work chat; Ambient's own recent messages unfold on request
  ([history on request](#history-on-request)). The instance's own runtime only hosts the
  life and holds the settings. Air offers no tools to it (no sub-sessions: no work chats
  use them).
- **It follows the life's process.** A new `Controller` (and the voice, with
  `VoiceMode.use`) is made for each process the life runs in, once it has attached
  (`Air._follow_life`, on the life's listeners): after Restart now, the box talks to the
  new one. When the process ends by itself, the box says so; what is written next starts
  it again and is sent to it (`Box.start_wanted`).
- **The box** (`box.Box`): a frameless window with one line of input. Enter sends to the
  life; Escape hides; Ctrl+, opens the settings. Under the input, shown only when there
  is something to show: a grey status line (the running step, else `life_status`), the
  latest reply ([replies stream, then fade](#replies-stream-then-fade)), and what waits
  on the user.
- **Prompts** stay until answered: a permission (Allow, Always, Deny), questions one at a
  time with their options (the answers go together after the last), a plan (Go ahead,
  Not yet), a proposal (Do it, Dismiss); any other kind is answered in words. A prompt
  shows the box without taking the keyboard (`WA_ShowWithoutActivating`; the hotkey
  activates it explicitly).
- **A normal window and a hotkey.** It does not place itself, and stays above other
  windows only when the user turns that on ([keep above, on request](#keep-above-on-request)).
  The global shortcut ([a global shortcut](#a-global-shortcut)) and a second launch
  (`single.py`) call `Box.toggle`: shown and focused, or hidden when in front. Closing
  hides it; Kaden goes on in the tray, whose menu has Show, Settings… and Quit. A message
  while the box is hidden shows as a tray notification, unless the mascot says it.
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
  them. Air's own choices (voice, mascot, keys) are kept in `air.json`.
- **Spec:** SPEC 16.5 says the launchers open Air and that Air offers the choice of
  frontend.

### The floating-bar objections

The [floating bar](#a-floating-bar) was rejected on two objections. It would have been a
second interface beside the window, to keep in step with every change to steps, cards
and voice; here the box is Air's only interface, and the desktop app is another
frontend. And Wayland cannot pin or place a window; the box is an ordinary window,
brought up by a key or a launch.

### Alternatives considered

- **A minimal mode inside the desktop app**: the user asked for a new module, and a mode
  inside the desktop app keeps all of its weight and its code paths.
- **A terminal frontend**: lighter still, but it needs a terminal open while gaming.
- **A local web page**: needs a server, and the browser's footprint counts.

### Consequences

- Everyday use is one line of text; Ambient's words come and go, and the archive keeps
  them.
- Work chats, sub-sessions, the board, panels, memory editing and themes are in the
  desktop app only. The desktop app's settings have no frontend choice, so going back to
  Air from it means editing `settings.toml`.
- The voice, mascot, loop and view model are shared code: a change there reaches both
  frontends, and both test suites cover it.

## Replies stream, then fade

Status: implemented — the latest reply shows as it is written and fades after a reading time; the pointer holds it

### Problem

The box has room for one reply under the input, and the user wants nothing on screen
while nothing is said. A reply has to stay long enough to read, and appear while it is
written rather than all at once at the end.

### Decision

The reply shows as it is written (the view model's streaming `AssistantItem`), and once
committed fades after a reading time (`reading_time`: 4 s plus 1 s per 15 words), over
`FADE_MS`; a stopped reply fades with what was written. The reply, like the history, is
a `QTextBrowser` capped at `TEXT_HEIGHT` that scrolls, and a streamed piece is appended,
not the whole text laid out again: a growing label resized the window for every piece,
which froze a long reply. The pointer on a reply holds it. Only the latest shows. While
nothing shows, no timer or animation runs (`Box.idle_work`).

### Alternatives considered

- **Replies that stay and grow the box, or stay until the next message**: the user chose
  fading by reading time. The mascot's bubble made the other choice (until clicked,
  since a long message would go before it was read); the hold under the pointer is what
  answers that here.

### Consequences

- The box is bare again a few seconds after each reply; reading back needs the history.
- A long reply scrolls inside the box instead of growing it past `TEXT_HEIGHT`.

## History on request

Status: implemented — a key unfolds Ambient's conversation under the box; folded, nothing of it is kept

### Problem

With replies fading and only the latest shown, there was no way to read back what was
said. The user first chose Ambient only with no past conversation, then missed reading
back.

### Decision

Ctrl+H (by default) unfolds the conversation's messages under the box (`Box.history`, a
`QTextBrowser`): the user's in grey, the agent's written replies, from the view model's
items (the first `HISTORY_PAGE` and all since; no earlier pages are loaded). While it is
open a reply joins it instead of fading, and it stays where the user scrolled unless at
the newest. It is drawn again for a written message; a reply being written grows its own
last paragraph in place (`Box._grow`), so streaming does not rebuild the history or
clear a selection in it. Escape folds it before it hides the box, and hiding the box
folds it. Folded, it is cleared, so nothing is kept or redrawn for it.

### Alternatives considered

- **No past conversation in Air**: the user's first choice, given up when they missed
  reading back.
- **History always shown under the box**: a key keeps the box bare by default.

### Consequences

- Reading back is one key away, and costs nothing while folded.
- Messages before the first page are in the archive only, not in Air.

## Keep above, on request

Status: implemented — the box stays above other windows only when the user turns that on (Ctrl+P, or Settings → Kaden)

### Problem

The user wanted the box to stay over other windows while they use them, which Wayland
does not let a window ask for itself.

### Decision

Ctrl+P, or **Settings → Kaden** (`air.json` `box_on_top`, off by default), keeps the box
above other windows. Its title becomes "Kaden (on top)", which the mascot's KWin script
follows on KDE Wayland (`kwin_windows.js`; the script follows a window only once its
title says on top, so the desktop app's window, also titled "Kaden", is left alone). Off
Wayland it sets the stay-on-top hint, which X11 and macOS go by.

### Alternatives considered

- **Always on top, with no choice**: a box over a game all the time would be in its way;
  the hotkey brings it up, and keeping it above is the user's switch.
- **Ctrl+T as the key**: the user turned it down, as browsers' new tab.

### Consequences

- On KDE Wayland it rests on the mascot's KWin script; on other Wayland desktops nothing
  keeps the box above.

## A global shortcut

Status: implemented — Air binds its show-or-hide key through the desktop's GlobalShortcuts portal, and the keys in the box are set on a Keys page

### Problem

Air is brought up by a key, but Kaden had no way to set one: the user bound the command
`kaden-desktop` to a key in the desktop's settings, and the keys in the box (history,
settings, hide) were fixed. The user found having no way to set keys in Kaden
unacceptable. The [floating bar](#a-floating-bar) had held that a Wayland application
cannot take a global key; the desktop portal now offers one
(`org.freedesktop.portal.GlobalShortcuts`, version 2 on Plasma 6.8).

### Decision

- **One global shortcut, the desktop's.** While Air runs, it binds a shortcut
  (`show-hide`, "Show or hide Kaden") through the portal, which calls `Box.toggle` when
  pressed (`air/shortcut.py`). It proposes no key of its own: KDE keeps the key a shortcut
  was first given and ignores a different one proposed later (tried on Plasma 6.8.3), so
  a key chosen in Kaden could not be changed from Kaden afterwards, and a proposed default
  could take a key a game uses. The user chooses the key in the desktop's own dialog
  (`ConfigureShortcuts`), opened by **Change…** on the Keys page, which shows the key the
  desktop reports and follows `ShortcutsChanged`.
- **The app says who it is.** A program not run in a sandbox registers its app id
  (`app_menu.APP_ID`, the desktop file's name) with the portal's host Registry before
  anything else on that connection; the desktop files the shortcut under it.
- **No time limit on the portal.** The first bind of a new shortcut can wait on a KDE
  dialog that asks the user; a limit gave up while the user read it. The bind runs in the
  background, so the box never waits on it; meanwhile the Keys page shows the key as not
  set, and Change… waits for the bind. A refusal (`PermissionError`) or no portal leaves
  Air with no global shortcut, and the Keys page says to bind `kaden-desktop` instead.
- **Only the portal is listened to.** The signal rules carry the portal's unique name
  (`GetNameOwner`), so another program on the session bus cannot press the key; each
  request's match is removed once answered. Change… shows only where the portal is
  version 2 or later (`ConfigureShortcuts`). A failing callback is logged, and the
  shortcut goes on working.
- **Only on a real display.** Offscreen (the tests) Air binds nothing: a test would bind
  it in the desktop of the computer running it. Where the portal is missing, the Keys
  page says to bind `kaden-desktop` in the desktop's settings, which still works: a
  second launch toggles the box.
- **The keys in the box** (`box.ACTIONS`, `box.DEFAULT_KEYS`: Ctrl+H, Ctrl+, Esc, and
  Ctrl+P for keeping the box above) are set on the Keys page with a key field each, apply
  at once as Voice and Mascot do, and are kept in `air.json` as Qt's portable text. An
  empty one (the field's clear button) leaves the action on no key. They are caught
  before the input line, so a key it would use (Ctrl+A, a letter) works too, at the cost
  of that use. Two actions on one key: the first in `ACTIONS` takes it.
- **Logic apart from D-Bus,** as `kwin.py` does: `GlobalShortcut` works on a `Portal`
  (a request answered through a Request object, a plain call, and the signals handed to
  it), tested with a fake; `DBusPortal` is the jeepney transport. The session's signals
  are awaited, not polled: nothing runs while no key is pressed.

### Alternatives considered

- **Propose a key from Kaden's settings** (`preferred_trigger`): KDE takes it the first
  time only, so the setting would work once and then silently do nothing.
- **A new shortcut id for each change**, to force a new key in: leaves a stale shortcut
  in the desktop's settings for every change, a workaround of the desktop's rule.
- **KDE's kglobalaccel D-Bus interface directly**: would let Kaden set the key itself,
  but bypasses the desktop's consent and ties Air to KDE where the portal is the
  standard.
- **Only the keys in the box, the global key left to the desktop's settings**: offered,
  and the user chose both.

### Consequences

- The user sets every key from Air's settings, the global one through the desktop's
  dialog in one click.
- The shortcut works only while Air runs (the portal's session ends with it); so does the
  box it shows.
- On desktops without the portal, nothing changes: the second launch is the key.
- KDE's activation rules apply as for the second launch: Air is brought forward with no
  activation token, as `kaden-desktop` brings it now.

## Its own settings window

Status: implemented — Air's depth is a settings window of its own, in Air's look, with the pages Ambient needs

### Problem

Everyday use shows only the box, so everything that can be configured needs a place:
the user asked for a full settings screen as the contrast to the bare box.

### Decision

`settings.SettingsWindow`, opened by Ctrl+, or the tray's Settings…, has the pages
Ambient (name, who they are, model, daily amount), Permissions (the level, from Kaden's
runtime, which the life takes at its start; and the life's own saved answers, read from
and saved to its process), Provider (AI provider, API key, model), Voice, Mascot, Keys
(the box's keys and the global one), Kaden (the installed window frontends, by display
name, and keeping the box above). Voice, Mascot and Keys apply at once; the rest on Save,
which sends only what changed and asks first about what loosens (`common.loosening`, a
raised daily amount). Restart now restarts the life for a model or permission change and
Kaden for a module change. When the life cannot start (no key), the status line says so
and the settings open on Provider. A model change on Provider is Ambient's from its next
start while it has no model of its own, so it offers Restart now too.

### Alternatives considered

- **Reusing the desktop app's Settings window**: its Chats pages have nothing to change
  here, and the user wanted the settings to match the new look. Voice and mascot were
  reused instead of rewritten: they carry most of the logic.

### Consequences

- Provider, permissions, voice and mascot are set in both settings windows. What they
  share is `frontends/common.py` (the settings logic, `loosening`), the voice mode and
  the mascot's choices; each window lays out its own pages.

## A floating bar

Status: rejected — a small always-reachable input strip beside the desktop app's window was considered and dropped: it buys one thing, and that thing is cheaper another way

### Problem

Asking Kaden something meant switching to the desktop app's window. A floating bar,
summoned over whatever is on screen (as Spotlight or KRunner are), would take a question
without that switch.

### Alternatives considered

- **A second window on the same app**, summoned by a hotkey: an input, the voice button,
  the current step, the reply, a permission card. It would be a second interface to keep
  in step with every change to steps, cards, the checklist and voice. Kaden's tasks are
  not one-liners: they run commands, ask permission and work through a plan, so most
  conversations in a bar would end with the full window being opened.
- **A bar that stays visible** while the user works in other windows. On Wayland a window
  cannot pin itself above others or choose its position; it needs a KWin window rule, or
  KDE's layer-shell library, which PySide does not expose.

### Consequences

- Air answers the wish differently: it is its own frontend, not a second interface beside
  the desktop app ([the floating-bar objections](#the-floating-bar-objections)), and its
  key belongs to the desktop ([a global shortcut](#a-global-shortcut)).
- Voice already covers use without reaching for the window.
