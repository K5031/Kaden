"""Spectator's screen watch, for the built-in Tools: while the user lets it (their quick
switch `spectator`), a life keeps watching their screen. It looks every LOOK_S and gives
the screen once it changed and then settled, compared with the last one it gave, so slow
change adds up. Each outcome asks the runtime to screen it first
(ToolOutput.screen_first). See .agents/notes/implemented/2026-11-23-spectator.md."""

from __future__ import annotations

import asyncio
import base64
import io
import logging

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
CHANGE = 0.08  # mean difference of thumbnail pixels, 0-1, that counts as changed
THUMB = (64, 36)  # greyscale, for comparing
LONG_EDGE = 1568  # what the agent is given, at most; providers scale to about this anyway
QUESTION = ("Would the agent want to see the user's screen as it is now, enough to look up "
            "from what it is doing, maybe to say something?")

SPEC = ToolSpec(
    name=NAME,
    icon="screen",
    description=(
        "The user's screen, while they let you watch it (their Spectator switch): "
        "Kaden keeps this watch for you and wakes you with a picture when the screen "
        "changed and settled and you would likely want to see it. You need not call it."),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    read_only=True, watch=True, deferred=True,
)

USER_SETTING = ToolSetting(
    SETTING, "Spectator", "boolean", False,
    "Lets them see your screen while you use the computer and say something when they "
    "want to. While on, a picture of the whole screen, Kaden's own window included, goes "
    "to the AI provider each time it changes: first to the maintenance model, which "
    "decides whether they would want to see it (a cheaper maintenance model costs less), "
    "then to them.",
    icon="screen")

EVERY_SETTING = ToolSetting(
    EVERY, "Spectator looks every (seconds)", "number", LOOK_S,
    f"How often it takes a picture to see whether the screen changed. More often notices "
    f"sooner; less often asks the maintenance model less on a busy screen. At least "
    f"{MIN_LOOK_S:g}.", minimum=MIN_LOOK_S)


class ScreenWatch:
    """One watcher per Tools module: what it last gave is kept between calls."""

    def __init__(self, capture: Capture, *, look_s: float = LOOK_S) -> None:
        self._capture = capture
        self._look_s = look_s
        self._given: Picture.Image | None = None  # the thumbnail of what it last gave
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
        changed: Picture.Image | None = None  # the last look, when it differed
        while True:
            try:
                raw = await self._capture.capture()
                thumb = await asyncio.to_thread(_thumbnail, raw)
            except (ScreenError, OSError, ValueError) as e:  # locked, say: nothing to give
                logger.info("no screen to compare: %s", e)
                changed = None
            else:
                if changed is not None and _differs(thumb, changed) < CHANGE:
                    return await self._outcome(raw, thumb)
                gone = self._given is None or _differs(thumb, self._given) >= CHANGE
                changed = thumb if gone else None
            await asyncio.sleep(self._look_s)

    async def _outcome(self, raw: bytes, thumb: Picture.Image) -> ToolOutput:
        data = await asyncio.to_thread(_shrunk, raw)

        def confirm() -> None:
            self._given = thumb

        image = Image("image/jpeg", base64.b64encode(data).decode(), "screen.jpg")
        return ToolOutput("The user's screen now:", attachments=(image,), confirm=confirm,
                          screen_first=QUESTION)


def _thumbnail(raw: bytes) -> Picture.Image:
    with Picture.open(io.BytesIO(raw)) as picture:
        return picture.convert("L").resize(THUMB, Picture.Resampling.BILINEAR)


def _differs(a: Picture.Image, b: Picture.Image) -> float:
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0] / 255


def _shrunk(raw: bytes) -> bytes:
    with Picture.open(io.BytesIO(raw)) as picture:
        picture = picture.convert("RGB")
        picture.thumbnail((LONG_EDGE, LONG_EDGE), Picture.Resampling.LANCZOS)
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=80)
        return out.getvalue()
