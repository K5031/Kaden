"""The desktop app's widgets, offscreen, against the runtime with scripted fakes."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import asyncio
import itertools
import json
import re
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QAction, QColor, QContextMenuEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDoubleSpinBox,
    QInputDialog,
    QLabel,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QToolButton,
)

from kaden.api import (
    AgentState,
    Budget,
    ConversationInfo,
    PermissionPolicy,
    Refusal,
    Role,
    RuntimeStateError,
    SettingsUpdate,
    ToolCall,
    ToolStarted,
    ToolStatus,
)
from kaden.frontends import app_menu
from kaden.frontends.desktop import composer as composer_module
from kaden.frontends.desktop import messages as messages_module
from kaden.frontends.desktop import theme
from kaden.frontends.desktop import window as window_module
from kaden.frontends.desktop.dialogs import WelcomeDialog
from kaden.frontends.desktop.messages import AssistantBubble, StepGroup, ToolCard, UserBubble
from kaden.frontends.desktop.panels import PanelSection
from kaden.frontends.desktop.prompts import PermissionCard
from kaden.frontends.desktop.settings import LifeSettings, SettingsDialog
from kaden.frontends.desktop.widgets import DATE_ROLE, PREVIEW_ROLE
from kaden.frontends.desktop.window import MainWindow
from kaden.frontends.viewmodel import (
    AssistantItem,
    Controller,
    ConversationModel,
    NoticeItem,
    Updated,
)
from kaden.runtime import ModuleState
from kaden.runtime.config import RuntimeConfig
from kaden.runtime.setup import SetupRuntime
from tests.conftest import Harness, eventually, skip_windows_on_mac_ci
from tests.fakes.core import Step, call
from tests.fakes.settings import settings as fake_settings
from tests.fakes.tools import FakeTools

RUNNING = {"core": "first", "memory": "fake-memory", "tools": "fake-tools",
           "frontend": "scripted-window"}


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    """Styled as the launcher styles it: sizes and layout depend on the style sheet."""
    skip_windows_on_mac_ci()
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)  # the launcher's setting: the runtime ends the loop
    theme.apply(app, dark=False)
    return app


@pytest.fixture(autouse=True)
def _close_windows() -> Iterator[None]:
    """A test's windows end with it: one left open keeps its timers firing into the next
    test, on objects that may be gone by then (a crash in a later processEvents)."""
    yield
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


async def open_window(h: Harness) -> tuple[MainWindow, Controller, asyncio.Task[None]]:
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller)
    task = asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    return window, controller, task


def widgets[W](window: MainWindow, kind: type[W]) -> list[W]:
    return [w for w in window.conversation._widgets.values() if isinstance(w, kind)]


def buttons(widget: Any, text: str) -> list[QPushButton]:
    return [b for b in widget.findChildren(QPushButton) if b.text() == text]


async def test_a_turn_is_rendered(make, qapp):
    h: Harness = await make()
    h.tools.instant("look", "found")
    h.core.add(Step(calls=[call("look", {"q": 1})]), Step(text="# Title\n\n| a | b |\n|---|---|"))
    await h.start()
    window, controller, _ = await open_window(h)
    window.input.setPlainText("hello")
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    assert window.input.toPlainText() == ""
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    (user,) = widgets(window, UserBubble)
    assert user.text.text() == "hello"
    (tool,) = widgets(window, ToolCard)
    assert tool.state.text().startswith("done") and not tool.cancel.isVisibleTo(tool)
    (reply,) = widgets(window, AssistantBubble)
    assert "Title" in reply.body.toPlainText()
    assert window.send_button.text() == "Send"


async def test_permission_card_buttons_answer_the_prompt(make, qapp):
    h: Harness = await make()
    h.tools.instant("write", read_only=False)
    h.core.add(Step(calls=[call("write")]), Step(text="ok"))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("write")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    assert isinstance(card, PermissionCard)
    assert window.send_button.text() == "Stop"
    buttons(card, "Allow once")[0].click()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    assert widgets(window, ToolCard)[0].state.text().startswith("done")


async def test_an_answer_can_be_kept_for_every_conversation(make, qapp):
    """Always allow, or never: the card says what it will keep, and Settings lists it,
    where it can be taken back."""
    from kaden.api import PermissionRule

    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.tools.instant("Bash", read_only=False)
    h.core.add(Step(calls=[call("Bash", {"command": "git status -s"})]), Step(text="ok"))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("look")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    labels = [b.text() for b in card.findChildren(QPushButton)]
    assert labels == ["Allow once", "Allow for this conversation",
                      "Always allow “git status”", "Deny"]  # always: one click
    [deny] = buttons(card, "Deny")
    assert deny.menu() is None  # deny is one click
    assert [a.text() for a in card.more_deny.menu().actions()] == [
        "Never allow “git status”"]
    [always] = buttons(card, "Always allow “git status”")
    always.click()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    settings = await h.runtime.settings()
    assert settings.permission_rules == (PermissionRule("Bash", "git status"),)

    dialog = SettingsDialog(window, h.runtime, controller, settings, [], 0.0)
    dialog.open()
    assert [dialog.rules.item(i).text() for i in range(dialog.rules.count())] == [
        "Always allow: Bash: git status"]
    dialog.rules.setCurrentRow(0)
    dialog.remove_rule.click()
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    assert (await h.runtime.settings()).permission_rules == ()


async def test_switching_is_disabled_while_busy(make, qapp):
    h: Harness = await make()
    h.tools.hanging("wait")
    h.core.add(Step(calls=[call("wait")]))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("wait")
    await eventually(lambda: widgets(window, ToolCard))
    await eventually(lambda: not window.new_button.isEnabled())
    assert window.switch_reason.text() == "Finish or stop the current task first."
    window.send_button.click()  # Stop
    await eventually(lambda: window.new_button.isEnabled())


async def setup(make: Any) -> Harness:
    return await make(modules=ModuleState(running=RUNNING, work_folder="/start"),
                      permissions=PermissionPolicy.DENY, kind="window")


def message_box(dialog: Any) -> QMessageBox:
    (box,) = [b for b in dialog.findChildren(QMessageBox) if b.isVisible()]
    return box


async def test_loosening_in_settings_asks_first_and_no_sends_nothing(make, qapp):
    h = await setup(make)
    await h.runtime.update_settings(SettingsUpdate(budget=Budget(max_cost_usd=10.0)))
    await h.start()
    window, controller, _ = await open_window(h)
    settings = await h.runtime.settings()
    dialog = SettingsDialog(window, h.runtime, controller, settings, [], 0.0)
    dialog.open()
    dialog.limit.setText("50")
    dialog.permissions.setCurrentIndex(dialog.permissions.findData(PermissionPolicy.ASK))
    dialog._save()
    box = message_box(dialog)
    assert box.text() == "Save these changes?"
    assert "$10 to $50" in box.informativeText()
    assert "ask me before every action" in box.informativeText()
    box.defaultButton().click()  # Cancel
    await asyncio.sleep(0.05)
    assert (await h.runtime.settings()).budget.max_cost_usd == 10.0
    dialog._save()
    next(b for b in message_box(dialog).buttons() if b.text() == "Save").click()
    await eventually(lambda: not dialog.isVisible())
    after = await h.runtime.settings()
    assert after.budget.max_cost_usd == 50.0
    assert after.permissions is PermissionPolicy.ASK


async def test_tightening_saves_without_asking(make, qapp):
    h = await setup(make)
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    dialog.open()
    dialog.limit.setText("5")
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    assert (await h.runtime.settings()).budget.max_cost_usd == 5.0


def setup_runtime(tmp_path: Any, error: str = "tests.fakes.core:first_factory: "
                                               "FIRST_API_KEY is not set") -> SetupRuntime:
    """Nothing could be built; by default because the provider has no key (first run)."""
    state = ModuleState(running=RUNNING, work_folder="/start")
    return SetupRuntime(RuntimeConfig(data_dir=tmp_path / "data", modules=state), "window",
                        error)


async def test_welcome_saves_the_key_and_limit_then_restarts(installed, qapp, keychain,
                                                                    tmp_path, monkeypatch):
    monkeypatch.delenv("FIRST_API_KEY", raising=False)
    runtime = setup_runtime(tmp_path)
    controller = Controller(runtime, ConversationModel())
    window = MainWindow(runtime, controller)
    window.show()  # as the launcher does, before the welcome opens
    asyncio.create_task(controller.run())
    await window.begin()
    dialog = window._dialog
    assert isinstance(dialog, WelcomeDialog)
    names = [dialog.provider.item(i).text() for i in range(dialog.provider.count())]
    assert "First AI" in names and "keyless" not in names  # only providers that take keys
    await asyncio.sleep(0)
    rows = [dialog.provider.visualItemRect(dialog.provider.item(i)) for i in range(len(names))]
    assert all(below.top() >= above.bottom() for above, below in itertools.pairwise(rows)), (
        "provider rows overlap")
    dialog.provider.setCurrentRow(names.index("Second AI"))
    dialog.pages.setCurrentIndex(1)
    dialog.key.setText("sk-good")
    dialog.key_continue.click()
    await eventually(lambda: dialog.pages.currentIndex() == 2)
    assert keychain.store[("kaden", "SECOND_API_KEY")] == "sk-good"
    assert not hasattr(dialog, "folder")  # each chat is given its folder
    dialog.limit.setText("3")
    dialog.finish_button.click()
    await eventually(lambda: runtime.restart_request is not None)
    after = await runtime.settings()
    assert after.modules["core"].chosen == "second"
    assert after.budget.max_cost_usd == 3.0


async def test_a_startup_error_opens_the_settings(installed, qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("FIRST_API_KEY", "k")  # not a first run
    runtime = setup_runtime(tmp_path, "the memory module 'gone' is not installed")
    controller = Controller(runtime, ConversationModel())
    window = MainWindow(runtime, controller)
    asyncio.create_task(controller.run())
    await window.begin()
    await eventually(lambda: isinstance(window._dialog, SettingsDialog))
    dialog = window._dialog
    assert "'gone' is not installed" in dialog.startup_error.text()
    assert dialog.restart_button.isVisibleTo(dialog)


async def test_settings_offer_no_memory_or_interface_choice(make, installed, qapp):
    h = await setup(make)
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    assert set(dialog.modules) == {"core", "tools"}
    # Memory is set in config.toml; the interface is each launcher's own.
    assert not {"memory", "frontend"} & set(dialog.form().modules)


async def test_kaden_can_be_added_to_the_app_menu(make, qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(app_menu, "_reload_icons", lambda: None)  # not the real session
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    add = window.app_menu_action
    assert add.text() == "&Add to App Menu" and add.isVisible()
    add.trigger()
    await eventually(lambda: not add.isVisible())
    assert (tmp_path / "applications/io.github.k5031.kaden.desktop").exists()
    assert "app menu" in controller.model.items[-1].text
    other, _controller, _ = await open_window(h)
    assert not other.app_menu_action.isVisible()  # already there


async def test_model_menu_is_filled_before_it_opens(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    await eventually(lambda: [a.data() for a in window.model_menu.actions()]
                     == [m.id for m in h.core.models])
    window.model_menu.aboutToShow.emit()
    actions = window.model_menu.actions()  # there at once: an empty menu does not open
    assert [a.data() for a in actions if a.isChecked()] == [h.runtime.snapshot().model]
    other = next(a for a in actions if not a.isChecked())
    chosen = other.data()
    other.trigger()
    await eventually(lambda: h.runtime.snapshot().model == chosen)
    window.model_menu.aboutToShow.emit()
    assert [a.data() for a in window.model_menu.actions() if a.isChecked()] == [chosen]


async def test_model_menu_says_why_it_has_no_models(make, qapp):
    h: Harness = await make()
    window, _controller, _ = await open_window(h)

    async def fail() -> Any:
        raise RuntimeError("no key")

    h.runtime.list_models = fail
    await window.refresh_models()
    (only,) = window.model_menu.actions()
    assert only.text() == "no key" and not only.isEnabled()


# ── conversations and long-term memory ───────────────────────────────────


def visible[W](parent: Any, kind: type[W]) -> W:
    (found,) = [w for w in parent.findChildren(kind) if w.isVisible()]
    return found


def entries(window: MainWindow) -> list[str]:
    return [window.conversation_list.item(i).text()
            for i in range(window.conversation_list.count())]


def action(menu: QMenu, text: str) -> QAction:
    (found,) = [a for a in menu.actions() if a.text() == text and a.isVisible()]
    return found


async def test_sidebar_labels_rename_and_archive(make, qapp):
    h: Harness = await make()
    other = await h.start()
    await h.turn("What should I pack for Oslo?")
    await h.start()
    window, _controller, _ = await open_window(h)
    await window.fill_sidebar()
    assert entries(window) == ["What should I pack for Oslo?"]  # the new chat is not listed
    window.conversation_list.setCurrentRow(0)
    QApplication.sendEvent(window.conversation_list.viewport(), QContextMenuEvent(
        QContextMenuEvent.Reason.Keyboard, QPoint(0, 0), QPoint(0, 0)))
    menu = visible(window, QMenu)
    assert [a.text() for a in menu.actions() if a.text()] == [
        "Rename…", "Continue in a new conversation", "Archive", "Delete…"]
    menu.close()
    info = window.conversation_info(other.id)
    action(window.conversation_menu(info), "Rename…").trigger()
    dialog = visible(window, QInputDialog)
    dialog.setTextValue("Oslo trip")
    dialog.accept()
    await eventually(lambda: "Oslo trip" in entries(window))
    action(window.conversation_menu(window.conversation_info(other.id)), "Archive").trigger()
    await eventually(lambda: "Oslo trip" not in entries(window))
    window.show_archived.setChecked(True)
    await eventually(lambda: "Oslo trip  (archived)" in entries(window))
    menu = window.conversation_menu(window.conversation_info(other.id))
    action(menu, "Unarchive").trigger()
    await eventually(lambda: "Oslo trip" in entries(window))


async def test_sidebar_rows_show_a_preview_and_a_date(make, qapp):
    h: Harness = await make()
    named = await h.start()
    await h.turn("What should I pack for Oslo?")
    await h.runtime.rename_conversation(named.id, "Oslo trip")
    untitled = await h.start()
    await h.turn("Tidy my invoices folder")
    await h.start()
    window, _controller, _ = await open_window(h)
    await window.fill_sidebar()
    rows = {window.conversation_list.item(i).text(): window.conversation_list.item(i)
            for i in range(window.conversation_list.count())}
    assert set(rows) == {"Tidy my invoices folder", "Oslo trip"}
    assert rows["Oslo trip"].data(PREVIEW_ROLE) == "What should I pack for Oslo?"
    assert rows["Tidy my invoices folder"].data(PREVIEW_ROLE) == ""  # the label already is
    assert ":" in rows["Oslo trip"].data(DATE_ROLE)  # updated today: the time
    assert untitled.id in window._conversations


async def test_an_empty_conversation_shows_the_empty_state(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="hi"))
    await h.start()
    window, controller, _ = await open_window(h)
    window.conversation.rebuild()
    window._refresh_status()
    assert window.empty_state.isVisibleTo(window)
    controller.send("hello")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    assert not window.empty_state.isVisibleTo(window)


async def test_delete_asks_with_cancel_as_the_default(make, qapp):
    h: Harness = await make()
    other = await h.start()
    await h.runtime.rename_conversation(other.id, "Old notes")
    current = await h.chat()
    window, _controller, _ = await open_window(h)
    await window.fill_sidebar()
    action(window.conversation_menu(window.conversation_info(current.id)), "Delete…").trigger()
    box = visible(window, QMessageBox)
    assert box.informativeText().endswith("A new chat will open.")
    box.defaultButton().click()
    await eventually(lambda: not box.isVisible())
    action(window.conversation_menu(window.conversation_info(other.id)), "Delete…").trigger()
    box = visible(window, QMessageBox)
    assert box.text() == "Delete “Old notes”?"
    assert box.informativeText() == (
        "This permanently deletes the conversation. What Kaden remembered from it stays in Memory.")
    assert box.icon() == QMessageBox.Icon.NoIcon
    assert [b.text() for b in box.buttons()] == ["Cancel", "Delete"]
    assert box.defaultButton().text() == "Cancel"
    next(b for b in box.buttons() if b.text() == "Delete").click()
    await eventually(lambda: not any("Old notes" in e for e in entries(window)))
    assert [c.id for c in await h.runtime.list_conversations(include_archived=True)] == [
        current.id]


async def test_continue_in_a_new_conversation(make, qapp):
    h: Harness = await make()
    first = await h.chat()
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    action(window.conversation_menu(window.conversation_info(first.id)),
           "Continue in a new conversation").trigger()
    await eventually(lambda: controller.model.conversation.seed_from == first.id)


async def test_memory_dialog_add_edit_delete_notes(make, qapp):
    from kaden.api import PROFILE
    from kaden.frontends.desktop.dialogs import NoteDialog

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.show()
    await window.check_memory()
    assert window.memory_action.isVisible()
    await h.runtime.save_note(PROFILE, "", "Likes tea")
    window.open_memory()
    dialog = await eventually(lambda: window.memory_dialog)
    await eventually(lambda: dialog.entries.count() == 1)
    assert dialog.entries.item(0).text() == PROFILE
    dialog.entries.setCurrentRow(0)
    assert not dialog.forget_button.isEnabled()  # the profile stays
    dialog.add_button.click()
    editor = visible(dialog, NoteDialog)
    editor.title.setText("Trip")
    editor.description.setText("The Oslo trip")
    editor.text.setPlainText("Leaves Friday")
    editor.save_button.click()
    await eventually(lambda: dialog.entries.count() == 2)
    dialog.entries.setCurrentRow(1)
    dialog.edit_button.click()
    editor = visible(dialog, NoteDialog)
    assert editor.text.toPlainText() == "Leaves Friday"
    editor.text.setPlainText("Leaves Saturday")
    editor.save_button.click()
    await eventually(lambda: (h.store.notes()[1].text == "Leaves Saturday"))
    await eventually(lambda: dialog.entries.count() == 2)
    dialog.entries.setCurrentRow(1)
    dialog.forget_button.click()
    box = visible(dialog, QMessageBox)
    assert "stay until you delete their conversation" in box.informativeText()
    next(b for b in box.buttons() if b.text() == "Delete").click()
    await eventually(lambda: dialog.entries.count() == 1)
    assert [n.title for n in await h.runtime.notes()] == [PROFILE]
    window.close()


async def test_unsupported_memory_hides_memory_and_delete(make, qapp):
    h: Harness = await make(memory_kw={"editable": False})
    other = await h.chat()
    await h.start()
    window, controller, _ = await open_window(h)
    await window.check_memory()
    assert not window.memory_action.isVisible()
    await window.fill_sidebar()
    action(window.conversation_menu(window.conversation_info(other.id)), "Delete…").trigger()
    next(b for b in visible(window, QMessageBox).buttons() if b.text() == "Delete").click()
    await eventually(lambda: not controller.can_delete)
    assert not [a for a in window.conversation_menu(window.conversation_info(other.id)).actions()
                if a.text() == "Delete…" and a.isVisible()]


async def test_the_folder_is_shown_and_choosing_another_starts_a_chat_there(make, qapp,
                                                                           tmp_path):
    default, project, other = (tmp_path / n for n in ("default", "project", "other"))
    for folder in (default, project, other):
        folder.mkdir()
    tools = FakeTools()
    tools.folders = []
    h: Harness = await make(tools=tools, modules=ModuleState(work_folder=str(default)))
    h.core.add(Step(text="hi"))
    empty = await h.start()
    window, controller, _ = await open_window(h)
    assert window.folder_action.isVisible()

    window.folder_chosen(str(project))  # a new chat there; the unused one leaves nothing
    await eventually(lambda: controller.model.conversation.folder == str(project))
    await eventually(lambda: str(project) in window.title_label.toolTip())
    assert controller.model.conversation.id != empty.id
    assert await h.runtime.list_conversations() == []

    controller.send("hello")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    talked = controller.model.conversation.id
    window.folder_chosen(str(other))  # a chat with messages stays; a new one starts
    await eventually(lambda: controller.model.conversation.folder == str(other))
    assert talked in [c.id for c in await h.runtime.list_conversations()]


async def test_the_folder_item_is_hidden_for_tools_with_a_fixed_folder(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window._refresh_status()
    assert not window.folder_action.isVisible()


async def test_a_command_shows_its_description_with_the_command_behind_it(make, qapp):
    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.tools.instant("Bash", read_only=False)
    h.core.add(Step(calls=[call("Bash", {"command": "rm -rf build",
                                          "step_summary": "Remove the old build"})]),
               Step(text="done"))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("clean")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    texts = [label.text() for label in card.findChildren(QLabel)]
    assert "Kaden wants to: Remove the old build" in texts
    assert "rm -rf build" in texts  # what actually runs, on its own line
    [tool] = widgets(window, ToolCard)
    assert tool.title.text() == "Remove the old build"
    assert tool.title.toolTip() == "Bash: rm -rf build"


async def test_a_reply_with_nothing_to_show_is_not_drawn(make, qapp):
    """Claude's thinking can arrive with no readable text, in a turn that only calls a tool.
    The window decides what shows when it arranges the conversation; a reply never hides
    or shows itself."""
    from kaden.api import Message, MessageCommitted, Reasoning, Text

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    model = controller.model
    model.apply(MessageCommitted(Message("a", Role.ASSISTANT, (Reasoning(""),), 0.0)))
    model.apply(MessageCommitted(Message("b", Role.ASSISTANT, (Text("Hi"),), 0.0)))
    await asyncio.sleep(0)
    empty, reply = widgets(window, AssistantBubble)
    assert empty.isHidden() and not reply.isHidden()
    empty.item.reasoning = "Let me think"
    model.on_change(Updated(empty.item))
    await asyncio.sleep(0)
    assert not empty.isHidden()
    lone = AssistantBubble(AssistantItem())
    lone.show()
    lone.refresh()
    assert lone.isVisible()  # drawing it is not what hides it


async def test_a_finished_step_is_in_the_past_tense_without_a_permission_line(make, qapp):
    h: Harness = await make()
    h.tools.instant("look")
    h.core.add(Step(calls=[call("look", {"q": "x", "step_summary": "Search the web for x"})]),
               Step(text="done"))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("go")
    await eventually(lambda: not controller.model.busy and widgets(window, ToolCard))
    [card] = widgets(window, ToolCard)
    await eventually(lambda: card.title.text() == "Searched the web for x")
    assert not hasattr(card, "notes")


def test_replies_have_no_avatar_and_comfortable_lines(qapp):
    bubble = AssistantBubble(AssistantItem(text="One.\n\n- a\n- b\n\nTwo.", final=True))
    assert not [w for w in bubble.findChildren(QLabel) if w.objectName() == "avatar"]
    block = bubble.body.document().begin()
    # percent of the font's line spacing, itself about 1.35 em: about 1.6 em, not double
    assert 110 <= block.blockFormat().lineHeight() <= 125
    assert block.blockFormat().bottomMargin() >= 8


def test_inline_code_is_smaller_on_a_soft_background(qapp):
    bubble = AssistantBubble(AssistantItem(text="Run `uv run pytest` now.", final=True))
    fragments = bubble.body.document().begin().begin()
    formats = []
    while not fragments.atEnd():
        formats.append(fragments.fragment().charFormat())
        fragments += 1
    [code] = [f for f in formats if f.fontFixedPitch()]
    assert code.fontPointSize() < bubble.body.font().pointSizeF()
    assert code.background().style() != Qt.BrushStyle.NoBrush


def test_a_code_block_is_one_box_with_its_lines_together(qapp):
    bubble = AssistantBubble(AssistantItem(
        text="Before.\n\n```python\none = 1\ntwo = 2\n```\n\nAfter.", final=True))
    document = bubble.body.document()
    lines = {}
    block = document.begin()
    while block.isValid():
        lines[block.text()] = block
        block = block.next()
    first, last = lines["one = 1"], lines["two = 2"]
    assert first.blockFormat().bottomMargin() == 0  # no paragraph gap between its lines
    assert not first.blockFormat().nonBreakableLines()  # a long line wraps, not cut off
    frame = QTextCursor(first).currentFrame()
    assert frame is not document.rootFrame() and frame is QTextCursor(last).currentFrame()
    assert frame.frameFormat().padding() > 0
    assert QTextCursor(lines["After."]).currentFrame() is document.rootFrame()


def test_a_code_block_has_round_corners_its_language_and_a_copy_button(qapp):
    bubble = AssistantBubble(AssistantItem(
        text="Before.\n\n```python\none = 1\ntwo = 2\n```\n\nThen:\n\n```\nls\n```", final=True))
    bubble.resize(500, 300)
    bubble.show()
    qapp.processEvents()
    body = bubble.body
    [box, _] = body.code_boxes()
    picture = body.grab().toImage()
    inside = picture.pixelColor(box.center())
    assert inside == QColor(theme.current().select)
    assert picture.pixelColor(box.left(), box.top()) != inside  # the corner is cut round
    assert body.code_languages() == ["python", ""]
    first, second = body.code_buttons
    assert first.isVisible() and box.contains(first.geometry()) and first.toolTip() == "Copy"
    first.click()
    assert QApplication.clipboard().text() == "one = 1\ntwo = 2"
    assert first.toolTip() == "Copied"
    second.click()
    assert QApplication.clipboard().text() == "ls"
    bubble.item.text = "No code now."
    bubble.refresh()
    assert not body.code_boxes() and not any(b.isVisible() for b in body.code_buttons)


def test_code_blocks_that_follow_each_other_are_separate_boxes(qapp):
    bubble = AssistantBubble(AssistantItem(
        text="Run:\n\n```sh\nls\n```\n\n```sh\npwd\n```\n\n```json\n{}\n```\n\n"
             "- item\n\n  ```\n  a\n  ```\n\n  ```\n  b\n  ```", final=True))
    bubble.resize(500, 400)
    bubble.show()
    qapp.processEvents()
    body = bubble.body
    assert body.code_languages() == ["sh", "sh", "json", "", ""]
    boxes = body.code_boxes()
    assert all(above.bottom() < below.top() for above, below in itertools.pairwise(boxes))
    for button, code in zip(body.code_buttons, ["ls", "pwd", "{}", "a", "b"], strict=True):
        button.click()
        assert QApplication.clipboard().text() == code


def colours_of(bubble: AssistantBubble) -> dict[str, str]:
    """The colour of each piece of text in a reply, by its text."""
    found = {}
    block = bubble.body.document().begin()
    while block.isValid():
        fragments = block.begin()
        while not fragments.atEnd():
            fragment = fragments.fragment()
            found[fragment.text().strip()] = fragment.charFormat().foreground().color().name()
            fragments += 1
        block = block.next()
    return found


def test_code_in_a_named_language_is_coloured(qapp):
    from kaden.frontends.desktop import syntax

    code = 'def area(r):\n    return 3.14 * r  # a circle\n\nname = "disc"'
    bubble = AssistantBubble(AssistantItem(text=f"```python\n{code}\n```", final=True))
    palette = {kind: color.lower() for kind, color in syntax.colors(dark=False).items()}
    found = colours_of(bubble)
    assert found["def"] == palette["keyword"] and found["return"] == palette["keyword"]
    assert found["area"] == palette["name"]
    assert found["3.14"] == palette["number"]
    assert found["# a circle"] == palette["comment"]
    assert found['"disc"'] == palette["string"]
    assert len(set(palette.values())) == len(palette)
    assert syntax.spans("ls  # all", "sh")[-1] == (4, 5, "comment")  # on a last line too


@pytest.mark.parametrize("fence", ["", "nonsense"])
def test_code_in_no_known_language_stays_plain(qapp, fence):
    bubble = AssistantBubble(AssistantItem(text=f"```{fence}\ndef area(r):\n```", final=True))
    assert len(set(colours_of(bubble).values())) == 1


@pytest.fixture
def unzoomed(qapp):
    yield
    theme.set_zoom(qapp, 1.0)


def test_zoom_scales_the_text(qapp, unzoomed):
    base = qapp.font().pointSizeF()
    theme.set_zoom(qapp, 1.5)
    assert qapp.font().pointSizeF() == pytest.approx(base * 1.5)
    assert f"{base * 1.5 * 1.45:.1f}pt" in qapp.styleSheet()
    theme.apply(qapp, dark=True)  # restyling keeps the zoom
    assert qapp.font().pointSizeF() == pytest.approx(base * 1.5)
    theme.apply(qapp, dark=False)
    theme.set_zoom(qapp, 1.0)
    assert qapp.font().pointSizeF() == pytest.approx(base)


def test_zoom_steps_stop_at_the_ends():
    assert theme.zoom_step(1.0, 1) > 1.0 and theme.zoom_step(1.0, -1) < 1.0
    assert theme.zoom_step(theme.ZOOM_LEVELS[-1], 1) == theme.ZOOM_LEVELS[-1]
    assert theme.zoom_step(theme.ZOOM_LEVELS[0], -1) == theme.ZOOM_LEVELS[0]
    assert theme.zoom_step(1.3, 1) == 1.5  # a level saved by hand moves to the next one


@pytest.fixture
def system_theme(qapp):
    yield
    theme.set_theme(qapp, "system")


async def test_ctrl_plus_minus_and_zero_zoom(make, qapp, unzoomed):
    h: Harness = await make()
    await h.start()
    window = MainWindow(h.runtime, Controller(h.runtime, ConversationModel()))
    actions = {a.text().replace("&", ""): a for a in window.findChildren(QAction)}
    actions["Zoom In"].trigger()
    actions["Zoom In"].trigger()
    assert theme.zoom() == theme.zoom_step(theme.zoom_step(1.0, 1), 1)
    actions["Zoom Out"].trigger()
    assert theme.zoom() == theme.zoom_step(1.0, 1)
    actions["Actual Size"].trigger()
    assert theme.zoom() == 1.0
    assert "Ctrl+=" in [k.toString() for k in actions["Zoom In"].shortcuts()]
    assert actions["Actual Size"].shortcut().toString() == "Ctrl+0"


async def test_the_zoom_and_theme_are_written_once_when_the_window_closes(
        make, qapp, unzoomed, system_theme, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QSystemTrayIcon

    from kaden.frontends import desktop

    # With a tray (macOS has one), closing the window keeps Kaden running in it.
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))

    h: Harness = await make()
    await h.start()
    saved = tmp_path / desktop.ZOOM_FILE
    run = asyncio.ensure_future(desktop.DesktopFrontend(data_dir=tmp_path).run(h.runtime))

    def shown() -> list[MainWindow]:
        return [w for w in qapp.topLevelWidgets() if isinstance(w, MainWindow) and w.isVisible()]

    await eventually(shown)
    [window] = shown()
    window.zoom(1)
    window.zoom(1)
    window.set_theme("light")
    await asyncio.sleep(0.05)
    assert not saved.exists()
    window.close()
    await asyncio.wait_for(run, 30)  # the window's whole start: ~5 s on a busy Mac runner
    assert await window_module.load_look(saved) == (
        theme.zoom_step(theme.zoom_step(1.0, 1), 1), "light")


async def test_a_saved_zoom_and_theme_are_read_back(tmp_path):
    saved = tmp_path / "desktop.json"
    assert await window_module.load_look(saved) == (1.0, "system")
    saved.write_text('{"zoom": 1.25, "theme": "light"}')
    assert await window_module.load_look(saved) == (1.25, "light")
    saved.write_text('{"theme": "custom:fox"}')
    assert await window_module.load_look(saved) == (1.0, "custom:fox")
    saved.write_text('{"theme": "pink"}')
    assert await window_module.load_look(saved) == (1.0, "system")
    saved.write_text("not json")
    assert await window_module.load_look(saved) == (1.0, "system")


async def test_the_theme_is_chosen_in_the_view_menu(make, qapp, system_theme):
    h: Harness = await make()
    await h.start()
    window = MainWindow(h.runtime, Controller(h.runtime, ConversationModel()))
    assert window.theme_actions["system"].isChecked()
    window.theme_actions["light"].trigger()
    assert theme.choice() == "light" and not theme.current().dark
    window.theme_actions["dark"].trigger()
    assert theme.current().dark and window.theme_actions["dark"].isChecked()
    theme.apply(qapp)  # as when the desktop switches: the choice stays
    assert theme.current().dark


def groups(window: MainWindow) -> list[StepGroup]:
    layout = window.conversation.items_layout
    return [w for i in range(layout.count())
            if isinstance(w := layout.itemAt(i).widget(), StepGroup)]


async def test_steps_fold_into_one_line_until_opened(make, qapp):
    h: Harness = await make()
    h.tools.instant("look", "found")
    h.tools.failing("open")
    h.core.add(Step(calls=[call("look", {"q": 1, "step_summary": "Search the web"}),
                           call("open", {"url": "u", "step_summary": "Open the page"})]),
               Step(text="Here it is."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("go")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    (group,) = groups(window)
    assert group.title.text() == "Open the page" and group.state.text() == "1 failed"
    cards = widgets(window, ToolCard)
    assert len(cards) == 2 and not any(card.isVisible() for card in cards)
    group.toggle.click()
    assert all(card.isVisible() for card in cards)
    assert not cards[0].state.isVisible()
    # Failed: said in its words and a mark, the label in the tooltip, not said again.
    assert cards[1].title.text() == "Couldn't open the page"
    assert cards[1].state.text() == "•" and cards[1].state.toolTip().startswith("failed")
    reply = widgets(window, AssistantBubble)[0]
    layout = window.conversation.items_layout
    assert layout.indexOf(reply) == layout.indexOf(group) + 1  # the reply stays outside
    window.close()


async def test_the_same_step_twice_in_a_row_is_one_line_with_its_count(make, qapp):
    h: Harness = await make()
    h.tools.instant("recall", "nothing")
    h.core.add(Step(calls=[call("recall", {"query": "a", "step_summary": "Check memory"}),
                           call("recall", {"query": "b", "step_summary": "Check memory"}),
                           call("recall", {"query": "c", "step_summary": "Check memory"})]),
               Step(text="Nothing there."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("go")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    (group,) = groups(window)
    group.toggle.click()
    shown = [card for card in widgets(window, ToolCard) if card.isVisible()]
    assert len(shown) == 1
    [card] = shown
    assert card.title.text() == "Checked memory" and card.count.text() == "×3"
    card.toggle.click()
    parts = card.details.toPlainText().split("────")  # each call's, under one line
    assert [part.strip()[0] for part in parts] == ["a", "b", "c"]
    window.close()


async def test_steps_that_end_while_another_runs_become_one_line(make, qapp):
    """Merged as they end, not only once something new comes; different tools with the
    same words stay apart."""
    h: Harness = await make()
    h.tools.gated("wait")
    h.tools.hanging("hang")
    h.tools.instant("look", "nothing")
    h.core.add(Step(calls=[call("wait", {"q": "a", "step_summary": "Check memory"}),
                           call("wait", {"q": "b", "step_summary": "Check memory"}),
                           call("look", {"q": "c", "step_summary": "Check memory"}),
                           call("hang", {"step_summary": "Sleep"})]))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("go")
    await eventually(lambda: len(widgets(window, ToolCard)) == 4)
    h.tools.gates["wait"].set()

    def lines() -> list[tuple[str, str]]:  # the group's lines, whether it is open or not
        qapp.processEvents()
        return [(card.title.text(), card.count.text() if not card.count.isHidden() else "")
                for card in widgets(window, ToolCard) if not card.isHidden()]

    await eventually(lambda: lines()[:2] == [("Checked memory", "×2"), ("Checked memory", "")])
    window.close()


async def test_a_thought_in_an_opened_group_is_a_row_like_its_steps(make, qapp):
    """Lined up with the steps, ruled like them, and as tall as its line: no room kept for
    a reply's footer it never shows."""
    h: Harness = await make()
    h.tools.instant("look", "nothing")
    h.core.add(Step(reasoning="First, the journal.", calls=[call("look", {"q": "a"})]),
               Step(reasoning="Then the page.", calls=[call("look", {"q": "b"})]),
               Step(text="Done."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("go")
    await eventually(lambda: not controller.model.busy and len(widgets(window, ToolCard)) == 2)
    [group] = [g for g in window.findChildren(StepGroup) if not g.isHidden()]
    group.toggle.click()
    qapp.processEvents()
    thoughts = [w for w in group.members() if isinstance(w, AssistantBubble)
                and not w.isHidden()]
    cards = [w for w in group.members() if isinstance(w, ToolCard)]
    assert len(thoughts) == 2 and cards
    left = cards[0].title.mapTo(group, QPoint(0, 0)).x()
    for thought in thoughts:
        assert abs(thought.thinking.mapTo(group, QPoint(0, 0)).x() - left) <= 4
        assert thought.height() <= thought.thinking.height() + 2 * 8 + 4  # line, padding
    assert all(t.objectName() == "stepThought" for t in thoughts)  # ruled as the steps
    assert thoughts[0].property("first") is True  # the box's edge is its line
    assert thoughts[1].property("first") is False
    reply = [w for w in widgets(window, AssistantBubble) if w.item.text == "Done."]
    assert reply and reply[0].layout().contentsMargins().left() == 0  # a reply is no row
    window.close()


async def test_a_picture_shown_to_the_agent_has_a_line_with_it(make, qapp):
    import base64
    import io

    from PIL import Image as Picture

    from kaden.api import Author, Image, Message, MessageCommitted, Text
    from kaden.frontends.desktop.messages import ShownLine

    out = io.BytesIO()
    Picture.new("RGB", (64, 36), (40, 40, 40)).save(out, "PNG")
    picture = Image("image/png", base64.b64encode(out.getvalue()).decode(), "screen.png")
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    controller.model.apply(MessageCommitted(Message(
        "n", Role.USER, (Text("[Watch w4, ScreenWatch] The user's screen now:"), picture),
        time.time(), Author.KADEN, hidden=True)))
    await asyncio.sleep(0)
    [line] = widgets(window, ShownLine)
    assert line.caption.text().startswith("Shown at ")
    assert [p for p in line.pictures if not p.pixmap().isNull()]
    window.close()


async def test_a_first_page_too_short_to_scroll_brings_the_one_before(make, qapp):
    """With no room to scroll up, the page before comes by itself, and the view stays
    with the newest message."""
    h: Harness = await make()
    await h.start()
    for i in range(6):
        h.core.add(Step(text=f"reply {i}"))
        await h.turn(f"message {i}")
    window, controller, _ = await open_window(h)
    window.resize(900, 900)
    window.show()
    controller.model.load(h.runtime.snapshot(), (await h.transcript())[-4:], page=4)
    window.conversation.rebuild()
    await eventually(lambda: (qapp.processEvents(), not controller.model.has_earlier)[1])
    assert [i.text for i in controller.model.items][:1] == ["message 0"]
    window.close()


async def test_a_long_conversation_opens_at_its_end_and_follows_it(make, qapp):
    """More than a page of history: it opens on the newest messages and stays with them
    as more come, loading nothing earlier until the user scrolls up."""
    h: Harness = await make()
    await h.start()
    for i in range(51):  # 102 messages: one more page than is read at first
        h.core.add(Step(text=f"reply {i}"))
        await h.turn(f"message {i}")
    window, controller, _ = await open_window(h)
    window.resize(900, 600)
    window.show()
    view = window.conversation
    bar = view.verticalScrollBar()

    def at_end() -> bool:
        qapp.processEvents()
        return bar.maximum() > 0 and bar.value() == bar.maximum()

    await eventually(lambda: controller.model.has_earlier and at_end())
    await asyncio.sleep(0.1)
    assert at_end() and controller.model.has_earlier  # nothing loaded, still at the end
    h.core.add(Step(text="the newest reply"))
    window.input.setPlainText("one more")
    window._send()
    await eventually(lambda: widgets(window, AssistantBubble)[-1].item.text
                     == "the newest reply" and at_end())
    window.close()


async def test_scrolling_to_the_top_loads_earlier_messages_in_place(make, qapp):
    """No button: near the top, the page before comes in above, and what was on screen
    stays where it was."""
    h: Harness = await make()
    await h.start()
    for i in range(12):
        h.core.add(Step(text=f"reply {i}\n\n" + "A longer line of the reply. " * 12))
        await h.turn(f"message {i}")
    window, controller, _ = await open_window(h)
    window.resize(900, 600)
    window.show()
    controller.model.load(h.runtime.snapshot(), (await h.transcript())[-8:], page=8)
    view = window.conversation
    view.rebuild()
    view.refresh()
    bar = view.verticalScrollBar()

    def settled() -> bool:
        qapp.processEvents()
        return bar.maximum() > 0

    await eventually(settled)
    assert controller.model.has_earlier and view.loading_earlier.isHidden()
    first = next(w for w in view._widgets.values() if isinstance(w, UserBubble))
    bar.setValue(150)  # the user scrolls up near the top
    bar.setValue(120)  # and on, while the page is read
    qapp.processEvents()
    on_screen = first.mapTo(view.widget(), QPoint(0, 0)).y() - bar.value()
    await eventually(lambda: (qapp.processEvents(), not controller.model.has_earlier)[1])
    await eventually(lambda: (qapp.processEvents(), len(controller.model.items) == 24)[1])

    def where() -> int:
        qapp.processEvents()
        return first.mapTo(view.widget(), QPoint(0, 0)).y() - bar.value()

    await eventually(lambda: abs(where() - on_screen) <= 2)
    assert bar.value() > 0  # the earlier page is above, not jumped to
    await asyncio.sleep(0.4)  # held, then let go: still in place
    assert abs(where() - on_screen) <= 2 and view._anchor is None
    assert view.loading_earlier.isHidden()
    window.close()


async def test_a_running_group_shows_its_current_step(make, qapp):
    h: Harness = await make()
    h.tools.instant("look", "found")
    h.tools.hanging("wait")
    h.core.add(Step(calls=[call("look", {"step_summary": "Search the web"})]),
               Step(calls=[call("wait", {"step_summary": "Wait for the build"})]))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("go")
    await eventually(lambda: groups(window) and groups(window)[0].title.text()
                     == "Wait for the build" and groups(window)[0].state.text() == "running")
    (group,) = groups(window)  # "waiting" until the call starts, then "running"
    assert group.cancel.isVisibleTo(group)
    group.cancel.click()
    await eventually(lambda: not controller.model.busy)
    await eventually(lambda: group.title.text() == "Wait for the build")
    assert group.state.text() == "1 cancelled" and not group.cancel.isVisibleTo(group)


async def test_a_replaced_streaming_reply_stays_hidden(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="Reply text."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("q")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)

    def settled() -> bool:  # past the redraw delay of the streamed bubble
        qapp.processEvents()
        shown = [b for b in window.findChildren(AssistantBubble) if b.isVisible()]
        return shown == widgets(window, AssistantBubble)

    await eventually(settled)
    window.close()


async def test_a_burst_of_changes_is_laid_out_once(make, qapp, monkeypatch):
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    await asyncio.sleep(0)
    arranged = []
    original = window.conversation._arrange
    monkeypatch.setattr(window.conversation, "_arrange", lambda: (arranged.append(1), original()))
    for n in range(20):  # as a page of earlier messages arrives
        controller.model.notify(f"note {n}", "info")
    await asyncio.sleep(0)
    assert len(arranged) == 1 and window.conversation.items_layout.count() >= 20


async def test_tool_servers_are_added_edited_and_removed(make, qapp, keychain):
    from kaden.frontends.desktop.settings import McpDialog, ServerDialog

    h: Harness = await make(modules=ModuleState(running=RUNNING, work_folder="/start"))
    await h.start()
    window, _controller, _ = await open_window(h)
    window.show()  # dialogs and their confirmations need a visible parent
    window.open_tool_servers()  # the Tool servers page of Settings
    dialog = await eventually(lambda: window.mcp_dialog)
    assert isinstance(dialog, McpDialog) and dialog.isVisible()
    await eventually(lambda: dialog.empty.isVisible())
    dialog.add_button.click()
    server = dialog.findChild(ServerDialog)
    assert "trust" in server.warning.text()
    server.name.setText("github")
    server.target.setText("npx -y server-github")
    server.variables.setPlainText("GITHUB_TOKEN=ghp-1")
    server.save_button.click()
    await eventually(lambda: dialog.servers.count() == 1)
    assert keychain.store[("kaden", "mcp/github/GITHUB_TOKEN")] == "ghp-1"
    assert dialog.restart_button.isVisible()  # servers start with the next start
    dialog.servers.setCurrentRow(0)
    dialog.edit_button.click()
    server = [d for d in dialog.findChildren(ServerDialog) if d.isVisible()][-1]
    assert server.variables.toPlainText() == "GITHUB_TOKEN="  # the value stays hidden
    server.target.setText("not 'closed")
    server.save_button.click()
    await eventually(lambda: server.error.isVisible())
    assert "quotes" in server.error.text()
    server.reject()
    assert dialog.servers.currentRow() == 0 and dialog.remove_button.isEnabled()
    dialog.remove_button.click()
    [remove] = [b for b in message_box(dialog).buttons() if b.text() == "Remove"]
    remove.click()
    await eventually(lambda: dialog.servers.count() == 0)
    assert ("kaden", "mcp/github/GITHUB_TOKEN") not in keychain.store


async def test_a_server_list_read_before_a_save_does_not_replace_it(make, qapp, keychain):
    from kaden.api import McpServer
    from kaden.frontends.desktop.settings import McpDialog

    h: Harness = await make(modules=ModuleState(running=RUNNING, work_folder="/start"))
    await h.start()
    window, controller, _ = await open_window(h)
    release = asyncio.Event()
    settings = h.runtime.settings

    async def slow_settings() -> Any:  # the window's first read answers late
        current = await settings()
        await release.wait()
        return current

    h.runtime.settings = slow_settings  # type: ignore[method-assign]
    dialog = McpDialog(window, h.runtime, controller)
    dialog.refresh()
    h.runtime.settings = settings  # type: ignore[method-assign]
    shown = await dialog.save([McpServer("docs", url="https://d.example/mcp")])
    dialog._show(shown)
    release.set()
    await asyncio.sleep(0.05)
    assert dialog.servers.count() == 1  # the late, older list was ignored


async def test_a_memory_update_after_an_answer_is_shown_with_a_link(make, qapp):
    from kaden.api import Completion
    from kaden.frontends.desktop.messages import NoticeLine

    h: Harness = await make()

    async def maintain(complete: Completion) -> bool:
        conversation = h.runtime.snapshot().conversation
        if (await h.memory.history(conversation.id))[-1].role is not Role.ASSISTANT:
            return False
        h.store.save("Trip", "The Oslo trip", "Leaves Friday", None, conversation.id)
        return True

    h.memory.maintain_override = maintain
    h.core.add(Step(text="Have a good trip."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    controller.send("I leave for Oslo on Friday")
    line = await eventually(lambda: next(
        (w for w in window.conversation._widgets.values() if isinstance(w, NoticeLine)), None))
    assert "Memory updated: Trip" in line.text() and "Open memory" in line.text()
    line.linkActivated.emit("memory")
    await eventually(lambda: window.memory_dialog is not None
                     and window.memory_dialog.isVisible())
    window.close()


async def test_a_sub_session_sits_under_its_conversation_and_opens_in_place(
        make, qapp, tmp_path, child_env):
    from kaden.frontends.desktop.widgets import KIND_ROLE
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Write a haiku", "prompt": "Write a haiku", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Got it.")],
        [{"text": "Here is the haiku."}, {"text": "Shorter now."}])
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.show()
    await h.turn("Get me a haiku")
    await eventually(lambda: sessions.sessions and sessions.sessions[0].state == "done",
                     timeout=30)
    await window.fill_sidebar()
    kinds = [window.conversation_list.item(i).data(KIND_ROLE)
             for i in range(window.conversation_list.count())]
    assert kinds == ["group", "conversation", "session"]  # the project, then the tree
    row = window.conversation_list.item(2)
    assert row.text() == "Write a haiku" and "Done" in row.data(PREVIEW_ROLE)
    window._conversation_chosen(row)
    window._render_sidebar()  # the list changes while the child starts again
    current = window.conversation_list.currentItem()
    assert (current.data(KIND_ROLE), current.text()) == ("session", "Write a haiku")
    await eventually(lambda: window.controller is not window.home
                     and any(isinstance(i, AssistantItem) and "Here is the haiku." in i.text
                             for i in window.model.items), timeout=15)
    await asyncio.sleep(0.1)
    assert sessions._viewers[sessions.sessions[0].id] == 1
    current = window.conversation_list.currentItem()
    assert (current.data(KIND_ROLE), current.text()) == ("session", "Write a haiku")
    replies = sum(isinstance(i, AssistantItem) for i in window.model.items)
    window.input.setPlainText("Make it shorter")
    window._send()  # to the sub-session, started again on its conversation
    await eventually(lambda: sum(isinstance(i, AssistantItem) and bool(i.text)
                                 for i in window.model.items) > replies, timeout=15)
    assert any(getattr(i, "text", None) == "Make it shorter" for i in window.model.items)
    window._conversation_chosen(window.conversation_list.item(1))  # back to the parent
    assert window.controller is window.home
    assert window.model.conversation.id == h.conversation.id


async def test_the_windows_own_conversation_is_heard_while_a_sub_session_shows(
        make, qapp, tmp_path, child_env):
    """What is the window's (the list of conversations, whether a new chat can start)
    follows its own conversation, whatever the conversation area shows."""
    from kaden.frontends.desktop.widgets import KIND_ROLE
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Write a haiku", "prompt": "Write a haiku", "run_in_background": True}, id="s")]),
        Step(text="Started.")],
        [{"text": "Here is the haiku."}])
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.show()
    await h.turn("Get me a haiku")
    await eventually(lambda: sessions.sessions and sessions.sessions[0].state == "done",
                     timeout=30)
    await window.fill_sidebar()
    window._conversation_chosen(window.conversation_list.item(2))
    await eventually(lambda: window.controller is not window.home, timeout=15)

    def titles() -> list[str]:
        return [window.conversation_list.item(i).text()
                for i in range(window.conversation_list.count())
                if window.conversation_list.item(i).data(KIND_ROLE) == "conversation"]

    await h.runtime.rename_conversation(h.conversation.id, "Poems")  # as the sidebar does
    await eventually(lambda: titles() == ["Poems"])
    # The window's own conversation is idle: a new chat can start, whatever the
    # sub-session on screen is doing.
    assert window.new_button.isEnabled() and not window.switch_reason.isVisibleTo(window)


