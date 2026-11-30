"""Spectator's screen watch, for the built-in Tools: while the user lets it (their quick
switch `spectator`), a life keeps watching their screen. It looks every LOOK_S and gives
the screen once it changed and then settled, compared with the last one it gave, so slow
change adds up; the life decides itself what to make of it. See
.agents/notes/implemented/2026-11-23-spectator.md and
.agents/notes/implemented/2026-11-30-the-life-judges-the-screen-itself.md."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import time

from PIL import Image as Picture
from PIL import ImageChops, ImageStat

from kaden.api import Image, ToolOutput, ToolSetting, ToolSpec
from kaden.tools.shell_files.screen import Capture, ScreenError

logger = logging.getLogger(__name__)

NAME = "ScreenWatch"
SETTING = "spectator"
EVERY = "spectator_every"  # the user's setting for LOOK_S
LOOK_S = 5.0  # between captures, unless the user chose another
MIN_LOOK_S = 2.0  # what the user may choose, at least: a capture is a full-screen PNG
GAP = "spectator_gap"  # the user's wait after each screen given, in seconds; none by default
SCREEN = "spectator_screen"  # the screen Kaden's window is on, which the frontend keeps
SAME_SHAPE = 0.02  # how far a picture's proportions may be from the desktop's to be cropped
CHANGE = 0.08  # mean difference of thumbnail pixels, 0-1, that counts as changed
THUMB = (64, 36)  # greyscale, for comparing
LONG_EDGE = 1568  # what the agent is given, at most; providers scale to about this anyway
# What the life is told with each screen, and in the watch's description: the user sees it.
SAY = "They see it too: don't describe it. Comment as you would beside them, or say nothing."

SPEC = ToolSpec(
    name=NAME,
    title="Spectator",
    icon="screen",
    description=(
        "The user's screen, while they let you watch it (their Spectator switch): "
        "Kaden keeps this watch for you and wakes you with a picture when the screen "
        f"changed and settled. {SAY} You need not call it."),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    read_only=True, watch=True, deferred=True,
)

USER_SETTING = ToolSetting(
    SETTING, "Spectator", "boolean", False,
    "Lets them see your screen while you use the computer and say something when they "
    "want to. While on, a picture of the screen Kaden's window is on, the window "
    "included, goes to the AI provider each time it changes and settles, and wakes them: "
    "each screen they are shown counts toward their daily amount.",
    icon="screen")

EVERY_SETTING = ToolSetting(
    EVERY, "Spectator looks every (seconds)", "number", LOOK_S,
    f"How often it takes a picture to see whether the screen changed. More often notices "
    f"sooner. At least {MIN_LOOK_S:g}.", minimum=MIN_LOOK_S)

GAP_SETTING = ToolSetting(
    GAP, "Spectator waits after each screen (seconds)", "number", 0.0,
    "After they are shown your screen, how long before it looks again. 0: as soon as they "
    "have it, so at most one look each time they think. More waits longer, and costs less "
    "on a busy screen.", minimum=0.0)


SCREEN_SETTING = ToolSetting(
    SCREEN, "Spectator's screen", "screen", "",
    "The screen Kaden's window is on: Spectator watches that one only.")


class ScreenWatch:
    """One watcher per Tools module: what it last gave is kept between calls. `screen`:
    the screen to watch, "x y w h W H" (ToolSetting "screen"), "" for the whole picture."""

    def __init__(self, capture: Capture, *, look_s: float = LOOK_S,
                 gap_s: float = 0.0, screen: str = "") -> None:
        self._capture = capture
        self._look_s, self._gap_s = look_s, gap_s
        self.screen = screen
        self._given: Picture.Image | None = None  # the thumbnail of what it last gave
        self._next = 0.0  # monotonic time of the next look, after the user's wait
        self._looking = False

    async def look(self) -> ToolOutput:
        """Wait for a screen worth giving; one call at a time, so the screen is never
        watched twice (the agent's own call beside the watch Kaden keeps)."""
        if self._looking:
            return ToolOutput("The screen is watched already: Kaden keeps this watch while "
                              "the user lets you see their screen.", is_error=True,
                              retry=False)
        self._looking = True
        try:
            return await self._look()
        finally:
            self._looking = False

    async def _look(self) -> ToolOutput:
        """Its outcome's confirm marks it given."""
        await asyncio.sleep(max(0.0, self._next - time.monotonic()))
        changed: Picture.Image | None = None  # the last look, when it differed
        while True:
            try:
                screen, thumb = await asyncio.to_thread(
                    _screen_of, await self._capture.capture(), self.screen)
            except (ScreenError, OSError, ValueError) as e:  # locked, say: nothing to give
                logger.info("no screen to compare: %s", e)
                changed = None
            else:
                if changed is not None and _differs(thumb, changed) < CHANGE:
                    return await self._outcome(screen, thumb)
                gone = self._given is None or _differs(thumb, self._given) >= CHANGE
                changed = thumb if gone else None
            await asyncio.sleep(self._look_s)

    async def _outcome(self, screen: Picture.Image, thumb: Picture.Image) -> ToolOutput:
        data = await asyncio.to_thread(_shrunk, screen)

        def confirm() -> None:
            self._given = thumb
            self._next = time.monotonic() + self._gap_s

        image = Image("image/jpeg", base64.b64encode(data).decode(), "screen.jpg")
        return ToolOutput(f"The user's screen now. {SAY}", attachments=(image,),
                          confirm=confirm)


def _screen_of(raw: bytes, screen: str) -> tuple[Picture.Image, Picture.Image]:
    """The captured picture, read, and its greyscale thumbnail for comparing: only the
    part that is `screen` ("x y w h W H"), its share of the desktop. The whole picture
    when there is no screen, or the picture's proportions are not the desktop's (a
    capture of one display only)."""
    with Picture.open(io.BytesIO(raw)) as opened:
        picture = opened.convert("RGB")
    try:
        x, y, w, h, width, height = (float(n) for n in screen.split())
    except ValueError:  # "", or not six numbers
        x = y = w = h = width = height = 0.0
    across, down = picture.size
    if min(w, h, width, height) > 0 and (
            abs(across / down - width / height) <= SAME_SHAPE * width / height):
        picture = picture.crop((round(x / width * across), round(y / height * down),
                                round((x + w) / width * across),
                                round((y + h) / height * down)))
    return picture, picture.convert("L").resize(THUMB, Picture.Resampling.BILINEAR)


def _differs(a: Picture.Image, b: Picture.Image) -> float:
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0] / 255


def _shrunk(screen: Picture.Image) -> bytes:
    picture = screen.copy()
    picture.thumbnail((LONG_EDGE, LONG_EDGE), Picture.Resampling.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=80)
    return out.getvalue()
