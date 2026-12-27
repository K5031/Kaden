"""Air's settings: every page in one window, where the box shows nothing. Ambient (who
they are, model, daily amount), Permissions, Provider, Voice, Mascot and Kaden (which
frontend opens). Voice and Mascot apply at once; the rest on Save.

Dialogs use open() and signals, never exec(): exec() would run a nested event loop inside
the qasync loop that also runs the runtime."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from kaden.api import (
    ModuleChoice,
    PermissionPolicy,
    PermissionRule,
    RuntimeAPI,
    Settings,
    SettingsUpdate,
)
from kaden.frontends.air.box import ACTIONS
from kaden.frontends.common import (
    PERMISSION_LABELS,
    asks_for_key,
    loosening,
    model_label,
    module_options,
    needs_restart,
    raises_limit,
)
from kaden.frontends.mascot import MAX_SIZE, MIN_SIZE, MascotChoice
from kaden.frontends.viewmodel import user_message
from kaden.frontends.voice.mode import VoiceMode

PAGES = ("Ambient", "Permissions", "Provider", "Voice", "Mascot", "Keys", "Kaden")
SAME_MODEL = "Same as Kaden's"


@dataclass
class KeyChoice:
    """What the settings show and change of the keys: the box's (`keys`, ACTIONS to their
    keys as text, changed with `set_key`) and the global one, which the desktop keeps
    (`global_key`, "" while it has none; None where there is none to have), changed in
    the desktop's own dialog (`change_global`; None where the desktop has no such
    dialog)."""

    keys: dict[str, str]
    set_key: Callable[[str, str], None]
    global_key: str | None
    change_global: Callable[[], None] | None


@dataclass
class BoxChoice:
    """What the settings show and change of the box: whether it stays above other windows
    (`set_on_top` applies it at once)."""

    on_top: bool
    set_on_top: Callable[[bool], None]


class LifeLike(Protocol):
    """What the settings read and change of Ambient (frontends.life.Life)."""

    name: str
    about: str
    daily_usd: float | None
    model: str | None

    @property
    def running(self) -> bool: ...
    @property
    def runtime(self) -> RuntimeAPI: ...
    @property
    def model_waits(self) -> bool: ...
    async def set_identity(self, name: str, about: str) -> None: ...
    async def set_daily_usd(self, usd: float | None) -> None: ...
    async def set_model(self, model: str | None) -> None: ...
    async def restart(self) -> None: ...


@dataclass(frozen=True)
class Read:
    """What the window shows, read before it opens."""

    settings: Settings
    models: Sequence[tuple[str, str]]  # (label, id)
    life: Settings | None = None  # Ambient's own (its saved answers); None: not running


async def read(runtime: RuntimeAPI, life: LifeLike | None = None) -> Read:
    settings = await runtime.settings()
    try:
        models = [(model_label(m), m.id) for m in await runtime.list_models()]
    except Exception:  # noqa: BLE001 - no key yet: no list, the rest still opens
        models = []
    life_settings = None
    if life is not None and life.running:
        try:
            life_settings = await life.runtime.settings()
        except Exception:  # noqa: BLE001 - its process is wedged or gone: the rest opens
            life_settings = None
    return Read(settings, models, life_settings)


def confirm(parent: QWidget, text: str, details: str, agree: str) -> asyncio.Future[bool]:
    answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    box = QMessageBox(QMessageBox.Icon.NoIcon, "Kaden", text, parent=parent)
    box.setInformativeText(details)
    box.setDefaultButton(box.addButton(QMessageBox.StandardButton.Cancel))
    yes = box.addButton(agree, QMessageBox.ButtonRole.AcceptRole)
    box.finished.connect(lambda _: answer.done() or answer.set_result(box.clickedButton() is yes))
    box.open()
    return answer


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("airHint")
    label.setWordWrap(True)
    return label


def _page(title: str, *rows: QWidget | QFormLayout) -> QScrollArea:
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(40, 32, 40, 32)
    layout.setSpacing(18)
    heading = QLabel(title)
    heading.setObjectName("airHeading")
    layout.addWidget(heading)
    for row in rows:
        if isinstance(row, QFormLayout):
            layout.addLayout(row)
        else:
            layout.addWidget(row)
    layout.addStretch()
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(body)
    return area


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setHorizontalSpacing(28)
    form.setVerticalSpacing(16)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    return form


def _choose(box: QComboBox, value: Any) -> None:
    index = box.findData(value)
    box.setCurrentIndex(max(index, 0))


class SettingsWindow(QDialog):
    """Opened with what `read` gave; `ask` puts a question to the user (it is
    `confirm` but for tests). Save sends what changed; Restart now shows while a change
    waits for one."""

    def __init__(self, runtime: RuntimeAPI, life: LifeLike, shown: Read, *,
                 voice: VoiceMode | None = None, mascot: MascotChoice | None = None,
                 keys: KeyChoice | None = None, box: BoxChoice | None = None,
                 ask: Callable[[str, str, str], Awaitable[bool]] | None = None) -> None:
        super().__init__(None)
        self.setObjectName("airSettings")
        self.setWindowTitle("Kaden settings")
        self.resize(820, 600)
        self.runtime, self.life, self.shown = runtime, life, shown
        self.voice, self.mascot, self.keys, self.box = voice, mascot, keys, box
        self._ask = ask or (lambda text, details, agree: confirm(self, text, details, agree))
        # Ambient's saved answers: its own, kept in its folder.
        self._rules: list[PermissionRule] = list(
            shown.life.permission_rules if shown.life is not None else ())
        self._life_restart = False  # a change applies to Ambient when it starts again
        self.task: asyncio.Task[None] | None = None  # the save under way

        self.pages = QListWidget()
        self.pages.setObjectName("airPages")
        self.pages.setFixedWidth(190)
        self.stack = QStackedWidget()
        for name, page in (("Ambient", self._ambient()), ("Permissions", self._permissions()),
                           ("Provider", self._provider()), ("Voice", self._voice()),
                           ("Mascot", self._mascot()), ("Keys", self._keys()),
                           ("Kaden", self._kaden())):
            self.pages.addItem(name)
            self.stack.addWidget(page)
        self._modules_shown = {"core": self.core.currentData(),
                               "frontend": self.frontend.currentData()}
        self.pages.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.pages.setCurrentRow(0)

        self.error = QLabel()
        self.error.setObjectName("airError")
        self.error.setWordWrap(True)
        self.error.hide()
        self.save_button = QPushButton("Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(lambda: self._start_save())
        self.restart_button = QPushButton("Restart now")
        self.restart_button.clicked.connect(lambda: self._start_restart())
        self.restart_button.setVisible(shown.settings.restart_needed or life.model_waits)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        footer = QHBoxLayout()
        footer.setContentsMargins(40, 12, 40, 20)
        footer.addWidget(self.error, 1)
        footer.addStretch()
        for button in (self.restart_button, close, self.save_button):
            footer.addWidget(button)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(self.stack, 1)
        right.addLayout(footer)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.pages)
        layout.addLayout(right, 1)

    def show_page(self, name: str) -> None:
        self.pages.setCurrentRow(PAGES.index(name))

    # ── pages ─────────────────────────────────────────────────────────────

    def _ambient(self) -> QScrollArea:
        life = self.life
        self.name = QLineEdit(life.name)
        self.about = QPlainTextEdit(life.about)
        self.about.setPlaceholderText("Who they are, in your words. Empty: theirs to decide.")
        self.about.setFixedHeight(120)
        self.life_model = QComboBox()
        self.life_model.addItem(SAME_MODEL, None)
        for label, model_id in self.shown.models:
            self.life_model.addItem(label, model_id)
        if life.model is not None and self.life_model.findData(life.model) < 0:
            self.life_model.addItem(life.model, life.model)
        _choose(self.life_model, life.model)
        self.daily = QDoubleSpinBox()
        self.daily.setRange(0, 1000)
        self.daily.setDecimals(2)
        self.daily.setPrefix("$")
        self.daily.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.daily.setSpecialValueText("No limit")
        self.daily.setValue(life.daily_usd or 0)
        form = _form()
        form.addRow("Name", self.name)
        form.addRow("Who they are", self.about)
        form.addRow("Model", self.life_model)
        form.addRow("Daily amount", self.daily)
        return _page("Ambient", form, _hint(
            "What their own time may cost a day; talking with you is not counted. "
            "A model change applies when Ambient starts again."))

    def _permissions(self) -> QScrollArea:
        self.permissions = QComboBox()
        for policy in PermissionPolicy:
            self.permissions.addItem(PERMISSION_LABELS[policy], policy)
        _choose(self.permissions, self.shown.settings.permissions)
        self.rules = QListWidget()
        self.rules.setFixedHeight(160)
        self._show_rules()
        forget = QPushButton("Forget the chosen answer")
        forget.clicked.connect(self._forget_rule)
        forget.setEnabled(self.shown.life is not None)
        row = QWidget()
        buttons = QHBoxLayout(row)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(forget)
        buttons.addStretch()
        form = _form()
        form.addRow("What they may do", self.permissions)
        return _page("Permissions", form, _hint(
            "Applies to Ambient when it starts again. Loosening it asks first."),
            QLabel("Saved answers"), self.rules, row)

    def _show_rules(self) -> None:
        self.rules.clear()
        for rule in self._rules:
            self.rules.addItem(str(rule))
        if self.shown.life is None:
            self.rules.addItem("Ambient is not running.")
        elif not self._rules:
            self.rules.addItem("None yet: answer Always or Never to keep one.")

    def _forget_rule(self) -> None:
        row = self.rules.currentRow()
        if 0 <= row < len(self._rules):
            del self._rules[row]
            self._show_rules()

    def _provider(self) -> QScrollArea:
        settings = self.shown.settings
        self.core = QComboBox()
        core = settings.modules.get("core")
        if core is not None:
            for label, module_id in module_options(core):
                self.core.addItem(label, module_id)
            _choose(self.core, core.chosen)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("Unchanged")
        self.model = QComboBox()
        for label, model_id in self.shown.models:
            self.model.addItem(label, model_id)
        if settings.model is not None and self.model.findData(settings.model) < 0:
            self.model.addItem(settings.model, settings.model)
        _choose(self.model, settings.model)
        form = _form()
        if core is not None:
            self.core.currentIndexChanged.connect(lambda: self._key_needed(core))
            self._key_needed(core)
        form.addRow("AI provider", self.core)
        form.addRow("API key", self.api_key)
        form.addRow("Model", self.model)
        error = _hint(f"Kaden could not start its modules: {settings.startup_error}"
                      if settings.startup_error else "")
        error.setVisible(bool(settings.startup_error))
        return _page("Provider", form, error, _hint(
            "The provider and the key apply after a restart. The model is Ambient's while "
            "it has none of its own, from its next start. The key is kept in your "
            "system's keychain."))

    def _key_needed(self, core: ModuleChoice) -> None:
        needed = asks_for_key(core, self.core.currentData())
        self.api_key.setEnabled(needed)
        self.api_key.setPlaceholderText("Unchanged" if needed else "Not needed")

    def _voice(self) -> QScrollArea:
        voice = self.voice
        if voice is None:
            return _page("Voice", _hint("Voice is not available here."))
        self.speaking = QCheckBox("Read replies aloud")
        self.speaking.setChecked(voice.speaking)
        self.speaking.toggled.connect(lambda on: on != voice.speaking and voice.toggle_speaker())
        self.listening = QCheckBox("Listen: talk instead of typing")
        self.listening.setChecked(voice.listening)
        self.listening.toggled.connect(
            lambda on: on != voice.listening and voice.toggle_microphone())
        self.provider = QComboBox()
        for name in voice.providers():
            self.provider.addItem(name, name)
        _choose(self.provider, voice.provider)
        self.voice_name = QComboBox()
        self._fill_voices()
        self.provider.currentIndexChanged.connect(
            lambda: (voice.set_provider(self.provider.currentData()), self._fill_voices()))
        self.voice_name.activated.connect(
            lambda: voice.set_voice(self.voice_name.currentData()))
        form = _form()
        form.addRow("Voice provider", self.provider)
        form.addRow("Voice", self.voice_name)
        return _page("Voice", self.speaking, self.listening, form, _hint(
            "Speech runs on this computer. Its models are downloaded the first time, and "
            "freed again while voice is off."))

    def _fill_voices(self) -> None:
        assert self.voice is not None
        self.voice_name.clear()
        for name in self.voice.voices():
            self.voice_name.addItem(name, name)
        _choose(self.voice_name, self.voice.voice)

    def _mascot(self) -> QScrollArea:
        choice = self.mascot
        if choice is None:
            return _page("Mascot", _hint("The mascot is not available here."))
        self.pack = QComboBox()
        self.pack.addItem("None", None)
        for name in choice.packs:
            self.pack.addItem(name, name)
        _choose(self.pack, choice.chosen)
        self.pack.activated.connect(lambda: choice.choose(self.pack.currentData()))
        size = QSpinBox()
        size.setRange(MIN_SIZE, MAX_SIZE)
        size.setSuffix(" px")
        size.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        size.setValue(choice.size)
        size.valueChanged.connect(choice.resize)
        says = QCheckBox("Show what they say beside it")
        says.setChecked(choice.says)
        says.toggled.connect(choice.set_says)
        on_top = QCheckBox("Keep it above other windows")
        on_top.setChecked(choice.on_top)
        on_top.toggled.connect(choice.set_on_top)
        add = QPushButton("Add a mascot from a folder…")
        add.clicked.connect(self._import_pack)
        form = _form()
        form.addRow("Mascot", self.pack)
        form.addRow("Height", size)
        return _page("Mascot", form, says, on_top, add, _hint(
            "A mascot is a folder of pictures: idle.png, and thinking.png, working.png "
            "and the others where it has them."))

    def _import_pack(self) -> None:
        assert self.mascot is not None
        choice = self.mascot
        dialog = QFileDialog(self, "A mascot's folder")
        dialog.setFileMode(QFileDialog.FileMode.Directory)

        async def imported(folder: str) -> None:
            try:
                name = await choice.import_folder(Path(folder))
            except (OSError, ValueError) as e:
                self._show_error(str(e))
                return
            if self.pack.findData(name) < 0:
                self.pack.addItem(name, name)
            _choose(self.pack, name)
            choice.choose(name)
        def selected(folder: str) -> None:
            self.task = asyncio.create_task(imported(folder))
        dialog.fileSelected.connect(selected)
        dialog.open()

    def _keys(self) -> QScrollArea:
        choice = self.keys
        self.key_edits: dict[str, QKeySequenceEdit] = {}
        self.global_key = QLabel()
        self.change_global = QPushButton("Change…")
        self.change_global.clicked.connect(
            lambda: choice and choice.change_global and choice.change_global())
        if choice is None:
            return _page("Keys", _hint("Keys are set while Kaden runs."))
        self.show_global_key(choice.global_key)
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(self.global_key, 1)
        row.addWidget(self.change_global)
        showing = QWidget()
        showing.setLayout(row)
        form = _form()
        form.addRow("Show or hide, anywhere", showing)
        for action, label in ACTIONS.items():
            edit = self.key_edits[action] = QKeySequenceEdit(QKeySequence(choice.keys[action]))
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            def apply(action: str = action, edit: QKeySequenceEdit = edit) -> None:
                choice.set_key(action, edit.keySequence().toString(
                    QKeySequence.SequenceFormat.PortableText))
            edit.editingFinished.connect(apply)
            # Cleared (its button) ends no editing: applied as it changes to none.
            edit.keySequenceChanged.connect(lambda key, apply=apply: key.isEmpty() and apply())
            form.addRow(label, edit)
        return _page("Keys", form, _hint(
            "The keys in the box apply at once. The key that shows or hides Kaden anywhere, "
            "even in a game, belongs to your desktop: Change… opens its dialog."))

    def show_global_key(self, key: str | None) -> None:
        """The global key as the desktop has it now (KeyChoice.global_key)."""
        self.global_key.setWordWrap(key is None)
        if key is None:
            self.global_key.setText(
                "No global shortcut: your desktop does not offer one, or it was not "
                "allowed. Bind the command kaden-desktop to a key in your desktop's "
                "settings instead.")
        else:
            self.global_key.setText(key or "Not set")
        self.change_global.setVisible(
            key is not None and self.keys is not None and self.keys.change_global is not None)

    def _kaden(self) -> QScrollArea:
        self.frontend = QComboBox()
        frontend = self.shown.settings.modules.get("frontend")
        for module in frontend.installed if frontend is not None else ():
            if module.kind == "window":  # a terminal one is not opened by the launchers
                self.frontend.addItem(module.name, module.id)
        _choose(self.frontend, frontend.chosen if frontend is not None else None)
        form = _form()
        form.addRow("Opens as", self.frontend)
        self.box_on_top = QCheckBox("Keep the box above other windows")
        if self.box is not None:
            self.box_on_top.setChecked(self.box.on_top)
            self.box_on_top.toggled.connect(self.box.set_on_top)
        else:
            self.box_on_top.hide()
        return _page("Kaden", form, self.box_on_top, _hint(
            "The desktop app has your work chats beside Ambient. The change applies "
            "after a restart."))

    # ── saving ────────────────────────────────────────────────────────────

    def update(self) -> SettingsUpdate:
        """What Save sends to Kaden's runtime: only what changed."""
        settings = self.shown.settings
        modules = {kind: box.currentData()
                   for kind, box in (("core", self.core), ("frontend", self.frontend))
                   if box.currentData() is not None
                   and box.currentData() != self._modules_shown.get(kind)}
        permissions = PermissionPolicy(self.permissions.currentData())
        model = self.model.currentData()
        return SettingsUpdate(
            modules=modules or None,
            api_key=self.api_key.text().strip() or None,
            model=model if model is not None and model != settings.model else None,
            permissions=permissions if permissions != settings.permissions else None)

    def life_update(self) -> SettingsUpdate:
        """What Save sends to Ambient's own process: its saved answers, when changed."""
        life = self.shown.life
        if life is None or tuple(self._rules) == tuple(life.permission_rules):
            return SettingsUpdate()
        return SettingsUpdate(permission_rules=tuple(self._rules))

    def _start_save(self) -> None:
        self.save_button.setEnabled(False)
        self.task = asyncio.create_task(self.save())

    async def save(self) -> bool:
        """Sends what changed, once the user agreed to what loosens; whether it was."""
        self.error.hide()
        try:
            update, life_update = self.update(), self.life_update()
            daily = self.daily.value() or None
            reasons = loosening(self.shown.settings, update)
            if self.shown.life is not None:
                reasons += loosening(self.shown.life, life_update)
            if raises_limit(self.life.daily_usd, daily):
                reasons.append("raises what Ambient's own time may cost a day")
            if reasons and not await self._ask(
                    "Loosen these settings?", "This change " + "; ".join(reasons) + ".",
                    "Loosen"):
                return False
            if update != SettingsUpdate():
                await self.runtime.update_settings(update)
            life = self.life
            if life_update != SettingsUpdate():
                await life.runtime.update_settings(life_update)
            if (self.name.text().strip() or life.name, self.about.toPlainText().strip()) != (
                    life.name, life.about):
                await life.set_identity(self.name.text(), self.about.toPlainText())
            if daily != life.daily_usd:
                await life.set_daily_usd(daily)
            if self.life_model.currentData() != life.model:
                await life.set_model(self.life_model.currentData())
            # What Ambient takes from Kaden's settings when it starts: the level, and the
            # model while it has none of its own.
            if update.permissions is not None or (update.model is not None
                                                  and life.model is None):
                self._life_restart = True
            self.shown = await read(self.runtime, life)
            self._modules_shown.update(update.modules or {})
            self.api_key.clear()
            self.restart_button.setVisible(
                needs_restart(update) or self.shown.settings.restart_needed
                or life.model_waits or self._life_restart)
            return True
        except Exception as e:  # noqa: BLE001 - shown; Save can be pressed again
            self._show_error(user_message(e))
            return False
        finally:
            self.save_button.setEnabled(True)

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _start_restart(self) -> None:
        self.restart_button.setEnabled(False)
        self.task = asyncio.create_task(self.restart())

    async def restart(self) -> None:
        """Ambient's process, when its change waits for it; then Kaden, when a module
        change does (the frontend's run returns, and the launcher starts it again)."""
        try:
            if self.life.running and (self.life.model_waits or self._life_restart):
                await self.life.restart()
                self._life_restart = False
            if self.shown.settings.restart_needed:
                await self.runtime.restart()
            self.restart_button.hide()
        except Exception as e:  # noqa: BLE001 - shown
            self._show_error(user_message(e))
        finally:
            self.restart_button.setEnabled(True)