async def test_the_open_chat_clicked_again_while_another_opens_is_what_stays(
        make, qapp, tmp_path):
    """Last click wins: back to the chat that is open, before the other one has loaded."""
    h: Harness = await make()
    first = await h.chat("First")
    second = await h.chat("Second")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    assert controller.model.conversation.id == second.id
    window.open_conversation(first.id)
    window.open_conversation(second.id)  # changed their mind before it opened
    await eventually(lambda: window._target.conversation is None
                     and not window._target.opening)
    await asyncio.sleep(0.2)
    assert controller.model.conversation.id == second.id
    assert window.conversation_list.currentItem().data(Qt.ItemDataRole.UserRole) == second.id


async def test_clicks_in_a_row_open_the_last_one_and_not_each(make, qapp, tmp_path):
    """Only the newest conversation asked for is opened: the ones clicked past are not
    loaded on the way."""
    h: Harness = await make()
    chats = [await h.chat(name) for name in ("One", "Two", "Three", "Four")]
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    started: list[str | None] = []
    start = h.runtime.start

    async def counted(options: Any) -> Any:
        started.append(options.conversation_id)
        return await start(options)

    h.runtime.start = counted  # type: ignore[method-assign]
    for chat in chats[:3]:
        window.open_conversation(chat.id)
    window._render_sidebar()  # the last one clicked is highlighted before it has opened
    assert window.conversation_list.currentItem().text() == "Three"
    await eventually(lambda: controller.model.conversation.id == chats[2].id
                     and not window._target.opening)
    assert started == [chats[2].id]
    assert window.conversation_list.currentItem().data(Qt.ItemDataRole.UserRole) == chats[2].id


