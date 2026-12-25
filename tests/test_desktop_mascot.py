"""The desktop mascot: a pack of pictures, the state it shows, and its window
(.agents/notes/implemented/2026-11-21-a-desktop-mascot.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from kaden.api import AgentState
from kaden.frontends import mascot
from kaden.frontends.mascot import Mascot, import_pack, load_pack, mascot_state, packs


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def picture(path: Path, shade: int = 200, size: int = 64) -> None:
    """A square of `shade` with a transparent border: opaque in the middle only."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    for y in range(size // 4, size * 3 // 4):
        for x in range(size // 4, size * 3 // 4):
            image.setPixelColor(x, y, QColor(shade, shade, shade))
    image.save(str(path))


def pack(folder: Path, *names: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for n, name in enumerate(names):
        picture(folder / f"{name}.png", shade=10 + n * 10)
    return folder


def test_the_state_it_shows():
    def shown(state, *, life=False, wake_at=None, talking=False, asking=False):
        return mascot_state(state, life=life, wake_at=wake_at, talking=talking,
                            asking=asking)

    assert shown(AgentState.IDLE) == "idle"
    assert shown(AgentState.THINKING) == "thinking"
    assert shown(AgentState.FINISHING) == "thinking"
    assert shown(AgentState.RUNNING_TOOLS) == "working"
    assert shown(AgentState.AWAITING_PERMISSION) == "asking"
    assert shown(AgentState.IDLE, life=True, wake_at=1e10) == "resting"
    assert shown(AgentState.IDLE, life=False, wake_at=1e10) == "idle"  # a plan's step
    assert shown(AgentState.STOPPED) == "idle" and shown(None) == "idle"
    # A card waiting in the other conversation, and voice playing, come first.
    assert shown(AgentState.THINKING, asking=True) == "asking"
    assert shown(AgentState.AWAITING_PERMISSION, talking=True) == "talking"


def test_a_pack_is_a_folder_of_pictures_named_by_what_they_show(tmp_path, qapp):
    folder = pack(tmp_path / "fox", "idle", "idle-blink", "thinking", "talking",
                  "talking-open", "happy", "waving")
    loaded = load_pack(folder)
    assert loaded.name == "fox"
    assert loaded.expressions == ("happy", "waving")
    assert loaded.picture("thinking") is not loaded.picture("idle")
    assert loaded.picture("working") is loaded.picture("idle")  # missing: idle
    assert loaded.variant("idle") is not None and loaded.variant("thinking") is None
    assert loaded.variant("talking") is not None  # talking-open
    assert loaded.picture("happy") is not loaded.picture("idle")


def test_only_folders_with_an_idle_picture_are_packs(tmp_path):
    pack(tmp_path / "fox", "idle")
    pack(tmp_path / "half", "thinking")
    (tmp_path / "loose.png").write_bytes(b"")
    assert packs(tmp_path) == ["fox"]
    assert packs(tmp_path / "none") == []


def test_a_folder_is_imported_as_a_pack(tmp_path):
    source = pack(tmp_path / "My Fox", "idle", "happy")
    (source / "notes.txt").write_text("not a picture")
    folder = tmp_path / "mascots"
    assert import_pack(source, folder) == "My Fox"
    assert sorted(p.name for p in (folder / "My Fox").iterdir()) == ["happy.png", "idle.png"]
    with pytest.raises(ValueError, match="idle.png"):
        import_pack(pack(tmp_path / "bad", "happy"), folder)
    # Imported again: the folder's pictures replace the pack's, none left from before.
    (source / "happy.png").unlink()
    import_pack(source, folder)
    assert sorted(p.name for p in (folder / "My Fox").iterdir()) == ["idle.png"]
    with pytest.raises(ValueError, match="already"):
        import_pack(folder / "My Fox", folder)  # itself


def shown_shade(widget: Mascot) -> int:
    return QColor(widget.current.pixel(32, 32)).red()


def test_the_window_shows_the_state_then_an_expression_for_a_while(tmp_path, qapp):
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle", "thinking", "happy")))
    assert shown_shade(widget) == 10
    widget.set_state("thinking")
    assert shown_shade(widget) == 20
    widget.express("happy", seconds=0)
    assert shown_shade(widget) == 30
    widget._express_timer.timeout.emit()  # its time is up
    assert shown_shade(widget) == 20
    widget.express("not one of its own")  # nothing happens
    assert shown_shade(widget) == 20


def test_it_blinks_and_talks_with_the_pictures_it_has(tmp_path, qapp):
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle", "idle-blink", "talking",
                                   "talking-open")))
    widget._blink()
    assert shown_shade(widget) == 20  # idle-blink
    widget._blink_end()
    assert shown_shade(widget) == 10
    widget.set_state("talking")
    shades = set()
    for _ in range(4):
        widget._flap()
        shades.add(shown_shade(widget))
    assert shades == {30, 40}


