"""The box: one line of input. What the agent says shows under it and fades; what waits on
the user (a permission, a question) shows under it until answered. Ctrl+H unfolds the
conversation under it."""

from __future__ import annotations

import html
import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCloseEvent, QHideEvent, QKeyEvent, QMouseEvent, QPalette
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from kaden.api import (
    Decision,
    MessageCommitted,
    Prompt,
    PromptKind,
    Role,
    RuntimeEvent,
    Text,
)
from kaden.frontends.common import life_status, prompt_summary, proposal_parts
from kaden.frontends.viewmodel import (
    AssistantItem,
    Change,
    Controller,
    Inserted,
    NoticeItem,
    PromptsChanged,
    Removed,
    Reset,
    StatusChanged,
    ToolItem,
    Updated,
    UserItem,
)

WIDTH = 560  # logical pixels
FADE_MS = 700  # how long a reply takes to fade out, once read
HISTORY_HEIGHT = 420  # at most, in logical pixels; it scrolls past that


def reading_time(text: str) -> float:
    """Seconds a reply stays before it fades: four, and one per fifteen words."""
    return 4 + len(text.split()) / 15


class Box(QWidget):
    """A frameless window. Enter sends what was typed to `controller`'s conversation
    (given later with `attach`, while the agent's process starts); Escape hides it;
    `toggle` (the hotkey) shows or hides it. `settings_wanted` is emitted by Ctrl+, in
    the box. Ctrl+H unfolds the conversation's messages under it, and folds them back;
    hiding the box folds them. With no controller (its process not running), Enter emits
    `start_wanted`
    with the text instead."""

    settings_wanted = Signal()
    start_wanted = Signal(str)

    def __init__(self, controller: Controller | None = None, name: str = "Kaden") -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("airBox")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # its hairline border
        # Shown by a prompt without taking the keyboard from a game; toggle activates it.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Kaden")
        self.setFixedWidth(WIDTH)
        self.controller: Controller | None = None
        self.hide_on_close = False  # closing hides it instead (the app goes on in the tray)
        self._prompt_id: str | None = None
        self._answers: dict[str, Any] = {}  # a question's answers so far

        self.input = QLineEdit()
        self.input.setObjectName("airInput")
        self.input.returnPressed.connect(self._send)
        self.status = QLabel()
        self.status.setObjectName("airStatus")
        self.reply = QLabel()
        self.reply.setObjectName("airReply")
        self.reply.setWordWrap(True)
        self.reply.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reply.installEventFilter(self)
        self._opacity = QGraphicsOpacityEffect(self.reply)
        self._opacity.setOpacity(1.0)
        self.reply.setGraphicsEffect(self._opacity)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._fade)
        self._fading = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fading.setDuration(FADE_MS)
        self._fading.setEasingCurve(QEasingCurve.Type.InQuad)
        self._fading.setStartValue(1.0)
        self._fading.setEndValue(0.0)
        self._fading.finished.connect(self._faded)

        self.history = QTextBrowser()
        self.history.setObjectName("airHistory")
        self.history.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing stays in the box

        self.prompt = QWidget()
        self.prompt_text = QLabel()
        self.prompt_text.setObjectName("airPrompt")
        self.prompt_text.setWordWrap(True)
        self._choices = QHBoxLayout()
        self._choices.setContentsMargins(0, 0, 0, 0)
        self._choices.setSpacing(16)
        prompt = QVBoxLayout(self.prompt)
        prompt.setContentsMargins(0, 0, 0, 0)
        prompt.setSpacing(8)
        prompt.addWidget(self.prompt_text)
        prompt.addLayout(self._choices)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(10)
        for widget in (self.input, self.status, self.history, self.reply, self.prompt):
            layout.addWidget(widget)
        for widget in (self.status, self.history, self.reply, self.prompt):
            widget.hide()

        self.set_name(name)
        if controller is not None:
            self.attach(controller)
        else:
            self.set_status("Starting…")

    def attach(self, controller: Controller) -> None:
        """Talk with `controller`'s conversation from now on."""
        self.detach()
        self.controller = controller
        controller.model.on_change = self._changed
        controller.listeners.append(self._event)
        self._show_status()
        self._show_prompt()

    def detach(self, status: str = "") -> None:
        """Talk with no conversation (its process ended); `status` says so."""
        old, self.controller = self.controller, None
        if old is not None:
            old.model.on_change = lambda change: None
            if self._event in old.listeners:
                old.listeners.remove(self._event)
        self._prompt_id, self._answers = None, {}
        self._clear_choices()
        self.prompt.hide()
        self._fold()
        self.set_status(status)

    def set_status(self, text: str) -> None:
        """A line under the input: what the agent is doing, or why nothing goes."""
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.adjustSize()

    def set_name(self, name: str) -> None:
        self.input.setPlaceholderText(f"Talk to {name}")

    # ── showing and hiding ────────────────────────────────────────────────

    def toggle(self) -> None:
        """The hotkey: brought forward, or hidden when it is in front already."""
        if self.isVisible() and self.isActiveWindow():
            self.hide()
            return
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def hideEvent(self, event: QHideEvent) -> None:
        if not event.spontaneous():  # hidden by us, not minimized
            self._fold()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.hide_on_close:
            event.ignore()
            self.hide()
        else:
            super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if event.key() == Qt.Key.Key_Escape:
            if self.history.isVisible():
                self._fold()
            else:
                self.hide()
        elif event.key() == Qt.Key.Key_Comma and ctrl:
            self.settings_wanted.emit()
        elif event.key() == Qt.Key.Key_H and ctrl:
            if self.history.isVisible():
                self._fold()
            else:
                self._unfold()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Dragged by its empty parts (Wayland moves it for us)."""
        handle = self.windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemMove()

    # ── history ───────────────────────────────────────────────────────────

    def _unfold(self) -> None:
        if self.controller is None:
            return
        self._put_away()  # its reply is the last line of the history
        self.history.show()
        self._show_history()

    def _fold(self) -> None:
        self.history.hide()
        self.history.clear()  # nothing kept or redrawn while folded
        self.adjustSize()

    def _show_history(self) -> None:
        """The messages, the user's in grey, each as written; it follows the newest unless
        scrolled up."""
        assert self.controller is not None
        muted = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        lines = []
        for item in self.controller.model.items:
            if isinstance(item, UserItem) and item.text:
                lines.append(f'<p style="color:{muted}">{_html(item.text)}</p>')
            elif isinstance(item, AssistantItem) and item.final and item.text:
                lines.append(f"<p>{_html(item.text)}</p>")
        bar = self.history.verticalScrollBar()
        reading = self.history.document().isEmpty() or bar.value() >= bar.maximum()
        kept = bar.value()
        self.history.setHtml("".join(lines))
        document = self.history.document()
        document.setTextWidth(self.history.viewport().width() or WIDTH - 40)
        margins = self.history.height() - self.history.viewport().height()  # padding, line
        self.history.setFixedHeight(min(math.ceil(document.size().height()) + margins,
                                        HISTORY_HEIGHT))
        bar.setValue(bar.maximum() if reading else kept)  # scrolled up: left where it was
        self.adjustSize()

    # ── sending ───────────────────────────────────────────────────────────

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._put_away()
        if self.controller is None:
            self.start_wanted.emit(text)
            return

        def refused() -> None:
            if not self.input.text():
                self.input.setText(text)
        self.controller.send(text, refused=refused)

    # ── replies ───────────────────────────────────────────────────────────

    def _event(self, event: RuntimeEvent) -> None:
        if (isinstance(event, MessageCommitted) and event.message.role is Role.ASSISTANT
                and not event.message.hidden
                and (words := "".join(b.text for b in event.message.blocks
                                      if isinstance(b, Text)).strip())
                and not self.history.isVisible()):  # there, it joins the history
            self.show_reply(words)

    def show_reply(self, text: str) -> None:
        """`text` under the box, the latest only, until read; then it fades."""
        self._fading.stop()
        self._opacity.setOpacity(1.0)
        self.reply.setText(text)
        self.reply.show()
        self._hold.start(int(reading_time(text) * 1000))
        self.adjustSize()

    def opacity(self) -> float:
        return self._opacity.opacity()

    def idle_work(self) -> bool:
        """Whether a timer or an animation runs: none should, while nothing shows."""
        return (self._hold.isActive()
                or self._fading.state() is QAbstractAnimation.State.Running)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.reply:
            if event.type() == QEvent.Type.Enter:  # being read: held
                self._hold.stop()
                self._fading.stop()
                self._opacity.setOpacity(1.0)
            elif event.type() == QEvent.Type.Leave and self.reply.isVisible():
                self._hold.start(int(reading_time(self.reply.text()) * 1000 / 2))
        return super().eventFilter(watched, event)

    def _fade(self) -> None:
        self._fading.start()

    def _faded(self) -> None:
        self._put_away()

    def _put_away(self) -> None:
        self._hold.stop()
        self._fading.stop()
        self.reply.hide()
        self._opacity.setOpacity(1.0)
        self.adjustSize()

    # ── status and prompts ────────────────────────────────────────────────

    def _changed(self, change: Change) -> None:
        if self.history.isVisible() and _in_history(change):
            self._show_history()
        if isinstance(change, PromptsChanged):
            self._show_prompt()
        elif isinstance(change, StatusChanged):
            self._show_status()
        elif isinstance(change, Inserted):
            if isinstance(change.item, NoticeItem) and change.item.severity == "error":
                self.show_reply(change.item.text)
            elif isinstance(change.item, ToolItem):
                self._show_status()
        else:  # a reset: the conversation was read again
            self._show_status()
            self._show_prompt()

    def _show_status(self) -> None:
        assert self.controller is not None
        model = self.controller.model
        text = None
        if model.busy and not model.prompts:
            running = [i for i in model.items if isinstance(i, ToolItem) and i.running]
            text = running[-1].sentence if running else life_status(model.state)
        self.set_status(text or "")

    def _show_prompt(self) -> None:
        assert self.controller is not None
        prompts = self.controller.model.prompts
        prompt = next(iter(prompts.values()), None)
        if prompt is not None and prompt.id == self._prompt_id:
            return
        if prompt is None or prompt.id != self._prompt_id:
            self._answers = {}
        self._prompt_id = prompt.id if prompt is not None else None
        self._clear_choices()
        if prompt is None:
            self.prompt.hide()
        else:
            self._lay_out(prompt)
            self.prompt.show()
            self.show()  # it waits on the user: in sight, without taking the keyboard
        self._show_status()

    def _clear_choices(self) -> None:
        while (item := self._choices.takeAt(0)) is not None:
            if (widget := item.widget()) is not None:
                widget.hide()
                widget.deleteLater()

    def _choice(self, text: str, answer: Callable[[], None]) -> None:
        button = QPushButton(text)
        button.setObjectName("airChoice")
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: answer())  # not given `checked`
        self._choices.addWidget(button)

    def _lay_out(self, prompt: Prompt) -> None:
        assert self.controller is not None
        respond = self.controller.respond
        if prompt.kind == PromptKind.PERMISSION:
            self.prompt_text.setText(prompt_summary(prompt))
            for text, decision in (("Allow", Decision.ALLOW_ONCE),
                                   ("Always", Decision.ALLOW_ALWAYS),
                                   ("Deny", Decision.DENY)):
                self._choice(text, lambda d=decision: respond(prompt.id, d))
        elif prompt.kind == PromptKind.QUESTION:
            self._ask(prompt)
            return
        elif prompt.kind == PromptKind.PLAN:
            self.prompt_text.setText(str(prompt.details.get("plan") or prompt.text))
            self._choice("Go ahead", lambda: respond(prompt.id, {"approve": True}))
            self._choice("Not yet", lambda: respond(prompt.id, {"approve": False}))
        elif prompt.kind == PromptKind.PROPOSAL:
            headline, detail = proposal_parts(prompt)
            self.prompt_text.setText(headline + (f"\n{detail}" if detail else ""))
            self._choice("Do it", lambda: respond(prompt.id, True))
            self._choice("Dismiss", lambda: respond(prompt.id, False))
        else:  # answered in words, in the box
            self.prompt_text.setText(prompt.text)
        self._choices.addStretch()
        self.adjustSize()

    def _ask(self, prompt: Prompt) -> None:
        """The questions one at a time; the answers go together after the last."""
        questions = [q for q in prompt.details.get("questions", ())
                     if q.get("question") not in self._answers]
        assert self.controller is not None
        if not questions:
            self.controller.respond(prompt.id, dict(self._answers))
            return
        question = questions[0]
        self.prompt_text.setText(str(question.get("question", "")))

        def answer(label: str) -> None:
            self._answers[question["question"]] = label
            self._clear_choices()
            self._ask(prompt)
        for option in question.get("options", ()):
            label = str(option.get("label", ""))
            self._choice(label, lambda label=label: answer(label))
        self._choices.addStretch()
        self.adjustSize()


def _html(text: str) -> str:
    return html.escape(text).replace("\n", "<br>")


def _in_history(change: Change) -> bool:
    """Whether `change` alters what the history shows: a message, once written (not each
    streamed piece of it), or a reset."""
    match change:
        case Inserted(item=item) | Updated(item=item) | Removed(item=item):
            return isinstance(item, UserItem) or isinstance(item, AssistantItem) and item.final
        case Reset():
            return True
    return False