async def test_projects_group_the_sidebar_and_fold(make, qapp, tmp_path):
    from kaden.frontends.desktop.widgets import KIND_ROLE

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    one, two = tmp_path / "alpha", tmp_path / "beta"
    window._conversations = {
        "a": ConversationInfo("a", "First", 1.0, 3.0, folder=str(one)),
        "b": ConversationInfo("b", "Second", 1.0, 2.0, folder=str(two)),
        "c": ConversationInfo("c", "Third", 1.0, 1.0, folder=str(one))}
    window._render_sidebar()
    rows = [(window.conversation_list.item(i).data(KIND_ROLE),
             window.conversation_list.item(i).text())
            for i in range(window.conversation_list.count())]
    assert rows == [("group", "alpha"), ("conversation", "First"), ("conversation", "Third"),
                    ("group", "beta"), ("conversation", "Second")]
    window._conversation_chosen(window.conversation_list.item(0))  # fold alpha
    assert [window.conversation_list.item(i).text()
            for i in range(window.conversation_list.count())] == ["alpha", "beta", "Second"]


async def test_child_rows_have_a_menu(make, qapp, tmp_path, child_env):
    from kaden.frontends.desktop.widgets import KIND_ROLE
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Tidy the notes", "prompt": "Tidy the notes", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Thanks.")],
        [{"text": "Done."}])
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.show()
    await h.turn("Hi")
    [child] = sessions.sessions
    await eventually(lambda: child.state == "done", timeout=30)
    await window.fill_sidebar()
    menu = window.session_menu(child)
    assert [a.text() for a in menu.actions()] == [
        "Open", "Change spending limit…", "Rename…", "Archive", "Delete…"]
    sessions.rename(child, "Notes")
    assert any(window.conversation_list.item(i).text() == "Notes"
               and window.conversation_list.item(i).data(KIND_ROLE) == "session"
               for i in range(window.conversation_list.count()))


async def test_a_notice_from_a_child_wakes_the_open_conversation(make, qapp, tmp_path):
    from kaden.frontends.sessions import SubSessions

    h: Harness = await make()
    h.core.add(Step(text="Noted."))
    info = await h.start()
    sessions = SubSessions(tmp_path)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    assert window.home is controller
    sessions.notes[info.id] = ["Sub-session 1 (x) ended a turn: done."]
    sessions._notify()
    await eventually(lambda: info.id in h.store.conversations and any(
        "Sub-session 1 (x) ended a turn" in str(m.blocks) and not m.from_user
        for m in h.store.conversations[info.id].messages))
    assert sessions.notes == {}


def test_long_call_details_are_clipped_until_shown(qapp):
    from kaden.frontends.desktop.widgets import Detail

    brief = "\n".join(f"Line {n} of a long sub-session brief." for n in range(12))
    detail = Detail(brief)
    assert detail.label.text().endswith("…") and "Line 5" not in detail.label.text()
    assert detail.toggle.isVisibleTo(detail) and detail.toggle.text() == "Show all"
    detail.toggle.click()
    assert detail.label.text() == brief and detail.toggle.text() == "Show less"
    detail.toggle.click()
    assert "Line 5" not in detail.label.text()
    short = Detail("ls -la")
    assert short.label.text() == "ls -la" and not short.toggle.isVisibleTo(short)


async def test_settings_set_the_limit_per_sub_session(make, qapp, tmp_path):
    from kaden.frontends.sessions import SubSessions

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    sessions = SubSessions(tmp_path)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0,
                            sessions)
    assert dialog.child_limit.text() == ""  # none, unless the user sets one
    assert dialog.child_limit.placeholderText() == "No limit"
    dialog.child_limit.setText("4")
    dialog.save_button.click()  # a limit where there was none: nothing to confirm
    await eventually(lambda: sessions.limit_usd == 4)
    assert SubSessions(tmp_path).limit_usd == 4
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0,
                            sessions)
    assert dialog.child_limit.text() == "4"
    dialog.child_limit.setText("")
    dialog.save_button.click()  # removing it asks first, as raising does
    box = message_box(dialog)
    assert "removes the limit per sub-session" in box.informativeText()
    [save] = [b for b in box.buttons() if b.text() == "Save"]
    save.click()
    await eventually(lambda: sessions.limit_usd is None)
    assert SubSessions(tmp_path).limit_usd is None


async def test_a_long_notice_is_folded(make, qapp):
    from kaden.frontends.desktop.messages import NoticeLine
    from kaden.frontends.desktop.widgets import Detail

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    brief = "Ambient started: You are Mira, who follows Gen.G.\n\nYou like old maps and bad puns."
    assert isinstance(window.conversation._widget_for(NoticeItem(brief)), Detail)
    folded = window.conversation._widget_for(NoticeItem(brief))
    assert folded.label.text() == "Ambient started: You are Mira, who follows Gen.G.…"
    assert isinstance(window.conversation._widget_for(NoticeItem("Time has passed.")), NoticeLine)


async def test_the_menus_live_behind_two_buttons_and_their_shortcuts_still_work(make, qapp):
    import getpass

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    assert not window.findChildren(QMenuBar)
    texts = [a.text() for a in window.menu_button.menu().actions() if a.text()]
    assert texts == ["&New chat", "New chat in another &folder…", "S&top",
                     "&View", "&Model"]
    profile = window.profile_button.menu()
    window._fill_profile_header()
    texts = [a.text() for a in profile.actions() if a.text() and a.isVisible()]
    assert texts[0].startswith(getpass.getuser())
    assert texts[1:4] == ["&Settings…", "&Memory…", "&Tool servers (MCP)…"]
    assert texts[-2:] == ["&Help", "&Quit"]
    shortcuts = {s.toString() for a in window.actions() for s in a.shortcuts()}
    assert {"Ctrl+N", "Ctrl+,", "Esc"} <= shortcuts
    window.gear_button.click()  # the click's `checked` is not a page name
    dialog = await eventually(lambda: window._dialog)
    await eventually(dialog.isVisible)
    assert dialog.nav.currentRow() == dialog.page_names().index("CHATS") + 1  # its General


async def test_the_window_has_rounded_corners_and_a_shadow_unless_maximized(make, qapp):
    from kaden.frontends.desktop.frame import RoundedCorners

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    s = RoundedCorners.SHADOW  # the margin around the frame, where the shadow is drawn
    for shown in (window, dialog):
        shown.resize(900, 700)
        shown.show()
        qapp.processEvents()
        assert shown.contentsRect().getRect() == (s, s, 900 - 2 * s, 700 - 2 * s)
        image = shown.grab().toImage()
        for x, y in ((0, 0), (899, 0), (0, 699), (899, 699), (450, 0), (0, 350)):
            assert image.pixelColor(x, y).alpha() == 0  # the desktop shows through
        assert image.pixelColor(s, s).alpha() < 255  # the frame's corner is rounded
        for x, y in ((450, s - 2), (s - 2, 350), (901 - s, 350), (450, 701 - s)):
            pixel = image.pixelColor(x, y)  # just outside the frame: its shadow
            assert 0 < pixel.alpha() < 255 and pixel.lightness() == 0
        assert image.pixelColor(450, 350).alpha() == 255
        assert image.pixelColor(450, s).alpha() == 255 == image.pixelColor(s, 350).alpha()
        assert image.pixelColor(880 - s, 692 - s).alpha() == 255  # the window's background
    window.showMaximized()
    qapp.processEvents()
    assert window.grab().toImage().pixelColor(0, 0).alpha() == 255
    assert window.contentsRect() == window.rect()  # no shadow at the screen's edge


async def test_the_window_draws_its_own_title_bar(make, qapp):
    from PySide6.QtCore import QPoint

    from kaden.frontends.desktop.frame import DragArea

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert set(window.window_buttons) == {"minimize", "maximize", "close"}
    assert window.findChildren(DragArea)  # the header and the sidebar's top row
    window.resize(800, 600)
    window.show()
    edges = window._edges.edges
    frame = window.contentsRect()  # the window without its shadow
    left, right, bottom = frame.left(), frame.right(), frame.bottom()
    assert edges(window.mapToGlobal(QPoint(left + 2, 300))) == Qt.Edge.LeftEdge
    assert edges(window.mapToGlobal(QPoint(right, bottom))) == (Qt.Edge.RightEdge
                                                               | Qt.Edge.BottomEdge)
    assert not edges(window.mapToGlobal(QPoint(400, 300)))
    # The shadow next to the frame resizes too; further out it is not the window's.
    assert edges(window.mapToGlobal(QPoint(left - 5, 300))) == Qt.Edge.LeftEdge
    assert not edges(window.mapToGlobal(QPoint(2, 300)))
    # A scroll bar along the edge keeps all but the outermost pixels for itself.
    bar = window.conversation.verticalScrollBar()
    assert edges(window.mapToGlobal(QPoint(right - 4, 300))) == Qt.Edge.RightEdge
    assert not edges(window.mapToGlobal(QPoint(right - 4, 300)), bar)
    assert edges(window.mapToGlobal(QPoint(right, 300)), bar) == Qt.Edge.RightEdge
    window.window_buttons["maximize"].click()
    await eventually(lambda: window.isMaximized())
    assert window.window_buttons["maximize"].toolTip() == "Restore"
    assert not edges(window.mapToGlobal(QPoint(2, 300)))  # maximized: nothing to resize
    window.window_buttons["maximize"].click()
    await eventually(lambda: not window.isMaximized())


async def test_the_edges_watch_their_own_window_only(make, qapp, monkeypatch):
    """Not every event of the app: a filter on the whole app made PySide build a Python
    object for each, and the board's web engine view has objects it cannot (it crashed
    on a hover). Its own native window gets every mouse event it needs first."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QWidget

    from kaden.frontends.desktop.frame import WindowEdges

    seen: list[object] = []
    real = WindowEdges.eventFilter

    def spy(self, watched, event):
        if event.type() == QEvent.Type.MouseMove:
            seen.append(watched)
        return real(self, watched, event)
    monkeypatch.setattr(WindowEdges, "eventFilter", spy)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.resize(800, 600)
    window.show()
    other = QWidget()  # another window of the app, as the board is
    other.show()

    def move(target) -> None:
        QApplication.sendEvent(target, QMouseEvent(
            QEvent.Type.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    move(other)
    move(other.windowHandle())
    assert seen == []
    move(window.windowHandle())
    assert seen == [window.windowHandle()]
    other.close()
    window.close()


async def test_the_model_picker_under_the_message_box_shows_the_models_name(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    await window.refresh_models()
    assert window.model_button.text() == "Fake One"  # its name, not its id
    assert window.model_button.menu() is window.model_menu
    line = window.input.fontMetrics().lineSpacing()
    assert line <= window.input.height() < 2 * line  # one slim row while empty
    window.input.setPlainText("one\ntwo\nthree")
    assert window.input.height() >= 3 * line  # and it grows with the text


async def test_the_permission_picker_tightens_at_once_and_asks_before_loosening(make, qapp):
    h: Harness = await make(permissions=PermissionPolicy.ALLOW_READ_ONLY)
    await h.start()
    window, _controller, _ = await open_window(h)
    window.show()
    window._refresh_status()
    assert window.permissions_button.text() == "Read only"
    window.choose_permissions(PermissionPolicy.ASK)  # stricter: no question
    await eventually(lambda: window.permissions_button.text() == "Ask first")
    assert (await h.runtime.settings()).permissions == PermissionPolicy.ASK
    window.choose_permissions(PermissionPolicy.AUTO)  # looser: asks first
    box = message_box(window)
    [allow] = [b for b in box.buttons() if b.text() == "Allow"]
    allow.click()
    await eventually(lambda: window.permissions_button.text() == "Auto")
    assert window.permission_actions[PermissionPolicy.AUTO].isChecked()


async def test_deleting_a_conversation_deletes_its_sub_sessions(make, qapp, tmp_path, child_env):
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Write a haiku", "prompt": "Write a haiku", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Got it.")],
        [{"text": "Done."}])
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.show()
    await h.turn("Go")
    [child] = sessions.sessions
    await eventually(lambda: child.state == "done", timeout=30)
    # the parent answers the child's report; a busy conversation cannot be deleted
    await eventually(lambda: len(h.core.requests) == 3
                     and h.runtime.snapshot().state == AgentState.IDLE, timeout=10)
    parent_info = h.conversation
    await window.fill_sidebar()
    window.delete_conversation(window.conversation_info(parent_info.id))
    box = message_box(window)
    assert "Its sub-session stops and is deleted too." in box.informativeText()
    [delete] = [b for b in box.buttons() if b.text() == "Delete"]
    delete.click()
    await eventually(lambda: not sessions.sessions, timeout=20)
    assert not child.data_dir.exists()


async def test_settings_ask_no_key_for_a_provider_without_one(make, qapp):
    """A local model needs no key: the field is off while it is the chosen provider."""
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, fake_settings(), [], 0.0)
    assert dialog.api_key.isEnabled()  # Claude
    dialog.modules["core"].setCurrentIndex(dialog.modules["core"].findData("local"))
    assert not dialog.api_key.isEnabled()


async def test_settings_has_sections_with_memory_and_tool_servers(make, qapp):
    """The app's pages, then the chats'; Ambient's group only while it runs. The headings
    are never selected."""
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    assert dialog.page_names() == [
        "KADEN", "Appearance", "Voice", "Mascot",
        "CHATS", "General", "Spending", "Permissions", "Instructions", "Memory", "Tool servers"]
    for heading in (0, 4):
        assert not dialog.nav.item(heading).flags() & Qt.ItemFlag.ItemIsSelectable
    assert dialog.nav.currentItem().text() == "General"
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    dialog.show_page("Memory")
    assert dialog.stack.currentWidget() is dialog.memory
    dialog.show_page("Mascot")  # of the app's group
    assert dialog.stack.currentWidget().isAncestorOf(dialog.mascot_rows.size)
    dialog.show_page("Instructions")
    assert dialog.instructions.isVisibleTo(dialog.stack.currentWidget())


async def test_the_close_button_reaches_the_top_right_corner(make, qapp):
    from PySide6.QtCore import QPoint

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.resize(1000, 700)
    window.show()
    await asyncio.sleep(0.05)
    frame = window.contentsRect()  # the window without its shadow
    assert window.childAt(frame.topRight()) is window.window_buttons["close"]
    for name, button in window.window_buttons.items():
        assert button.mapTo(window, QPoint(0, 0)).y() == frame.top(), name  # reaches the top
        # Small, as a title bar's are: not as tall as the header they sit in.
        assert button.height() <= 30 and button.width() <= 40, name
        assert button.height() < window.title_label.parentWidget().height(), name
    window.close()


async def test_a_new_chat_stays_out_of_the_sidebar_until_its_first_message(make, qapp):
    h: Harness = await make()
    h.core.add(Step(text="hi"))
    await h.start()
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    assert entries(window) == []
    controller.send("hello there")
    await eventually(lambda: entries(window) == ["hello there"])


async def test_leaving_an_unused_chat_leaves_nothing(make, qapp):
    h: Harness = await make()
    talked = await h.start()
    await h.turn("Pack for Oslo")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    window.new_action.trigger()
    await eventually(lambda: controller.model.conversation.id != talked.id)
    await window.fill_sidebar()
    assert entries(window) == ["Pack for Oslo"]
    window.open_conversation(talked.id)
    await eventually(lambda: controller.model.conversation.id == talked.id)
    assert [c.id for c in await h.runtime.list_conversations()] == [talked.id]


async def test_the_clicked_conversation_stays_highlighted_while_it_opens(make, qapp):
    h: Harness = await make()
    target = await h.chat("Target")
    await h.chat("Current")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    history = h.runtime.history

    async def slow_history(*args: Any, **kwargs: Any) -> Any:  # as SQLite, in a thread
        await asyncio.sleep(0.1)
        return await history(*args, **kwargs)

    h.runtime.history = slow_history  # type: ignore[method-assign]
    window.open_conversation(target.id)
    await asyncio.sleep(0.03)
    assert controller.model.conversation.id != target.id  # still opening
    window._render_sidebar()  # any refresh meanwhile: sub-sessions, a rename
    assert window.conversation_list.currentItem().text() == "Target"
    await eventually(lambda: controller.model.conversation.id == target.id)
    await window.fill_sidebar()
    assert window.conversation_list.currentItem().text() == "Target"


async def test_nothing_is_highlighted_while_a_new_chat_opens(make, qapp):
    h: Harness = await make()
    await h.chat("Current")
    window, _controller, _ = await open_window(h)
    await window.fill_sidebar()
    assert window.conversation_list.currentItem().text() == "Current"
    window.open_conversation(None)
    window._render_sidebar()
    assert window.conversation_list.currentItem() is None


async def test_one_click_switches_once_where_a_click_also_activates(make, qapp):
    h: Harness = await make()
    target = await h.chat("Target")
    await h.chat("Current")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    starts: list[Any] = []
    start = h.runtime.start

    async def counting(options: Any) -> Any:
        starts.append(options)
        return await start(options)

    h.runtime.start = counting  # type: ignore[method-assign]
    lst = window.conversation_list
    row = next(lst.item(i) for i in range(lst.count()) if lst.item(i).text() == "Target")
    lst.itemClicked.emit(row)
    lst.itemActivated.emit(row)  # KDE activates on a single click too
    await eventually(lambda: controller.model.conversation.id == target.id)
    await asyncio.sleep(0.05)
    assert len(starts) == 1


async def test_leaving_a_sub_session_for_its_parent_never_shows_the_old_chat(
        make, qapp, tmp_path, child_env):
    """Open chat A, a sub-session of chat B, then B: A must not light up on the way."""
    from PySide6.QtWidgets import QListWidgetItem

    from kaden.frontends.desktop.widgets import KIND_ROLE
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Research", "prompt": "Research", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Noted.")], [{"text": "Done."}])
    await h.turn("Start research")
    parent_id = h.conversation.id
    await eventually(lambda: sessions.sessions and sessions.sessions[0].state == "done",
                     timeout=30)
    await eventually(lambda: len(h.core.requests) == 3  # the parent read the notice
                     and h.runtime.snapshot().state == AgentState.IDLE, timeout=15)
    await h.chat("Test message")  # now the open chat
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    await window.fill_sidebar()
    lst = window.conversation_list

    def row(kind: str, match: Callable[[QListWidgetItem], bool]) -> QListWidgetItem:
        return next(lst.item(i) for i in range(lst.count())
                    if lst.item(i).data(KIND_ROLE) == kind and match(lst.item(i)))

    window._conversation_chosen(row("session", lambda r: True))
    await eventually(lambda: window._viewing is not None, timeout=15)
    highlighted: list[str] = []
    lst.currentItemChanged.connect(
        lambda now, _: now is not None and highlighted.append(now.text()))
    window._conversation_chosen(
        row("conversation", lambda r: r.data(Qt.ItemDataRole.UserRole) == parent_id))
    await eventually(lambda: controller.model.conversation.id == parent_id)
    await window.fill_sidebar()
    assert "Test message" not in highlighted


async def test_enter_opens_the_selected_conversation(make, qapp):
    h: Harness = await make()
    target = await h.chat("Target")
    await h.chat("Current")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    lst = window.conversation_list
    lst.setCurrentItem(next(lst.item(i) for i in range(lst.count())
                            if lst.item(i).text() == "Target"))
    QTest.keyClick(lst, Qt.Key.Key_Return)
    await eventually(lambda: controller.model.conversation.id == target.id)


async def test_a_failed_load_does_not_stop_later_switches(make, qapp):
    h: Harness = await make()
    first = await h.chat("First")
    await h.chat("Current")
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    history = h.runtime.history
    failures = [KeyError("gone")]

    async def failing_once(*args: Any, **kwargs: Any) -> Any:
        if failures:
            raise failures.pop()
        return await history(*args, **kwargs)

    h.runtime.history = failing_once  # type: ignore[method-assign]
    window.open_conversation(first.id)
    await eventually(lambda: not window._target.opening)
    window.open_conversation(None)
    await eventually(lambda: controller.model.conversation.id != first.id
                     and not window._target.opening)


async def test_a_sub_session_still_opening_gives_way_to_a_later_click(
        make, qapp, tmp_path, child_env):
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Research", "prompt": "Research", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Noted.")], [{"text": "Done."}])
    await h.turn("Start research")
    await eventually(lambda: sessions.sessions and sessions.sessions[0].state == "done"
                     and len(h.core.requests) == 3
                     and h.runtime.snapshot().state == AgentState.IDLE, timeout=30)
    parent_id = h.conversation.id
    await h.chat("Other")  # the open chat
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    await window.fill_sidebar()
    child = sessions.sessions[0]
    opened = sessions.open

    async def slow_open(session: Any) -> Any:  # a stopped child starting again
        await asyncio.sleep(0.2)
        return await opened(session)

    sessions.open = slow_open  # type: ignore[method-assign]
    window.open_session(child)
    window.open_conversation(parent_id)  # changed their mind meanwhile
    await asyncio.sleep(0.5)
    assert window._viewing is None and window.controller is window.home
    # released, not left open (the child may still be starting on a busy machine)
    await eventually(lambda: sessions._viewers.get(child.id, 0) == 0)
    assert controller.model.conversation.id == parent_id
    assert window.conversation_list.currentItem().data(Qt.ItemDataRole.UserRole) == parent_id


async def test_the_open_chat_clicked_while_a_sub_session_opens_stays(
        make, qapp, tmp_path, child_env):
    """What was asked for last is what shows, also when it is already on screen."""
    from tests.test_sub_sessions import parent

    h, sessions = await parent(make, tmp_path, [
        Step(calls=[call("Agent", {"description": "Research", "prompt": "Research", "run_in_background": True}, id="s")]),
        Step(text="Started."), Step(text="Noted.")], [{"text": "Done."}])
    await h.turn("Start research")
    await eventually(lambda: sessions.sessions and sessions.sessions[0].state == "done"
                     and len(h.core.requests) == 3
                     and h.runtime.snapshot().state == AgentState.IDLE, timeout=30)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, sessions=sessions)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    await window.fill_sidebar()
    child = sessions.sessions[0]
    opened = sessions.open
    starts: list[Any] = []
    start = h.runtime.start

    async def slow_open(session: Any) -> Any:
        await asyncio.sleep(0.2)
        return await opened(session)

    async def counting(options: Any) -> Any:
        starts.append(options)
        return await start(options)

    sessions.open = slow_open  # type: ignore[method-assign]
    h.runtime.start = counting  # type: ignore[method-assign]
    lst = window.conversation_list
    window.open_session(child)
    assert lst.currentItem().text() == child.name  # highlighted while it opens
    window.open_session(child)  # a second click on it asks for nothing new
    window._conversation_chosen(next(
        lst.item(i) for i in range(lst.count())
        if lst.item(i).data(Qt.ItemDataRole.UserRole) == h.conversation.id))
    await asyncio.sleep(0.5)
    assert window._viewing is None and window.controller is window.home and not starts
    await eventually(lambda: sessions._viewers.get(child.id, 0) == 0)
    assert lst.currentItem().data(Qt.ItemDataRole.UserRole) == h.conversation.id


async def test_a_new_chat_offers_its_folder_and_recent_ones(make, qapp, tmp_path):
    default, project, other = (tmp_path / n for n in ("default", "project", "other"))
    for folder in (default, project, other):
        folder.mkdir()
    tools = FakeTools()
    tools.folders = []
    h: Harness = await make(tools=tools, modules=ModuleState(work_folder=str(default)))
    h.core.add(Step(text="hi"))
    await h.chat("In project", folder=str(project))
    await h.chat("In other", folder=str(other))
    await h.start()  # a new chat: no folder is chosen for it yet
    window, controller, _ = await open_window(h)
    await window.fill_sidebar()
    window._refresh_status()
    button = window.folder_button
    assert not button.isHidden() and button.text().strip(" ⌄") == "Choose folder"
    assert button.toolTip() == "" and window.title_label.toolTip() == ""
    menu = button.menu()
    menu.aboutToShow.emit()
    labels = [a.text() for a in menu.actions() if a.text()]
    assert labels == ["other", "project", "Choose folder…"]
    assert [a.text() for a in menu.actions() if a.isChecked()] == []
    window.input.setPlainText("hello there")
    window._send()  # no folder yet: the message stays and the folders are offered
    assert menu.isVisible() and window.input.toPlainText() == "hello there"
    assert not h.core.requests and controller.model.items == []
    menu.hide()
    refused: list[bool] = []
    controller.send("said aloud", spoken=True, refused=lambda: refused.append(True))
    assert refused == [True] and menu.isVisible()  # nor by voice, which listens again
    await asyncio.sleep(0.1)
    assert not h.core.requests and controller.model.items == []
    menu.hide()
    next(a for a in menu.actions() if a.text() == "project").trigger()
    await eventually(lambda: controller.model.conversation.folder == str(project))
    await eventually(lambda: button.text().split()[0] == "project")
    assert button.toolTip().endswith(str(project))
    assert window.input.toPlainText() == "hello there"
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions() if a.isChecked()] == ["project"]
    controller.send("hello")
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)
    assert button.isHidden()  # chosen with the first message; the header shows it after
    task = controller.open_conversation(None)  # the next new chat asks again
    await task
    await eventually(lambda: not button.isHidden())
    assert button.text().strip(" ⌄") == "Choose folder"


async def test_the_folder_a_new_chat_starts_with_can_be_chosen_as_it_is(make, qapp, tmp_path):
    """Choosing the folder the chat already has counts as choosing."""
    tools = FakeTools()
    tools.folders = []
    h: Harness = await make(tools=tools, modules=ModuleState(work_folder=str(tmp_path)))
    h.core.add(Step(text="hi"))
    await h.start()
    window, controller, _ = await open_window(h)
    window.folder_chosen(str(tmp_path))
    await eventually(lambda: window.folder_button.text().split()[0] == tmp_path.name)
    window.input.setPlainText("hello")
    window._send()
    await eventually(lambda: widgets(window, AssistantBubble) and not controller.model.busy)


async def test_the_checklist_is_part_of_the_conversation(make, qapp):
    """It sits under the newest message while the agent works and is gone when it stops."""
    from kaden.frontends.desktop.messages import PlanCard
    from kaden.frontends.viewmodel import ChecklistItem, Phase, ToolItem

    h: Harness = await make()
    plan = [{"content": "Read the code", "activeForm": "Read the code", "status": "in_progress"}, {"status": "pending", "content": "Fix the bug", "activeForm": "Fix the bug"}]
    later = [{"content": "Read the code", "activeForm": "Read the code", "status": "completed"},
             {"content": "Fix the bug", "activeForm": "Fix the bug", "status": "in_progress"}]
    h.core.add(Step(calls=[call("TodoWrite", {"todos": plan})]),
               Step(calls=[call("TodoWrite", {"todos": later}), call("look", {"q": 1})]))
    h.tools.hanging("look")
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("fix the bug")
    items = controller.model.items
    await eventually(lambda: any(isinstance(i, ToolItem) and i.phase is Phase.RUNNING
                                 for i in items))
    lists = [i for i in items if isinstance(i, ChecklistItem)]
    assert len(lists) == 1 and items[-1] is lists[0]  # under the step that came after it
    card = window.conversation._widgets[id(lists[0])]
    assert isinstance(card, PlanCard) and window.conversation.isAncestorOf(card)
    assert card.rows() == [("done", "Read the code"), ("doing", "Fix the bug")]
    controller.stop()
    await eventually(lambda: not controller.model.busy)
    await eventually(lambda: not any(isinstance(i, ChecklistItem) for i in items))
    assert id(lists[0]) not in window.conversation._widgets


async def test_dropped_files_wait_above_the_message_box_and_go_with_the_message(
        make, qapp, tmp_path):
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QColor, QImage

    from kaden.api import File, Image
    from kaden.frontends.viewmodel import UserItem

    picture = tmp_path / "shot.png"
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    image.save(str(picture))
    note = tmp_path / "notes.txt"
    note.write_text("Buy oat milk.")
    h: Harness = await make()
    h.core.add(Step(text="A teal picture and a shopping note."))
    await h.start()
    window, controller, _ = await open_window(h)
    dropped = QMimeData()
    dropped.setUrls([QUrl.fromLocalFile(str(picture)), QUrl.fromLocalFile(str(note))])
    assert window.input.canInsertFromMimeData(dropped)
    window.input.insertFromMimeData(dropped)  # a drop on the box, or a paste of files
    assert window.input.toPlainText() == ""  # attached, not typed in as paths
    assert window.attachments.paths() == [str(picture), str(note)]
    shot, text = window.attachments.chips
    assert shot.preview is not None and not shot.preview.pixmap().isNull()  # a small preview
    assert shot.preview.pixmap().width() <= 56 and text.preview is None
    text.remove.click()  # one can be taken off again
    assert window.attachments.paths() == [str(picture)]
    window.attachments.add([str(note)])
    window._paste_image(image)  # a picture copied from elsewhere
    await eventually(lambda: len(window.attachments.paths()) == 3)
    window.input.setPlainText("what are these?")
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    assert window.attachments.paths() == [] and window.attachments.isHidden()
    await eventually(lambda: not controller.model.busy and h.core.requests)
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    sent = h.core.requests[0].messages[0]
    assert [type(b).__name__ for b in sent.blocks] == ["Text", "Image", "File", "Image"]
    [mine] = [i for i in controller.model.items if isinstance(i, UserItem)]
    assert [type(a) for a in mine.attachments] == [Image, File, Image]
    bubble = window.conversation._widgets[id(mine)]
    assert len(bubble.images) == 2 and [f.text() for f in bubble.files] == ["notes.txt"]
    assert not bubble.images[0].pixmap().isNull()


def test_a_sent_pdf_shows_by_its_name(qapp):
    from kaden.api import Document
    from kaden.frontends.viewmodel import UserItem

    bubble = UserBubble(UserItem("summarize", "m1", attachments=(
        Document("/home/me/report.pdf", "JVBERi0=", "Sales rose", 2),)))
    assert [f.text() for f in bubble.files] == ["report.pdf"] and not bubble.images
    assert bubble.files[0].toolTip() == "/home/me/report.pdf"


def test_a_reply_shows_copy_and_its_age_on_hover(qapp):
    import time

    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEnterEvent

    bubble = AssistantBubble(AssistantItem(text="Hello **there**", final=True,
                                           created_at=time.time() - 125))
    assert not bubble.footer.isVisible() and bubble.footer.sizePolicy().retainSizeWhenHidden()
    bubble.show()
    QApplication.sendEvent(bubble, QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
    assert bubble.footer.isVisible() and bubble.age.text() == "2 minutes ago"
    bubble.copy.click()
    assert QApplication.clipboard().text() == "Hello **there**"
    QApplication.sendEvent(bubble, QEvent(QEvent.Type.Leave))
    assert not bubble.footer.isVisible()


def test_relative_age_reads_like_a_person_would_say_it():
    from kaden.frontends.viewmodel import relative_age

    now = 1_000_000.0
    assert relative_age(now - 20, now) == "just now"
    assert relative_age(now - 60, now) == "1 minute ago"
    assert relative_age(now - 3 * 3600, now) == "3 hours ago"


async def test_sidebar_tooltips_show_only_the_full_title(make, qapp, tmp_path):
    from kaden.frontends.sessions import SubSession

    h: Harness = await make()
    talked = await h.start()
    await h.turn("A long first message that reads as the title of this conversation")
    window, _controller, _ = await open_window(h)
    session = SubSession("1", "Research the full bracket\n\nTips: lots of detail", talked.id,
                         tmp_path / "s1")

    class Sessions:
        listeners: list = []  # noqa: RUF012

        def of(self, conversation_id, include_archived=False):
            return (session,) if conversation_id == talked.id else ()

    window.sessions = Sessions()
    await window.fill_sidebar()
    lst = window.conversation_list
    tips = [lst.item(i).toolTip() for i in range(lst.count())]
    assert tips == ["A long first message that reads as the title of this conversation",
                    "Research the full bracket"]  # the brief's first line, not all of it


def test_a_long_message_wraps_inside_its_bubble(qapp):
    from kaden.frontends.viewmodel import UserItem

    text = ("ayo i jus added a planning tool like u can make a roadmap while working on "
            "some task and it shows as a checklist")
    bubble = UserBubble(UserItem(text, "m1"))
    bubble.resize(600, 200)
    bubble.show()
    qapp.processEvents()
    padding = bubble.bubble.layout().contentsMargins()
    room = bubble.bubble.width() - padding.left() - padding.right()
    assert bubble.text.width() <= room  # nothing cut at the right edge
    assert bubble.text.minimumWidth() <= room
    bubble.close()


async def test_a_line_says_kaden_is_thinking_before_anything_streams(make, qapp):
    from kaden.api import ReasoningDelta, StateChanged

    h = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    assert window.conversation.waiting_line.isHidden()
    controller.model.apply(StateChanged(AgentState.THINKING))
    assert not window.conversation.waiting_line.isHidden() and window.conversation.waiting_line.text() == "Thinking…"
    controller.model.apply(ReasoningDelta("Looking at the files"))
    assert window.conversation.waiting_line.isHidden()  # the reply's own Thinking… line shows now
    controller.model.apply(StateChanged(AgentState.IDLE))
    assert window.conversation.waiting_line.isHidden()


async def test_thinking_counts_its_seconds_from_when_it_began(make, qapp):
    """The seconds count from when the model was asked, before any of its thinking
    streams (a summary of it may come only at the end), and go on in the reply's line."""
    from kaden.api import ReasoningDelta, StateChanged

    h = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    model, line = controller.model, window.conversation.waiting_line
    model.apply(StateChanged(AgentState.THINKING))
    assert model.thinking_since is not None
    model.thinking_since -= 5  # five seconds on
    window.conversation.tick_waiting()
    assert line.text() == "Thinking… 5s"
    assert window.conversation.waiting_timer.isActive()
    model.apply(ReasoningDelta("Looking at the files"))
    reply = next(i for i in model.items if isinstance(i, AssistantItem))
    assert reply.thinking_since == model.thinking_since  # the same start, not a new one
    model.apply(StateChanged(AgentState.IDLE))
    window.conversation.refresh()
    assert not window.conversation.waiting_timer.isActive()
    # A view opened while it already thinks counts from when it opened.
    snapshot = h.runtime.snapshot()
    model.load(replace(snapshot, state=AgentState.THINKING), [])
    assert model.thinking_since is not None
    model.load(replace(snapshot, state=AgentState.IDLE), [])
    assert model.thinking_since is None