def test_its_size_is_the_users_and_clicks_pass_its_empty_parts(tmp_path, qapp):
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.set_size(128)
    top = widget.height() - 128  # room above for its breath
    assert top >= round(128 * mascot.BREATH)
    widget.set_size(10)
    assert widget.height() - (widget.height() - mascot.MIN_SIZE) == mascot.MIN_SIZE
    widget.set_size(128)
    # Where clicks land is the window's, not the widget's: a widget mask would keep Qt
    # from repainting outside it, and the last pose's pixels stayed there.
    assert widget.mask().isEmpty()
    widget.show()
    region = widget.windowHandle().mask()
    assert region.contains(QPoint(64, top + 64)) and not region.contains(QPoint(2, top + 2))
    # Breathing in, the picture's top rises into the room above, still within the mask.
    assert region.contains(QPoint(64, top + 32 - 1))
    # Another picture shown: the clicks follow its shape.
    widget.pack.pictures["thinking"] = widget.pack.pictures["idle"].scaled(64, 32)
    widget.set_state("thinking")
    assert widget.windowHandle().mask() != region
    widget.close()


def test_a_click_opens_the_field_to_type_to_them_and_a_drag_does_not(tmp_path, qapp):
    """A click on the mascot opens the field to type in, as Talk to… does, without pulling
    Kaden's window forward; another click puts an empty field away, a draft stays. A drag
    (the system moves it) opens nothing; Open Kaden, in its menu, opens the window."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    opened: list[bool] = []
    widget.opened.connect(lambda: opened.append(True))
    widget._pressed(QPoint(10, 10))
    widget._moved(QPoint(60, 60))
    widget._released()
    assert not widget.reply.isVisibleTo(widget)
    widget._pressed(QPoint(10, 10))
    widget._released()
    assert widget.reply.isVisibleTo(widget)
    widget._pressed(QPoint(10, 10))
    widget._released()
    assert not widget.reply.isVisibleTo(widget)  # empty: put away
    widget._pressed(QPoint(10, 10))
    widget._released()
    widget.reply.setText("still typing")
    widget._pressed(QPoint(10, 10))
    widget._released()
    assert widget.reply.isVisibleTo(widget)  # a draft stays
    widget.reply.clear()
    widget.say("Look at this")  # their words: a click answers them, never puts them away
    widget._pressed(QPoint(10, 10))
    widget._released()
    assert widget.bubble.isVisibleTo(widget) and widget.reply.isVisibleTo(widget)
    assert opened == []
    [open_kaden] = [a for a in widget._menu.actions() if a.text() == "Open Kaden"]
    open_kaden.trigger()
    assert opened == [True]
    widget.close()


def test_a_double_click_is_one_click(tmp_path, qapp):
    """Out of a desktop icon's habit: the field opens and stays, not open and shut."""
    from PySide6.QtTest import QTest

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.show()
    at = QPoint(32, 32)  # a double-click as it comes: press, release, double, release
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseDClick(widget, Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=at)
    assert widget.reply.isVisibleTo(widget)
    widget.close()


async def test_the_chosen_mascot_and_its_size_are_kept_with_the_look(tmp_path):
    from kaden.frontends.desktop import window as window_module

    saved = tmp_path / "desktop.json"
    assert await window_module.load_mascot(saved) == (None, mascot.DEFAULT_SIZE)  # off
    await window_module.save_look(saved, mascot="fox", mascot_size=150)
    assert await window_module.load_mascot(saved) == ("fox", 150)
    assert await window_module.load_mascot_says(saved) is False  # off by default
    await window_module.save_look(saved, mascot="fox", mascot_says=True)
    assert await window_module.load_mascot_says(saved) is True
    assert await window_module.load_mascot_on_top(saved) is True  # on unless turned off
    await window_module.save_look(saved, mascot="fox", mascot_on_top=False)
    assert await window_module.load_mascot_on_top(saved) is False
    saved.write_text('{"mascot": 3, "mascot_size": "big"}')
    assert await window_module.load_mascot(saved) == (None, mascot.DEFAULT_SIZE)
    saved.write_text('{"mascot": "fox", "mascot_size": 5}')  # held to what Settings allows
    assert await window_module.load_mascot(saved) == ("fox", mascot.MIN_SIZE)



