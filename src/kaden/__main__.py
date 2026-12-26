"""Start Kaden: kaden [options] (or python -m kaden).

Builds one instance from an InstanceConfig. A TOML config file (--config, else
<data dir>/config.toml) names the modules and the per-instance runtime settings (model,
maintenance model, permissions, budget, system prompt); the settings saved from the app
(<data dir>/settings.toml) and then command-line flags override it. Anything they leave out
is a default: SQLite Memory, the Anthropic Core, shell/file Tools rooted at the current
directory, Air (the window frontend) and no budget. --show-config prints the result.

kaden opens Air (or the saved window frontend, such as the desktop app) as a process of its own and
returns; it needs a display. A saved frontend that is a terminal's runs here, and
--headless runs Kaden with no interface, for another program to drive
(docs/headless.md).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import pkgutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import tomli_w

from kaden.api import MODULE_KINDS, Budget, McpServer, PermissionPolicy, PermissionRule, read_key
from kaden.runtime import (
    InstanceConfig,
    ModuleLoadError,
    ModuleSpec,
    ModuleState,
    Restart,
    RuntimeConfig,
    hooks,
    run_instance,
)
from kaden.runtime.config import BASE_PROMPT, IDLE_COMPACTION
from kaden.runtime.modules import (
    LABELS,
    MCP_FACTORY,
    TERMINAL,
    WINDOW,
    declared_settings,
    find,
    has_display,
    mcp_key,
    takes,
    targets,
    tool_values,
    work_folder_option,
)
from kaden.runtime.settings import (
    BUDGET_INTS,
    BUDGET_NUMBERS,
    SETTINGS_FILE,
    bad_limit,
)

logger = logging.getLogger(__name__)

DEFAULT_DATA_DIR = Path("~/.kaden")
CONFIG_FILE = "config.toml"
APP_LOG = "desktop.log"  # the desktop app's error output, from its last start by `kaden`
START_WAIT_S = 30.0  # how long `kaden` waits for the app to be up before leaving it be
START_POLL_S = 0.1
START_LINES = 15  # of the app's last words shown when it did not start
DEFAULT_FACTORIES = {
    "core": "kaden.core.anthropic:factory",
    "memory": "kaden.memory.sqlite:factory",
    "tools": "kaden.tools.shell_files:factory",
    "frontend": "kaden.frontends.air:factory",
}
RUNTIME_KEYS = ("model", "maintenance_model", "permissions", "budget", "system_prompt",
                "system_prompt_file", "base_prompt", "compact_window", "idle_compaction")
MIN_COMPACT_WINDOW = 100_000  # Claude Code's floor for its auto-compact window
SECRET_WORDS = ("key", "token", "secret", "password")
# The frontend each launcher falls back to: its own kind's built-in one.
LAUNCHER_FRONTENDS = {WINDOW: "air"}
# Where Kaden's own frontends are: its windows say when they are up (frontends/single.py).
OWN_PACKAGE = "kaden.frontends."
# Not an installed frontend: a person never chooses it in Settings; --headless runs it.
HEADLESS_FACTORY = "kaden.frontends.headless:factory"
SAVED_KEYS = ("modules", "model", "maintenance_model", "permissions",
              "system_prompt", "base_prompt", "compact_window", "idle_compaction", "work_folder", "budget", "mcp_servers", "always_allow",
              "never_allow", "tool_settings")


def read_config(path: Path, *, required: bool,
                sections: Sequence[str] | None = None) -> dict[str, Any]:
    """The TOML file's top level; with `sections`, those are the only keys allowed."""
    try:
        data = tomllib.loads(path.read_text())
    except FileNotFoundError:
        if required:
            raise SystemExit(f"config file {path} not found") from None
        return {}
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{path}: invalid TOML: {e}") from None
    for name in data:
        if sections is not None:
            if name not in sections:
                raise SystemExit(f"{path}: unknown key {name!r}; known: {', '.join(sections)}")
        elif name not in (*DEFAULT_FACTORIES, "runtime", "hooks"):
            raise SystemExit(f"{path}: unknown section {name!r}; "
                             f"known: {', '.join(DEFAULT_FACTORIES)}, runtime, hooks")
    return data


