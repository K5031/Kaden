"""Keeping Kaden's windows on top on KDE Wayland (the mascot, Air's box), and the mascot
where it was left: a KWin script loaded over D-Bus
(.agents/notes/implemented/2026-11-21-a-desktop-mascot.md)."""

from __future__ import annotations

from kaden.frontends import kwin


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
    assert not await kwin.keep_above("wayland")  # nothing asked of a desktop without it


def test_the_script_follows_the_titles_kadens_windows_set():
    from kaden.frontends.air.box import TITLE as BOX
    from kaden.frontends.mascot import ON_TOP, TITLE

    script = kwin.SCRIPT.read_text()
    assert repr(TITLE)[1:-1] in script and ON_TOP in script and repr(BOX)[1:-1] in script


# A KWin workspace in JavaScript, for the script to run in under node.
WORKSPACE = """
function signal() { const s = []; return {connect: f => s.push(f), fire: () => s.forEach(f => f())}; }
function makeWindow(caption) {
    return {caption, keepAbove: false, frameGeometry: {x: 0, y: 0, width: 10, height: 10},
            captionChanged: signal(), interactiveMoveResizeFinished: signal()};
}
const windows = [];
const added = signal();
const workspace = {windowList: () => windows, windowAdded: {connect: f => added.f = f}};
function open(caption) { const w = makeWindow(caption); windows.push(w); if (added.f) added.f(w); return w; }
function retitle(w, caption) { w.caption = caption; w.captionChanged.fire(); }
"""


def run_script(steps: str) -> list:
    import json
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("no JavaScript engine here")
    program = (WORKSPACE + kwin.SCRIPT.read_text() + steps)
    out = subprocess.run([node, "-e", program], check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


def test_the_box_is_kept_above_while_its_title_says_so():
    kept = run_script("""
const box = open("Kaden");
const seen = [box.keepAbove];
retitle(box, "Kaden (on top)"); seen.push(box.keepAbove);
retitle(box, "Kaden"); seen.push(box.keepAbove);
console.log(JSON.stringify(seen));
""")
    assert kept == [False, True, False]


def test_the_desktop_apps_window_of_the_same_title_is_left_alone():
    kept = run_script("""
const app = open("Kaden");
app.keepAbove = true;  // the user's own choice, in KWin's menu
retitle(app, "Kaden");
console.log(JSON.stringify([app.keepAbove]));
""")
    assert kept == [True]


def test_the_mascot_is_kept_above_and_put_back_where_it_was_left():
    kept = run_script("""
const m = open("Kaden mascot (on top)");
m.frameGeometry = {x: 50, y: 60, width: 10, height: 10};
m.interactiveMoveResizeFinished.fire();
const again = open("Kaden mascot");
console.log(JSON.stringify([m.keepAbove, again.keepAbove, again.frameGeometry.x, again.frameGeometry.y]));
""")
    assert kept == [True, False, 50, 60]


def test_a_changed_script_is_loaded_under_another_name():
    """KWin keeps a loaded script for the session: a new version must not be taken for
    the old one."""
    assert kwin.PLUGIN.startswith("kaden-windows-") and len(kwin.PLUGIN) > len("kaden-windows-")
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