def test_what_it_says_shows_beside_it_until_clicked_or_new(tmp_path, qapp):
    """A bubble beside the picture, wide enough to read, inside its own window (Wayland
    places no window beside another); a click puts it away, new words bring it back."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.set_size(128)
    alone = widget.width()
    widget.say("Oh, the Hotel California solo! Are you learning it?")
    assert widget.bubble.isVisibleTo(widget) and "Hotel California" in widget.bubble.text()
    assert widget.width() >= widget.bubble.x() + widget.bubble.width()
    assert widget.bubble.width() > mascot.BUBBLE_WIDTH
    # Beside the picture itself, not its canvas's empty space, with a tail pointing at it.
    drawn = widget._at_size(widget.current)[1].boundingRect()
    assert widget.bubble.x() > drawn.right()
    assert widget.bubble.x() - drawn.right() <= mascot.BUBBLE_GAP + mascot.TAIL + 1
    assert widget._tail is not None
    tip = widget._tail.boundingRect().left()
    assert drawn.right() < tip <= drawn.right() + mascot.BUBBLE_GAP  # at her edge
    widget.show()
    clicks = widget.windowHandle().mask()
    assert clicks.contains(widget.bubble.geometry().center())  # clicks land on it
    tail = widget._tail.boundingRect()
    assert clicks.contains(QPoint(tail.right() - 2, tail.center().y()))  # and its tail
    assert not clicks.contains(tail.topLeft())  # not beside it: through
    widget._bubble_clicked()
    assert not widget.bubble.isVisibleTo(widget) and widget.width() == alone
    widget.say("Something new")
    assert widget.bubble.isVisibleTo(widget) and widget.bubble.text() == "Something new"
    widget.say("")  # nothing to say: none
    assert not widget.bubble.isVisibleTo(widget)
    widget.close()


def test_long_words_end_in_an_ellipsis(tmp_path, qapp):
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.say("word " * 2000)
    assert widget.bubble.text().endswith("…")
    assert len(widget.bubble.text()) <= mascot.BUBBLE_CHARS + 1


def test_a_tall_bubble_leaves_the_picture_where_it_is(tmp_path, qapp):
    """The window keeps its top on screen: the picture stays at the top, and words
    taller than it hang below beside it."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.set_size(64)
    widget.show()
    alone = widget.windowHandle().mask()
    widget.say("A line of words. " * 30)
    assert widget.height() > 64 + 64
    assert widget.windowHandle().mask().contains(alone.boundingRect().center())  # in place
    assert widget.bubble.y() == 0
    widget.close()


def test_pictures_and_markup_in_words_are_left_out(tmp_path, qapp):
    """Words are the agent's, from whatever it read: no image (a local file would load),
    no HTML."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.say('Look ![x](/etc/big.png) here <img src="/etc/big.png"> **now**')
    assert "big.png" not in widget.bubble.text() and "<img" not in widget.bubble.text()
    assert "**now**" in widget.bubble.text()


def test_a_right_click_on_the_bubble_is_its_menu(tmp_path, qapp):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.say("Hi")
    event = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                        Qt.MouseButton.RightButton, Qt.MouseButton.RightButton,
                        Qt.KeyboardModifier.NoModifier)
    widget.bubble.mousePressEvent(event)
    assert not event.isAccepted()  # on to the mascot, whose menu it is
    assert widget.bubble.isVisibleTo(widget)


def test_its_title_says_whether_it_keeps_on_top(tmp_path, qapp):
    """What KWin's script follows (a window cannot keep itself above on Wayland), and the
    stay-on-top hint the rest go by."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    assert widget.windowTitle() == mascot.TITLE + mascot.ON_TOP  # on by default
    assert widget.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    widget.show()
    widget.set_on_top(False)
    assert widget.windowTitle() == mascot.TITLE
    assert not widget.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert widget.isVisible()  # shown again after the flag changed
    widget.close()


def test_a_reply_is_typed_under_its_words_and_sent(tmp_path, qapp):
    """Under the bubble, a field to answer in: Enter sends it (`said`), and the words
    answered are put away, the field with them."""
    from PySide6.QtTest import QTest

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.set_size(128)
    sent: list[str] = []
    widget.said.connect(sent.append)
    widget.say("Are you learning it?")
    assert widget.reply.isVisibleTo(widget)
    assert widget.reply.y() > widget.bubble.geometry().bottom()  # under her words
    assert widget.reply.width() == widget.bubble.width()
    widget.show()
    assert widget.windowHandle().mask().contains(widget.reply.geometry().center())
    widget.reply.setText("  Yes, slowly  ")
    QTest.keyClick(widget.reply, Qt.Key.Key_Return)
    assert sent == ["Yes, slowly"]
    assert not widget.bubble.isVisibleTo(widget) and not widget.reply.isVisibleTo(widget)
    widget.reply.setText("")
    widget.close()


