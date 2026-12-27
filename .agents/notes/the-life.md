# The life

The life is Continuous's agent ([one Kaden that lives
continuously](continuous.md#one-kaden-that-lives-continuously)): what it notices on the
user's screen, the expressions it shows on the desktop mascot and the voice it speaks in.
Related: [Spectator](spectator.md#watching-the-users-screen),
[standing watches](watches.md#standing-watches),
[a desktop mascot](mascot.md#a-desktop-mascot),
[voice conversation](voice.md#voice-conversation),
[natural voice on the GPU](voice.md#a-natural-voice-on-the-gpu).

## The life judges the screen itself

Status: implemented — Spectator gives every settled change to the life, which decides whether to say anything; no smaller model decides for it

### Problem

[Spectator](spectator.md#watching-the-users-screen) first passed each settled change of the
user's screen to a gate: the maintenance model decided whether the life would want to see
it. The gate chose what the life ever noticed, and the life could neither overrule it nor
know what it turned away. That is the judgment the life owns everywhere else (its notes,
watches, plan: [the agent owns its working
state](continuous.md#the-agent-owns-its-working-state)). In use the gate turned away the
user starting a two-hour video because it matched no note title; a friendlier prompt only
moved the line. A person beside the user sees the screen and decides for themselves
whether to say something. The gate existed only to save money.

### Decision

- **No gate.** Every settled change Spectator sees fires: the life is woken with the
  picture and may say nothing. No maintenance request is made for it.
- **The rhythm is the life's.** A firing never wakes the life during a turn; it comes in
  at its next one, so it gets at most one screen per turn. The user may add a wait after
  each screen: **Spectator waits after each screen (seconds)**, `spectator_gap`, a number
  of at least 0, 0 by default.
- **Only the newest screen stays a picture.** In each turn's request (`_faded`), the
  pictures of notes of Kaden's (a watch's) older than the newest such note go as a line,
  `FADED_PICTURE`: "[an earlier picture from a watch, no longer shown]". What the life
  said about them stays. A picture the user attached or a tool returned is untouched; the
  archive and the user's view keep every picture.
- **A picture the life's model cannot see does not wake it** (`ModelInfo.sees_images`):
  an outcome that would wake a life as its own time is confirmed and logged
  (`watch_unseen`), as the turn would only get a line of text. A chat's watch, or one
  kept as the user's, comes in as always.
- **What the user sees:** each picture the life was shown, in its timeline (`ShownItem`).

### Alternatives considered

- **Keep the gate with a friendlier prompt** (built and used 2026-11-30). Cheaper on a
  busy screen, but still another mind deciding what the life notices; its taste is the
  problem, not its wording.
- **A fixed gap** (3 minutes, then 1). Each number was a guess; the life's own turns
  already pace it, and the user's daily amount bounds the cost. The user can set one.
- **Random waits.** On average no cheaper than a fixed one, and the user could not tell a
  chosen silence from a pause.
- **Two newest screens as pictures.** Before and after, but the notice says the screen
  changed and the life's own words carry what came before; each picture is about 1,800
  tokens on every turn, and fading further back breaks more of the prompt cache.
- **Keep every picture until compaction.** No code, but each turn carries every screen of
  the session.

### Consequences

- The life sees what the user sees when it settles, and its silence is its own choice
  (`tests/test_watches.py`).
- Cost on a busy screen: about 2–3 cents a look on Sonnet 5.5 (the picture about 0.4¢,
  the rest the cached conversation and the reply), up to one look per turn; bounded by the
  daily amount and the user's wait. A cheaper model for the life's own time costs less.
- Replacing the previous picture with the line changes the prompt from that note on, so
  the cache misses for what follows it: little, as it is near the end.
- Compaction comes as often as before: Memory counts every stored picture (about 1,500
  tokens each) when it decides, faded in the request or not. Fading makes each turn
  cheaper, not the conversation shorter.
- The contract is smaller: `ToolOutput.screen_first`, `Screening` and
  `WatchInfo.screening` are gone.

## The life's expressions

Status: implemented — the agent can make its desktop mascot show an expression, with what it says or on its own, by a tool the desktop follows without knowing its name

### Problem

[The desktop mascot](mascot.md#a-desktop-mascot) shows what Kaden is
doing, but not how the life feels about it: a mascot pack's expressions (`happy`,
`pouting`, `waving`) were never shown. The user wants the life to drive them itself. The
mascot is the desktop app's; the life runs in another process, and modules never call
each other.

### Decision

- **A tool, `Expression`** (`tools/shell_files/expression.py`): one argument,
  `expression`, one of a fixed list, `EXPRESSIONS`: happy, laughing, cheering, waving,
  surprised, pouting, embarrassed, sad. Read-only and deferred (loaded with ToolSearch
  when wanted); a call only answers. Its description says it is for a moment that calls
  for it, and that nothing shows without a character. It runs unasked
  (`ShellFilesTools.confined`): it touches nothing, and a permission card would make the
  mascot ask instead. Every agent whose frontend shows expressions has it; the mascot
  shows the life's and the chats', not a sub-session's.
- **A frontend follows its calls without knowing it by name:** `ToolSpec.shown_in =
  "expression"` marks such a tool; it is offered only to a frontend that shows
  expressions (`FrontendInfo.shows`: the desktop app, Air, and the life's process, told by
  the app with `--shows`), and the runtime names such tools to frontends as it names titles
  and icons (`RuntimeSnapshot.shown_tools`, `ToolTitles.shown`; see
  [add-ons](modules.md#add-ons)). On a `ToolStarted` of one, the desktop app's window
  shows the call's `expression` on the mascot for a few seconds (`Mascot.express`,
  `EXPRESS_S` 4 s): the chats' through the window's controller
  (`MainWindow._mascot_heard`), the life's through `Life.take_shown` (each call with its
  display). Air shows the life's the same way (`air.SHOWS`, `Life.take_shown`).
- **A pack has any of the list.** One it lacks shows nothing; a pack's own pictures
  outside the list are never asked for.

### Alternatives considered

- **The pack's own list, kept current by the desktop** (as the window's screen is,
  [Spectator watches Kaden's screen](spectator.md#spectator-watches-kadens-screen)).
  Any custom expression would work, but each pack change would change the tool's
  description and its prompt; a fixed list is the same for every pack made to it, and was
  the one chosen.
- **Expressions inferred from what it says** (a happy word, a happy face). No tool, but a
  guess at the life's mood by someone else, which its own choice beats.
- **Markup in its reply** (`[happy]`). No contract change, but the text the user reads and
  the archive carry it.
- **Offered to the life only.** The Tools do not know which conversation has a life;
  deferred, the tool costs the chats one name in their prompt.

### Consequences

- The life can wave, laugh or pout on the user's desktop, and the desktop knows no tool
  by name (`tests/test_tools_expression.py`, `tests/test_life.py`,
  `tests/test_desktop_window.py`, `tests/test_call_descriptions.py`).
- A call shows as a step in the conversation, as any tool's does.
- The contract carries displays in general (`ToolSpec.shown_in`, `FrontendInfo.shows`,
  `RuntimeSnapshot.shown_tools`, `ToolTitles.shown`), of which expressions are one.
- A pack made for a custom expression cannot have it shown; the list grows in code.

## The life's own voice

Status: implemented — the life speaks in a voice of its own, chosen in its settings, of the provider the user's chats use

### Problem

Kaden had one voice, set in the chats' Settings, and the life spoke in it too. The life
has its own name, personality and model, set in its own settings, but no voice of its
own: it sounded like the chats, and its settings said nothing about voice.

### Decision

- **An Ambient's voice row**, on Settings' **Voice** page beside the chats' voice
  ([one Settings window](desktop-app.md#one-settings-window)): "Same as your
  chats" (the default), or one of the provider's voices, with Play to hear it, and Add…
  and remove for voices from a recording (Add… makes the recording the life's voice; the
  chats' stays). It applies at once, as the chats' voice does, Save or not; the settings
  hold the engine while open, so Play loads it once.
- **The same rows for both voices** (`settings.VoiceRows`): the **Voice provider** and
  **Load voice at start** are the app's, shown once on the page (the chats' rows'
  `app_rows`); each voice row lists the provider's voices, and a provider changed or a
  recording added or removed refreshes the other's list (`VoiceRows.after`).
- **One provider for both.** Its voices are the choices; a voice of the other provider is
  never loaded for the life. A saved voice the provider does not have (the provider
  changed, its recording was removed) speaks as the chats' voice
  (`VoiceMode.speaking_as`). Settings show it as "Same as your chats" and clear it when
  they open, so what they show is what stays; a provider tried while they are open leaves
  it for when that provider is chosen again.
- **Voice follows the view**, as it follows the conversation on screen: while the life's
  view shows, voice mode speaks as the life's voice (`VoiceMode.speak_as`, set in
  `MainWindow._life_frame`); in the chats, as the chats'. `VoiceMode.voice` stays the
  chats' choice. Within one provider a switch only sets the engine's voice, so changing
  views never loads models.
- **Kept with the app's look** (`life_voice` in `desktop.json`, beside `voice`), read at
  start and written at close: voice is the desktop app's, not the life's; a program
  driving the life has no voice.
- **All of this is the desktop app's.** Air talks only to the life and has one voice,
  kept in `air.json` ([one box for Ambient](air.md#one-box-for-ambient)).

### Alternatives considered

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

### Consequences

- The life sounds like itself in its view, and the chats keep theirs
  (`tests/test_voice.py`, `tests/test_desktop_window.py`).
- With the natural voice in use, the life's voice can only be Natural or a recording; a
  Kokoro voice for the life needs the chats on Kokoro too.
- Its choice survives a restart only through a clean close, as the chats' voice does.