def test_thinking_says_so_while_it_streams(qapp):
    item = AssistantItem(reasoning="Looking at the files")
    bubble = AssistantBubble(item)
    assert not bubble.thinking.isHidden() and bubble.thinking.text() == "Thinking…"
    item.text, item.final = "Done.", True
    bubble.refresh()
    assert bubble.thinking.text() == "Thought"  # it is over; how long is not known
    item.thought_s = 3.6
    bubble.refresh()
    assert bubble.thinking.text() == "Thought for 4s"
    item.thought_s = 75.2
    bubble.refresh()
    assert bubble.thinking.text() == "Thought for 1m 15s"


def test_the_thinking_line_unfolds_what_was_thought(qapp):
    bubble = AssistantBubble(AssistantItem("Done.", "Looking at the files", final=True))
    assert bubble.reasoning.isHidden()
    # No wider than its words and the chevron close behind them.
    words = bubble.thinking.fontMetrics().horizontalAdvance(bubble.thinking.text())
    assert bubble.thinking.sizeHint().width() == words + 16
    bubble.thinking.click()
    assert not bubble.reasoning.isHidden() and bubble.reasoning.text() == "Looking at the files"


def test_a_scroll_bar_takes_clicks_across_its_whole_width(qapp):
    """Also on its outermost pixel, where the pointer lands at the edge of the screen."""
    from PySide6.QtWidgets import QScrollArea

    theme.apply(qapp, dark=True)
    area = QScrollArea()
    area.setWidget(QLabel("line\n" * 400))
    area.resize(300, 300)
    area.show()
    qapp.processEvents()
    bar = area.verticalScrollBar()
    for x in (0, bar.width() - 1):
        bar.setValue(0)
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(x, bar.height() - 20))
        assert bar.value() > 0  # it paged down


async def test_add_files_picks_files_to_go_with_the_message(make, qapp, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    note = tmp_path / "note.txt"
    note.write_text("hello")
    assert window.attach_button.toolTip() == "Add files"
    window.attach_button.click()
    dialog = window.file_dialog
    assert dialog is not None and dialog.fileMode() is QFileDialog.FileMode.ExistingFiles
    dialog.filesSelected.emit([str(note)])
    dialog.close()
    assert window.attachments.paths() == [str(note)]


async def test_the_agents_questions_are_answered_from_a_card(make, qapp):
    from kaden.frontends.desktop.prompts import QuestionCard

    questions = [
        {"question": "Which database?", "header": "Database", "multiSelect": False,
         "options": [{"label": "SQLite", "description": "One file"},
                     {"label": "Postgres", "description": "A server"}]},
        {"question": "Which parts?", "header": "Parts", "multiSelect": True,
         "options": [{"label": "API", "description": ""}, {"label": "UI", "description": ""}]}]
    h: Harness = await make()
    h.core.add(Step(calls=[call("AskUserQuestion", {"questions": questions}, id="q")]),
               Step(text="On it."))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("set it up")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    assert isinstance(card, QuestionCard) and not card.send.isEnabled()
    buttons = {b.text(): b for b in card.findChildren(QPushButton)}
    buttons["SQLite"].click()
    buttons["Postgres"].click()  # one of the two
    buttons["API"].click()
    buttons["UI"].click()  # any of them
    assert not buttons["SQLite"].isChecked() and card.send.isEnabled()
    card.send.click()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    result = (await h.results())["q"]
    assert '"Which database?"="Postgres"' in result.content
    assert '"Which parts?"="API, UI"' in result.content


async def test_plan_mode_is_turned_on_from_the_permission_picker(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)
    window.plan_action.trigger()
    await eventually(lambda: h.runtime.snapshot().plan_mode
                     and window.permissions_button.text() == "Plan mode")
    assert window.plan_action.isChecked()
    window.plan_action.trigger()
    await eventually(lambda: not h.runtime.snapshot().plan_mode
                     and window.permissions_button.text() != "Plan mode")


async def test_the_agents_plan_is_approved_from_a_card(make, qapp):
    from kaden.frontends.desktop.prompts import PlanApprovalCard

    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.core.add(Step(calls=[call("ExitPlanMode", {"plan": "1. Add the column"}, id="x")]),
               Step(text="On it."))
    await h.start()
    await h.runtime.set_plan_mode(True)
    window, controller, _ = await open_window(h)
    controller.send("add a column")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    assert isinstance(card, PlanApprovalCard) and "Add the column" in card.plan.toPlainText()
    card.levels[PermissionPolicy.ALLOW_WORKSPACE].trigger()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    assert (await h.results())["x"].status == ToolStatus.OK
    assert not h.runtime.snapshot().plan_mode
    assert (await h.runtime.settings()).permissions == PermissionPolicy.ALLOW_WORKSPACE


async def test_a_plan_sent_back_from_its_card_keeps_plan_mode(make, qapp):
    from kaden.frontends.desktop.prompts import PlanApprovalCard

    h: Harness = await make()
    h.core.add(Step(calls=[call("ExitPlanMode", {"plan": "1. Add the column"}, id="x")]),
               Step(text="Waiting."))
    await h.start()
    await h.runtime.set_plan_mode(True)
    window, controller, _ = await open_window(h)
    controller.send("add a column")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    assert isinstance(card, PlanApprovalCard)
    card.keep.click()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    assert (await h.results())["x"].status == ToolStatus.REFUSED
    assert h.runtime.snapshot().plan_mode


def test_the_thinking_line_counts_the_seconds_until_the_thinking_is_over(qapp):
    item = AssistantItem(reasoning="Looking", thinking_since=time.monotonic() - 12)
    bubble = AssistantBubble(item)
    assert bubble.thinking.text() == "Thinking… 12s" and bubble.ticking.isActive()
    item.thinking_since -= 60  # a minute later
    bubble.ticking.timeout.emit()
    assert bubble.thinking.text() == "Thinking… 1m 12s"
    item.final, item.thought_s = True, 73.0
    bubble.refresh()
    bubble._render()
    assert bubble.thinking.text() == "Thought for 1m 13s" and not bubble.ticking.isActive()



def test_text_is_claudes_size_at_100_percent(qapp):
    from PySide6.QtGui import QFontInfo

    assert theme.zoom() == 1.0
    assert QFontInfo(qapp.font()).pixelSize() == theme.BASE_PX


async def test_zooming_rescales_the_sidebar_with_the_text(make, qapp, unzoomed):
    from PySide6.QtWidgets import QSplitter

    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)
    window.resize(1600, 900)
    window.show()
    await asyncio.sleep(0.05)
    splitter = window.findChild(QSplitter)
    window.zoom(1)  # 110%
    await asyncio.sleep(0.05)
    assert splitter.sizes()[0] == pytest.approx(288 * 1.1, abs=2)
    splitter.setSizes([400, 1200])  # the user dragged it wider
    window.zoom(0)  # back to 100%: the dragged width shrinks by the same share
    await asyncio.sleep(0.05)
    assert splitter.sizes()[0] == pytest.approx(400 / 1.1, abs=2)
    window.close()


def test_a_prompt_of_a_kind_the_app_does_not_know_is_answered_in_words(qapp):
    from kaden.api import Prompt
    from kaden.frontends.desktop.prompts import AnyPromptCard

    replies: list[tuple[str, Any]] = []
    card = AnyPromptCard(Prompt("p1", "survey", "How did it go?"),
                         lambda prompt_id, reply: replies.append((prompt_id, reply)))
    assert any(label.text() == "How did it go?" for label in card.findChildren(QLabel))
    card.reply.setText("Well")
    [send] = buttons(card, "Send")
    send.click()
    assert replies == [("p1", "Well")] and not card.isEnabled()


async def test_the_chosen_voice_is_kept_with_the_look(tmp_path):
    saved = tmp_path / "desktop.json"
    assert await window_module.load_voice(saved) is None  # voice mode's own default
    await window_module.save_look(saved, voice="Bella")
    assert await window_module.load_voice(saved) == "Bella"
    assert await window_module.load_look(saved) == (theme.zoom(), theme.choice())
    saved.write_text('{"voice": 3}')
    assert await window_module.load_voice(saved) is None
    # Which view was open: Continuous, or the user's chats (the default).
    assert await window_module.load_view(saved) is False
    await window_module.save_look(saved, voice="Bella", life=True)
    assert await window_module.load_view(saved) is True
    assert await window_module.load_voice_at_start(saved) is False
    await window_module.save_look(saved, voice="Bella", load_voice=True)
    assert await window_module.load_voice_at_start(saved) is True
    assert await window_module.load_suggest(saved) is False  # off by default
    await window_module.save_look(saved, voice="Bella", suggest=True)
    assert await window_module.load_suggest(saved) is True
    # The life's own voice: none (the chats') unless the user chose one.
    assert await window_module.load_voice(saved, life=True) is None
    await window_module.save_look(saved, voice="Bella", life_voice="Nicole")
    assert await window_module.load_voice(saved, life=True) == "Nicole"
    assert await window_module.load_voice(saved) == "Bella"


def guessing(guess: str) -> Any:
    """The maintenance model answering a suggestion with `guess`, other upkeep with
    nothing."""
    from kaden.runtime.orchestrator import SUGGEST_SYSTEM

    return lambda request: Step(text=guess if request.system == SUGGEST_SYSTEM else "")


def suggested(h: Harness) -> int:
    from kaden.runtime.orchestrator import SUGGEST_SYSTEM

    return sum(r.system == SUGGEST_SYSTEM for r in h.core.requests)


async def test_a_chat_suggests_the_next_message_when_asked_to_and_tab_takes_it(make, qapp):
    """(.agents/notes/asking-the-user.md#suggested-next-messages)"""
    h: Harness = await make()
    h.core.maintenance = guessing("Run the tests")
    h.core.add(Step(text="Fixed. Shall I run the tests?"), Step(text="Fine."))
    await h.start()
    window, controller, _ = await open_window(h)
    window.show()
    assert window.suggest_next is False  # off by default
    window.input.setPlainText("hi")
    window._send()
    await eventually(lambda: not controller.model.busy and widgets(window, AssistantBubble))
    await asyncio.sleep(0.05)
    assert suggested(h) == 0 and window.input.suggestion == ""
    window.suggest_next = True
    window.input.setPlainText("fix the parser")
    window._send()
    await eventually(lambda: window.input.suggestion == "Run the tests")
    QTest.keyClick(window.input, Qt.Key.Key_Tab)
    assert window.input.toPlainText() == "Run the tests" and window.input.suggestion == ""
    window.input.clear()
    window.input.set_suggestion("Run the tests")
    QTest.keyClick(window.input, Qt.Key.Key_N)  # typing drops it
    assert window.input.suggestion == "" and window.input.toPlainText() == "n"
    window.input.clear()
    window.input.setPlainText("and the docs")
    window._send()
    await eventually(lambda: window.input.suggestion == "Run the tests")
    window.open_conversation(None)  # a new chat: not that chat's guess
    await eventually(lambda: window.input.suggestion == "")
    window.close()


async def test_ambients_view_never_suggests(make, qapp):
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    them.core.maintenance = guessing("Good night")
    them.core.add(Step(text="Sleep well?"))
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.suggest_next = True
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.input.setPlainText("night")
    window._send()
    await eventually(lambda: them.runtime.snapshot().state == AgentState.IDLE
                     and len(them.core.requests) > 0)
    await asyncio.sleep(0.1)
    assert suggested(them) == 0 and window.input.suggestion == ""
    window.close()


async def test_suggestions_are_turned_on_in_settings(make, qapp):
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    from kaden.frontends.desktop.settings import SettingsDialog

    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0,
                            suggest=(window.suggest_next,
                                     lambda on: setattr(window, "suggest_next", on)))
    assert not dialog.suggest.isChecked()
    dialog.suggest.click()
    assert window.suggest_next is True
    window.close()


async def test_the_voice_is_chosen_in_settings(make, qapp):
    from kaden.frontends.voice.mode import KOKORO_VOICES

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                            0.0, voice=window.voice)
    names = [dialog.voice_rows.voice.itemText(i) for i in range(dialog.voice_rows.voice.count())]
    assert names == list(KOKORO_VOICES) and dialog.voice_rows.voice.currentText() == "Heart"
    assert dialog.voice_rows.add.isHidden()  # recordings are copied by the natural voice only
    dialog.voice_rows.voice.setCurrentText("Fenrir")
    assert window.voice.voice == "Fenrir"
    assert dialog.voice_rows.play.isEnabled()
    # Loading it at start, so that the first click is quick: off unless the user turns it on.
    assert not dialog.voice_rows.load.isChecked() and not window.voice.load_at_start
    dialog.voice_rows.load.click()
    assert window.voice.load_at_start


async def test_a_voice_is_added_from_a_recording_in_settings(make, qapp, tmp_path):
    from kaden.frontends.voice.mode import KOKORO, KOKORO_VOICES, NATURAL, VoiceMode
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)

    async def yes(text: str, details: str) -> bool:
        return True

    voice = VoiceMode(controller, tmp_path / "voice", yes, models=(), natural=True,
                      prepare=lambda source, target: target.write_bytes(source.read_bytes()))
    voice.set_voice(NATURAL)  # chosen: Kokoro speaks first
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                            0.0, voice=voice)
    assert not dialog.voice_rows.add.isHidden() and dialog.voice_rows.voice.currentText() == NATURAL
    dialog.show()
    QApplication.processEvents()
    for button in (dialog.voice_rows.play, dialog.voice_rows.add, dialog.voice_rows.remove):  # not cut off
        assert button.width() >= button.sizeHint().width(), button.text()
    dialog.close()
    rows = dialog.voice_rows
    rows._choose_recording()  # the picker shows the kinds Kaden reads
    [kinds] = rows.recording_dialog.nameFilters()
    for kind in ("wav", "mp3", "flac", "ogg", "opus", "m4a"):
        assert f"*.{kind}" in kinds
    rows.recording_dialog.reject()
    recording = tmp_path / "Ada.mp3"
    recording.write_bytes(b"ID3")
    await rows._add_recording(recording)
    names = [dialog.voice_rows.voice.itemText(i) for i in range(dialog.voice_rows.voice.count())]
    assert names == [NATURAL, "Ada"] and dialog.voice_rows.voice.currentText() == voice.voice == "Ada"
    assert dialog.voice_rows.remove.isEnabled()  # a copied voice can be removed
    await rows._remove_recording("Ada")
    names = [dialog.voice_rows.voice.itemText(i) for i in range(dialog.voice_rows.voice.count())]
    assert names == [NATURAL] and dialog.voice_rows.voice.currentText() == voice.voice == NATURAL
    assert not dialog.voice_rows.remove.isEnabled()  # Natural cannot
    # The provider apart: Kokoro's voices replace the list, and recordings are its own.
    assert not dialog.voice_rows.provider_row.isHidden()
    dialog.voice_rows.provider.setCurrentText(KOKORO)
    names = [dialog.voice_rows.voice.itemText(i) for i in range(dialog.voice_rows.voice.count())]
    assert names == list(KOKORO_VOICES) and voice.voice == dialog.voice_rows.voice.currentText() == "Heart"
    assert dialog.voice_rows.add.isHidden() and dialog.voice_rows.remove.isHidden()


async def test_ambients_voice_is_beside_the_chats_on_the_voice_page(make, qapp, tmp_path):
    """The provider and Load voice at start are the app's, shown once; Ambient's voice is
    its own, and a recording added there becomes its voice, the chats'
    staying theirs."""
    from kaden.frontends.voice.mode import CHATTERBOX as NATURAL_PROVIDER
    from kaden.frontends.voice.mode import KOKORO, KOKORO_VOICES, NATURAL, VoiceMode

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)

    async def yes(text: str, details: str) -> bool:
        return True

    voice = VoiceMode(controller, tmp_path / "voice", yes, models=(), natural=True,
                      prepare=lambda source, target: target.write_bytes(source.read_bytes()))
    voice.set_voice(NATURAL)  # chosen: Kokoro speaks first
    own: list[str | None] = [None]
    dialog = await life_dialog(window, h.runtime, controller, voice=voice,
                               own=(None, lambda name: own.append(name)))
    assert dialog.life is not None
    rows, app = dialog.life.voice_rows, dialog.voice_rows
    dialog.show_page("Voice")
    dialog.show()
    assert rows.voice_row.isVisible() and app.voice_row.isVisible()  # on one page
    assert app.provider_row.isVisible() and rows.app_rows == ()  # the app's, once
    assert not rows.add.isHidden()
    names = [rows.voice.itemText(i) for i in range(rows.voice.count())]
    assert names == ["Same as your chats", NATURAL]
    app.load.click()
    assert voice.load_at_start  # the app's
    recording = tmp_path / "Ada.mp3"
    recording.write_bytes(b"ID3")
    await rows._add_recording(recording)
    assert own[-1] == "Ada" and rows.voice.currentData() == "Ada"
    assert voice.voice == NATURAL  # the chats' as it was
    assert app.voice.findData("Ada") >= 0  # the chats' list has the recording too
    app.provider.setCurrentText(KOKORO)  # the app's: Ambient's list follows
    assert voice.provider == KOKORO
    names = [rows.voice.itemText(i) for i in range(rows.voice.count())]
    assert names == ["Same as your chats", *KOKORO_VOICES]
    assert rows.voice.currentIndex() == 0 and own[-1] == "Ada"  # shown so, kept
    app.provider.setCurrentText(NATURAL_PROVIDER)  # tried, and back: still hers
    assert rows.voice.currentData() == "Ada"
    dialog.reject()


