# Mascot

The mascot is a small character on the desktop, outside Kaden's windows, that shows what
Kaden is doing, from a pack of pictures the user chose or imported. It is shared code in
the `frontends/` kind folder (`mascot.py`, `kwin.py`), used by
[Air](air.md#one-box-for-ambient) and the [desktop app](desktop-app.md#a-qt-desktop-app);
it takes its colours from the application palette, which each frontend's look sets.
Related: [the life's expressions](the-life.md#the-lifes-expressions).

## A desktop mascot

Status: implemented — a small character on the desktop shows what Kaden is doing, from a mascot pack the user chose or imported


### Problem

The user wants Kaden to have a visible presence outside its window: a small character
living on the desktop, as a desktop pet does. Kaden was either its window or a tray icon,
and when the window was closed nothing said whether it was thinking, working, waiting on
the user or resting. The character is the user's to choose: their first is a chibi fox
girl of their own design (orange hair, fox ears and tail, a purple X hairclip, a cream
sweater and a navy scarf), and another user would bring their own.

Two earlier attempts set the bounds. A mascot peeking on the new chat page was taken out
(2026-11-15) as unprofessional inside a work window, and art drawn in code was not good
enough. So the mascot lives outside the main window, and its pictures come from an image
model, which the user makes.

### Decision

#### A mascot pack

- **A folder of pictures**, `<data folder>/mascots/<name>/` (`MASCOTS_DIR`): PNGs with
  transparency, one per pose, named by what they show (`mascot.load_pack`). No manifest.
  - **States**, chosen by Kaden: `idle.png` (required: a folder without it is not a
    pack), `thinking`, `working`, `asking`, `talking`, `resting`. A missing one shows
    `idle`.
  - **Variants**, swapped in by the animation: `<state>-blink.png` (eyes closed) and
    `talking-open.png` (mouth open). A missing one is not swapped in.
  - **Expressions**: any other PNG, named by its file (`happy`, `waving`), shown when
    the agent makes one ([the life's expressions](the-life.md#the-lifes-expressions)).
- **Every picture the same frame**: the same size, the character at the same scale, feet
  on the same line, so a change of pose does not make it jump.
- **Choosing and importing:** in the desktop app, **Desktop mascot**, on Settings'
  **Mascot** page (the app's, `settings.MascotRows`), lists
  **Off** (the default) and the packs found; **Import…** copies a folder's PNGs in as a pack
  (`import_pack`), in place of a pack of the same name, and shows it. **Mascot size** is
  its height in logical pixels (`DEFAULT_SIZE` 200, from `MIN_SIZE` 64 to `MAX_SIZE`
  2000). Of two packs chosen quickly, the last chosen shows, not the last loaded. Both apply at once and are kept with
  the frontend's own choices, as the voice is: `desktop.json` in the desktop app, `air.json`
  in Air, whose Mascot page has the same choices
  ([its own settings window](air.md#its-own-settings-window)).
- **The fox pack** was cut from the user's green-screen sheets once: each figure found on
  the green, the green keyed out and its spill taken off the outline, all at one scale
  on one baseline, the head centred; the talking pair is one picture with the open mouth
  pasted in, so nothing but the mouth changes. It lives in the user's data folder, not in
  the repository: the character is theirs.

#### The window

- `frontends/mascot.py`, `Mascot`: frameless, see-through, a tool window with no
  taskbar entry. It stays while Kaden's window is closed to the tray, and closes with
  Kaden.
- **Keep mascot on top** (`mascot_on_top`, on by default): the
  stay-on-top hint, which X11 and macOS go by, and its title, "Kaden mascot (on top)" or
  "Kaden mascot" (`TITLE`, `ON_TOP`). On Wayland a window cannot keep itself above
  others or choose where it opens, so on KDE (`kwin.on_kwin_wayland`: Qt on Wayland in a
  KDE session) Kaden loads a KWin script over D-Bus once a session (`kwin.keep_above`,
  `kwin_windows.js`, which Air's box uses too, named after a hash of its content, so a
  changed script is loaded anew; KWin given `TIMEOUT_S` 5 s to answer): it keeps the
  window above while its title asks for it, follows the title as the setting changes (on
  Wayland only the title changes: changing the hint there would open the window anew,
  elsewhere), and puts the mascot back where it was last dropped when it opens again, on
  top or not. Nothing is written to KWin's settings; the script, and where the mascot
  was, go with the session. Other Wayland desktops (GNOME) cannot keep it on top.
- **Interaction:** a drag of more than a few pixels moves it (`startSystemMove`); a click
  opens the field to type in (`Mascot.talk`, as **Talk to <name>**), and puts an empty
  one away again, so Kaden's window is not pulled over what the user works on; a right
  click gives **Talk to <name>**, **Open Kaden** (`bring_forward` in the desktop app, `Box.toggle` in Air) and **Hide mascot**
  (which turns it off).
- **Clicks go through the empty parts:** the native window's mask (`QWindow.setMask`) is
  the picture's opaque pixels: the input region on Wayland; on X11 a shape that also
  clips what shows, with hard edges.

#### What it shows

- **Whose state**: in the desktop app (`MainWindow._mascot_follows`, on every event of
  the chats, change of the life and change of voice), the life's while it runs (it is the
  one that lives on), else the chats'; in Air, which talks only to the life, the life's
  (`Air._follow`). `mascot_state` decides, earlier rows first:

  | State      | When |
  |------------|------|
  | `talking`  | voice is reading a reply aloud (`VoiceMode.talking`) |
  | `asking`   | `AWAITING_PERMISSION`, in the followed conversation or the other |
  | `working`  | `RUNNING_TOOLS` |
  | `thinking` | `THINKING`, `FINISHING` |
  | `resting`  | the life is `IDLE` with a wake ahead (`RuntimeSnapshot.duty_wake_at`) |
  | `idle`     | anything else |

  No tool is known by name.
- **What it says** (**Show what they say**, `mascot_says`, off by default): the words of
  the agent it follows, the life's (`Life.said`, each once) while it runs, else, in the
  desktop app, the chats' (their assistant messages' text, not their thinking), in a
  bubble beside it (`Bubble`, `BUBBLE_WIDTH` 380 px of text, `BUBBLE_CHARS` 600 then
  "…"; pictures and HTML left out, as a local picture would load). The bubble is part of
  the mascot's window, which grows to hold it: Wayland places no window beside another.
  It sits beside the picture's drawn pixels at its height (her head, not the canvas's
  empty space nor her tail lower down), with a tail pointing at her (`TAIL`).
  The picture keeps the window's top, so words taller than it hang below. It stays until
  clicked or new words come. Words said while Kaden's window is active, or while the
  setting is off, are not shown later, and making Kaden's window active puts the bubble
  away: what it said is read there.
- **Typing to it** (`Mascot.reply`, `said`): a field under the bubble, as wide, there
  whenever the bubble is; with no bubble, the menu's **Talk to <name>** opens it alone
  (`talk`). Enter sends what was typed to whom the mascot follows
  (in the desktop app `MainWindow._mascot_said`: the life's runtime while it runs, else
  the chats' controller, as typed in their view; in Air the life's runtime) and puts the words and field away; Escape puts them
  away, and an empty field opened from the menu closes when left. Put away, a draft goes
  with them (Kaden's window made active puts them away: what was said is read there).
  What does not go (a chat that needs a folder first, a life closing) comes back to the
  field with the reason in the bubble (`not_sent`), where the user is looking. On KDE Wayland the window takes the keyboard when the user clicks into it; a
  request for focus without a click may be refused (KWin's focus-stealing prevention).
- **Motion from stills, in code:** a breath (the picture stretches up from its feet by up
  to 1.2 % and back, every 3.6 s, into room left above it, the mask covering how far it
  rises); a blink (the `-blink` picture for 140 ms, every 2.5 to
  6 s at random); while talking, `talking` and `talking-open` alternating every 150 ms.
  Each picture is scaled to the size once (`Mascot._at_size`), so a frame only draws.

### Alternatives considered

- **A click opens Kaden.** One click to the window, but a click meant for the mascot
  (or a drag that barely moves) pulled Kaden over what the user was working on; the menu
  has Open Kaden, and a click opens the field to type to them where they are.
- **A click does nothing.** No surprise, but the mascot's plainest gesture is wasted.
- **Inside the main window**, as the old mascot was. Taken out as unprofessional in a
  work window, and it says nothing while the window is closed, which is when it matters.
- **Animation frames per state** (6 to 8 drawn frames). Real motion, but image models
  drift between frames: most of the work is redoing art. Stills with motion in code look
  alive from 16 pictures.
- **Parts as layers** (body, tail, ears, hair apart, moved by code). Independent motion
  of the tail and ears from one drawing; a later step (the to-do's "later levels"),
  within the same pack.
- **A rigged 2D model (Live2D, Spine).** Smooth motion and lip sync, but it needs a rigged
  model the user does not have and a runtime Kaden does not ship.
- **Animated GIFs** (`QMovie`): one bit of transparency, so anime hair gets jagged edges.
- **Layer shell on Wayland** (`layer-shell-qt`): pins a surface above windows, but has no
  Python bindings.
- **A KWin window rule** (`kwinrulesrc`, written by Kaden or by the user from the docs).
  Keeps the position across logins, but Kaden would change the user's desktop settings,
  and they stay after Kaden is gone.
- **A setting for the stay-on-top hint alone.** KWin ignores it on Wayland, where the
  user is.
- **The art in Kaden's repository as the only mascot.** Simple, but the character is the
  user's choice; packs make it one of many.
- **A manifest per pack** (frame counts, names). Names by file say the same with nothing
  to write.
- **The bubble as a window of its own.** It could be any size, but on Wayland it could
  not be put beside the mascot, nor follow it when dragged.
- **The bubble until a reading time passes.** A long message would go before it was
  read; the user chose until clicked or new.
- **The widget's mask** (`QWidget.setMask`) for the click-through. Qt repaints a masked
  widget only inside its mask, so after a change of pose the last one's pixels stayed
  outside it (a second tail, black patches on KDE Wayland).

### Consequences

- With a pack chosen, the mascot shows Kaden's state on the desktop, window open or not
  (`tests/test_desktop_mascot.py`, `tests/test_desktop_window.py`).
- On KDE it stays above and comes back where it was left, but only while the user stays
  logged in; after logging in again it opens where KWin puts it.
- A moving figure can distract: its motion is slow, and **Hide mascot** is one right
  click.
- Generated pictures differ slightly between poses; one scale and baseline even out what
  they can.
