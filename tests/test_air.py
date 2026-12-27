"""Air, the minimal frontend: one input box for Ambient, whose replies fade."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from kaden.api import PermissionPolicy
from kaden.frontends.air.box import TEXT_HEIGHT, Box, reading_time
from kaden.frontends.viewmodel import AssistantItem, Controller, ConversationModel
from tests.conftest import Harness, eventually, skip_windows_on_mac_ci
from tests.fakes.core import Step, call

# Never on the real display: Air there would bind its shortcut in the user's desktop.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    skip_windows_on_mac_ci()
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture(autouse=True)
def _close_windows() -> Iterator[None]:
    yield
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


async def open_box(h: Harness) -> tuple[Box, Controller]:
    controller = Controller(h.runtime, ConversationModel())
    box = Box(controller)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    box.show()
    return box, controller


async def shown(predicate, timeout: float = 5.0):
    """`eventually`, with Qt's own events run meanwhile: its timers and animations."""
    def check():
        QApplication.processEvents()
        return predicate()
    return await eventually(check, timeout)


def buttons(box: Box) -> list[str]:
    return [b.text() for b in box.prompt.findChildren(QPushButton) if b.isVisibleTo(box)]


def click(box: Box, text: str) -> None:
    [button] = [b for b in box.prompt.findChildren(QPushButton) if b.text() == text]
    button.click()


def test_a_reply_stays_as_long_as_it_takes_to_read():
    assert reading_time("Hi!") == pytest.approx(4 + 1 / 15)
    assert reading_time(" ".join(["word"] * 150)) == pytest.approx(14)


