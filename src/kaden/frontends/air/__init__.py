"""Air: Kaden as one input box, for Ambient only. What Ambient says shows under the box
and fades; everything else is in its settings. See
.agents/notes/implemented/2026-12-24-a-minimal-frontend.md.

It hosts the life (frontends/life.py) as the desktop app does; the instance's own runtime
only hosts it and holds the settings. Its factory names the event loop it runs on (`run`
here: the window frontends' loop, in Air's look)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Coroutine, Mapping, Sequence
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from kaden.api import (
    AgentState,
    Frontend,
    FrontendInfo,
    InstancePaths,
    MessageCommitted,
    Role,
    RuntimeAPI,
    Text,
    Tools,
)

# As in the desktop app: resolve before any Qt import (PySide6 6.12 on Python 3.15).
_ = concurrent.futures.ThreadPoolExecutor

import qasync  # noqa: F401
from PySide6 import QtWidgets  # noqa: F401
from PySide6.QtGui import QKeySequence

from kaden.frontends import single
from kaden.frontends.life import Life

PREFERENCES = "air.json"  # Air's own choices (voice, mascot), in the data folder
VOICE_DIR = "voice"  # the speech models, shared with the desktop app
MASCOTS_DIR = "mascots"  # the mascot packs, shared with the desktop app
SHOWS = ("expression",)  # what Air shows of tool calls: the mascot's expressions


def run_on_qt(main: Coroutine[Any, Any, Any]) -> Any:
    from PySide6.QtWidgets import QApplication

    from kaden.frontends import loop
    from kaden.frontends.air import look

    def set_up(app: QApplication) -> None:
        look.apply(app)
        look.follow_system(app)
    if not loop.prepare("air", set_up):
        main.close()
        return None
    return loop.run(main)


def factory(options: dict[str, Any], paths: InstancePaths) -> AirFrontend:
    return AirFrontend(paths.data_dir, paths.config_file)


factory.display_name = "Air"  # type: ignore[attr-defined]
factory.kind = "window"  # type: ignore[attr-defined]
factory.event_loop = run_on_qt  # type: ignore[attr-defined]


def load_preferences(path: Path) -> dict[str, Any]:
    """Blocks."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_preferences(path: Path, preferences: Mapping[str, Any]) -> None:
    """Blocks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(preferences), indent=2), encoding="utf-8")


class AirFrontend(Frontend):
    def __init__(self, data_dir: Path, config_file: Path | None = None) -> None:
        self.data_dir = data_dir
        self.life = Life(data_dir, config_file=config_file, shows=SHOWS)
        self.app: Air | None = None  # while it runs

    def tools(self) -> Sequence[Tools]:
        return []

    @property
    def info(self) -> FrontendInfo:
        return FrontendInfo(name="air", interactive_permissions=True, kind="window",
                            shows=SHOWS)

    async def run(self, runtime: RuntimeAPI) -> None:
        """Returns on Quit, or when the runtime's event stream ends (a restart)."""
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            raise RuntimeError("Air runs on its own event loop (factory.event_loop)")
        if (await runtime.settings()).already_open:
            from kaden.frontends import loop

            await loop.hand_over(self.data_dir)
            return
        app = self.app = Air(runtime, self.life, self.data_dir)
        try:
            await app.run()
        finally:
            self.app = None


