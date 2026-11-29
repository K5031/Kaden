"""Monitor, after Claude Code's: a command runs in the background, and the lines it prints
on stdout are events. Here it is a watch (ToolSpec.watch): each call gives the lines
printed since the last, the command keeps running between calls, and its exit ends the
watch. The process ends when the call is cancelled, when the firing it gave is released
(ToolOutput.release: the watch ended before it was delivered), or when the module
closes."""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kaden.api import ToolOutput, ToolSpec

NAME = "Monitor"
BATCH_S = 0.2  # lines within this of each other are one firing, as Claude Code's
MAX_CHARS = 4000  # of a firing; the lines past it are cut and counted
MAX_FIRINGS, PER_S = 20, 3600.0  # more firings than this in that time end the watch
STDERR_LINES = 20  # kept for the notice of its exit
_CHUNK = 65536

SPEC = ToolSpec(
    name=NAME,
    icon="command",
    description=(
        "Watch something with a command of your own: it runs in the background, in the "
        "work folder, and every line it prints on stdout wakes you, as a notice that "
        "starts with the description. Lines printed close together come as one notice; "
        "those printed while you are busy come in the next. It keeps running until it "
        "exits (which ends the watch, with its exit code and the end of its stderr) or "
        "you end it with TaskStop and the watch id it answers; when Kaden restarts it is "
        "run again. Only stdout wakes you, so print only what you would act on: decide "
        "in the command what counts as new (keep what it saw in a file), and print "
        "nothing otherwise. A watch that fires more than "
        f"{MAX_FIRINGS} times in an hour is ended. For a schedule, loop and sleep "
        "(`while true; do ./check.sh; sleep 1800; done`); let a failed request pass "
        "(`|| true`) rather than end the loop. Flush each line: `grep --line-buffered`, "
        "`python -u`. For a single outcome, use Bash with run_in_background instead."),
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Shell command or script. Each "
                        "stdout line is an event; its exit ends the watch."},
            "description": {"type": "string", "description": "What it watches, in a few "
                            "words: it begins every notice (\"new posts on Mira's blog\")."},
        },
        "required": ["command", "description"],
        "additionalProperties": False,
    },
    timeout=math.inf,
    deferred=True,
    watch=True,
)


@dataclass(frozen=True, slots=True)
class Launch:
    """How to start a command: its argv, environment and folder, and what to do once it
    has ended (remove its sandbox's temporary folder)."""

    argv: Sequence[str]
    env: dict[str, str] | None
    cwd: Path
    cleanup: Callable[[], Awaitable[None]] | None = None


@dataclass
class _Run:
    proc: asyncio.subprocess.Process
    launch: Launch
    lines: list[str] = field(default_factory=list)
    size: int = 0
    cut: int = 0
    printed: asyncio.Event = field(default_factory=asyncio.Event)
    closed: bool = False  # stdout ended
    stderr: deque[str] = field(default_factory=lambda: deque(maxlen=STDERR_LINES))
    fired: deque[float] = field(default_factory=deque)
    readers: list[asyncio.Task[None]] = field(default_factory=list)
    ending: asyncio.Future[None] | None = None
    released: bool = False  # its firing was released (from a worker thread): it is ending

    def add(self, line: str) -> None:
        if not line.strip():  # a blank line says nothing: no firing of its own
            return
        if self.size >= MAX_CHARS:
            self.cut += 1
            return
        line = line[: MAX_CHARS - self.size]
        self.lines.append(line)
        self.size += len(line) + 1
        self.printed.set()

    def take(self) -> str:
        text = "\n".join(self.lines)
        if self.cut:
            text += f"\n[{self.cut} more lines cut]"
        self.lines, self.size, self.cut = [], 0, 0
        self.printed.clear()
        return text