async def test_a_message_goes_from_the_box_and_the_reply_shows_under_it(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Good to see you."))
    await h.start()
    box, _ = await open_box(h)
    assert not box.reply.isVisibleTo(box)  # nothing but the box while nothing happens
    QTest.keyClicks(box.input, "hello")
    QTest.keyClick(box.input, Qt.Key.Key_Return)
    assert box.input.text() == ""
    await shown(lambda: box.reply.isVisibleTo(box))
    assert box.reply.toPlainText() == "Good to see you."
    assert "hello" in str(h.core.requests[0].messages[-1])


async def test_a_reply_fades_and_then_nothing_runs(make, qapp, monkeypatch):
    monkeypatch.setattr("kaden.frontends.air.box.reading_time", lambda text: 0.05)
    monkeypatch.setattr("kaden.frontends.air.box.FADE_MS", 50)
    h: Harness = await make()
    h.core.add(Step(text="Bye."))
    await h.start()
    box, controller = await open_box(h)
    controller.send("hello")
    await shown(lambda: box.reply.isVisibleTo(box))
    await shown(lambda: not box.reply.isVisibleTo(box), timeout=3)
    assert not box.idle_work()  # no timer or animation left while idle


async def test_the_pointer_on_a_reply_holds_it(make, qapp, monkeypatch):
    monkeypatch.setattr("kaden.frontends.air.box.reading_time", lambda text: 0.05)
    h: Harness = await make()
    h.core.add(Step(text="Read me."))
    await h.start()
    box, controller = await open_box(h)
    controller.send("hello")
    await shown(lambda: box.reply.isVisibleTo(box))
    at = QPointF(5, 5)
    QApplication.sendEvent(box.reply, QEnterEvent(at, at, at))
    for _ in range(30):
        await asyncio.sleep(0.01)
        QApplication.processEvents()
    assert box.reply.isVisibleTo(box) and box.opacity() == 1.0


async def test_a_permission_waits_under_the_box_until_answered(make, qapp):
    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.tools.instant("write", read_only=False)
    h.core.add(Step(calls=[call("write")]), Step(text="done"))
    await h.start()
    box, controller = await open_box(h)
    controller.send("write it")
    await shown(lambda: box.prompt.isVisibleTo(box))
    assert buttons(box) == ["Allow", "Always", "Deny"]
    click(box, "Allow")
    await shown(lambda: not box.prompt.isVisibleTo(box) and not controller.model.busy)
    await shown(lambda: box.reply.toPlainText() == "done")


async def test_a_question_is_answered_with_its_options(make, qapp):
    h: Harness = await make()
    question = {"questions": [{"question": "Tea or coffee?", "header": "Drink",
                               "multiSelect": False,
                               "options": [{"label": "Tea", "description": ""},
                                           {"label": "Coffee", "description": ""}]}]}
    h.core.add(Step(calls=[call("AskUserQuestion", question)]), Step(text="Tea it is."))
    await h.start()
    box, controller = await open_box(h)
    controller.send("ask me")
    await shown(lambda: box.prompt.isVisibleTo(box))
    assert "Tea or coffee?" in box.prompt_text.text()
    assert buttons(box) == ["Tea", "Coffee"]
    click(box, "Tea")
    await shown(lambda: box.reply.toPlainText() == "Tea it is.")
    assert 'Tea' in h.core.requests[-1].messages[-1].blocks[0].content


async def test_escape_hides_the_box_and_the_hotkey_brings_it_back(make, qapp):
    h: Harness = await make()
    await h.start()
    box, _ = await open_box(h)
    QTest.keyClick(box.input, Qt.Key.Key_Escape)
    assert not box.isVisible()
    box.toggle()
    assert box.isVisible()


async def test_a_reply_shows_as_it_is_written_and_fades_only_once_complete(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Hello there, friend.", chunks=3, hang=True))
    await h.start()
    box, controller = await open_box(h)
    controller.send("hi")
    await shown(lambda: box.reply.toPlainText() == "Hello there, friend.")
    assert box.reply.isVisibleTo(box)
    assert not box.idle_work()  # no fade timer while it is still being written


async def test_a_long_reply_scrolls_within_the_box_as_it_is_written(make, qapp):
    h: Harness = await make()
    words = " ".join(f"word{n}" for n in range(3000))
    h.core.add(Step(text=words, chunks=300, hang=True))
    await h.start()
    box, controller = await open_box(h)
    controller.send("tell me everything")
    sizes = set()
    for _ in range(1000):
        if box.reply.toPlainText() == words:
            break
        await asyncio.sleep(0.005)
        QApplication.processEvents()
        sizes.add(box.height())
    assert box.reply.toPlainText() == words
    assert max(sizes) <= TEXT_HEIGHT + 120  # the box stops growing: no resize per piece
    bar = box.reply.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == bar.maximum()  # following the newest


async def test_a_stopped_reply_fades_with_what_was_written(make, qapp, monkeypatch):
    monkeypatch.setattr("kaden.frontends.air.box.reading_time", lambda text: 0.05)
    monkeypatch.setattr("kaden.frontends.air.box.FADE_MS", 50)
    h: Harness = await make()
    h.core.add(Step(text="Half a", hang=True))
    await h.start()
    box, controller = await open_box(h)
    controller.send("hi")
    await shown(lambda: box.reply.toPlainText() == "Half a")
    controller.stop()
    await shown(lambda: not box.reply.isVisibleTo(box), timeout=3)


async def test_a_reply_written_while_the_box_is_hidden_is_not_laid_out_again_each_piece(
        make, qapp):
    h: Harness = await make()
    words = " ".join(f"word{n}" for n in range(200))
    h.core.add(Step(text=words, chunks=20, hang=True))
    await h.start()
    box, controller = await open_box(h)
    box.hide()  # in a game
    clears = []
    clear = box.reply.clear
    box.reply.clear = lambda: (clears.append(True), clear())
    controller.send("tell me")
    await shown(lambda: box.reply.toPlainText() == words)
    assert len(clears) <= 1


async def test_a_reply_stopped_while_the_box_is_hidden_still_fades(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Half a", hang=True))
    await h.start()
    box, controller = await open_box(h)
    box.hide()
    controller.send("hi")
    await shown(lambda: box.reply.toPlainText() == "Half a")
    controller.stop()
    await shown(lambda: box.idle_work())  # its fade is timed


def test_a_retried_reply_goes_from_the_box(qapp):
    from kaden.frontends.viewmodel import Inserted, Removed

    box = Box(name="Ahri")
    box.controller = FakeController()
    item = AssistantItem(text="A first try")
    box.controller.model.items.append(item)
    box._changed(Inserted(0, item))
    assert box.reply.isVisibleTo(box)
    box.controller.model.items.remove(item)
    box._changed(Removed(item))  # the model is asked again
    assert not box.reply.isVisibleTo(box)


def test_thinking_does_not_redraw_the_open_history(qapp):
    from kaden.frontends.viewmodel import Inserted, Updated, UserItem

    box = Box(name="Ahri")
    box.controller = FakeController([UserItem("hi")])
    box.show()
    box._unfold()
    rebuilds = []
    set_html = box.history.setHtml
    box.history.setHtml = lambda html: (rebuilds.append(html), set_html(html))
    thinking = AssistantItem(reasoning="hmm")
    box.controller.model.items.append(thinking)
    box._changed(Inserted(1, thinking))
    for _ in range(5):
        thinking.reasoning += " more"
        box._changed(Updated(thinking))
    assert rebuilds == []


class FakeController:
    def __init__(self, items=None) -> None:
        self.model = ConversationModel()
        self.model.items.extend(items or ())
        self.listeners = []


def ctrl_h(box: Box) -> None:
    QTest.keyClick(box.input, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)


async def test_ctrl_h_unfolds_the_conversation_and_folds_it_back(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Good to see you."))
    await h.start()
    box, controller = await open_box(h)
    controller.send("hello")
    await shown(lambda: box.reply.isVisibleTo(box))
    assert not box.history.isVisibleTo(box)  # folded until asked for
    ctrl_h(box)
    assert box.history.isVisibleTo(box)
    assert not box.reply.isVisibleTo(box)  # the reply is in it, not twice
    text = box.history.toPlainText()
    assert text.index("hello") < text.index("Good to see you.")
    ctrl_h(box)
    assert not box.history.isVisibleTo(box)


async def test_escape_folds_the_history_before_it_hides_the_box(make, qapp):
    h: Harness = await make()
    await h.start()
    box, _ = await open_box(h)
    ctrl_h(box)
    QTest.keyClick(box.input, Qt.Key.Key_Escape)
    assert box.isVisible() and not box.history.isVisibleTo(box)
    QTest.keyClick(box.input, Qt.Key.Key_Escape)
    assert not box.isVisible()


async def test_hiding_the_box_folds_the_history(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="First."), Step(text="Second."))
    await h.start()
    box, controller = await open_box(h)
    controller.send("one")
    await shown(lambda: box.reply.toPlainText() == "First.")
    ctrl_h(box)
    box.hide()  # the hotkey, or closing it
    assert not box.history.isVisibleTo(box) and box.history.document().isEmpty()
    controller.send("two")
    await shown(lambda: box.reply.toPlainText() == "Second.")
    box.show()
    assert not box.history.isVisibleTo(box)
    ctrl_h(box)
    assert "Second." in box.history.toPlainText()


async def test_the_history_folds_when_the_conversation_goes(make, qapp):
    h: Harness = await make()
    await h.start()
    box, _ = await open_box(h)
    ctrl_h(box)
    box.detach("Not running.")
    assert not box.history.isVisibleTo(box)
    ctrl_h(box)  # nothing to show
    assert not box.history.isVisibleTo(box)


async def test_while_the_history_is_open_a_reply_joins_it_instead_of_fading(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Still here."))
    await h.start()
    box, controller = await open_box(h)
    ctrl_h(box)
    controller.send("are you there")
    await shown(lambda: "Still here." in box.history.toPlainText())
    assert "are you there" in box.history.toPlainText()
    assert not box.reply.isVisibleTo(box) and not box.idle_work()


async def test_the_open_history_grows_as_a_reply_is_written(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="First."), Step(text="Being written now.", chunks=3, hang=True))
    await h.start()
    box, controller = await open_box(h)
    controller.send("one")
    await shown(lambda: box.reply.toPlainText() == "First.")
    ctrl_h(box)
    rebuilds = []
    monkeypatch_html = box.history.setHtml
    box.history.setHtml = lambda html: (rebuilds.append(html), monkeypatch_html(html))
    controller.send("two")
    await shown(lambda: box.history.toPlainText().endswith("Being written now."))
    assert len(rebuilds) <= 2  # the user's message, the reply's start: not each piece
    assert box.history.toPlainText().count("First.") == 1
    assert not box.reply.isVisibleTo(box)


async def test_a_written_reply_is_in_the_open_history_once(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="All of it.", chunks=4, delay=0.02))
    await h.start()
    box, controller = await open_box(h)
    ctrl_h(box)
    controller.send("go")
    await shown(lambda: any(isinstance(i, AssistantItem) and i.final
                            for i in controller.model.items))
    QApplication.processEvents()
    assert box.history.toPlainText().count("All of it.") == 1


async def test_scrolled_up_the_history_stays_where_it_is_as_messages_come(make, qapp):
    h: Harness = await make()
    long = " ".join(["words"] * 120)
    for _ in range(4):
        h.core.add(Step(text=long))
    h.core.add(Step(text="The newest."))
    await h.start()
    box, controller = await open_box(h)
    for n in range(4):
        controller.send(f"message {n}")
        await shown(lambda n=n: sum(isinstance(i, AssistantItem) and i.final
                                    for i in controller.model.items) == n + 1)
    ctrl_h(box)
    bar = box.history.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    bar.setValue(0)
    controller.send("one more")
    await shown(lambda: "The newest." in box.history.toPlainText())
    assert bar.value() == 0


async def test_the_box_keys_can_be_changed(make, qapp):
    h: Harness = await make()
    await h.start()
    box, _ = await open_box(h)
    box.set_key("history", QKeySequence("Ctrl+J"))
    ctrl_h(box)
    assert not box.history.isVisibleTo(box)  # the old key does nothing now
    QTest.keyClick(box.input, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    assert box.history.isVisibleTo(box)
    box.set_key("hide", QKeySequence())  # none: Escape does nothing
    QTest.keyClick(box.input, Qt.Key.Key_Escape)
    assert box.isVisible()


async def test_a_box_key_the_input_would_take_works_too(make, qapp):
    h: Harness = await make()
    await h.start()
    box, _ = await open_box(h)
    box.set_key("history", QKeySequence("Ctrl+A"))  # select all, in a line edit
    QTest.keyClick(box.input, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert box.history.isVisibleTo(box)


def test_the_box_kept_on_top_says_so_in_its_title(qapp):
    """Its title, which KWin's script follows on Wayland; elsewhere (here, offscreen) the
    stay-on-top hint too."""
    box = Box(name="Ahri")
    box.set_on_top(True)
    assert box.windowTitle() == "Kaden (on top)"
    assert box.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    box.set_on_top(False)
    assert box.windowTitle() == "Kaden"
    assert not box.windowFlags() & Qt.WindowType.WindowStaysOnTopHint


def test_keeping_the_box_on_top_leaves_the_history_and_the_keyboard_where_they_were(qapp):
    """Off Wayland the stay-on-top hint is changed, which hides the window a moment: the
    history stays open, and the box, active before, asks to be active again (shown again,
    it would not take the keyboard by itself). The offscreen platform does not activate a
    window anew, so the asking is what is checked."""
    box = Box(name="Ahri")
    box.controller = FakeController()
    box.toggle()
    box._unfold()
    QApplication.processEvents()
    assert box.isActiveWindow()
    asked = []
    box.activateWindow = lambda: asked.append(True)
    box.set_on_top(True)
    QApplication.processEvents()
    assert box.history.isVisibleTo(box)
    assert asked == [True]


def test_ctrl_p_asks_to_keep_the_box_on_top_or_not(qapp):
    box = Box(name="Ahri")
    box.show()
    asked = []
    box.on_top_wanted.connect(lambda: asked.append(True))
    QTest.keyClick(box.input, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
    assert asked == [True]


class FakeLife:
    def __init__(self) -> None:
        self.name, self.about, self.daily_usd, self.model = "Kaden", "", 1.0, None
        self.running, self.model_waits, self.restarts = True, False, 0

    async def set_identity(self, name: str, about: str) -> None:
        self.name, self.about = name.strip(), about.strip()

    async def set_daily_usd(self, usd: float | None) -> None:
        self.daily_usd = usd

    async def set_model(self, model: str | None) -> None:
        self.model = model
        self.model_waits = True

    async def restart(self) -> None:
        self.restarts += 1
        self.model_waits = False


async def open_settings(h: Harness, life: FakeLife, answers: list[bool] | None = None):
    from kaden.frontends.air.settings import SettingsWindow, read

    asked: list[str] = []

    async def ask(text: str, details: str, agree: str) -> bool:
        asked.append(details)
        return (answers or [True]).pop(0)
    window = SettingsWindow(h.runtime, life, await read(h.runtime), ask=ask)
    return window, asked


async def test_the_keys_page_sets_the_box_keys_and_opens_the_desktops_shortcut(make, qapp):
    from kaden.frontends.air.settings import KeyChoice, SettingsWindow, read

    h: Harness = await make()
    await h.start()
    changed, opened = [], []
    keys = KeyChoice({"history": "Ctrl+H", "settings": "Ctrl+,", "hide": "Esc", "on_top": "Ctrl+P"},
                     set_key=lambda action, key: changed.append((action, key)),
                     global_key="Meta+K", change_global=lambda: opened.append(True))
    window = SettingsWindow(h.runtime, FakeLife(), await read(h.runtime), keys=keys)
    window.show_page("Keys")
    edit = window.key_edits["history"]
    assert edit.keySequence().toString() == "Ctrl+H"
    edit.setKeySequence(QKeySequence("Ctrl+J"))
    edit.editingFinished.emit()
    assert changed == [("history", "Ctrl+J")]  # applied at once, as Voice and Mascot
    assert "Meta+K" in window.global_key.text()
    window.change_global.click()
    assert opened == [True]
    window.show_global_key("")
    assert "Not set" in window.global_key.text()
    window.key_edits["hide"].clear()  # the clear button: no key for it
    assert changed[-1] == ("hide", "")


async def test_the_box_can_be_kept_above_other_windows_from_the_settings(make, qapp):
    from kaden.frontends.air.settings import BoxChoice, SettingsWindow, read

    h: Harness = await make()
    await h.start()
    set_to = []
    box = BoxChoice(on_top=False, set_on_top=set_to.append)
    window = SettingsWindow(h.runtime, FakeLife(), await read(h.runtime), box=box)
    assert not window.box_on_top.isChecked()
    window.box_on_top.setChecked(True)
    assert set_to == [True]  # at once, as the mascot's


async def test_without_the_desktops_shortcuts_the_keys_page_says_what_to_do(make, qapp):
    from kaden.frontends.air.settings import KeyChoice, SettingsWindow, read

    h: Harness = await make()
    await h.start()
    keys = KeyChoice({"history": "Ctrl+H", "settings": "Ctrl+,", "hide": "Esc", "on_top": "Ctrl+P"},
                     set_key=lambda action, key: None, global_key=None,
                     change_global=lambda: None)
    window = SettingsWindow(h.runtime, FakeLife(), await read(h.runtime), keys=keys)
    window.show_page("Keys")
    assert "kaden-desktop" in window.global_key.text()
    assert not window.change_global.isVisibleTo(window)
    window.show_global_key("Meta+K")  # bound after all, once the desktop answered
    assert window.change_global.isVisibleTo(window)


async def test_a_desktop_that_cannot_open_its_dialog_is_not_offered_change(make, qapp):
    from kaden.frontends.air.settings import KeyChoice, SettingsWindow, read

    h: Harness = await make()
    await h.start()
    keys = KeyChoice({"history": "Ctrl+H", "settings": "Ctrl+,", "hide": "Esc", "on_top": "Ctrl+P"},
                     set_key=lambda action, key: None, global_key="Meta+K",
                     change_global=None)
    window = SettingsWindow(h.runtime, FakeLife(), await read(h.runtime), keys=keys)
    window.show_page("Keys")
    assert "Meta+K" in window.global_key.text()
    assert not window.change_global.isVisibleTo(window)


async def test_the_window_choice_lists_the_installed_windows(make, qapp):
    from dataclasses import replace

    from kaden.api import ModuleChoice, ModuleInfo
    from kaden.frontends.air.settings import SettingsWindow, read

    h: Harness = await make()
    await h.start()
    shown = await read(h.runtime)
    frontends = ModuleChoice("air", "air", [
        ModuleInfo("air", "Air", kind="window"), ModuleInfo("tui", "Terminal", kind="terminal"),
        ModuleInfo("glass", "Glass", kind="window")])
    shown = replace(shown, settings=replace(
        shown.settings, modules={**shown.settings.modules, "frontend": frontends}))
    window = SettingsWindow(h.runtime, FakeLife(), shown)
    choices = [(window.frontend.itemText(i), window.frontend.itemData(i))
               for i in range(window.frontend.count())]
    assert choices == [("Air", "air"), ("Glass", "glass")]  # windows only, as installed
    assert window.frontend.currentData() == "air"


async def test_settings_change_who_ambient_is_and_its_daily_amount(make, qapp):
    h: Harness = await make()
    await h.start()
    life = FakeLife()
    window, asked = await open_settings(h, life)
    window.name.setText("Ahri")
    window.about.setPlainText("A fox who likes maps.")
    window.daily.setValue(0.5)  # lower: nothing to confirm
    assert await window.save()
    assert (life.name, life.about, life.daily_usd) == ("Ahri", "A fox who likes maps.", 0.5)
    assert asked == []


async def test_raising_the_daily_amount_asks_first(make, qapp):
    h: Harness = await make()
    await h.start()
    life = FakeLife()
    window, asked = await open_settings(h, life, answers=[False])
    window.daily.setValue(0)  # no limit
    assert not await window.save()
    assert life.daily_usd == 1.0 and len(asked) == 1


async def test_loosening_permissions_asks_and_waits_for_ambient_to_restart(make, qapp):
    h: Harness = await make(permissions=PermissionPolicy.ASK)
    await h.start()
    life = FakeLife()
    window, asked = await open_settings(h, life, answers=[False, True])
    from kaden.frontends.air.settings import _choose
    _choose(window.permissions, PermissionPolicy.AUTO)
    assert not await window.save()  # declined
    assert (await h.runtime.settings()).permissions is PermissionPolicy.ASK
    assert await window.save(), window.error.text()
    assert (await h.runtime.settings()).permissions is PermissionPolicy.AUTO
    assert len(asked) == 2 and "without asking" in asked[0]
    assert window.restart_button.isVisibleTo(window)
    await window.restart()
    assert life.restarts == 1


async def test_saving_sends_only_what_changed(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _ = await open_settings(h, FakeLife())
    from kaden.api import SettingsUpdate
    assert window.update() == SettingsUpdate()
    from kaden.frontends.air.settings import _choose
    _choose(window.frontend, "desktop")
    assert window.update().modules == {"frontend": "desktop"}


class FakeShortcut:
    def __init__(self, trigger: str = "Meta+K", can_configure: bool = True) -> None:
        self.trigger, self.can_configure, self.configured = trigger, can_configure, 0

    async def configure(self) -> None:
        self.configured += 1


async def test_the_keys_page_follows_the_global_shortcut_as_it_is_bound(make, qapp, tmp_path):
    from kaden.frontends.air import Air

    h: Harness = await make()
    await h.start()
    air = Air(h.runtime, FakeLife(), tmp_path)
    bound = asyncio.get_running_loop().create_future()

    async def connecting() -> None:
        await bound
    air._connecting = asyncio.ensure_future(connecting())
    keys = air._key_choice()
    assert keys.global_key == ""  # the desktop may still be asking: not "none"
    keys.change_global()  # waits for the bind, then opens the desktop's dialog
    air.shortcut = shortcut = FakeShortcut()
    bound.set_result(None)
    await shown(lambda: shortcut.configured == 1)
    assert air._key_choice().global_key == "Meta+K"
    air.shortcut = FakeShortcut(can_configure=False)
    assert air._key_choice().change_global is None
    air.shortcut = None
    assert air._key_choice().global_key is None  # bound to nothing: none to have


async def test_air_talks_with_ambient_in_its_own_process(make, qapp, tmp_path, child_env,
                                                         socket_dir, monkeypatch):
    from kaden.frontends.air import AirFrontend
    from tests.test_life import home

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(socket_dir))
    # Its first wake, then its answer to the user.
    data = home(tmp_path, [{"text": "I found an old map of Kyoto!"},
                           {"text": "Hi! Good to see you."}])
    (data / "air.json").write_text('{"keys": {"history": "Ctrl+J"}, "box_on_top": true}')
    h: Harness = await make(data_dir=data)
    await h.start()
    frontend = AirFrontend(data)
    running = asyncio.create_task(frontend.run(h.runtime))
    app = await shown(lambda: frontend.app, timeout=10)
    await shown(lambda: app.box.controller is not None, timeout=20)
    assert app.box.isVisible()
    assert app.box.keys["history"].toString() == "Ctrl+J"
    assert app.box.windowTitle() == "Kaden (on top)"
    QTest.keyClick(app.box.input, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
    assert app.box.windowTitle() == "Kaden" and not app.box_on_top  # its key: off again
    QTest.keyClick(app.box.input, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
    assert app.box_on_top
    assert app.shortcut is None  # offscreen: never bound in the desktop the tests run in
    await shown(lambda: app.box.reply.toPlainText() == "I found an old map of Kyoto!", timeout=20)
    app.box.input.setText("hello")
    app.box.input.returnPressed.emit()
    await shown(lambda: app.box.reply.toPlainText() == "Hi! Good to see you.", timeout=20)

    # Restarted (a model or permission change), the box follows its new process, whose
    # scripted model starts over.
    first = app.controller
    await frontend.life.restart()
    await shown(lambda: app.controller is not first and app.box.controller is app.controller,
                timeout=20)
    assert app.voice.controller is app.controller
    app.box.show_reply("")
    app.box.input.setText("hello again")
    app.box.input.returnPressed.emit()
    await shown(lambda: app.box.reply.toPlainText() in ("I found an old map of Kyoto!",
                                                 "Hi! Good to see you."), timeout=20)

    app.voice.speaking = True  # what the user had on is kept, though quitting stops it
    app.quit.set()
    await asyncio.wait_for(running, 20)
    assert not frontend.life.running
    import json
    saved = json.loads((data / "air.json").read_text())
    assert saved["speaking"] is True and saved["box_on_top"] is True
    assert saved["keys"] == {"history": "Ctrl+J", "settings": "Ctrl+,", "hide": "Esc",
                             "on_top": "Ctrl+P"}


async def test_when_ambients_process_ends_writing_starts_it_again(
        make, qapp, tmp_path, child_env, socket_dir, monkeypatch):
    from kaden.frontends.air import AirFrontend
    from tests.test_life import home

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(socket_dir))
    data = home(tmp_path, [{"text": "Morning."}, {"text": "Back again."}])
    h: Harness = await make(data_dir=data)
    await h.start()
    frontend = AirFrontend(data)
    running = asyncio.create_task(frontend.run(h.runtime))
    app = await shown(lambda: frontend.app, timeout=10)
    await shown(lambda: app.box.reply.toPlainText() == "Morning.", timeout=20)
    await frontend.life.aclose()  # as when its process ends by itself
    frontend.life._changed()
    await shown(lambda: app.box.controller is None, timeout=10)
    assert "not running" in app.box.status.text()
    app.box.input.setText("are you there?")
    app.box.input.returnPressed.emit()
    await shown(lambda: app.box.controller is not None, timeout=20)
    await shown(lambda: "are you there?" in [
        getattr(i, "text", None) for i in app.controller.model.items], timeout=20)
    app.quit.set()
    await asyncio.wait_for(running, 20)


async def test_ambients_saved_answers_are_its_own_and_forgetting_a_never_asks(make, qapp):
    from kaden.api import PermissionRule, SettingsUpdate

    h: Harness = await make()
    await h.start()
    ambient: Harness = await make()
    await ambient.start()
    never, always = PermissionRule("Bash", "rm", allow=False), PermissionRule("Bash", "ls")
    await ambient.runtime.update_settings(SettingsUpdate(permission_rules=(never, always)))
    life = FakeLife()
    life.runtime = ambient.runtime
    from kaden.frontends.air.settings import SettingsWindow, read

    asked: list[str] = []

    async def ask(text: str, details: str, agree: str) -> bool:
        asked.append(details)
        return True
    window = SettingsWindow(h.runtime, life, await read(h.runtime, life), ask=ask)
    assert [window.rules.item(i).text() for i in range(window.rules.count())] == [
        str(never), str(always)]
    window.rules.setCurrentRow(0)
    window._forget_rule()
    assert await window.save()
    assert list((await ambient.runtime.settings()).permission_rules) == [always]
    assert not (await h.runtime.settings()).permission_rules  # not Kaden's own
    assert len(asked) == 1 and "never" in asked[0]


async def test_when_ambient_cannot_start_the_box_says_so_and_settings_open(
        make, qapp, tmp_path, child_env, socket_dir, monkeypatch):
    from kaden.frontends.air import AirFrontend

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(socket_dir))
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text('[core]\nfactory = "tests.fakes.nowhere:factory"\n')
    h: Harness = await make(data_dir=data)
    await h.start()
    frontend = AirFrontend(data)
    running = asyncio.create_task(frontend.run(h.runtime))
    app = await shown(lambda: frontend.app, timeout=10)
    await shown(lambda: "could not start" in app.box.status.text(), timeout=20)
    window = await shown(lambda: app.settings, timeout=10)
    assert window.stack.currentIndex() == 2  # Provider
    app.quit.set()
    await asyncio.wait_for(running, 20)


async def test_a_model_change_on_provider_waits_for_ambient_to_restart(make, qapp):
    """Ambient on "Same as Kaden's" takes Kaden's model when it starts."""
    h: Harness = await make()
    await h.start()
    life = FakeLife()
    window, _ = await open_settings(h, life)
    assert window.model.count() > 1
    window.model.setCurrentIndex(1 - window.model.currentIndex() if window.model.count() == 2
                                 else (window.model.currentIndex() + 1) % window.model.count())
    assert await window.save()
    assert window.restart_button.isVisibleTo(window)
    await window.restart()
    assert life.restarts == 1


def test_a_prompt_shows_the_box_without_taking_the_keyboard(qapp):
    box = Box()
    assert box.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)


def test_qt_is_set_up_once_per_process_by_one_frontend(qapp, monkeypatch):
    """A switch from Air to the desktop app (or back) starts a new process."""
    from kaden import addons
    from kaden.frontends import loop

    monkeypatch.setattr(addons, "relaunch", False)
    previous = qapp.property(loop.LOOK)
    try:
        qapp.setProperty(loop.LOOK, "desktop")
        assert loop.prepare("desktop", lambda app: None)  # its own: runs here
        assert not addons.relaunch
        assert not loop.prepare("air", lambda app: None)
        assert addons.relaunch
    finally:
        qapp.setProperty(loop.LOOK, previous)


async def test_a_provider_without_a_key_asks_for_none(make, qapp):
    """A local model needs no key: the field is off while it is the chosen provider."""
    from dataclasses import replace

    from kaden.api import ModuleChoice, ModuleInfo
    from kaden.frontends.air.settings import SettingsWindow, read

    h: Harness = await make()
    await h.start()
    shown = await read(h.runtime)
    cores = ModuleChoice("claude", "claude", [
        ModuleInfo("claude", "Claude", "ANTHROPIC_API_KEY", True),
        ModuleInfo("local", "Local model")])
    shown = replace(shown, settings=replace(
        shown.settings, modules={**shown.settings.modules, "core": cores}))
    window = SettingsWindow(h.runtime, FakeLife(), shown)
    assert window.api_key.isEnabled()
    window.core.setCurrentIndex(window.core.findData("local"))
    assert not window.api_key.isEnabled()
    window.core.setCurrentIndex(window.core.findData("claude"))
    assert window.api_key.isEnabled()
