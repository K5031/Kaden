"""Continuous's world: what it made and what it keeps in mind."""

from __future__ import annotations

import os
import time
from pathlib import Path

from kaden.frontends.desktop.world import MADE_MAX, read_made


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
