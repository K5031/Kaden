"""The settings dialogs: Settings (the app's, the chats' and Ambient's), and the tool
servers'.

Dialogs use open() and signals, never exec(): exec() would run a nested event loop inside
the qasync loop that also runs the runtime.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from kaden import addons
from kaden.addons import AddOn
from kaden.api import (
    McpServer,
    ModelInfo,
    PermissionPolicy,
    PermissionRule,
    RuntimeAPI,
    Settings,
    SettingsUpdate,
    ToolSetting,
    ToolValue,
)
from kaden.frontends.common import (
    AT_RESTART,
    MCP_VARIABLES_HINT,
    MCP_WARNING,
    MODULE_LABELS,
    PERMISSION_LABELS,
    UNCHANGED,
    asks_for_key,
    dollars,
    loosening,
    mcp_server,
    mcp_target,
    mcp_variables,
    model_label,
    module_options,
    needs_restart,
    raises_limit,
    restart_notice,
)
from kaden.frontends.desktop import theme
from kaden.frontends.desktop.dialogs import MemoryDialog, SavedAnswers, confirm
from kaden.frontends.desktop.frame import DragArea, RoundedCorners
from kaden.frontends.desktop.sidebar import RowDelegate
from kaden.frontends.desktop.widgets import (
    PREVIEW_ROLE,
    Switch,
    error_label,
    primary,
    say,
    text_label,
)
from kaden.frontends.life import NAME
from kaden.frontends.mascot import MAX_SIZE as MASCOT_MAX_SIZE
from kaden.frontends.mascot import MIN_SIZE as MASCOT_MIN_SIZE
from kaden.frontends.mascot import MascotChoice
from kaden.frontends.sessions import SubSessions
from kaden.frontends.viewmodel import (
    Controller,
    SettingsForm,
    settings_update,
    tool_changes,
    user_message,
)
from kaden.frontends.voice.mode import CHATTERBOX, KOKORO, KOKORO_VOICES, VoiceMode
from kaden.frontends.voice.natural import RECORDING_TYPES

MODULE_HINTS = {"tools": "What Kaden can do on this computer."}


def _setting(title: str, description: str, control: QWidget | QHBoxLayout, *,
             below: bool = False) -> QWidget:
    """One row of Settings: its name and what it does on the left, the control on the
    right (or under them, for a big one)."""
    row = QFrame(objectName="settingRow")
    layout = QVBoxLayout(row) if below else QHBoxLayout(row)
    layout.setContentsMargins(0, 12, 0, 12)
    layout.setSpacing(16 if not below else 8)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(text_label(title, selectable=False))
    text.addWidget(text_label(description, selectable=False, role="small"))
    layout.addLayout(text, 1)
    if isinstance(control, QHBoxLayout):
        holder = QWidget()
        holder.setLayout(control)
        control = holder
    if not below:
        control.setFixedWidth(300)
    layout.addWidget(control)
    return row


def _page(title: str, *rows: QWidget) -> QScrollArea:
    page = QWidget(objectName="settingsPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(4, 16, 18, 4)
    layout.setSpacing(0)
    layout.addWidget(text_label(title, selectable=False, role="title"))
    layout.addSpacing(6)
    for row in rows:
        layout.addWidget(row)
    layout.addStretch()
    scroll = QScrollArea(widgetResizable=True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(page)
    return scroll


class _WheelToPage(QObject):
    """The wheel over a dropdown or number box that was not clicked into goes to the page,
    which scrolls, instead of changing the setting under the pointer as it passes."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (event.type() == QEvent.Type.Wheel and isinstance(watched, QWidget)
                and not watched.hasFocus()):
            event.ignore()  # not the box's: Qt passes it on to the page, once
            return True
        return False


def _no_wheel_changes(dialog: QDialog) -> None:
    """Its dropdowns and number boxes change by the wheel only once clicked into."""
    sink = _WheelToPage(dialog)
    for box in (*dialog.findChildren(QComboBox), *dialog.findChildren(QAbstractSpinBox)):
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.installEventFilter(sink)


