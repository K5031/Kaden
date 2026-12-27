# Voice

Voice lets the user talk with Kaden and hear its replies, with speech running on the
user's machine. It belongs to the window frontends (`frontends/voice/`, shared by
[Air](air.md#one-box-for-ambient) and the [desktop app](desktop-app.md#a-qt-desktop-app));
the runtime and the other modules keep working in text.

## Voice conversation

Status: implemented — the window frontends have a voice mode: it listens, sends what was said, and reads the reply aloud, with speech running on the user's machine

### Problem

Kaden is used by typing and reading. The user wants a conversation by voice in the
desktop app: speak, hear the answer, speak again, without touching the keyboard. Claude's
API takes and gives text only, so the listening and the speaking have to come from
somewhere else.

### Decision

#### Voice belongs to the window frontends

The runtime and the other modules keep working in text. In voice mode the window
frontend (the desktop app or [Air](air.md#one-box-for-ambient), sharing `frontends/voice/`)
turns what the user says into a message (`RuntimeAPI.send`) and reads the reply aloud
from the events it already gets (`TextDelta`, `MessageCommitted`). The conversation in
the archive is the same as a typed one, and stays readable on screen while it is spoken.

The one thing the runtime learns is that a message's reply is read aloud:
`send(..., spoken=True)`, kept with the message (`Message.spoken`); see
[microphone and speaker apart](#microphone-and-speaker-apart). When that differs from the message the user
wrote before, the runtime appends a notice of its own after the message
(`config.VOICE_ON_NOTICE`: write only what sounds right when
spoken, without emoji, kaomoji, symbols or markup, whatever else its instructions say
about style; `VOICE_OFF_NOTICE` when typing is back). Both tell the agent not to mention
them and are not shown to the user (`Message.hidden`): the first version was a
visible line, and the agent greeted the user back to typing. This is the usual pair for
voice agents: the model is told its words will be spoken, and what still is not a word
is taken out before the speech engine (`voice/speech.py`). A notice is part of the conversation,
so the start of every request stays the same and a provider's prompt cache stays valid.
It follows the message it speaks of ("from the message above on"). A reopened conversation
finds whether the user was listening at the last message they wrote (`Runtime._was_spoken`).

#### Speech runs on the user's machine

One library, sherpa-onnx, does all three jobs on the CPU (`voice/engine.py`):

| Job | Model | Download |
|---|---|---|
| Hear when the user starts and stops talking | Silero VAD | under 1 MB |
| Speech to text | NVIDIA Parakeet TDT 0.6b v2 (English), 8-bit | 482 MB |
| Text to speech | Kokoro multi-lang v1.0, voice `af_heart` | 350 MB |

The models are not shipped with Kaden. The first time voice mode is turned on, the app
says what it needs and how large it is, and downloads them into `<data dir>/voice/` when
the user agrees (`voice/download.py`); a model is in place only once it is whole. Sound
goes in and out through Qt Multimedia (`voice/audio.py`). Nothing of this is imported
until voice mode is first turned on.

Where an NVIDIA GPU and the `voice-gpu` extra are there and the user chooses it,
Chatterbox speaks instead of Kokoro: see [a natural voice on the GPU](#a-natural-voice-on-the-gpu).

sherpa-onnx is held below version 2: version 2.0.1 speaks Kokoro only from a word list
and leaves out every word that is not in it (plurals, names), where 1.13 falls back to
espeak-ng for them.

#### Taking turns

`voice/turns.py` is plain logic over an engine, a player and a send function; `voice/mode.py`
connects it to the window, the controller's events, the microphone and the download.

- The microphone and speaker buttons in the desktop app's message box (in Air, **Listen**
  and **Read replies aloud** on its Voice page) turn listening and reading aloud on and
  off, apart ([microphone and speaker apart](#microphone-and-speaker-apart)).
  While either is on, the message box shows what is happening: Listening, Thinking,
  Speaking.
- Kaden listens until the user has been silent for 0.9 s, then sends what was said. It
  listens only when it is its turn to.
- The reply is spoken sentence by sentence while it streams (`voice/speech.py`), each
  made into sound while the one before plays. Code
  blocks, tables, links' addresses, markup and symbols that are not words are left out of
  the speech and stay on screen.
- **Playback** is one stream for the whole conversation (`audio.Speaker`), with 50 ms
  of silence kept queued between sounds, in 16-bit stereo with each sample in both
  channels: a one-channel stream reaches only the left ear on PipeWire through Qt's
  output, and a stream opened per sentence started cold, so a sound chip that sleeps in
  pauses (`snd_hda_intel` power saving) lost the first syllable while waking. A Qt
  stream stays on the device it was opened on, so each sound checks the default output
  as it starts and reopens there if it changed: a switch is heard from the next sentence.
- While Kaden speaks, the microphone is not listened to: without echo cancellation it
  would hear itself. Esc stops the speech and listens; what is left of that reply stays
  unread, whoever set the agent going. With nothing being read, Esc stops the agent.
  That is the desktop app's Esc; in Air, Esc folds the conversation or hides the box and
  leaves the speech alone ([a global shortcut](air.md#a-global-shortcut)).
- Tool steps and permission prompts work as in a typed conversation; a prompt waits for
  a click. With the speaker on, a typed message is answered aloud too.

### Alternatives considered

- **A cloud speech service** (OpenAI, ElevenLabs, Deepgram). Better voices and nothing
  to download, but a second API key, a cost per minute, and everything said goes to
  another company. Kaden's direction is an agent that runs by itself on the user's
  machine.
- **Qt's own text to speech** (speech-dispatcher). Nothing to download, but the voice is
  robotic, and it does not listen, so a speech library is needed anyway.
- **Separate libraries** (faster-whisper to listen, Piper to speak, a third for voice
  activity). Three dependencies and three model formats where one covers it.
- **Whisper for speech to text.** Multilingual, but slower on a CPU and less accurate in
  English than Parakeet at the same size. Another language is a model swap later.
- **Kokoro v0.19, English only.** Smaller (304 MB), but an older voice, and sherpa-onnx 2
  does not load it at all.
- **Voice as a module kind of its own**, or audio blocks in messages. The spec leaves room
  for audio content, but the model takes text: a new module kind would carry sound
  through the runtime only to turn it into text at the other end.
- **A system prompt section while voice is on.** Simpler, but every switch rewrites the
  provider's cache for the whole conversation.
- **The notice as the user's message, marked by its first words.** Built first, in front
  of the message: the conversation's title was then made of the notice ("Voice Chat
  Response Style Instructions"). A message says who wrote it (`Message.author`), so titles
  and previews read only what the user wrote.
- **Moving a sound already playing when the default output changes**
  (`audioOutputsChanged`). It needs the interrupted sound's position carried to the new
  stream; switching at the next sentence needs nothing.
- **`RuntimeAPI.set_spoken(on)`**, a mode on the runtime. A flag on each message says the
  same without state a frontend has to keep in step.

### Consequences

- Checked with the real models, no sound device: a question spoken by the engine and fed
  in as microphone sound was heard as one utterance, transcribed word for word, sent, and
  the scripted reply read in three sentences, its code block and kaomoji left out. On the
  user's laptop the models load in under 2 s, 4 s of speech is understood in 0.1 s and
  spoken in 0.5 s.
- Checked with Opus 5.5: asked aloud how to list files on Linux, it answered in plain
  sentences without a list or a code block.
- Not checked: a real microphone, and speech from the speakers; the speaker was run with
  silence only.
- No talking over Kaden: interrupting takes a key, not the voice.
- English only, and about 1 GB on disk once unpacked.
- The desktop extra grows by Qt's add-ons (about 300 MB installed), sherpa-onnx (40 MB)
  and numpy, also for those who never talk to it.
- A pause of more than 0.9 s in the middle of a sentence ends the turn; what is said
  while Kaden thinks or speaks is not heard.
- A noisy room can be taken for speech and send nonsense, or keep a turn from ending.

## Microphone and speaker apart

Status: implemented — the message box has a microphone button and a speaker button, each switching its half of voice

### Problem

Voice is one switch ([voice conversation](#voice-conversation)):
it opens the microphone and reads every reply aloud together. The user wants them
apart: to talk and read the answers, or to type and hear them.

### Decision

- The message box has a microphone button and a speaker button (`VoiceMode.listening`,
  `speaking`). Each turns its half on and off; either alone, or both.
- **Microphone:** Kaden listens when it is its turn to, and sends what was said.
- **Speaker:** each reply is read aloud while it streams; Esc stops the rest of that
  reply, whether it answers something said or typed (`turns.Voice` mutes until the reply
  ends).
- Each half can be turned on or off in the middle of a conversation; the other half goes
  on (`Voice.set_listening`, `set_speaking`). Turning the speaker off stops the reading
  at once. With the microphone off and nothing read, the conversation is `State.QUIET`.
  With both off, voice is off.
- `Message.spoken` says that the reply is read aloud, whichever way the message was
  written: it is what the agent's style follows (`VOICE_ON_NOTICE`: write what sounds
  right spoken; `VOICE_OFF_NOTICE` when the user reads again). A message said aloud with the speaker off is read on screen, so it is
  not `spoken`. The field and its column keep their name, so the archive's schema stays.
- The speech models are fetched and loaded together, whichever half is turned on
  first.

### Alternatives considered

- **Dictation, as Claude has it:** the microphone puts the words into the message box
  and the user sends them. It is a different thing from the turn-taking that exists; the
  user asked for a switch for each half of what is there.
- **A new message flag for "said aloud"** beside `spoken`. Nothing reads it: the agent's
  style depends only on whether the reply is heard. A new column would be a new schema
  version for nothing.
- **Load only the half in use.** With the natural voice a speaker alone would not load
  Whisper (about 1.6 GB of GPU memory). Kept for later: it splits the engine and the
  download in two, and both load at once, so it costs memory, not time.

### Consequences

- Talking and reading, or typing and listening, each without the other.
- With the natural voice, the speaker alone still holds Whisper in GPU memory, and the
  microphone alone Chatterbox.
- A message said with the microphone and read on screen gets no hint that it was spoken,
  so the agent may not allow for words the listener heard wrong.
- Checked in tests with a scripted engine; the two icons were looked at rendered. Not
  checked with a real microphone and speaker.

## A natural voice on the GPU

Status: implemented — with an NVIDIA GPU and the optional `voice-gpu` install, Kaden can speak with Chatterbox, chosen as the voice provider, in its own voice or one copied from a recording; with Kokoro by default and elsewhere

### Problem

[Voice conversation](#voice-conversation) speaks with Kokoro
(82M parameters) on the CPU, so that it works on any machine. It is clear but flat, and
its voices are a fixed set; the user finds it does not sound real and the choice too
small. Their machine has an NVIDIA GPU (RTX 5060, 8 GB), which runs far better open
models at speaking speed.

### Decision

- **Chatterbox** (Resemble AI, open source, MIT, `voice/natural.py`) speaks where the
  `voice-gpu` extra is installed (`chatterbox-tts`, which brings PyTorch with CUDA) and
  the user chose it. Kokoro speaks otherwise: it is the default even with Chatterbox
  installed, as Kaden is to be light beside a game, and Chatterbox holds about 5 GB of
  GPU memory and computes on the GPU at each sentence. Silero hears when the user talks
  either way; `SherpaEngine`
  hands speaking to a `Speech` (`Kokoro` or `Chatterbox`) and transcribing to a
  `Listener` (`Parakeet`, or [Whisper on the GPU](#whisper-listens-on-the-gpu)
  with the natural voice).
- **Its English model,** so Kaden speaks English only: the multilingual model was
  [tried for Chinese twice and dropped](#talking-in-chinese).
- **Python 3.14.** RTX 50 GPUs need PyTorch 2.7 or later, which `chatterbox-tts` allows on
  Python 3.14 only (it holds PyTorch at 2.6 below that). The extra installs nothing on
  older Pythons, so there Kaden speaks with Kokoro.
- **Its weights** (3.2 GB) are fetched into Kaden's voice folder with the other speech
  models and the same question, not into Hugging Face's cache, once Chatterbox is chosen;
  Kokoro's, as the default, when voice is first turned on.
- **The voice provider** (Settings → Voice → Voice provider, `VoiceMode.providers`):
  **Kokoro** (first, the default) or **Chatterbox**, chosen apart from the voices, each
  with its own: Chatterbox's own (**Natural**) and any copied from a recording the user adds (in the
  desktop app, Voice → Add…, kept in the voice folder under the file's name); Kokoro's five named voices,
  light on the CPU. The provider picks the engine: another one frees the loaded engine
  and loads its own, at once while voice is on. Without the natural voice, Kokoro alone,
  and in the desktop app no provider row (Air always shows it). The life's own voice is one of the provider's: see [the life's
  own voice](the-life.md#the-lifes-own-voice).
- On an RTX 5060, it makes speech about twice as fast as it plays, in 3.7 GB of GPU
  memory; as each sentence is made while the one before plays, only the first of a reply
  is waited for. Sentences are spoken as each is
  ready, as with Kokoro. It makes one sound ahead and no further: with nothing playing,
  one sentence alone, joined by the next ones while under 20 characters (`turns.FIRST`:
  "Okay." plays too briefly to cover making what follows); behind one playing, the
  sentences waiting together up to 120 characters (`turns.TOGETHER`), since each costs
  Chatterbox about a second however short and more text reads more naturally.
- Chatterbox sometimes repeats a word or phrase, or adds sounds like "hmm" (its English
  model has no guard against it): each sound it makes behind one playing is heard back by
  Whisper and made again, up to 3 takes, when it strays from its text (`engine.flaws`).
  The first sound of a reply is not checked: the check would add 0.2 s to every reply and
  1 to 2 s to a retry. Kokoro's sounds are not checked.
- **Freed when off.** Once the microphone and speaker are both off and nothing previews
  a voice, the engine is dropped and the models leave the GPU, unless **Load voice at
  start** is on (the user chose a voice ready at once over the memory).
- Chatterbox's watermark (Perth, inaudible) stays on.

### Alternatives considered

- **Chatterbox Turbo** (a smaller text model and a one-step sound decoder). On the user's
  GPU it made speech 4.2 times faster than it plays, against 1.9 times, in 3.3 GB against
  3.7 GB; the user found it sounded worse. Once sentences are made while the one before
  plays, the full model's speed only shows in the first sentence of a reply.
- **A cloud voice** (ElevenLabs, OpenAI). The most natural, but a second key, a cost per
  reply, and the reply text going to another company; the voice note rejected it for
  the same reasons.
- **Orpheus or another 3B speech model.** Very expressive, but 3B parameters is tight on
  8 GB beside other work, and slower to first sound.
- **Kokoro's other voices.** No install, but the same flat model.
- **Chatterbox for everyone, in the desktop extra.** Several GB of PyTorch on machines
  that cannot run it at speed.

### Consequences

- A natural voice, and any voice the user has a recording of, at no cost per reply and
  with nothing sent away.
- The extra is a few GB of PyTorch, a fast-moving dependency, and ties the install to
  Python 3.14.
- Measured on the user's machine: 4.8 s of imports, 5.2 s loading Chatterbox and
  Whisper, 1.2 s making the voice ready and 1.9 s for the first sentence, which **Load
  voice at start** spends in the background as the app opens; hearing a sound back takes 0.1 to 0.3 s. Freeing the models brings the
  GPU from 5.3 GB back to 360 MiB (torch's CUDA context stays while Kaden runs), and the
  next start loads them again.
- Whether CUDA works is known only when voice mode loads: with the extra but no usable
  GPU, voice mode says so and does not start, where Kokoro would have worked.
- Copying a voice from a recording copies anyone's voice: the user is the one who
  chooses the recording.

## Whisper listens on the GPU

Status: implemented — with the natural voice, Whisper large-v3-turbo on the GPU understands what the user says, in place of Parakeet on the CPU

### Problem

[Voice conversation](#voice-conversation) turned speech into text with
Parakeet TDT 0.6b v2, 8-bit, on the CPU. The user found it got their words wrong.
Parakeet does best on clear, standard English; names, casual speech and accents throw it
more than models trained on more varied speech.

### Decision

- Where the [natural voice](#a-natural-voice-on-the-gpu) speaks (the
  `voice-gpu` extra, an NVIDIA GPU, and Chatterbox chosen), Whisper large-v3-turbo (OpenAI, MIT, 809M
  parameters) transcribes (`natural.Whisper`), on the GPU in half precision, through
  `transformers`, which that extra already installs. English is set, not detected.
- Silero VAD still hears when the user starts and stops talking; only the transcribing
  changes. Without the natural voice, Parakeet stays.
- **Not speech, dropped:** Whisper writes something even for noise ("so", "Okay.",
  "you"), but unsure of it. What it writes with an average log-probability below −0.8
  is dropped: on the user's recordings, noise and silence scored −1.06 or lower and
  speech −0.37 or higher. The turbo model's own no-speech probability stays at zero even
  for silence, so it cannot serve.
- **Loaded at float32 and halved on the GPU**, not loaded at float16: loading at float16
  sets torch's default type for the whole process while it loads, and Chatterbox, loading
  at the same time on another thread, then built layers in half precision and failed.
- Its weights (1.6 GB) are fetched into the voice folder with the other models, under
  the same question; Parakeet's are not fetched where Whisper listens.

### Trial

On the user's own voice, read aloud: the two agreed almost word for word; Whisper wrote
"Kaden" and "25" where Parakeet wrote "Caden" and "twenty four", and each slipped once.
Whisper took 0.3 s on the GPU for 21 s of speech, Parakeet 0.5 s on the CPU. On 24 s of
no talking, Whisper wrote short words without the guard and nothing with it.

### Alternatives considered

- **A bigger Whisper on the CPU, through sherpa-onnx.** No GPU needed, but several
  seconds for each thing said, where the GPU takes well under one.
- **faster-whisper (CTranslate2).** Faster than `transformers`, but a new library with its
  own CUDA build, where `transformers` and PyTorch are already installed.
- **Parakeet unquantized, or with hotwords.** A small gain on the same model; hotwords
  help with names only.

### Consequences

- Names and numbers come out better, and casual speech should too; on clear read speech
  the gain is small.
- About 1.7 GB more GPU memory beside Chatterbox, about 5 GB in all, and a 1.6 GB
  download.
- The confidence cut-off was set on one user's recordings; a mumbled real answer can
  fall under it and be dropped as noise.

## Talking in Chinese

Status: rejected — tried twice: the multilingual model's English sounded worse to the user than the English model's, and, chosen as a setting beside it, its Chinese did not sound good enough to them to keep

### Problem

[Voice conversation](#voice-conversation) is English only:
Parakeet understands only English, and the [natural voice](#a-natural-voice-on-the-gpu)
speaks with Chatterbox's English model. The user wanted to talk with Kaden in Chinese.

### Proposal

- With the natural voice, SenseVoice Small (sherpa-onnx, CPU, 163 MB) listens in Mandarin,
  Cantonese, English, Japanese and Korean, and Chatterbox's multilingual model speaks.
- No language setting, as in Claude's voice mode: each sentence spoken in the language its
  script shows (kana Japanese, Hangul Korean, Chinese characters Chinese, else English).
- Chinese, Japanese and Korean kept when read aloud, and `。！？` end a sentence.

### What the trials showed

On an RTX 5060, with Kaden's own download and engine code:

- **Multilingual V2** (`t3_mtl23ls_v2`, the only one the PyPI release 0.1.7 loads) often
  failed to stop after a short Chinese sentence: in about a third of runs it went on
  babbling for 15 to 40 s. Lower CFG, temperature or exaggeration did not help.
- **Multilingual V3** (`t3_mtl23ls_v3`, loadable only from Chatterbox's GitHub code at the
  time) stopped in every run; about 1 s per sentence, 18 s to load, 4.3 GB of GPU memory.
  SenseVoice transcribed its Chinese and English back almost word for word.
- Played side by side, the user found the English model's English better than V3's.

### The second try

Asked again, with the options laid out (Kokoro for Chinese sentences in another voice,
the multilingual model for everything, or both models swapped with a pause at each change
of language), the user first chose the multilingual model for everything, then a setting
(Settings → General → Languages): English with the English model, or English and Chinese
with the multilingual V3 model, Whisper choosing between the two languages by its own
first guess. It worked on the user's GPU (Chinese spoken in Chinese and heard back as
Chinese, about 1.5 s a sentence); used, its Chinese did not sound good enough to the user,
and it was removed.

What the try left that stays: Whisper is loaded at float32 and halved, as loading it at
float16 set torch's default dtype for the whole process while Chatterbox loaded on the
other thread; and a transcript that is only one of Whisper's stock inventions on noise
("Thank you.") is dropped.

### Alternatives considered

- **Both models, by language** (English model for English, V3 for Chinese). Together
  about 7.7 GB of GPU memory, more than the 7.6 GB card; at half precision, untested
  quality; swapped in and out, a 15 s pause at each change of language. Not wanted.
- **V3 for everything.** Chinese, at the cost of the English the user prefers.

### Consequences

- Voice conversation stays English only, with the English model's voice.
- Should Chinese come back: take V3 (not V2), and either a GPU with room for both models
  or the user's acceptance of V3's English.