def table(path: Path, data: dict[str, Any], name: str, keys: Sequence[str]) -> dict[str, Any]:
    value = data.get(name.rpartition(".")[2], {})
    if not isinstance(value, dict):
        raise SystemExit(f"{path}: [{name}] must be a table")
    for key in value:
        if key not in keys:
            raise SystemExit(f"{path}: unknown key {key!r} in [{name}]")
    return value


def load_modules(path: Path, data: dict[str, Any]) -> dict[str, ModuleSpec]:
    """One table per module with optional `factory` and `options`. A module the file
    leaves out gets its default factory."""
    specs = {}
    for name, default in DEFAULT_FACTORIES.items():
        section = table(path, data, name, ("factory", "options"))
        factory, options = section.get("factory", default), section.get("options", {})
        if not isinstance(factory, str):
            raise SystemExit(f"{path}: [{name}] factory must be a string")
        if not isinstance(options, dict):
            raise SystemExit(f"{path}: [{name}] options must be a table")
        specs[name] = ModuleSpec(factory, options)
    return specs


def load_runtime(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    """RuntimeConfig fields from [runtime]: model, maintenance_model, permissions, budget,
    compact_window, idle_compaction, base_prompt (Kaden's part of the system prompt, which Continuous
    replaces), and system_prompt, the user's instructions after it (inline, or
    system_prompt_file relative to the config file)."""
    section = table(path, data, "runtime", RUNTIME_KEYS)
    settings: dict[str, Any] = {}
    for key in ("model", "maintenance_model", "system_prompt", "system_prompt_file",
                "base_prompt"):
        if key in section and not isinstance(section[key], str):
            raise SystemExit(f"{path}: [runtime] {key} must be a string")
    for key in ("model", "maintenance_model"):
        if key in section:
            settings[key] = section[key]
    if "system_prompt" in section and "system_prompt_file" in section:
        raise SystemExit(f"{path}: [runtime] set system_prompt or system_prompt_file, not both")
    if "system_prompt_file" in section:
        prompt_path = path.parent / Path(section["system_prompt_file"]).expanduser()
        try:
            settings["system_prompt"] = prompt_path.read_text()
        except FileNotFoundError:
            raise SystemExit(f"{path}: [runtime] system_prompt_file {prompt_path}: not found"
                             ) from None
    elif "system_prompt" in section:
        settings["system_prompt"] = section["system_prompt"]
    if "base_prompt" in section:
        if not section["base_prompt"].strip():
            raise SystemExit(f"{path}: [runtime] base_prompt must not be empty")
        settings["base_prompt"] = section["base_prompt"]
    if "permissions" in section:
        try:
            settings["permissions"] = PermissionPolicy(section["permissions"])
        except ValueError:
            raise SystemExit(f"{path}: [runtime] permissions must be one of "
                             f"{', '.join(PermissionPolicy)}") from None
    if "compact_window" in section:
        window = section["compact_window"]
        if type(window) is not int or window < MIN_COMPACT_WINDOW:
            raise SystemExit(f"{path}: [runtime] compact_window must be a number of tokens, "
                             f"at least {MIN_COMPACT_WINDOW}")
        settings["compact_window"] = window
    if "idle_compaction" in section:
        tokens = section["idle_compaction"]
        if type(tokens) is not int or (tokens != 0 and tokens < MIN_COMPACT_WINDOW):
            raise SystemExit(f"{path}: [runtime] idle_compaction must be 0 (off) or a number "
                             f"of tokens, at least {MIN_COMPACT_WINDOW}")
        settings["idle_compaction"] = tokens
    budget = table(path, section, "runtime.budget", (*BUDGET_INTS, *BUDGET_NUMBERS))
    for key, value in budget.items():
        if (wrong := bad_limit(key, value)) is not None:
            raise SystemExit(f"{path}: [runtime.budget] {wrong}")
    if "budget" in section:  # an empty table is no limits, over what it overrides
        settings["budget"] = Budget(**budget)
    return settings


def redact(options: Any) -> Any:
    """Options with string values under secret-sounding keys replaced."""
    if not isinstance(options, dict):
        return options
    return {k: "<redacted>" if isinstance(v, str) and any(w in k.lower() for w in SECRET_WORDS)
            else redact(v) for k, v in options.items()}


def show_config(config: InstanceConfig, path: Path) -> str:
    """The effective config as TOML that loads back to the same instance."""
    found = "" if path.is_file() else " (not found, defaults only)"
    header = ["# Effective Kaden config", f"# data dir: {config.runtime.data_dir}",
              f"# config file: {path}{found}"]
    if (saved := config.runtime.data_dir / SETTINGS_FILE).is_file():
        header.append(f"# saved settings applied on top: {saved}")
    data: dict[str, Any] = {
        name: {"factory": spec.factory, "options": redact(dict(spec.options))}
        for name, spec in (("core", config.core), ("memory", config.memory),
                           ("tools", config.tools), ("frontend", config.frontend))
    }
    runtime = config.runtime
    section: dict[str, Any] = {}
    for key, unset in (("model", "the first model the Core lists"),
                       ("maintenance_model", "the main model")):
        if (value := getattr(runtime, key)) is None:
            header.append(f"# {key}: not set, {unset}")
        else:
            section[key] = value
    section["permissions"] = runtime.permissions.value
    if runtime.system_prompt:
        section["system_prompt"] = runtime.system_prompt
    if runtime.base_prompt != BASE_PROMPT:
        section["base_prompt"] = runtime.base_prompt
    if runtime.compact_window is not None:
        section["compact_window"] = runtime.compact_window
    if runtime.idle_compaction != IDLE_COMPACTION:
        section["idle_compaction"] = runtime.idle_compaction
    if budget := {k: v for k, v in asdict(runtime.budget).items() if v is not None}:
        section["budget"] = budget
    data["runtime"] = section
    return "\n".join(header) + "\n\n" + tomli_w.dumps(data, multiline_strings=True)


@dataclass(frozen=True, slots=True)
class Launch:
    """What a launcher was started with: each sets the fields it has flags for."""

    data_dir: Path
    config: Path | None = None
    conversation: str | None = None
    model: str | None = None
    maintenance_model: str | None = None
    permissions: str | None = None
    headless: bool = False
    subagents: bool = False
    unattended: bool = False
    shows: str = ""
    show_config: bool = False


def parse_args(argv: Sequence[str] | None = None) -> Launch:
    parser = argparse.ArgumentParser(prog="kaden", description=__doc__)
    parser.add_argument("--data-dir", type=Path,
                        default=Path(os.environ.get("KADEN_DATA_DIR", DEFAULT_DATA_DIR)),
                        help="instance data directory (default: $KADEN_DATA_DIR or ~/.kaden)")
    parser.add_argument("--config", type=Path,
                        help=f"config file (default: <data dir>/{CONFIG_FILE})")
    parser.add_argument("--conversation",
                        help="start right away in this conversation (default: ask)")
    parser.add_argument("--model", help="model id (default: the first the Core lists)")
    parser.add_argument("--maintenance-model", help="cheaper model for memory maintenance")
    parser.add_argument("--permissions", choices=[p.value for p in PermissionPolicy],
                        help="tool permission policy (default: auto)")
    parser.add_argument("--headless", action="store_true",
                        help="be driven by another program: JSON-RPC on stdin and stdout")
    parser.add_argument("--subagents", action="store_true",
                        help="with --headless: offer the Agent tool; its subagents run "
                             "unattended")
    parser.add_argument("--unattended", action="store_true",
                        help="with --headless: nobody answers prompts; what would ask is "
                             "refused or goes unanswered")
    parser.add_argument("--shows", default="",
                        help="with --headless: what the program driving it shows of tool "
                             "calls, comma-separated (expression, board); tools shown "
                             "elsewhere are not offered")
    parser.add_argument("--show-config", action="store_true",
                        help="print the effective config as TOML and exit")
    return Launch(**vars(parser.parse_args(argv)))


def start_options(args: Launch) -> dict[str, Any] | None:
    """Frontend options that start right away, or None to let the frontend ask."""
    if args.conversation is None:
        return None
    return {"start": True, "conversation_id": args.conversation}


def config_path(args: Launch) -> Path:
    if args.config:
        return args.config.expanduser()
    return args.data_dir.expanduser() / CONFIG_FILE


def read_saved(path: Path) -> dict[str, Any]:
    """Settings saved by RuntimeAPI.update_settings, validated like [runtime]. A model of
    "" is the Core's first, a maintenance model of "" the main model."""
    data = read_config(path, required=False, sections=SAVED_KEYS)
    if not isinstance(data.get("work_folder", ""), str):
        raise SystemExit(f"{path}: work_folder must be a string")
    modules = data.get("modules", {})
    if not isinstance(modules, dict) or not all(
            kind in MODULE_KINDS and isinstance(v, str) for kind, v in modules.items()):
        raise SystemExit(f"{path}: [modules] maps {', '.join(MODULE_KINDS)} to module ids")
    servers = data.get("mcp_servers", [])
    try:
        servers = tuple(McpServer(s["name"], s.get("command"), s.get("url"),
                                  dict.fromkeys(s.get("env", []), "")) for s in servers)
    except (TypeError, KeyError, AttributeError):
        raise SystemExit(f"{path}: each [[mcp_servers]] has a name, a command or url, and "
                         "env, a list of variable names") from None
    rules = []
    for key, allow in (("always_allow", True), ("never_allow", False)):
        texts = data.get(key, [])
        if not isinstance(texts, list) or not all(isinstance(t, str) and t.strip()
                                                  for t in texts):
            raise SystemExit(f"{path}: {key} is a list of rules, such as \"shell: git status\"")
        rules += [PermissionRule.parse(text, allow=allow) for text in texts]
    if not isinstance(data.get("tool_settings", {}), dict):
        raise SystemExit(f"{path}: [tool_settings] must be a table")
    runtime = {k: v for k, v in data.items()
               if k not in ("modules", "work_folder", "mcp_servers", "always_allow",
                            "never_allow", "tool_settings")}
    cleared = [k for k in ("model", "maintenance_model") if runtime.get(k) == ""]
    for key in cleared:
        del runtime[key]
    saved = load_runtime(path, {"runtime": runtime})
    saved.update(dict.fromkeys(cleared))
    if modules:
        saved["modules"] = modules
    if "work_folder" in data:
        saved["work_folder"] = data["work_folder"]
    saved["mcp_servers"] = servers
    saved["permission_rules"] = tuple(rules)
    saved["tool_settings"] = data.get("tool_settings", {})
    return saved


def module_id(kind: str, spec: ModuleSpec) -> str | None:
    """The id of the installed module whose factory `spec` names; None for any other."""
    return next((i for i, target in targets(kind).items() if target == spec.factory), None)


def choose_frontend(chosen: str | None, configured: ModuleSpec, launcher: str
                    ) -> tuple[str | None, ModuleSpec]:
    """The frontend this launcher runs: the chosen one if it is installed and of the
    launcher's kind, else the launcher's own."""
    if chosen is None and module_id("frontend", configured) is None:
        return None, configured  # an import path from config.toml
    info = find("frontend", chosen)
    if info is None or info.kind != launcher:
        if (own := LAUNCHER_FRONTENDS.get(launcher)) is None:
            raise SystemExit(f"kaden: no {launcher} interface is installed to run "
                             f"{chosen or 'Kaden'} in; --headless runs it for a program")
        return own, ModuleSpec(targets("frontend")[own])
    return info.id, (configured if info.factory == configured.factory
                     else ModuleSpec(info.factory))


def load_config(args: Launch, *, launcher: str = WINDOW,
                restart: Restart | None = None) -> InstanceConfig:
    """config.toml, then the saved settings, then command-line flags, each overriding.
    The Tools root defaults to the current directory. After a
    `restart` its frontend and conversation replace the command-line start options."""
    data_dir = args.data_dir.expanduser()
    path = config_path(args)
    data = read_config(path, required=args.config is not None)
    modules = load_modules(path, data)
    runtime = load_runtime(path, data)
    try:
        runtime["hooks"] = hooks.parse(data.get("hooks", []), str(path))
    except ValueError as e:
        raise SystemExit(str(e)) from None
    saved = read_saved(data_dir / SETTINGS_FILE)
    chosen = {kind: module_id(kind, spec) for kind, spec in modules.items()}
    chosen.update(saved.pop("modules", {}))
    running: dict[str, str | None] = {}
    problems = []
    for kind in ("core", "memory", "tools"):
        running[kind] = module_id(kind, modules[kind])
        if chosen[kind] == running[kind]:
            continue
        if (target := targets(kind).get(chosen[kind] or "")) is None:
            problems.append(f"the {LABELS[kind]} module {chosen[kind]!r} is not installed; "
                            "choose another one in Settings")
            continue
        modules[kind], running[kind] = ModuleSpec(target), chosen[kind]
    want = restart.frontend if restart is not None else chosen["frontend"]
    if args.headless:
        flags: dict[str, Any] = {k: True for k in ("subagents", "unattended")
                                 if getattr(args, k)}
        if args.shows:
            flags["shows"] = args.shows
        running["frontend"], modules["frontend"] = None, ModuleSpec(HEADLESS_FACTORY, flags)
    else:
        running["frontend"], modules["frontend"] = choose_frontend(want, modules["frontend"],
                                                                   launcher)

    tools = modules["tools"]
    # The work folder: the option the Tools factory names (work_folder_option), the
    # folder Kaden was started in until the user chooses another.
    folder_option = work_folder_option(tools.factory)
    if folder_option is not None:
        folder = saved.get("work_folder") or tools.options.get(folder_option) or str(Path.cwd())
        tools = ModuleSpec(tools.factory, {**tools.options, folder_option: folder})
    saved.pop("work_folder", None)
    declared = declared_settings(tools.factory)
    values = tool_values(declared, saved.pop("tool_settings"))
    if values:
        tools = ModuleSpec(tools.factory, {**tools.options, **values})
    # config.toml's value of a declared setting is checked as a saved one is.
    refused = {t.name for t in declared
               if t.name in tools.options and not takes(t, tools.options[t.name])}
    if refused:
        logger.warning("config.toml: %s not taken by the tools' settings; defaults used",
                       ", ".join(sorted(refused)))
        tools = ModuleSpec(tools.factory,
                           {k: v for k, v in tools.options.items() if k not in refused})
    modules["tools"] = tools
    servers = saved.pop("mcp_servers")
    extra = (ModuleSpec(MCP_FACTORY, {"servers": [mcp_options(s) for s in servers]}),
             ) if servers else ()
    runtime.update(saved)
    for key in ("model", "maintenance_model"):
        if getattr(args, key):
            runtime[key] = getattr(args, key)
    if args.permissions:
        runtime["permissions"] = PermissionPolicy(args.permissions)
    if restart is not None:
        start = ({"start": True, "conversation_id": restart.conversation_id}
                 if restart.conversation_id is not None else None)
    else:
        start = start_options(args)
    if start is not None:
        frontend = modules["frontend"]
        modules["frontend"] = ModuleSpec(frontend.factory, {**frontend.options, **start})
    state = ModuleState(running=running, chosen=chosen, work_folder=(tools.options.get(folder_option)
                                     if folder_option is not None else None),
                        mcp_servers=servers, tool_settings=declared, tool_values=values,
                        tools_given=tool_values(declared, dict(tools.options)))
    return InstanceConfig(
        runtime=RuntimeConfig(data_dir=data_dir, modules=state, **runtime),
        startup_error="; ".join(problems) or None,
        extra_tools=extra,
        config_file=path,
        **modules,
    )


def mcp_options(server: McpServer) -> dict[str, Any]:
    """A server as the MCP Tools module takes it, its variables read from the keychain."""
    target = {"command": server.command} if server.command else {"url": server.url}
    env = {v: value for v in server.env if (value := read_key(mcp_key(server.name, v)))}
    return {"name": server.name, **target, "env": env}


type EventLoop = Callable[[Coroutine[Any, Any, Any]], Any]


def frontend_loop(spec: ModuleSpec) -> EventLoop:
    """How a frontend runs: its factory's event_loop, else asyncio.run. Imports the factory
    without calling it."""
    return getattr(pkgutil.resolve_name(spec.factory), "event_loop", asyncio.run)


async def launch(args: Launch, launcher: str, config: InstanceConfig | None = None, *,
                 restart: Restart | None = None,
                 runs_here: Callable[[InstanceConfig], bool] = lambda config: True,
                 ) -> Restart | None:
    """Run instances until the user quits, the first from `config` if given (built for
    `restart`), every other built off the event loop. A Restart is returned for the caller
    when it is to a frontend of another kind, or to one that `runs_here` says needs
    another loop."""
    while True:
        if config is None:  # off the loop: building it reads the keychain, which may block
            config = await asyncio.to_thread(load_config, args, launcher=launcher,
                                             restart=restart)
        if not runs_here(config):
            return restart
        restart = await run_instance(config, fallback=LAUNCHER_FRONTENDS.get(launcher))
        if restart is None or restart.frontend_kind != launcher:
            return restart
        config = None


async def _fail(error: SystemExit) -> None:
    raise error


def run_frontends(args: Launch, launcher: str, config: InstanceConfig | None = None
                  ) -> Restart | None:
    """Run instances, each frontend on the event loop it names, until the user quits or
    a Restart asks for a frontend of the other kind (returned). `config`: the first
    instance's, when the caller has built it already."""
    restart: Restart | None = None
    while True:
        if config is None:
            try:
                config = load_config(args, launcher=launcher, restart=restart)
            except SystemExit as e:
                # A bad config file, before any frontend is chosen: the launcher's own
                # frontend says so on its loop (a window's stderr is unseen).
                if (built_in := LAUNCHER_FRONTENDS.get(launcher)) is not None:
                    frontend_loop(ModuleSpec(targets("frontend")[built_in]))(_fail(e))
                raise
        run = frontend_loop(config.frontend)
        restart = run(launch(args, launcher, config, restart=restart,
                             runs_here=lambda c, run=run: frontend_loop(c.frontend) is run))
        if restart is None or restart.frontend_kind != launcher:
            return restart
        config = None


def window_command(args: Launch, restart: Restart) -> list[str]:
    """The window launcher on the same data directory, config file and conversation, with
    the models and permissions this launch named."""
    command = [sys.executable, "-m", "kaden.window",
               "--data-dir", str(args.data_dir.expanduser())]
    if args.config:
        command += ["--config", str(args.config.expanduser())]
    if restart.conversation_id is not None:
        command += ["--conversation", restart.conversation_id]
    for flag, value in (("--model", args.model), ("--maintenance-model", args.maintenance_model),
                        ("--permissions", args.permissions)):
        if value is not None:
            command += [flag, value]
    return command


def window_name(frontend: str | None) -> str:
    """A window frontend as a sentence names it: its display name."""
    info = find("frontend", frontend)
    return info.name if info is not None and info.kind == WINDOW else "its window"


def own_window(frontend: str | None) -> bool:
    """Whether `frontend` is one of Kaden's own window frontends, which say when they are
    up (frontends/single.py): by where its entry point is, read without importing it, so
    one that cannot be imported is still watched and its error shown."""
    target = targets("frontend").get(frontend or "")
    return target is not None and target.startswith(OWN_PACKAGE)


def hand_over(args: Launch, restart: Restart, *, message: str | None = None) -> None:
    """Start the window frontend detached from this terminal, its error output in APP_LOG,
    and wait until it is up: one that ends with an error first has its last words shown
    here, as nothing else would show them."""
    from kaden.frontends import single

    data_dir = args.data_dir.expanduser()
    data_dir.mkdir(parents=True, exist_ok=True)
    # Kaden's own app says when it is up; with one open already, the new launch only
    # brings it forward, so what counts is whether that launch ended well.
    watched = own_window(restart.frontend)
    open_already = watched and single.listening(data_dir)
    log = data_dir / APP_LOG
    with log.open("ab") as errors:  # appended to: an open app may still write to it
        if not open_already:
            errors.truncate(0)
        process = subprocess.Popen(window_command(args, restart), start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=errors)
    print(message or f"Kaden continues in {window_name(restart.frontend)}.")
    if not watched:
        return
    code = _start_ended(process, None if open_already else data_dir)
    if code:
        words = log.read_text(errors="replace").strip().splitlines()[-START_LINES:]
        print(f"kaden: {window_name(restart.frontend)} did not start (exit status {code}):\n"
              + "\n".join(words) + f"\n(all of it in {log})", file=sys.stderr)
        raise SystemExit(1)


def _start_ended(process: subprocess.Popen[bytes], data_dir: Path | None) -> int | None:
    """The app's exit status if it ended before it was up (listening for a second launch
    on `data_dir`; None: only its end counts); None once it is up, or still going after
    START_WAIT_S."""
    from kaden.frontends import single

    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        if (code := process.poll()) is not None:
            return code
        if data_dir is not None and single.listening(data_dir):
            return None
        time.sleep(START_POLL_S)
    return None


def runs_in_terminal(config: InstanceConfig) -> bool:
    """Whether the frontend chosen is one that runs in this terminal: an installed
    frontend of that kind, which Kaden itself has none of."""
    info = find("frontend", config.runtime.modules.chosen.get("frontend"))
    return info is not None and info.kind == TERMINAL


def main(argv: Sequence[str] | None = None) -> None:
    """Open Kaden: its window frontend, started apart from this terminal. --headless, and a
    chosen frontend that is a terminal's, run here."""
    args = parse_args(argv)
    config = load_config(args, launcher=TERMINAL if args.headless else WINDOW)
    if args.show_config:
        print(show_config(config, config_path(args)), end="")
        return
    if not args.headless and not runs_in_terminal(config):
        if not has_display():
            print("kaden: there is no display here to open Kaden on. kaden --headless "
                  "runs it for another program.", file=sys.stderr)
            raise SystemExit(1)
        frontend = config.runtime.modules.running["frontend"]
        hand_over(args, Restart(frontend, WINDOW, args.conversation),
                  message=f"Kaden opens in {window_name(frontend)}.")
        return
    try:
        # Built for this launcher only with --headless; a terminal frontend chosen in
        # Settings needs its own.
        restart = run_frontends(args, TERMINAL, config if args.headless else None)
    except ModuleLoadError as e:
        print(f"kaden: {e}", file=sys.stderr)
        raise SystemExit(1) from None
    if restart is not None:
        hand_over(args, restart)


if __name__ == "__main__":
    main()
