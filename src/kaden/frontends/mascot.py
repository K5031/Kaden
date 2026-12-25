"""The desktop mascot: a small character in a window of its own on the desktop, showing
what Kaden is doing, from a mascot pack the user chose (a folder of pictures). See
.agents/notes/implemented/2026-11-21-a-desktop-mascot.md."""

from __future__ import annotations

import math
import random
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBitmap,
    QColor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QPolygon,
    QRegion,
)
from PySide6.QtWidgets import QLabel, QLineEdit, QMenu, QWidget

from kaden.api import AgentState


@dataclass(frozen=True)
class _Colors:
    bg: str
    text: str
    line: str


def _colors() -> _Colors:
    """The bubble's colours, from the application's palette: the frontend's theme sets it."""
    palette, roles = QGuiApplication.palette(), QPalette.ColorRole
    return _Colors(palette.color(roles.Window).name(), palette.color(roles.WindowText).name(),
                   palette.color(roles.Mid).name())

STATES = ("idle", "thinking", "working", "asking", "talking", "resting")
BLINK, OPEN = "-blink", "talking-open"  # a state's eyes closed; talking's mouth open
DEFAULT_SIZE = 200  # logical pixels, the picture's height, unless the user chose another
MIN_SIZE, MAX_SIZE = 64, 2000
EXPRESS_S = 4.0  # how long an expression shows before the state again
BREATH_S = 3.6  # one breath
BREATH = 0.012  # how far the picture stretches up, at most
BLINK_S = (2.5, 6.0)  # between blinks, at random
BLINK_MS = 140
FLAP_MS = 150  # talking: the mouth open or closed this long
FRAME_MS = 33
DRAG_PX = 4  # a press that moves further is a drag, not a click
BUBBLE_WIDTH = 380  # logical pixels of text: lines long enough to read
BUBBLE_CHARS = 600  # longer words end in "…"; the rest is in Kaden's window
BUBBLE_GAP = 4  # between the picture and the bubble's tail
TAIL = 10  # how far the bubble's tail reaches toward the picture
REPLY_GAP = 6  # between its words and the field to answer them in
TITLE, ON_TOP = "Kaden mascot", " (on top)"  # its window's title, which KWin's script reads


@dataclass(frozen=True)
class Pack:
    """A mascot pack: its pictures by name (a file's name without `.png`)."""

    name: str
    pictures: dict[str, QImage] = field(repr=False)

    def picture(self, name: str) -> QImage:
        """A state's or an expression's picture; idle's when the pack has none."""
        return self.pictures.get(name) or self.pictures["idle"]

    def variant(self, state: str) -> QImage | None:
        """The picture the animation swaps in for a moment: talking's open mouth, any
        other state's closed eyes; None without one."""
        return self.pictures.get(OPEN if state == "talking" else state + BLINK)

    @property
    def expressions(self) -> tuple[str, ...]:
        """The pictures that are neither a state nor a variant: the life's to choose."""
        return tuple(sorted(name for name in self.pictures
                            if name not in STATES and name != OPEN
                            and not name.endswith(BLINK)))


@dataclass(frozen=True)
class MascotChoice:
    """What Settings shows of the mascot and how it changes it, at once: the packs found,
    the one chosen (None: off), its size; what chooses one, sizes it and imports a folder
    (giving the new pack's name); whether what is said shows beside it, and whether it
    keeps on top, and what turns each on or off."""

    packs: list[str]
    chosen: str | None
    size: int
    choose: Callable[[str | None], None]
    resize: Callable[[int], None]
    import_folder: Callable[[Path], Awaitable[str]]
    says: bool
    set_says: Callable[[bool], None]
    on_top: bool
    set_on_top: Callable[[bool], None]


def packs(folder: Path) -> list[str]:
    """The packs in `folder`: its folders with an `idle.png`. Blocks."""
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if (p / "idle.png").is_file())


def load_pack(folder: Path) -> Pack:
    """The pack in `folder`. Blocks (reads the pictures); QImage may be read off the main
    thread."""
    pictures = {path.stem: QImage(str(path)) for path in sorted(folder.glob("*.png"))}
    pictures = {name: image for name, image in pictures.items() if not image.isNull()}
    if "idle" not in pictures:
        raise ValueError(f"{folder} has no idle.png")
    return Pack(folder.name, pictures)


def import_pack(source: Path, folder: Path) -> str:
    """Copy the pictures of `source` into `folder` as a pack named after it, in place of
    one of that name; its name. ValueError when it has no `idle.png`, or is that pack
    already. Blocks."""
    if not (source / "idle.png").is_file():
        raise ValueError(f"A mascot needs an idle.png; {source.name} has none.")
    target = folder / source.name
    if target.resolve() == source.resolve():
        raise ValueError(f"{source.name} is a mascot already.")
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for path in source.glob("*.png"):
        shutil.copyfile(path, target / path.name)
    return source.name


