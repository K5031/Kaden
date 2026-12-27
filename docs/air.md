# Air

Air is Kaden's default window: one input box for talking with [Ambient](concepts.md#ambient),
and nothing else while nothing happens. Everything you can change is in its settings.
If you want your work chats and their full window, switch to the
[desktop app](desktop-app.md) (see [Switching](#switching-to-the-desktop-app)).

## The box

Type and press **Enter**. Ambient's reply shows under the box as they write it, and
fades once it is complete and you have had time to read it: about four seconds, plus a
second for every fifteen words. Only the latest reply shows; a long one scrolls,
following the newest words. Rest the pointer on a reply to keep it; it fades soon after
you move away. Every word stays in Ambient's memory, even after it fades.

To read back, press **Ctrl+H**: the conversation unfolds under the box, your messages in
grey and Ambient's below them, with the newest at the bottom. It holds about a hundred
messages from before Kaden started, and everything since. New replies are written into it
instead of fading while it is open. Press **Ctrl+H** or **Escape** to fold it away; hiding the box
folds it too.

While Ambient works, a grey line under the box says what it is doing.

When Ambient needs your answer, the question shows under the box until you answer it:

| It asks | You choose |
|---|---|
| Permission for an action | **Allow** (this time), **Always** (calls like it, from now on), **Deny** |
| A question with options | One of its options, question by question |
| Approval of its plan | **Go ahead** or **Not yet** |
| A proposal | **Do it** or **Dismiss** |

To a question or a plan, you can also answer in your own words.

## Keys

| Key | Does |
|---|---|
| **Enter** | Send |
| **Ctrl+H** | Show or fold away the conversation |
| **Escape** | Fold away the conversation, or hide the box (Kaden keeps running) |
| **Ctrl+,** | Open the settings |
| **Ctrl+P** | Keep the box above other windows, or stop |

These are the defaults: change them in **Settings → Keys**. Drag the box by its empty
space to move it.

## Showing and hiding it

To bring the box up with one key from anywhere, even in a game, open **Settings → Keys**
and choose **Change…** beside **Show or hide, anywhere**. Your desktop's shortcut dialog
opens: pick a key there. Pressed again while the box has your keyboard, it hides the
box. It works while Kaden runs.

Running `kaden` again (or Kaden from your app menu) also shows the box, or hides it when
it is in front. If your desktop does not offer global shortcuts, the Keys page says so:
bind the command `kaden-desktop` to a key in your desktop's settings instead.

To keep the box above your other windows, press **Ctrl+P** in the box (again to stop),
or turn on **Settings → Kaden → Keep the box above other windows**. On KDE this works on
Wayland too; on other Wayland desktops (GNOME) a window cannot be kept above.

Closing or hiding the box leaves Kaden running in the system tray. Ambient goes on
living there. When the box is hidden, a message from Ambient shows as a notification
(or beside the mascot, if it shows what they say). To quit, choose **Quit** from the tray
icon's menu.

## Settings

Open them with **Ctrl+,** in the box, or **Settings…** from the tray icon's menu.

| Page | What you change |
|---|---|
| **Ambient** | Their name, who they are, their model, and the daily amount their own time may cost. A model change applies when Ambient restarts. |
| **Permissions** | What Ambient may do without asking (applies when it restarts), and the answers it has kept (**Always** and **Never**). Loosening either asks you first. |
| **Provider** | The AI provider, its API key (none for **Local model**, see [A model on your computer](settings.md#a-model-on-your-computer)) and the model. A change of provider or key applies after a restart. The model is Ambient's while **Ambient → Model** is **Same as Kaden's**, from Ambient's next start. |
| **Voice** | Read replies aloud, listen instead of typing, and the voice. Speech runs on your computer. |
| **Mascot** | A [mascot](desktop-app.md#a-mascot-on-your-desktop) on the desktop: which one, its height, whether it shows what Ambient says, and whether it stays above other windows. |
| **Keys** | The key that shows or hides Kaden anywhere (set in your desktop's dialog), and the keys in the box. |
| **Kaden** | Which window opens: Air, the desktop app, or another window you installed (applies after a restart), and whether the box stays above other windows (at once). |

Voice, Mascot, Keys and keeping the box above apply at once. The other pages apply when you choose **Save**.
**Restart now** shows when a saved change needs a restart.

If Ambient cannot start, for example because no API key is set yet, the box says so and
the settings open on **Provider**.

## Switching to the desktop app

In **Settings → Kaden**, choose **Desktop app**, then **Save** and **Restart now**. The
desktop app has no such setting, so to come back, quit Kaden and set `frontend = "air"`
under `[modules]` in `settings.toml` in your data folder. Both windows share Ambient,
its memory, the voice models and the mascots.
