"""The box: one line of input. What the agent says shows under it and fades; what waits on
the user (a permission, a question) shows under it until answered. Ctrl+H unfolds the
conversation under it."""

from __future__ import annotations

import html
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
from PySide6.QtGui import (
    QCloseEvent,
    QGuiApplication,
    QHideEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPalette,
    QTextCursor,
)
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
from kaden.frontends.mascot import ON_TOP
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
TITLE = "Kaden"  # its window's title, which KWin's script reads (kwin_windows.js)
FADE_MS = 700  # how long a reply takes to fade out, once read
# What a key in the box does, and the key it has until the user gives it another.
ACTIONS = {"history": "Show or fold away the conversation", "settings": "Open the settings",
           "hide": "Fold away the conversation, or hide the box",
           "on_top": "Keep the box above other windows, or not"}
DEFAULT_KEYS = {"history": "Ctrl+H", "settings": "Ctrl+,", "hide": "Esc",
                "on_top": "Ctrl+P"}
TEXT_HEIGHT = 420  # the reply's and the history's, at most, in logical pixels; they scroll past it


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
    on_top_wanted = Signal()  # its key: kept above other windows, or no longer
    start_wanted = Signal(str)

    def __init__(self, controller: Controller | None = None, name: str = "Kaden") -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("airBox")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # its hairline border
        # Shown by a prompt without taking the keyboard from a game; toggle activates it.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle(TITLE)
        self.setFixedWidth(WIDTH)
        self.controller: Controller | None = None
        self.hide_on_close = False  # closing hides it instead (the app goes on in the tray)
        self._prompt_id: str | None = None
        self._answers: dict[str, Any] = {}  # a question's answers so far
        self.keys = {action: QKeySequence(key) for action, key in DEFAULT_KEYS.items()}
        self._reflagging = False  # set_on_top changing the window's flags

        self.input = QLineEdit()
        self.input.setObjectName("airInput")
        self.input.returnPressed.connect(self._send)
        self.input.installEventFilter(self)
        self.status = QLabel()
        self.status.setObjectName("airStatus")
        self.reply = _text_view("airReply")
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

        self.history = _text_view("airHistory")
        self._writing: AssistantItem | None = None  # the history's last paragraph, growing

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

    def set_on_top(self, on: bool) -> None:
        """Keep above other windows, or not: the title, which KWin's script follows on
        Wayland, and elsewhere the stay-on-top hint, which X11 and macOS go by (as the
        mascot's `set_on_top`)."""
        self.setWindowTitle(TITLE + ON_TOP if on else TITLE)
        if QGuiApplication.platformName() == "wayland":
            return
        shown, active = self.isVisible(), self.isActiveWindow()
        self._reflagging = True  # a changed flag hides the window: not the user hiding it
        try:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        finally:
            self._reflagging = False
        if shown:
            self.show()
        if active:  # shown again without the keyboard (WA_ShowWithoutActivating)
            self.raise_()
            self.activateWindow()
            self.input.setFocus()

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
        if not event.spontaneous() and not self._reflagging:  # hidden by us, not minimized
            self._fold()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.hide_on_close:
            event.ignore()
            self.hide()
        else:
            super().closeEvent(event)

    def set_key(self, action: str, key: QKeySequence) -> None:
        """`action` (of ACTIONS) on `key` from now on; an empty one: on none."""
        self.keys[action] = key

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._key(event):
            super().keyPressEvent(event)

    def _key(self, event: QKeyEvent) -> bool:
        """Do what `event`'s key is set to, if anything (True)."""
        pressed = QKeySequence(event.keyCombination())
        action = next((a for a, key in self.keys.items() if not key.isEmpty() and key == pressed),
                      None)
        if action == "hide":
            if self.history.isVisible():
                self._fold()
            else:
                self.hide()
        elif action == "settings":
            self.settings_wanted.emit()
        elif action == "on_top":
            self.on_top_wanted.emit()
        elif action == "history":
            if self.history.isVisible():
                self._fold()
            else:
                self._unfold()
        return action is not None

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
        """The messages, the user's in grey, each as written, and the reply being written
        last; it follows the newest unless scrolled up."""
        assert self.controller is not None
        muted = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        lines = []
        self._writing = None
        for item in self.controller.model.items:
            if isinstance(item, UserItem) and item.text:
                lines.append(f'<p style="color:{muted}">{_html(item.text)}</p>')
            elif isinstance(item, AssistantItem) and not item.hidden and item.text:
                lines.append(f"<p>{_html(item.text)}</p>")
                if not item.final and not item.interrupted:
                    self._writing = item
        if self._writing is not None and self._writing is not self.controller.model.items[-1]:
            self._writing = None  # only the last paragraph is grown in place
        with self._following(self.history):
            self.history.setHtml("".join(lines))

    def _grow(self, item: AssistantItem) -> None:
        """The reply being written, `item`, as far as it has come: its paragraph alone is
        rewritten, not the whole history (nor a selection in it)."""
        if item is not self._writing:
            self._show_history()
            return
        with self._following(self.history):
            cursor = QTextCursor(self.history.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock,
                                QTextCursor.MoveMode.KeepAnchor)
            shown = cursor.selectedText()  # line breaks as \u2028, in one block
            text = item.text.replace("\n", "\u2028")
            if text.startswith(shown):  # only what is new is laid out
                cursor.clearSelection()
                text = text[len(shown):]
            cursor.insertText(text)

    @contextmanager
    def _following(self, view: QTextBrowser) -> Iterator[None]:
        """Around a change to `view`'s text: fitted to it, up to TEXT_HEIGHT, and
        following the newest unless scrolled up. The window is resized only while it
        grows to that."""
        bar = view.verticalScrollBar()
        reading = view.document().isEmpty() or bar.value() >= bar.maximum()
        kept = bar.value()
        yield
        document = view.document()
        if document.textWidth() != (width := view.viewport().width() or WIDTH - 40):
            document.setTextWidth(width)
        margins = view.height() - view.viewport().height()  # padding, line
        height = min(math.ceil(document.size().height()) + margins, TEXT_HEIGHT)
        if height != view.height():
            view.setFixedHeight(height)
            self.adjustSize()
        bar.setValue(bar.maximum() if reading else kept)  # scrolled up: left where it was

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

    def show_reply(self, text: str, *, complete: bool = True) -> None:
        """`text` under the box, the latest only, until read; then it fades. While it is
        still being written (not `complete`), it waits."""
        self._fading.stop()
        self._hold.stop()
        self._opacity.setOpacity(1.0)
        if self.reply.isHidden():  # not shown: a new reply (the box may be hidden)
            self.reply.clear()
            self.reply.show()
        shown = self.reply.toPlainText()
        with self._following(self.reply):
            if text.startswith(shown):  # the same reply, further on: only what is new
                cursor = QTextCursor(self.reply.document())
                cursor.movePosition(QTextCursor.MoveOperation.End)
                cursor.insertText(text[len(shown):])
            else:
                self.reply.setPlainText(text)
        if complete:
            self._hold.start(int(reading_time(text) * 1000))

    def _written(self, item: AssistantItem) -> None:
        """A reply being written, or stopped before it was complete. Thinking, with no
        text yet, shows nowhere."""
        if not item.text or item.hidden:
            return
        if self.history.isVisible():
            if not item.interrupted:
                self._grow(item)
        elif item.interrupted:
            if not self.reply.isHidden() and not self._hold.isActive():
                self.show_reply(self.reply.toPlainText())  # what came of it fades
        else:
            self.show_reply(item.text, complete=False)

    def _dropped(self, item: AssistantItem) -> None:
        """A reply being written, dropped: the model is asked again, or its message
        replaces it (and is shown next)."""
        if self.history.isVisible():
            self._show_history()
        elif not self._hold.isActive() and self.reply.toPlainText() == item.text:
            self._put_away()

    def opacity(self) -> float:
        return self._opacity.opacity()

    def idle_work(self) -> bool:
        """Whether a timer or an animation runs: none should, while nothing shows."""
        return (self._hold.isActive()
                or self._fading.state() is QAbstractAnimation.State.Running)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (watched is self.input and event.type() == QEvent.Type.KeyPress
                and isinstance(event, QKeyEvent) and self._key(event)):
            return True  # before the input takes it (Ctrl+A, a letter)
        if watched is self.reply:
            if event.type() == QEvent.Type.Enter:  # being read: held
                self._hold.stop()
                self._fading.stop()
                self._opacity.setOpacity(1.0)
            elif event.type() == QEvent.Type.Leave and not self.reply.isHidden():
                self._hold.start(int(reading_time(self.reply.toPlainText()) * 1000 / 2))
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
        match change:
            case (Inserted(item=AssistantItem(final=False) as item)
                  | Updated(item=AssistantItem(final=False) as item)):
                self._written(item)
            case Removed(item=AssistantItem(final=False) as item):
                self._dropped(item)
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
    """Whether `change` alters the history as a whole: a message, once written or stopped
    (each piece of one being written grows its paragraph instead), or a reset."""
    match change:
        case Inserted(item=item) | Updated(item=item) | Removed(item=item):
            return isinstance(item, UserItem) or (isinstance(item, AssistantItem)
                                                  and (item.final or item.interrupted))
        case Reset():
            return True
    return False


def _text_view(name: str) -> QTextBrowser:
    """Read-only text that scrolls; typing stays in the box."""
    view = QTextBrowser()
    view.setObjectName(name)
    view.setFrameShape(QTextBrowser.Shape.NoFrame)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return view