class Air:
    """The box, the tray, the mascot and the voice, on the life's conversation."""

    def __init__(self, runtime: RuntimeAPI, life: Life, data_dir: Path) -> None:
        from PySide6.QtGui import QAction, QIcon
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon

        from kaden.frontends import app_menu
        from kaden.frontends.air.box import Box

        self.runtime, self.life, self.data_dir = runtime, life, data_dir
        self.preferences_file = data_dir / PREFERENCES
        self.quit = asyncio.Event()
        self.tasks: set[asyncio.Task[Any]] = set()
        self.box = Box(name=life.name)
        self.box.settings_wanted.connect(lambda: self.open_settings())
        self.box.on_top_wanted.connect(lambda: self.set_box_on_top(not self.box_on_top))
        self.box.start_wanted.connect(lambda text: self.command(self._start_and_send(text)))
        self.box.hide_on_close = True  # closed by the window manager: hidden, Kaden goes on
        self.controller: Any = None
        self.voice: Any = None
        self.mascot: Any = None
        self.mascot_name: str | None = None
        self.mascot_size = 200
        self.mascot_says = False
        self.mascot_on_top = True
        self.box_on_top = False
        self._mascot_chosen = 0
        self._kwin_asked = False
        self._said_seen = 0
        self.settings: Any = None
        self._opening: asyncio.Task[None] | None = None  # the settings, while they open
        self._closing = False
        self.shortcut: Any = None  # the global key, through the desktop's portal
        self._connecting: asyncio.Future[None] | None = None  # its bind, while asked
        self._portal = AsyncExitStack()
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            tray = self.tray = QSystemTrayIcon(QIcon(str(app_menu.ICON)))
            tray.setToolTip("Kaden")
            menu = QMenu()
            for text, slot in (("Show", self.box.toggle),
                               ("Settings…", lambda: self.open_settings()),
                               ("Quit", self.quit.set)):
                action = QAction(text, menu)
                action.triggered.connect(slot)
                menu.addAction(action)
            tray.setContextMenu(menu)
            self._menu = menu
            tray.activated.connect(
                lambda reason: self.box.toggle()
                if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            tray.show()

    def command(self, awaitable: Any) -> None:
        task = asyncio.ensure_future(awaitable)
        self.tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[Any]) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            from kaden.frontends.viewmodel import user_message

            self.box.show_reply(user_message(error))

    async def run(self) -> None:
        from kaden.runtime import backup

        preferences = await asyncio.to_thread(load_preferences, self.preferences_file)
        self._use_keys(preferences.get("keys"))
        self.set_box_on_top(bool(preferences.get("box_on_top", False)))
        server = await single.listen(self.data_dir, self.box.toggle)
        self.box.toggle()
        ended = asyncio.create_task(self._until_the_stream_ends())
        quit = asyncio.create_task(self.quit.wait())
        backups = asyncio.create_task(backup.keep_backed_up(
            self.data_dir, failed=lambda why: self.box.show_reply(why)))
        try:
            self.command(self._start(preferences))
            self._connecting = asyncio.ensure_future(self._connect_shortcut())
            self.command(self._connecting)
            await asyncio.wait({ended, quit}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self._closing = True
            preferences = self._preferences()  # before the voice is stopped
            for task in (ended, quit, backups, *self.tasks):
                task.cancel()
            server.close()
            single.socket_path(self.data_dir).unlink(missing_ok=True)
            if self.mascot is not None:
                self.mascot.close()
            if self.voice is not None:
                self.voice.stop()
            if self.settings is not None:
                self.settings.close()
            self.box.hide_on_close = False
            self.box.close()
            self.box.deleteLater()
            if self.tray is not None:
                self.tray.hide()
            await self._portal.aclose()
            await self.life.aclose()
            await asyncio.to_thread(save_preferences, self.preferences_file, preferences)

    async def _until_the_stream_ends(self) -> None:
        async for _ in self.runtime.events():
            pass

    async def _start(self, preferences: Mapping[str, Any]) -> None:
        """The life's process, then the box, voice and mascot on its conversation."""
        self.life.listeners.append(self._life_changed)
        try:
            await self.life.start()
        except Exception as e:  # noqa: BLE001 - said in the box; the settings can fix it
            from kaden.frontends.viewmodel import user_message

            key = self.box.keys["settings"].toString(QKeySequence.SequenceFormat.NativeText)
            self.box.set_status(f"{self.life.name} could not start: {user_message(e)}"
                                + (f" {key} opens the settings." if key else ""))
            self.open_settings("Provider")
            return
        self._follow_life()
        if self.voice is not None:
            await self.voice.restore(preferences.get("voice"))
            if preferences.get("speaking"):
                self.voice.toggle_speaker()
        self.mascot_size = int(preferences.get("mascot_size", self.mascot_size))
        self.mascot_says = bool(preferences.get("mascot_says", self.mascot_says))
        self.mascot_on_top = bool(preferences.get("mascot_on_top", self.mascot_on_top))
        await self.use_mascot(preferences.get("mascot"))

    def _use_keys(self, saved: Any) -> None:
        from kaden.frontends.air.box import ACTIONS

        if not isinstance(saved, dict):
            return
        for action in ACTIONS:
            if isinstance(key := saved.get(action), str):
                self.box.set_key(action, QKeySequence(key))

    async def _connect_shortcut(self) -> None:
        """The global key, on a real display (not in tests, which run offscreen: they
        would bind it in the user's desktop)."""
        from PySide6.QtGui import QGuiApplication

        from kaden.frontends.air import shortcut

        if QGuiApplication.platformName() == "offscreen":
            return
        self.shortcut = await shortcut.connect(
            self._portal, on_activated=self.box.toggle, on_changed=self._shortcut_changed)
        self._shortcut_changed()

    def _shortcut_changed(self) -> None:
        if self.settings is not None:
            self.settings.show_global_key(self._global_key())

    def _global_key(self) -> str | None:
        """Its key; "" while it has none, or is still being bound (the desktop may be
        asking the user); None where there is none to have."""
        if self.shortcut is not None:
            return self.shortcut.trigger
        return "" if self._connecting is not None and not self._connecting.done() else None

    def _key_choice(self) -> Any:
        """What the settings show and change of the keys."""
        from kaden.frontends.air.settings import KeyChoice

        def set_key(action: str, key: str) -> None:
            self.box.set_key(action, QKeySequence(key))

        async def configure() -> None:
            if self._connecting is not None:
                await self._connecting  # bound first
            if self.shortcut is not None and self.shortcut.can_configure:
                await self.shortcut.configure()

        def change_global() -> None:
            self.command(configure())

        portable = QKeySequence.SequenceFormat.PortableText
        no_dialog = self.shortcut is not None and not self.shortcut.can_configure
        return KeyChoice({action: key.toString(portable) for action, key in self.box.keys.items()},
                         set_key, self._global_key(), None if no_dialog else change_global)

    def _preferences(self) -> dict[str, Any]:
        portable = QKeySequence.SequenceFormat.PortableText
        return {"keys": {action: key.toString(portable) for action, key in self.box.keys.items()},
                "voice": self.voice.voice if self.voice is not None else None,
                "speaking": bool(self.voice is not None and self.voice.speaking),
                "mascot": self.mascot_name, "mascot_size": self.mascot_size,
                "mascot_says": self.mascot_says, "mascot_on_top": self.mascot_on_top,
                "box_on_top": self.box_on_top}

    def _ask(self, text: str, details: str) -> asyncio.Future[bool]:
        from kaden.frontends.air.settings import confirm

        return confirm(self.box, text, details, "Download")

    # ── what the life does ────────────────────────────────────────────────

    def _follow_life(self) -> None:
        """The box and the voice on the life's process as it is now: a new one after a
        restart; none once it ended (the next message starts it again)."""
        from kaden.frontends.viewmodel import Controller, ConversationModel
        from kaden.frontends.voice.mode import VoiceMode

        life = self.life
        if not life.running:
            if self.controller is not None and not self._closing:
                self.controller = None
                self.box.detach(f"{life.name} is not running. Write to start them again.")
            return
        if life.snapshot is None:  # attaching: Life._start says when it is done
            return
        if self.controller is not None and self.controller.runtime is life.runtime:
            return
        controller = self.controller = Controller(life.runtime, ConversationModel())
        if self.voice is None:
            self.voice = VoiceMode(controller, self.data_dir / VOICE_DIR, self._ask)
            self.voice.changed.connect(self._follow)
        else:
            self.voice.use(controller)
        controller.listeners.append(self._heard)
        self.box.attach(controller)
        self.box.set_name(life.name)
        self.command(controller.run())

    async def _start_and_send(self, text: str) -> None:
        """What was written while the life's process did not run: it starts, then gets it."""
        self.box.set_status("Starting…")
        try:
            await self.life.start()
        except Exception:
            self.box.input.setText(text)
            raise
        await self.life.runtime.send(text)

    def _heard(self, event: Any) -> None:
        if (isinstance(event, MessageCommitted) and event.message.role is Role.ASSISTANT
                and not event.message.hidden and not self.box.isVisible()
                and self.tray is not None and not (self.mascot and self.mascot_says)
                and (words := "".join(b.text for b in event.message.blocks
                                      if isinstance(b, Text)).strip())):
            self.tray.showMessage(self.life.name, words[:300])
        self._follow()

    def _life_changed(self) -> None:
        self._follow_life()
        for display, arguments in self.life.take_shown():
            if (display == "expression" and self.mascot is not None
                    and isinstance(made := arguments.get("expression"), str)):
                self.mascot.express(made)
        self.life.take_questions()  # shown under the box
        self.life.take_messages()  # shown under the box as they come
        if len(self.life.said) > self._said_seen:
            self._said_seen = len(self.life.said)
            if (self.mascot is not None and self.mascot_says
                    and not self.box.isActiveWindow()):
                self.mascot.say(self.life.said[-1])
        self._follow()

    def _follow(self) -> None:
        """The mascot shows what the life does."""
        from kaden.frontends.mascot import mascot_state

        if self.mascot is None or self.controller is None:
            return
        model = self.controller.model
        snapshot = self.life.snapshot
        self.mascot.set_whom(self.life.name)
        self.mascot.set_state(mascot_state(
            model.state, life=True,
            wake_at=snapshot.duty_wake_at if snapshot is not None else None,
            talking=bool(self.voice is not None and self.voice.talking),
            asking=bool(model.prompts) or model.state is AgentState.AWAITING_PERMISSION))

    # ── the mascot ────────────────────────────────────────────────────────

    async def use_mascot(self, name: str | None) -> None:
        """Show the pack `name` (None: none); the last chosen wins over one loading."""
        from kaden.frontends import mascot as mascot_module

        self._mascot_chosen += 1
        chosen = self._mascot_chosen
        if self.mascot is not None:
            self.mascot.close()
            self.mascot = None
        self.mascot_name = None
        if name is None:
            return
        try:
            pack = await asyncio.to_thread(mascot_module.load_pack,
                                           self.data_dir / MASCOTS_DIR / name)
        except (OSError, ValueError) as e:
            if chosen == self._mascot_chosen:
                self.box.show_reply(f"The mascot {name} could not be shown: {e}")
            return
        if chosen != self._mascot_chosen:
            return
        shown = self.mascot = mascot_module.Mascot()
        self.mascot_name = name
        shown.set_pack(pack)
        shown.set_size(self.mascot_size)
        shown.set_on_top(self.mascot_on_top)
        shown.opened.connect(self.box.toggle)
        shown.said.connect(self._mascot_said)
        shown.hidden.connect(lambda: self.command(self.use_mascot(None)))
        self._follow()
        shown.show()
        self._keep_above()

    def set_box_on_top(self, on: bool) -> None:
        self.box_on_top = on
        self.box.set_on_top(on)
        if self.settings is not None:  # its switch, from the key
            self.settings.box_on_top.setChecked(on)
        if on:
            self._keep_above()

    def _keep_above(self) -> None:
        """KWin's script, which keeps Kaden's windows above on KDE Wayland: asked once a
        run, when one first wants it."""
        from PySide6.QtWidgets import QApplication

        from kaden.frontends import kwin

        if not self._kwin_asked:
            self._kwin_asked = True
            self.command(kwin.keep_above(QApplication.platformName()))

    def _mascot_said(self, text: str) -> None:
        shown = self.mascot
        if self.voice is not None:
            self.voice.interrupt()
        if shown is None or not self.life.running:
            return

        async def send() -> None:
            from kaden.frontends.viewmodel import user_message

            try:
                await self.life.runtime.send(text)
            except Exception as e:  # noqa: BLE001 - said where the user is looking
                shown.not_sent(text, user_message(e))
        self.command(send())

    def _mascot_choice(self, packs: list[str]) -> Any:
        """What the settings show and change of the mascot; `packs`, those found."""
        from kaden.frontends import mascot as mascot_module

        folder = self.data_dir / MASCOTS_DIR

        def resize(size: int) -> None:
            self.mascot_size = min(mascot_module.MAX_SIZE, max(mascot_module.MIN_SIZE, size))
            if self.mascot is not None:
                self.mascot.set_size(self.mascot_size)

        def set_says(on: bool) -> None:
            self.mascot_says = on
            if not on and self.mascot is not None:
                self.mascot.say("")

        def set_on_top(on: bool) -> None:
            self.mascot_on_top = on
            if self.mascot is not None:
                self.mascot.set_on_top(on)

        async def import_(source: Path) -> str:
            return await asyncio.to_thread(mascot_module.import_pack, source, folder)

        return mascot_module.MascotChoice(
            packs, self.mascot_name, self.mascot_size,
            lambda name: self.command(self.use_mascot(name)), resize, import_,
            self.mascot_says, set_says, self.mascot_on_top, set_on_top)

    # ── settings ──────────────────────────────────────────────────────────

    def open_settings(self, page: str | None = None) -> None:
        if self.settings is not None and self.settings.isVisible():
            if page is not None:
                self.settings.show_page(page)
            self.settings.raise_()
            self.settings.activateWindow()
            return
        if self._opening is not None and not self._opening.done():
            return  # opening already
        self._opening = asyncio.ensure_future(self._open_settings(page))
        self.command(self._opening)

    async def _open_settings(self, page: str | None) -> None:
        from kaden.frontends import mascot as mascot_module
        from kaden.frontends.air.settings import BoxChoice, SettingsWindow, read

        packs = await asyncio.to_thread(mascot_module.packs, self.data_dir / MASCOTS_DIR)
        choice = self._mascot_choice(packs)
        window = self.settings = SettingsWindow(
            self.runtime, self.life, await read(self.runtime, self.life), voice=self.voice,
            mascot=choice, keys=self._key_choice(),
            box=BoxChoice(self.box_on_top, self.set_box_on_top))
        window.finished.connect(lambda _: self.box.set_name(self.life.name))
        if page is not None:
            window.show_page(page)
        window.show()
