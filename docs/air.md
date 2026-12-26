# Air

Air is Kaden's default window: one input box for talking with [Ambient](concepts.md#ambient),
and nothing else while nothing happens. Everything you can change is in its settings.
If you want your work chats and their full window, switch to the
[desktop app](desktop-app.md) (see [Switching](#switching-to-the-desktop-app)).

## The box

Type and press **Enter**. Ambient's reply shows under the box and fades once you have
had time to read it: about four seconds, plus a second for every fifteen words. Only
the latest reply shows. Rest the pointer on a reply to keep it; it fades soon after you
move away. Every word stays in Ambient's memory, even after it fades.

To read back, press **Ctrl+H**: the conversation unfolds under the box, your messages in
grey and Ambient's below them, with the newest at the bottom. It holds about a hundred
messages from before Kaden started, and everything since. New replies join it instead of
fading while it is open. Press **Ctrl+H** or **Escape** to fold it away; hiding the box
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

Drag the box by its empty space to move it.

## Showing and hiding it

Run `kaden` again (or Kaden from your app menu) to show the box. If the box is already
in front, this hides it instead. To bring it up with one key, give that command a
global shortcut. In KDE: **System Settings → Keyboard → Shortcuts → Add New → Command
or Script**, then enter `kaden-desktop` and choose a key.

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
| **Provider** | The AI provider, its API key and the model. A change of provider or key applies after a restart. The model is Ambient's while **Ambient → Model** is **Same as Kaden's**, from Ambient's next start. |
| **Voice** | Read replies aloud, listen instead of typing, and the voice. Speech runs on your computer. |
| **Mascot** | A [mascot](desktop-app.md#a-mascot-on-your-desktop) on the desktop: which one, its height, whether it shows what Ambient says, and whether it stays above other windows. |
| **Kaden** | Which window opens: Air or the desktop app. Applies after a restart. |

Voice and Mascot apply at once. The other pages apply when you choose **Save**.
**Restart now** shows when a saved change needs a restart.

If Ambient cannot start, for example because no API key is set yet, the box says so and
the settings open on **Provider**.

## Switching to the desktop app

In **Settings → Kaden**, choose **Desktop app**, then **Save** and **Restart now**. The
desktop app has no such setting, so to come back, quit Kaden and set `frontend = "air"`
under `[modules]` in `settings.toml` in your data folder. Both windows share Ambient,
its memory, the voice models and the mascots.
