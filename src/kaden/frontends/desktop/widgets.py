"""Small widgets and helpers the desktop app's parts share: labels, switches, the
spinner, collapsible detail, and the sidebar list's data roles.
"""

from __future__ import annotations

import os
from array import array
from functools import cache
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRectF,
    QSequentialAnimationGroup,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOption,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from kaden.frontends.desktop import theme

DOCS_URL = "https://github.com/K5031/Kaden/blob/main/docs/desktop-app.md"


COLUMN_WIDTH = 780  # px: the conversation and the message box, centred
RESCALE_MS = 150  # after a resize stops, the backdrop's picture is scaled smoothly
# Over a picture behind Continuous's view, the theme's background also lies at SHADE (0 to
# 1) behind the column, SHADE_MARGIN px wider on each side and fading over SHADE_FEATHER
# px, and along the top SHADE_TOP px, under the header.
SHADE = 0.45
SHADE_MARGIN = 40
SHADE_FEATHER = 160
SHADE_TOP = 90


# Item data the sidebar and memory rows are drawn from.
TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
PREVIEW_ROLE = Qt.ItemDataRole.UserRole + 2
DATE_ROLE = Qt.ItemDataRole.UserRole + 3
FLAGS_ROLE = Qt.ItemDataRole.UserRole + 4  # {"archived"}, {"folded"}, {"working"}
KIND_ROLE = Qt.ItemDataRole.UserRole + 5  # sidebar rows: "group", "conversation", "session"


def restyled(widget: QWidget, event: QEvent) -> bool:
    """Whether `event` is the app's palette changing from the one `widget` was painted
    with (its `_painted`, None before it is): what was drawn in its colours is drawn
    again."""
    painted = getattr(widget, "_painted", None)
    return (event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange)
            and painted is not None and painted is not theme.current())


def text_label(text: str = "", *, wrap: bool = True, selectable: bool = True,
           tone: str | None = None, role: str | None = None) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setProperty("tone", tone)
    label.setProperty("role", role)
    return label


def error_label() -> QLabel:
    """A form's line for what went wrong: hidden until `say` fills it."""
    label = text_label(tone="error")
    label.hide()
    return label


def say(label: QLabel, text: str) -> None:
    label.setText(text)
    label.show()


def discard(widget: QWidget) -> None:
    """Hidden at once: deleteLater runs only when the event loop next turns, and until then
    a widget taken out of its layout would still be drawn where it was."""
    widget.hide()
    widget.deleteLater()


def primary(button: QPushButton) -> QPushButton:
    button.setProperty("primary", True)
    return button


class ElidedLabel(QLabel):
    """One line that ends in "…" instead of widening its window."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight,
                                             self.contentsRect().width())
        painter.drawText(self.contentsRect(), Qt.AlignmentFlag.AlignVCenter, text)


class Backdrop(QWidget):
    """The window's main area. In Continuous's view (`life` on) it is the theme's picture
    for it (theme.life_background), covering it and dimmed by the theme's background;
    without one, and in the chats, what the style sheet paints (the glow, or flat)."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # the style sheet's
        self.life = False
        # The backdrop painted for the area, by its picture, size and pixel ratio: fast
        # while a resize goes on, smooth once it has stopped.
        self._scaled: tuple[tuple[Any, ...], QPixmap] | None = None
        self._smooth = QTimer(self, singleShot=True, interval=RESCALE_MS)
        self._smooth.timeout.connect(self._rescale)

    def set_life(self, on: bool) -> None:
        """In Continuous's view or not; the style sheet's rules under it are read again,
        as a property change restyles only the widget it is set on."""
        self.life = on
        self.setProperty("life", on)
        for widget in (self, *self.findChildren(QWidget)):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self.update()

    def paintEvent(self, event: Any) -> None:
        picture = theme.life_background() if self.life else None
        painter = QPainter(self)
        if picture is None:
            option = QStyleOption()
            option.initFrom(self)
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter,
                                       self)
            return
        key = self._key(picture)
        if self._scaled is None or self._scaled[0] != key:  # a new size: fast, smooth later
            self._scaled = (key, self._compose(picture, smooth=False))
            self._smooth.start()
        painter.drawPixmap(0, 0, self._scaled[1])

    def _key(self, picture: theme.LifeBackground) -> tuple[Any, ...]:
        return (picture.image.cacheKey(), picture.dim, theme.current().bg, self.size(),
                self.devicePixelRatioF())

    def _compose(self, picture: theme.LifeBackground, *, smooth: bool) -> QPixmap:
        """The picture covering the area in the screen's own pixels, the theme's background
        over it. Smooth, it is painted at 16 bits a channel and dithered down to 8: a fade
        over a dark picture spans few 8-bit steps, and undithered each shows as a stripe."""
        ratio = self.devicePixelRatioF()
        canvas = QImage(self.size() * ratio, QImage.Format.Format_RGBX64 if smooth
                        else QImage.Format.Format_RGB32)
        canvas.setDevicePixelRatio(ratio)
        canvas.fill(QColor(theme.current().bg))
        scaled = picture.image.scaled(
            canvas.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation if smooth
            else Qt.TransformationMode.FastTransformation)
        scaled.setDevicePixelRatio(ratio)
        size = scaled.deviceIndependentSize()
        painter = QPainter(canvas)
        painter.drawImage(QPointF((self.width() - size.width()) / 2,
                                  (self.height() - size.height()) / 2), scaled)
        cover = QColor(theme.current().bg)
        cover.setAlphaF(picture.dim)
        painter.fillRect(self.rect(), cover)
        # More of it behind the text, so a bright part of the picture never fights it: a
        # band under the conversation's column and a shade along the top, under the header,
        # each fading out.
        shade, clear = QColor(cover), QColor(cover)
        shade.setAlphaF(SHADE)
        clear.setAlphaF(0.0)
        half, width = COLUMN_WIDTH / 2 + SHADE_MARGIN, self.width()
        left, right = width / 2 - half - SHADE_FEATHER, width / 2 + half + SHADE_FEATHER
        band = QLinearGradient(left, 0, right, 0)
        edge = SHADE_FEATHER / (right - left)
        for at, colour in ((0.0, clear), (edge, shade), (1 - edge, shade), (1.0, clear)):
            band.setColorAt(at, colour)
        painter.fillRect(QRectF(left, 0, right - left, self.height()), band)
        top = QLinearGradient(0, 0, 0, SHADE_TOP)
        top.setColorAt(0.0, shade)
        top.setColorAt(1.0, clear)
        painter.fillRect(QRectF(0, 0, width, SHADE_TOP), top)
        if smooth:
            grain = QBrush(_noise())  # a texel to each of the screen's own pixels
            grain.setTransform(QTransform.fromScale(1 / ratio, 1 / ratio))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            painter.fillRect(self.rect(), grain)
        painter.end()
        return QPixmap.fromImage(canvas.convertToFormat(QImage.Format.Format_RGB32))

    def _rescale(self) -> None:
        picture = theme.life_background() if self.life else None
        if picture is None or self._scaled is None or self._scaled[0] != self._key(picture):
            return  # gone, or resized again: its own timer follows
        self._scaled = (self._scaled[0], self._compose(picture, smooth=True))
        self.update()


