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
from PySide6.QtGui import QImage, QImageReader, QKeyEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from kaden.api import RuntimeAPI
from kaden.frontends.desktop import theme
from kaden.frontends.desktop.viewmodel import relative_age
from kaden.frontends.desktop.widgets import ElidedLabel, text_label

MADE_MAX = 30  # files listed, the most recently changed
WORLD_WIDTH = 300  # px
THUMB = 36  # px: a row's picture or icon, square
_PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_PAGES = {".html", ".htm"}
_TEXT = {".md", ".markdown", ".txt"}  # files whose first heading is their title
_HEADING = re.compile(r"^#{1,6}[ \t]+(\S.*?)[ \t]*#*[ \t]*$", re.MULTILINE)
_HEAD_BYTES = 64 * 1024


@dataclass(frozen=True)
class Made:
    path: Path
    title: str  # its first heading, else its path in the folder
    changed: float
    kind: str  # its icon (api.TOOL_ICONS): "write" for its writing, "web" for a page…
    thumb: QImage | None = None  # a picture's own, small


def note_name(title: str) -> str:
    """A note's title as words when it is a file's name ("reach-out-to-k5.md": no spaces):
    without its suffix or dashes, its first letter capital. One with spaces is words
    already; one that would come out empty stays as it is."""
    if " " in title:
        return title
    words = re.sub(r"[-_]+", " ", re.sub(r"\.(md|markdown|txt)$", "", title)).strip()
    return words[:1].upper() + words[1:] if words else title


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
    return [_made(path, folder, changed) for changed, path in found[:MADE_MAX]]


