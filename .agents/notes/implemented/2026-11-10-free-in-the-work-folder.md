# Agent Note: Free in the work folder

Status: implemented — by default the agent works without asking inside its work folder, which file tools check by path and the shell enforces with a sandbox

## Problem

An agent that asks before each file it writes and each command it runs is tiring to use,
and a task cannot run while the user is away. The natural rule is "do what you like in
your own folder, ask before touching anything else".

The work folder was not a boundary, so that rule could not be offered:

- The file tools accepted any path. A relative path landed in the work folder, an
  absolute one (`~/.ssh/id_rsa`) was read or written as given.
- The shell tool started in the work folder, and its commands reached everything the
  user's account could.

Not asking "inside the work folder" would have meant not asking at all.

## Decision

### A permission level: free in the work folder

`PermissionPolicy.ALLOW_WORKSPACE`, shown as "Work freely in the work folder, ask before
anything else". A tool call that is **confined** runs without asking; every other call
prompts, read-only ones included. The default, `auto`, builds on it: confined calls run the
same way, and the others are reviewed first
([automatic permissions](2026-11-10-auto-permissions.md)).

| Level | Runs without asking |
|---|---|
| `deny` | nothing |
| `ask` | nothing |
| `allow_read_only` | read-only tools, on any path |
| `allow_workspace` | confined calls |
| `auto` (default) | confined calls, and the calls a review allows |

That is also the strictness order used for an inherited ceiling. Loosening to it in a
running instance is confirmed like any loosening.

### Tools say whether a call is confined

Only the Tools module knows its work folder and what a call touches, and the runtime owns
the decision. `Tools.confined(call) -> bool` is optional: the base class returns False, so
a Tools module that does not implement it behaves under `allow_workspace` as under `ask`.
The runtime calls it before the permission decision; an exception counts as False.
The permission prompt's `confined` carries the answer to the frontends, whose prompts say whether
the call stays inside the work folder or can reach outside it.

### File tools: by path

A file call is confined when its path, with symlinks followed, is inside the work folder
(`ShellFilesTools._inside`). The tools' behavior is unchanged: a path outside still works,
after the user allows it.

A sandboxed command, which runs unasked, can create links in the work folder that point
anywhere, and the file tools run outside the sandbox. So a call judged confined, which
`execute` is told (`ToolContext.confined`), opens its file from the work folder down, one
folder at a time, refusing a link at each step (`ShellFilesTools._open`, `O_NOFOLLOW`
with `dir_fd`, the same on Linux and macOS), not only by the path it was given: a link
swapped in after the check is refused. The file tools open regular files only, so a pipe
or a device is refused rather than waited on. `Grep` reads regular files only and skips
links, as ripgrep does by default.

### Shell: a sandbox

The shell tool (`Bash`) takes an argument, `dangerouslyDisableSandbox` (default false).

