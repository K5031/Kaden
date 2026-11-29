"""Continuous's world: what it made and what it keeps in mind."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from kaden.frontends.desktop.world import MADE_MAX, read_made


@pytest.fixture
def qapp_world():
    """Images are read with Qt, which wants an application."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _touch(path: Path, text: str, age_s: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    when = time.time() - age_s
    os.utime(path, (when, when))


def test_what_it_made_newest_first_by_title(tmp_path):
    _touch(tmp_path / "strange-true-things.md", "# Strange true things\n\nOtters…", 60)
    _touch(tmp_path / "journal.md", "Saturday.\n## Morning", 3600)
    _touch(tmp_path / "games" / "lighthouse.html", "<html>", 86400)
    _touch(tmp_path / ".secret", "x", 10)
    _touch(tmp_path / ".cache" / "x.md", "# hidden", 10)
    made = read_made(tmp_path)
    assert [(m.title, m.path.name) for m in made] == [
        ("Strange true things", "strange-true-things.md"),
        ("Morning", "journal.md"),  # its first heading, wherever it is
        ("games/lighthouse.html", "lighthouse.html")]  # no heading: its path in the folder
    assert made[0].changed > made[1].changed


def test_only_the_newest_show(tmp_path, monkeypatch):
    from kaden.frontends.desktop import world

    monkeypatch.setattr(world, "MADE_MAX", 2)
    for n in range(4):
        _touch(tmp_path / f"f{n}.txt", "x", 100 - n)
    assert [m.path.name for m in read_made(tmp_path)] == ["f3.txt", "f2.txt"]
    assert MADE_MAX == 30


def test_no_folder_yet(tmp_path):
    assert read_made(tmp_path / "home") == []


def test_only_ordinary_files(tmp_path):
    """A pipe would hang the read; a heading must stand on its own line."""
    os.mkfifo(tmp_path / "notes.md")
    _touch(tmp_path / "a.md", "#\nNot a heading\n## Real one", 10)
    assert [(m.title, m.path.name) for m in read_made(tmp_path)] == [("Real one", "a.md")]


def test_a_picture_has_a_thumbnail_and_the_rest_an_icon_of_their_kind(tmp_path, qapp_world):
    from PySide6.QtGui import QColor, QImage

    from kaden.frontends.desktop.world import THUMB

    image = QImage(400, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("#ff8800"))
    image.save(str(tmp_path / "pfp.png"))
    _touch(tmp_path / "book.md", "# Strange true things", 10)
    _touch(tmp_path / "lighthouse.html", "<html>", 20)
    made = {m.path.name: m for m in read_made(tmp_path)}
    thumb = made["pfp.png"].thumb
    assert thumb is not None and (thumb.width(), thumb.height()) == (THUMB * 2, THUMB * 2)
    assert (made["book.md"].thumb, made["book.md"].kind) == (None, "write")
    assert made["lighthouse.html"].kind == "web"


def test_a_notes_name_reads_as_words():
    from kaden.frontends.desktop.world import note_name

    assert note_name("reach-out-to-k5.md") == "Reach out to k5"
    assert note_name("kaomoji_preference") == "Kaomoji preference"
    assert note_name("Favourite bird") == "Favourite bird"
    assert note_name("Well-known facts") == "Well-known facts"  # words already: as written
    assert note_name(".md") == ".md" and note_name("--") == "--"  # never an empty name


def test_a_broken_picture_gets_an_icon(tmp_path, qapp_world):
    _touch(tmp_path / "broken.png", "not a picture", 10)
    [made] = read_made(tmp_path)
    assert made.thumb is None


def test_a_row_opens_on_a_click_on_it_and_from_the_keyboard(qapp_world):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from kaden.frontends.desktop.world import WorldRow

    opened: list[str] = []
    row = WorldRow("write", "Strange true things", "1 hour ago",
                   on_open=lambda: opened.append("open"))
    row.resize(260, 50)
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert opened == ["open"]
    QTest.keyClick(row, Qt.Key.Key_Return)
    assert opened == ["open", "open"]
    QTest.mouseRelease(row, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))  # pressed elsewhere
    assert len(opened) == 2
    still = WorldRow("memory", "Favourite bird", "The kingfisher")
    assert still.focusPolicy() == Qt.FocusPolicy.NoFocus  # nothing to open: not a stop