def _made(path: Path, folder: Path, changed: float) -> Made:
    """Blocking: a file as the panel shows it; a picture with its thumbnail (QImage is
    safe off the GUI thread)."""
    suffix = path.suffix.lower()
    if suffix in _PICTURES:
        side, thumb = THUMB * 2, None  # sharp at twice the pixels
        reader = QImageReader(str(path))
        size = reader.size()  # from its header: decoded small, never whole
        if size.isValid() and not size.isEmpty():  # covering a square, from the middle
            reader.setScaledSize(size.scaled(side, side,
                                             Qt.AspectRatioMode.KeepAspectRatioByExpanding))
            if not (scaled := reader.read()).isNull():
                thumb = scaled.copy((scaled.width() - side) // 2,
                                    (scaled.height() - side) // 2, side, side)
        return Made(path, path.relative_to(folder).as_posix(), changed, "screen", thumb)
    kind = "write" if suffix in _TEXT else "web" if suffix in _PAGES else "read"
    return Made(path, _title(path, folder), changed, kind)


def _title(path: Path, folder: Path) -> str:
    if path.suffix.lower() in _TEXT:
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                if heading := _HEADING.search(file.read(_HEAD_BYTES)):
                    return heading.group(1)
        except OSError:
            pass
    return path.relative_to(folder).as_posix()


class WorldRow(QFrame):
    """One thing of its world: a picture or an icon, its name, and a quieter line under it.
    With `on_open`, a click or Return opens it."""

    def __init__(self, kind: str | None, title: str, detail: str, *,
                 thumb: QImage | None = None,
                 tip: str = "", on_open: Callable[[], None] | None = None) -> None:
        """`tip`: the whole of it, for when its lines are cut short (a file's path)."""
        super().__init__(objectName="worldRow")
        self.title = title
        self._on_open = on_open
        self._pressed = False
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(10)
        picture = QLabel(objectName="worldThumb")
        picture.setFixedSize(THUMB, THUMB)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if thumb is not None:
            pixmap = QPixmap.fromImage(thumb)
            pixmap.setDevicePixelRatio(2)
            picture.setPixmap(pixmap)
        elif kind is not None:
            picture.setPixmap(theme.icon(kind, theme.current().muted, 18).pixmap(18, 18))
        else:  # a module's row: its name and detail are all there is
            picture.hide()
        words = QVBoxLayout()
        words.setSpacing(1)
        name = ElidedLabel(title)
        under = ElidedLabel(detail)
        under.setProperty("tone", "muted")
        under.setProperty("role", "small")
        for line in (name, under):  # each its whole height: an elided label asks for less
            line.setMinimumHeight(line.fontMetrics().height() + 2)
            words.addWidget(line)
        row.addWidget(picture)
        row.addLayout(words, 1)
        self.setToolTip(tip or detail)
        if on_open is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._pressed = self._on_open is not None and event.button() == Qt.MouseButton.LeftButton
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Opens on a click that began and ended on it, not a drag that ends here."""
        pressed, self._pressed = self._pressed, False
        if (pressed and self._on_open is not None
                and self.rect().contains(event.position().toPoint())):
            self._on_open()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._on_open is not None and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter,
                                                         Qt.Key.Key_Space):
            self._on_open()
        else:
            super().keyPressEvent(event)


class WorldPanel(QFrame):
    """What the life made and keeps in mind, read when shown (refresh). `open_file` opens
    one of its files in the user's own app."""

    def __init__(self, open_file: Callable[[Path], None]) -> None:
        super().__init__(objectName="world")
        self._open_file = open_file
        self.setFixedWidth(WORLD_WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = self._scroll = QScrollArea(objectName="worldScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="worldContent")
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(12, 14, 12, 14)
        self._column.setSpacing(2)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._made: list[Made] = []
        self._rows: dict[str, list[WorldRow]] = {"made": [], "kept": []}
        # Each module panel's title and rows, by its id.
        self._modules: dict[str, tuple[str, list[WorldRow]]] = {}
        self._reading: asyncio.Task[None] | None = None

    def refresh(self, home: Path, runtime: RuntimeAPI) -> None:
        """Read its folder (in a thread) and its notes again; one reading at a time."""
        if self._reading is not None and not self._reading.done():
            self._reading.cancel()
        self._reading = asyncio.ensure_future(self._read(home, runtime))

    async def _read(self, home: Path, runtime: RuntimeAPI) -> None:
        made = await asyncio.to_thread(read_made, home)
        modules = tuple(runtime.snapshot().panels)  # what its modules keep (Tools.panels)
        try:
            notes = [n for n in await runtime.notes() if not n.always_shown]
        except Exception:  # noqa: BLE001 - a Memory without notes, or a life restarting
            notes = []
        self._made = made
        scroll = self._scroll.verticalScrollBar().value()  # kept across the rebuild
        focused = next((r.title for rows in self._rows.values() for r in rows if r.hasFocus()),
                       None)
        while (child := self._column.takeAt(0)) is not None:
            if (widget := child.widget()) is not None:
                widget.hide()  # gone now, not when the loop gets to deleting it
                widget.deleteLater()
        made_rows = [WorldRow(m.kind, m.title, relative_age(m.changed), thumb=m.thumb,
                              tip=str(m.path), on_open=lambda path=m.path: self._open_file(path))
                     for m in made]
        kept_rows = [WorldRow("memory", note_name(n.title), n.description or "")
                     for n in sorted(notes, key=lambda n: n.updated_at, reverse=True)]
        self._rows = {"made": made_rows, "kept": kept_rows}
        self._modules = {p.id: (p.title, [WorldRow(None, r.text, r.detail) for r in p.rows])
                         for p in modules}  # by id: two of one title stay two
        for heading, rows, empty in (
                ("Made by it", made_rows, "Nothing yet."),
                ("Keeps in mind", kept_rows, "Nothing yet."),
                *((p.title + (f"  ·  {p.note}" if p.note else ""), self._modules[p.id][1],
                   "Nothing yet.") for p in modules)):
            label = text_label(heading, role="small", tone="muted")
            label.setContentsMargins(8, 10, 0, 4)
            self._column.addWidget(label)
            for row in rows:
                self._column.addWidget(row)
            if not rows:
                none = text_label(empty, role="small", tone="muted")
                none.setContentsMargins(8, 0, 0, 0)
                self._column.addWidget(none)
        self._column.addStretch(1)
        self._scroll.widget().adjustSize()
        self._scroll.verticalScrollBar().setValue(scroll)
        # Where the keyboard was, if it is still there.
        if focused is not None and (row := next(
                (r for r in made_rows if r.title == focused), None)):
            row.setFocus()

    def made_titles(self) -> list[str]:
        return [m.title for m in self._made]

    def panel_rows(self) -> dict[str, list[str]]:
        """Each module panel's rows, by its title."""
        return {title: [row.title for row in rows] for title, rows in self._modules.values()}

    def kept_titles(self) -> list[str]:
        return [row.title for row in self._rows["kept"]]

    def open_made(self, row: int) -> None:
        """Open one of its files in the user's own app."""
        if 0 <= row < len(self._made):
            self._open_file(self._made[row].path)