class VoiceRows:
    """A voice's rows: the provider and whether voice loads at start (the app's,
    `app_rows`), and the voice with Play, and Add… and remove for voices from a recording
    (`voice_row`). The voice is the chats' (`own` None), or the life's: `own` is its voice
    (None: the chats') and what sets it. All apply at once."""

    def __init__(self, parent: QDialog, mode: VoiceMode | None, controller: Controller,
                 title: str, describe: str,
                 own: tuple[str | None, Callable[[str | None], None]] | None = None,
                 natural: QWidget | None = None) -> None:
        """`natural`: the row that installs or removes the natural voice (Chatterbox),
        under the provider."""
        self._parent, self._mode, self._controller = parent, mode, controller
        self._own, self.natural = own, natural
        self.after: Callable[[], None] = lambda: None  # told when the voices may differ
        self._own_voice = own[0] if own is not None else None
        # Who speaks (Kokoro, or Chatterbox where installed), then in which of its voices.
        self.provider = QComboBox()
        self.provider.addItems(mode.providers() if mode is not None else [KOKORO])
        self.voice = QComboBox()
        self.play = QPushButton("Play")
        self.play.setEnabled(mode is not None)
        # The natural voice speaks in any voice it hears in a recording.
        self.add = QPushButton("Add…")
        self.add.setToolTip("Add a voice from a recording")
        self.remove = QToolButton()
        self.remove.setIcon(theme.icon("close", theme.current().muted, 14))
        self.remove.setToolTip("Remove this voice")
        self.remove.setAccessibleName("Remove this voice")
        self.load = Switch()  # loaded when Kaden starts, so the first click does not wait
        self.load.setEnabled(mode is not None)
        self.recording_dialog: QFileDialog | None = None
        self._show(opening=True)
        if mode is not None:
            mode.hold()  # trying voices loads them once, freed when the settings close
            mode.changed.connect(self._show)  # one taken back (its models refused)
            parent.finished.connect(lambda _result: self._let_go())
            if own is None:  # the app's: shown with the chats' voice
                self.provider.currentTextChanged.connect(self._choose_provider)
                self.load.toggled.connect(lambda on: setattr(mode, "load_at_start", on))
            self.voice.currentIndexChanged.connect(self._choose)
            self.play.clicked.connect(lambda: controller.command(mode.preview()))
            self.add.clicked.connect(self._choose_recording)
            self.remove.clicked.connect(self._confirm_removal)
            self.load.setChecked(mode.load_at_start)
        row = QHBoxLayout()
        for widget in (self.voice, self.play, self.add, self.remove):
            row.addWidget(widget)
        self.voice_row = _setting(title, describe, row)
        self.app_rows: tuple[QWidget, ...] = ()  # the chats' rows only: one setting
        if own is None:
            self.provider_row = _setting(
                "Voice provider", "Chatterbox: natural, and copies a voice from a recording; "
                "on an NVIDIA GPU. Kokoro: light, on the CPU. The same for your chats and "
                "Ambient.", self.provider)
            self.provider_row.setVisible(self.provider.count() > 1)
            self.app_rows = (
                self.provider_row,
                *((natural,) if natural is not None else ()),
                _setting("Load voice at start", "Ready at the first click. Uses memory "
                         "while Kaden runs.", self.load))

    def _let_go(self) -> None:
        assert self._mode is not None
        self._mode.changed.disconnect(self._show)
        self._mode.release()

    def _show(self, *, opening: bool = False) -> None:
        """The provider and the voices as voice mode has them: as the settings open,
        after the provider changed, or when voice mode changed (a voice taken back, its
        models refused). The list is filled again only when its voices changed, so an
        open list is not closed by voice's every change. The life's own voice the
        provider does not have shows as the chats'; as the settings open it is the
        chats' from then on (what shows is what stays), while a provider tried here
        leaves it for when that provider is chosen again."""
        mode = self._mode
        voices = (mode.voices() if mode is not None
                  else [] if self._own is not None else list(KOKORO_VOICES))
        items = ([("Same as your chats", None)] if self._own is not None else []) + [
            (name, name) for name in voices]
        chosen = self._own_voice if self._own is not None else (
            mode.voice if mode is not None else None)
        shown = [(self.voice.itemText(i), self.voice.itemData(i))
                 for i in range(self.voice.count())]
        with QSignalBlocker(self.provider), QSignalBlocker(self.voice):
            if mode is not None:
                self.provider.setCurrentText(mode.provider)
            if shown != items:
                self.voice.clear()
                for label, data in items:
                    self.voice.addItem(label, data)
            self.voice.setCurrentIndex(max(0, self.voice.findData(chosen)))
        if opening and self._own is not None and self._own_voice is not None \
                and self.voice.findData(self._own_voice) < 0:
            self._own_voice = None
            self._own[1](None)
        natural = mode is not None and mode.provider == CHATTERBOX
        self.add.setVisible(natural)
        self.remove.setVisible(natural)
        self._show_removable()

    def _choose_provider(self, name: str) -> None:
        if self._mode is not None:
            self._mode.set_provider(name)
            self._show()
            self.after()

    def _choose(self, _index: int) -> None:
        chosen = self.voice.currentData()
        if self._own is not None:
            self._own_voice = chosen
            self._own[1](chosen)
        elif self._mode is not None and chosen is not None:
            self._mode.set_voice(chosen)
        self._show_removable()

    def _show_removable(self) -> None:
        """Only a voice copied from a recording can be removed."""
        name = self.voice.currentData()
        self.remove.setEnabled(self._mode is not None and isinstance(name, str)
                               and self._mode.is_recording(name))

    def _choose_recording(self) -> None:
        """A recording of about ten seconds of someone speaking, made a voice."""
        self.recording_dialog = QFileDialog(self._parent, "Add a voice from a recording",
                                            str(Path.home()))
        self.recording_dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        self.recording_dialog.setNameFilter(
            f"Recordings ({' '.join('*' + kind for kind in RECORDING_TYPES)})")
        self.recording_dialog.fileSelected.connect(
            lambda path: self._controller.command(self._add_recording(Path(path))))
        self.recording_dialog.open()

    async def _add_recording(self, path: Path) -> None:
        """The recording made a voice, and chosen here: the chats' voice in theirs, the
        life's in its own (the chats' stays as it was)."""
        mode = self._mode
        assert mode is not None
        before = mode.voice
        name = await mode.add_recording(path)  # chosen as the chats' voice
        if self._own is not None:
            mode.set_voice(before)
            self._own_voice = name
            self._own[1](name)
        self._show()
        self.after()

    def _confirm_removal(self) -> None:
        name = self.voice.currentData()
        self.removal = confirm(
            self._parent, f"Remove {name}?",
            lambda: self._controller.command(self._remove_recording(name)),
            yes="Remove", details="Your own file of the recording stays.", danger=True)

    async def _remove_recording(self, name: str) -> None:
        assert self._mode is not None
        await self._mode.remove_recording(name)
        self._show()
        self.after()


def _addon_row(work: AddOnWork | None, extra: str) -> AddOnRow | None:
    """The row of the add-on of `extra`, where the app works on add-ons (`work` given)."""
    if work is None:
        return None
    [addon] = [a for a in addons.ADDONS if a.extra == extra]
    return AddOnRow(addon, work)


class AddOnWork(QObject):
    """Installing or removing add-ons, one at a time, for the app's whole run: kept by the
    window, so a Settings window opened again shows the work under way, and what it
    changed (which this run's packages can no longer say: a module loaded stays loaded).
    `tool`: how uv installed Kaden (addons.found; None: not by uv); `relaunch` starts
    Kaden again as a new process."""

    changed = Signal()

    def __init__(self, controller: Controller, relaunch: Callable[[], None]) -> None:
        super().__init__()
        self._controller, self.relaunch = controller, relaunch
        self.tool: addons.UvTool | None = None
        self.running: AddOn | None = None
        self.removing = False
        self.line = ""  # uv's last
        self.cancellable = False  # until uv starts changing Kaden's environment
        self.done: dict[str, bool] = {}  # by add-on: installed (True) or removed
        self.failed: dict[str, str] = {}  # by add-on: why
        self._task: asyncio.Task[None] | None = None

    def has(self, addon: AddOn) -> bool:
        """Whether Kaden's install includes it: the receipt's extras, which Remove takes
        it out of; without a receipt, whether its packages are there."""
        if self.tool is not None:
            return addon.extra in self.tool.extras
        return addons.installed(addon)

    def start(self, addon: AddOn) -> None:
        if self.running is not None or self.tool is None:
            return
        removing = self.has(addon)
        argv = addons.command(self.tool, **{"remove" if removing else "add": addon})
        # A removal changes Kaden from its first step: never stopped halfway.
        self.running, self.removing, self.cancellable = addon, removing, not removing
        self.line = "Removing…" if removing else "Installing… this can take a while."
        self.failed.pop(addon.name, None)
        self.changed.emit()
        self._task = self._controller.command(self._run(addon, argv, removing))

    async def _run(self, addon: AddOn, argv: list[str], removing: bool) -> None:
        def line(text: str) -> None:
            self.line = text
            if text.startswith(("Prepared", "Uninstalled", "Installed")):
                self.cancellable = False  # changing it now: stopping would leave it half
            self.changed.emit()
        try:
            code = await addons.run(argv, line)
        except OSError as e:  # uv not found, say
            code, self.line = -1, str(e)
        finally:
            if self._task is asyncio.current_task():  # not one cancelled and since replaced
                self.running, self._task = None, None
        if code == 0:
            self.done[addon.name] = not removing
        else:
            self.failed[addon.name] = self.line or "uv stopped"
        self.changed.emit()

    def cancel(self) -> None:
        if self._task is not None and self.cancellable:
            self._task.cancel()
            name = self.running.name if self.running is not None else ""
            self.running, self._task = None, None
            self.failed[name] = "Stopped before anything in Kaden was changed."
            self.changed.emit()