def test_the_hint_in_the_message_box_starts_after_the_cursor(qapp):
    """The blinking cursor does not cover the first letter of "Message Kaden"."""
    box = composer_module.MessageBox()
    box.setPlaceholderText("Message Kaden")
    assert box.placeholderText() == "Message Kaden"
    box.resize(300, 40)
    caret_ends = box.cursorRect().x() + box.cursorWidth()  # the first pixel after it
    box.setCursorWidth(0)  # nothing but the hint is drawn
    image = box.viewport().grab().toImage()
    inked = [x for x in range(image.width()) for y in range(image.height())
             if image.pixelColor(x, y) != image.pixelColor(0, 0)]
    assert inked and min(inked) >= caret_ends + 1  # a pixel's gap
    box.setPlainText("Hi")
    assert box.placeholderText() == "Message Kaden"  # kept for when the box empties


def is_life_settings(dialog: Any) -> bool:
    """Settings opened in Ambient's view: its group there, and shown first."""
    return isinstance(dialog, SettingsDialog) and dialog.group == "Ambient"


async def life_dialog(window: Any, runtime: Any, controller: Controller, *,
                      voice: Any = None, own: Any = None, install: Any = None,
                      saved: Any = None, appearance: Any = None) -> SettingsDialog:
    """Settings opened in Ambient's view, with "Ahri" running on `runtime`."""
    async def nothing(change: Any, restart: bool) -> None:
        pass
    life = LifeSettings("Ahri", "", await runtime.settings(), 1.0, memory=controller,
                        saved=saved or nothing,
                        **({"voice": own[0], "set_voice": own[1]} if own else {}))
    return SettingsDialog(window, runtime, controller, await runtime.settings(), [], 0.0,
                          voice=voice, install=install, appearance=appearance, life=life,
                          in_life=True)


class FakeLife:
    """A life whose life runs on a harness's runtime instead of its own process."""

    def __init__(self, runtime: Any, *, has_lived: bool = True) -> None:
        self.runtime, self.listeners, self.started = runtime, [], 0
        self.said: list[str] = []
        self.asked: list[Any] = []
        self.has_lived, self.name, self.about = has_lived, "Kaden", ""
        self.model: str | None = None
        self.shown: list[tuple[str, dict]] = []  # its calls the app shows, not yet taken
        self.said: list[str] = []  # its words to the user, this session
        self.started_model: str | None = None  # as its process started

    @property
    def model_waits(self) -> bool:
        return self.running and self.model != self.started_model

    async def set_identity(self, name: str, about: str) -> None:
        self.name, self.about = name, about


    home = Path("/nowhere/home")
    snapshot: Any = None  # not attached: the mascot shows the chats' state

    @property
    def running(self) -> bool:
        return self.started > 0

    async def start(self) -> None:
        self.started += 1

    restarted = 0
    daily_usd: float | None = 1.0

    async def restart(self) -> None:
        self.restarted += 1
        self.started_model = self.model

    async def set_daily_usd(self, usd: float | None) -> None:
        self.daily_usd = usd

    async def set_model(self, model: str | None) -> None:
        self.model = model

    def take_messages(self) -> list[str]:
        said, self.said = self.said, []
        return said

    def take_questions(self) -> list[Any]:
        asked, self.asked = self.asked, []
        return asked

    def take_shown(self) -> list[tuple[str, dict]]:
        shown, self.shown = self.shown, []
        return shown


async def test_one_settings_window_holds_the_chats_and_ambient(make, qapp):
    """From either view: the app's pages, the chats', and Ambient's while it runs, opened
    at the view's own. One Save sends both; Restart now restarts only what waits."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.open_settings()  # Ambient is off: nothing of its, and it is not woken
    dialog = await eventually(lambda: isinstance(window._dialog, SettingsDialog)
                              and window._dialog.isVisible() and window._dialog)
    assert dialog.life is None and "AMBIENT" not in dialog.page_names()
    assert life.started == 0
    dialog.reject()
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.continuous_switch.click()  # back to the chats; it lives on
    await eventually(lambda: not window.showing_life)
    window.open_settings()
    dialog = await eventually(lambda: isinstance(window._dialog, SettingsDialog)
                              and window._dialog.life is not None
                              and window._dialog.isVisible() and window._dialog)
    names = dialog.page_names()
    assert dialog.group == "Chats" and names[names.index("AMBIENT"):][-2:] == [
        "Saved answers", "Memory"]
    assert names.index("CHATS") < dialog.nav.currentRow() < names.index("AMBIENT")
    dialog.show_page("General", "Ambient")
    assert dialog.stack.currentWidget().isAncestorOf(dialog.life.name)
    dialog.instructions.setPlainText("Be brief.")
    dialog.life.name.setText("Mira")
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    assert (await h.runtime.settings()).system_prompt == "Be brief."
    assert life.name == "Mira" and life.restarted == 0
    # Its model waits for it to restart: Restart now restarts it, not the chats.
    restarts: list[bool] = []

    async def restart() -> None:
        restarts.append(True)
    h.runtime.restart = restart  # type: ignore[method-assign]
    window.open_settings()
    dialog = await eventually(lambda: isinstance(window._dialog, SettingsDialog)
                              and window._dialog.life is not None
                              and window._dialog.isVisible() and window._dialog)
    assert dialog.restart_button.isHidden()
    dialog.life.model.addItem("Another", "another")
    dialog.life.model.setCurrentIndex(dialog.life.model.findData("another"))
    assert not dialog.restart_button.isHidden() and dialog.life.restart_notice.isVisible()
    dialog.restart_button.click()
    await eventually(lambda: life.restarted == 1)
    assert life.model == "another" and restarts == []
    assert not window.showing_life  # the chats stay on screen
    window.close()


async def test_settings_open_when_ambient_does_not_answer(make, qapp):
    """Its process running but not answering: Settings opens without its group."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.started = 1

    async def silent() -> Any:
        raise RuntimeError("no answer")
    them.runtime.settings = silent  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.open_settings()
    dialog = await eventually(lambda: isinstance(window._dialog, SettingsDialog)
                              and window._dialog.isVisible() and window._dialog)
    assert dialog.life is None
    window.close()


async def test_a_failed_ambient_save_still_offers_the_chats_restart(make, qapp):
    """The chats' change was sent, Ambient's refused: the chats' restart waits, shown."""
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)

    async def refuse(change: Any, restart: bool) -> None:
        raise RuntimeError("Ambient is not answering")
    dialog = await life_dialog(window, h.runtime, controller, saved=refuse)
    assert dialog.life is not None and dialog.restart_button.isHidden()
    tools = dialog.modules["tools"]
    tools.setCurrentIndex((tools.currentIndex() + 1) % tools.count())
    dialog.life.name.setText("Mira")
    dialog._save()
    await eventually(lambda: "not answering" in dialog.error.text())
    assert (await h.runtime.settings()).restart_needed
    assert not dialog.restart_button.isHidden() and not dialog.notice.isHidden()
    dialog.reject()
    window.close()


