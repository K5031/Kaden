"""Spectator's screen watch: it looks every few seconds and gives the screen once it changed
and settled, compared with the last one it gave
(.agents/notes/spectator.md#watching-the-users-screen)."""

from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path

from PIL import Image as Picture

from kaden.api import Image, ToolCall
from kaden.tools.shell_files import ShellFilesTools, factory, screen, spectator
from kaden.tools.shell_files.screen import ScreenError


def png(shade: int, size: tuple[int, int] = (320, 180), box: int = 0) -> bytes:
    """A grey screen; `box` paints that many pixels square white at the top left."""
    picture = Picture.new("L", size, shade)
    if box:
        picture.paste(255, (0, 0, box, box))
    out = io.BytesIO()
    picture.convert("RGB").save(out, "PNG")
    return out.getvalue()


class Screens:
    """A capture that shows each of `shots` in turn, the last again and again."""

    def __init__(self, *shots: bytes | ScreenError) -> None:
        self.shots = list(shots)
        self.taken = 0

    async def capture(self) -> bytes:
        shot = self.shots[min(self.taken, len(self.shots) - 1)]
        self.taken += 1
        if isinstance(shot, ScreenError):
            raise shot
        return shot


def watcher(capture: Screens) -> spectator.ScreenWatch:
    return spectator.ScreenWatch(capture, look_s=0.001)


async def gives(watch: spectator.ScreenWatch, within: float = 0.5):
    return await asyncio.wait_for(watch.look(), within)


async def gives_nothing(watch: spectator.ScreenWatch) -> bool:
    try:
        await asyncio.wait_for(watch.look(), 0.1)
    except TimeoutError:
        return True
    return False


async def test_the_first_settled_screen_is_given_shrunk():
    capture = Screens(png(40, (3200, 1800)))
    output = await gives(watcher(capture), within=10)  # a large picture, on a busy machine
    [picture] = output.attachments
    assert isinstance(picture, Image) and picture.media_type == "image/jpeg"
    width, height = Picture.open(io.BytesIO(base64.b64decode(picture.data))).size
    assert max(width, height) == spectator.LONG_EDGE
    assert output.confirm is not None
    assert capture.taken == 2  # looked twice: changed, then settled


async def test_an_unchanged_screen_is_not_given_again():
    watch = watcher(Screens(png(40)))
    output = await gives(watch)
    output.confirm()
    assert await gives_nothing(watch)


async def test_a_changed_screen_is_given_once_it_settles():
    watch = watcher(Screens(png(40)))
    (await gives(watch)).confirm()
    watch._capture = Screens(png(200), png(120), png(90), png(90))  # moving, then still
    await gives(watch)
    assert watch._capture.taken == 4


async def test_slow_change_adds_up():
    """Each look only a little from the one before, but far from the one given."""
    watch = watcher(Screens(png(40)))
    (await gives(watch)).confirm()
    watch._capture = Screens(*(png(40 + 6 * i) for i in range(1, 12)))
    output = await gives(watch)
    assert output.attachments


async def test_a_small_change_is_not_given():
    watch = watcher(Screens(png(40)))
    (await gives(watch)).confirm()
    watch._capture = Screens(png(40, box=10))  # a cursor's worth
    assert await gives_nothing(watch)


async def test_until_confirmed_what_it_gave_is_not_the_one_compared_with():
    """An outcome never delivered (a crash, a restart) is given again."""
    watch = watcher(Screens(png(40)))
    await gives(watch)
    assert (await gives(watch)).attachments


async def test_a_failed_capture_gives_nothing_and_it_keeps_looking():
    capture = Screens(ScreenError("locked"), ScreenError("locked"), png(40))
    output = await gives(watcher(capture))
    assert output.attachments and capture.taken == 4


async def test_the_switch_offers_the_watch_and_keeps_it(tmp_path: Path):
    capture = Screens(png(40))
    tools = ShellFilesTools(tmp_path, screen_tools=screen.Screen(capture),
                            screen_watch=watcher(capture))
    assert spectator.NAME not in {s.name for s in await tools.list_tools()}
    assert not await tools.standing_watches()
    await tools.apply_setting("spectator", True)
    assert spectator.NAME in {s.name for s in await tools.list_tools()}
    assert [w.name for w in await tools.standing_watches()] == [spectator.NAME]
    output = await asyncio.wait_for(tools.execute(ToolCall("1", spectator.NAME, {}), None),
                                    30)  # type: ignore[arg-type]
    assert output.attachments
    await tools.apply_setting("spectator", False)
    assert not await tools.standing_watches()
    await tools.aclose()


async def test_without_a_way_to_capture_there_is_nothing_to_switch_on(tmp_path: Path):
    tools = ShellFilesTools(tmp_path, screen_tools=screen.Screen(None))
    await tools.apply_setting("spectator", True)
    assert not await tools.standing_watches()
    assert spectator.NAME not in {s.name for s in await tools.list_tools()}
    await tools.aclose()


def test_the_switch_is_a_quick_one_and_off_by_default():
    [setting] = [s for s in factory.user_config if s.name == "spectator"]  # type: ignore[attr-defined]
    assert setting.quick and setting.default is False


async def test_one_look_at_a_time():
    """A second call while one looks (the agent's own, beside the one Kaden keeps) is
    refused for good, so the screen is never watched twice."""
    watch = watcher(Screens(png(40)))
    (await gives(watch)).confirm()  # unchanged from now on: the next look goes on
    first = asyncio.create_task(watch.look())
    await asyncio.sleep(0.01)
    second = await gives(watch)
    assert second.is_error and not second.retry
    first.cancel()