class AddOnRow(QWidget):
    """An add-on where it is used: its name, what it gives and about what it downloads,
    and Install or Remove (AddOnWork), with how it goes underneath; done, Restart Kaden.
    Without uv's install of Kaden, or on too old a Python, it says why not."""

    def __init__(self, addon: AddOn, work: AddOnWork) -> None:
        super().__init__()
        self.addon, self._work = addon, work
        self.title = text_label(addon.name, selectable=False)
        self.about = text_label(f"{addon.description} Downloads {addon.size}.",
                                selectable=False, role="small")
        self.status = text_label("", selectable=False, role="small")
        self.busy = QProgressBar(minimum=0, maximum=0, textVisible=False)
        self.busy.setFixedHeight(4)
        self.button = QPushButton()
        self.cancel = QPushButton("Cancel")
        self.restart = QPushButton("Restart Kaden")
        self.restart.clicked.connect(work.relaunch)
        self.cancel.clicked.connect(work.cancel)
        self.button.clicked.connect(lambda: work.start(addon))
        text = QVBoxLayout()
        text.setSpacing(2)
        text.setContentsMargins(0, 0, 0, 0)
        for widget in (self.title, self.about, self.status, self.busy):
            text.addWidget(widget)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 8)
        row.addLayout(text, 1)
        for button in (self.button, self.cancel, self.restart):
            row.addWidget(button)
        work.changed.connect(self._show)
        self.destroyed.connect(lambda: _disconnect(work.changed, self._show))
        self._show()

    def text(self) -> str:
        return " ".join(label.text() for label in (self.title, self.about, self.status))

    def _show(self) -> None:
        work, addon = self._work, self.addon
        running = work.running is addon
        done = work.done.get(addon.name)
        installed = work.has(addon) if done is None else done
        self.button.setText("Remove" if installed else "Install")
        self.busy.setVisible(running)
        self.cancel.setVisible(running and work.cancellable)
        self.restart.setVisible(done is not None)
        self.button.setVisible(done is None)
        if done is not None:
            status = (f"{'Installed' if done else 'Removed'}: restart Kaden for it to "
                      f"{'be used' if done else 'be gone'}.")
        elif running:
            status = work.line
        elif work.tool is None:
            change = "remove" if installed else "add"
            extras = "desktop" if installed else f"desktop,{addon.extra}"
            python = "" if installed else f"--python {addon.python[0]}.{addon.python[1]} "
            status = (f"Kaden can {change} this itself only when installed from its source "
                      f"folder with uv tool install --editable. To {change} it yourself: "
                      f'uv tool install {python}"kaden[{extras}]" (with any other add-ons '
                      "you keep in the brackets)")
        elif addons.unfit(addon) and not installed:
            status = (f"Needs Kaden on Python {addon.python[0]}.{addon.python[1]}: "
                      "reinstall Kaden with that Python to add it.")
        else:
            status = work.failed.get(addon.name, "")
            if status:
                status = f"It did not {'remove' if installed else 'install'}: {status}"
        self.button.setEnabled(not running and work.running is None and work.tool is not None
                               and not (addons.unfit(addon) and not installed))
        self.status.setText(status)
        self.status.setVisible(bool(status))


def _disconnect(signal: Any, slot: Callable[[], None]) -> None:
    with contextlib.suppress(RuntimeError, TypeError):
        signal.disconnect(slot)


class MascotRows:
    """The desktop mascot's rows, in the chats' Settings and the life's alike (one setting
    of the app's): which pack, or Off, with Import…, and its size. Both apply at once."""

    def __init__(self, parent: QWidget, mascot: MascotChoice | None,
                 controller: Controller, failed: Callable[[str], None]) -> None:
        """`failed`: told why a folder could not be imported."""
        self._parent, self._mascot, self._controller, self._failed = (
            parent, mascot, controller, failed)
        self.choice = QComboBox()
        self.choice.addItem("Off", None)
        for name in mascot.packs if mascot is not None else ():
            self.choice.addItem(name, name)
        self.choice.setEnabled(mascot is not None)
        self.import_button = QPushButton("Import…")
        self.import_button.setToolTip("Add a mascot from a folder of pictures")
        self.import_button.setEnabled(mascot is not None)
        self.size = QSpinBox(minimum=MASCOT_MIN_SIZE, maximum=MASCOT_MAX_SIZE, suffix=" px")
        self.says = Switch()
        self.says.setEnabled(mascot is not None)
        self.on_top = Switch()
        self.on_top.setEnabled(mascot is not None)
        self.folder: QFileDialog | None = None
        if mascot is not None:
            self.choice.setCurrentIndex(max(0, self.choice.findData(mascot.chosen)))
            self.choice.currentIndexChanged.connect(
                lambda _: mascot.choose(self.choice.currentData()))
            self.size.setValue(mascot.size)
            self.size.valueChanged.connect(mascot.resize)
            self.says.setChecked(mascot.says)
            self.says.toggled.connect(mascot.set_says)
            self.on_top.setChecked(mascot.on_top)
            self.on_top.toggled.connect(mascot.set_on_top)
            self.import_button.clicked.connect(self._choose_folder)
        row = QHBoxLayout()
        row.addWidget(self.choice)
        row.addWidget(self.import_button)
        self.rows = (
            _setting("Desktop mascot", "A small character on your desktop that shows what "
                     "Kaden is doing; a click opens Kaden.", row),
            _setting("Mascot size", "Its height on the desktop.", self.size),
            _setting("Keep mascot on top", "Above other windows.", self.on_top),
            _setting("Show what they say", "Beside the mascot, while Kaden's window is not "
                     "in front, until you click it or they say more.", self.says))

    def _choose_folder(self) -> None:
        """A folder of a mascot's pictures (idle.png and the rest), made a pack and
        shown."""
        self.folder = QFileDialog(self._parent, "Import a mascot", str(Path.home()))
        self.folder.setFileMode(QFileDialog.FileMode.Directory)
        self.folder.fileSelected.connect(
            lambda path: self._controller.command(self._import(Path(path))))
        self.folder.open()

    async def _import(self, folder: Path) -> None:
        mascot = self._mascot
        assert mascot is not None
        try:
            name = await mascot.import_folder(folder)
        except (OSError, ValueError) as e:
            self._failed(str(e))
            return
        if self.choice.findData(name) < 0:
            self.choice.addItem(name, name)
        if self.choice.currentData() == name:
            mascot.choose(name)  # the one shown, replaced: shown again from its new pictures
        else:
            self.choice.setCurrentIndex(self.choice.findData(name))


