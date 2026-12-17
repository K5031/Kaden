"""Voice in the window: gets the speech models, opens the microphone, and runs the
conversation (turns.Voice) on the open conversation's events. The microphone and the
speaker are switched on and off apart."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2
import numpy as np
from PySide6.QtCore import QObject, Signal

from kaden.api import MessageCommitted, Role, RuntimeEvent, StateChanged, Text, TextDelta
from kaden.frontends.desktop.viewmodel import Controller
from kaden.frontends.desktop.voice import download
from kaden.frontends.desktop.voice.natural import (
    NATURAL,
    RECORDING_TYPES,
    RECORDINGS_DIR,
    installed,
    prepare_recording,
    recording,
)
from kaden.frontends.desktop.voice.turns import Engine, Player, State, Voice

logger = logging.getLogger(__name__)

# The voices to choose from, as Claude's voice mode offers a few by name. With the
# natural voice: its own and those copied from recordings; otherwise Kokoro's best
# American English speakers, by their number in kokoro-multi-lang-v1_0.
KOKORO_VOICES = {"Heart": 3, "Bella": 2, "Nicole": 6, "Michael": 16, "Fenrir": 14}
DEFAULT_VOICE = "Heart"
# Who speaks: Kokoro always, and first: light, on the CPU, so a game keeps the GPU; the
# natural voice, Chatterbox, where it is installed and chosen.
CHATTERBOX, KOKORO = "Chatterbox", "Kokoro"
SAMPLE = "Hi, I'm Kaden. This is how I sound when we talk."
STATUS = {State.LISTENING: "Listening…", State.THINKING: "Thinking…",
          State.SPEAKING: "Speaking… Esc to interrupt"}


def _kokoro(folder: Path) -> Engine:
    from kaden.frontends.desktop.voice.engine import Kokoro, Parakeet, SherpaEngine
    return SherpaEngine(folder, Kokoro(folder), Parakeet(folder))


def _chatterbox(folder: Path) -> Engine:
    from kaden.frontends.desktop.voice.engine import SherpaEngine
    from kaden.frontends.desktop.voice.natural import Chatterbox, Whisper
    with ThreadPoolExecutor(2) as pool:  # both load onto the GPU at once
        speech, listener = pool.submit(Chatterbox, folder), pool.submit(Whisper, folder)
        return SherpaEngine(folder, speech.result(), listener.result(), check=True)


def _microphone(heard: Callable[[np.ndarray], object]) -> object:
    from kaden.frontends.desktop.voice.audio import Microphone
    return Microphone(heard)


def _speaker() -> Player:
    from kaden.frontends.desktop.voice.audio import Speaker
    return Speaker()


class VoiceMode(QObject):
    """`listening`: the microphone is on; `speaking`: replies are read aloud. `changed`
    is emitted whenever either or `status` changes. `ask` puts a question to
    the user and answers whether they agreed. Nothing of speech is loaded until voice
    mode is turned on, and it is freed again once both are off, unless the user chose to
    load it at start (`load_at_start`). `natural`: Chatterbox, the natural voice, can be
    chosen as the provider (installed() when not given); Kokoro always can. The provider
    is the one that speaks the voice chosen, and picks the engine. `engine`: one maker for
    every voice, for tests."""

    changed = Signal()

    def __init__(self, controller: Controller, folder: Path | None,
                 ask: Callable[[str, str], Awaitable[bool]], *,
                 engine: Callable[[Path], Engine] | None = None,
                 microphone: Callable[[Callable[[np.ndarray], object]], object] = _microphone,
                 speaker: Callable[[], Player] = _speaker,
                 models: tuple[download.Model, ...] | None = None,
                 transport: httpx2.AsyncBaseTransport | None = None,
                 natural: bool | None = None,
                 prepare: Callable[[Path, Path], None] = prepare_recording) -> None:
        super().__init__()
        self.natural = installed() if natural is None else natural
        self.controller, self.folder, self._ask = controller, folder, ask
        self._given_engine = engine
        self._make_microphone, self._make_speaker = microphone, speaker
        self._given_models = models  # instead of those the voice needs
        self._prepare = prepare  # what Kaden keeps of a recording added
        self._transport = transport
        self.listening = self.speaking = False
        self._recordings: list[str] = []  # the names of the voices copied from recordings
        self.voice = self._voices_of(self.providers()[0])[0]
        self._speak_as: str | None = None  # spoken in place of `voice` (speak_as)
        self.status = ""
        self.progress: float | None = None  # of the model download, while it runs
        self._engine: Engine | None = None
        self._engine_natural = False  # whether the engine loaded is the natural voice's
        self._chosen: dict[str, str] = {}  # each provider's voice chosen last, this run
        self._switching: asyncio.Task[None] | None = None  # to another engine, voice on
        self._previews = 0  # previews speaking: their engine is not freed under them
        self._voice: Voice | None = None
        self._microphone: object | None = None
        self._starting: asyncio.Task[None] | None = None
        self._previewing: Player | None = None  # the preview playing
        self._loading: asyncio.Task[None] | None = None  # the engine, while it loads
        self._load_at_start = False
        self._holds = 0  # what keeps the engine with voice off: a preview, open settings
        self._closing: asyncio.Task[None] | None = None  # an engine being freed
        self._streamed = False  # the reply under way came as deltas
        controller.listeners.append(self._event)

    @property
    def on(self) -> bool:
        return self.listening or self.speaking

    @property
    def talking(self) -> bool:
        """A reply is being read aloud now (`changed` says when this changes)."""
        return self._voice is not None and self._voice.state is State.SPEAKING

    @property
    def load_at_start(self) -> bool:
        """The user's choice: load the engine when Kaden starts, and keep it loaded."""
        return self._load_at_start

    @load_at_start.setter
    def load_at_start(self, on: bool) -> None:
        self._load_at_start = on
        if not on:
            self._free_if_unused()

    def hold(self) -> None:
        """Keep the engine loaded with voice off until release(): while the settings,
        where voices are tried, are open."""
        self._holds += 1

    def release(self) -> None:
        self._holds -= 1
        self._free_if_unused()

    def toggle_microphone(self) -> None:
        self._switch(not self.listening, self.speaking)

    def toggle_speaker(self) -> None:
        self._switch(self.listening, not self.speaking)

    def _switch(self, listening: bool, speaking: bool) -> None:
        was_on = self.on
        self.listening, self.speaking = listening, speaking
        if not self.on:
            self.stop()
            return
        if not was_on:
            self._starting = asyncio.ensure_future(self._start())
        elif self._voice is not None:
            self._voice.set_speaking(speaking)
            try:
                self._microphone_on(listening)
            except Exception as e:  # noqa: BLE001 - said; the speaker goes on
                self.listening = False
                self.controller.model.notify(f"Voice could not listen: {e}")
            self._voice.set_listening(self.listening)
        self.changed.emit()

    def _microphone_on(self, on: bool) -> None:
        assert self._voice is not None
        if on and self._microphone is None:
            microphone = self._make_microphone(self._voice.heard)
            microphone.start()  # type: ignore[attr-defined]
            self._microphone = microphone
        elif not on and self._microphone is not None:
            self._microphone.stop()  # type: ignore[attr-defined]
            self._microphone = None

    def stop(self) -> None:
        if self._starting is not None:
            self._starting.cancel()
        if self._voice is not None:
            self._voice.stop()
        if self._microphone is not None:
            self._microphone.stop()  # type: ignore[attr-defined]
        self._voice = self._microphone = self._starting = None
        self.listening = self.speaking = False
        self.progress = None
        self._say("")
        self._free_if_unused()

    def _free_if_unused(self) -> asyncio.Task[None] | None:
        """Free the engine (Engine.close, on a thread) when nothing uses it: voice is off,
        no preview plays, and the user did not choose to keep it loaded."""
        if self._engine is None or self.on or self._holds or self.load_at_start:
            return None
        return self._drop_engine()

    def _drop_engine(self) -> asyncio.Task[None] | None:
        """Free the engine loaded, if any, whatever uses it."""
        engine = self._engine
        if engine is None:
            return None
        self._engine = self._loading = None

        async def close() -> None:
            try:
                await asyncio.to_thread(engine.close)
            except Exception:  # memory not given back; voice still starts again
                logger.exception("the speech models could not be freed")
            finally:
                if self._closing is closing:
                    self._closing = None
        closing = self._closing = asyncio.ensure_future(close())
        return closing

    def providers(self) -> list[str]:
        return [KOKORO, CHATTERBOX] if self.natural else [KOKORO]

    @property
    def provider(self) -> str:
        """The one that speaks the voice chosen."""
        return CHATTERBOX if self._speaks_naturally() else KOKORO

    def set_provider(self, name: str) -> None:
        """Speak with `name` (one of providers()), in the voice last chosen of it this run,
        else its first; any other name changes nothing."""
        if name in self.providers() and name != self.provider:
            voices = self._voices_of(name)
            chosen = self._chosen.get(name)
            self.set_voice(chosen if chosen in voices else voices[0])

    def voices(self) -> list[str]:
        """The provider's voices: the natural voice and those copied from recordings, or
        Kokoro's."""
        return self._voices_of(self.provider)

    def _voices_of(self, provider: str) -> list[str]:
        return [NATURAL, *self._recordings] if provider == CHATTERBOX else list(KOKORO_VOICES)

    @property
    def speaking_as(self) -> str:
        """The voice it speaks in: the one given to speak_as where the provider has it,
        else the voice chosen."""
        return self._speak_as if self._speak_as in self.voices() else self.voice

    def speak_as(self, name: str | None) -> None:
        """Speak as `name` in place of the voice chosen while it is one of voices() (the
        life's voice, in its view); None: as the voice chosen. Never another engine."""
        self._speak_as = name
        self._engine_speaks_as()

    def _engine_speaks_as(self) -> None:
        """The loaded engine, where it is the provider's, set to speaking_as."""
        engine = self._engine
        if (engine is not None and self._engine_natural == self._speaks_naturally()
                and engine.voice != self.speaking_as):  # type: ignore[attr-defined]
            engine.voice = self.speaking_as  # type: ignore[attr-defined]
            asyncio.ensure_future(self._warm())

    def is_recording(self, name: str) -> bool:
        """Whether `name` is a voice copied from a recording (which can be removed)."""
        return name in self._recordings

    def _speaks_naturally(self, name: str | None = None) -> bool:
        """Whether `name` (the voice chosen when None) is spoken by the natural voice."""
        name = self.voice if name is None else name
        return self.natural and (name == NATURAL or name in self._recordings)

    def models(self) -> tuple[download.Model, ...]:
        """The speech models voice mode needs, as it is set."""
        if self._given_models is not None:
            return self._given_models
        return download.models(natural=self._speaks_naturally())

    def use(self, controller: Controller) -> None:
        """Talk with the conversation `controller` shows from now on; a voice conversation
        under way with another one ends."""
        if controller is self.controller:
            return
        if self.on:
            self.stop()
        self.controller.listeners.remove(self._event)
        self.controller = controller
        controller.listeners.append(self._event)

    def set_voice(self, name: str) -> None:
        """Speak as `name` (one of voices()) from now on; any other name changes nothing."""
        if name not in [v for p in self.providers() for v in self._voices_of(p)]:
            return
        before = self.voice
        self.voice = name
        self._chosen[self.provider] = name
        engine = self._engine
        if engine is None:  # a load under way loads what is chosen (_ready, preload)
            return
        if self._engine_natural == self._speaks_naturally(name):
            self._engine_speaks_as()
        elif self._starting is not None:  # starting: _ready loads the engine for it
            return
        elif self.on:  # another engine speaks it: asked for, then this one is freed
            if self._switching is None or self._switching.done():
                self._switching = asyncio.ensure_future(
                    self._switch_engine(before))
        elif not self._previews:  # a preview speaking frees it after (_ready swaps it)
            self._drop_engine()
            if self.load_at_start:
                asyncio.ensure_future(self.preload())

    async def _switch_engine(self, before: str) -> None:
        """With voice on: the chosen voice's models fetched first, with the user's yes;
        then its engine speaks in place of this one. On a no, `before`, the voice chosen
        before, of the engine loaded, is chosen again. One at a time: a voice chosen
        meanwhile is the one switched to."""
        assert self.folder is not None
        while True:
            chosen = self.voice
            needed = await asyncio.to_thread(download.missing, self.folder, self.models())
            if needed and not await self._get(needed):
                if self._speaks_naturally(self.voice) != self._engine_natural:
                    self._chosen.pop(self.provider, None)
                    self.voice = before
                    self._engine_speaks_as()  # one chosen meanwhile may have set it
                self._say("")
                return
            if self.voice == chosen or not needed:
                break  # else another was chosen while asked: its models are checked too
        listening, speaking = self.listening, self.speaking
        if not (listening or speaking) or self._engine_natural == self._speaks_naturally():
            self._say("")
            return  # turned off, or a voice of this engine chosen meanwhile
        self.stop()
        self._drop_engine()
        self._switch(listening, speaking)

    async def restore(self, name: str | None) -> None:
        """Find the recordings added before and speak as `name`, the voice chosen before,
        where it is still one of a provider's voices; the first provider's first otherwise."""
        if self.natural and self.folder is not None:
            self._recordings = await asyncio.to_thread(self._recorded, self.folder)
        self.voice = self._voices_of(self.providers()[0])[0]
        if name is not None:
            self.set_voice(name)

    async def add_recording(self, path: Path) -> str:
        """Keep what the voice hears of the recording at `path` (natural.start_of: its
        first half minute of talking, long pauses out) in the voice folder, as a voice
        named after the file, and speak as it; its name. Prepared once, here, rather than
        whenever the voice is made ready. OSError, or the audio library's error, when it
        cannot be read or kept."""
        if self.folder is None:
            raise RuntimeError("Voice needs Kaden's data folder, and there is none.")
        if path.stem in KOKORO_VOICES:
            raise ValueError(f"{path.stem} is one of Kokoro's voices: rename the recording "
                             "to add it.")
        folder = self.folder / RECORDINGS_DIR

        def copy() -> None:
            folder.mkdir(parents=True, exist_ok=True)
            if (old := recording(self.folder, path.stem)) is not None:  # one per name
                old.unlink()
            self._prepare(path, folder / f"{path.stem}.wav")
        await asyncio.to_thread(copy)
        self._recordings = sorted({*self._recordings, path.stem} - {NATURAL})
        self.set_voice(path.stem)
        return path.stem

    async def remove_recording(self, name: str) -> None:
        """Delete Kaden's copy of the recording voice `name` was made from (not the file
        the user added it from); its own voice, NATURAL, stays. Speaks as NATURAL if it
        spoke as `name`. OSError when it cannot be deleted."""
        if name not in self._recordings or self.folder is None:
            return
        folder = self.folder

        def delete() -> None:
            if (path := recording(folder, name)) is not None:
                path.unlink()
        await asyncio.to_thread(delete)
        self._recordings.remove(name)
        if self.voice == name:
            self.set_voice(NATURAL)
        else:
            self._engine_speaks_as()  # it may have been spoken as

    @staticmethod
    def _recorded(folder: Path) -> list[str]:
        found = {path.stem for path in (folder / RECORDINGS_DIR).glob("*")
                 if path.suffix.lower() in RECORDING_TYPES}
        return sorted(found - {NATURAL, *KOKORO_VOICES})

    async def preview(self) -> None:
        """Say SAMPLE in the chosen voice, getting the speech models first if need be;
        with voice off they are freed after it."""
        self.hold()
        self._previews += 1
        try:
            if not await self._ready():
                return
            assert self._engine is not None
            samples, rate = await asyncio.to_thread(self._engine.speak, SAMPLE)
            if self._previewing is not None:  # one preview at a time: the newest
                self._previewing.stop()
            speaker = self._previewing = self._make_speaker()
            try:
                await speaker.play(samples, rate)
            finally:
                speaker.close()
                if self._previewing is speaker:
                    self._previewing = None
        finally:
            self._holds -= 1
            self._previews -= 1
            if (closing := self._free_if_unused()) is not None:
                await closing

    async def _ready(self) -> bool:
        """The engine is loaded, its models fetched first with the user's yes; False when
        they said no."""
        if self.folder is None:
            raise RuntimeError("Voice needs Kaden's data folder, and there is none.")
        while True:  # a voice of the other engine may be chosen while one loads
            if self._engine is not None:
                if self._engine_natural == self._speaks_naturally():
                    self._say("")
                    return True
                self._drop_engine()
            self._say("Getting voice ready…")
            needed = await asyncio.to_thread(download.missing, self.folder, self.models())
            if needed and not await self._get(needed):
                self._say("")
                return False
            self._say("Getting voice ready…")
            await self._load()

    async def preload(self) -> None:
        """Load the engine and make the voice ready in the background, as when the user
        first turns voice on, but with nothing asked or shown: models not yet downloaded
        are left for that first time, and a load that fails is tried again then."""
        if self.folder is None:
            return
        while True:  # a voice of the other engine may be chosen while one loads
            if self._engine is not None:
                if self._engine_natural == self._speaks_naturally():
                    return
                self._drop_engine()
            if await asyncio.to_thread(download.missing, self.folder, self.models()):
                return
            try:
                await self._load()
            except Exception:  # noqa: BLE001 - tried again at the first click
                return

    async def _load(self) -> None:
        """Load the engine once: whoever asks while it loads waits for the same load."""
        if self._loading is None:
            self._loading = asyncio.ensure_future(self._make())
        try:
            await asyncio.shield(self._loading)
        except Exception:
            self._loading = None  # the next ask tries again
            raise

    async def _make(self) -> None:
        assert self.folder is not None
        if self._closing is not None:  # the GPU's memory back before loading again
            await self._closing
        natural = self._speaks_naturally()
        make = self._given_engine or (_chatterbox if natural else _kokoro)
        engine = await asyncio.to_thread(make, self.folder)
        if natural == self._speaks_naturally():  # else another engine's: _ready swaps it
            engine.voice = self.speaking_as  # type: ignore[attr-defined]
        self._engine, self._engine_natural = engine, natural
        await self._warm()
        self._free_if_unused()  # turned off while it loaded

    async def _warm(self) -> None:
        """Get the chosen voice ready; a recording that cannot be read shows up when it
        is spoken, so it is not reported here."""
        if (engine := self._engine) is None:  # freed meanwhile
            return
        try:
            await asyncio.to_thread(engine.warm)
        except Exception:  # noqa: BLE001, S110 - see the docstring
            pass

    def interrupt(self) -> bool:
        """Stop reading the reply and listen; False when nothing was being read."""
        if self._voice is None or self._voice.state is not State.SPEAKING:
            return False
        self._voice.interrupt()
        return True

    @property
    def spoken(self) -> bool:
        """Messages sent now are part of a spoken conversation: their replies are read
        aloud."""
        return self._voice is not None and self.speaking

    async def _start(self) -> None:
        try:
            if not await self._ready():
                self.stop()
                return
            assert self._engine is not None
            self._voice = Voice(self._engine, self._make_speaker(), self._said, self._moved,
                                failed=self._failed, listening=self.listening,
                                speaking=self.speaking)
            self._microphone_on(self.listening)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - shown; voice stays off
            self.stop()
            self.controller.model.notify(f"Voice could not start: {e}")
            return
        self._starting = None
        self._voice.start(agent_busy=self.controller.model.busy)

    async def _get(self, needed: list[download.Model]) -> bool:
        size = download.megabytes(needed)
        if not await self._ask(
                "Download the speech models?",
                f"Voice needs speech models ({size} MB). They run on this "
                "computer: what you say is not sent to a speech service."):
            return False
        assert self.folder is not None

        def progress(done: float) -> None:
            self.progress = done
            self._say(f"Downloading speech models: {round(done * size)} of {size} MB")

        progress(0.0)
        try:
            await download.fetch(self.folder, needed, progress, transport=self._transport)
        finally:
            self.progress = None
        return True

    def _failed(self, error: Exception) -> None:
        self.stop()
        self.controller.model.notify(f"Voice stopped: {error}")

    def _said(self, text: str) -> None:
        self.controller.send(text, spoken=self.speaking, refused=self._not_sent)

    def _not_sent(self) -> None:
        """What was said was not taken (refused, or the chat needs a folder first): no
        reply comes, so it listens again."""
        if self._voice is not None:
            self._voice.agent_idle()

    def _moved(self) -> None:
        if self._voice is not None:
            self._say(STATUS.get(self._voice.state, ""))

    def _say(self, status: str) -> None:
        self.status = status
        self.changed.emit()

    def _event(self, event: RuntimeEvent) -> None:
        voice = self._voice
        if voice is None:
            return
        match event:
            case TextDelta(text=text):
                self._streamed = True
                voice.reply(text)
            case MessageCommitted(message=message) if message.role is Role.ASSISTANT:
                if not self._streamed:  # a Core that does not stream: read it now
                    voice.reply("".join(b.text for b in message.blocks if isinstance(b, Text)))
                self._streamed = False
                voice.reply_ended()
            case StateChanged():
                if not self.controller.model.busy:
                    voice.agent_idle()
