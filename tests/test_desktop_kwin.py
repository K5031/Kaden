"""Keeping the desktop mascot on top, and where it was left, on KDE Wayland: a KWin script
loaded over D-Bus (.agents/notes/implemented/2026-11-21-a-desktop-mascot.md)."""

from __future__ import annotations

from kaden.frontends.desktop import kwin


class Calls:
    """KWin's Scripting, as far as the loader asks it."""

    def __init__(self, *, loaded: bool) -> None:
        self.loaded = loaded
        self.made: list[tuple[str, tuple]] = []

    async def __call__(self, method: str, signature: str, args: tuple) -> tuple:
        self.made.append((method, args))
        return (self.loaded,) if method == "isScriptLoaded" else (1,)


async def test_the_script_is_loaded_once_a_session():
    calls = Calls(loaded=False)
    assert await kwin.load(calls)
    assert [m for m, _ in calls.made] == ["isScriptLoaded", "loadScript", "start"]
    assert calls.made[1][1] == (str(kwin.SCRIPT), kwin.PLUGIN)
    assert kwin.SCRIPT.is_file()
    again = Calls(loaded=True)  # Kaden started again in the same session: it is there
    assert await kwin.load(again)
    assert [m for m, _ in again.made] == ["isScriptLoaded"]


async def test_only_on_kde_wayland(monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert kwin.on_kwin_wayland("wayland")
    assert not kwin.on_kwin_wayland("xcb")  # X11 goes by the window's own hint
    assert not kwin.on_kwin_wayland("offscreen")  # tests: never the user's own KWin
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert not kwin.on_kwin_wayland("wayland")
    assert not await kwin.keep_mascot("wayland")  # nothing asked of a desktop without it


def test_the_script_follows_the_mascots_title():
    """It keeps above the window whose title says so, and only Kaden's mascot."""
    from kaden.frontends.desktop.mascot import ON_TOP, TITLE

    script = kwin.SCRIPT.read_text()
    assert repr(TITLE)[1:-1] in script and ON_TOP in script
    assert "keepAbove" in script and "interactiveMoveResizeFinished" in script


def test_a_changed_script_is_loaded_under_another_name():
    """KWin keeps a loaded script for the session: a new version must not be taken for
    the old one."""
    assert kwin.PLUGIN.startswith("kaden-mascot-") and len(kwin.PLUGIN) > len("kaden-mascot-")
    assert kwin.plugin_name("a") != kwin.plugin_name("b")


def test_the_script_parses():
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("no JavaScript checker here")
    subprocess.run([node, "--check", str(kwin.SCRIPT)], check=True, capture_output=True)


async def test_kwin_not_answering_gives_up_in_time(monkeypatch):
    import asyncio

    async def silent(method: str, signature: str, args: tuple) -> tuple:
        await asyncio.sleep(60)
        return ()

    monkeypatch.setattr(kwin, "TIMEOUT_S", 0.05)
    assert not await kwin.load_in_time(silent)