def test_how_often_it_looks_is_the_users_with_a_floor(tmp_path: Path, monkeypatch):
    from kaden.api import InstancePaths

    [every] = [s for s in factory.user_config  # type: ignore[attr-defined]
               if s.name == spectator.EVERY]
    assert every.type == "number" and every.default == spectator.LOOK_S
    assert every.minimum == spectator.MIN_LOOK_S
    monkeypatch.setattr(screen, "find", lambda: Screens(png(40)))
    tools = factory({"root": str(tmp_path), spectator.EVERY: 12},
                    InstancePaths(data_dir=tmp_path))
    assert tools._screen_watch is not None and tools._screen_watch._look_s == 12.0


async def test_the_users_wait_between_looks_follows_each_screen_given():
    watch = spectator.ScreenWatch(Screens(png(40)), look_s=0.001, gap_s=0.3)
    (await gives(watch)).confirm()
    watch._capture = Screens(png(200))
    assert await gives_nothing(watch)
    assert watch._capture.taken == 0  # not even looking meanwhile
    await gives(watch, within=1.0)


def test_the_wait_is_the_users_none_by_default(tmp_path: Path, monkeypatch):
    from kaden.api import InstancePaths

    [gap] = [s for s in factory.user_config  # type: ignore[attr-defined]
             if s.name == spectator.GAP]
    assert gap.type == "number" and gap.default == 0 and gap.minimum == 0
    monkeypatch.setattr(screen, "find", lambda: Screens(png(40)))
    tools = factory({"root": str(tmp_path), spectator.GAP: 90},
                    InstancePaths(data_dir=tmp_path))
    assert tools._screen_watch is not None and tools._screen_watch._gap_s == 90.0


def two_screens(left: int, right: int) -> bytes:
    """A desktop of two screens side by side, 320 × 200 each, of those shades: the
    proportions of a 3414 × 1067 desktop."""
    picture = Picture.new("L", (640, 200), left)
    picture.paste(right, (320, 0, 640, 200))
    out = io.BytesIO()
    picture.convert("RGB").save(out, "PNG")
    return out.getvalue()


def shown(output) -> Picture.Image:
    [picture] = output.attachments
    return Picture.open(io.BytesIO(base64.b64decode(picture.data))).convert("L")


async def test_it_watches_only_the_screen_kadens_window_is_on():
    """The window's screen, in the desktop's logical pixels ("x y w h W H"): its share of
    the picture is what is compared and given; the other screen is never seen."""
    watch = watcher(Screens(two_screens(40, 200)))
    watch.screen = "1707 0 1707 1067 3414 1067"  # the right one, of two at any scale
    output = await gives(watch)
    picture = shown(output)
    assert picture.size == (320, 200) and abs(picture.getpixel((160, 100)) - 200) < 3
    output.confirm()
    watch._capture = Screens(two_screens(250, 200))  # the left one changed: not watched
    assert await gives_nothing(watch)
    watch.screen = "0 0 1707 1067 3414 1067"  # moved to the left screen: a change, given
    assert abs(shown(await gives(watch)).getpixel((160, 50)) - 250) < 3


async def test_a_picture_of_other_proportions_than_the_desktop_is_kept_whole():
    """A capture of one display only (macOS's), or no screen known: the whole picture."""
    watch = watcher(Screens(png(40, (320, 180))))
    watch.screen = "1707 0 1707 1067 3414 1067"  # a 3.2:1 desktop; the picture is 16:9
    assert shown(await gives(watch)).size == (320, 180)
    watch = watcher(Screens(two_screens(40, 200)))
    watch.screen = ""
    assert shown(await gives(watch)).size == (640, 200)


async def test_the_screen_is_a_setting_the_frontend_keeps_and_it_applies_at_once(
        tmp_path: Path, monkeypatch):
    from kaden.api import InstancePaths

    [setting] = [s for s in factory.user_config  # type: ignore[attr-defined]
                 if s.name == spectator.SCREEN]
    assert setting.type == "screen" and setting.default == ""
    capture = Screens(two_screens(40, 200))
    watch = watcher(capture)
    tools = ShellFilesTools(tmp_path, screen_tools=screen.Screen(capture), screen_watch=watch)
    await tools.apply_setting(spectator.SCREEN, "0 0 1707 1067 3414 1067")
    assert watch.screen == "0 0 1707 1067 3414 1067"
    await tools.aclose()
    monkeypatch.setattr(screen, "find", lambda: Screens(png(40)))
    given = factory({"root": str(tmp_path), spectator.SCREEN: "0 0 1 1 2 1"},
                    InstancePaths(data_dir=tmp_path))
    assert given._screen_watch is not None and given._screen_watch.screen == "0 0 1 1 2 1"
    await given.aclose()


async def test_with_each_screen_the_life_is_told_to_comment_not_describe():
    """The user sees their own screen: a comment of the life's, if any, not a description;
    the watch's description says the same."""
    output = await gives(watcher(Screens(png(40))))
    assert output.content.startswith("The user's screen now.")
    assert spectator.SAY in output.content and spectator.SAY in spectator.SPEC.description
    assert "don't describe" in spectator.SAY and "say nothing" in spectator.SAY
