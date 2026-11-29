"""Panels a Tools module declares: what it keeps, shown beside the conversation, read-only
(.agents/notes/implemented/2026-11-27-panels-tools-modules-declare.md)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from kaden.api import Panel, PanelRow, PanelsChanged
from tests.conftest import Harness, eventually
from tests.fakes.tools import FakeTools

FOLLOWS = Panel("follows", "Bilibili", (PanelRow("Nature Notes", "birds"),),
                note="Following 1")


async def test_a_modules_panels_reach_frontends_whenever_they_change(make: Any) -> None:
    tools = FakeTools()
    tools.panel_feed = asyncio.Queue()
    h: Harness = await make(tools=tools)
    await h.start()
    tools.panel_feed.put_nowait([FOLLOWS])
    await eventually(lambda: h.rec.of(PanelsChanged))
    [shown] = h.runtime.snapshot().panels
    assert (shown.title, shown.rows, shown.note) == ("Bilibili", FOLLOWS.rows, "Following 1")
    assert shown.id == "0:follows"  # prefixed by its module: two never clash
    tools.panel_feed.put_nowait([])  # logged out, say
    await eventually(lambda: h.runtime.snapshot().panels == ())
    assert [len(e.panels) for e in h.rec.of(PanelsChanged)] == [1, 0]


async def test_a_failing_module_costs_only_its_own_panels(make: Any) -> None:
    good, bad = FakeTools(), FakeTools()
    good.panel_feed, bad.panel_feed = asyncio.Queue(), asyncio.Queue()
    h: Harness = await make(tools=good, more_tools=[bad])
    await h.start()
    bad.panel_feed.put_nowait([Panel("x", "Broken")])
    good.panel_feed.put_nowait([FOLLOWS])
    await eventually(lambda: len(h.runtime.snapshot().panels) == 2)
    bad.panel_feed.put_nowait(RuntimeError("the module fell over"))
    await eventually(lambda: [p.title for p in h.runtime.snapshot().panels] == ["Bilibili"])
    log = (h.data_dir / "events.jsonl")
    await eventually(lambda: log.exists() and "panels_failed" in log.read_text())
    assert any(json.loads(line).get("decision") == "panels_failed"
               for line in log.read_text().splitlines())


async def test_a_module_without_panels_shows_none(make: Any) -> None:
    h: Harness = await make()
    await h.start()
    await asyncio.sleep(0.05)
    assert h.runtime.snapshot().panels == () and not h.rec.of(PanelsChanged)


async def test_closing_never_waits_on_a_module_that_will_not_stop(make: Any) -> None:
    stop = asyncio.Event()  # the test's own way to end it, once the runtime has closed

    class Stubborn(FakeTools):
        async def panels(self) -> Any:
            yield [Panel("p", "Stubborn")]
            while not stop.is_set():
                try:
                    await stop.wait()
                except asyncio.CancelledError:
                    continue  # ignores being told to stop

    h: Harness = await make(tools=Stubborn(), cancel_grace_s=0.1)
    await h.start()
    await eventually(lambda: h.runtime.snapshot().panels)
    await asyncio.wait_for(h.close(), 5)
    stop.set()
