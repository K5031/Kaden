# Agent Note: A natural voice on the GPU

Status: implemented — with an NVIDIA GPU and the optional `voice-gpu` install, Kaden can speak with Chatterbox, chosen as the voice provider, in its own voice or one copied from a recording; with Kokoro by default and elsewhere

## Problem

[Voice conversation](2026-11-12-voice-conversation.md) speaks with Kokoro
(82M parameters) on the CPU, so that it works on any machine. It is clear but flat, and
its voices are a fixed set; the user finds it does not sound real and the choice too
small. Their machine has an NVIDIA GPU (RTX 5060, 8 GB), which runs far better open
models at speaking speed.

## Decision

- **Chatterbox** (Resemble AI, open source, MIT, `voice/natural.py`) speaks where the
  `voice-gpu` extra is installed (`chatterbox-tts`, which brings PyTorch with CUDA) and
  the user chose it. Kokoro speaks otherwise: it is the default even with Chatterbox
  installed, as Kaden is to be light beside a game, and Chatterbox holds about 5 GB of
  GPU memory and computes on the GPU at each sentence. Silero hears when the user talks
  either way; `SherpaEngine`
  hands speaking to a `Speech` (`Kokoro` or `Chatterbox`) and transcribing to a
  `Listener` (`Parakeet`, or [Whisper on the GPU](2026-11-23-whisper-listens-on-the-gpu.md)
  with the natural voice).
- **Its English model,** so Kaden speaks English only: the multilingual model was
  [tried for Chinese twice and dropped](../rejected/2026-11-22-talking-in-chinese.md).
- **Python 3.14.** RTX 50 GPUs need PyTorch 2.7 or later, which `chatterbox-tts` allows on
  Python 3.14 only (it holds PyTorch at 2.6 below that). The extra installs nothing on
  older Pythons, so there Kaden speaks with Kokoro.
- **Its weights** (3.2 GB) are fetched into Kaden's voice folder with the other speech
  models and the same question, not into Hugging Face's cache, once Chatterbox is chosen;
  Kokoro's, as the default, when voice is first turned on.
- **The voice provider** (Settings → General → Voice provider, `VoiceMode.providers`):
  **Kokoro** (first, the default) or **Chatterbox**, chosen apart from the voices, each
  with its own: Chatterbox's own (**Natural**) and any copied from a recording the user adds (Voice →
  Add…, kept in the voice folder under the file's name); Kokoro's five named voices,
  light on the CPU. The provider picks the engine: another one frees the loaded engine
  and loads its own, at once while voice is on. Without the natural voice, Kokoro alone,
  and no provider row. The life's own voice is one of the provider's: see [the life's
  own voice](2026-11-30-the-lifes-own-voice.md).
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

## Alternatives considered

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

## Consequences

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