NOISE_SIZE = 64  # px, the dither's tile


@cache
def _noise() -> QImage:
    """A tile of up to one 8-bit step of random noise per channel, at 16 bits: added before
    rounding down to 8 bits, it turns a fade's steps into grain too fine to see (and lifts
    it half a step, too little to see)."""
    n = NOISE_SIZE * NOISE_SIZE
    data = array("H", [0xFFFF]) * (n * 4)  # RGBX64: four 16-bit channels a pixel
    for channel in range(3):
        data[channel::4] = array("H", list(os.urandom(n)))  # 0 to 255 of a step's 257
    return QImage(data.tobytes(), NOISE_SIZE, NOISE_SIZE, NOISE_SIZE * 8,
                  QImage.Format.Format_RGBX64).copy()


class Switch(QCheckBox):
    """A check box drawn as a sliding switch; a dot on it while `unseen` (something new
    behind it, as a messaging app's)."""

    TRACK = QSize(30, 18)
    GAP = 8
    DOT = 7.0
    unseen = False

    def set_unseen(self, unseen: bool) -> None:
        if unseen != self.unseen:
            self.unseen = unseen
            self.update()

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        return QSize(self.TRACK.width() + self.GAP + metrics.horizontalAdvance(self.text()) + 2,
                     max(self.TRACK.height(), metrics.height()) + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event: Any) -> None:
        colors = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.TRACK.width(), self.TRACK.height()
        track = QRectF(0.5, (self.height() - height) / 2, width, height)
        fill = QColor(colors.accent if self.isChecked() else colors.track)
        if not self.isEnabled():
            fill.setAlphaF(0.45)
        painter.setPen(QPen(QColor(colors.accent), 2) if self.hasFocus()
                       and self.focusPolicy() != Qt.FocusPolicy.NoFocus
                       and self.testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange)
                       else Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(track, height / 2, height / 2)
        knob = height - 4
        x = track.x() + (width - knob - 2 if self.isChecked() else 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(x, track.y() + 2, knob, knob))
        if self.unseen:  # at the track's top right corner, ringed in the background
            painter.setPen(QPen(QColor(colors.bg), 1.5))
            painter.setBrush(QColor(colors.accent))
            painter.drawEllipse(QRectF(track.right() - self.DOT + 1, track.top() - 2,
                                       self.DOT, self.DOT))
        painter.setPen(QColor(colors.text if self.isEnabled() else colors.muted))
        painter.drawText(QRectF(width + self.GAP, 0, self.width() - width - self.GAP,
                                self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())


def place(layout: QVBoxLayout, index: int, widget: QWidget) -> None:
    """Put `widget` at `index` of `layout`, taking it out of wherever it was. A new parent
    hides it: the caller says whether it shows."""
    if layout.indexOf(widget) != index:
        detach(widget)
        layout.insertWidget(index, widget)


def detach(widget: QWidget) -> None:
    """Take `widget` out of its layout, which may be nested in its parent's."""
    parent = widget.parentWidget()
    layouts = [parent.layout()] if parent is not None and parent.layout() is not None else []
    while layouts:
        layout = layouts.pop()
        if layout.indexOf(widget) >= 0:
            layout.removeWidget(widget)
            return
        layouts.extend(child for i in range(layout.count())
                       if (child := layout.itemAt(i).layout()) is not None)


class Detail(QWidget):
    """Text that may run long, folded to its start with Show all: a call's arguments on a
    card (a sub-session's brief, a long command), or a long notice (a life turned on)."""

    def __init__(self, text: str, *, lines: int = 3, chars: int = 240) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        short = "\n".join(text.splitlines()[:lines])
        if len(short) > chars:
            short = short[:chars].rstrip()
        self.full, self.short = text, (short + "…" if short != text else text)
        self.label = text_label(self.short, tone="muted")
        layout.addWidget(self.label)
        self.toggle = QToolButton(text="Show all")
        self.toggle.setVisible(self.short != text)
        self.toggle.clicked.connect(self._toggled)
        layout.addWidget(self.toggle, alignment=Qt.AlignmentFlag.AlignLeft)

    def _toggled(self) -> None:
        expanded = self.label.text() == self.full
        self.label.setText(self.short if expanded else self.full)
        self.toggle.setText("Show all" if expanded else "Show less")

    def refresh(self) -> None:
        pass  # its text does not change


class Waking(QWidget):
    """Room held while Ambient's process starts. Its text lies over the whole of `view`, at
    its centre (this room is where the conversation will be, off-centre). The text comes
    only after DELAY_MS, so a quick start shows none: it fades in, then breathes, slowly
    fading out and in again."""

    DELAY_MS = 300
    FADE_IN_MS = 600
    BREATH_MS = 2400  # once out and back in
    LOW = 0.35  # of its full opacity, at the end of a breath out

    def __init__(self, text: str, view: QWidget) -> None:
        super().__init__()
        self.view = view
        self.line = QLabel(text, view)
        self.line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.line.setProperty("tone", "muted")
        self.line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._shown = QGraphicsOpacityEffect(self.line, opacity=0.0)
        self.line.setGraphicsEffect(self._shown)
        self.line.hide()
        view.installEventFilter(self)
        self._delay = QTimer(self, singleShot=True, interval=self.DELAY_MS)
        # Fading in, then breathing out and in for good, each easing at both ends.
        self._fade = QSequentialAnimationGroup(self)
        breath = QSequentialAnimationGroup(loopCount=-1)
        for group, start, end, ms in ((self._fade, 0.0, 1.0, self.FADE_IN_MS),
                                      (breath, 1.0, self.LOW, self.BREATH_MS // 2),
                                      (breath, self.LOW, 1.0, self.BREATH_MS // 2)):
            animation = QVariantAnimation(startValue=start, endValue=end, duration=ms,
                                          easingCurve=QEasingCurve.Type.InOutSine)
            animation.valueChanged.connect(self._shown.setOpacity)
            group.addAnimation(animation)
        self._fade.addAnimation(breath)
        self._delay.timeout.connect(self._fade.start)

    @property
    def opacity(self) -> float:
        return self._shown.opacity() if self.line.isVisible() else 0.0

    def eventFilter(self, watched: Any, event: QEvent) -> bool:
        if watched is self.view and event.type() == QEvent.Type.Resize:
            self.line.setGeometry(self.view.rect())
        return False

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._shown.setOpacity(0.0)
        self.line.setGeometry(self.view.rect())
        self.line.show()
        self.line.raise_()
        self._delay.start()

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._delay.stop()
        self._fade.stop()
        self.line.hide()


class Spinner(QWidget):
    """A turning arc: the step under way."""

    SIZE, STEP_MS, STEP_DEGREES, ARC_DEGREES = 16, 60, 30, 100

    def __init__(self) -> None:
        super().__init__()
        self._angle = 0
        self.setFixedSize(self.SIZE, self.SIZE)
        self._timer = QTimer(self, interval=self.STEP_MS)
        self._timer.timeout.connect(self._turn)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _turn(self) -> None:
        self._angle = (self._angle + self.STEP_DEGREES) % 360
        self.update()

    def paintEvent(self, event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.current().muted), 1.6, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        inset = self.SIZE * 0.1
        painter.drawArc(QRectF(inset, inset, self.SIZE - 2 * inset, self.SIZE - 2 * inset),
                        (90 - self._angle) * 16, self.ARC_DEGREES * 16)


def local_files(source: QMimeData) -> list[str]:
    """The files among what was dropped or pasted."""
    return [url.toLocalFile() for url in source.urls()
            if url.isLocalFile() and Path(url.toLocalFile()).is_file()] \
        if source.hasUrls() else []


def fitted(picture: QPixmap, size: int) -> QPixmap:
    """The picture no wider or taller than `size`, never enlarged."""
    if picture.width() <= size and picture.height() <= size:
        return picture
    return picture.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
