"""Add-ons: optional parts of Kaden, each an extra of its dependencies, installed and
removed by running uv again (.agents/notes/implemented/2026-11-30-add-ons.md)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from kaden import addons
from kaden.addons import AddOn, UvTool

RECEIPT = """[tool]
requirements = [{ name = "kaden", extras = ["voice-gpu"], editable = "/src/Kaden" }]
python = "3.14"
entrypoints = [{ name = "kaden", install-path = "/bin/kaden", from = "kaden" }]
"""


def test_a_uv_tool_install_is_found_from_its_receipt(tmp_path: Path):
    (tmp_path / "uv-receipt.toml").write_text(RECEIPT)
    tool = addons.found(tmp_path)
    assert tool == UvTool(extras=frozenset({"voice-gpu"}), editable="/src/Kaden",
                          python="3.14")
    assert addons.found(tmp_path / "elsewhere") is None  # pip, a bundle: not installed by uv


@pytest.mark.parametrize("receipt", [
    # Not from a checkout: only a checkout's path is given to uv again.
    RECEIPT.replace('editable = "/src/Kaden"', 'directory = "/src/Kaden"'),
    RECEIPT.replace('editable = "/src/Kaden"', 'git = "https://example.com/kaden"'),
    # More than Kaden, or options: installing again without them would drop them.
    RECEIPT.replace('editable = "/src/Kaden" }]',
                    'editable = "/src/Kaden" }, { name = "rich" }]'),
    RECEIPT + '\n[tool.options]\nindex-url = "https://example.com/simple"\n',
    RECEIPT.replace("[tool]\n", '[tool]\nconstraints = [{ name = "numpy" }]\n'),
])
def test_a_receipt_kaden_could_not_install_again_as_it_was_is_left_alone(tmp_path, receipt):
    (tmp_path / "uv-receipt.toml").write_text(receipt)
    assert addons.found(tmp_path) is None


def test_installing_and_removing_runs_uv_with_the_extras_changed(tmp_path: Path):
    """uv makes the environment match: what an extra removed brought goes with it. The
    receipt's own source and Python are kept."""
    tool = UvTool(extras=frozenset({"voice-gpu"}), editable="/src/Kaden", python="3.14")
    board = AddOn("Board", "", "board", "about 110 MB", "nothing")
    uv = addons.uv()
    assert addons.command(tool, add=board) == [
        uv, "tool", "install", "--python", "3.14", "--editable",
        "/src/Kaden[board,desktop,voice-gpu]"]  # the app's own extra, always
    voice = AddOn("Chatterbox", "", "voice-gpu", "about 3 GB", "nothing")
    assert addons.command(tool, remove=voice) == [
        uv, "tool", "install", "--python", "3.14", "--editable", "/src/Kaden[desktop]"]


def test_uv_is_found_where_the_app_menu_does_not_look(tmp_path, monkeypatch):
    """Started from the app menu, PATH may lack ~/.local/bin, where uv installs itself."""
    monkeypatch.setenv("PATH", "/nowhere")
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    uv = tmp_path / ".local" / "bin" / "uv"
    uv.write_text("#!/bin/sh\n")
    uv.chmod(0o755)
    assert addons.uv() == str(uv)


def test_an_add_on_needs_its_python():
    """Chatterbox installs only on Python 3.14: on 3.13 uv would add nothing."""
    voice = addons.ADDONS[0]
    assert voice.python == (3, 14)
    assert addons.unfit(voice, (3, 13)) and not addons.unfit(voice, (3, 14))


def test_an_add_on_is_installed_when_its_module_is_there():
    assert addons.installed(AddOn("X", "", "x", "", "json"))
    assert not addons.installed(AddOn("X", "", "x", "", "no_such_module_kaden"))


def test_the_add_ons_are_named_as_shown_and_are_extras_of_kaden():
    import tomllib

    extras = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())[
        "project"]["optional-dependencies"]
    assert [a.name for a in addons.ADDONS] == ["Chatterbox", "Board"]
    assert all(a.extra in extras for a in addons.ADDONS)


async def test_running_it_reports_its_lines_and_its_end(tmp_path: Path):
    lines: list[str] = []
    script = "print('Resolved 3 packages'); print('Installed 1 package')"
    code = await addons.run([sys.executable, "-c", script], lines.append)
    assert code == 0 and lines == ["Resolved 3 packages", "Installed 1 package"]
    assert await addons.run([sys.executable, "-c", "raise SystemExit(2)"], lines.append) == 2


async def test_running_it_can_be_stopped():
    task = asyncio.ensure_future(addons.run(
        [sys.executable, "-c", "import time; time.sleep(30)"], lambda line: None))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)


def test_the_board_is_qts_web_engine():
    """What it downloads is the web engine; the board's code and KaTeX are Kaden's own."""
    [board] = [a for a in addons.ADDONS if a.name == "Board"]
    assert board.extra == "board" and board.probe == "PySide6.QtWebEngineWidgets"
    assert not addons.unfit(board, (3, 12))
