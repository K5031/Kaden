"""A frontend for another program instead of a person: `kaden --headless`.

The program drives Kaden with JSON-RPC 2.0, one message per line, on Kaden's stdin and
stdout. Each request is a RuntimeAPI command of the same name (REQUESTS); every runtime
event comes out as an `event` notification with its `seq`. API values are JSON objects
with their class name under "type"; enums are their values. What waits on the program
(PromptOpened: a permission, a question, a plan, a proposal) goes out as an event and is
answered with respond. A refusal is an error whose data names the exception ("type") and,
for a RuntimeStateError, why ("reason", an api.Refusal). Closing stdin quits. Nothing else
is written to stdout: the process's own stdout is pointed at stderr, and its stdin at
/dev/null, so no library or subprocess can write to or read from the channel.

With `--subagents` it hosts sub-sessions (kaden.frontends.sessions) as the desktop app
does, unattended: nothing here can show them, so their children run with `--unattended`,
which declares no interactive permissions, and what they spend is charged to the call
that waits on them. Continuous runs this way (kaden.frontends.life).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import os
import sys
from collections.abc import AsyncIterator, Sequence
from typing import IO, Any

from kaden.api import (
    DISPLAYS,
    Frontend,
    FrontendInfo,
    InstancePaths,
    Refusal,
    RuntimeAPI,
    RuntimeSnapshot,
    RuntimeStateError,
    StartOptions,
    Tools,
)
from kaden.frontends.sessions import SubSessions, user_words
from kaden.frontends.wire import COMMANDS, command_args, to_json

logger = logging.getLogger(__name__)

PARSE_ERROR, INVALID_REQUEST, NO_METHOD, INVALID_PARAMS = -32700, -32600, -32601, -32602
REFUSED = -32000  # the runtime refused: RuntimeStateError, ValueError, KeyError, ...
_LINE_LIMIT = 16 * 1024 * 1024


# Requests are RuntimeAPI's commands by name; restart() is the spawner's, not the channel's.
REQUESTS: frozenset[str] = COMMANDS - {"restart"}


def _args(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """The command's arguments; TypeError, AttributeError or ValueError (a value no enum
    has) when the params do not fit."""
    if method == "start" and "options" not in params:
        params = {"options": params}  # start's options may come as the request's params
    return command_args(method, params)


async def _call(runtime: RuntimeAPI, method: str, args: dict[str, Any]) -> Any:
    result = getattr(runtime, method)(**args)
    return await result if inspect.isawaitable(result) else result


def factory(options: dict[str, Any], paths: InstancePaths | None) -> HeadlessFrontend:
    """Options: start, conversation_id, model (as for every frontend); subagents (host
    unattended sub-sessions; needs paths), unattended (no interactive permissions),
    shows (what the program driving it shows of tool calls: DISPLAYS, comma-separated)."""
    start = None
    if options.get("start"):
        start = StartOptions(conversation_id=options.get("conversation_id"),
                             model=options.get("model"))
    sessions = None
    if options.get("subagents"):
        if paths is None:
            raise ValueError("subagents need the instance's data folder")
        sessions = SubSessions(paths.data_dir, unattended=True,
                               config_file=paths.config_file)
    shows = tuple(d.strip() for d in str(options.get("shows", "")).split(",") if d.strip())
    if unknown := set(shows) - set(DISPLAYS):
        raise ValueError(f"--shows: no such display: {', '.join(sorted(unknown))} "
                         f"(one of {', '.join(DISPLAYS)})")
    return HeadlessFrontend(start=start, sessions=sessions,
                            unattended=bool(options.get("unattended")), shows=shows)


factory.display_name = "Headless (for programs)"  # type: ignore[attr-defined]
factory.kind = "terminal"  # type: ignore[attr-defined]


class HeadlessFrontend(Frontend):
    def __init__(self, *, start: StartOptions | None = None, stdin: IO[bytes] | None = None,
                 stdout: IO[bytes] | None = None, sessions: SubSessions | None = None,
                 unattended: bool = False, shows: tuple[str, ...] = ()) -> None:
        self.start = start
        self.sessions, self.unattended, self.shows = sessions, unattended, shows
        self._stdin, self._stdout = stdin, stdout
        self._write_lock = asyncio.Lock()
        self._writer: asyncio.StreamWriter | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def info(self) -> FrontendInfo:
        return FrontendInfo("headless", interactive_permissions=not self.unattended,
                            shows=self.shows)

    def tools(self) -> Sequence[Tools]:
        return [self.sessions] if self.sessions is not None else []

    async def run(self, runtime: RuntimeAPI) -> None:
        if (sessions := self.sessions) is not None:  # what of its runtime they follow
            sessions.list_models = runtime.list_models
            sessions.current_model = lambda: _own_model(runtime.snapshot())
            sessions.user_words = user_words(runtime)
            sessions.day_left = lambda: runtime.snapshot().usage.budget_remaining.get(
                "max_cost_usd_per_day")
        stdin, stdout = self._stdin, self._stdout
        if stdin is None or stdout is None:
            stdin, stdout = _claim_stdio()
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=_LINE_LIMIT)
        stdin_transport, _ = await loop.connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), stdin)
        transport, protocol = await loop.connect_write_pipe(
            asyncio.streams.FlowControlMixin, stdout)
        self._writer = asyncio.StreamWriter(transport, protocol, None, loop)
        events = asyncio.create_task(self._forward(runtime))
        try:
            if await self._open(runtime):
                await self._serve(runtime, reader)
        finally:
            for task in (events, *self._tasks):
                task.cancel()
            await asyncio.gather(events, *self._tasks, return_exceptions=True)
            stdin_transport.close()
            transport.close()

    async def _open(self, runtime: RuntimeAPI) -> bool:
        """Start as the launch options say; False when the unit cannot run (said on
        stderr), which quits."""
        if self.start is None:
            return True
        try:
            await runtime.start(self.start)
        except Exception as e:  # noqa: BLE001 - reported to the spawner, then quit
            print(f"kaden: {e}", file=sys.stderr)
            return False
        return True

    async def _forward(self, runtime: RuntimeAPI) -> None:
        async for envelope in runtime.events():
            await self._send({"jsonrpc": "2.0", "method": "event",
                              "params": {"seq": envelope.seq,
                                         "event": to_json(envelope.event)}})

    async def _serve(self, runtime: RuntimeAPI, reader: asyncio.StreamReader) -> None:
        async for line in self._lines(reader):
            if not line.strip():
                continue
            task = asyncio.create_task(self._handle(runtime, line))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        if self._tasks:  # answer what was asked before stdin closed
            await asyncio.wait(self._tasks)

    async def _lines(self, reader: asyncio.StreamReader) -> AsyncIterator[bytes]:
        """Each line until stdin closes; a line over the limit is answered with an error
        and dropped to its end."""
        dropping = False
        while True:
            try:
                line = await reader.readuntil(b"\n")
            except asyncio.IncompleteReadError as e:  # stdin closed
                if e.partial and not dropping:
                    yield e.partial
                return
            except asyncio.LimitOverrunError as e:
                await reader.readexactly(e.consumed)
                if not dropping:
                    dropping = True
                    await self._error(None, INVALID_REQUEST,
                                      f"a message longer than {_LINE_LIMIT} bytes")
                continue
            if dropping:  # the end of the line dropped
                dropping = False
            else:
                yield line

    async def _handle(self, runtime: RuntimeAPI, line: bytes) -> None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError as e:
            await self._error(None, PARSE_ERROR, f"invalid JSON: {e}")
            return
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            await self._error(None, INVALID_REQUEST, "expected a JSON-RPC request object")
            return
        request_id, method = message.get("id"), message["method"]
        params = message.get("params") or {}
        if method not in REQUESTS:
            await self._error(request_id, NO_METHOD, f"unknown method {method!r}")
            return
        if not isinstance(params, dict):
            await self._error(request_id, INVALID_PARAMS, "params must be an object")
            return
        try:
            args = _args(method, dict(params))
        except (TypeError, AttributeError, ValueError) as e:
            await self._error(request_id, INVALID_PARAMS, str(e))
            return
        try:
            result = await _call(runtime, method, args)
        except RuntimeStateError as e:
            await self._error(request_id, REFUSED, str(e), "RuntimeStateError", e.reason)
            return
        except (ValueError, KeyError, NotImplementedError) as e:
            message_text = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            await self._error(request_id, REFUSED, str(message_text) or type(e).__name__,
                              type(e).__name__)
            return
        except Exception as e:  # every request gets an answer
            logger.exception("headless request %s failed", method)
            await self._error(request_id, REFUSED, f"{type(e).__name__}: {e}",
                              type(e).__name__)
            return
        if request_id is not None:
            await self._send({"jsonrpc": "2.0", "id": request_id, "result": to_json(result)})

    async def _error(self, request_id: Any, code: int, message: str,
                     kind: str | None = None, reason: Refusal | None = None) -> None:
        error: dict[str, Any] = {"code": code, "message": message}
        if kind is not None:
            error["data"] = {"type": kind}
        if reason is not None:
            error["data"]["reason"] = reason.value
        await self._send({"jsonrpc": "2.0", "id": request_id, "error": error})

    async def _send(self, message: dict[str, Any]) -> None:
        assert self._writer is not None
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode()
        async with self._write_lock:
            with contextlib.suppress(ConnectionError):
                self._writer.write(data)
                await self._writer.drain()


def _own_model(snapshot: RuntimeSnapshot) -> str | None:
    """The model a subagent runs on by default: a life's own (Duty.model, its cheaper one),
    else the conversation's."""
    conversation = snapshot.conversation
    duty = conversation.duty if conversation is not None else None
    return (duty.model if duty is not None else None) or snapshot.model


def _claim_stdio() -> tuple[IO[bytes], IO[bytes]]:
    """The process's stdin and stdout for the channel alone: fd 0 then reads /dev/null and
    fd 1 writes to stderr, so nothing else in the process can touch the channel."""
    channel_in, channel_out = os.dup(0), os.dup(1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(channel_in, "rb", buffering=0), os.fdopen(channel_out, "wb", buffering=0)