class Monitors:
    """The running commands, one per conversation and call (its command and description:
    the runtime keeps one watch per tool and arguments)."""

    def __init__(self, terminate: Callable[[asyncio.subprocess.Process], Awaitable[None]]
                 ) -> None:
        self._terminate = terminate
        self._runs: dict[tuple[str, str, str], _Run] = {}
        self._ending: set[asyncio.Task[None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    async def next(self, conversation_id: str, args: dict[str, Any],
                   launch: Callable[[], Awaitable[Launch]]) -> ToolOutput:
        """The lines it printed since the last call, once there are some; or, once it has
        ended, the end of the watch."""
        key = (conversation_id, args["command"], args["description"])
        run = self._runs.get(key)
        if run is None or run.released:  # a released one ends soon: a new watch starts anew
            run = self._runs[key] = await self._start(await launch())
        try:
            return await self._next(key, run)
        except asyncio.CancelledError:
            await self._end(key, run)
            raise

    async def _next(self, key: tuple[str, str, str], run: _Run) -> ToolOutput:
        await self._batch(run)
        if run.lines:
            now = time.monotonic()
            while run.fired and run.fired[0] <= now - PER_S:
                run.fired.popleft()
            if len(run.fired) >= MAX_FIRINGS:
                await self._end(key, run)
                return ToolOutput(f"too many events (more than {MAX_FIRINGS} in an hour): "
                                  "tighten the filter and start it again.", is_error=True,
                                  retry=False)
            run.fired.append(now)
            return ToolOutput(run.take(), release=lambda: self._release(key, run))
        # Its stdout ended; the process may still run (it closed stdout): until it exits.
        code = await run.proc.wait()
        await self._end(key, run)
        said = f"the command exited with code {code}."
        if run.stderr:
            said += " Its stderr ended with:\n" + "\n".join(run.stderr)
        return ToolOutput(said, is_error=True, retry=False)

    async def aclose(self) -> None:
        for key, run in list(self._runs.items()):
            await self._end(key, run)
        if self._ending:
            await asyncio.wait(set(self._ending))

    async def _start(self, launch: Launch) -> _Run:
        self._loop = asyncio.get_running_loop()
        try:
            proc = await asyncio.create_subprocess_exec(
                *launch.argv, env=launch.env, cwd=launch.cwd,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True)  # its own process group, so ending reaches children
        except BaseException:
            if launch.cleanup is not None:
                await launch.cleanup()
            raise
        run = _Run(proc, launch)
        assert proc.stdout is not None and proc.stderr is not None
        run.readers = [asyncio.create_task(_lines(proc.stdout, run.add, run)),
                       asyncio.create_task(_lines(proc.stderr, lambda line: run.stderr.append(line[:500])))]
        return run

    @staticmethod
    async def _batch(run: _Run) -> None:
        """Until it printed something, then until it was quiet for BATCH_S (or the firing
        is full); or until its stdout ended."""
        while not run.lines and not run.closed:
            await run.printed.wait()
            if not run.lines:
                run.printed.clear()
        while run.lines and not run.closed and run.size < MAX_CHARS:
            run.printed.clear()
            try:
                await asyncio.wait_for(run.printed.wait(), BATCH_S)
            except TimeoutError:
                return

    def _release(self, key: tuple[str, str, str], run: _Run) -> None:
        """From a worker thread: the watch ended before the firing was delivered."""
        run.released = True
        if self._loop is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._end(key, run)))

    async def _end(self, key: tuple[str, str, str], run: _Run) -> None:
        """Ends it once, however many ask; one under way is finished even when its caller
        is cancelled, and closing waits for it."""
        if self._runs.get(key) is run:
            del self._runs[key]
        if run.ending is None:
            run.ending = asyncio.ensure_future(self._stop(run))
            self._ending.add(run.ending)
            run.ending.add_done_callback(self._ending.discard)
        await asyncio.shield(run.ending)

    async def _stop(self, run: _Run) -> None:
        await self._terminate(run.proc)
        for reader in run.readers:
            reader.cancel()
        await asyncio.gather(*run.readers, return_exceptions=True)
        if run.launch.cleanup is not None:
            await run.launch.cleanup()


async def _lines(stream: asyncio.StreamReader, add: Callable[[str], None],
                 run: _Run | None = None) -> None:
    """Each line of `stream` to `add`; at its end, `run` is told (stdout's)."""
    partial = b""
    try:
        while chunk := await stream.read(_CHUNK):
            *complete, partial = (partial + chunk).split(b"\n")
            for line in complete:
                add(line.decode("utf-8", "replace").rstrip("\r"))
            if len(partial) > MAX_CHARS:  # a line that never ends: give what there is
                add(partial.decode("utf-8", "replace"))
                partial = b""
        if partial:
            add(partial.decode("utf-8", "replace"))
    finally:
        if run is not None:
            run.closed = True
            run.printed.set()