async def test_the_life_takes_over_the_window_and_gives_it_back(make, qapp):
    """The Continuous switch in the title bar, the one way between the views: the whole
    window is the life's, its life in the conversation area and no chat list; switching
    back leaves it living."""
    h: Harness = await make()
    h.core.add(Step(text="Hi there."))
    await h.start()
    them: Harness = await make()
    them.core.add(Step(text="Oh, hello!"))
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    switch = window.continuous_switch
    assert switch.isVisibleTo(window) and not switch.isChecked()
    menu = [a.text() for a in window.menu_button.menu().actions()]
    assert "&Ambient" not in menu  # the switch is the only way
    window.show()
    window.title_label.setText("A long title about the trip to Kyoto and the old maps")
    switch_at = switch.mapTo(window, switch.rect().center())
    switch.click()
    await eventually(lambda: window.showing_life)
    assert life.started == 1 and window.sidebar.isHidden()
    assert switch.isVisibleTo(window) and switch.isChecked()
    def laid_out(check):  # Qt lays a window out from its own events: let it
        return lambda: (qapp.processEvents(), check())[1]
    await eventually(laid_out(
        lambda: switch.mapTo(window, switch.rect().center()).y() == switch_at.y()))
    # Its name is the title, whole, with Files after it.
    name = window.life_name
    assert window.title_label.isHidden()
    await eventually(laid_out(lambda: name.text() == "Kaden" and name.width()
                              >= name.fontMetrics().horizontalAdvance("Kaden")))
    def gap() -> int:  # from its name to Files
        files = window.files_button
        return (files.mapTo(window, files.rect().topLeft()).x()
                - name.mapTo(window, name.rect().topRight()).x())
    await eventually(laid_out(lambda: gap() < 20))
    assert window.controller is not window.home  # the message box talks to it
    assert window.voice.controller is window.controller  # and so does voice
    window.input.setPlainText("hey")
    window._send()
    await eventually(lambda: any(isinstance(m, AssistantItem) for m in window.model.items))
    # Its view has no sidebar: ☰ is in its title bar.
    assert window.view_menu_button.isVisibleTo(window)
    assert window.view_menu_button.menu() is window.menu_button.menu()  # the same menu
    assert window.view_gear_button.isVisibleTo(window)  # and Settings, bottom left
    opened: list[bool] = []
    window.open_settings = lambda *args, **kwargs: opened.append(True)  # type: ignore[method-assign]
    window.view_gear_button.click()
    assert opened == [True]
    switch.click()
    await eventually(lambda: not window.showing_life)
    assert not window.sidebar.isHidden() and window.controller is window.home
    title = window.title_label
    assert not title.isHidden() and name.isHidden()
    title.setText("A long title about the trip to Kyoto and the old maps of the city")
    await eventually(laid_out(lambda: title.width() > window.title_row.geometry().width() // 2))
    assert not window.view_menu_button.isVisibleTo(window)  # the sidebar's ☰ is back
    assert not window.view_gear_button.isVisibleTo(window)  # and its gear
    assert not switch.isChecked()
    assert window.voice.controller is window.home
    assert them.runtime.snapshot().state != AgentState.STOPPED  # it lives on
    window.hide()


async def test_what_the_life_says_by_itself_is_a_dot_not_a_notice_in_a_chat(make, qapp):
    """Its words stay in its own view: elsewhere a dot on the Continuous switch says it
    said something, and a notification when the window is not in front; its view clears
    the dot."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.name = "Ahri"
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    tray = window.tray = FakeTray()  # type: ignore[assignment]
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    assert not window.continuous_switch.unseen
    life.said.append("I found an old map of Kyoto!")
    for listener in life.listeners:
        listener()
    assert window.continuous_switch.unseen
    assert not any(isinstance(n, NoticeItem) for n in window.model.items)  # not in a chat
    assert tray.shown == [("Ahri", "I found an old map of Kyoto!")]  # window not in front
    life.said.extend(["One.", "Two."])  # a burst: one notification, its newest words
    for listener in life.listeners:
        listener()
    assert tray.shown[-1] == ("Ahri (2 new)", "Two.")
    window.continuous_switch.click()
    assert not window.continuous_switch.unseen
    life.said.append("Said while its view comes up")
    for listener in life.listeners:
        listener()
    assert not window.continuous_switch.unseen  # they are there already
    await eventually(lambda: window.showing_life)


async def test_the_user_names_the_life_before_it_first_lives(make, qapp):
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime, has_lived=False)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.continuous_switch.click()
    dialog = await eventually(lambda: window.life_dialog)
    assert life.started == 0  # not before it has a name
    dialog.name.setText("Mira")
    dialog.about.setPlainText("Curious, loves old maps.")
    dialog.accept()
    await eventually(lambda: window.showing_life)
    assert (life.name, life.about) == ("Mira", "Curious, loves old maps.")
    assert life.started == 1 and window.life_name.text() == "Mira"
    assert window.input.placeholderText() == "Message Mira"  # whom the box talks to
    assert not hasattr(window, "identity_button")  # who they are is in their settings
    menu = [a.text() for a in window.menu_button.menu().actions()]
    assert "Who they &are…" not in menu
    window.open_settings()
    settings = await eventually(lambda: is_life_settings(window._dialog)
                                and window._dialog.isVisible() and window._dialog)
    assert (settings.life.name.text(), settings.life.about.toPlainText()) == (
        "Mira", "Curious, loves old maps.")
    settings.life.name.setText("Mira Fox")
    settings._save()
    await eventually(lambda: life.name == "Mira Fox" and not settings.isVisible())
    assert life.about == "Curious, loves old maps." and life.restarted == 0
    await eventually(lambda: window.life_name.text() == "Mira Fox")
    assert window.input.placeholderText() == "Message Mira Fox"
    life.said.append("Look at this map!")  # by itself, while its view is on screen
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert window.input.placeholderText() == "Message Kaden"
    for listener in life.listeners:
        listener()
    assert window.continuous_switch.unseen  # a dot, not a notice in the chat
    assert not any(isinstance(n, NoticeItem) for n in window.model.items)


async def test_its_view_is_on_screen_at_once_while_it_wakes(make, qapp):
    """Opening on the life shows its view before its process has started: never the
    user's chats in between."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    awake = asyncio.Event()

    async def slow_start() -> None:
        life.started += 1
        await awake.wait()

    life.start = slow_start  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.setChecked(True)  # as the app does before showing the window
    assert window.sidebar.isHidden() and not window.waking.isHidden()  # at once
    assert window.conversation.isHidden() and window.composer.isHidden()
    assert window.life_name.text() == "Kaden" and window.continuous_switch.isChecked()
    assert window.duty_label.isHidden()  # nothing about it yet, nor the chat's state
    awake.set()
    await eventually(lambda: window.showing_life)
    assert window.waking.isHidden() and not window.conversation.isHidden()
    assert not window.composer.isHidden()
    window.continuous_switch.click()  # and back, then again: going back while it wakes works
    await eventually(lambda: not window.showing_life)
    awake.clear()
    window.continuous_switch.setChecked(True)
    window.continuous_switch.click()
    assert not window.sidebar.isHidden() and window.waking.isHidden()
    awake.set()
    await asyncio.sleep(0.05)
    assert not window.showing_life  # it woke after the user had gone back




async def test_switching_between_the_views_is_one_step_each_way(make, qapp):
    """Once it is up, the switch changes the whole window at once, both ways: its view
    kept while the user is in their chats, so it is never shown waking, empty, or in the
    chats' frame."""
    h: Harness = await make()
    h.core.add(Step(text="Hi there."))
    await h.start()
    them: Harness = await make()
    them.core.add(Step(text="Oh, hello!"))
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.input.setPlainText("hey")
    window._send()
    await eventually(lambda: any(isinstance(m, AssistantItem) for m in window.model.items))
    theirs = window.controller
    window.continuous_switch.click()
    assert not window.showing_life and window.controller is window.home  # at once
    assert not window.sidebar.isHidden()
    window.continuous_switch.click()
    assert window.showing_life and window.controller is theirs  # at once, as it was
    assert window.waking.isHidden() and not window.conversation.isHidden()
    assert any(isinstance(m, AssistantItem) for m in window.model.items)
    assert life.started == 1
    window.close()


async def test_a_switch_fades_from_the_view_it_leaves(make, qapp):
    """What showed is laid over the window as it was and fades out, so whatever the new
    view does in its first frames is a soft blend, never a jump; then it is gone."""
    from kaden.frontends.desktop.window import FADE_MS

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.show()

    def faded() -> bool:  # the fade runs on Qt's own timers
        qapp.processEvents()
        return window._fade is None

    window.continuous_switch.click()
    fade = window._fade
    assert fade is not None and fade.isVisible() and fade.geometry() == window.contentsRect()
    window.continuous_switch.click()  # back during it: a new fade, from the blend shown
    window.continuous_switch.click()
    assert window._fade is not None and window._fade is not fade
    fade = window._fade
    assert not fade.pixmap().isNull()
    assert fade.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    await eventually(lambda: window.showing_life)
    await eventually(faded, timeout=FADE_MS / 1000 * 4 + 1)
    window.continuous_switch.click()  # and back
    assert window._fade is not None
    await eventually(faded, timeout=FADE_MS / 1000 * 4 + 1)
    window.hide()
    window.continuous_switch.click()  # nothing on screen: nothing to fade
    assert window._fade is None
    window.close()


async def test_a_switch_is_laid_out_before_it_is_first_drawn(make, qapp):
    """Its first paint is how it stays: each message as tall as its width makes it, the
    scroll bar there and at the end; never laid out half, then text moving aside."""
    from kaden.api import AgentState

    h: Harness = await make()
    for i in range(12):
        h.core.add(Step(text=f"Hi, {i}. " * 40))
    await h.start()
    for i in range(12):
        await h.runtime.send(f"hello {i}")
        await eventually(lambda: h.runtime.snapshot().state == AgentState.IDLE)
    them: Harness = await make()
    for i in range(12):
        them.core.add(Step(text=f"Oh, hello {i}! " * 30))
    await them.start()
    for i in range(12):
        await them.runtime.send(f"hey {i}")
        await eventually(lambda: them.runtime.snapshot().state == AgentState.IDLE)
    life = FakeLife(them.runtime)
    await life.start()  # up with the app, its view not read yet
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.resize(1300, 800)
    window.show()
    bar = window.conversation.verticalScrollBar()

    def drawn() -> tuple[Any, ...]:
        rows = [w.geometry().getRect() for w in window.conversation._widgets.values()]
        return bar.maximum(), bar.value(), window.conversation.viewport().width(), rows

    first: list[tuple[Any, ...]] = []
    enter = window._enter_life

    def entered(view: Any) -> None:
        enter(view)
        first.append(drawn())  # before the loop paints

    window._enter_life = entered  # type: ignore[method-assign]
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    for _ in range(10):
        qapp.processEvents()
        await asyncio.sleep(0.01)
    assert bar.maximum() > 0 and first == [drawn()]
    window.continuous_switch.click()  # the chats, at once
    chats = drawn()
    for _ in range(10):
        qapp.processEvents()
        await asyncio.sleep(0.01)
    assert bar.maximum() > 0 and chats == drawn()
    window.continuous_switch.click()  # its kept view, at once
    again = drawn()
    for _ in range(10):
        qapp.processEvents()
        await asyncio.sleep(0.01)
    assert again == drawn()
    window.close()


async def test_switching_while_its_view_first_loads_shows_it_once_read(make, qapp):
    """Back and forth before its conversation is read: one view, shown once it is."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    reading = asyncio.Event()
    history = them.runtime.history

    async def slow_history(*args: Any, **kwargs: Any) -> Any:
        await reading.wait()
        return await history(*args, **kwargs)

    them.runtime.history = slow_history  # type: ignore[method-assign]
    await them.runtime.send("hello")
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    switch = window.continuous_switch
    switch.click()
    await asyncio.sleep(0.05)
    switch.click()
    switch.click()
    assert window.controller is window.home and not window.waking.isHidden()  # never empty
    view = window._life_view
    reading.set()
    await eventually(lambda: window.showing_life)
    assert window._life_view is view and window.waking.isHidden()
    assert window.model.items  # what it said, at once
    window.close()


async def test_a_failed_restart_goes_back_to_the_chats_and_says_so(make, qapp):
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)

    async def broken() -> None:
        raise RuntimeError("no such model")

    life.restart = broken  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_settings()
    dialog = await eventually(lambda: is_life_settings(window._dialog)
                              and window._dialog.isVisible() and window._dialog)
    dialog.life.model.setCurrentIndex(dialog.life.model.count() - 1)
    dialog.restart_button.click()
    await eventually(lambda: not window.continuous_switch.isChecked())
    assert not window.showing_life and window.waking.isHidden()
    await eventually(lambda: any("could not restart" in getattr(i, "text", "")
                                 for i in window.model.items))
    window.close()


async def test_the_lifes_view_shows_what_it_is_doing_and_opens_its_folder(make, qapp,
                                                                         monkeypatch):
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    them.tools.slow("look", 0.5)
    them.tools.specs["look"] = replace(them.tools.specs["look"], icon="web")
    them.core.add(Step(calls=[call("look", {"step_summary": "Reading about fox legends"})]),
                  Step(text=""))
    await them.start()
    life = FakeLife(them.runtime)
    opened: list[str] = []
    monkeypatch.setattr(window_module.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toLocalFile()) or True)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    await them.runtime.activate()  # it does something by itself
    await eventually(lambda: window.duty_label.text() == "Reading about fox legends")
    await eventually(lambda: window.duty_label.text() == "Resting")  # done, and idle
    # Its day: a divider naming it, and the step saying when it happened.
    from kaden.frontends.desktop.messages import DayLine

    await eventually(lambda: [d.text() for d in window.conversation.findChildren(DayLine)]
                     == ["Today"])

    from kaden.frontends.desktop.messages import RailMark

    def rail() -> list[tuple[str, str | None]]:  # once its step has finished
        return [(g.when.text(), g.mark.kind)
                for g in window.conversation.findChildren(StepGroup)
                if g.when.isVisibleTo(window)]

    # On the timeline: its time on the left, its tool's icon on the rail.
    await eventually(lambda: rail() and all(re.fullmatch(r"\d\d:\d\d", when) and kind == "web"
                                            for when, kind in rail()))
    assert all(m.isVisibleTo(window) for m in window.conversation.findChildren(RailMark)
               if m.parent().isVisibleTo(window))
    # A row opens as any step does, from the keyboard too.
    [group] = [g for g in window.conversation.findChildren(StepGroup) if g.isVisibleTo(window)]
    group.toggle.click()
    [card] = [c for c in group.members() if isinstance(c, ToolCard)]
    assert card.isVisibleTo(window) and card.toggle.isVisibleTo(window)
    assert window.files_button.isVisibleTo(window)
    life.home = them.data_dir / "life-home"  # not made yet: opening it makes it
    window.files_button.click()  # its folder, in the user's own file manager
    await eventually(lambda: opened == [str(life.home)])
    assert life.home.is_dir()
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert not window.files_button.isVisibleTo(window)


async def test_closing_hides_to_the_tray_and_quit_quits(make, qapp):
    """With a system tray, closing the window leaves Kaden running (a life, a duty,
    background work); the tray brings it back; Quit quits."""
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tray=True)
    closed: list[bool] = []
    window.closed.connect(lambda: closed.append(True))
    window.show()
    window.close()
    assert window.isHidden() and closed == []  # hidden, still running
    assert window.tray is not None and window.told_of_tray  # said once, as a tray message
    window.tray.open_action.trigger()
    assert not window.isHidden()
    window.tray.quit_action.trigger()
    assert closed == [True]


async def test_without_a_tray_closing_quits(make, qapp):
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    closed: list[bool] = []
    window.closed.connect(lambda: closed.append(True))
    window.close()
    assert closed == [True] and window.tray is None


async def test_a_tools_pictures_show_in_its_card(make, qapp):
    """A picture a tool returns (a QR code to scan, a frame it looked at) is shown in the
    step's card, not only sent to the model."""
    import base64

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    from kaden.api import Image, ToolOutput, ToolSpec

    picture = QImage(40, 30, QImage.Format.Format_RGB32)
    picture.fill(QColor("black"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    png = base64.b64encode(bytes(buffer.data())).decode()

    async def show(call, ctx):
        return ToolOutput("Scan this code.", attachments=[Image("image/png", png, "qr.png")])

    h: Harness = await make()
    h.tools.add(ToolSpec("show", "Shows a code", {"type": "object", "properties": {}},
                         read_only=True), show)
    h.core.add(Step(calls=[call("show")]), Step(text="There it is."))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("show me")
    await eventually(lambda: widgets(window, ToolCard) and not controller.model.busy)
    [card] = widgets(window, ToolCard)
    [shown] = card.pictures
    assert shown.isVisibleTo(card) and not card.details.isVisibleTo(card)  # folded, still seen
    assert shown.pixmap().width() == 40


def test_a_broken_picture_is_left_out_and_a_wide_one_fits(qapp):
    """A tool's picture that is not one (bad data) is skipped without breaking its card;
    a wide one is made small enough to fit."""
    import base64

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    from kaden.api import Image
    from kaden.frontends.desktop.messages import PICTURE_HEIGHT, PICTURE_WIDTH
    from kaden.frontends.viewmodel import ToolItem

    wide = QImage(3000, 200, QImage.Format.Format_RGB32)
    wide.fill(QColor("white"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    wide.save(buffer, "PNG")
    item = ToolItem("c1", "show", pictures=(
        Image("image/png", "not base64 at all!", "bad.png"),
        Image("image/png", base64.b64encode(b"not a picture").decode(), "junk.png"),
        Image("image/png", base64.b64encode(bytes(buffer.data())).decode(), "wide.png")))
    card = ToolCard(item, lambda call_id: None)
    [shown] = card.pictures
    assert shown.pixmap().width() <= PICTURE_WIDTH and shown.pixmap().height() <= PICTURE_HEIGHT


async def test_a_folded_run_of_steps_still_shows_their_pictures(make, qapp):
    """Steps in a row fold into one line; a picture one of them returned (a code to scan)
    shows under that line, not only inside the fold."""
    import base64

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    from kaden.api import Image, ToolOutput, ToolSpec
    from kaden.frontends.desktop.messages import StepGroup

    picture = QImage(40, 30, QImage.Format.Format_RGB32)
    picture.fill(QColor("black"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    png = base64.b64encode(bytes(buffer.data())).decode()

    async def show(call, ctx):
        return ToolOutput("Scan this code.", attachments=[Image("image/png", png, "qr.png")])

    h: Harness = await make()
    h.tools.instant("look")
    h.tools.add(ToolSpec("show", "Shows a code", {"type": "object", "properties": {}},
                         read_only=True), show)
    h.core.add(Step(calls=[call("look")]), Step(calls=[call("show")]), Step(text="Scan it."))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("log in")
    await eventually(lambda: not controller.model.busy and len(widgets(window, ToolCard)) == 2)
    [group] = window.conversation._groups.values()
    assert isinstance(group, StepGroup)
    assert not group.body.isVisibleTo(group)  # folded
    [shown] = group.pictures
    assert shown.isVisibleTo(group)
    group.toggle.click()  # unfolded, the card shows it: not twice
    assert not shown.isVisibleTo(group)


async def test_what_the_tools_declare_has_a_page_in_settings(make, qapp):
    from tests.fakes.tools import configurable

    state = ModuleState(tool_settings=tuple(configurable.user_config))
    h: Harness = await make(modules=state)
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    pages = [dialog.nav.item(i).text() for i in range(dialog.nav.count())]
    assert pages.index("Tools") == pages.index("Instructions") + 1
    dialog.show_page("Tools")
    rows = dialog.tool_rows
    assert rows.controls["wake"].currentText() == "From accounts it follows"
    rows.controls["wake"].setCurrentIndex(rows.controls["wake"].findData("nobody"))
    rows.controls["greet"].setChecked(True)
    every = rows.controls["every"]
    assert isinstance(every, QDoubleSpinBox) and every.minimum() == 2.0
    assert every.value() == 5.0
    every.setValue(1.0)  # held to its minimum
    assert every.value() == 2.0
    every.setValue(7.5)
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    values = {t.name: t.value for t in (await h.runtime.settings()).tool_settings}
    assert values == {"wake": "nobody", "greet": True, "signature": "", "every": 7.5}


def test_a_number_shown_rounded_is_saved_as_it_was_unless_changed(qapp):
    """The box shows one decimal: a value saved another way (2.25) is not rewritten as
    2.2 by a save that did not touch it, which would restart the life each time."""
    from kaden.api import ToolSetting
    from kaden.frontends.desktop.settings import ToolSettingRows

    every = ToolSetting("every", "Every", "number", 5.0, value=2.25, minimum=2.0)
    rows = ToolSettingRows([every])
    assert rows.values() == {"every": 2.25}
    rows.controls["every"].setValue(3.0)
    assert rows.values() == {"every": 3.0}


async def test_tools_that_declare_nothing_have_no_page(make, qapp):
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [], 0.0)
    assert "Tools" not in [dialog.nav.item(i).text() for i in range(dialog.nav.count())]


async def test_in_the_lifes_view_settings_are_its_own(make, qapp):
    """The gear there opens the life's tool settings; saving restarts its process."""
    from tests.fakes.tools import configurable

    h: Harness = await make()
    await h.start()
    them: Harness = await make(modules=ModuleState(
        tool_settings=tuple(configurable.user_config)))
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.view_gear_button.click()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    dialog = window._dialog
    assert dialog.windowTitle() == "Settings" and dialog.group == "Ambient"
    assert dialog.life.name.text() == "Kaden"
    assert dialog.restart_button.isHidden() and dialog.life.restart_notice.isHidden()
    wake = dialog.life.tool_rows.controls["wake"]
    wake.setCurrentIndex(wake.findData("anyone"))
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    values = {t.name: t.value for t in (await them.runtime.settings()).tool_settings}
    assert values["wake"] == "anyone"
    assert life.restarted == 0  # saved; it applies when they restart, which the user chooses
    window.view_gear_button.click()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog is not dialog and window._dialog.isVisible())
    dialog = window._dialog
    assert "restart" in dialog.life.restart_notice.text() and not dialog.life.restart_notice.isHidden()
    dialog.restart_button.click()
    await eventually(lambda: life.restarted == 1)
    await eventually(lambda: window.showing_life and window.controller is not window.home)


async def test_the_window_tells_the_tools_which_screen_it_is_on(make, qapp):
    """A "screen" tool setting is the frontend's to keep: the window's screen and the
    whole desktop, sent when its view shows; no settings screen offers it."""
    from kaden.api import ToolSetting

    where = ToolSetting("spectator_screen", "Spectator's screen", "screen", "")
    h: Harness = await make()
    await h.start()
    them: Harness = await make(modules=ModuleState(tool_settings=(where,)))
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.show()
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    screen = window.windowHandle().screen()
    g, whole = screen.geometry(), screen.virtualGeometry()
    expected = (f"{g.x() - whole.x()} {g.y() - whole.y()} {g.width()} {g.height()} "
                f"{whole.width()} {whole.height()}")

    for _ in range(100):
        [setting] = (await them.runtime.settings()).tool_settings
        if setting.value == expected:
            break
        await asyncio.sleep(0.05)
    assert setting.value == expected
    window.view_gear_button.click()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    assert "spectator_screen" not in window._dialog.life.tool_rows.controls
    assert not window._dialog.life.tool_rows.rows  # nothing of the user's to set (the Board row)
    window._dialog.reject()
    window.close()


async def test_the_mascot_shows_on_the_desktop_and_follows_kaden(make, qapp, tmp_path):
    """Chosen in Settings, from the packs in the data folder: a window of its own that
    shows what the chats' agent does, and opens Kaden when clicked."""
    from PySide6.QtGui import QColor, QImage

    from kaden.frontends.mascot import Mascot

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    for n, name in enumerate(("idle", "thinking")):
        image = QImage(32, 32, QImage.Format.Format_ARGB32)
        image.fill(QColor(10 + n * 10, 0, 0))
        image.save(str(folder / f"{name}.png"))
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json")
    asyncio.create_task(controller.run())
    window.show()
    window.open_settings()
    dialog = await eventually(lambda: isinstance(window._dialog, SettingsDialog)
                              and window._dialog.isVisible() and window._dialog)
    names = [dialog.mascot.itemText(i) for i in range(dialog.mascot.count())]
    assert names == ["Off", "fox"]
    dialog.mascot.setCurrentText("fox")  # at once, as the voice
    shown = await eventually(lambda: isinstance(window.mascot, Mascot)
                             and window.mascot.isVisible() and window.mascot)
    assert window.mascot_name == "fox"
    dialog.mascot_size.setValue(120)
    assert window.mascot_size == 120 and shown.height() >= 120  # and room for its breath
    dialog.reject()
    thinking = replace(h.runtime.snapshot(), state=AgentState.THINKING)
    h.runtime.snapshot = lambda: thinking  # type: ignore[method-assign]
    window._mascot_follows()
    assert shown.state == "thinking"
    # An expression the agent makes, by a tool the snapshot names as one, shows a while.
    shown.pack.pictures["happy"] = shown.pack.pictures["thinking"]
    marked = replace(thinking, shown_tools={"Expression": "expression"})
    h.runtime.snapshot = lambda: marked  # type: ignore[method-assign]
    window._mascot_heard(ToolStarted(ToolCall("x", "Expression", {"expression": "happy"})))
    assert shown._expression == "happy"
    window.hide()
    shown.opened.emit()  # Open Kaden, from its menu
    assert window.isVisible()
    shown.hidden.emit()  # Hide mascot, from its menu
    await eventually(lambda: window.mascot is None and window.mascot_name is None)
    window.close()


async def test_an_expression_the_life_makes_shows_on_the_mascot(make, qapp, tmp_path):
    from PySide6.QtGui import QColor, QImage

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    for n, name in enumerate(("idle", "happy")):
        image = QImage(32, 32, QImage.Format.Format_ARGB32)
        image.fill(QColor(10 + n * 10, 0, 0))
        image.save(str(folder / f"{name}.png"))
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    await window.use_mascot("fox")
    assert window.mascot is not None
    life.shown = [("expression", {"expression": "happy"})]
    window._life_shown()  # as a change of the life's calls it
    assert window.mascot._expression == "happy" and life.shown == []
    window.close()


async def test_the_life_writes_on_its_board_and_closes_it(make, qapp, tmp_path):
    """A Board call of the life's opens its board with the call's text; the next
    replaces it; close closes it. Quitting closes it too."""
    from PySide6.QtWidgets import QLabel

    class FakeView(QLabel):
        html = ""

        def setHtml(self, html: str, base: object = None) -> None:
            self.html = html

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    window.board_view = FakeView
    assert window.board is None
    life.shown = [("board", {"text": "So $e^{i\\pi}=-1$"})]
    window._life_shown()
    board = window.board
    assert board is not None and board.isVisible()
    assert board.windowTitle() == f"{life.name}'s board"
    life.shown = [("board", {"close": True})]
    window._life_shown()
    assert not board.isVisible()
    life.shown = [("board", {"text": "Again"})]
    window._life_shown()
    assert board.isVisible() and window.board is board
    window.close()
    assert not board.isVisible()


async def test_what_kaden_says_shows_beside_the_mascot_when_asked(make, qapp, tmp_path):
    """With "Show what they say" on: the words of the agent the mascot follows (the
    life's while it runs, else the chats'), not its thinking."""
    from PySide6.QtGui import QColor, QImage

    from kaden.api import Message, MessageCommitted, Reasoning, Text

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor(10, 0, 0))
    image.save(str(folder / "idle.png"))
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.started = 0  # not running: the mascot follows the chats
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    await window.use_mascot("fox")
    shown = window.mascot
    assert shown is not None
    said = MessageCommitted(Message("m1", Role.ASSISTANT, (
        Reasoning("hmm"), Text("Ready when you are.")), 0.0))
    window._mascot_heard(said)
    assert not shown.bubble.isVisibleTo(shown)  # off by default
    window.set_mascot_says(True)
    window._mascot_heard(said)
    assert shown.bubble.text() == "Ready when you are."
    hidden = MessageCommitted(Message("m2", Role.ASSISTANT, (Text("for the model"),),
                                      0.0, hidden=True))
    window._mascot_heard(hidden)
    assert shown.bubble.text() == "Ready when you are."
    # Kaden's window in front: what it says is read there, so the bubble goes, and
    # does not come back when the user leaves.
    window.isActiveWindow = lambda: True  # type: ignore[method-assign]
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert not shown.bubble.isVisibleTo(shown)
    window._mascot_heard(said)
    assert not shown.bubble.isVisibleTo(shown)
    window.isActiveWindow = lambda: False  # type: ignore[method-assign]
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert not shown.bubble.isVisibleTo(shown)
    life.started = 1  # it runs: its words, not the chats'
    life.said = ["Morning! The otters are back."]
    window._mascot_follows()
    assert shown.bubble.text() == "Morning! The otters are back."
    window._mascot_heard(said)  # the chats' are not the life's
    assert shown.bubble.text() == "Morning! The otters are back."
    shown._bubble_clicked()
    life.said.append("Morning! The otters are back.")  # the same words, said again: new
    window._mascot_follows()
    assert shown.bubble.isVisibleTo(shown)
    # With the setting off, what it says meanwhile is not kept for later.
    window.set_mascot_says(False)
    life.said.append("Lunch?")
    window._mascot_follows()
    window.set_mascot_says(True)
    window._mascot_follows()
    assert shown.bubble.text() != "Lunch?"
    window.close()


async def test_what_is_typed_beside_the_mascot_goes_to_whom_it_follows(make, qapp, tmp_path):
    """The life while it runs, else the chats: as typed in their view."""
    from PySide6.QtGui import QColor, QImage

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor(10, 0, 0))
    image.save(str(folder / "idle.png"))
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    await window.begin(None)
    await window.use_mascot("fox")
    assert window.mascot is not None
    life.started = 1  # it runs
    window.mascot.said.emit("Morning, Ahri")

    async def said(harness: Harness, text: str) -> bool:
        return any(text in str(m.blocks) for m in await harness.transcript())
    for _ in range(100):
        if await said(them, "Morning, Ahri"):
            break
        await asyncio.sleep(0.05)
    assert await said(them, "Morning, Ahri")
    life.started = 0  # not running: the chats'
    window.mascot.said.emit("Back to work")
    for _ in range(100):
        if await said(h, "Back to work"):
            break
        await asyncio.sleep(0.05)
    assert await said(h, "Back to work") and not await said(them, "Back to work")
    # Not taken (it is closing, say): the words come back, the reason beside them.
    life.started = 1

    async def closing(text: str, files=(), **kw) -> None:
        raise RuntimeError("it is shutting down")
    them.runtime.send = closing  # type: ignore[method-assign]
    window.mascot.said.emit("Still there?")
    await eventually(lambda: window.mascot.reply.text() == "Still there?")
    assert "shutting down" in window.mascot.bubble.text()
    window.close()


async def test_an_add_on_is_installed_and_removed_where_it_is_used(make, qapp, monkeypatch):
    """Chatterbox, beside the voice provider: Install runs uv with its extra, shows how it
    goes, then offers to start Kaden again; Remove runs it without. The work is the
    window's: Settings opened again shows it under way, then done."""
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    ran: list[list[str]] = []
    finish = asyncio.Event()

    async def run(argv, line):
        ran.append(argv)
        line("Resolved 120 packages")
        await finish.wait()
        return 0
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "installed", lambda addon: False)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    relaunched: list[bool] = []
    monkeypatch.setattr(window, "relaunch", lambda: relaunched.append(True))
    work = window.addon_work
    work.relaunch = window.relaunch
    work.tool = UvTool(frozenset({"desktop"}), "/src/Kaden", "3.14")
    row = AddOnRow(addons.ADDONS[0], work)
    assert row.button.text() == "Install" and "about 3 GB" in row.text()
    row.button.click()
    await eventually(lambda: ran)
    assert ran[-1][-1] == "/src/Kaden[desktop,voice-gpu]"
    await eventually(lambda: "Resolved 120 packages" in row.status.text())
    assert not row.button.isEnabled() and not row.cancel.isHidden()
    assert not row.busy.isHidden()
    row.deleteLater()  # Settings closed while it runs
    again = AddOnRow(addons.ADDONS[0], work)
    assert "Resolved 120 packages" in again.status.text() and not again.button.isEnabled()
    finish.set()
    await eventually(lambda: not again.restart.isHidden())
    assert "Restart Kaden" in again.restart.text() and again.busy.isHidden()
    # Its module is not loaded until the restart: still "installed", as this run did.
    assert "Installed" in AddOnRow(addons.ADDONS[0], work).status.text()
    again.restart.click()
    assert relaunched == [True]
    # Installed: Remove, the same way.
    monkeypatch.setattr(addons, "installed", lambda addon: True)
    work.done.clear()
    work.tool = UvTool(frozenset({"voice-gpu"}), "/src/Kaden", "3.14")
    removing = AddOnRow(addons.ADDONS[0], work)
    assert removing.button.text() == "Remove"
    removing.button.click()
    await eventually(lambda: len(ran) == 2)
    assert ran[-1][-1] == "/src/Kaden[desktop]"
    await eventually(lambda: "Removed" in removing.status.text())
    window.close()


async def test_an_install_is_cancelled_only_before_it_changes_kaden(make, qapp, monkeypatch):
    """Downloading, Cancel stops it and nothing changed; once uv starts changing Kaden's
    environment ("Prepared …"), stopping would leave it half done: no Cancel."""
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    step = asyncio.Event()
    stopped: list[bool] = []

    async def run(argv, line):
        line("Downloading torch (800 MiB)")
        try:
            await step.wait()
        except asyncio.CancelledError:
            stopped.append(True)
            raise
        line("Prepared 40 packages in 3m")
        await asyncio.Event().wait()
        return 0
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "installed", lambda addon: False)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    work = window.addon_work
    work.tool = UvTool(frozenset(), "/src/Kaden", None)
    row = AddOnRow(addons.ADDONS[0], work)
    row.button.click()
    await eventually(lambda: "Downloading" in row.status.text())
    row.cancel.click()
    await eventually(lambda: stopped)
    assert "Stopped before anything" in row.status.text() and row.button.isEnabled()
    row.button.click()
    await eventually(lambda: "Downloading" in row.status.text())
    step.set()
    await eventually(lambda: "Prepared" in row.status.text())
    assert row.cancel.isHidden()
    work.cancel()  # no longer possible
    assert work.running is not None
    window.close()


async def test_a_cancelled_install_does_not_take_over_the_next(make, qapp, monkeypatch):
    """Cancel, then Install again before the first uv has ended: the second is the one
    shown, and can be cancelled."""
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    ending = asyncio.Event()
    started: list[int] = []

    async def run(argv, line):
        started.append(1)
        line("Downloading torch")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await ending.wait()  # uv takes its time to stop
            raise
        return 0
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    work = window.addon_work
    work.tool = UvTool(frozenset(), "/src/Kaden", None)
    row = AddOnRow(addons.ADDONS[0], work)
    row.button.click()
    await eventually(lambda: "Downloading" in row.status.text())
    row.cancel.click()
    row.button.click()
    await eventually(lambda: len(started) == 2)
    ending.set()
    await asyncio.sleep(0.05)
    assert work.running is addons.ADDONS[0] and not row.cancel.isHidden()
    assert not row.button.isEnabled()
    window.close()


async def test_a_removal_cannot_be_cancelled(make, qapp, monkeypatch):
    """Removing changes Kaden from its first step: stopped, it would be half removed."""
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    async def run(argv, line):
        line("Resolved 40 packages")
        await asyncio.Event().wait()
        return 0
    monkeypatch.setattr(addons, "run", run)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    work = window.addon_work
    work.tool = UvTool(frozenset({"voice-gpu"}), "/src/Kaden", "3.14")
    row = AddOnRow(addons.ADDONS[0], work)
    assert row.button.text() == "Remove"
    row.button.click()
    await eventually(lambda: "Resolved" in row.status.text())
    assert row.cancel.isHidden()
    work.running = None  # let the window close
    window.close()


async def test_quitting_waits_for_uv_once_it_changes_kaden(make, qapp, monkeypatch):
    """Quit while uv changes Kaden's environment: the app stays until it is done, then
    closes; while it only downloads, quitting stops it."""
    from kaden import addons
    from kaden.addons import UvTool

    finish = asyncio.Event()

    async def run(argv, line):
        line("Prepared 40 packages")
        await finish.wait()
        return 0
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    closed: list[bool] = []
    window.closed.connect(lambda: closed.append(True))
    work = window.addon_work
    work.tool = UvTool(frozenset(), "/src/Kaden", None)
    work.start(addons.ADDONS[0])
    await eventually(lambda: not work.cancellable)
    window.quit()
    assert not closed
    finish.set()
    await eventually(lambda: closed)
    assert work.done == {"Chatterbox": True}


async def test_quitting_while_it_downloads_stops_it(make, qapp, monkeypatch):
    from kaden import addons
    from kaden.addons import UvTool

    stopped: list[bool] = []

    async def run(argv, line):
        line("Downloading torch")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.append(True)
            raise
        return 0
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    work = window.addon_work
    work.tool = UvTool(frozenset(), "/src/Kaden", None)
    work.start(addons.ADDONS[0])
    await eventually(lambda: work.line == "Downloading torch")
    window.quit()
    await eventually(lambda: stopped)
    assert work.running is None


async def test_the_add_on_row_is_under_the_voice_provider(make, qapp, monkeypatch):
    """The provider is the app's, shown once with Ambient's group or without: so is
    Chatterbox's row, even with only Kokoro installed (no provider to choose)."""
    from kaden import addons

    monkeypatch.setattr(addons, "installed", lambda addon: False)
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    work = window.addon_work
    for dialog in (SettingsDialog(window, h.runtime, controller, await h.runtime.settings(),
                                  [], 0.0, install=work),
                   await life_dialog(window, h.runtime, controller, install=work)):
        assert dialog.voice_rows.natural is not None
        assert dialog.voice_rows.natural.addon.name == "Chatterbox"
        dialog.reject()
    window.close()


async def test_the_board_is_installed_from_the_lifes_tools(make, qapp, monkeypatch):
    """The board is Ambient's: its row is on Ambient's Tools page in Settings, even
    with no tool settings there, and not in the chats' Settings."""
    from kaden import addons

    monkeypatch.setattr(addons, "installed", lambda addon: False)
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    work = window.addon_work
    life = await life_dialog(window, h.runtime, controller, install=work)
    assert life.life is not None
    board = life.life.board_row
    assert board is not None and board.addon.name == "Board"
    life.show_page("Tools")
    assert board.isVisibleTo(life)
    chats = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                           0.0, install=work)
    assert chats.life is None
    assert [row.addon.name for row in chats.findChildren(type(board))] == ["Chatterbox"]
    without = await life_dialog(window, h.runtime, controller)
    assert without.life is not None and without.life.board_row is None
    for dialog in (life, chats, without):
        dialog.reject()
    window.close()


async def test_without_uv_it_says_how_instead(make, qapp, monkeypatch):
    from kaden import addons
    from kaden.frontends.desktop.settings import AddOnRow

    monkeypatch.setattr(addons, "installed", lambda addon: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    row = AddOnRow(addons.ADDONS[0], window.addon_work)  # tool: None
    assert not row.button.isEnabled()
    assert 'uv tool install --python 3.14 "kaden[desktop,voice-gpu]"' in \
        row.status.text()
    window.close()


async def test_a_failed_install_says_why_and_can_be_tried_again(make, qapp, monkeypatch):
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    async def run(argv, line):
        line("error: No solution found")
        return 1
    monkeypatch.setattr(addons, "run", run)
    monkeypatch.setattr(addons, "installed", lambda addon: False)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.addon_work.tool = UvTool(frozenset(), "/src/Kaden", None)
    row = AddOnRow(addons.ADDONS[0], window.addon_work)
    row.button.click()
    await eventually(lambda: "No solution found" in row.status.text())
    assert row.button.isEnabled() and row.restart.isHidden()
    window.close()


async def test_an_add_on_kadens_python_cannot_take_says_so(make, qapp, monkeypatch):
    from kaden import addons
    from kaden.addons import UvTool
    from kaden.frontends.desktop.settings import AddOnRow

    monkeypatch.setattr(addons, "installed", lambda addon: False)
    monkeypatch.setattr(addons, "unfit", lambda addon, python=None: True)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.addon_work.tool = UvTool(frozenset(), "/src/Kaden", "3.13")
    row = AddOnRow(addons.ADDONS[0], window.addon_work)
    assert not row.button.isEnabled() and "Python 3.14" in row.status.text()
    window.close()


async def test_restart_kaden_ends_the_app_to_start_it_again(make, qapp, monkeypatch):
    from kaden import addons

    monkeypatch.setattr(addons, "relaunch", False)
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    window.relaunch()
    assert addons.relaunch and window._quitting


async def test_the_mascot_is_chosen_in_the_lifes_settings_too(make, qapp, tmp_path):
    """The same setting as in the chats' Settings: in Ambient, where it follows the
    life, its own settings show it."""
    from PySide6.QtGui import QColor, QImage

    from kaden.frontends import mascot as mascot_module

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor(10, 0, 0))
    image.save(str(folder / "idle.png"))
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.view_gear_button.click()
    dialog = await eventually(lambda: is_life_settings(window._dialog)
                              and window._dialog.isVisible() and window._dialog)
    names = [dialog.mascot.itemText(i) for i in range(dialog.mascot.count())]
    assert names == ["Off", "fox"]
    dialog.mascot.setCurrentText("fox")  # at once
    await eventually(lambda: window.mascot is not None and window.mascot_name == "fox")
    dialog.mascot_size.setValue(150)
    assert window.mascot_size == 150
    assert not dialog.mascot_rows.says.isChecked()
    dialog.mascot_rows.says.click()  # Show what they say: at once
    assert window.mascot_says
    assert dialog.mascot_rows.on_top.isChecked()
    dialog.mascot_rows.on_top.click()  # Keep mascot on top: at once
    assert not window.mascot_on_top
    assert window.mascot.windowTitle() == mascot_module.TITLE
    # Import…: a folder of pictures becomes a pack, listed and shown; one without an
    # idle picture is said in the window.
    other = tmp_path / "Cat"
    other.mkdir()
    image.save(str(other / "idle.png"))
    await dialog.mascot_rows._import(other)
    assert dialog.mascot.currentText() == "Cat"
    await eventually(lambda: window.mascot_name == "Cat")
    empty = tmp_path / "Empty"
    empty.mkdir()
    await dialog.mascot_rows._import(empty)
    assert "idle.png" in dialog.error.text() and window.mascot_name == "Cat"
    dialog.reject()
    window.close()


async def test_scrolling_over_a_setting_does_not_change_it(make, qapp):
    """The wheel over a dropdown or a number box is the page's, as the pointer passes on
    its way: a model chosen by a scroll was saved once. Clicked into, it takes the wheel."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox

    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    dialogs = (SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                              0.0),
               await life_dialog(window, h.runtime, controller))

    def wheel(widget) -> QWheelEvent:
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)
        return event

    def value(box) -> object:
        return box.currentIndex() if isinstance(box, QComboBox) else box.text()

    for dialog in dialogs:
        boxes = dialog.findChildren(QComboBox) + dialog.findChildren(QAbstractSpinBox)
        assert boxes
        for box in boxes:
            assert box.focusPolicy() == Qt.FocusPolicy.StrongFocus  # not by the wheel
            before = value(box)
            assert not wheel(box).isAccepted(), box  # left for the page, which scrolls
            assert value(box) == before, box
    # Clicked into, it is the box's.
    combo = dialogs[1].life.model
    combo.addItem("Another", "another")
    combo.setCurrentIndex(0)
    combo.hasFocus = lambda: True  # type: ignore[method-assign]
    wheel(combo)
    assert combo.currentIndex() == 1


async def test_the_last_mascot_chosen_is_the_one_shown(make, qapp, tmp_path, monkeypatch):
    """A pack still loading when Off is chosen is not shown after."""
    import threading

    from PySide6.QtGui import QColor, QImage

    from kaden.frontends import mascot as mascot_module

    folder = tmp_path / "mascots" / "fox"
    folder.mkdir(parents=True)
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor(10, 0, 0))
    image.save(str(folder / "idle.png"))
    release = threading.Event()
    loaded = mascot_module.load_pack

    def slow(path: Path):
        release.wait(5)
        return loaded(path)

    monkeypatch.setattr(mascot_module, "load_pack", slow)
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json")
    asyncio.create_task(controller.run())
    first = asyncio.create_task(window.use_mascot("fox"))
    await asyncio.sleep(0.05)
    await window.use_mascot(None)
    release.set()
    await first
    assert window.mascot is None and window.mascot_name is None
    window.close()


async def test_the_lifes_memory_is_read_and_deleted_but_never_rewritten(make, qapp):
    """Its notes are its own understanding: the user may read them and delete one (what it
    knows about them is theirs to remove), but changes one by telling it, never by editing
    it behind its back."""
    from kaden.frontends.desktop.dialogs import NoteDialog

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    them.store.save("K5", "who K5 is", "Likes otters.", None, None)
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_settings()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    window._dialog.show_page("Memory")
    memory = window._dialog.life.memory
    await eventually(lambda: memory.entries.findItems("K5", Qt.MatchFlag.MatchExactly))
    assert memory.add_button.isHidden() and memory.edit_button.text() == "Open…"
    memory.entries.setCurrentItem(memory.entries.findItems("K5", Qt.MatchFlag.MatchExactly)[0])
    assert memory.forget_button.isEnabled()
    memory.edit_button.click()
    [note] = memory.findChildren(NoteDialog)
    assert note.text.isReadOnly() and note.title.isReadOnly() and note.save_button is None
    window.close()


async def test_a_quick_switch_sits_in_the_lifes_header_and_flips_at_once(make, qapp):
    """Spectator's switch, or any a Tools module marks quick: the user's, beside its name,
    lit while on; one click applies it."""
    from kaden.api import ToolSetting
    from kaden.runtime import ModuleState

    switch = ToolSetting("spectator", "Spectator", "boolean", False, icon="screen")
    h: Harness = await make()
    await h.start()
    them: Harness = await make(modules=ModuleState(tool_settings=(switch,)))
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    assert not window.findChildren(QToolButton, "quickSwitch")  # the chats have none
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    await eventually(lambda: window.findChildren(QToolButton, "quickSwitch"))
    [button] = window.findChildren(QToolButton, "quickSwitch")
    assert button.isVisibleTo(window) and not button.isChecked()
    assert "Spectator" in button.toolTip() and "off" in button.toolTip()
    button.click()
    await eventually(lambda: them.runtime._modules.tool_values.get("spectator") is True)
    await eventually(lambda: button.isChecked() and "on" in button.toolTip())
    window.continuous_switch.click()  # back to the chats: it goes with the life's view
    await eventually(lambda: not window.showing_life)
    assert not button.isVisibleTo(window)
    window.close()


async def test_the_lifes_daily_amount_is_set_in_its_settings(make, qapp, monkeypatch):
    """At once, without a restart; empty for no limit. Raising it is confirmed first."""
    from kaden.frontends.desktop import settings as settings_module

    asked: list[str] = []

    def confirm(parent, title, apply, **kw):  # the user says yes
        asked.append(kw["details"])
        apply()
    monkeypatch.setattr(settings_module, "confirm", confirm)
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_settings()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    dialog = window._dialog
    assert dialog.life.daily.text() == "1"
    dialog.life.daily.setText("2.50")
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    assert life.daily_usd == 2.5 and life.restarted == 0
    assert asked == ["This change raises the daily amount from $1 to $2.50."]
    window.open_settings()
    await eventually(lambda: window._dialog is not dialog and window._dialog.isVisible())
    window._dialog.life.daily.setText("lots")
    window._dialog._save()
    assert window._dialog.isVisible() and window._dialog.error.isVisible()
    window._dialog.life.daily.setText("")
    window._dialog._save()
    await eventually(lambda: life.daily_usd is None)


async def test_the_lifes_model_is_chosen_in_its_settings(make, qapp):
    """A model of its own for all it does, or the chats'; a change restarts it."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_settings()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    dialog = window._dialog
    choices = [dialog.life.model.itemData(i) for i in range(dialog.life.model.count())]
    assert choices[0] is None and "fake-2" in choices  # the chats', then the provider's
    assert dialog.life.model.currentData() is None
    assert dialog.restart_button.isHidden()
    dialog.life.model.setCurrentIndex(dialog.life.model.findData("fake-2"))
    assert not dialog.restart_button.isHidden()  # before saving: it waits for a restart
    assert not dialog.life.restart_notice.isHidden()
    dialog.life.model.setCurrentIndex(0)
    assert dialog.restart_button.isHidden()  # back to what runs
    dialog.life.model.setCurrentIndex(dialog.life.model.findData("fake-2"))
    dialog.restart_button.click()  # saved and restarted at once
    await eventually(lambda: life.model == "fake-2" and life.restarted == 1)
    await eventually(lambda: window.showing_life and window.waking.isHidden())
    window.open_settings()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog is not dialog and window._dialog.isVisible())
    assert window._dialog.restart_button.isHidden()  # what was saved runs
    window._dialog.reject()