def mascot_state(state: AgentState | None, *, life: bool, wake_at: float | None,
                 talking: bool, asking: bool) -> str:
    """What the mascot shows for the conversation it follows: voice playing first, then a
    card waiting (in it or the other), then what its agent does. A life idle with a wake
    ahead rests."""
    if talking:
        return "talking"
    if asking or state is AgentState.AWAITING_PERMISSION:
        return "asking"
    if state is AgentState.RUNNING_TOOLS:
        return "working"
    if state in (AgentState.THINKING, AgentState.FINISHING):
        return "thinking"
    if life and state is AgentState.IDLE and wake_at is not None:
        return "resting"
    return "idle"


def _style(widget: QWidget, sheet: str) -> None:
    """Give `widget` the style sheet, unless it has it: a new one is a change of palette
    to it, which restyles it again (in a loop, were the same one set each time)."""
    if widget.styleSheet() != sheet:
        widget.setStyleSheet(sheet)


class Bubble(QLabel):
    """What the mascot says, beside it; a click puts it away (`clicked`)."""

    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("mascotBubble")
        self.tail_at: int | None = None  # the height its tail meets it at
        self._restyle()
        self.setTextFormat(Qt.TextFormat.MarkdownText)
        self.setWordWrap(True)
        self.setFixedWidth(BUBBLE_WIDTH + 30)  # the text, and the padding and border
        self.hide()

    def _restyle(self) -> None:
        colors = _colors()
        _style(self, f"QLabel#mascotBubble {{ background: {colors.bg}; color: {colors.text}; "
                     f"border: 1px solid {colors.line}; border-radius: 12px; "
                     f"padding: 10px 14px; }}")

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:  # another theme, light or dark
            self._restyle()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.tail_at is not None:  # its border open where the tail joins: one outline
            painter = QPainter(self)
            painter.fillRect(0, self.tail_at - 7, 2, 15, QColor(_colors().bg))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        else:
            event.ignore()  # the mascot's: its menu


