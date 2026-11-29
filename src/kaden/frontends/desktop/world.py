"""Continuous's world: a panel beside its view of what it made (its folder) and what it
keeps in mind (its memory notes). See .agents/notes/implemented/2026-11-29-its-world.md."""

from __future__ import annotations

import asyncio
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QListWidget, QListWidgetItem, QVBoxLayout

from kaden.api import RuntimeAPI
from kaden.frontends.desktop.viewmodel import relative_age
from kaden.frontends.desktop.widgets import text_label

MADE_MAX = 30  # files listed, the most recently changed
WORLD_WIDTH = 300  # px
_TEXT = {".md", ".markdown", ".txt"}  # files whose first heading is their title
_HEADING = re.compile(r"^#{1,6}[ \t]+(\S.*?)[ \t]*#*[ \t]*$", re.MULTILINE)
_HEAD_BYTES = 64 * 1024


@dataclass(frozen=True)
class Made:
    path: Path
    title: str  # its first heading, else its path in the folder
    changed: float


def read_made(folder: Path) -> list[Made]:
    """Blocking: the files in `folder` and the folders in it, newest first, at most
    MADE_MAX; hidden ones and those in hidden folders left out."""
    found: list[tuple[float, Path]] = []
    if not folder.is_dir():
        return []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if name.startswith("."):
                continue
            path = Path(root) / name
            try:
                info = path.stat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):  # not a pipe or a device, which a read would wait on
                found.append((info.st_mtime, path))
    found.sort(reverse=True)
    return [Made(path, _title(path, folder), changed) for changed, path in found[:MADE_MAX]]


def _title(path: Path, folder: Path) -> str:
    if path.suffix.lower() in _TEXT:
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                if heading := _HEADING.search(file.read(_HEAD_BYTES)):
                    return heading.group(1)
        except OSError:
            pass
    return path.relative_to(folder).as_posix()


class WorldPanel(QFrame):
    """What the life made and keeps in mind, read when shown (refresh). `open_file` opens
    one of its files in the user's own app."""

    def __init__(self, open_file: Callable[[Path], None]) -> None:
        super().__init__(objectName="world")
        self._open_file = open_file
        self.setFixedWidth(WORLD_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        self.made = QListWidget(objectName="worldList")
        # A click (or a double click, as the desktop has it) or Return: once.
        self.made.itemActivated.connect(lambda item: self.open_made(self.made.row(item)))
        self.kept = QListWidget(objectName="worldList")
        for listing in (self.made, self.kept):
            listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            listing.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        for heading, listing in (("Made by it", self.made), ("Keeps in mind", self.kept)):
            layout.addWidget(text_label(heading, role="small", tone="muted"))
            layout.addWidget(listing, 1)
        self._made: list[Made] = []
        self._reading: asyncio.Task[None] | None = None

    def refresh(self, home: Path, runtime: RuntimeAPI) -> None:
        """Read its folder (in a thread) and its notes again; one reading at a time."""
        if self._reading is not None and not self._reading.done():
            self._reading.cancel()
        self._reading = asyncio.ensure_future(self._read(home, runtime))

    async def _read(self, home: Path, runtime: RuntimeAPI) -> None:
        made = await asyncio.to_thread(read_made, home)
        try:
            notes = [n for n in await runtime.notes() if not n.always_shown]
        except Exception:  # noqa: BLE001 - a Memory without notes, or a life restarting
            notes = []
        self._made = made
        self.made.clear()
        for each in made:
            item = QListWidgetItem(f"{each.title}  ·  {relative_age(each.changed)}")
            item.setToolTip(str(each.path))
            self.made.addItem(item)
        self.kept.clear()
        for note in sorted(notes, key=lambda n: n.updated_at, reverse=True):
            item = QListWidgetItem(note.title)
            item.setToolTip(note.description)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.kept.addItem(item)

    def made_titles(self) -> list[str]:
        return [m.title for m in self._made]

    def kept_titles(self) -> list[str]:
        return [self.kept.item(i).text() for i in range(self.kept.count())]

    def open_made(self, row: int) -> None:
        """Open one of its files in the user's own app."""
        if 0 <= row < len(self._made):
            self._open_file(self._made[row].path)