async def test_the_lifes_settings_are_pages_that_do_not_grow(make, qapp):
    """As your own Settings: a page each for who they are and what they run on, their
    tools and their saved answers; however many answers there are, the window keeps its
    size and the page scrolls."""
    from kaden.api import PermissionRule
    from tests.fakes.tools import configurable

    rules = tuple(PermissionRule.parse(f"Bash(echo {i})", allow=True) for i in range(60))
    h: Harness = await make(modules=ModuleState(tool_settings=tuple(configurable.user_config)),
                            permission_rules=rules)
    await h.start()
    window, _, _ = await open_window(h)
    dialog = await life_dialog(window, h.runtime, window.home)
    dialog.show()
    for _ in range(3):
        qapp.processEvents()
    assert dialog.page_names()[-5:] == [
        "AMBIENT", "General", "Tools", "Saved answers", "Memory"]
    assert dialog.height() < 800  # not one row more per answer
    dialog.show_page("Saved answers")
    assert dialog.stack.currentWidget().isVisible()
    dialog.close()


async def test_the_life_speaks_in_its_own_voice_chosen_in_its_settings(make, qapp):
    """Its settings choose its voice, of the chats' provider, at once; voice speaks as it
    in its view and as the chats' voice in theirs."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.voice.set_voice("Bella")
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    assert window.voice.speaking_as == "Bella"  # the chats' until one is chosen
    window.view_gear_button.click()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog.isVisible())
    dialog = window._dialog
    rows = dialog.life.voice_rows
    names = [rows.voice.itemText(i) for i in range(rows.voice.count())]
    assert names == ["Same as your chats", *window.voice.voices()]
    assert rows.voice.currentIndex() == 0 and rows.play.isEnabled()
    rows.voice.setCurrentText("Nicole")
    assert window.life_voice == "Nicole" and window.voice.speaking_as == "Nicole"
    assert window.voice.voice == "Bella"  # the chats' stays theirs
    dialog.reject()
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert window.voice.speaking_as == "Bella"
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    assert window.voice.speaking_as == "Nicole"
    # One the provider no longer has shows as the chats', and is that from then on.
    window.set_life_voice("Gone")
    window.view_gear_button.click()
    await eventually(lambda: is_life_settings(window._dialog)
                     and window._dialog is not dialog and window._dialog.isVisible())
    assert window._dialog.life.voice_rows.voice.currentIndex() == 0 and window.life_voice is None
    window._dialog.reject()
    window.close()


async def test_the_lifes_settings_show_their_descriptions_whole(make, qapp):
    from PySide6.QtWidgets import QLabel

    from tests.fakes.tools import configurable

    h: Harness = await make(modules=ModuleState(tool_settings=tuple(configurable.user_config)))
    await h.start()
    window, _, _ = await open_window(h)
    dialog = await life_dialog(window, h.runtime, window.home)
    dialog.show()
    # A window manager may give it little height: its pages scroll rather than cut text off.
    dialog.resize(900, 200)
    for _ in range(3):
        qapp.processEvents()
        await asyncio.sleep(0.02)
    wrapped = [label for label in dialog.findChildren(QLabel)
               if label.wordWrap() and label.isVisible() and label.text()]
    assert wrapped
    for label in wrapped:
        assert label.height() >= label.heightForWidth(label.width()), label.text()
    dialog.close()


async def test_in_the_lifes_view_an_answer_is_once_or_for_good(make, qapp):
    """Its conversation never ends, so "for this conversation" would only last until its
    process restarts: not offered there."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make(permissions=PermissionPolicy.ASK)
    them.tools.instant("BiliMessage", read_only=False)
    them.core.add(Step(calls=[call("BiliMessage", {"to": "900", "text": "hi"})]),
                  Step(text="sent"))
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life and window.controller is not window.home)
    window.controller.send("say hi to K5")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    labels = [b.text() for b in card.findChildren(QPushButton)]
    assert labels == ["Allow once", "Always allow BiliMessage", "Deny"]


class FakeTray:
    def __init__(self) -> None:
        self.shown: list[tuple[str, str]] = []

    def showMessage(self, title: str, text: str, *args: Any) -> None:
        self.shown.append((title, text))

    def hide(self) -> None:
        pass


async def test_a_question_waiting_while_you_are_away_is_a_notification(make, qapp):
    """The window not in front: Kaden's question, or the life's, comes as a desktop
    notification, and clicking it shows the question."""
    from kaden.api import Prompt, ToolCall

    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.tools.instant("Bash", read_only=False)
    h.core.add(Step(calls=[call("Bash", {"command": "git push"})]), Step(text="ok"))
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.name = "Ahri"
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    tray = window.tray = FakeTray()  # type: ignore[assignment]
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    assert not window.isActiveWindow()  # not on screen: away
    controller.send("push it")
    await eventually(lambda: tray.shown)
    assert tray.shown == [("Kaden needs your answer", "Run a command: git push")]
    life.asked.append(Prompt("p1", "permission", "May I?", call=ToolCall(
        "c1", "BiliMessage", {"to": "900", "text": "hi"})))
    for listener in life.listeners:
        listener()
    await eventually(lambda: len(tray.shown) == 2)
    title, text = tray.shown[1]
    assert title == "Ahri needs your answer" and text
    window.notification_clicked()  # brings their view, where the question is
    await eventually(lambda: window.showing_life)


async def test_always_allow_on_a_chain_names_each_part_it_keeps(make, qapp):
    from kaden.api import PermissionRule

    h: Harness = await make(permissions=PermissionPolicy.ASK)
    h.tools.instant("Bash", read_only=False)
    h.core.add(Step(calls=[call("Bash", {"command": "cp /tmp/a.png b.png && ls -la b.png"})]), Step(text="ok"),
               Step(calls=[call("Bash", {"command": "ls\nrm -rf x"})]), Step(text="ok"))
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("copy it")
    await eventually(lambda: window.conversation.prompts.count() == 1)
    card = window.conversation.prompts.itemAt(0).widget()
    [always] = buttons(card, "Always allow “cp” and “ls”")
    always.click()
    await eventually(lambda: window.conversation.prompts.count() == 0 and not controller.model.busy)
    rules = (await h.runtime.settings()).permission_rules
    assert rules == (PermissionRule("Bash", "cp"), PermissionRule("Bash", "ls"))
    controller.send("and this")  # what cannot be read with certainty: no "always"
    await eventually(lambda: window.conversation.prompts.count() == 1)
    labels = [b.text() for b in window.conversation.prompts.itemAt(0).widget().findChildren(QPushButton)]
    assert labels == ["Allow once", "Allow for this conversation", "Deny"]


async def test_the_lifes_saved_answers_are_in_its_settings(make, qapp):
    """Its own, apart from the chats': seen and taken back there, at once."""
    from kaden.api import PermissionRule, SettingsUpdate

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    await them.runtime.update_settings(SettingsUpdate(permission_rules=[
        PermissionRule("BiliMessage"), PermissionRule("Bash", "cp")]))
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_settings()
    dialog = await eventually(lambda: is_life_settings(window._dialog)
                              and window._dialog.isVisible() and window._dialog)
    assert [dialog.life.answers.rules.item(i).text()
            for i in range(dialog.life.answers.rules.count())] == [
        "Always allow: BiliMessage", "Always allow: Bash: cp"]
    dialog.life.answers.rules.setCurrentRow(1)
    dialog.life.answers.remove.click()
    dialog._save()
    await eventually(lambda: not dialog.isVisible())
    assert (await them.runtime.settings()).permission_rules == (PermissionRule("BiliMessage"),)
    assert life.restarted == 0  # at once


def test_a_reply_takes_the_colours_of_a_new_theme(qapp, system_theme):
    from kaden.frontends.desktop import syntax

    theme.set_theme(qapp, "light")
    bubble = AssistantBubble(AssistantItem(
        text="Call `area`.\n\n```python\ndef area(r):\n    pass\n```", final=True))
    assert colours_of(bubble)["def"] == syntax.colors(dark=False)["keyword"].lower()
    theme.set_theme(qapp, "dark")
    qapp.processEvents()
    assert colours_of(bubble)["def"] == syntax.colors(dark=True)["keyword"].lower()
    inline = next(f for f in _fragments(bubble) if f.text() == "area")
    assert inline.charFormat().background().color().name() == theme.current().select.lower()


def _fragments(bubble: AssistantBubble) -> list[Any]:
    found = []
    block = bubble.body.document().begin()
    while block.isValid():
        fragments = block.begin()
        while not fragments.atEnd():
            found.append(fragments.fragment())
            fragments += 1
        block = block.next()
    return found


def test_a_spinner_turns_only_while_it_shows(qapp):
    from kaden.frontends.desktop.widgets import Spinner

    spinner = Spinner()
    assert not spinner._timer.isActive()
    spinner.show()
    assert spinner._timer.isActive()
    spinner.hide()
    assert not spinner._timer.isActive()


async def test_pictures_pasted_at_once_are_each_kept(make, qapp):
    from PySide6.QtGui import QImage

    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    for _ in range(4):
        window._paste_image(image)
    await eventually(lambda: len(window.attachments.paths()) == 4)
    assert len(set(window.attachments.paths())) == 4


def test_a_streaming_reply_renders_each_finished_part_once(qapp, monkeypatch):
    rendered: list[str] = []
    original = messages_module.MarkdownView.setMarkdown

    def counting(self: Any, markdown: str) -> None:
        rendered.append(markdown)
        original(self, markdown)

    monkeypatch.setattr(messages_module.MarkdownView, "setMarkdown", counting)
    item = AssistantItem(text="")
    bubble = AssistantBubble(item)
    text = ""
    for part in ("First paragraph.\n\n", "```python\nx = 1\n\ny = 2\n```\n\n",
                 "Third para", "graph.\n\nFourth"):
        text += part
        item.text = text
        bubble._render()
    assert sum("First paragraph." in markdown for markdown in rendered) == 1
    assert sum("y = 2" in markdown for markdown in rendered) == 1  # a fence is one part
    assert "Fourth" in bubble.body.toPlainText()
    item.final = True
    bubble._render()  # once it is whole: all of it, in one view
    assert bubble.parts == [] and "First paragraph." in bubble.body.toPlainText()
    assert "Fourth" in bubble.body.toPlainText()


async def test_the_window_paints_its_icons_only_when_they_change(make, qapp, monkeypatch):
    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)
    painted: list[str] = []
    original = theme.icon

    def counting(name: str, *args: Any, **kwargs: Any) -> Any:
        painted.append(name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(theme, "icon", counting)
    window._refresh_status()
    window._show_voice()
    assert painted == []  # nothing changed since they were painted


async def test_in_the_lifes_view_a_change_updates_only_what_it_does(make, qapp, monkeypatch):
    from kaden.frontends.viewmodel import PromptsChanged

    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)
    window._life_on = True
    refreshed: list[bool] = []
    monkeypatch.setattr(window, "_refresh_status", lambda: refreshed.append(True))
    window._pane_changed(PromptsChanged())
    assert refreshed == []


def test_a_steps_details_show_each_argument_with_its_real_lines(qapp):
    import json

    from kaden.frontends.viewmodel import ToolItem

    page = "<html>\n  <body>Hi</body>\n</html>"
    item = ToolItem("c", "Write", json.dumps({"file_path": "/tmp/a.html", "content": page}))
    card = ToolCard(item, lambda _call_id: None)
    shown = card.details.toPlainText()
    assert "\\n" not in shown
    assert shown.startswith(f"file_path: /tmp/a.html\ncontent: {page}")
    item.arguments = '{"file_path": "/tmp/a.ht'  # still streaming: as it comes
    card.refresh()
    assert card.details.toPlainText() == '{"file_path": "/tmp/a.ht'


FOX = {"name": "Fox Den", "base": "dark",
       "overrides": {"accent": "#FF8A3D", "bg": "#f80", "code.keyword": "#FFB37A",
                     "sparkles": "#FFFFFF", "text": "orange"}}


def test_a_theme_file_is_a_base_and_the_colours_over_it(tmp_path):
    """As Claude Code's custom themes: the file's name is its slug; name, base and
    overrides are optional; a wrong name or colour is skipped and said, the rest kept."""
    (tmp_path / "fox.json").write_text(json.dumps(FOX))
    (tmp_path / "plain.json").write_text("{}")
    (tmp_path / "broken.json").write_text("{not json")
    (tmp_path / "notes.txt").write_text("not a theme")
    themes = theme.read_themes(tmp_path)
    assert set(themes) == {"fox", "plain", "broken"}
    fox = themes["fox"]
    assert fox.name == "Fox Den" and fox.palette.dark
    assert fox.palette.accent == "#ff8a3d" and fox.palette.bg == "#ff8800"  # #rgb too
    assert fox.palette.text == theme.DARK.text and fox.palette.side == theme.DARK.side
    assert fox.code == {"keyword": "#ffb37a"}
    assert any("sparkles" in p for p in fox.problems)
    assert any("orange" in p for p in fox.problems)
    assert themes["plain"].name == "plain" and themes["plain"].palette == theme.DARK
    assert themes["broken"].problems  # listed, with what is wrong
    assert theme.read_themes(tmp_path / "missing") == {}


def test_a_chosen_theme_colours_the_app_and_the_code_and_survives_a_zoom(
        tmp_path, qapp, system_theme, unzoomed):
    (tmp_path / "fox.json").write_text(json.dumps(FOX))
    theme.set_custom(theme.read_themes(tmp_path))
    theme.set_theme(qapp, "custom:fox")
    assert theme.choice() == "custom:fox"
    assert theme.current().accent == "#ff8a3d" and theme.current().dark
    assert theme.code_colours()["keyword"] == "#ffb37a"
    from kaden.frontends.desktop import syntax
    assert theme.code_colours()["string"] == syntax.colors(dark=True)["string"]
    theme.set_zoom(qapp, 1.25)
    assert theme.current().accent == "#ff8a3d"  # zooming keeps the theme
    theme.set_theme(qapp, "custom:gone")  # a theme whose file is gone
    assert theme.choice() == "system"
    theme.set_custom({})


async def test_custom_themes_are_in_the_menu_and_follow_their_files(
        make, qapp, system_theme, tmp_path):
    folder = tmp_path / "themes"
    folder.mkdir()
    (folder / "fox.json").write_text(json.dumps(FOX))
    await window_module.load_themes(folder)
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json")
    asyncio.create_task(controller.run())
    fox = window.theme_actions["custom:fox"]
    assert fox.text() == "Fox Den" and "sparkles" in fox.toolTip()
    fox.trigger()
    assert theme.current().accent == "#ff8a3d"
    # Live: the folder and each theme file are watched; a change reads them again.
    watch = window._themes_watch
    assert str(folder) in watch.directories() and str(folder / "fox.json") in watch.files()
    (folder / "fox.json").write_text(json.dumps({**FOX, "overrides": {"accent": "#00AA00"}}))
    def changed(signal: Any, path: Path) -> None:  # as Qt does, on its own loop
        signal.emit(str(path))
        assert window._themes_due.isActive()  # one read, a moment on, for a burst
        window._themes_due.stop()
        window._themes_due.timeout.emit()
    changed(watch.fileChanged, folder / "fox.json")
    await eventually(lambda: theme.current().accent == "#00aa00")
    (folder / "moss.json").write_text('{"name": "Moss", "base": "light"}')
    changed(watch.directoryChanged, folder)
    await eventually(lambda: "custom:moss" in window.theme_actions)
    assert str(folder / "moss.json") in watch.files()
    theme.set_custom({})


async def test_a_theme_change_restyles_only_when_the_chosen_theme_changed(
        make, qapp, system_theme, tmp_path):
    """Editing another theme, or a stray file in the folder, leaves the look alone;
    deleting the chosen theme's file goes back to System. A deleted folder comes back."""
    folder = tmp_path / "themes"
    folder.mkdir()
    (folder / "fox.json").write_text(json.dumps(FOX))
    (folder / "moss.json").write_text('{"name": "Moss", "base": "light"}')
    await window_module.load_themes(folder)
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json")
    asyncio.create_task(controller.run())
    window.theme_actions["custom:fox"].trigger()
    painted = theme.current()
    (folder / "moss.json").write_text('{"name": "Moss", "base": "dark"}')
    window._reload_themes()
    await eventually(lambda: theme.custom()["moss"].palette.dark)  # read
    assert theme.current() is painted  # not restyled
    (folder / "fox.json").unlink()
    window._reload_themes()
    await eventually(lambda: theme.choice() == "system")
    assert window.theme_actions["system"].isChecked()
    shutil.rmtree(folder)
    window._reload_themes()
    await eventually(lambda: str(folder) in window._themes_watch.directories())  # again
    theme.set_custom({})


def test_a_long_running_step_counts_its_seconds(qapp):
    """As Claude Code shows a long command's time: a step running more than a few seconds
    says how long, on its card and on its group's folded line, and stops when it ends."""
    from kaden.frontends.viewmodel import Phase, ToolItem

    item = ToolItem("c1", "Bash", '{"command": "pytest"}', phase=Phase.RUNNING,
                    running_since=time.time())
    assert item.state_label == "running"  # not for a short step
    item.running_since = time.time() - 12
    assert item.state_label == "running · 12s"
    card = ToolCard(item, lambda _call_id: None)
    group = StepGroup(lambda _call_id: None)
    group.set_members([card])
    assert card.state.text() == "running · 12s" and "12s" in group.state.text()
    assert card.ticking.isActive() and group.ticking.isActive()
    item.running_since = time.time() - 15
    card.ticking.timeout.emit()  # a second on: only the time changes
    group.ticking.timeout.emit()
    assert card.state.text() == "running · 15s" and "15s" in group.state.text()
    item.status, item.phase, item.duration_s = ToolStatus.OK, Phase.DONE, 12.0
    card.refresh()
    group.refresh()
    assert not card.ticking.isActive() and not group.ticking.isActive()


