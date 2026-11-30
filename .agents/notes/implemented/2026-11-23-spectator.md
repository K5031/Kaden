# Agent Note: Spectator

Status: implemented — while the user lets it, the life watches their screen: a cheap change filter, then a wake with the picture

Related: [seeing the screen](2026-11-12-seeing-the-screen.md),
[standing watches](2026-11-25-standing-watches.md),
[Continuous](2026-11-23-continuous.md),
[the life judges the screen itself](2026-11-30-the-life-judges-the-screen-itself.md),
[the agent owns its working state](2026-11-29-the-agent-owns-its-working-state.md),
[panel buttons](../rejected/2026-11-29-panel-buttons.md),
[desktop control](../proposed/2026-11-23-desktop-control.md),
[Spectator watches Kaden's screen](2026-11-30-spectator-watches-kadens-screen.md).

## Problem

The user wants the life to be there while they use the computer: see what they are doing
(a game, a video, code) and say something when it has something to say, as a friend
sitting beside them would. The `screenshot` tool looks only when asked, and nothing that
wakes the life tells it what the user is doing.

Two earlier choices have to hold:

- [Continuous](2026-11-23-continuous.md) declined the life seeing the user's chats: it
  would feel watched.
- What the user is doing does not come with a wake (the todo's "following more kinds of
  things").

Both are about the life learning what the user does without the user choosing it.
Spectator is the user choosing it: a switch of theirs, off by default, and while it is
off nothing about the screen reaches the life.

## Decision

### Two layers

1. **Change filter** (`ScreenWatch`, `kaden.tools.shell_files.spectator`): a capture
   every `LOOK_S` (5 s; the user's **Spectator looks every**, `spectator_every`, a number
   of at least 2 s), cut to the screen Kaden's window is on ([Spectator watches Kaden's
   screen](2026-11-30-spectator-watches-kadens-screen.md)), shrunk to a 64 × 36
   greyscale thumbnail (Pillow), compared with
   the thumbnail of the last outcome it gave: the mean difference of pixels, 0–1. Above
   `CHANGE` (0.08) it looks once more and gives an outcome only if that look is within
   `CHANGE` of it (a settled screen, not a scroll or a video in motion). Comparing with
   the last outcome, not the last look, lets slow change add up. Once an outcome is
   delivered it looks again after the user's **Spectator waits after each screen**
   (`spectator_gap`, 0 by default). A failed capture (a locked screen, say) gives
   nothing, and it keeps looking. What it gave becomes the comparison only in
   `ToolOutput.confirm`, so an outcome never delivered is given again. One look runs at
   a time: a second call (the agent's own, beside the kept watch) is refused for good.
2. **The life**: each outcome fires the watch, waking the life as its own time, within
   its daily amount, by `[Watch w4, ScreenWatch] The user's screen now.` and the line
   `spectator.SAY` (they see it too: comment, don't describe, or say nothing), with the
   picture as a JPEG of at most 1568 px on the long edge. It decides whether to say anything, and
   only the newest screen stays a picture in what it thinks with: see [the life judges the
   screen itself](2026-11-30-the-life-judges-the-screen-itself.md).

### The contract

- **Pictures in firings:** a watch outcome's attachments go into its notice as pictures.
  A watch that ends before its outcome is delivered drops it, whether or not the tool
  gave a `release`: turning the switch off drops a picture still on its way.
- **`ModelInfo.sees_images`**: False where a Core sends pictures as a line of text
  (`openai_compat` profiles with `images=False`, DeepSeek's); an outcome with pictures
  that would wake a life as its own time on a model that cannot see them does not wake
  it. Any other outcome comes in as always, its pictures as text where they cannot be
  seen.
- **Quick switches:** a "boolean" `ToolSetting` with an `icon` (`ToolSetting.quick`).
  `update_settings` saves it as any tool setting, then hands the value to every Tools
  module (`Tools.apply_setting`, which ignores names it did not declare) and reads the
  standing watches again (`_keep_standing_soon`), so a watch starts or ends without a
  restart or a turn. What the Tools have is what their factory was given, config.toml's
  options included (`ModuleState.tools_given`). A life is told at its next turn, which
  this does not start: `[The user turned off Spectator]`. A "screen" setting applies at
  once too ([Spectator watches Kaden's screen](2026-11-30-spectator-watches-kadens-screen.md));
  other tool settings apply at the next start. `RuntimeAPI` gains nothing: a program driving Kaden sees a new field
  only.

### The built-in module

- The setting **Spectator** (`spectator`, quick, `screen` icon, off by default).
  While it is on and there is a way to capture, the module offers `ScreenWatch`
  (`ToolSpec.watch`, read-only, deferred, titled "Spectator") and names it among its
  standing watches (not `as_user`). Standing watches are kept only on a conversation with
  a life, so only the life watches.
- Its description says that pictures of the screen Kaden's window is on, the window
  included, go to the provider each time it changes and settles, and that each screen
  shown counts toward the daily amount.

### The desktop

- Each picture the life was shown appears in its timeline as "Shown at 12:03" with the
  picture (`ShownItem`, for any note of Kaden's that carries pictures). A firing is
  otherwise the runtime's word to the life, hidden in its view; a picture of the user's
  screen is theirs to see leave.
- A button per quick switch in the life's view header, after Files, Made and Tools: the
  switch's icon, accented while on; its tooltip says the title, on or off, and the
  description. A click applies it at once. The same setting shows in the life's settings.
- The frontend knows quick switches, not this setting: it draws any.
- It is the user's switch, not the life's: no tool changes it.

## Alternatives considered

- **The life takes screenshots when it likes** (the existing tool). No new code, but it
  would need a timer to look, which Continuous declined, and could not know a change
  happened.
- **Fixed interval firings** (a picture every 10 minutes). Pays a wake for every
  unchanged screen, and wakes it because time passed.
- **A smaller model judging each change first** (the first build). Cheaper on a busy
  screen, but another mind chose what the life noticed: see [the life judges the screen
  itself](2026-11-30-the-life-judges-the-screen-itself.md).
- **How often as a choice** (2, 5, 15 or 60 s): no number type needed, but the user
  wanted any value; a number with a floor gives that and keeps captures from running
  back to back.
- **Looking as fast as captures come back.** Keeps a core busy decoding full-screen PNGs,
  and two looks a fraction of a second apart look "settled" mid-scroll.
- **A screen stream through the ScreenCast portal** (PipeWire): the way to watch at
  video rate on Wayland, with one consent; needs bindings with C parts. Portal screenshots
  a few seconds apart were checked on KDE (2026-11-30): no flash, no prompt.
- **Change detection by OCR or window titles.** Says what changed; window titles are not
  readable on Wayland, OCR is a heavy dependency.
- **Firings as the user's own messages** (`as_user`). Free of the daily amount, but an
  evening of film would cost without bound.
- **The switch applied at the next start** (the life's settings, as other tool settings).
  No runtime change, but each click restarts the life (a few seconds) and cuts off the
  turn under way; a privacy pause has to be instant and is used often.
- **A `RuntimeAPI` command for the switch.** A command every program driving Kaden would
  carry for one button; `update_settings` already carries tool settings.
- **The watch re-reads `settings.toml` itself.** No runtime change, but a module reading
  the runtime's file, and a watch listed as running while it does nothing.
- **A frontend toggle that knows the setting by name**: the frontend would know a tool.
- **Leaving Kaden's own window out.** The desktop frontend knows its focus, the watch
  runs in the life's process; a contract change for one case, and the user chose to
  share the screen.

## Consequences

- With the switch off nothing is captured and the life has no `ScreenWatch`; turning it
  on or off acts at once and costs no turn (`tests/test_watches.py`,
  `tests/test_tools_spectator.py`, `tests/test_desktop_window.py`).
- Everything on screen goes to the provider: chats with Kaden, a password field, a bank
  page. The docs say to turn it off first.
- The thresholds (`LOOK_S`, `CHANGE`) are first guesses, checked against a day of use on
  KDE.
- Pillow is a direct dependency.