NUMBER_MAX = 1e9  # a spin box needs a top; a number setting has none


class AppearanceRows:
    """The look's rows, in the chats' Settings and the life's alike (the app's): the
    theme, the custom ones after the built-in, with what of the chosen one's file was
    skipped; the zoom; and the custom themes' folder. All apply at once."""

    def __init__(self, appearance: theme.Appearance | None) -> None:
        self._appearance = appearance
        self.theme = QComboBox()
        self.problems = text_label("", selectable=False, role="small", tone="warning")
        self.zoom = QComboBox()
        for level in theme.ZOOM_LEVELS:
            self.zoom.addItem(f"{level:.0%}", level)
        if self.zoom.findData(theme.zoom()) < 0:  # between the levels: desktop.json by hand
            self.zoom.addItem(f"{theme.zoom():.0%}", theme.zoom())
        self.zoom.setCurrentIndex(self.zoom.findData(theme.zoom()))
        self.show_themes()
        self.open_folder = QPushButton("Open themes folder")
        self.open_folder.setEnabled(appearance is not None and appearance.folder is not None)
        for control in (self.theme, self.zoom):
            control.setEnabled(appearance is not None)
        if appearance is not None:
            self.theme.currentIndexChanged.connect(self._choose)
            self.zoom.currentIndexChanged.connect(
                lambda _: appearance.set_zoom(self.zoom.currentData()))
            self.open_folder.clicked.connect(lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(appearance.folder))))
        self.rows = (
            _setting("Theme", "Kaden's colours. Your own themes are JSON files in the "
                     "themes folder; saving one restyles Kaden at once.", self.theme),
            self.problems,
            _setting("Zoom", "The size of everything; also Ctrl + and Ctrl −.", self.zoom),
            _setting("Themes folder", "Where your own themes and their pictures go.",
                     self.open_folder))

    def show_themes(self) -> None:
        """The themes there are and the one in use, as theme.custom() and choice() say
        now: again when the theme files change."""
        with QSignalBlocker(self.theme):
            self.theme.clear()
            for key, name in (("system", "System"), ("light", "Light"), ("dark", "Dark")):
                self.theme.addItem(name, key)
            for slug, found in sorted(theme.custom().items(),
                                      key=lambda item: item[1].name.lower()):
                self.theme.addItem(found.name, theme.CUSTOM + slug)
            self.theme.setCurrentIndex(max(0, self.theme.findData(theme.choice())))
        self._show_problems()

    def _choose(self, _index: int) -> None:
        assert self._appearance is not None
        self._appearance.choose(self.theme.currentData())
        self._show_problems()

    def _show_problems(self) -> None:
        key = str(self.theme.currentData())
        found = (theme.custom().get(key.removeprefix(theme.CUSTOM))
                 if key.startswith(theme.CUSTOM) else None)
        skipped = found.problems if found is not None else ()
        self.problems.setText("Skipped in its file: " + "; ".join(skipped))
        self.problems.setVisible(bool(skipped))


class ToolSettingRows:
    """The rows of the settings a Tools module declares: a switch, a field, options or a
    number held to its minimum."""

    def __init__(self, settings: Sequence[ToolSetting]) -> None:
        self.controls: dict[str, QWidget] = {}
        self.rows: list[QWidget] = []
        # A number as it was given, and as its box shows it (one decimal): unless the box
        # changed, the number is given back as it was.
        self._numbers: dict[str, tuple[ToolValue, float]] = {}
        for setting in settings:
            if setting.type == "screen":  # the frontend's to keep, not the user's to set
                continue
            value = setting.default if setting.value is None else setting.value
            control: QWidget
            if setting.type == "boolean":
                control = Switch()
                control.setChecked(bool(value))
            elif setting.type == "choice":
                control = QComboBox()
                for choice, label in setting.choices.items():
                    control.addItem(label, choice)
                control.setCurrentIndex(max(0, control.findData(value)))
            elif setting.type == "number":
                control = QDoubleSpinBox(decimals=1, maximum=NUMBER_MAX)
                control.setMinimum(setting.minimum if setting.minimum is not None
                                   else -NUMBER_MAX)
                control.setValue(float(value))
                self._numbers[setting.name] = (value, control.value())
            else:
                control = QLineEdit(str(value))
            self.controls[setting.name] = control
            self.rows.append(_setting(setting.title, setting.description, control))

    def on_change(self, changed: Callable[[], None]) -> None:
        """Call `changed` whenever a control is changed."""
        for control in self.controls.values():
            if isinstance(control, QCheckBox):
                control.toggled.connect(lambda _: changed())
            elif isinstance(control, QComboBox):
                control.currentIndexChanged.connect(lambda _: changed())
            elif isinstance(control, QDoubleSpinBox):
                control.valueChanged.connect(lambda _: changed())
            elif isinstance(control, QLineEdit):
                control.textChanged.connect(lambda _: changed())

    def values(self) -> dict[str, ToolValue]:
        values: dict[str, ToolValue] = {}
        for name, control in self.controls.items():
            if isinstance(control, QCheckBox):
                values[name] = control.isChecked()
            elif isinstance(control, QComboBox):
                values[name] = control.currentData()
            elif isinstance(control, QDoubleSpinBox):
                given, shown = self._numbers[name]
                values[name] = given if control.value() == shown else control.value()
            elif isinstance(control, QLineEdit):
                values[name] = control.text()
        return values


@dataclass(frozen=True)
class LifeChange:
    """What Save changes of the life's: its name and who it is (None if unchanged), its
    daily amount (UNCHANGED if it is not), the tool settings changed, the saved answers
    kept (None if unchanged) and its model (UNCHANGED if it is not)."""
    identity: tuple[str, str] | None
    daily: Any
    tools: dict[str, ToolValue]
    rules: tuple[PermissionRule, ...] | None
    model: Any

    @property
    def empty(self) -> bool:
        return (self.identity is None and self.daily is UNCHANGED and not self.tools
                and self.rules is None and self.model is UNCHANGED)


@dataclass(frozen=True)
class LifeSettings:
    """What the life's pages of Settings show, and what saves them. `memory`: the
    controller of the life's view, whose memory its Memory page shows. `voice`: its own
    voice (None: the chats'), with `set_voice`, which applies at once. `restart_due`: a
    change saved before waits for it to restart. `saved`: sends a change, and restarts
    it when told to."""
    name: str
    about: str
    settings: Settings
    daily_usd: float | None
    memory: Controller
    saved: Callable[[LifeChange, bool], Awaitable[None]]
    models: Sequence[ModelInfo] = ()
    model: str | None = None
    voice: str | None = None
    set_voice: Callable[[str | None], None] = lambda _voice: None
    restart_due: bool = False


