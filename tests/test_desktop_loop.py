"""The desktop app's event loop."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import asyncio
import gc
import threading
import weakref
from typing import Any

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from kaden.frontends.desktop.loop import QtEventLoop
from tests.conftest import eventually


def test_garbage_qt_objects_are_freed_on_the_qt_thread() -> None:
    """Qt objects must be destroyed on their own thread. Python's cyclic garbage collector
    runs in whichever thread allocates, such as a worker importing a module, and freeing a
    QObject there leaves its timers registered: the app crashes when one fires."""
    app = QApplication.instance() or QApplication([])
    freed_in: list[str] = []

    async def main() -> None:
        obj = QObject()
        obj.cycle = obj  # type: ignore[attr-defined]
        weakref.finalize(obj, lambda: freed_in.append(threading.current_thread().name))
        obj.startTimer(60_000)
        holder = [obj]
        del obj

        def work() -> list[list[Any]]:
            holder.clear()  # the QObject is now garbage, in a cycle
            return [[] for _ in range(300_000)]  # enough to trigger every generation

        # Kept until collected: the loop collects when it next finds the count over its
        # threshold, which it would not if the allocations were freed first.
        junk = await asyncio.to_thread(work)
        await eventually(lambda: freed_in)
        del junk

    gc.collect()
    asyncio.run(main(), loop_factory=lambda: QtEventLoop(app))
    assert freed_in == [threading.main_thread().name]
    assert gc.isenabled()  # restored when the loop closes


def test_a_task_woken_as_a_run_ends_resumes_in_the_next_run() -> None:
    """Callbacks due when run_until_complete returns wait for the next run: run outside a
    running loop, a task's wakeup fails and the task never resumes."""
    app = QApplication.instance() or QApplication([])
    loop = QtEventLoop(app)

    async def background() -> str:
        await asyncio.sleep(0)
        return "done"

    async def first() -> asyncio.Task[str]:
        return asyncio.create_task(background())

    try:
        task = loop.run_until_complete(first())
        loop.run_until_complete(asyncio.wait([task], timeout=2))  # wait_for would hang too
        assert task.done() and task.result() == "done"
    finally:
        loop.close()


def test_streams_work(socket_dir: Any) -> None:
    """Python 3.15's transports pass `context` to the loop's _add_reader and _add_writer,
    which qasync's do not take: every socket read failed."""
    app = QApplication.instance() or QApplication([])

    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(await reader.readline())
        await writer.drain()
        writer.close()

    async def main() -> bytes:
        async with asyncio.timeout(2):
            server = await asyncio.start_unix_server(echo, path=socket_dir / "s.sock")
            async with server:
                reader, writer = await asyncio.open_unix_connection(socket_dir / "s.sock")
                writer.write(b"hello\n")
                reply = await reader.readline()
                writer.close()
                return reply

    assert asyncio.run(main(), loop_factory=lambda: QtEventLoop(app)) == b"hello\n"


def test_a_closed_loop_leaves_no_timer_running() -> None:
    """A timer of qasync's still due when the loop closed (asyncio.timeout's, cancelled)
    fired later on the loop's timer object; once that object was collected off the Qt
    thread, the firing crashed the process."""
    import time

    app = QApplication.instance() or QApplication([])
    loop = QtEventLoop(app)
    fired: list[int] = []

    async def main() -> None:
        loop.call_later(0.2, lambda: None).cancel()

    loop.run_until_complete(main())
    loop.close()
    timer = loop._timer  # qasync's
    timer.timerEvent = lambda event: fired.append(event.timerId())  # type: ignore[method-assign]
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert fired == []


def test_a_closed_loop_takes_no_callbacks() -> None:
    """As asyncio's: one taken would start a timer on the closed loop's timer object."""
    import pytest

    app = QApplication.instance() or QApplication([])
    loop = QtEventLoop(app)
    loop.close()
    with pytest.raises(RuntimeError, match="closed"):
        loop.call_soon(lambda: None)
    with pytest.raises(RuntimeError, match="closed"):
        loop.call_later(1, lambda: None)