- **Sandboxed** when the sandbox works: the command runs under
  [bubblewrap](https://github.com/containers/bubblewrap) on Linux or Seatbelt
  (`sandbox-exec`) on macOS, and the call is confined. The tool's description tells the
  model what the sandbox hides.
- **`dangerouslyDisableSandbox: true`**, or no working sandbox: the command runs with the user's rights
  and is not confined, so it prompts.

Inside the sandbox (`shell_files/sandbox.py`; how each system does it is
[A sandbox on each system](2026-11-26-a-sandbox-on-each-system.md)):

| | |
|---|---|
| Work folder | read and write |
| System (`/usr`, `/etc`, ...) | read-only, so installed programs run |
| `/home`, `/root`, the user's home | hidden, except the work folder itself |
| `/tmp` | private and empty: the command's own temporary folder (`TMPDIR`) |
| The login session's services | hidden, so the session bus and its services (the keychain) cannot be reached |
| Local services | their sockets cannot be reached (Docker, the system bus) |
| Environment | as outside, minus variables whose names look like secrets (`KEY`, `TOKEN`, `SECRET`, `PASSW`, `CREDENTIAL`) |
| Processes | only its own |
| Network | as outside |

Whether it works is tested once when the module is built, by running `true` in it, off
the event loop: the program missing, user namespaces disabled, or Kaden itself running
in a sandbox all leave the shell unsandboxed. Stop, cancellation and timeouts act on the
sandbox's process group as they did on the shell's.

### A work folder that cannot be a boundary

When the work folder is `/`, the user's home folder, or contains it, nothing is confined
and every call prompts. A terminal start in `~` is such a folder; the desktop app has the
user choose each chat's folder.

## Alternatives considered

- **Comparing `os.fstat` of the opened file with a `stat` of the path after the open.** A
  command that swaps a folder for a link and back between the two can pass it; opening
  each step with `O_NOFOLLOW` cannot be passed that way.
- **Not asking inside the work folder, without a sandbox.** One line of policy, but shell
  commands cannot be told apart by where they act, so every command would run unasked
  with the user's full rights.
- **Deciding from the command text** (allow `ls`, `cat`, a list of safe commands). Brittle:
  shells have too many ways to reach a file, and a wrong guess runs unasked.
- **Read-only home instead of a hidden one.** Tools installed under the home folder
  (`~/.cargo`, `~/.local/bin`, caches) would keep working, but with the network allowed a
  command could read keys and tokens there and send them anywhere. `dangerouslyDisableSandbox` covers
  the commands that need more.
- **Folders outside the work folder that are read without asking** (a library the
  project is installed with, next to its folder). Built twice and taken out: as a Tools
  option in `config.toml`, which decides ahead of time what every other permission asks
  for when it is needed, and as a tool the agent calls to ask for a folder, which is a
  special case of the question that already exists. A command that needs something
  outside runs with `dangerouslyDisableSandbox`, the user is asked, and may allow it for the
  conversation.
- **No network in the sandbox.** The strongest containment, but it breaks installing
  packages and fetching anything, which agents do constantly.
- **Landlock, or a container (Docker, Podman).** Landlock needs no helper binary but a
  recent kernel and code of our own to drive it; containers need a daemon or an image and
  change what programs are installed. bubblewrap is one small established binary that
  reuses the host system.
- **Making the file tools refuse paths outside the work folder.** Simpler than asking, but
  the user may well want a file elsewhere read or written, with their consent.
- **`confined` as a flag on `ToolSpec`.** A spec is per tool, but whether a file call is
  confined depends on its path, so it is decided per call.
- **A line in Settings when the work folder is too broad or the sandbox is missing.** It
  needs a way for a Tools module to tell frontends about itself. The prompts already say
  that a call can reach outside the work folder; the docs explain why.

## Consequences

- **Hands-off work by default.** In a folder made for it, the agent reads, writes and runs
  commands without a prompt, and still asks before anything outside.
- **A sandbox bug is a security bug.** A mistake in the bubblewrap arguments or the
  Seatbelt profile lets an unasked command out. A test probes the boundary from inside,
  with whichever sandbox the system has: writing outside, listing the home folder,
  reaching the session bus and the local services' sockets.
- **Secrets in the environment stay out.** Keys exported in a shell profile reach Kaden
  started from a terminal; a sandboxed command runs unasked and may use the network, so it
  gets the environment without them (`shell_files.sandbox_environment`). A secret under
  another name still gets through; unsandboxed commands, which are checked first, keep
  the whole environment.
- **Network plus the work folder.** A confined command can send anything in the work
  folder anywhere. The docs say to keep secrets out of it.
- **Tools under the home folder do not work in the sandbox** (toolchains, caches, `uv`,
  `cargo`). The agent asks to run such commands unsandboxed, which brings a prompt back
  for them. A list of extra read-only paths is the next step if that proves common.
- **Conversation grants follow the boundary.** "Allow for this conversation" given for a
  confined call covers that tool's confined calls only. Given for a call that can reach
  outside, such as an unsandboxed command, it covers every later call of that tool in the
  conversation; the prompt says the call can reach outside.
- **Reads and the ceiling.** `allow_read_only` reads anywhere without asking and
  `allow_workspace` does not, so the two are not strictly ordered; the ceiling orders them
  by what may be changed.
- **Linux and macOS.** Without a working sandbox (Windows, Linux without bubblewrap, a
  Kaden that itself runs in a sandbox) shell commands ask; file calls in the work folder
  still run freely.
- **A looser default.** New users get an agent that changes files in its folder unasked.
  The folder is theirs to choose, and the welcome says what the agent may do.
