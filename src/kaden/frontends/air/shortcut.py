"""The global shortcut that shows and hides the box, through the desktop's GlobalShortcuts
portal (org.freedesktop.portal.GlobalShortcuts). The desktop owns the key: Kaden binds a
shortcut with none of its own, and the user chooses the key in the desktop's dialog
(`GlobalShortcut.configure`). KDE keeps the key it was first given, so a key proposed by
Kaden could not be changed from Kaden later. See
.agents/notes/implemented/2026-12-24-a-minimal-frontend.md."""

from __future__ import annotations

import asyncio
import itertools
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any, Protocol

from jeepney import DBusAddress, MatchRule, MessageType, Properties, new_method_call
from jeepney.bus_messages import message_bus
from jeepney.io.asyncio import DBusRouter, open_dbus_router
from jeepney.low_level import HeaderFields

from kaden.frontends.app_menu import APP_ID

logger = logging.getLogger(__name__)

SHORTCUT_ID = "show-hide"
DESCRIPTION = "Show or hide Kaden"
PORTAL = DBusAddress("/org/freedesktop/portal/desktop", bus_name="org.freedesktop.portal.Desktop")
SHORTCUTS = PORTAL.with_interface("org.freedesktop.portal.GlobalShortcuts")
REGISTRY = PORTAL.with_interface("org.freedesktop.host.portal.Registry")


class Portal(Protocol):
    version: int  # of the portal's GlobalShortcuts interface: ConfigureShortcuts from 2

    async def request(self, method: str, signature: str, args: tuple) -> dict[str, Any]:
        """A GlobalShortcuts method answered through a Request: its results."""
        ...

    async def call(self, method: str, signature: str, args: tuple) -> None:
        """A GlobalShortcuts method with a plain reply."""
        ...


class GlobalShortcut:
    """The shortcut, bound once `start` returns. `on_activated` follows a press,
    `on_changed` a new key (`trigger`, "" while there is none)."""

    def __init__(self, portal: Portal, *, on_activated: Callable[[], object],
                 on_changed: Callable[[], object]) -> None:
        self.portal = portal
        self.on_activated, self.on_changed = on_activated, on_changed
        self.session = ""
        self.trigger = ""

    @property
    def can_configure(self) -> bool:
        """Whether the desktop has a dialog for the key (`configure`)."""
        return self.portal.version >= 2

    async def start(self) -> None:
        results = await self.portal.request(
            "CreateSession", "a{sv}", ({"session_handle_token": ("s", "kaden_air")},))
        self.session = str(results["session_handle"])
        results = await self.portal.request(
            "BindShortcuts", "oa(sa{sv})sa{sv}",
            (self.session, [(SHORTCUT_ID, {"description": ("s", DESCRIPTION)})], "", {}))
        self._take(results.get("shortcuts", ()))

    async def configure(self) -> None:
        """The desktop's own dialog, where the user chooses the key."""
        await self.portal.call("ConfigureShortcuts", "osa{sv}", (self.session, "", {}))

    def signal(self, member: str, body: tuple) -> None:
        """A signal of the portal's GlobalShortcuts interface. A failing callback is
        logged: the shortcut goes on working."""
        if not body or body[0] != self.session:
            return
        try:
            if member == "Activated" and body[1] == SHORTCUT_ID:
                self.on_activated()
            elif member == "ShortcutsChanged":
                self._take(body[1])
                self.on_changed()
        except Exception:
            logger.exception("The global shortcut's %s failed", member)

    def _take(self, shortcuts: Any) -> None:
        for shortcut_id, options in shortcuts:
            if shortcut_id == SHORTCUT_ID:
                trigger = options.get("trigger_description", "")
                self.trigger = str(trigger[1] if isinstance(trigger, tuple) else trigger)


class DBusPortal:
    """The portal on the session bus, once `open`: as this app (`APP_ID`, registered
    first: the portal needs to know which app asks, and a program not run in a sandbox
    has to say), and listening to the portal's own name only."""

    def __init__(self, router: DBusRouter) -> None:
        self.router = router
        self.owner = ""  # the portal's unique name, which its signals come from
        self.version = 0
        self._tokens = itertools.count(1)

    async def open(self) -> None:
        reply = await self.router.send_and_get_reply(
            new_method_call(REGISTRY, "Register", "sa{sv}", (APP_ID, {})))
        if reply.header.message_type == MessageType.error:  # known already: no matter
            logger.info("The portal did not register %s: %s", APP_ID, reply.body)
        reply = await self.router.send_and_get_reply(message_bus.GetNameOwner(PORTAL.bus_name))
        if reply.header.message_type == MessageType.error:
            raise OSError(f"No desktop portal: {reply.body}")
        self.owner = reply.body[0]
        reply = await self.router.send_and_get_reply(Properties(SHORTCUTS).get("version"))
        if reply.header.message_type == MessageType.error:
            raise OSError(f"The portal has no global shortcuts: {reply.body}")
        self.version = int(reply.body[0][1])

    def signals_rule(self) -> MatchRule:
        return MatchRule(type="signal", interface=SHORTCUTS.interface, sender=self.owner)

    async def request(self, method: str, signature: str, args: tuple) -> dict[str, Any]:
        token = f"kaden_air_{next(self._tokens)}"
        args = (*args[:-1], {**args[-1], "handle_token": ("s", token)})
        sender = (self.router.unique_name or "").removeprefix(":").replace(".", "_")
        rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request",
                         member="Response", sender=self.owner,
                         path=f"/org/freedesktop/portal/desktop/request/{sender}/{token}")
        await self.router.send_and_get_reply(message_bus.AddMatch(rule))
        try:
            with self.router.filter(rule) as responses:  # before the call: none missed
                await self._call(method, signature, args)
                # No time limit: the desktop may first ask the user whether to allow it.
                code, results = (await responses.get()).body
        finally:
            await self.router.send_and_get_reply(message_bus.RemoveMatch(rule))
        if code == 1:
            raise PermissionError(f"{method} was not allowed")
        if code != 0:
            raise OSError(f"The portal refused {method} ({code})")
        return {key: value for key, (_, value) in results.items()}

    async def call(self, method: str, signature: str, args: tuple) -> None:
        await self._call(method, signature, args)

    async def _call(self, method: str, signature: str, args: tuple) -> None:
        reply = await self.router.send_and_get_reply(
            new_method_call(SHORTCUTS, method, signature, args))
        if reply.header.message_type == MessageType.error:
            raise OSError(f"The portal refused {method}: {reply.body}")


async def connect(stack: AsyncExitStack, *, on_activated: Callable[[], object],
                  on_changed: Callable[[], object]) -> GlobalShortcut | None:
    """The shortcut, bound, with its signals followed while `stack` is open; None where
    the desktop offers no GlobalShortcuts portal, or the user did not allow it (logged).
    The connection closes with `stack`."""
    try:
        router = await stack.enter_async_context(open_dbus_router("SESSION"))
        portal = DBusPortal(router)
        await portal.open()
        shortcut = GlobalShortcut(portal, on_activated=on_activated, on_changed=on_changed)
        rule = portal.signals_rule()
        await router.send_and_get_reply(message_bus.AddMatch(rule))
        signals = stack.enter_context(router.filter(rule))
        await shortcut.start()
    except (OSError, ValueError, KeyError):
        logger.info("No global shortcut", exc_info=True)
        return None

    async def follow() -> None:
        while True:
            message = await signals.get()
            shortcut.signal(message.header.fields.get(HeaderFields.member, ""), message.body)

    task = asyncio.create_task(follow())
    stack.callback(task.cancel)
    return shortcut
