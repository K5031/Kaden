# Agent Note: A global shortcut

Status: implemented — Air binds its show-or-hide key through the desktop's GlobalShortcuts portal, and the keys in the box are set on a Keys page

Related: [a minimal frontend](2026-12-24-a-minimal-frontend.md),
[a floating bar](../rejected/2026-11-12-floating-bar.md),
[a desktop mascot](2026-11-21-a-desktop-mascot.md)

## Problem

Air is brought up by a key, but Kaden had no way to set one: the user bound the command
`kaden-desktop` to a key in the desktop's settings, and the keys in the box (history,
settings, hide) were fixed. The user found having no way to set keys in Kaden
unacceptable. The floating-bar note had held that a Wayland application cannot take a
global key; the desktop portal now offers one (`org.freedesktop.portal.GlobalShortcuts`,
version 2 on Plasma 6.8).

## Decision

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
- **The keys in the box** (`box.ACTIONS`, `box.DEFAULT_KEYS`: Ctrl+H, Ctrl+, Esc, and Ctrl+P
  for keeping the box above)
  are set on the Keys page with a key field each, apply at once as Voice and Mascot do,
  and are kept in `air.json` as Qt's portable text. An empty one (the field's clear
  button) leaves the action on no key. They are caught before the input line, so a key it
  would use (Ctrl+A, a letter) works too, at the cost of that use. Two actions on one key:
  the first in `ACTIONS` takes it.
- **Logic apart from D-Bus,** as `kwin.py` does: `GlobalShortcut` works on a `Portal`
  (a request answered through a Request object, a plain call, and the signals handed to
  it), tested with a fake; `DBusPortal` is the jeepney transport. The session's signals
  are awaited, not polled: nothing runs while no key is pressed.

## Alternatives considered

- **Propose a key from Kaden's settings** (`preferred_trigger`): KDE takes it the first
  time only, so the setting would work once and then silently do nothing.
- **A new shortcut id for each change**, to force a new key in: leaves a stale shortcut
  in the desktop's settings for every change, a workaround of the desktop's rule.
- **KDE's kglobalaccel D-Bus interface directly**: would let Kaden set the key itself,
  but bypasses the desktop's consent and ties Air to KDE where the portal is the
  standard.
- **Only the keys in the box, the global key left to the desktop's settings**: offered,
  and the user chose both.

## Consequences

- The user sets every key from Air's settings, the global one through the desktop's
  dialog in one click.
- The shortcut works only while Air runs (the portal's session ends with it); so does the
  box it shows.
- On desktops without the portal, nothing changes: the second launch is the key.
- KDE's activation rules apply as for the second launch: Air is brought forward with no
  activation token, as `kaden-desktop` brings it now.
