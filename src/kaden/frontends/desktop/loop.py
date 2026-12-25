"""The event loop the desktop app runs on (its factory's event_loop): the window
frontends' (frontends/loop.py), with its theme, and Qt's web engine loaded first for the
board."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

from PySide6.QtWidgets import QApplication

from kaden.frontends import loop


def run_on_qt(main: Coroutine[Any, Any, Any]) -> Any:
    from kaden.frontends.desktop import board, theme

    def set_up(app: QApplication) -> None:
        theme.apply(app)
        theme.follow_system(app)
    # Qt's web engine loads before the application.
    if not loop.prepare("desktop", set_up, before=board.load_engine):
        main.close()
        return None
    return loop.run(main)
