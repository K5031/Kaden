"""The event loop the window frontends run on (their factory's event_loop): a QApplication
and qasync's QEventLoop, since a GUI toolkit's loop must be the one that runs. A failure to
start is shown in a dialog: a double-clicked app has no visible stderr."""

from __future__ import annotations

import asyncio
import contextvars
import gc
import sys
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any

import qasync
from PySide6.QtCore import QAbstractEventDispatcher

from kaden.runtime import ModuleLoadError

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

GC_CHECK_S = 0.1


class QtEventLoop(qasync.QEventLoop):
    """qasync's loop with four fixes.

    Cyclic garbage is collected on the Qt thread only. Python collects in whichever thread
    allocates, such as an asyncio.to_thread worker importing a module, and a QObject destroyed
    off its own thread leaves its timers registered: the next one to fire crashes the process.
    While the loop is open, automatic collection is off and the loop collects by the same
    thresholds.

    run_until_complete does not process Qt events once the loop has stopped. qasync's does, and
    a task woken there fails ("not the running loop") and never resumes; asyncio.run calls it
    several times while shutting down. Callbacks still due run in the next run, as in asyncio.

    _add_reader and _add_writer take the `context` Python 3.15's transports pass, and run the
    callback in it; qasync's take none, so every socket read failed.

    close kills the Qt timers of the callbacks still due (a cancelled asyncio.timeout's), and
    a closed loop takes no new ones, as asyncio's. qasync's only marks its timer object
    stopped and kills each timer as it fires, and takes callbacks after close; once the closed
    loop is collected, as anything may be off the Qt thread, the next to fire crashes.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._gc_was_enabled = gc.isenabled()
        gc.disable()
        self._gc_check: asyncio.TimerHandle | None = self.call_later(GC_CHECK_S, self._collect)

    def _collect(self) -> None:
        due = [g for g, (count, threshold) in enumerate(zip(gc.get_count(), gc.get_threshold()))
               if threshold and count > threshold]
        if due:
            gc.collect(due[-1])
        self._gc_check = self.call_later(GC_CHECK_S, self._collect)

    def run_until_complete(self, future: Any) -> Any:
        if self.is_running():
            raise RuntimeError("Event loop already running")
        future = asyncio.ensure_future(future, loop=self)

        def stop(_: Any) -> None:
            self.stop()

        future.add_done_callback(stop)
        try:
            self.run_forever()
        finally:
            future.remove_done_callback(stop)
        if not future.done():
            raise RuntimeError("Event loop stopped before Future completed.")
        return future.result()

    def _add_callback(self, handle: asyncio.Handle, delay: float = 0) -> asyncio.Handle:
        self._check_closed()
        return super()._add_callback(handle, delay)

    def _add_reader(self, fd: Any, callback: Any, *args: Any,
                    context: contextvars.Context | None = None) -> None:
        if context is not None:
            callback, args = context.run, (callback, *args)
        super()._add_reader(fd, callback, *args)

    def _add_writer(self, fd: Any, callback: Any, *args: Any,
                    context: contextvars.Context | None = None) -> None:
        if context is not None:
            callback, args = context.run, (callback, *args)
        super()._add_writer(fd, callback, *args)

    def close(self) -> None:
        super().close()
        QAbstractEventDispatcher.instance().unregisterTimers(self._timer)  # qasync's timers
        if self._gc_check is not None:
            self._gc_check.cancel()
            self._gc_check = None
            if self._gc_was_enabled:
                gc.enable()


LOOK = "kadenLook"  # the QApplication property naming the frontend that set it up


def prepare(look: str, set_up: Callable[[QApplication], None],
            before: Callable[[], None] = lambda: None) -> bool:
    """The application for the frontend named `look`: made, after `before`, and set up by
    `set_up` when there is none. False when another frontend set the running one up: Qt
    is set up once per process (Qt's web engine loads before the application), so the
    launcher starts a new process for this one (addons.relaunch)."""
    from PySide6.QtWidgets import QApplication

    from kaden import addons

    app = QApplication.instance()
    if isinstance(app, QApplication):
        owner = app.property(LOOK)
        if owner is not None and owner != look:
            addons.relaunch = True
            return False
        return True
    before()
    app = application()
    app.setProperty(LOOK, look)
    set_up(app)
    return True


async def hand_over(data_dir: Path) -> None:
    """Another Kaden has the data folder: bring its window forward, or, when none
    answers (one with no window has it), say so once."""
    from PySide6.QtWidgets import QMessageBox

    from kaden.frontends import single

    if await single.show_other(data_dir):
        return
    box = QMessageBox(QMessageBox.Icon.Information, "Kaden",
                      "Kaden is already running without a window, using the same "
                      "data. Quit it, then open Kaden again.")
    closed = asyncio.get_running_loop().create_future()
    box.finished.connect(lambda _: closed.done() or closed.set_result(None))
    box.open()
    await closed


def application() -> QApplication:
    """The QApplication a window frontend runs in: made once, named and with Kaden's icon.
    The runtime shuts down first, then the loop, so a last window closed does not quit."""
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from kaden.frontends import app_menu

    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Kaden")
    app.setDesktopFileName(app_menu.APP_ID)
    app.setWindowIcon(QIcon(str(app_menu.ICON)))
    app.setQuitOnLastWindowClosed(False)
    return app


def run(main: Coroutine[Any, Any, Any]) -> Any:
    """`main` on QtEventLoop in the application; a failure to start in a dialog."""
    from PySide6.QtWidgets import QMessageBox

    try:
        return asyncio.run(main, loop_factory=QtEventLoop)
    except SystemExit as e:  # a bad config file
        if isinstance(e.code, str):
            QMessageBox.critical(None, "Kaden", f"Kaden could not start: {e.code}")
        raise
    except ModuleLoadError as e:
        QMessageBox.critical(None, "Kaden", f"Kaden could not start: {e}")
        raise SystemExit(1) from None
