"""Looking at the user's desktop, for the built-in Tools.

A program cannot read the screen itself on Wayland, nor on macOS without the user's
permission, so each system's own way is used (`find`): on Linux the desktop portal's
Screenshot (xdg-desktop-portal, over D-Bus), on macOS `screencapture`. The tool is offered
only where one is there.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ctypes
import io
import secrets
import shutil
import struct
import sys
import tempfile
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from jeepney import DBusAddress, MatchRule, MessageType, Properties, new_method_call
from jeepney.bus_messages import message_bus
from jeepney.io import blocking
from jeepney.io.asyncio import DBusRouter, Proxy, open_dbus_router
from PIL import Image as Picture

from kaden.api import Image, ToolOutput, ToolSetting, ToolSpec
from kaden.tools.shell_files.attachments import MAX_IMAGE_BYTES

NAME = "screenshot"
CAPTURE_TIMEOUT = 20.0  # seconds for a capture
PROBE_TIMEOUT = 2.0  # seconds to ask the session bus whether the portal is there
_PNG_HEADER = 24  # the signature and the start of IHDR, which holds the size
SAME_SHAPE = 0.02  # how far a picture's proportions may be from the desktop's to be cropped
SCREENS, KADENS, EVERY = "screenshot_screens", "kaden", "every"
SCREENS_SETTING = ToolSetting(
    SCREENS, "Screenshots show", "choice", KADENS,
    "With more than one screen: the one Kaden's window is on, or every screen. The others "
    "are never sent unless you choose every screen.",
    {KADENS: "Kaden's screen", EVERY: "Every screen"})
LONG_EDGE = 1568  # a picture's long edge, at most, as sent: providers scale to about this

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
_SCREENSHOT = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS,
                          interface="org.freedesktop.portal.Screenshot")
_REQUEST = "org.freedesktop.portal.Request"
_CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"

SPEC = ToolSpec(
    name=NAME,
    icon="screen",
    description=(
        "Look at the user's desktop: takes a picture of everything on their screen right "
        "now, all monitors, and shows it to you. Use it when the user asks you to look at "
        "their screen or at something on it. The picture can hold private things, so do "
        "not take one the user did not ask for. You can only look: you cannot click or type."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    timeout=60.0, deferred=True,  # only when the user asks about their screen
)


class ScreenError(Exception):
    """Expected failure, reported to the model as an error result."""


class Capture(Protocol):
    async def capture(self) -> bytes:
        """A picture of the whole desktop, as PNG; ScreenError when there is none."""
        ...


def find() -> Capture | None:
    """This system's way to capture the screen, if it has one. Blocking: run it where
    module factories run, off the event loop."""
    if sys.platform == "darwin":
        program = shutil.which("screencapture")
        return Screencapture(program) if program else None
    if sys.platform.startswith("linux") and Portal.available():
        return Portal()
    return None


def within(picture: Picture.Image, area: str) -> Picture.Image | None:
    """The part of `picture`, the whole desktop, that is the screen `area` ("x y w h W H",
    its share of the desktop: ToolSetting "screen"); None when there is no area, or the
    picture's proportions are not the desktop's (a capture of one display only)."""
    try:
        x, y, w, h, width, height = (float(n) for n in area.split())
    except ValueError:  # "", or not six numbers
        return None
    across, down = picture.size
    if min(w, h, width, height) <= 0 or (
            abs(across / down - width / height) > SAME_SHAPE * width / height):
        return None
    return picture.crop((round(x / width * across), round(y / height * down),
                         round((x + w) / width * across), round((y + h) / height * down)))


class Screen:
    """The screenshot tool, offered when there is a `capture`. `area`: the screen Kaden's
    window is on (ToolSetting "screen"), kept by the frontend; `every`: the user chose
    every screen (SCREENS), so it is not cut to that one."""

    def __init__(self, capture: Capture | None) -> None:
        self.capture = capture
        self.area = ""
        self.every = False

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        return (SPEC,) if self.capture is not None else ()

    async def run(self) -> ToolOutput:
        if self.capture is None:
            raise ScreenError("There is no way to take a screenshot on this computer.")
        raw = await self.capture.capture()
        if not self.every and self.area:
            cut = await asyncio.to_thread(_cut, raw, self.area)
            if cut is not None:
                data, kind, shown = cut
                image = Image(kind, base64.b64encode(data).decode(),
                              "screenshot.png" if kind == "image/png" else "screenshot.jpg")
                return ToolOutput(f"[Screenshot of the screen Kaden's window is on, "
                                  f"{shown[0]} x {shown[1]} pixels]", attachments=(image,))
        size = ""
        if len(raw) >= _PNG_HEADER and raw.startswith(b"\x89PNG"):
            width, height = struct.unpack(">II", raw[16:_PNG_HEADER])
            size = f", {width} x {height} pixels"
            if max(width, height) > LONG_EDGE:  # two screens side by side, say
                data, shown = await asyncio.to_thread(shrunk, raw)
                image = Image("image/jpeg", base64.b64encode(data).decode(), "screenshot.jpg")
                return ToolOutput(f"[Screenshot of the user's desktop{size}, shown at "
                                  f"{shown[0]} x {shown[1]}]", attachments=(image,))
        if len(raw) > MAX_IMAGE_BYTES:
            raise ScreenError(f"The screenshot is too large to look at "
                              f"({len(raw) // 2 ** 20} MB): pictures up to "
                              f"{MAX_IMAGE_BYTES // 2 ** 20} MB can be.")
        image = Image("image/png", base64.b64encode(raw).decode(), "screenshot.png")
        return ToolOutput(f"[Screenshot of the user's desktop{size}]", attachments=(image,))


def _cut(raw: bytes, area: str) -> tuple[bytes, str, tuple[int, int]] | None:
    """The screenshot cut to `area` (within), as a PNG, or a JPEG shrunk to LONG_EDGE when
    larger or too large a PNG to look at (MAX_IMAGE_BYTES), with its type and size; None
    when it cannot be cut. Blocks."""
    with Picture.open(io.BytesIO(raw)) as opened:
        picture = within(opened.convert("RGB"), area)
    if picture is None:
        return None
    out = io.BytesIO()
    if max(picture.size) <= LONG_EDGE:
        picture.save(out, "PNG")
        if out.tell() <= MAX_IMAGE_BYTES:
            return out.getvalue(), "image/png", picture.size
        out = io.BytesIO()
    picture.thumbnail((LONG_EDGE, LONG_EDGE), Picture.Resampling.LANCZOS)
    picture.save(out, "JPEG", quality=85)
    return out.getvalue(), "image/jpeg", picture.size


def shrunk(raw: bytes) -> tuple[bytes, tuple[int, int]]:
    """A picture at most LONG_EDGE on its long edge, as a JPEG, and its size: what a
    provider scales a large picture to anyway, well under what it takes. Blocks."""
    with Picture.open(io.BytesIO(raw)) as opened:
        picture = opened.convert("RGB")
    picture.thumbnail((LONG_EDGE, LONG_EDGE), Picture.Resampling.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=85)
    return out.getvalue(), picture.size


# ── Linux: the desktop portal ─────────────────────────────────────────

class Portal:
    """xdg-desktop-portal's Screenshot, not interactive: the desktop (GNOME, KDE, ...)
    takes the picture, writes it to a file and answers with its URI. The file was made
    for this look, so it is removed once read."""

    def __init__(self, *, bus: str = "SESSION", timeout: float = CAPTURE_TIMEOUT) -> None:
        self._bus, self._timeout = bus, timeout

    @staticmethod
    def available(bus: str = "SESSION") -> bool:
        """Whether the bus has a portal that takes screenshots (its version answers).
        Blocking."""
        try:
            with blocking.open_dbus_connection(bus) as connection:
                reply = connection.send_and_get_reply(
                    Properties(_SCREENSHOT).get("version"), timeout=PROBE_TIMEOUT)
        except (OSError, ValueError, KeyError):  # no session bus, no portal, no answer
            return False
        return reply.header.message_type == MessageType.method_return

    async def capture(self) -> bytes:
        try:
            async with open_dbus_router(self._bus) as router:
                uri = await asyncio.wait_for(self._ask(router), self._timeout)
        except TimeoutError:
            raise ScreenError(f"The screenshot did not finish within {self._timeout:g} "
                              "seconds.") from None
        except (OSError, ValueError, KeyError) as e:  # no bus, or not one we can use
            raise ScreenError(f"The desktop portal could not be reached: {e}") from None
        path = Path(urllib.parse.unquote(urllib.parse.urlsplit(uri).path))
        try:
            return await asyncio.to_thread(_read_and_remove, path)
        except OSError as e:
            raise ScreenError(f"The screenshot could not be read: {e}") from None

    async def _ask(self, router: DBusRouter) -> str:
        """The URI of the picture. The answer comes as a signal on a request object
        whose path is known beforehand, so it is listened for before asking."""
        token = f"kaden{secrets.token_hex(8)}"
        sender = router.unique_name[1:].replace(".", "_")
        handle = f"{PORTAL_PATH}/request/{sender}/{token}"
        rule = MatchRule(type="signal", interface=_REQUEST, member="Response", path=handle)
        await Proxy(message_bus, router).AddMatch(rule)
        with router.filter(rule) as responses:
            try:
                reply = await router.send_and_get_reply(new_method_call(
                    _SCREENSHOT, "Screenshot", "sa{sv}",
                    ("", {"handle_token": ("s", token), "interactive": ("b", False)})))
                if reply.header.message_type == MessageType.error:
                    raise ScreenError(f"The desktop portal refused: {reply.body}")
                code, results = (await responses.get()).body
            except asyncio.CancelledError:  # stopped, or too slow: the request is withdrawn
                with contextlib.suppress(Exception):
                    await router.send(new_method_call(
                        DBusAddress(handle, bus_name=PORTAL_BUS, interface=_REQUEST), "Close"))
                raise
        if code == 1:
            raise ScreenError("The screenshot was refused on the desktop.")
        if code != 0 or "uri" not in results:
            raise ScreenError("The desktop gave no screenshot.")
        return str(results["uri"][1])


def _read_and_remove(path: Path) -> bytes:
    data = path.read_bytes()
    path.unlink(missing_ok=True)
    return data


# ── macOS: screencapture ──────────────────────────────────────────────

class Screencapture:
    """macOS's `screencapture -x` (no sound), into a temporary folder removed after the
    read. Without the Screen Recording permission macOS gives a picture of the wallpaper
    alone, so `allowed` (CoreGraphics' check) is asked first."""

    def __init__(self, program: str, *, timeout: float = CAPTURE_TIMEOUT,
                 allowed: Callable[[], bool] | None = None) -> None:
        self.program, self.timeout = program, timeout
        self._allowed = allowed or _screen_recording_allowed

    async def capture(self) -> bytes:
        if not await asyncio.to_thread(self._allowed):
            raise ScreenError(
                "macOS does not let Kaden see the screen. The user can allow it in System "
                "Settings → Privacy & Security → Screen Recording, for Kaden or the terminal "
                "it was started from, then start Kaden again.")
        folder = await asyncio.to_thread(tempfile.mkdtemp, prefix="kaden-screen-")
        try:
            return await self._run(Path(folder) / "screenshot.png")
        finally:
            await asyncio.to_thread(shutil.rmtree, folder, True)

    async def _run(self, path: Path) -> bytes:
        process = await asyncio.create_subprocess_exec(
            self.program, "-x", "-t", "png", str(path),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE)
        try:
            _, errors = await asyncio.wait_for(process.communicate(), self.timeout)
        except TimeoutError:
            raise ScreenError(f"The screenshot did not finish within {self.timeout:g} "
                              "seconds.") from None
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode != 0:
            said = errors.decode(errors="replace").strip()[-500:]
            raise ScreenError(f"The screenshot failed (exit code {process.returncode})"
                              + (f": {said}" if said else "."))
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError:
            raise ScreenError("The screenshot program made no picture.") from None


def _screen_recording_allowed() -> bool:
    """Whether macOS lets this process record the screen. Blocking."""
    try:
        check = ctypes.CDLL(_CORE_GRAPHICS).CGPreflightScreenCaptureAccess
    except (OSError, AttributeError):  # a macOS before 10.15 asks no one
        return True
    check.restype = ctypes.c_bool
    return bool(check())
