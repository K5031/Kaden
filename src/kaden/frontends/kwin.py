"""KDE's window manager, KWin, on Wayland: what a window there cannot do itself (keep
above the rest, open where it was) KWin does for the desktop mascot, by a script Kaden
loads into it over D-Bus once a session (kwin_mascot.js). Nothing is written to KWin's
settings; the script is gone when the session ends. See
.agents/notes/implemented/2026-11-21-a-desktop-mascot.md."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from jeepney import DBusAddress, MessageType, new_method_call
from jeepney.io.asyncio import open_dbus_router

logger = logging.getLogger(__name__)

SCRIPT = Path(__file__).with_name("kwin_mascot.js")
TIMEOUT_S = 5.0  # for KWin to answer: it may be busy as the session starts


def plugin_name(script: str) -> str:
    """The script's name in KWin, after its content: KWin keeps a loaded script for the
    session, so another version is loaded beside it, not taken for it."""
    return "kaden-mascot-" + hashlib.sha256(script.encode()).hexdigest()[:12]


PLUGIN = plugin_name(SCRIPT.read_text(encoding="utf-8"))
SCRIPTING = DBusAddress("/Scripting", bus_name="org.kde.KWin",
                        interface="org.kde.kwin.Scripting")

type Call = Callable[[str, str, tuple], Awaitable[tuple]]


def on_kwin_wayland(platform: str) -> bool:
    """Whether the app runs on Wayland (`platform`, Qt's platform name) in a KDE session,
    where the script is needed. Not offscreen, as tests run, nor on X11."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    return "KDE" in desktop and platform == "wayland"


async def load(call: Call) -> bool:
    """Load and start the script, unless this session has it already (Kaden started
    again). `call` sends a method of KWin's Scripting and gives its reply's body."""
    if not (await call("isScriptLoaded", "s", (PLUGIN,)))[0]:
        await call("loadScript", "ss", (str(SCRIPT), PLUGIN))
        await call("start", "", ())
    return True


async def load_in_time(call: Call) -> bool:
    """load(), or False when KWin does not answer within TIMEOUT_S (logged)."""
    try:
        return await asyncio.wait_for(load(call), TIMEOUT_S)
    except TimeoutError:
        logger.warning("KWin did not answer within %gs: the mascot is not kept on top",
                       TIMEOUT_S)
        return False


async def keep_mascot(platform: str) -> bool:
    """On KDE Wayland, have KWin keep the mascot above and where it was left; False where
    it does not apply or KWin cannot be reached (logged: the mascot shows all the same)."""
    if not on_kwin_wayland(platform):
        return False
    try:
        async with open_dbus_router("SESSION") as router:
            async def call(method: str, signature: str, args: tuple) -> tuple:
                reply = await router.send_and_get_reply(
                    new_method_call(SCRIPTING, method, signature, args))
                if reply.header.message_type == MessageType.error:
                    raise OSError(f"KWin refused {method}: {reply.body}")
                return reply.body
            return await load_in_time(call)
    except (OSError, ValueError, KeyError):
        logger.warning("KWin could not keep the mascot on top", exc_info=True)
        return False
