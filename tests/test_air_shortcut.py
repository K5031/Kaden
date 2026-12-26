"""Air's global shortcut, through the desktop's GlobalShortcuts portal (a fake one here)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import Any

import pytest
from jeepney import DBusAddress, new_method_return, new_signal
from jeepney.low_level import HeaderFields

from kaden.frontends.air.shortcut import SHORTCUT_ID, DBusPortal, GlobalShortcut

SESSION = "/org/freedesktop/portal/desktop/session/1_1/air"


class FakePortal:
    """The portal as GlobalShortcut sees it: requests answered, calls recorded."""

    def __init__(self, trigger: str = "", version: int = 2) -> None:
        self.trigger, self.version, self.calls = trigger, version, []

    async def request(self, method: str, signature: str, args: tuple) -> dict[str, Any]:
        self.calls.append((method, args))
        if method == "CreateSession":
            return {"session_handle": SESSION}
        assert method == "BindShortcuts" and args[0] == SESSION
        [(shortcut_id, options)] = args[1]
        assert "preferred_trigger" not in options  # it never takes a key of its own
        return {"shortcuts": [(shortcut_id, {"trigger_description": self.trigger})]}

    async def call(self, method: str, signature: str, args: tuple) -> None:
        self.calls.append((method, args))


async def started(portal: FakePortal) -> tuple[GlobalShortcut, list[str]]:
    seen: list[str] = []
    shortcut = GlobalShortcut(portal, on_activated=lambda: seen.append("activated"),
                              on_changed=lambda: seen.append("changed"))
    await shortcut.start()
    return shortcut, seen


async def test_it_binds_one_shortcut_and_says_its_key():
    shortcut, _ = await started(FakePortal("Meta+K"))
    assert shortcut.trigger == "Meta+K"


async def test_a_shortcut_with_no_key_yet_says_so():
    shortcut, _ = await started(FakePortal(""))
    assert shortcut.trigger == ""


async def test_pressing_it_calls_back_but_not_for_another_session_or_shortcut():
    shortcut, seen = await started(FakePortal("Meta+K"))
    shortcut.signal("Activated", (SESSION, SHORTCUT_ID, 0, {}))
    shortcut.signal("Activated", ("/other", SHORTCUT_ID, 0, {}))
    shortcut.signal("Activated", (SESSION, "other", 0, {}))
    shortcut.signal("Deactivated", (SESSION, SHORTCUT_ID, 0, {}))
    assert seen == ["activated"]


async def test_a_key_changed_in_the_desktop_is_followed():
    shortcut, seen = await started(FakePortal(""))
    shortcut.signal("ShortcutsChanged",
                    (SESSION, [(SHORTCUT_ID, {"trigger_description": "Ctrl+Alt+K"})]))
    assert shortcut.trigger == "Ctrl+Alt+K" and seen == ["changed"]


async def test_change_opens_the_desktops_own_dialog():
    portal = FakePortal()
    shortcut, _ = await started(portal)
    await shortcut.configure()
    assert portal.calls[-1] == ("ConfigureShortcuts", (SESSION, "", {}))


async def test_a_portal_without_the_dialog_cannot_change_the_key():
    shortcut, _ = await started(FakePortal("Meta+K", version=1))
    assert not shortcut.can_configure
    shortcut2, _ = await started(FakePortal("Meta+K"))
    assert shortcut2.can_configure


async def test_a_failing_callback_does_not_stop_the_shortcut():
    portal = FakePortal("Meta+K")
    presses = []

    def on_activated() -> None:
        presses.append(True)
        raise RuntimeError("box gone")
    shortcut = GlobalShortcut(portal, on_activated=on_activated, on_changed=lambda: None)
    await shortcut.start()
    shortcut.signal("Activated", (SESSION, SHORTCUT_ID, 0, {}))
    shortcut.signal("Activated", (SESSION, SHORTCUT_ID, 0, {}))
    assert len(presses) == 2


PORTAL_OWNER = ":1.43"


class FakeRouter:
    """The session bus as DBusPortal uses it: the portal answers each request with a
    Response signal on the Request path it made of our name and the token."""

    unique_name = ":1.7"

    def __init__(self, code: int = 0) -> None:
        self.code, self.sent, self.queues = code, [], []

    async def send_and_get_reply(self, message):
        self.sent.append(message)
        fields = message.header.fields
        member = fields.get(HeaderFields.member)
        if member == "GetNameOwner":
            return new_method_return(message, "s", (PORTAL_OWNER,))
        if member == "Get":
            return new_method_return(message, "v", (("u", 2),))
        if fields.get(HeaderFields.interface) == "org.freedesktop.portal.GlobalShortcuts":
            token = message.body[-1]["handle_token"][1]
            path = f"/org/freedesktop/portal/desktop/request/1_7/{token}"
            response = new_signal(DBusAddress(path, interface="org.freedesktop.portal.Request"),
                                  "Response", "ua{sv}", (self.code, {"session_handle": ("s", "S")}))
            response.header.fields[HeaderFields.sender] = PORTAL_OWNER
            for rule, queue in self.queues:
                if rule.matches(response):
                    queue.put_nowait(response)
            return new_method_return(message, "o", (path,))
        return new_method_return(message)

    @contextmanager
    def filter(self, rule):
        queue = asyncio.Queue()
        self.queues.append((rule, queue))
        try:
            yield queue
        finally:
            self.queues.remove((rule, queue))


def members(router: FakeRouter) -> list[str]:
    return [m.header.fields.get(HeaderFields.member) for m in router.sent]


async def test_the_transport_says_who_it_is_first_and_gets_its_answer():
    router = FakeRouter()
    portal = DBusPortal(router)
    await portal.open()
    assert members(router)[0] == "Register" and portal.version == 2
    results = await portal.request("CreateSession", "a{sv}", ({},))
    assert results == {"session_handle": "S"}
    sent = members(router)
    # Listened for before it was asked, and no longer after.
    assert sent.index("AddMatch", 3) < sent.index("CreateSession") < sent.index("RemoveMatch")
    assert router.queues == []


async def test_the_transport_listens_only_to_the_portal():
    router = FakeRouter()
    portal = DBusPortal(router)
    await portal.open()
    rule = portal.signals_rule()
    activated = new_signal(DBusAddress("/org/freedesktop/portal/desktop",
                                       interface="org.freedesktop.portal.GlobalShortcuts"),
                           "Activated", "osta{sv}", ("S", SHORTCUT_ID, 0, {}))
    activated.header.fields[HeaderFields.sender] = ":1.99"  # anyone else on the bus
    assert not rule.matches(activated)
    activated.header.fields[HeaderFields.sender] = PORTAL_OWNER
    assert rule.matches(activated)


async def test_a_refused_request_is_an_error():
    router = FakeRouter(code=1)  # the user did not allow it
    portal = DBusPortal(router)
    await portal.open()
    with pytest.raises(PermissionError):
        await portal.request("CreateSession", "a{sv}", ({},))