async def test_the_lifes_view_is_lit_from_above_and_a_chat_is_not(make, qapp):
    """Its own place: a glow of the theme's accent from the top, fading into the
    background; a work chat's background is flat."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.resize(1000, 700)
    window.show()
    bg = QColor(theme.current().bg)

    def top_left() -> QColor:  # beside the column, below the header
        qapp.processEvents()
        area = window.main_area
        return area.grab().toImage().pixelColor(12, area.height() // 6)

    assert top_left() == bg
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    lit = await eventually(lambda: (c := top_left()) != bg and c)
    accent = QColor(theme.current().accent)
    assert abs(lit.hue() - accent.hue()) < 20  # a tint of it
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert await eventually(lambda: top_left() == bg)
    window.close()


async def test_a_life_held_by_a_prompt_is_waiting_for_you(make, qapp):
    h: Harness = await make()
    await h.start()
    them: Harness = await make(permissions=PermissionPolicy.ASK)
    them.tools.instant("post", read_only=False)
    them.core.add(Step(calls=[call("post", {"step_summary": "Posting a drawing"})]),
                  Step(text=""))
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    await them.runtime.activate()
    await eventually(lambda: window.duty_label.text() == "Waiting for you")
    window.close()


def solid_image(path: Path, colour: str, size: tuple[int, int] = (64, 36)) -> None:
    from PySide6.QtGui import QImage

    image = QImage(*size, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    assert image.save(str(path))


def test_a_theme_may_name_a_picture_for_continuous(tmp_path, qapp):
    """Relative to the theme's file; dimmed by default; a missing picture or a dim out of
    range is skipped and said, the rest of the theme kept."""
    solid_image(tmp_path / "den.png", "#ff0000")
    (tmp_path / "den.json").write_text(json.dumps({"life_background": "den.png"}))
    (tmp_path / "dim.json").write_text(json.dumps({
        "life_background": str(tmp_path / "den.png"), "life_background_dim": 0.3}))
    (tmp_path / "gone.json").write_text(json.dumps({
        "life_background": "nowhere.png", "life_background_dim": 2,
        "overrides": {"accent": "#123456"}}))
    themes = theme.read_themes(tmp_path)
    den = themes["den"].life_background
    assert den is not None and den.image.width() == 64 and den.dim == 0.65
    assert themes["dim"].life_background.dim == 0.3
    gone = themes["gone"]
    assert gone.life_background is None and gone.palette.accent == "#123456"
    assert any("nowhere.png" in p for p in gone.problems)
    assert any("life_background_dim" in p for p in gone.problems)
    assert themes["den"].problems == ()
    (tmp_path / "text.png").write_text("not an image")
    for slug, picture, dim in (("words", "text.png", True), ("number", 7, 0.5),
                               ("nobody", "~nobody-at-all/x.png", 0.5)):
        (tmp_path / f"{slug}.json").write_text(json.dumps({
            "life_background": picture, "life_background_dim": dim}))
    themes = theme.read_themes(tmp_path)  # none of them stops the others being read
    for slug in ("words", "number", "nobody"):
        assert themes[slug].life_background is None and themes[slug].problems
    assert any("life_background_dim" in p for p in themes["words"].problems)


def test_a_picture_covers_the_view_without_being_stretched(qapp, tmp_path):
    """Scaled to cover, the rest cut off evenly: a quarter-width stripe of a 2:1 picture
    in a 1000×700 area ends at 150 px (7× of 50, less 200 cut on each side), not at 250."""
    from PySide6.QtGui import QImage
    from PySide6.QtGui import QPainter as Painter

    from kaden.frontends.desktop.widgets import Backdrop

    image = QImage(200, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("#0000ff"))
    with_stripe = Painter(image)
    with_stripe.fillRect(0, 0, 50, 100, QColor("#ff0000"))
    with_stripe.end()
    image.save(str(tmp_path / "stripe.png"))
    (tmp_path / "stripe.json").write_text(json.dumps({
        "life_background": "stripe.png", "life_background_dim": 0}))
    theme.set_custom(theme.read_themes(tmp_path))
    theme.set_theme(qapp, "custom:stripe")
    try:
        backdrop = Backdrop()
        backdrop.resize(1000, 700)
        backdrop.set_life(True)
        picture = backdrop.grab().toImage()
        inside, past = picture.pixelColor(100, 350), picture.pixelColor(200, 350)
        assert inside.red() > 4 * inside.blue()  # in the stripe (shaded, as the text's band)
        assert past.blue() > 4 * past.red()  # past it: not stretched
    finally:
        theme.set_custom({})
        theme.set_theme(qapp, "system")


async def test_a_themes_picture_fills_the_lifes_view_and_not_a_chat(make, qapp, tmp_path,
                                                                    system_theme):
    solid_image(tmp_path / "den.png", "#ff0000", (400, 300))
    (tmp_path / "den.json").write_text(json.dumps({
        "base": "dark", "life_background": "den.png", "life_background_dim": 0.5}))
    theme.set_custom(theme.read_themes(tmp_path))
    theme.set_theme(qapp, "custom:den")
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.resize(1800, 700)  # the corner is clear of the text's band
    window.show()

    def corner() -> QColor:  # beside the column, low in the view: no glow there
        qapp.processEvents()
        area = window.main_area
        return area.grab().toImage().pixelColor(12, area.height() * 3 // 4)

    bg = QColor(theme.current().bg)
    assert corner() == bg
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    shown = await eventually(lambda: (c := corner()) != bg and c)
    # Half the picture's red, half the theme's background over it.
    assert abs(shown.red() - (255 + bg.red()) // 2) <= 3
    assert abs(shown.green() - bg.green() // 2) <= 3
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert await eventually(lambda: corner() == bg)
    window.close()
    theme.set_custom({})
    theme.set_theme(qapp, "system")


def test_the_text_and_the_header_get_more_shade_than_the_picture_around(qapp, tmp_path,
                                                                        system_theme):
    """Over a busy picture, text keeps its contrast: the theme's background lies thicker
    behind the conversation's column and along the top, where the header is, fading out
    so the sides show the picture as the dim leaves it."""
    from kaden.frontends.desktop.widgets import COLUMN_WIDTH, Backdrop

    solid_image(tmp_path / "white.png", "#ffffff", (400, 300))
    (tmp_path / "white.json").write_text(json.dumps({
        "base": "dark", "life_background": "white.png", "life_background_dim": 0.5}))
    theme.set_custom(theme.read_themes(tmp_path))
    theme.set_theme(qapp, "custom:white")
    try:
        backdrop = Backdrop()
        backdrop.resize(1600, 900)
        backdrop.set_life(True)
        picture = backdrop.grab().toImage()

        def light(x: int, y: int) -> int:
            return picture.pixelColor(x, y).lightness()

        side, middle, top = light(30, 600), light(800, 600), light(30, 5)
        assert middle < side - 30  # behind the text: darker
        assert top < side - 30  # behind the header: darker
        assert light(800 - COLUMN_WIDTH // 2 - 200, 600) > middle  # fades out to the sides
    finally:
        theme.set_custom({})
        theme.set_theme(qapp, "system")


def test_the_shade_fades_without_stripes(qapp, tmp_path, system_theme):
    """A fade over a dark picture spans few 8-bit steps, each a stripe some px wide: the
    backdrop is dithered, so down a column the pixels average out between steps and across
    the fade those averages never stand still for a stripe's width."""
    from kaden.frontends.desktop.widgets import COLUMN_WIDTH, SHADE_FEATHER, Backdrop

    solid_image(tmp_path / "dusk.png", "#3a3a44", (400, 300))
    (tmp_path / "dusk.json").write_text(json.dumps({
        "base": "dark", "life_background": "dusk.png", "life_background_dim": 0.3}))
    theme.set_custom(theme.read_themes(tmp_path))
    theme.set_theme(qapp, "custom:dusk")
    try:
        backdrop = Backdrop()
        backdrop.resize(1600, 900)
        backdrop.set_life(True)
        backdrop.grab()
        backdrop._rescale()  # the picture as it settles once a resize stops
        picture = backdrop.grab().toImage()
        start = 800 - COLUMN_WIDTH // 2 - 40 - SHADE_FEATHER
        means = [sum(picture.pixelColor(x, y).red() for y in range(300, 600)) / 300
                 for x in range(start, start + SHADE_FEATHER)]
        run = longest = 1
        for a, b in itertools.pairwise(means):
            run = run + 1 if abs(a - b) < 0.02 else 1
            longest = max(longest, run)
        assert means[0] > means[-1] + 4  # it does fade, over several 8-bit steps
        assert longest < 6
    finally:
        theme.set_custom({})
        theme.set_theme(qapp, "system")


async def test_a_work_chats_steps_are_not_on_a_timeline(make, qapp):
    from kaden.frontends.desktop.messages import RailMark

    h: Harness = await make()
    h.core.add(Step(calls=[call("read", {})]), Step(text="ok"))
    h.tools.instant("read")
    await h.start()
    window, controller, _ = await open_window(h)
    controller.send("go")
    await eventually(lambda: not controller.model.busy and widgets(window, ToolCard))
    assert not [m for m in window.conversation.findChildren(RailMark) if m.isVisibleTo(window)]


async def test_an_opened_groups_steps_have_no_time_of_their_own(make, qapp):
    """On Ambient's timeline the group's row has the time and the mark, its steps none of
    their own under it."""
    from kaden.frontends.desktop.messages import RailMark

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    them.tools.instant("look")
    them.core.add(Step(calls=[call("look", {}), call("look", {})]), Step(text=""))
    await them.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=FakeLife(them.runtime))
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    await them.runtime.activate()
    # The group its committed steps are in, not the one drawn while they streamed.
    await eventually(lambda: them.runtime.snapshot().state == AgentState.IDLE
                     and window.controller.caught_up(them.runtime.snapshot().seq)
                     and not window.conversation._arrange_pending
                     and len(groups(window)) == 1 and len(groups(window)[0].members()) == 2)
    (group,) = groups(window)
    group.toggle.click()
    assert group.when.isVisibleTo(window) and group.mark.isVisibleTo(window)
    assert not [m for m in group.body.findChildren(RailMark) if m.isVisibleTo(window)]
    window.close()


async def test_its_made_pane_shows_what_it_made(make, qapp, tmp_path, monkeypatch):
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.home = tmp_path / "home"
    life.home.mkdir()
    (life.home / "book.md").write_text("# Strange true things\n")
    opened: list[str] = []
    monkeypatch.setattr(window_module.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toLocalFile()) or True)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    await eventually(lambda: controller.caught_up(h.runtime.snapshot().seq))
    assert not window.made_button.isVisibleTo(window)  # the chats have none
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    assert window.made_button.isVisibleTo(window) and not window.made.isVisibleTo(window)
    window.made_button.click()
    panel = window.made
    await eventually(lambda: panel.isVisibleTo(window) and panel.made_titles()
                     == ["Strange true things"])
    assert window.made_button.text() == "Made"
    window.resize(1400, 800)
    window.show()
    qapp.processEvents()
    assert panel.width() >= 200  # room of its own beside the view
    panel.open_made(0)
    assert opened == [str(life.home / "book.md")]
    # It writes while the panel is open: seen once its turn ends.
    (life.home / "poem.md").write_text("# A second poem\n")
    await them.turn("write a poem")
    await eventually(lambda: panel.made_titles()[:1] == ["A second poem"])
    window.made_button.click()
    assert not panel.isVisibleTo(window)
    window.continuous_switch.click()
    await eventually(lambda: not window.showing_life)
    assert not panel.isVisibleTo(window)
    window.close()


async def test_its_waking_line_waits_then_breathes_in_the_middle_of_the_view(make, qapp,
                                                                            monkeypatch):
    """A quick start shows no line at all: it comes after a moment, fading in, then
    slowly fades out and in again, at the centre of the whole view rather than of the
    room between the header and the message box's row."""
    from kaden.frontends.desktop.widgets import Waking

    monkeypatch.setattr(Waking, "DELAY_MS", 100)
    monkeypatch.setattr(Waking, "BREATH_MS", 300)
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    awake = asyncio.Event()

    async def slow_start() -> None:
        life.started += 1
        await awake.wait()

    life.start = slow_start  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.resize(1200, 800)
    window.continuous_switch.setChecked(True)
    window.show()
    waking = window.waking
    assert waking.opacity == 0  # not yet

    def opacity() -> float:  # its timers are Qt's
        qapp.processEvents()
        return waking.opacity

    await eventually(lambda: opacity() > 0.9)
    await eventually(lambda: opacity() < 0.6)  # and out again
    await eventually(lambda: opacity() > 0.9)
    area = window.main_area
    assert waking.line.isVisible() and waking.line.geometry() == area.rect()
    assert waking.line.alignment() & Qt.AlignmentFlag.AlignCenter
    awake.set()
    await eventually(lambda: window.showing_life)
    assert not waking.line.isVisible() and opacity() == 0  # gone from over its view
    window.close()


def test_its_waking_line_rests_at_both_ends_of_a_breath(qapp):
    """A breath slows into its dimmest point as into its brightest, rather than turning
    there at speed."""
    from PySide6.QtWidgets import QWidget

    from kaden.frontends.desktop.widgets import Waking

    waking = Waking("Waking up…", QWidget())

    def at(ms: int) -> float:
        waking._fade.setCurrentTime(Waking.FADE_IN_MS + ms)
        return waking._shown.opacity()

    dim, bright = Waking.BREATH_MS // 2, Waking.BREATH_MS
    assert abs(at(dim) - Waking.LOW) < 0.01 and abs(at(bright - 1) - 1) < 0.01
    assert abs(at(dim + 60) - at(dim)) < 0.02
    assert abs(at(dim - 60) - at(dim)) < 0.02


async def test_made_while_it_wakes_waits_for_it(make, qapp, tmp_path):
    """Opened before its process is up, the panel shows once it is, read then."""
    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    life.home = tmp_path / "home"
    life.home.mkdir()
    (life.home / "book.md").write_text("# Strange true things\n")
    awake = asyncio.Event()

    async def slow_start() -> None:
        life.started += 1
        await awake.wait()

    life.start = slow_start  # type: ignore[method-assign]
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, life=life)
    asyncio.create_task(controller.run())
    window.continuous_switch.setChecked(True)  # its view, at once, while it wakes
    assert not window.waking.isHidden()
    window.made_button.click()  # no error, and nothing yet
    assert not window.made.isVisibleTo(window)
    awake.set()
    await eventually(lambda: window.showing_life)
    await eventually(lambda: window.made.isVisibleTo(window)
                     and window.made.made_titles() == ["Strange true things"])
    window.close()


async def test_the_tools_pane_lists_its_watches(make, qapp):
    """(.agents/notes/watches.md#watches-the-user-sees)"""
    from kaden.api import ToolOutput, ToolSpec

    news: asyncio.Queue[str] = asyncio.Queue()

    async def wait_for_news(c: Any, ctx: Any) -> ToolOutput:
        return ToolOutput(await news.get())

    tools = FakeTools()
    tools.add(ToolSpec("news", "Waits for news", {"type": "object", "properties": {}}, True,
                       watch=True), wait_for_news)
    h: Harness = await make(tools=tools)
    h.core.add(Step(calls=[call("news", {"description": "bird news"})]), Step(text="ok"),
               Step(text="Lyrebirds!"))
    await h.start()
    window, _, _ = await open_window(h)
    assert not window.tools_button.isVisibleTo(window)
    await h.turn("tell me when there is bird news")
    await eventually(lambda: window.tools_button.isVisibleTo(window))
    window.tools_button.click()
    pane = window.panels_pane
    await eventually(lambda: pane.sections() == {"Watches": ["bird news"]})
    [row] = pane.watch_rows()
    assert row.detail == "Not fired yet"
    await news.put("Lyrebirds copy chainsaws")
    await eventually(lambda: pane.watch_rows()
                     and pane.watch_rows()[0].detail.startswith("Fired once, last at "))
    # Read-only: the agent's to change, as its other tools are.
    assert not pane.findChildren(QToolButton, "watchStop")
    window.close()


def test_a_watchs_line_says_how_often_and_when_it_fired():
    import datetime

    from kaden.api import WatchInfo
    from kaden.frontends.desktop.panels import watch_detail

    evening = datetime.datetime(2026, 11, 28, 19, 0).timestamp()
    next_morning = datetime.datetime(2026, 11, 29, 9, 30).timestamp()
    clock = WatchInfo("w3", "Monitor", "daily clock", False, 2, evening)
    assert watch_detail(clock, now=evening + 60) == "Fired 2 times, last at 19:00"
    assert watch_detail(clock, now=next_morning) == "Fired 2 times, last on Nov 28 at 19:00"
    inbox = WatchInfo("w1", "BiliWatchMessages", None, True, 0, None)
    assert watch_detail(inbox) == "Not fired yet · kept by its tools"


async def test_a_chats_modules_show_their_panels_in_a_pane_of_their_own(make, qapp):
    """What a Tools module keeps, beside the chat: a Tools button while there is one, a
    pane with a section per panel that opens and closes on its title."""
    from kaden.api import Panel, PanelRow

    tools = FakeTools()
    tools.panel_feed = asyncio.Queue()
    h: Harness = await make(tools=tools)
    await h.start()
    window, _, _ = await open_window(h)
    assert not window.tools_button.isVisibleTo(window)  # none yet
    tools.panel_feed.put_nowait([Panel("follows", "Bilibili", (PanelRow("Nature Notes"),),
                                       note="Following 1", icon="message")])
    await eventually(lambda: window.tools_button.isVisibleTo(window))
    window.tools_button.click()
    pane = window.panels_pane
    assert pane.isVisibleTo(window)
    await eventually(lambda: pane.sections() == {"Bilibili": ["Nature Notes"]})
    [section] = pane.findChildren(PanelSection)
    assert section.rows_shown()
    section.toggle.click()  # folded, and kept so when the panel changes
    assert not section.rows_shown()
    tools.panel_feed.put_nowait([Panel("follows", "Bilibili",
                                       (PanelRow("Nature Notes"), PanelRow("3Blue1Brown")),
                                       note="Following 2")])
    await eventually(lambda: pane.sections() == {"Bilibili": ["Nature Notes", "3Blue1Brown"]})
    [section] = pane.findChildren(PanelSection)
    assert not section.rows_shown()
    tools.panel_feed.put_nowait([Panel("a", "Same"), Panel("b", "Same")])  # two of a title
    await eventually(lambda: len(pane.findChildren(PanelSection)) == 2)
    tools.panel_feed.put_nowait([Panel("follows", "Bilibili", (PanelRow("Nature Notes"),))])
    await eventually(lambda: "Bilibili" in pane.sections())  # back: still as it was left
    [section] = pane.findChildren(PanelSection)
    assert not section.rows_shown()
    section.header.mouseReleaseEvent(None)  # anywhere on its header unfolds it
    assert section.rows_shown()
    tools.panel_feed.put_nowait([])
    await eventually(lambda: not window.tools_button.isVisibleTo(window))
    assert not pane.isVisibleTo(window)
    window.close()


async def test_a_lifes_modules_show_in_the_tools_pane_and_not_in_made(make, qapp, tmp_path):
    from kaden.api import Panel, PanelRow

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    them.tools.panel_feed = asyncio.Queue()
    await them.start()
    life = FakeLife(them.runtime)
    life.home = tmp_path / "home"
    window = MainWindow(h.runtime, Controller(h.runtime, ConversationModel()), life=life)
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    them.tools.panel_feed.put_nowait([Panel("follows", "Bilibili", (PanelRow("Nature Notes"),))])
    await eventually(lambda: window.tools_button.isVisibleTo(window))
    assert window.tools_button.text() == "Tools"
    window.made_button.click()
    window.tools_button.click()  # one pane at a time
    assert window.panels_pane.isVisibleTo(window) and not window.made.isVisibleTo(window)
    assert not window.made_button.isChecked()
    await eventually(lambda: window.panels_pane.sections() == {"Bilibili": ["Nature Notes"]})
    window.continuous_switch.click()  # its panes go with its view
    await eventually(lambda: not window.showing_life)
    assert not window.tools_button.isChecked()
    window.close()


async def test_its_memory_is_a_page_of_its_settings(make, qapp, tmp_path):
    """What it keeps in mind, as the chats' memory is: in its settings, its own notes."""
    h: Harness = await make()
    await h.start()
    await h.runtime.save_note("Your chats' note", "", "Theirs")
    them: Harness = await make()
    await them.start()
    await them.runtime.save_note("Favourite bird", "The one it likes best", "The kingfisher")
    life = FakeLife(them.runtime)
    life.home = tmp_path / "home"
    window = MainWindow(h.runtime, Controller(h.runtime, ConversationModel()), life=life)
    window.continuous_switch.click()
    await eventually(lambda: window.showing_life)
    window.open_memory()  # "Memory updated" in its view, say: its settings, at Memory
    dialog = await eventually(lambda: is_life_settings(window._dialog)
                              and window._dialog.isVisible() and window._dialog)
    assert dialog.stack.currentWidget() is dialog.life.memory
    titles = lambda: [dialog.life.memory.entries.item(i).data(Qt.ItemDataRole.UserRole).title
                      for i in range(dialog.life.memory.entries.count())]
    await eventually(lambda: "Favourite bird" in titles())
    assert "Your chats' note" not in titles()
    window.controller.save_note("Favourite colour", "", "Gold")  # as the page saves one
    await eventually(lambda: "Favourite colour" in titles())
    dialog.close()
    window.close()


async def test_the_board_shows_what_the_life_is_writing(make, qapp, tmp_path):
    """A Board call as it is written reaches the board as such, so it follows along."""
    from PySide6.QtWidgets import QLabel

    writes: list[tuple[str, bool]] = []

    class FakeView(QLabel):
        def setHtml(self, html: str, base: object = None) -> None:
            pass

    h: Harness = await make()
    await h.start()
    them: Harness = await make()
    await them.start()
    life = FakeLife(them.runtime)
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json", life=life)
    asyncio.create_task(controller.run())
    window.board_view = FakeView
    life.shown = [("board", {"text": "# Eu", "streaming": True})]
    window._life_shown()
    assert window.board is not None
    window.board.write = lambda text, *, streaming=False: writes.append((text, streaming))
    life.shown = [("board", {"text": "# Euler", "streaming": True}),
                  ("board", {"text": "# Euler"})]
    window._life_shown()
    assert writes == [("# Euler", True), ("# Euler", False)]
    window.close()


async def test_typing_a_message_stops_the_reading_of_the_last_reply(make, qapp, tmp_path):
    """She does not go on reading what came before what the user now says, typed in the
    message box or beside the mascot: as Esc stops it."""
    h: Harness = await make()
    await h.start()
    window, _controller, _ = await open_window(h)
    interrupted: list[bool] = []
    window.voice.interrupt = lambda: bool(interrupted.append(True)) or True
    sent: list[str] = []

    async def send(text: str, files=(), *, spoken: bool = False, **kw) -> None:
        sent.append(text)
    h.runtime.send = send  # type: ignore[method-assign]
    window.input.setPlainText("wait, something else")
    window._send()
    assert interrupted == [True]
    window._mascot_said("and this")
    assert interrupted == [True, True]
    window.close()


async def test_raising_the_lifes_daily_amount_is_confirmed_first(make, qapp, monkeypatch):
    """A budget limit, as the spending limit in Settings: by the one rule (api.loosened);
    lowering it is not asked about."""
    from kaden.frontends.desktop import settings as settings_module

    asked: list[str] = []
    monkeypatch.setattr(settings_module, "confirm",
                        lambda parent, title, apply, **kw: asked.append(kw["details"]))
    h: Harness = await make()
    await h.start()
    window, controller, _ = await open_window(h)
    saved: list[Any] = []

    async def save(change, restart):
        saved.append(change.daily)
    dialog = await life_dialog(window, h.runtime, controller, saved=save)
    assert dialog.life is not None
    dialog.life.daily.setText("3")
    dialog._save()
    assert asked == ["This change raises the daily amount from $1 to $3."] and saved == []
    dialog.life.daily.setText("0.5")
    dialog._save()
    await eventually(lambda: saved == [0.5])
    assert len(asked) == 1
    window.close()


async def test_a_message_that_was_not_taken_comes_back_to_the_box(make, qapp, monkeypatch,
                                                                  tmp_path):
    """Refused (the spending limit is reached, say), it is not lost: its words and files
    are in the box again, ahead of anything typed meanwhile."""
    h: Harness = await make()
    await h.start()
    window, _, _ = await open_window(h)

    async def refuse(*args: Any, **kwargs: Any) -> None:
        raise RuntimeStateError("budget exhausted", Refusal.BUDGET)
    monkeypatch.setattr(h.runtime, "send", refuse)
    note = tmp_path / "note.txt"
    note.write_text("x")
    window.attachments.add([str(note)])
    window.input.setPlainText("a long thought")
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    await eventually(lambda: window.input.toPlainText() == "a long thought")
    assert window.attachments.paths() == [str(note)]
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    window.input.setPlainText("and more")  # typed before the answer came
    await eventually(lambda: window.input.toPlainText() == "a long thought\nand more")
    window.close()


async def test_the_look_is_chosen_on_an_appearance_page(
        make, qapp, system_theme, unzoomed, tmp_path, monkeypatch):
    """Settings, the chats' and the life's alike, has the theme (with the custom ones and
    what of their files was skipped), the zoom and the themes' folder, applied at once."""
    from kaden.frontends.desktop import settings as settings_module

    folder = tmp_path / "themes"
    folder.mkdir()
    (folder / "fox.json").write_text(json.dumps(FOX))
    await window_module.load_themes(folder)
    h: Harness = await make()
    await h.start()
    controller = Controller(h.runtime, ConversationModel())
    window = MainWindow(h.runtime, controller, tmp_path / "desktop.json")
    asyncio.create_task(controller.run())
    opened: list[Any] = []
    monkeypatch.setattr(settings_module.QDesktopServices, "openUrl", opened.append)
    for dialog in (SettingsDialog(window, h.runtime, controller, await h.runtime.settings(),
                                  [], 0.0, appearance=window.appearance()),
                   await life_dialog(window, h.runtime, controller,
                                     appearance=window.appearance())):
        theme.set_theme(qapp, "system")
        rows = dialog.appearance_rows
        assert "Appearance" in dialog.page_names()
        names = [rows.theme.itemText(i) for i in range(rows.theme.count())]
        assert names == ["System", "Light", "Dark", "Fox Den"]
        assert rows.theme.currentData() == "system" and rows.problems.isHidden()
        rows.theme.setCurrentIndex(rows.theme.findData("custom:fox"))
        assert theme.choice() == "custom:fox" and window.theme_actions["custom:fox"].isChecked()
        assert "sparkles" in rows.problems.text() and not rows.problems.isHidden()
        assert rows.zoom.currentData() == 1.0
        rows.zoom.setCurrentIndex(rows.zoom.findData(1.25))
        assert theme.zoom() == 1.25
        theme.set_zoom(qapp, 1.0)
        rows.open_folder.click()
        assert opened.pop().toLocalFile() == str(folder)
        dialog.reject()
    # An open page follows the theme files: one added shows, one gone is System.
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                            0.0, appearance=window.appearance())
    window._dialog = dialog
    rows = dialog.appearance_rows
    rows.theme.setCurrentIndex(rows.theme.findData("custom:fox"))
    (folder / "moss.json").write_text('{"name": "Moss", "base": "light"}')
    (folder / "fox.json").unlink()
    window._reload_themes()
    await eventually(lambda: rows.theme.findData("custom:moss") >= 0)
    assert rows.theme.findData("custom:fox") < 0 and rows.theme.currentData() == "system"
    assert rows.problems.isHidden()
    dialog.reject()
    # A zoom between the levels (desktop.json written by hand) shows as itself.
    theme.set_zoom(qapp, 1.3)
    dialog = SettingsDialog(window, h.runtime, controller, await h.runtime.settings(), [],
                            0.0, appearance=window.appearance())
    assert dialog.appearance_rows.zoom.currentText() == "130%"
    dialog.reject()
    theme.set_zoom(qapp, 1.0)
    # Without a data folder, there is no folder to open.
    bare = MainWindow(h.runtime, controller)
    dialog = SettingsDialog(bare, h.runtime, controller, await h.runtime.settings(), [], 0.0,
                            appearance=bare.appearance())
    assert not dialog.appearance_rows.open_folder.isEnabled()
    dialog.reject()
    theme.set_custom({})
    window.close()
    bare.close()