class LifePages:
    """The life's own pages of Settings: its name and who it is, and what its own time
    may cost a day (on Save); its model and what its tools declare (when its process
    starts again); its saved answers and memory. Its provider follows the user's
    chats'."""

    def __init__(self, parent: QDialog, life: LifeSettings, mode: VoiceMode | None,
                 controller: Controller, install: AddOnWork | None) -> None:
        self.life = life
        self.restart_due = life.restart_due
        self.name = QLineEdit(life.name)
        self.name.setPlaceholderText(NAME)
        self.about = QPlainTextEdit(life.about)
        self.about.setPlaceholderText("Personality, interests, how they talk… or leave it to them")
        self.about.setMaximumHeight(96)
        self.daily = QLineEdit("" if life.daily_usd is None else f"{life.daily_usd:g}")
        self.daily.setPlaceholderText("No limit")
        self.model = QComboBox()
        self.model.addItem("Same as your chats", None)
        for info in life.models:
            self.model.addItem(info.name or info.id, info.id)
        if life.model is not None and self.model.findData(life.model) < 0:
            self.model.addItem(life.model, life.model)  # one the provider no longer lists
        self.model.setCurrentIndex(max(0, self.model.findData(life.model)))
        self.tool_rows = ToolSettingRows(life.settings.tool_settings)
        self.answers = SavedAnswers(life.settings.permission_rules)
        self.voice_rows = VoiceRows(
            parent, mode, controller, "Ambient's voice",
            "When you talk with them; one of your voice provider's.",
            own=(life.voice, life.set_voice))
        self.board_row = _addon_row(install, "board")  # where they write out what they explain
        self.pages: dict[str, QWidget] = {"General": _page(
            "General",
            _setting("Name", "What they are called.", self.name),
            _setting("Who they are", "In your words. Applies at once.", self.about,
                     below=True),
            _setting("Model", "Runs all they do: replies, their own time, upkeep. Applies "
                     "after they restart.", self.model),
            _setting("Daily amount (US$)", "What their own time may cost a day. Your "
                     "messages always reach them.", self.daily))}
        if self.tool_rows.rows or self.board_row is not None:
            footer = (text_label("A change applies after they restart, except a quick "
                                 "switch, which applies at once.", selectable=False,
                                 role="small"),) if self.tool_rows.rows else ()
            self.pages["Tools"] = _page("Tools", *(
                (self.board_row,) if self.board_row is not None else ()),
                *self.tool_rows.rows, *footer)
        self.pages["Saved answers"] = _page("Saved answers", _setting(
            "Saved answers", "What you said always or never to in their view. Theirs, apart "
            "from your chats'.", self.answers, below=True))
        # What they keep in mind, as the chats' memory is: their own notes.
        self.memory = MemoryDialog(parent, life.memory, embedded=True, its_own=True)
        self.pages["Memory"] = self.memory
        # A change to the model or a tool waits for them to restart, which the user starts.
        self.restart_notice = text_label(f"Changes to {life.name}'s model and tools apply "
                                         "after they restart.", selectable=False,
                                         tone="warning")

    def waits_for_restart(self) -> bool:
        """Whether a change waits for them to restart: one saved before, the model, or a
        tool setting that is not a quick switch."""
        quick = {t.name for t in self.life.settings.tool_settings if t.quick}
        changed = tool_changes(self.life.settings, self.tool_rows.values())
        return (self.restart_due or self.model.currentData() != self.life.model
                or any(name not in quick for name in changed))

    def change(self) -> LifeChange:
        """What Save would change; ValueError with what to fix."""
        text = self.daily.text().strip().lstrip("$")
        try:
            daily = float(text) if text else None
            if daily is not None and daily < 0:
                raise ValueError
        except ValueError:
            raise ValueError("Write the daily amount as dollars, like 1 or 2.50, or leave "
                             "it empty for no limit.") from None
        identity: tuple[str, str] | None = (self.name.text().strip() or NAME,
                                            self.about.toPlainText().strip())
        rules: tuple[PermissionRule, ...] | None = self.answers.kept()
        model = self.model.currentData()
        return LifeChange(
            identity=None if identity == (self.life.name, self.life.about) else identity,
            daily=UNCHANGED if daily == self.life.daily_usd else daily,
            tools=tool_changes(self.life.settings, self.tool_rows.values()),
            rules=None if rules == tuple(self.life.settings.permission_rules) else rules,
            model=UNCHANGED if model == self.life.model else model)

    def loosening(self, change: LifeChange) -> list[str]:
        """More room for them (a higher daily amount, a "never" taken back), by the one
        rule (api.loosened), as the chats' settings are."""
        settings = self.life.settings
        before = replace(settings, budget=replace(settings.budget,
                                                  max_cost_usd_per_day=self.life.daily_usd))
        return loosening(before, SettingsUpdate(
            budget=(None if change.daily is UNCHANGED
                    else replace(before.budget, max_cost_usd_per_day=change.daily)),
            permission_rules=change.rules))


