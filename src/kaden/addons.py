"""Add-ons: optional parts of Kaden whose dependencies are heavy (a voice on the GPU, a web
engine), each a Python extra of Kaden's. They are installed and removed by running uv
again with the extras changed: uv makes Kaden's environment match, so what an add-on
brought goes with it. Shown under the name of what they give (a tool's, a voice
provider's), never their packages'. See .agents/notes/implemented/2026-11-30-add-ons.md."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

# Set when the next start needs a new process: an add-on was installed or removed (what
# changed in Kaden's environment is what it loads), or the next window frontend sets Qt up
# its own way (frontends/loop.prepare). The launcher starts Kaden again once the app has
# closed.
relaunch = False
RECEIPT = "uv-receipt.toml"  # where uv keeps how a tool was installed, beside its packages
BASE = "desktop"  # the extra the app needs, when no other one brings it


@dataclass(frozen=True)
class AddOn:
    name: str  # as shown: its tool's, or what the app already calls it
    description: str  # what it gives, in a line
    extra: str  # of Kaden's, in pyproject.toml
    size: str  # about what it downloads, as shown
    probe: str  # a module there only with it
    python: tuple[int, int] = (3, 12)  # the least Python its packages install on


ADDONS = (
    AddOn("Chatterbox", "A natural voice, and voices copied from recordings. Needs an "
          "NVIDIA GPU.", "voice-gpu", "about 3 GB", "chatterbox", python=(3, 14)),
    AddOn("Board", "A board Ambient writes on to explain things, formulas typeset.",
          "board", "about 120 MB", "PySide6.QtWebEngineWidgets"),
)


def unfit(addon: AddOn, python: tuple[int, int] | None = None) -> bool:
    """Whether Kaden's Python (`python`, this one by default) is too old for it: uv would
    install nothing of it."""
    return (python or (sys.version_info.major, sys.version_info.minor)) < addon.python


def installed(addon: AddOn) -> bool:
    """Whether its packages are in Kaden's environment. Does not import them."""
    try:
        return find_spec(addon.probe) is not None
    except (ImportError, ValueError):
        return False


@dataclass(frozen=True)
class UvTool:
    """Kaden installed by `uv tool install --editable` from a checkout (`editable`), as its
    receipt says, with `extras`, on `python`."""

    extras: frozenset[str]
    editable: str
    python: str | None


def found(prefix: Path | None = None) -> UvTool | None:
    """How Kaden's environment (`prefix`, this one's by default) was installed, when uv
    installed it as a tool; None otherwise (pip, a packaged app): add-ons are then not
    installed from Kaden. Also None for what Kaden could not install again as it was:
    from elsewhere than a checkout (a git URL, a built wheel: only a checkout's path is
    given to uv again), with more than Kaden (`--with`), or with options, constraints or
    overrides. Blocks."""
    receipt = (prefix or Path(sys.prefix)) / RECEIPT
    try:
        tool = tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"]
        [kaden] = tool["requirements"]
    except (OSError, KeyError, ValueError, tomllib.TOMLDecodeError):
        return None
    plain = {"requirements", "python", "entrypoints"}
    if (kaden.get("name") != "kaden" or not kaden.get("editable") or set(tool) - plain
            or set(kaden) - {"name", "extras", "editable"}):
        return None
    return UvTool(frozenset(kaden.get("extras", ())), kaden["editable"], tool.get("python"))


def uv() -> str:
    """uv's program: on PATH, or where it installs itself, which a desktop session's PATH
    may not include (Kaden started from the app menu)."""
    home = Path(os.environ.get("HOME", Path.home()))
    for found_at in (shutil.which("uv"), home / ".local" / "bin" / "uv",
                     home / ".cargo" / "bin" / "uv"):
        if found_at is not None and os.access(found_at, os.X_OK):
            return str(found_at)
    return "uv"


def command(tool: UvTool, *, add: AddOn | None = None,
            remove: AddOn | None = None) -> list[str]:
    """The uv command that installs Kaden again as it was, with `add`'s extra or
    without `remove`'s."""
    extras = set(tool.extras)
    if add is not None:
        extras.add(add.extra)
    if remove is not None:
        extras.discard(remove.extra)
    wanted = ",".join(sorted(extras | {BASE}))  # the app's own, whatever else goes
    argv = [uv(), "tool", "install"]
    if tool.python:
        argv += ["--python", tool.python]
    return [*argv, "--editable", f"{tool.editable}[{wanted}]"]


async def run(argv: list[str], line: Callable[[str], None]) -> int:
    """Run `argv`, each line it writes given to `line` as it comes; its exit code.
    Cancelled, it is stopped (uv leaves the environment as it was)."""
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    assert process.stdout is not None
    try:
        async for raw in process.stdout:
            if text := raw.decode(errors="replace").strip():
                line(text)
        return await process.wait()
    except asyncio.CancelledError:
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        await process.wait()
        raise