class Mascot(QWidget):
    """The mascot's window: frameless, see-through, over other windows where the system
    lets it. A drag moves it; a click opens the field to type in (talk); a right click
    offers to talk, open Kaden (`opened`) or hide it (`hidden`)."""

    opened = Signal()
    hidden = Signal()
    said = Signal(str)  # what the user typed beside it, to send

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle(TITLE + ON_TOP)  # what KWin's script follows (kwin.py)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.pack: Pack | None = None
        self.state = "idle"
        self.current = QImage()  # the picture shown, unscaled
        self._size = DEFAULT_SIZE
        self._clickable = QRegion()  # where its picture is, at its size
        self._scaled: dict[int, tuple[QPixmap, QRegion]] = {}  # by picture, at this size
        self._expression: str | None = None
        self._swapped = False  # the state's variant shows (eyes closed, mouth open)
        self._press: QPoint | None = None
        self._started = time.monotonic()
        self._express_timer = QTimer(self, singleShot=True)
        self._express_timer.timeout.connect(self._express_end)
        self._blink_timer = QTimer(self, singleShot=True)
        self._blink_timer.timeout.connect(self._blink)
        self._flap_timer = QTimer(self, interval=FLAP_MS)
        self._flap_timer.timeout.connect(self._flap)
        self._frame_timer = QTimer(self, interval=FRAME_MS)
        self._frame_timer.timeout.connect(self.update)
        # What it says: shown beside it until clicked or new words.
        self.bubble = Bubble(self)
        self.bubble.clicked.connect(self._bubble_clicked)
        self._words = ""  # unread, while the bubble shows them
        self._tail: QPolygon | None = None  # the bubble's, pointing at the picture
        # A field to answer in: under its words, or alone from the menu (talk).
        self.reply = QLineEdit(self)
        self.reply.setObjectName("mascotReply")
        self.reply.setPlaceholderText("Reply…")
        self.reply.setFixedWidth(self.bubble.width())
        self.reply.returnPressed.connect(self._send)
        self.reply.installEventFilter(self)  # Escape puts it away (eventFilter)
        self._style_reply()
        self.reply.hide()
        self._talking = False  # the field opened from the menu, with no words to answer
        self._menu = QMenu(self)
        self._talk = self._menu.addAction("Talk to Kaden", self.talk)
        self._menu.addAction("Open Kaden", self.opened.emit)
        self._menu.addAction("Hide mascot", self.hidden.emit)

    def set_on_top(self, on: bool) -> None:
        """Keep above other windows, or not: the title, which KWin's script follows on
        Wayland, and elsewhere the stay-on-top hint, which X11 and macOS go by. Not the
        hint on Wayland, where it does nothing and changing it opens the window anew,
        wherever the window manager puts it."""
        self.setWindowTitle(TITLE + ON_TOP if on else TITLE)
        if QGuiApplication.platformName() == "wayland":
            return
        shown = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if shown:  # a changed flag hides the window
            self.show()

    def set_pack(self, pack: Pack | None) -> None:
        self.pack = pack
        self._expression = None
        self._scaled.clear()
        self._show()

    def set_size(self, size: int) -> None:
        """The picture's height, in logical pixels (MIN_SIZE to MAX_SIZE)."""
        self._size = min(MAX_SIZE, max(MIN_SIZE, size))
        self._scaled.clear()
        self._show()

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        self._swapped = False
        if state == "talking":
            self._flap_timer.start()
        else:
            self._flap_timer.stop()
        self._show()

    def express(self, name: str, seconds: float = EXPRESS_S) -> None:
        """Show the expression `name` for `seconds`, then the state again; nothing when
        the pack has no such picture."""
        if self.pack is None or name not in self.pack.expressions:
            return
        self._expression = name
        self._express_timer.start(round(seconds * 1000))
        self._show()

    def say(self, words: str) -> None:
        """Show `words` beside it until clicked or new ones come; "" puts them away.
        Pictures and HTML are left out: the words are the agent's, from whatever it read,
        and a local picture would load."""
        words = re.sub(r"<[^>]*>", "", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", words)).strip()
        if len(words) > BUBBLE_CHARS:
            words = words[:BUBBLE_CHARS].rstrip() + "…"
        self._words = words
        if not words:
            self._talking = False
            self.reply.clear()
        self.bubble.setText(words)
        self.bubble.adjustSize()
        self._show()

    def _bubble_clicked(self) -> None:
        self._put_away()

    def _style_reply(self) -> None:
        colors = _colors()
        _style(self.reply, f"QLineEdit#mascotReply {{ background: {colors.bg}; "
                           f"color: {colors.text}; border: 1px solid {colors.line}; "
                           f"border-radius: 12px; padding: 6px 12px; }}")

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:  # another theme, light or dark
            self._style_reply()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (watched is self.reply and event.type() == QEvent.Type.KeyPress
                and isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape):
            self._put_away()
            return True
        if (watched is self.reply and event.type() == QEvent.Type.FocusOut
                and self._talking and not self._words and not self.reply.text()):
            self._put_away()  # opened from the menu and left empty
        return super().eventFilter(watched, event)

    def set_whom(self, name: str) -> None:
        """Whom the field talks to, as its menu says it."""
        self._talk.setText(f"Talk to {name}")

    def talk(self) -> None:
        """Open the field to type in, with no words to answer."""
        self._talking = True
        self._show()
        self.activateWindow()
        self.reply.setFocus()

    def _send(self) -> None:
        text = self.reply.text().strip()
        if not text:
            return
        self._put_away()
        self.said.emit(text)

    def _put_away(self) -> None:
        """Its words and the field with any draft, until it says more."""
        self._words = ""
        self._talking = False
        self.reply.clear()
        self._show()

    def not_sent(self, text: str, why: str) -> None:
        """What was sent from the field and did not go: back in the field, the reason
        beside it, where the user is looking."""
        self.say(why)
        self._talking = True
        self.reply.setText(text)
        self._show()

    def _express_end(self) -> None:
        self._expression = None
        self._show()

    def _blink(self) -> None:
        if self.pack is not None and self._expression is None and self.state != "talking" \
                and self.pack.variant(self.state) is not None:
            self._swapped = True
            self._show()
            QTimer.singleShot(BLINK_MS, self._blink_end)
        self._blink_timer.start(round(random.uniform(*BLINK_S) * 1000))

    def _blink_end(self) -> None:
        if self.state != "talking":
            self._swapped = False
            self._show()

    def _flap(self) -> None:
        if self.pack is not None and self.pack.variant("talking") is not None:
            self._swapped = not self._swapped
            self._show()

    def _show(self) -> None:
        """Draw the picture of now: an expression, else the state, or its variant."""
        pack = self.pack
        if pack is None:
            self.current = QImage()
            return
        if self._expression is not None:
            image = pack.picture(self._expression)
        else:
            image = (self._swapped and pack.variant(self.state)) or pack.picture(self.state)
        self.current = image
        pixmap, region = self._at_size(image)
        picture_h = self._headroom() + self._size
        speaking = bool(self._words)
        replying = speaking or self._talking
        self.bubble.setVisible(speaking)
        self.reply.setVisible(replying)
        if replying:
            # Beside the picture itself (not its canvas's empty space), at its head: its
            # words, with a tail pointing at it, and the field to answer in under them;
            # taller than the picture, they hang below. The picture keeps the window's
            # top, which stays where it is on screen.
            above = self.bubble.height() + REPLY_GAP if speaking else 0
            column = above + self.reply.sizeHint().height()
            beside = region.intersected(QRegion(0, 0, pixmap.width(), column))
            edge = (beside if not beside.isEmpty() else region).boundingRect().right() \
                + BUBBLE_GAP
            left = edge + TAIL
            self.setFixedSize(max(pixmap.width(), left + self.bubble.width()),
                              max(picture_h, column))
            self.reply.move(left, above)
            self.reply.resize(self.bubble.width(), self.reply.sizeHint().height())
            region = region.united(self.reply.geometry())
            self._tail = None
            if speaking:
                self.bubble.move(left, 0)
                middle = max(9, min(self.bubble.height() // 2, 28))
                # Its tip at her edge at its own height (her hair may reach further up).
                near = region.intersected(QRegion(0, middle - 4, pixmap.width(), 9))
                tip = near.boundingRect().right() + BUBBLE_GAP if not near.isEmpty() \
                    else edge
                self._tail = QPolygon([QPoint(tip, middle), QPoint(left + 1, middle - 8),
                                       QPoint(left + 1, middle + 8)])
                self.bubble.tail_at = middle
                region = region.united(self.bubble.geometry()).united(QRegion(self._tail))
        else:
            self._tail = None
            self.setFixedSize(pixmap.width(), picture_h)
        self._clickable = region
        self._set_clickable()
        self.update()

    def _set_clickable(self) -> None:
        """Clicks land on its picture only: the window's mask (the input region on
        Wayland). Not the widget's, which would also keep Qt from repainting outside it,
        so the last pose's pixels would stay there."""
        if (handle := self.windowHandle()) is not None:
            handle.setMask(self._clickable)

    def _headroom(self) -> int:
        """Room above the picture for its breath."""
        return math.ceil(self._size * BREATH)

    def _at_size(self, image: QImage) -> tuple[QPixmap, QRegion]:
        """`image` scaled to the mascot's size, once, and where its pixels are, the breath
        in included (its outline as far up as it rises)."""
        key = image.cacheKey()
        if key not in self._scaled:
            width = round(self._size * image.width() / max(1, image.height()))
            pixmap = QPixmap.fromImage(image).scaled(
                width, self._size, Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            top = self._headroom()
            if pixmap.mask().isNull():  # no transparency: all of it
                region = QRegion(0, 0, width, top + self._size)
            else:
                shape = QRegion(QBitmap.fromPixmap(pixmap.mask()))
                risen = QBitmap.fromPixmap(pixmap.mask().scaled(width, top + self._size))
                region = shape.translated(0, top).united(QRegion(risen))
            self._scaled[key] = (pixmap, region)
        return self._scaled[key]

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._set_clickable()
        self._frame_timer.start()
        self._blink_timer.start(round(random.uniform(*BLINK_S) * 1000))

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._frame_timer.stop()
        self._blink_timer.stop()
        self._flap_timer.stop()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.current.isNull():
            return
        pixmap, _ = self._at_size(self.current)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # Breathing: the picture stretches up a little from its feet, into the room above.
        phase = (time.monotonic() - self._started) / BREATH_S * 2 * math.pi
        stretch = 1 + BREATH * (1 + math.sin(phase)) / 2
        feet = self._headroom() + self._size
        painter.translate(QPointF(0, feet))
        painter.scale(1, stretch)
        painter.translate(QPointF(0, -feet))
        painter.drawPixmap(QRectF(0, self._headroom(), pixmap.width(), self._size),
                           pixmap, QRectF(pixmap.rect()))
        if self._tail is not None and self.bubble.isVisible():
            colors = _colors()
            painter.resetTransform()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(colors.line), 1))
            painter.setBrush(QColor(colors.bg))
            painter.drawPolygon(self._tail)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed(event.position().toPoint())
        elif event.button() == Qt.MouseButton.RightButton:
            self._menu.popup(event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """One click: its second press is not another (it would put the field away)."""

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._moved(event.position().toPoint())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._released()

    def _pressed(self, at: QPoint) -> None:
        self._press = at

    def _moved(self, at: QPoint) -> None:
        if self._press is not None and (at - self._press).manhattanLength() > DRAG_PX:
            self._press = None
            if (handle := self.windowHandle()) is not None:
                handle.startSystemMove()

    def _released(self) -> None:
        """A click (not a drag): the field to type in, as Talk to… opens it; again, an
        empty one goes. Kaden's window stays where it is (Open Kaden opens it)."""
        if self._press is None:
            return
        self._press = None
        if self.reply.isVisibleTo(self) and not self.reply.text() and not self._words:
            self._put_away()
        else:
            self.talk()