def test_talk_opens_the_field_alone_and_escape_closes_it(tmp_path, qapp):
    from PySide6.QtTest import QTest

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.set_whom("Ahri")
    assert any(a.text() == "Talk to Ahri" for a in widget._menu.actions())
    sent: list[str] = []
    widget.said.connect(sent.append)
    widget.talk()
    assert widget.reply.isVisibleTo(widget) and not widget.bubble.isVisibleTo(widget)
    QTest.keyClick(widget.reply, Qt.Key.Key_Return)  # nothing typed: nothing sent
    assert sent == [] and widget.reply.isVisibleTo(widget)
    widget.reply.setText("draft")
    QTest.keyClick(widget.reply, Qt.Key.Key_Escape)
    assert not widget.reply.isVisibleTo(widget) and sent == []
    widget.say("Hi")
    widget.reply.setText("half a thought")
    widget.say("")  # read in Kaden's window: put away, the field and its draft too
    assert not widget.reply.isVisibleTo(widget) and widget.reply.text() == ""
    widget.close()


def test_what_was_not_sent_comes_back_with_why(tmp_path, qapp):
    """Refused or failed after Enter: the words back in the field, the reason beside it,
    where the user is looking."""
    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.not_sent("Morning, Ahri", "Ahri is starting again; send it in a moment.")
    assert widget.reply.isVisibleTo(widget) and widget.reply.text() == "Morning, Ahri"
    assert "starting again" in widget.bubble.text()


def test_an_empty_field_opened_from_the_menu_closes_when_left(tmp_path, qapp):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QFocusEvent

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    assert any(a.text() == "Talk to Kaden" for a in widget._menu.actions())
    widget.talk()
    QApplication.sendEvent(widget.reply, QFocusEvent(QEvent.Type.FocusOut))
    assert not widget.reply.isVisibleTo(widget)
    widget.talk()
    widget.reply.setText("still typing")
    QApplication.sendEvent(widget.reply, QFocusEvent(QEvent.Type.FocusOut))
    assert widget.reply.isVisibleTo(widget)  # a draft stays


def test_a_change_of_theme_restyles_the_bubble_and_field_once(tmp_path, qapp):
    """Restyling sends the widget a change of palette of its own: that is no new theme
    (it looped until Python's recursion limit)."""
    from PySide6.QtCore import QEvent

    widget = Mascot()
    widget.set_pack(load_pack(pack(tmp_path / "fox", "idle")))
    widget.say("Hi")
    styled: list[str] = []
    for target in (widget.bubble, widget.reply):
        original = target.setStyleSheet

        def restyle(sheet: str, target=target, original=original) -> None:
            styled.append(sheet)
            original(sheet)
            # As on a desktop: a new style sheet is a change of palette to its widget.
            QApplication.sendEvent(target, QEvent(QEvent.Type.PaletteChange))
        target.setStyleSheet = restyle  # type: ignore[method-assign]
    QApplication.sendEvent(widget.bubble, QEvent(QEvent.Type.PaletteChange))
    QApplication.sendEvent(widget, QEvent(QEvent.Type.PaletteChange))
    assert styled == []  # the same colours: nothing to restyle, and no loop


def test_its_words_take_the_colours_of_the_app_palette(qapp):
    """Whichever frontend shows it: the bubble and the field follow the palette it sets."""
    from PySide6.QtGui import QPalette

    previous = QApplication.palette()
    roles = QPalette.ColorRole
    try:
        for bg, text, line in (("#102030", "#e0e0e0", "#405060"),
                               ("#fafafa", "#111111", "#cccccc")):
            palette = QPalette()
            for role, color in ((roles.Window, bg), (roles.WindowText, text),
                                (roles.Mid, line)):
                palette.setColor(role, QColor(color))
            QApplication.setPalette(palette)
            widget = Mascot()
            for part in (widget.bubble, widget.reply):
                style = part.styleSheet()
                assert f"background: {bg}" in style and f"color: {text}" in style
                assert f"border: 1px solid {line}" in style
            widget.close()
    finally:
        QApplication.setPalette(previous)