class McpDialog(QDialog):
    """The MCP servers whose tools Kaden offers. Changes are saved at once and start with
    the next start, which Restart now brings."""

    def __init__(self, parent: QWidget, runtime: RuntimeAPI, controller: Controller, *,
                 embedded: bool = False) -> None:
        super().__init__(parent)
        self.runtime, self.controller = runtime, controller
        if embedded:  # a page of Settings
            self.setWindowFlags(Qt.WindowType.Widget)
        self.saved: list[McpServer] = []
        self._changes = 0  # saves made here; a list read before the latest one is stale
        self.setWindowTitle("Tool servers")
        self.setMinimumSize(520, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((4, 16, 18, 4) if embedded else (20, 18, 20, 16)))
        layout.addWidget(text_label("Tool servers (MCP)", selectable=False,
                                role="title" if embedded else "heading"))
        self.servers = QListWidget()
        self.servers.setAccessibleName("Tool servers")
        self.servers.setItemDelegate(RowDelegate(self.servers))
        self.servers.currentItemChanged.connect(lambda *_: self._selection_changed())
        self.servers.itemActivated.connect(lambda _: self._edit())
        self.empty = text_label("No servers yet.", selectable=False, tone="muted")
        self.empty.hide()  # until the list has loaded
        layout.addWidget(self.servers, 1)
        layout.addWidget(self.empty)
        self.notice = text_label("", selectable=False, tone="warning")
        self.notice.hide()
        layout.addWidget(self.notice)
        self.add_button = primary(QPushButton("Add…"))
        self.add_button.clicked.connect(self._add)
        self.edit_button = QPushButton("Edit…")
        self.edit_button.clicked.connect(self._edit)
        self.remove_button = QPushButton("Remove…")
        self.remove_button.clicked.connect(self._remove)
        self.restart_button = QPushButton("Restart now")
        self.restart_button.clicked.connect(
            lambda: (self.accept(), self.controller.command(self.runtime.restart())))
        self.restart_button.hide()
        row = QHBoxLayout()
        for button in (self.add_button, self.edit_button, self.remove_button):
            row.addWidget(button)
        row.addStretch()
        row.addWidget(self.restart_button)
        if not embedded:
            close = QPushButton("Close")
            close.clicked.connect(self.accept)
            row.addWidget(close)
        layout.addLayout(row)
        self._selection_changed()

    def refresh(self) -> None:
        changes = self._changes
        self.controller.command(self.runtime.settings(),
                                done=lambda s: changes == self._changes and self._show(s))

    def _show(self, settings: Settings) -> None:
        self.saved = list(settings.mcp_servers)
        self.servers.clear()
        for server in self.saved:
            item = QListWidgetItem(server.name)
            item.setData(Qt.ItemDataRole.UserRole, server)
            item.setData(PREVIEW_ROLE, mcp_target(server))
            self.servers.addItem(item)
        self.empty.setVisible(not self.saved)
        notice = restart_notice(settings) if settings.restart_needed else None
        self.notice.setText(notice or "")
        self.notice.setVisible(notice is not None)
        self.restart_button.setVisible(settings.restart_needed)
        self._selection_changed()

    def _selected(self) -> McpServer | None:
        item = self.servers.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def _selection_changed(self) -> None:
        for button in (self.edit_button, self.remove_button):
            button.setEnabled(self._selected() is not None)

    async def save(self, servers: list[McpServer]) -> Settings:
        self._changes += 1
        return await self.runtime.update_settings(SettingsUpdate(mcp_servers=servers))

    def _add(self) -> None:
        ServerDialog(self, None).open()

    def _edit(self) -> None:
        if (server := self._selected()) is not None:
            ServerDialog(self, server).open()

    def _remove(self) -> None:
        if (server := self._selected()) is not None:
            rest = [s for s in self.saved if s.name != server.name]
            confirm(self, f"Remove the tool server “{server.name}”?",
                    lambda: self.controller.command(self.save(rest), done=self._show),
                    yes="Remove", danger=True,
                    details="Its tools are gone after the next restart, and the keys saved "
                            "for it are deleted.")


class ServerDialog(QDialog):
    """Add or edit one server; saved through the runtime, which checks it."""

    def __init__(self, parent: McpDialog, server: McpServer | None) -> None:
        super().__init__(parent)
        self.list, self.original = parent, server
        self.setWindowTitle("Edit tool server" if server else "Add tool server")
        self.setMinimumWidth(520)
        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 16)
        self.name = QLineEdit(server.name if server else "")
        self.name.setPlaceholderText("github")
        self.target = QLineEdit(mcp_target(server) if server else "")
        self.target.setPlaceholderText("npx -y @modelcontextprotocol/server-github, or a URL")
        self.variables = QPlainTextEdit(mcp_variables(server) if server else "")
        self.variables.setPlaceholderText("GITHUB_TOKEN=…")
        self.variables.setMaximumHeight(90)
        self.warning = text_label(MCP_WARNING, tone="warning")
        self.error = error_label()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.save_button = primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        form.addRow("Name", self.name)
        form.addRow("Command or URL", self.target)
        form.addRow("Variables", self.variables)
        form.addRow("", text_label(MCP_VARIABLES_HINT, selectable=False, role="small"))
        form.addRow(self.warning)
        form.addRow(self.error)
        form.addRow(buttons)

    def _save(self) -> None:
        try:
            server = mcp_server(self.name.text(), self.target.text(),
                                self.variables.toPlainText())
        except ValueError as e:
            say(self.error, str(e))
            return
        servers = [server if self.original and s.name == self.original.name else s
                   for s in self.list.saved]
        if self.original is None:
            servers.append(server)
        self.save_button.setEnabled(False)

        def saved(settings: Settings) -> None:
            self.accept()
            self.list._show(settings)

        def failed(error: Exception) -> None:
            self.save_button.setEnabled(True)
            say(self.error, user_message(error))

        self.list.controller.command(self.list.save(servers), done=saved, failed=failed)


KADEN, CHATS, AMBIENT = "Kaden", "Chats", "Ambient"  # the groups of Settings' pages


