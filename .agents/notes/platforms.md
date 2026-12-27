# Platforms

Which systems Kaden runs on and how it reaches each one's desktop: the `screenshot` tool
and its capture on each system, desktop control, and the ports to Windows and to a real
Mac.

## Seeing the screen

Status: implemented — a `screenshot` tool in the built-in Tools module lets the agent look at the user's desktop

### Problem

Kaden works on the user's computer but is blind to it: it reads files and command
output, not what is on screen. The user wants to say "look at my screen" or "what is
wrong with this window", typed or in voice mode, and have the agent see it.

### Decision

A tool `screenshot`, without arguments, in `kaden.tools.shell_files` (`screen.py`). It
captures the whole desktop, all monitors, and returns the picture as an attachment of the
tool result, the way `Read` returns a picture, so every Core that shows pictures to
its model shows this one. Every frontend has it, since it belongs to the Tools module.

- **Capture** is each system's own: the desktop portal on Linux, `screencapture` on
  macOS ([screenshots on each system](#screenshots-on-each-system)); on
  Wayland a program cannot read the screen itself. The tool is offered only where one is
  found.
- **Permission** is the runtime's, unchanged: the tool is neither read-only nor confined
  to the work folder, so it asks under every level but Auto, and under Auto the reviewer
  lets it run only when the user's own messages ask for a look. Its description tells
  the agent not to take a picture the user did not ask for.
- **Size:** a capture wider or taller than `LONG_EDGE` (1568 px, what providers scale
  to) is sent shrunk to it as a JPEG (`screen.shrunk`), as Spectator sends its pictures;
  two screens side by side make a PNG over the 5 MB a provider takes. The agent is told
  the capture's size and the size shown.
- **Seeing only.** The tool does not click or type.

### Alternatives considered

- **A button that attaches a screenshot to the user's message.** The agent then cannot
  look by itself during a task or a voice conversation, which is the point.
- **Continuous screen sharing.** Every look costs tokens and sends the screen to the model
  provider; a look on request is enough.
- **Capturing in the desktop frontend with Qt.** Qt cannot read the screen on Wayland
  either, and an instance under another frontend would have no tool.
- **An `active window` target.** While the user types or talks to Kaden, the active
  window is Kaden's own.
- **A module of its own.** One tool; the built-in module already carries the web tools
  beside shell and files.

### Consequences

- Not checked with a real model.
- Everything on screen goes to the model provider: other chats, a password in view.
- A capture stays in the conversation, at full size in the archive, and is paid for again
  with every later request.
- A capture over 5 MB (several large monitors) is refused, as providers refuse it; the
  picture is not scaled down.
- Providers scale a large screen down, so small text can blur.

## Screenshots on each system

Status: implemented — the `screenshot` tool captures through the desktop portal on Linux and `screencapture` on macOS

### Problem

[Seeing the screen](#seeing-the-screen) captured with KDE's Spectacle, so
the tool existed on KDE alone: not on GNOME or other Wayland desktops, and not on macOS,
which Kaden is meant to run on as well.

### Decision

`screen.find()` is called once when the built-in Tools module is built, off the event
loop, and returns this system's way to capture (a `Capture`: `capture() -> PNG bytes`) or
`None`, in which case the tool is not offered. `sys.platform` appears only there.

- **Linux: the desktop portal** (`org.freedesktop.portal.Screenshot`, xdg-desktop-portal),
  spoken to over the session bus with [jeepney](https://jeepney.readthedocs.io/), a small
  pure-Python D-Bus library that `keyring` already brought in. `Screenshot` is asked with
  `interactive: false`; the answer comes as a `Response` signal on a request object whose
  path is known from the token, so it is listened for before asking. The desktop writes
  the picture to a file and gives its URI; the file was made for this look and is removed
  once read. Stop or the 20 s limit withdraw the request (`Request.Close`). Found when
  the portal answers for its `version` property.
- **macOS: `screencapture -x -t png`** (no shutter sound) into a temporary folder, as
  Spectacle was run. Without the Screen Recording permission macOS returns the wallpaper
  alone, so CoreGraphics' `CGPreflightScreenCaptureAccess` is asked first and, when it
  says no, the tool says where the user turns it on (System Settings → Privacy &
  Security → Screen Recording, for Kaden or the terminal it was started from).

Permission, the result and the size limit are unchanged.

### Alternatives considered

- **Keep Spectacle and add macOS only.** No new dependency, and KDE captures unasked;
  but GNOME and the other desktops keep no tool.
- **Spectacle where it is, the portal elsewhere.** Two Linux paths to test and explain;
  the portal works on KDE as well.
- **A D-Bus binding with C parts (dbus-python, PyGObject).** Need system libraries and a
  compiler or distribution packages; jeepney is pure Python and already installed.
- **Interactive portal screenshots.** The desktop shows a dialog where the user picks an
  area each time, on top of Kaden's own permission.
- **Reading the screen in-process** (Qt, Pillow's ImageGrab). Not possible on Wayland,
  and on macOS it needs the same permission as `screencapture`.

### Consequences

- **The tool exists on GNOME, KDE and the other desktops with a portal, and on macOS.**
- **A desktop may ask.** Whether a non-interactive portal screenshot shows a dialog is
  the desktop's choice: one may ask once, or every time. Not checked on a real desktop
  yet; the portal is tested against a stand-in on a private bus (`tests/test_tools_screen.py`).
- **macOS: not run on a Mac by hand.** `find()` and the permission message are tested
  with fakes; `screencapture`'s arguments and CoreGraphics' check only on a real Mac.
- **One more direct dependency** (`jeepney`), already in every install through `keyring`.

## Desktop control

Status: proposed — a `computer` tool lets the agent click, type and scroll on the user's desktop, with a screenshot after each action, on Linux (Wayland) and macOS

Related: [seeing the screen](#seeing-the-screen),
[screenshots on each system](#screenshots-on-each-system),
[protected paths](permissions.md#protected-paths),
[Spectator](spectator.md#watching-the-users-screen).

### Problem

Kaden can see the screen but not act on it: it cannot fill a form in an app with no API,
click through a settings dialog, or try the game it just built. The user wants it to use
the desktop itself, as Claude does with computer use.

What Claude has (checked 2026-11-27 on platform.claude.com and code.claude.com):

- **The API's computer use** is a client toolset the application runs:
  `computer_toolset_20260801`, 17 member tools (`screenshot`, `zoom`, `left_click`,
  `right_click`, `middle_click`, `double_click`, `triple_click`, `left_click_drag`,
  `mouse_move`, `left_mouse_down`, `left_mouse_up`, `cursor_position`, `scroll`, `type`,
  `key`, `hold_key`, `wait`), coordinates in screenshot pixels; older models take
  `computer_20251124`. The application scales screenshots and coordinates itself.
  Anthropic scans what the tool returns for prompt injection.
- **Claude Code and Claude Desktop's computer use** (macOS; Desktop also Windows; not
  Linux): asks per app the first time in a session ("Allow for this session" or
  "Deny"), with view-only access for browsers and trading platforms, click-only for
  terminals and IDEs, full for the rest; hides other apps while it works; shows "Claude is
  using your computer · press Esc to stop"; one session at a time holds the computer.

### Proposal

#### One generic tool, Claude's vocabulary

A tool `computer` in the built-in Tools module (`shell_files/control.py`), offered where
both a capture and an input method are found. One `action` argument from a subset of
Claude's member names, so a Claude model meets the words it knows and any provider can
call it as a plain JSON tool:

| action | arguments |
|---|---|
| `left_click`, `right_click`, `double_click` | `coordinate` [x, y] |
| `left_click_drag` | `start_coordinate`, `coordinate` |
| `mouse_move` | `coordinate` |
| `scroll` | `coordinate`, `scroll_direction`, `scroll_amount` |
| `type` | `text` |
| `key` | `text` (xdotool-style: `ctrl+s`, `Return`) |
| `wait` | `duration` (s, at most 10) |

Plus `step_summary` (the tool declares it; "Click Save"). Each action returns a fresh
screenshot, shrunk to at most 1568 px on the long edge; coordinates are in that picture's
pixels and the tool maps them back. `screenshot` stays the way to look first.

#### Input on each system

- **Linux (Wayland): the RemoteDesktop portal** (`org.freedesktop.portal.RemoteDesktop`)
  over D-Bus with jeepney, as the screenshot portal is spoken to: a session with
  pointer and keyboard devices and the monitors selected as ScreenCast sources (absolute
  pointer motion is per stream), then `NotifyPointerMotionAbsolute`,
  `NotifyPointerButton`, `NotifyPointerAxisDiscrete`, `NotifyKeyboardKeysym`. With
  `persist_mode` 2 the desktop asks once; the restore token (single-use, a new one per
  start) is kept in the data folder. No libei: the D-Bus methods do what the tool needs.
- **macOS: CoreGraphics events** (`CGEventCreateMouseEvent`,
  `CGEventKeyboardSetUnicodeString` for text, `CGEventPost`) through ctypes, as
  `screen.py` already loads CoreGraphics. `key` combinations (`cmd+s`, `Return`) need a
  table from key names to macOS virtual key codes and modifier flags, since
  `CGEventCreateKeyboardEvent` takes key codes, not names; `AXIsProcessTrusted` is checked first and, when it says no,
  the tool says where the user turns on Accessibility.
- Text: macOS types any character; on Linux, characters without a keysym in the
  current layout (Chinese among them) go through the clipboard and `ctrl+v`.
- X11 sessions and Windows: not offered.

#### Using it safely

- **Permission: the runtime's, unchanged.** `computer` is neither read-only nor
  confined, so it asks under every level but Auto; "Allow for this conversation" grants
  the rest of the conversation, as Claude's "Allow for this session" does for an app.
  Under Auto the review sees the call without its `step_summary` (`Runtime._bare`) and
  no screenshot: `left_click [812, 440]` says nothing of whether it is Save or Delete
  account, so the review asks. The first action of a conversation is one prompt, and
  "Allow for this conversation" ends the asking and the reviews for the rest of it: one
  prompt per conversation, as Claude asks once per app per session. No rule of its own
  for this tool. Kaden cannot ask per app: Wayland does not say which app is under a
  click.
- **One holder.** A lock (`fcntl`, `$XDG_RUNTIME_DIR/kaden-computer.lock`, the
  temporary folder on macOS) shared by every Kaden instance, the life and sub-sessions
  included: a second one is told the computer is in use. A Tools module is never told a
  turn ended, so the tool keeps the lock and the portal session from its first action
  until `IDLE_S` (60 s) after its last, and drops both at once when a call is cancelled
  (Stop) or the module closes.
- **Stopping.** The app's Stop stops the turn and cancels the running action. While the
  portal session is open the desktop shows its own remote-control indicator (where it
  has one), from which the user can end it. No "Kaden is using your computer"
  notification of Kaden's: the frontend would have to know this tool by name; one could
  come later from [panels a Tools module declares](modules.md#panels-a-tools-module-declares).
- **On-screen text is not the user's.** The tool's description says so; the existing
  rule on untrusted tool output applies.

### Alternatives considered

- **Anthropic's own toolset, sent by the Anthropic Core.** Claude is trained on it; but
  the Core would have to know a Tools module's tool by name and translate its calls,
  which ties a module to a provider. Possible later through a declared standard on
  `ToolSpec`, if the plain tool proves clumsy for Claude.
- **Claude's 17 members as separate tools.** Matches the toolset exactly, but 17 entries
  in every request for one ability; one tool with `action` is how `computer_20251124`
  was shaped.
- **ydotool** (uinput). Works on any compositor, but needs a root daemon or a udev rule
  and has no absolute pointer position.
- **libei through `ConnectToEIS`.** The newer path, but GNOME has it and KDE's support
  is not confirmed, and it needs a C library binding.
- **xdotool / XTest.** X11 only; the user's desktop is Wayland.
- **Giving the review the latest screenshot**, so it could judge a click under Auto.
  Fewer prompts, but every action would cost a review request carrying a picture, a
  contract change for one tool, and a reviewer reading a screen is open to what the screen
  says.
- **Per-app approval and hiding other apps, as Claude does.** Needs to know the app
  under the pointer and to hide windows, which Wayland does not allow a client.
- **An MCP server for desktop control** (an existing one). No code in Kaden, but none
  found that speaks the portals; the user would install and trust a stranger's server
  with their whole desktop.

### Acceptance criteria

- With a fake input backend: each action sends the right events at coordinates mapped
  from screenshot pixels to the desktop (scaled, multi-monitor offsets), and returns a
  screenshot.
- Without an input method, the tool is not offered; `screenshot` still is.
- A second instance's call while one holds the lock fails with "in use".
- Stop ends the turn and releases the lock and the portal session; without Stop both are
  released `IDLE_S` after the last action.
- Under Auto, an action is reviewed and refused unless the user asked for it
  ([Auto refuses instead of asking](permissions.md#auto-refuses-instead-of-asking));
  at a level that asks, after "Allow for this conversation" no later action prompts.
- On KDE (the user's desktop), the portal asks once and not again after a restart.

### Risks

- **Coordinate mapping across monitors and scaling** (fractional scaling, a portal
  screenshot's layout against the ScreenCast streams' positions) is the likeliest bug,
  only checked on a real desktop.
- **KDE's portal behaviour** (asking once with persistence, keysym typing) is from its
  bug tracker and source, not tried.
- **Cost and speed**: a screenshot per action stays in context (~1,500 tokens each).
- **Idle release is a guess**: a model that thinks longer than `IDLE_S` between actions
  opens a new portal session (asking again only where the desktop forgot the token).
- **The life can use it** while the user works and fight them for the mouse; it gets the
  same prompts, which close unanswered after 3 minutes.
- **A wrong click is real**: a delete or a send in another app; no protected paths can
  cover a click.

### Implementation plan

Contract changes: none. The lock and the portal session end by idle time and on
cancel, so no turn-end signal is needed; Spec 16.4 is unchanged.

Files:
- `src/kaden/tools/shell_files/control.py`: `Input` protocol, `find()` per system,
  `PortalInput`, `QuartzInput`, the `computer` tool, the lock.
- `src/kaden/tools/shell_files/screen.py`: shrinking and coordinate scale shared with
  the tool (Pillow, a dependency since [Spectator](spectator.md#watching-the-users-screen)).
- `src/kaden/tools/shell_files/__init__.py`: offer it.
- `src/kaden/frontends/common.py`: its phrase when no `step_summary` ("Click", "Type").
- `docs/using-kaden.md`, `docs/settings.md`: what it can do, how to stop it, the
  portal's and macOS's permission.

Tests first (`tests/test_tools_control.py`): action dispatch to a fake `Input`;
coordinate mapping (scaling, two monitors); keysym against clipboard fallback for text;
the lock across two tool instances, its idle release and release on cancel; key names
to macOS key codes; the portal session against a stand-in portal on a
private bus, as `test_tools_screen.py` does for screenshots.

Steps: the fake-backed tool and mapping; the portal input with a stand-in; macOS input;
the lock, idle release and cancel; docs; then by hand on KDE (and later a Mac).

Open questions for the user:
- Should the life be able to use the computer, or only chats and sub-sessions?
- Is "Allow for this conversation" enough, or should desktop control also be a switch
  in Settings, off until turned on, as Claude's computer use is (`/mcp` in Claude Code)?
  That would be one ability setting, as Spectator is, not the
  per-tool switches [rejected](tools.md#tools-turned-on-and-off): the
  user can judge "use my computer", not a list of tool names. It adds one step before
  the first use; the per-conversation prompt is there either way.

## Windows

Status: proposed — Kaden on native Windows as Claude Code runs there: commands through Git Bash, no sandbox (every command asks outside the read-only ones), and Windows versions of the few POSIX-only calls

### Problem

Kaden runs on Linux and macOS only. Its shell tool, process control, instance lock,
single-window socket and two asyncio pipe readers assume a POSIX system. Windows is where
most desktop users are.

#### What is POSIX-only today

| Where | What | On Windows |
|---|---|---|
| `runtime/instance.py` (`InstanceLock`) | `fcntl.flock` on the data folder's lock file | no `fcntl`; import fails, so Kaden does not start |
| `tools/shell_files/__init__.py` (`_command`, and Monitor's `_monitor_launch`) | `["sh", "-c", script]` | no `sh` unless Git Bash is installed and found |
| `tools/shell_files/__init__.py` (`_command`) | `pwd -P` in the script, to follow `cd` | works in Git Bash; the path is `/c/Users/…`, which needs converting back |
| `tools/shell_files/__init__.py` (`_command`) | `start_new_session=True` | ignored: no process group |
| `tools/shell_files/__init__.py` (`_terminate_group`) | `os.killpg(SIGTERM)`, then `SIGKILL` | no `killpg`; a command's children outlive Stop |
| `tools/shell_files/__init__.py` (`_command`) | `os.pipe()` read with `loop.connect_read_pipe` | not supported by the Proactor loop for `os.pipe` handles (CPython issue 26832) |
| `tools/shell_files/__init__.py` (`_open`, `_open_inside`, `_step`) | `os.open` with `O_DIRECTORY`, `O_NOFOLLOW`, `O_NONBLOCK`, `dir_fd` walk (Read, Write, Edit) | none exist on Windows (`os.supports_dir_fd` is empty) |
| `tools/shell_files/__init__.py` (`_walk`, `_regular_file`, Glob's listing) | `os.fwalk(".", dir_fd=…)`, `os.stat(dir_fd=…)`, `os.open(O_NOFOLLOW \| O_NONBLOCK, dir_fd=…)` (Glob, Grep) | no `os.fwalk` on Windows; Glob and Grep fail |
| `tools/shell_files/sandbox.py` (`find`) | bubblewrap or Seatbelt | neither: `find()` returns `None`, commands ask (safe as written) |
| `tools/shell_files/screen.py` (`find`) | portal or `screencapture` | neither: the screenshot tool is not listed (safe as written; see below) |
| `runtime/hooks.py` (`run`) | `create_subprocess_shell`, `start_new_session`, `killpg(SIGKILL)` | runs `cmd.exe`, not a POSIX shell; a hook's children outlive a timeout |
| `frontends/headless.py` (`run`) | `connect_read_pipe` on stdin, `connect_write_pipe` on stdout | fails with WinError 6 (CPython issue 26832/43528); sub-sessions run their children headless over stdio, so sub-sessions fail too |
| `frontends/single.py` (`listen`, `listening`, `show_other`) | `start_unix_server` / `open_unix_connection` | Unix only in asyncio |
| `frontends/app_menu.py` (`supported`) | Linux desktop entry | `supported()` is false (safe as written) |
| `__main__.py` (`hand_over`) | `Popen(start_new_session=True)` to hand over to the window | ignored; the window may close with the console |
| `runtime/review.py` | `protected`: paths matched with `/` and case-sensitively | `C:\Users\…\.kaden` and `c:/users/…` would not match |
| `api.py` (`_command_parts`) | the read-only command check parses POSIX shell (`shlex`, posix) | right for Git Bash, which is what runs the command |

Fine as they are: `keyring` (Credential Manager), SQLite, `asyncio.create_subprocess_exec`
with `PIPE` (sub-sessions, MCP servers, git), Qt and Qt Multimedia, `~/.kaden`,
`os.dup2` in headless.

### Proposal

Match Claude Code on native Windows:

- **Git Bash runs the commands.** Claude Code needs Git for Windows and runs its Bash tool
  in Git Bash, found on `PATH` or named by `CLAUDE_CODE_GIT_BASH_PATH`. Kaden does the
  same: `bash.exe` from Git for Windows (found next to `git.exe`, or named by
  `KADEN_GIT_BASH_PATH`). Without it the shell tool is not offered, and Settings says
  to install Git for Windows. The script stays the same POSIX script; the folder it ends in
  (`pwd -P`, `/c/…`) is turned back into `C:\…` with `cygpath -w`.
- **No sandbox.** Claude Code's sandbox runs on macOS, Linux and WSL2, not native Windows
  ([its docs](https://code.claude.com/docs/en/sandboxing)). So on Windows every command
  that is not read-only asks, as on any system where `sandbox.find()` finds nothing.
  The read-only check and the automatic review work as everywhere else. WSL users can run
  the Linux build inside WSL2, with bubblewrap.
- **Ending commands: a Job Object.** Each command starts in a Windows Job Object with
  kill-on-close, the Windows way to end a process with everything it started.
  `_terminate_group` closes the job on Windows (after a grace period with
  `CTRL_BREAK_EVENT`, as SIGTERM). The same applies to hooks. The library is `pywin32`'s
  `win32job` (an established binding), Windows only by a marker in `pyproject.toml`.
- **Reading output: threads, not a pipe reader.** On Windows the shell reads its
  `os.pipe` with `asyncio.to_thread` reads into the same `_OutputBuffer`. Headless reads
  stdin and writes stdout the same way (a writer thread fed by a queue), which keeps
  sub-sessions working. One small reader with two implementations, chosen by `sys.platform`.
- **Lock: `msvcrt.locking`** on the lock file, the stdlib's Windows lock, behind
  `InstanceLock`.
- **Single window: Qt's local socket.** `QLocalServer`/`QLocalSocket`
  (named pipes on Windows, unix sockets elsewhere) replace the asyncio unix server on every
  system. The desktop already depends on Qt, and it keeps one code path. This changes macOS
  too: the single-window check of [macOS, the rest](#macos-the-rest) is run
  again on a Mac after it.
- **File tools: no `dir_fd` walk.** Read, Write and Edit open by a walk that refuses
  links at each step, and Glob and Grep walk with `os.fwalk`, so a file outside the
  workspace is never reached through one. On Windows Glob and Grep walk with `os.walk`
  (links to folders not followed, as now), and each file is checked as below. The check:
  resolve the path with `os.path.realpath` (which follows links and junctions on Windows),
  check it is in the workspace, open it, and compare the opened file's identity
  (`os.fstat` against `os.stat` of the resolved path). Slightly weaker (a race between open
  and check, for reparse points the user made), and stated in the docs.
- **Protected paths, case and separators.** `review.protected` normalizes both the call's
  text and the protected folders with `os.path.normcase` and matches `\` as well as `/`,
  and also Git Bash's form of each folder (`/c/Users/me/.kaden`, from `cygpath -u`), since
  the commands it judges run there.
- **Hooks run in Git Bash** (`bash -c`), as Claude Code's hooks do on Windows (its hooks
  fail there without Git Bash, per its issue tracker), so a hook written for Linux or macOS
  runs unchanged.
- **Screenshots: out of this decision.** The tool is simply not listed on Windows, as on a
  Linux desktop without the portal. A Windows capture (e.g. Qt's `QScreen.grabWindow`, or
  the `mss` library) is a follow-up once the port runs.
- **Package: Briefcase's `.msi`** (WiX), built on GitHub's Windows runners. Signing comes
  later: Azure Artifact Signing (formerly Trusted Signing) is limited to organizations and
  individuals in the US and Canada, so it may not be open to the user. Unsigned, SmartScreen
  warns on first run.

### Alternatives considered

- **WSL2 only.** Kaden's Linux build already runs there with the sandbox, so no port is
  needed. But it is not a Windows app: no Start menu entry, no Windows keychain, files under
  `\\wsl$`, and WSL must be installed and enabled first.
- **PowerShell instead of Git Bash.** Built in, so no install. But the model writes POSIX
  shell far better, the read-only check parses POSIX syntax, and Claude Code chose Git
  Bash.
- **A Windows sandbox** (AppContainer, Windows Sandbox, a restricted token). AppContainer
  is the closest to Seatbelt, but nothing in Python wraps it, and Claude Code ships none. It
  would be Kaden's own security boundary. Later, if Claude Code adds one.
- **`psutil` to end process trees** (walk children, kill each). Already a dev dependency,
  but a child that starts after the walk escapes. A Job Object holds every descendant.
- **An asyncio reader on a named pipe made overlapped** (`_winapi.CreateNamedPipe`).
  Keeps everything on the loop, but uses CPython's private `_winapi`.

### Acceptance criteria

- `uv run pytest` passes on GitHub's `windows-latest` runner, with tests that need a
  sandbox or POSIX tools skipped by a marker that says why.
- On a Windows machine with Git for Windows: the app starts, saves a key, runs a command
  after asking, follows `cd` across commands, and Stop ends a command that started a child
  (`sleep 100 &`, `python -c "import time; time.sleep(100)"`).
- Without Git for Windows, the shell tool is missing and Settings says why.
- A second launch shows the first window.
- `type C:\Users\me\.kaden\config.toml` and `cat /c/Users/me/.kaden/config.toml` ask as
  protected.
- Glob and Grep find files in the workspace and do not follow a junction out of it.
- A sub-session starts and answers.

### Risks

- The biggest port so far: about ten places in four modules, each with a Windows twin
  to keep working. CI on Windows is the only guard for most of them.
- No sandbox means more prompts on Windows than on Linux or macOS, against the user's
  "the less it asks the better". It is what Claude Code does there.
- Git Bash path conversion (`/c/…`, MSYS argument mangling of `/foo` arguments) surprises
  programs; Claude Code has a run of issues about it.
- Voice: whether sherpa-onnx's Windows wheels cover Python 3.14 is unverified.

### Implementation plan

Files: `runtime/instance.py`, `runtime/hooks.py`, `runtime/review.py`,
`tools/shell_files/__init__.py`, `frontends/headless.py`, `frontends/single.py`,
`__main__.py`, `pyproject.toml` (pywin32 for Windows), `.github/workflows/test-windows.yml`,
`docs/` (install on Windows, what asks).

Tests first, each runnable on Linux with fakes where it can be:
1. `InstanceLock` refuses a second holder (exists), runs on Windows CI.
2. `single`: second launch reaches the first through `QLocalServer`, on every system.
3. Shell: the Git Bash finder (fake folders with `git.exe` and `bin/bash.exe`), the
   `cygpath` conversion, "no Git Bash" leaves the tool out.
4. Stop ends a command's child on Windows (Windows CI only).
5. `protected` matches backslash, case and `/c/…` variants (any system, as text).
6. Glob and Grep do not leave the workspace through a link (exists; runs on Windows CI).

Steps:
1. Add the Windows CI job, with everything failing shown; skip what must wait.
2. Lock, then single window (Qt local socket on all systems).
3. Output reader and headless stdin reader by thread on Windows.
4. Git Bash finding and path conversion; the shell tool on Windows.
5. Job Objects for commands and hooks.
6. File tools' Windows check.
7. `protected` normalization.
8. Briefcase `.msi` in the release workflow, unsigned.

Open questions for the user:
- Is WSL2-only enough to start with, or is a native Windows app the goal?
- Signing: are you in the US or Canada (Azure Artifact Signing), or should the `.msi`
  ship unsigned with SmartScreen's warning?

## macOS, the rest

Status: proposed — a first run on a real Mac checks what CI cannot, and the app gets a macOS launcher and its single-window check

### Problem

Kaden's macOS code is written and tested on GitHub's Mac runners
([a sandbox on each system](permissions.md#a-sandbox-on-each-system),
[screenshots on each system](#screenshots-on-each-system)),
but no one has run the app on a Mac. The runners cannot check what a person sees:
permission dialogs, the menu bar, the Dock, sound, the keychain prompt. The tests that open
windows skip there (`conftest.skip_windows_on_mac_ci`), so neither window frontend, Air nor
the desktop app, has ever run on macOS.

### Proposal

#### A first run on a real Mac

A checklist, run once from a source install (`uv sync`, `uv run kaden-desktop`, the window
launcher, which opens Air) and once
from a built `.app` (`briefcase build macOS`, unsigned, opened with right-click → Open):

1. **Window and look.** Air's box opens and its look follows the system's light or dark
   setting. The desktop app, chosen on Air's Kaden page, opens, draws the frameless frame,
   moves, resizes and goes full screen, and its theme follows the system's setting. The
   menu bar shows the app's name and Quit (⌘Q) works.
2. **Keychain.** Saving a provider key asks for the login keychain once and is read back
   after a restart (`keyring`'s macOS backend).
3. **Shell in the sandbox.** A command in the work folder runs unasked. `cat ~/.zshrc`,
   writing outside the folder and `open -a Calculator` are refused inside the sandbox.
   `git`, `python3`, `npm` and Homebrew's tools run. `sandbox.find()` returned Seatbelt
   (the log says so).
4. **Screenshot.** The first use names System Settings → Privacy & Security → Screen
   Recording. After the permission is given, the picture is the screen, not the wallpaper.
5. **Voice.** The microphone permission dialog appears (from Terminal, or for the `.app`
   once `NSMicrophoneUsageDescription` is in its Info.plist). Speech is heard and
   transcribed, and the reply is spoken. Changing the output device mid-reply moves the
   sound (`voice/audio.py`).
6. **Single window.** A second launch shows the first window instead of a second app
   (`single.py`, a socket under the temporary folder, since macOS has no
   `XDG_RUNTIME_DIR`). Quitting removes the socket, and a crash's leftover socket is
   replaced.
7. **Sessions and Continuous.** A sub-session starts in its own process and folder.
   Continuous wakes after a rest. A tool server (an MCP server started with `npx`) connects.
8. **Window tests.** `uv run pytest` passes in full on the Mac, with the window tests that
   skip on the runner.

What fails becomes a test where it can be one, and a fix.

#### A launcher and the single-window check

- **Launcher.** A source install has no app in Launchpad. On Linux `app_menu` writes a
  desktop entry. macOS has no equivalent for a plain script, and the macOS launcher is the
  `.app`. So "Add to app menu" stays Linux only, and the docs say to use the `.app` on a
  Mac. No code.
- **Single window.** `single.py` works as it is on macOS (unix sockets exist). Item 6 above
  checks it; nothing is built for it. The [Windows decision](#windows) moves
  `single.py` to Qt's `QLocalServer` on every system; if that lands after the first run,
  item 6 is run again on a Mac.
- **Dock icon.** The source install shows Python's rocket in the Dock. Setting the
  application icon (`QApplication.setWindowIcon`) at start is a one-line fix if the first
  run shows the rocket.

#### The `.dmg`

The [release workflow](releases.md#releases-people-can-download) builds Linux packages
only. A `.dmg` is a `macos-latest` job in it (`briefcase package macOS`), added once
it can be signed and notarized, which needs the Apple Developer account the user put
off. Unsigned, a download is blocked by Gatekeeper and must be opened by right-click →
Open. Until then the `.dmg` is not built.

### Alternatives considered

- **Drop the macOS job.** The user chose to keep it and skip only the window tests.
- **A rented Mac in the cloud for the first run** (e.g. MacStadium, AWS EC2 Mac). Runs
  everything but cannot show the permission dialogs as a person meets them, and AWS bills
  a Mac host for at least a day (unverified).
- **A macOS launcher for source installs** (an AppleScript applet, or Automator).
  Possible, but it is a second app bundle of Kaden's own beside Briefcase's.

### Acceptance criteria

- Every item of the checklist is ticked on a real Mac, or has an issue with what failed.
- The window tests pass on a real Mac.

### Risks

- The first run depends on the user having, or borrowing, a Mac.
- A Seatbelt profile that works on the runner's macOS version may fail on another. The
  probe makes that fail safe: commands ask.
- Microphone and Screen Recording permissions attach to the program that asks (Terminal
  for a source install), which can confuse a first test.

### Implementation plan

Files: what the first run finds; `docs/` only if it changes something user-facing.

1. The first run on a real Mac, with the checklist; one commit per fix found.

Open questions for the user:
- Do you have a Mac to run the checklist on, or someone who does?
- Should the `.dmg` wait for the Apple Developer account, or ship unsigned with a note on
  right-click → Open?
