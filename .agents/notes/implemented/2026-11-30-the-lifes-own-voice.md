# Agent Note: The life's own voice

Status: implemented — the life speaks in a voice of its own, chosen in its settings, of the provider the user's chats use

Related: [voice conversation](2026-11-12-voice-conversation.md),
[natural voice on the GPU](2026-11-22-natural-voice-on-the-gpu.md),
[Continuous](2026-11-23-continuous.md).

## Problem

Kaden had one voice, set in the chats' Settings, and the life spoke in it too. The life
has its own name, personality and model, set in its own settings, but no voice of its
own: it sounded like the chats, and its settings said nothing about voice.

## Decision

- **An Ambient's voice row**, on Settings' **Voice** page beside the chats' voice
  ([one Settings window](2026-12-17-one-settings-window.md)): "Same as your chats" (the default),
  or one of the provider's voices, with Play to hear it, and Add… and remove for voices
  from a recording (Add… makes the recording the life's voice; the chats' stays). It
  applies at once, as the chats' voice does, Save or not; the settings hold the engine
  while open, so Play loads it once.
- **The same rows for both voices** (`settings.VoiceRows`): the **Voice provider** and
  **Load voice at start** are the app's, shown once on the page (the chats' rows'
  `app_rows`); each voice row lists the provider's voices, and a provider changed or a
  recording added or removed refreshes the other's list (`VoiceRows.after`).
- **One provider for both.** Its voices are the choices; a voice of the other provider
  is never loaded for the life. A saved voice the provider does not have (the provider changed,
  its recording was removed) speaks as the chats' voice (`VoiceMode.speaking_as`).
  Settings show it as "Same as your chats" and clear it when they open, so what
  they show is what stays; a provider tried while they are open leaves it for when that
  provider is chosen again.
- **Voice follows the view**, as it follows the conversation on screen: while the life's
  view shows, voice mode speaks as the life's voice (`VoiceMode.speak_as`, set in
  `MainWindow._life_frame`); in the chats, as the chats'. `VoiceMode.voice` stays the
  chats' choice. Within one provider a switch only sets the engine's voice, so changing
  views never loads models.
- **Kept with the app's look** (`life_voice` in `desktop.json`, beside `voice`), read at
  start and written at close: voice is the desktop app's, not the life's; a program
  driving the life has no voice.

## Alternatives considered

- **The chats' voice shown in its settings** (one voice for both). Quick, but choosing
  its voice changed the chats' as well. The provider and Load voice at start are shown in
  both, as they are the app's.
- **Any provider's voice for the life.** A natural voice for the life and Kokoro for the
  chats would load and free the GPU model on every change of view.
- **Kept in the life's own data** (with its name). The life's process would hold a
  setting only the desktop reads.
- **Applied on Save**, as the rest of the life's settings. Play would then have to speak
  a voice other than the engine's, while a reply may be read with it; and the chats'
  voice already applies at once.

## Consequences

- The life sounds like itself in its view, and the chats keep theirs
  (`tests/test_voice.py`, `tests/test_desktop_window.py`).
- With the natural voice in use, the life's voice can only be Natural or a recording;
  a Kokoro voice for the life needs the chats on Kokoro too.
- Its choice survives a restart only through a clean close, as the chats' voice does.
