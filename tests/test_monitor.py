"""Monitor (Claude Code's): a command the agent wrote runs in the background, and what it
prints wakes the conversation. A watch tool: each call gives the next lines it printed; its
exit, or too many firings, ends the watch; a stopped watch's process ends with it."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kaden.api import ToolCall, ToolOutput
from kaden.tools.shell_files import ShellFilesTools, monitor
from tests.conformance.tools_suite import RecordingContext
from tests.conftest import eventually


@pytest.fixture
async def tools(tmp_path: Path):
    root = tmp_path / "home"
    root.mkdir()
    module = ShellFilesTools(root)
    yield module
    await module.aclose()


def watching(command: str, description: str = "test") -> ToolCall:
    return ToolCall("w1.1", "Monitor", {"command": command, "description": description})


async def fire(tools: ShellFilesTools, command: str, description: str = "test",
               conversation: str = "conversation") -> ToolOutput:
    ctx = RecordingContext("w1.1", conversation_id=conversation, confined=True)
    return await asyncio.wait_for(tools.execute(watching(command, description), ctx), 10)


# Runs until its process group ends, touching `beat`; each start adds a line to `starts`.
# (In the sandbox the command has its own process ids: they cannot be checked from here.)
BEATING = "echo started >> starts; while true; do date +%s%N > beat; sleep 0.05; done & "


async def stopped(folder: Path) -> bool:
    before = (folder / "beat").read_text()
    await asyncio.sleep(0.4)
    return (folder / "beat").read_text() == before


def starts(folder: Path) -> int:
    return len((folder / "starts").read_text().splitlines())


async def test_monitor_is_a_watch_like_claude_codes():
    spec = next(s for s in await ShellFilesTools(".").list_tools() if s.name == "Monitor")
    assert spec.watch and spec.deferred and not spec.read_only
    assert spec.parameters["required"] == ["command", "description"]
    assert set(spec.parameters["properties"]) >= {"command", "description"}


async def test_each_call_gives_the_next_lines_it_printed(tools):
    command = "echo one; echo two; sleep 0.5; echo three; sleep 30"
    first = await fire(tools, command)
    assert first.content == "one\ntwo" and not first.is_error  # within 200 ms: one firing
    second = await fire(tools, command)
    assert second.content == "three"


async def test_lines_printed_while_a_firing_waits_come_in_the_next(tools):
    command = "echo 1; sleep 0.3; echo 2; sleep 0.3; echo 3; sleep 30"
    assert (await fire(tools, command)).content == "1"
    await asyncio.sleep(1.0)  # being delivered, say: nobody asks for more
    assert (await fire(tools, command)).content == "2\n3"


async def test_only_stdout_fires_and_exit_ends_the_watch_with_stderr(tools):
    command = "echo oops >&2; echo seen; exit 3"
    assert (await fire(tools, command)).content == "seen"
    ended = await fire(tools, command)
    assert ended.is_error and not ended.retry
    assert "exited with code 3" in ended.content and "oops" in ended.content
    quiet = await fire(tools, "true", "quiet")
    assert quiet.is_error and not quiet.retry and "exited with code 0" in quiet.content


async def test_it_runs_in_the_work_folder(tools):
    output = await fire(tools, "pwd; touch made-here; sleep 30")
    assert Path(output.content).resolve() == tools.root
    assert (tools.root / "made-here").exists()


async def test_a_released_firing_ends_its_process(tools):
    """The watch was stopped before its firing was delivered: the module is told."""
    command = BEATING + "echo hi; wait"
    output = await fire(tools, command)
    assert not await stopped(tools.root) and output.release is not None
    await asyncio.to_thread(output.release)  # off the event loop, as the runtime calls it
    await asyncio.sleep(0.2)
    assert await stopped(tools.root)
    again = await fire(tools, command)  # a new watch with the same command starts anew
    assert again.content == "hi" and starts(tools.root) == 2


async def test_a_cancelled_call_ends_its_process(tools):
    call = asyncio.create_task(fire(tools, BEATING + "wait"))
    await eventually(lambda: (tools.root / "beat").exists())
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    assert await stopped(tools.root)


async def test_closing_the_module_ends_every_process(tmp_path):
    module = ShellFilesTools(tmp_path)
    await fire(module, BEATING + "echo hi; wait")
    await module.aclose()
    assert await stopped(tmp_path)


async def test_each_conversation_has_its_own(tools):
    command = BEATING + "echo hi; wait"
    await fire(tools, command, conversation="a")
    await fire(tools, command, conversation="b")
    assert starts(tools.root) == 2


async def test_a_firing_is_cut_at_its_limit(tools):
    command = "awk 'BEGIN { for (i = 1; i <= 2000; i++) print \"line \" i }'; sleep 30"
    output = await fire(tools, command)
    assert len(output.content) <= monitor.MAX_CHARS + 100
    assert output.content.startswith("line 1\n") and "more lines cut" in output.content


async def test_a_watch_that_fires_too_often_ends(tools, monkeypatch):
    monkeypatch.setattr(monitor, "MAX_FIRINGS", 2)
    command = "while true; do echo tick; sleep 0.3; done"
    assert (await fire(tools, command)).content == "tick"
    assert (await fire(tools, command)).content == "tick"
    ended = await fire(tools, command)
    assert ended.is_error and not ended.retry and "too many events" in ended.content


async def test_a_call_cancelled_after_stdout_closed_ends_its_process(tools):
    call = asyncio.create_task(fire(tools, BEATING + "exec >/dev/null; wait"))
    await eventually(lambda: (tools.root / "beat").exists())
    await asyncio.sleep(0.2)  # stdout has ended; the call waits for the exit
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    assert await stopped(tools.root)


async def test_a_watch_started_again_at_once_after_a_release_starts_anew(tools):
    command = BEATING + "echo hi; wait"
    output = await fire(tools, command)
    assert output.release is not None
    await asyncio.to_thread(output.release)
    again = await fire(tools, command)  # before the old one has ended
    assert again.content == "hi" and not again.is_error and starts(tools.root) == 2


async def test_blank_lines_are_no_events(tools):
    assert (await fire(tools, "echo; echo; sleep 0.5; echo news; sleep 30")).content == "news"