class SettingsDialog(QDialog):
    """All of Kaden's settings, in groups: the app's (applied at once), the chats', and
    Ambient's while it runs (`life`). Save sends only what changed, in both; loosening
    and a different Memory are confirmed first. Module settings wait for a restart, which
    Restart now starts."""

    def __init__(self, parent: QWidget, runtime: RuntimeAPI, controller: Controller,
                 settings: Settings, models: Sequence[ModelInfo], spent: float,
                 sessions: SubSessions | None = None, *, voice: VoiceMode | None = None,
                 suggest: tuple[bool, Callable[[bool], None]] | None = None,
                 mascot: MascotChoice | None = None,
                 appearance: theme.Appearance | None = None,
                 install: AddOnWork | None = None,
                 life: LifeSettings | None = None, in_life: bool = False) -> None:
        """`suggest`: whether a chat suggests the user's next message, and what sets it.
        `mascot`: the desktop mascot's packs and choice, which apply at once. `appearance`:
        the app's look, applied at once. `install`: the app's work on add-ons, where it
        can install them. `life`: Ambient's settings, while it runs. `in_life`: opened
        from Ambient's view, so at its pages."""
        super().__init__(parent)
        self.group = AMBIENT if in_life and life is not None else CHATS
        self.runtime, self.controller, self.settings = runtime, controller, settings
        self.sessions = sessions
        self.setWindowTitle("Settings")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setObjectName("settings")
        self.resize(900, 720)  # every group's pages in view

        self.startup_error = text_label(f"Kaden could not start: {settings.startup_error}")
        theme.mark(self.startup_error, "tone", "error")
        self.startup_error.setVisible(settings.startup_error is not None)
        self.modules = {kind: self._module_box(kind) for kind in MODULE_LABELS
                        if kind in settings.modules}
        self.modules["core"].currentIndexChanged.connect(self._core_changed)
        self.api_key = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self._key_needed()
        self.model = QComboBox()
        self.light = QComboBox()
        self.light.addItem("Same as the main model", None)
        for info in models:
            self.model.addItem(model_label(info), info.id)
            self.light.addItem(model_label(info), info.id)
        if self.model.findData(settings.model) < 0:
            self.model.insertItem(0, settings.model or "Provider's default", settings.model)
        self.model.setCurrentIndex(self.model.findData(settings.model))
        self.light.setCurrentIndex(max(0, self.light.findData(settings.maintenance_model)))
        self.has_models = bool(models)
        for box in (self.model, self.light):
            box.setEnabled(self.has_models)
        self.model_note = text_label("After the restart, the new provider starts with its first "
                                 "model.", selectable=False, role="small")
        self.model_note.hide()
        self.limit = QLineEdit("" if settings.budget.max_cost_usd is None
                               else f"{settings.budget.max_cost_usd:g}")
        self.limit.setPlaceholderText("No limit")
        self.child_limit = QLineEdit(f"{sessions.limit_usd:g}" if sessions is not None
                                     and sessions.limit_usd is not None else "")
        self.child_limit.setPlaceholderText("No limit")
        self.child_limit.setToolTip("What a sub-session may spend unless the agent gives it "
                                    "less. It is not part of your own limit.")
        self.permissions = QComboBox()
        for policy, label in PERMISSION_LABELS.items():
            self.permissions.addItem(label, policy)
        self.permissions.setCurrentIndex(self.permissions.findData(settings.permissions))
        self.instructions = QPlainTextEdit(settings.system_prompt)
        self.instructions.setPlaceholderText(
            "Your own instructions, added to Kaden's built-in guidance: who it is to you, "
            "how it should talk, what to keep in mind")
        self.instructions.setMinimumHeight(120)
        self.notice = text_label(restart_notice(settings) or "", selectable=False, tone="warning")
        self.notice.setVisible(restart_notice(settings) is not None)
        self.error = error_label()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.save_button = primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        self.restart_button = buttons.addButton("Restart now",
                                                QDialogButtonBox.ButtonRole.ActionRole)
        self.restart_button.clicked.connect(lambda: self._save(restart=True))

        self.memory = MemoryDialog(self, controller, embedded=True)
        self.servers = McpDialog(self, runtime, controller, embedded=True)
        self.voice_rows = VoiceRows(self, voice, controller,
                                    "Voice" if life is None else "Your chats' voice",
                                    "When you talk with Kaden.",
                                    natural=_addon_row(install, "voice-gpu"))
        self.life = (LifePages(self, life, voice, controller, install) if life is not None
                     else None)
        if self.life is not None:  # one provider and its recordings: both lists follow
            ours, theirs = self.voice_rows, self.life.voice_rows
            ours.after, theirs.after = theirs._show, ours._show
        # A guess at the user's next message after a reply in a chat (the window's setting).
        self.suggest = Switch()
        self.suggest.setEnabled(suggest is not None)
        if suggest is not None:
            self.suggest.setChecked(suggest[0])
            self.suggest.toggled.connect(suggest[1])
        self.mascot_rows = MascotRows(self, mascot, controller,
                                      lambda text: say(self.error, text))
        self.mascot, self.mascot_size = self.mascot_rows.choice, self.mascot_rows.size
        self.appearance_rows = AppearanceRows(appearance)
        chats: dict[str, QWidget] = {
            "General": _page(
                "General", self.startup_error,
                _setting("AI provider", "Which company's models Kaden uses.",
                         self.modules["core"]),
                _setting("API key", "Your key for that provider, kept in the system keychain.",
                         self.api_key),
                _setting("Model", "Writes the answers.", self.model),
                _setting("Model for memory upkeep", "Summarizes and saves memory; a cheaper "
                         "one is fine.", self.light),
                self.model_note,
                _setting(MODULE_LABELS["tools"], MODULE_HINTS["tools"], self.modules["tools"]),
                _setting("Suggest my next message", "After a reply in a chat, a guess in the "
                         "message box; Tab takes it. One small call to the memory upkeep "
                         "model each time.", self.suggest),
                text_label(AT_RESTART, selectable=False, role="small")),
            "Spending": _page(
                "Spending", _setting("Spending limit (US$)", f"Kaden stops when it reaches it. "
                         f"{dollars(spent)} spent so far.", self.limit),
                *((_setting("Limit per sub-session (US$)", "Empty for no limit. Not part "
                            "of your own limit.",
                            self.child_limit),) if sessions is not None else ())),
            "Permissions": _page(
                "Permissions", _setting("What the agent may do", "When it asks you before acting.",
                         self.permissions),
                _setting("Saved answers", "What you said always or never to, in every "
                         "conversation.", self._rules_box(settings), below=True)),
            "Instructions": _page(
                "Instructions", _setting("Instructions", "Your own instructions, added after "
                         "Kaden's built-in guidance in every conversation.", self.instructions,
                         below=True)),
        }
        self.tool_rows = ToolSettingRows(settings.tool_settings)
        if self.tool_rows.rows:
            chats["Tools"] = _page("Tools", *self.tool_rows.rows,
                                   text_label(AT_RESTART, selectable=False, role="small"))
        chats["Memory"], chats["Tool servers"] = self.memory, self.servers
        voices = (self.voice_rows.voice_row,
                  *((self.life.voice_rows.voice_row,) if self.life is not None else ()))
        app_rows = self.voice_rows.app_rows
        self.groups: dict[str, dict[str, QWidget]] = {
            KADEN: {"Appearance": _page("Appearance", *self.appearance_rows.rows),
                    "Voice": _page("Voice", *app_rows[:-1], *voices, app_rows[-1]),
                    "Mascot": _page("Mascot", *self.mascot_rows.rows)},
            CHATS: chats}
        if self.life is not None:
            self.groups[AMBIENT] = self.life.pages
        self.nav = QListWidget(objectName="settingsNav")
        self.nav.setFixedWidth(190)
        self.stack = QStackedWidget()
        self._rows: dict[tuple[str, str], int] = {}  # each page's row in the list
        for group, pages in self.groups.items():
            heading = QListWidgetItem(group.upper())
            heading.setFlags(Qt.ItemFlag.NoItemFlags)
            heading.setSizeHint(QSize(0, 30))
            font = heading.font()
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() * 0.85)
            heading.setFont(font)
            self.nav.addItem(heading)
            self.stack.addWidget(QWidget())  # a heading's: never shown
            for name, page in pages.items():
                item = QListWidgetItem(name)
                item.setSizeHint(QSize(0, 34))
                self._rows[group, name] = self.nav.count()
                self.nav.addItem(item)
                self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self._page_changed)
        self.show_page("General")

        header = DragArea(objectName="settingsHeader")
        top = QHBoxLayout(header)
        top.setContentsMargins(18, 10, 10, 10)
        top.addWidget(text_label("Settings", selectable=False, role="title"), 1)
        close = QToolButton(objectName="windowControl")
        close.setIcon(theme.icon("close", theme.current().muted))
        close.setToolTip("Close")
        close.setAccessibleName("Close")
        close.clicked.connect(self.reject)
        top.addWidget(close)
        footer = QHBoxLayout()
        footer.setContentsMargins(18, 8, 18, 14)
        notes = QVBoxLayout()
        notes.addWidget(self.notice)
        if self.life is not None:
            notes.addWidget(self.life.restart_notice)
            self.life.model.currentIndexChanged.connect(lambda _: self._show_restart())
            self.life.tool_rows.on_change(self._show_restart)
        notes.addWidget(self.error)
        footer.addLayout(notes, 1)
        footer.addWidget(buttons)
        body = QHBoxLayout()
        body.setContentsMargins(12, 0, 0, 0)
        body.setSpacing(12)
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(header)
        outer.addLayout(body, 1)
        outer.addLayout(footer)
        self._corners = RoundedCorners(self)
        _no_wheel_changes(self)
        self._show_restart()

    def show_page(self, name: str, group: str | None = None) -> None:
        """The page `name` of `group`; with none, of the group it opened in, else of the
        first group that has it."""
        groups = [group] if group is not None else [self.group, *self.groups]
        row = next(self._rows[g, name] for g in groups if (g, name) in self._rows)
        self.nav.setCurrentRow(row)

    def page_names(self) -> list[str]:
        """The list's lines, headings too."""
        return [self.nav.item(i).text() for i in range(self.nav.count())]

    def _page_changed(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        page = self.stack.currentWidget()
        lists = (self.memory, self.servers, *((self.life.memory,) if self.life else ()))
        if any(page is shown for shown in lists):  # read again each time it is shown
            page.refresh()

    def _chats_wait(self) -> bool:
        return self.settings.restart_needed or self.settings.startup_error is not None

    def _show_restart(self) -> None:
        life = self.life is not None and self.life.waits_for_restart()
        if self.life is not None:
            self.life.restart_notice.setVisible(life)
        self.restart_button.setVisible(self._chats_wait() or life)

    def _module_box(self, kind: str) -> QComboBox:
        choice = self.settings.modules[kind]
        box = QComboBox()
        for label, module_id in module_options(choice):
            box.addItem(label, module_id)
        if choice.chosen is None:
            box.insertItem(0, "Custom (from config.toml)", None)
        box.setCurrentIndex(max(0, box.findData(choice.chosen)))
        return box

    def _core_changed(self) -> None:
        switching = self.modules["core"].currentData() != self.settings.modules["core"].running
        self.model.setEnabled(not switching and self.has_models)
        self.light.setEnabled(not switching and self.has_models)
        self.model_note.setVisible(switching)
        self._key_needed()

    def _key_needed(self) -> None:
        needed = asks_for_key(self.settings.modules["core"], self.modules["core"].currentData())
        self.api_key.setEnabled(needed)
        self.api_key.setPlaceholderText("Leave empty to keep the current key" if needed
                                        else "Not needed")

    def form(self) -> SettingsForm:
        return SettingsForm(
            modules={kind: box.currentData() for kind, box in self.modules.items()},
            api_key=self.api_key.text(),
            model=self.model.currentData(),
            maintenance_model=self.light.currentData(),
            spending_limit=self.limit.text(),
            permissions=PermissionPolicy(self.permissions.currentData()),
            instructions=self.instructions.toPlainText(),
            permission_rules=self.answers.kept(),
            tool_settings=self.tool_rows.values(),
        )

    def _rules_box(self, settings: Settings) -> QWidget:
        self.answers = SavedAnswers(settings.permission_rules)
        self.rules, self.remove_rule = self.answers.rules, self.answers.remove
        return self.answers

    def _save(self, *, restart: bool = False) -> None:
        try:
            update = settings_update(self.settings, self.form())
            child_limit = self._child_limit()
        except ValueError as e:
            say(self.error, str(e))
            return
        try:
            life = self.life.change() if self.life is not None else None
        except ValueError as e:
            self.show_page("General", AMBIENT)  # where the amount is
            say(self.error, str(e))
            return
        if (update == SettingsUpdate() and child_limit is UNCHANGED
                and (life is None or life.empty) and not restart):
            self.accept()
            return
        reasons = loosening(self.settings, update)
        if (self.sessions is not None and child_limit is not UNCHANGED
                and raises_limit(self.sessions.limit_usd, child_limit)):
            reasons.append("raises the limit per sub-session" if child_limit is not None
                           else "removes the limit per sub-session")
        if self.life is not None and life is not None:
            reasons += self.life.loosening(life)
        if reasons:
            confirm(self, "Save these changes?",
                    lambda: self._apply(update, restart, child_limit, life),
                    yes="Save", details="This change " + " and ".join(reasons) + ".")
        else:
            self._apply(update, restart, child_limit, life)

    def _child_limit(self) -> Any:
        """The new limit per sub-session (None: no limit), UNCHANGED when it is as it was."""
        if self.sessions is None:
            return UNCHANGED
        text = self.child_limit.text().strip().lstrip("$")
        try:
            usd = float(text) if text else None
        except ValueError:
            raise ValueError("Write the limit per sub-session as a number of dollars, or "
                             "leave it empty for no limit.") from None
        if usd is not None and usd <= 0:
            raise ValueError("The limit per sub-session must be more than $0; leave it "
                             "empty for no limit.")
        return UNCHANGED if usd == self.sessions.limit_usd else usd

    def _apply(self, update: SettingsUpdate, restart: bool,
               child_limit: Any = UNCHANGED, life: LifeChange | None = None) -> None:
        """The chats' change, then the life's; Restart now restarts what waits."""
        self.save_button.setEnabled(False)
        self.error.hide()
        restart_life = restart and self.life is not None and self.life.waits_for_restart()
        restart_chats = restart and (self._chats_wait() or needs_restart(update))

        async def apply() -> Settings:
            settings = self.settings
            if child_limit is not UNCHANGED and self.sessions is not None:
                await self.sessions.set_limit(child_limit)
            if update != SettingsUpdate():
                settings = self.settings = await self.runtime.update_settings(update)
            if self.life is not None and life is not None and (
                    not life.empty or restart_life):
                await self.life.life.saved(life, restart_life)
            if restart_chats:
                await self.runtime.restart()
            return settings

        def failed(error: Exception) -> None:
            self.save_button.setEnabled(True)
            say(self.error, user_message(error))
            # The chats' change may be sent already, and wait for a restart.
            notice = restart_notice(self.settings)
            self.notice.setText(notice or "")
            self.notice.setVisible(notice is not None)
            self._show_restart()

        def saved(settings: Settings) -> None:
            self.accept()
            if not restart_chats and needs_restart(update) and (notice := restart_notice(settings)):
                confirm(self.parentWidget(), "Restart Kaden now?",
                        lambda: self.controller.command(self.runtime.restart()),
                        yes="Restart now", details=notice)

        self.controller.command(apply(), done=saved, failed=failed)
