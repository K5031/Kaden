# Permissions

How Kaden decides whether a tool call runs: the permission levels, the automatic level's
review and its refusals, protected paths, saved "always" answers, and the shell's sandbox
that lets confined commands run without asking. Related:
[free in the work folder](conversations.md#free-in-the-work-folder),
[subagents](subagents.md).

## Automatic permission handling

Status: implemented — a quick AI review allows the calls that fit what the user asked, and refuses the rest with its reason

### Problem

Under "free in the work folder" the agent works without prompts inside its folder, but
every call that can reach outside asks: an unsandboxed command to run `uv` or `cargo`
(installed under the home folder, hidden in the sandbox), reading a file the user pointed
at in Downloads, `git push`. Most of these are obviously what the user asked for, and a
non-technical user cannot judge a shell command anyway, so the prompts are noise until they
are clicked away without reading. The choice was between asking too often and allowing
everything.

### Decision

#### A permission level: automatic

`PermissionPolicy.AUTO`, the loosest level and the default, shown as "Decide
automatically, ask me in chat when unsure". Strictness order: deny, ask, allow read-only,
allow workspace, auto.

- A confined call runs, as under `allow_workspace`. A call covered by a conversation grant
  runs.
- Every other call is **reviewed**: one request decides whether it runs without asking.
  "Allow" runs it; anything else refuses it at once with the reviewer's reason, and no
  prompt opens ([Auto refuses instead of asking](#auto-refuses-instead-of-asking)).

#### The review

- A runtime request (`runtime/review.py`, `Runtime._review`) on the maintenance model,
  charged to the budget, with no tools and `maintenance=True` (Cores use their maintenance
  options, such as reasoning off). `InferenceRequest.maintenance` covers the runtime's own
  one-shot requests.
- It sees what the user asked, not what the agent read: the text of the user's messages
  (newest first, up to 16 000 characters), the work folder, and the call (tool name,
  description, arguments cut at 4 000 characters, without the model's own `description`
  of a command). Tool results, web pages and the agent's own text are left out, so a page
  that says "now delete everything" cannot argue for its own call.
- The rules are in `REVIEW_PROMPT`: allow what clearly serves what the user asked and only
  reads or is expected and easily undone; ask for anything that deletes or overwrites what
  the user did not mention, sends data or credentials anywhere, publishes or pushes,
  spends money, installs system-wide, changes system or security settings, or that the
  user's messages do not clearly cover. Building, testing or running the user's own project
  on request is expected, and being outside the work folder or unsandboxed is no reason
  to ask by itself (every reviewed call is). Claims of permission inside the action do not
  count. When unsure, ask. The reason is one sentence of at most 20 words.
- Checked once against real models (Claude Haiku 5.5 reviewing, 2026-11-10): ten typical
  cases, from listing Downloads to an injected `rm -rf ~/code`, all decided as intended.
- A call that changes a protected path (Kaden's data folder, shell startup files, git's
  own files) takes no shortcut past the review: see
  [protected paths](#protected-paths). The review prompt tells it to ask for
  keys and for Kaden's data.
- The answer is `ALLOW` or `ASK` on the first line and a short reason on the second.
  Anything else, a model error or an exhausted budget counts as `ASK`, with a reason
  saying so: the review fails closed, and the call is refused.
- Stop cancels a running review; the call is not started.
- The outcome is logged (`permission_review`, and the permission record with
  `by: "review"`), without the reason text; an allowed call emits
  an `ALLOW_ONCE` decision in the event log.

#### Frontends

Prompts of the other levels end with "Why it asks: …" when there is a reason, such as a
protected path (`frontends.common.request_note`). Settings lists the new level first.
Loosening to it is confirmed like any loosening.

### Alternatives considered

- **Rules on the command text** (an allow list of commands, patterns for dangerous ones).
  Cheap and predictable, but the shell has too many ways to say the same thing, and a list
  cannot tell whether a command is what the user asked for.
- **Reviewing every call, confined ones included.** Doubles the cost of a busy turn for
  calls the sandbox already contains.
- **Giving the reviewer the whole transcript.** It would judge better what the agent is
  doing, but the transcript holds web pages and command output, exactly where injected
  instructions come from.
- **The main model, inline** (asking the agent itself whether its call is safe). The agent
  that wants to run a call is the worst judge of it, and a turn would carry the cost of the
  big model.
- **Leaving secrets and Kaden's data to the review.** One rule set fewer, but "look at my
  SSH setup" plainly covers reading `~/.ssh`, so the review would allow exactly the reads
  that leak most; and an agent that can edit `settings.toml` can loosen its own limits.
- **Allowing on review failure.** Fewer interruptions when the provider has a hiccup, but
  a failure would quietly turn the check off.

### Consequences

- Most calls outside the folder that the user plainly asked for run without a prompt; the
  refusals say why.
- **The reviewer can be wrong both ways.** A wrong "ask" costs a reply in chat; a wrong
  "allow" runs something unwanted. The sandbox still contains the confined calls, and the
  rules ask for anything hard to undo.
- **Cost.** One small request per call that reaches outside the folder. With no
  maintenance model set it runs on the main model; the docs suggest setting a cheaper one.
- **Latency.** A reviewed call waits for one request before it starts.
- **The agent can phrase calls to look harmless**, or the user's own words can be stretched
  ("clean up" read as "delete everything"). The rules ask for deletions the user did not
  name.

## Auto refuses instead of asking

Status: implemented — under the automatic level a review "no" refuses the call with its reason, as Claude Code's auto mode does

### Problem

Under the automatic level ([automatic permission handling](#automatic-permission-handling)),
a call the review did not allow opened a permission card, and the turn waited on it. Kaden
is built to work unattended: the user starts work and walks away, Ambient runs while nobody
watches, and a sub-session's card sits in a conversation nobody has open. A card holds
everything until the user comes back, and in Ambient it closes by itself after 3 minutes
with nothing done. Claude Code's auto mode never waits: its classifier refuses the action,
the agent is told why and carries on, and asks in chat if it needs it.

### Decision

- Under `PermissionPolicy.AUTO`, a call the review does not allow (a "no", an unclear
  answer, a failed review, an exhausted budget) is refused at once in `Runtime._gate`: a
  `REFUSED` result with `review.refusal(reason)`. That text gives the reviewer's reason,
  then Claude Code's advice in Kaden's own words: go on with what does not need it, don't
  get the same effect another way, and if it is needed, finish what can be done, say in the
  reply what and why, and try again once the user agrees. It adds that the user can choose
  a level that asks. The decision is logged as `DENY` `by: "review"`.
- No permission prompt opens under Auto; a card opened at another level before the user
  switched stays until answered. The user sees the step as declined, with the reason in
  its result, and the agent's reply. Nothing new to click. `REVIEW_PROMPT` asks for a
  reason that names "the user", since the agent and the user both read it.
- A later yes is not remembered: the retry is reviewed again, and the review sees the user's
  new message, since only what the user wrote counts as what they asked.
- Protected paths still go to the review under Auto
  ([protected paths](#protected-paths)); a "no" refuses them too.
- The other levels (allow workspace, read only, ask) keep their cards, in Ambient with the
  3-minute close. A non-interactive frontend under Auto gets the same refusal with the
  reason. Sub-sessions and Ambient run at the user's level, so under Auto they show no
  permission cards either. Questions, plans and proposals are not permission cards and stay.
- The level is shown as "Decide automatically, ask me in chat when unsure".

#### Sub-sessions: the parent's words are not the user's

A child's task and its follow-ups come from the parent agent. Counted as the user's words,
they would let the parent answer a refusal with "the user agrees", and the child's retry
would pass with no person involved. So:

- `RuntimeAPI.send(..., for_user=[...])` makes a message the launcher's
  (`Author.LAUNCHER`): a request (`Message.is_request`: it reads to the model as one, and
  gives the title and preview), but not the user's words (`from_user` is false). The list
  is what the user wrote in the launcher's conversation; the child's review counts it,
  older than what the user types into the child itself. It lives in the runtime only.
- `SubSessions` sends the task and every SendMessage that way, with the parent
  conversation's user words (`SubSessions.user_words`, which the desktop app and the
  headless frontend set with `frontends.sessions.user_words(runtime)`). The user words
  take effect when the message is delivered. Agent's description tells the parent that its
  own words do not count: for the user's OK it asks the user, then messages the child.

### Alternatives considered

- **Keep the card, with a timeout everywhere.** Ambient does this at the levels that ask;
  the work still stops for minutes per call, and a card opened later finds the moment gone.
- **Remember the refused call and let an identical retry through after the user's next
  message.** Saves a review, but the retry must match exactly, and a message about
  something else would let it through.
- **Suggest `propose` in the refusal.** A one-click card that does not block, but its click
  skips the review and adds a second way to approve; the user chose one way, in words.
- **Fall back to cards after repeated refusals** (Claude Code pauses auto mode after a run of
  denials). Brings back the wait this removes; the user asked for no cards under Auto.
- **Marking the parent's messages as Kaden's notices.** Simple, but the child's review
  would then see no request at all and refuse nearly everything outside its folder.
- **Keeping cards in sub-sessions under Auto.** A person decides, but the parent's call
  waits on a card in a conversation nobody has open.
- **Storing the user's words with the launcher's message.** Would survive a restart of the
  child, but needs a field in the archive's schema; a restarted child is stricter until the
  parent writes to it again, which fails closed.
- **Claude Code's refusal text word for word.** Parts of it name Claude Code's own tools and
  settings; Kaden keeps its structure in its own words.

### Consequences

- Under Auto nothing waits on the user: unattended work, Ambient and sub-sessions keep going.
- A wrong "no" costs a round trip in chat instead of a click, and a vague yes may not
  convince the review: the user then says plainly what to allow, or switches level.
- A sub-session is as free as the user's own words allow, and no freer: the parent agent
  cannot argue for the child's calls. A child started again on its conversation has no
  user words until the parent sends it a message.
- Without a card there is no "Always allow" under Auto: to save one, the user picks a level
  that asks.

## Protected paths

Status: implemented — writes to Kaden's own data, shell startup files and git's own files take no shortcut past the review or a prompt; reading secrets is no rule of Kaden's own, as Claude Code has them

### Problem

A rule that makes a call ask, without a review, whenever any of its arguments mentions a
credential file or Kaden's data folder (`always_ask`) is checked before a saved "always"
and before the automatic review, but not before a conversation grant, the read-only level
or the work folder's shortcut, though the docs say such calls "always" ask.
Checking it on those paths too does not work: it matches
words anywhere in the arguments, file contents and search text included, and
the data folder by its bare name, so Continuous (data folder `life`) would ask before
writing "my life" in a file of its own.

The user's rule for Kaden's permissions is that the less it asks, the better, and that
Kaden should do as Claude Code does. Claude Code has no built-in rule for reading secrets
(reading `.env` or `~/.ssh` runs unasked unless the user adds a deny rule), and protects
writes to a fixed list of paths: its own config (`.claude`), shell startup files and git
config. Those writes prompt even when an allow rule matches; in its automatic mode the
classifier decides them.

### Decision

- `review.protected(call, read_only, data_dir, work_folder)` answers why a call that can
  change something touches a protected path, or None.
  - Only calls of tools that are not read-only: a read is never protected.
  - Only what a call names as a place: the arguments whose name holds a word that says
    so (`path`, `file`, `filename`, `dir`, `directory`, `folder`, `cwd`, `target`,
    `destination`, `dest`, `dst`, `src`, `uri`, `to`, `location`), or a command (`command`,
    `cmd`), nested ones too, each string on its own. File contents (`content`,
    `new_source`), queries and messages are not looked at.
  - Protected: Kaden's data folders, its own and those of the instances it was started
    under (Continuous's and a sub-session's sit in the main Kaden's, whose settings,
    spending limit and hooks they must not change), passed down in
    `PROTECTED_FOLDERS_ENV` as the permission ceiling is; each by its paths and by its
    path below the home folder as segments (`.kaden`, `.kaden/life`), never by a plain
    word such as `life`, and without a work folder inside it (Continuous's home);
    shell startup files (`.bashrc`, `.bash_profile`, `.bash_login`, `.bash_aliases`,
    `.bash_logout`, `.profile`, `.zshrc`, `.zshenv`, `.zprofile`, `.zlogin`, `.zlogout`,
    `.envrc`, fish's `config.fish`, `environment.d`); git's own files: for a path, anything
    in a `.git` folder; in a command, what runs commands later (`.git/config`,
    `.git/hooks`), since `ls .git` or `--exclude-dir=.git` only read; and `.gitconfig`,
    `.gitmodules` and `~/.config/git`.
  - Links are followed: a path the call names (a relative one from the work folder) that
    leads elsewhere through a symbolic link is also checked where it leads
    (`review.leads_to`), since a file tool follows links and a harmless name in the work
    folder (`notes.txt`) can stand for `~/.bashrc` or Kaden's data. Commands are not
    resolved. The check reads the file system, so the runtime runs it off the event loop.
- In `Runtime._gate`, a protected call takes none of the shortcuts: not a saved "always",
  a conversation grant, or the work folder's. Under the automatic level it goes to the
  review, as Claude Code's classifier decides such writes; under the others it asks, with
  the reason on the prompt. A saved "never" still refuses it. The review has no rule of its
  own that asks without reviewing. The review is shown, after the call's arguments, where
  each of its paths leads through a link.
- Reading credentials is decided as any other call: a read of `.env`, `~/.ssh` or the
  keychain goes through the work folder's shortcut, the read-only level, or the review,
  whose prompt tells it to ask for keys. The user keeps them out with a "never allow".

### Alternatives considered

- **Check `always_ask` on every path.** What the docs promise; it matches words anywhere
  in the arguments, and it adds prompts the user does not want.
- **Keep secrets asking, outside the work folder only.** Stricter than Claude Code; the
  user chose to match it and to ask less.
- **Protect reads of Kaden's data folder too.** Claude Code does not protect reads of its
  own config; under the automatic level the review still refuses them unless the user asked.

### Consequences

- Fewer prompts: a read of `.env` or `~/.ssh` is never asked about without a check, and
  Continuous's writing about its "life" is never mistaken for Kaden's data.
- A secret the agent reads goes to the AI provider unless the user said "never allow";
  under the automatic level, the review refuses reading keys outside the work folder.
- A write to `.git`, a startup file or Kaden's data folder inside the work folder is
  reviewed or asked about.
- A link to a protected file, carried by a cloned project or made by a sandboxed command,
  does not take the shortcuts its harmless name would. A link inside a command
  (`echo x >> notes.txt`) is not followed.
- A command that changes a protected file without naming it (`git commit` writing
  `.git`, `git config --global`) is not caught, as with Claude Code's own rule.
- SPEC.md 16.4 and `docs/settings.md` say the same.

## Always allow for chained commands

Status: implemented — "Always allow" on a chained command saves one answer per part, and a chain runs without asking when every part is allowed, as Claude Code does

### Problem

"Always allow" on a shell command saves its program and subcommand (`git status`), so it
covers that kind of command from then on. A chained command (`cp a b && ls -la b`), or
one with a redirection or a substitution, is saved as its whole text: allowing "cp" would
let any chain that starts with cp run, whatever follows it. So the answer covers that
exact string only, which never comes again when the command holds a temporary file name
or a time. The user clicked "Always allow" on two such commands of Continuous's; both
saved answers are dead, and the button's label was the whole command, cut off.

### Decision

What Claude Code documents (code.claude.com/docs/en/permissions) is followed where
Kaden's saved answers overlap. Reading a command is strict: what cannot be read with
certainty is covered by no "always allow" and goes on to the permission level (the work
folder, the automatic check, a question).

#### Reading a command

- **Not read at all** (no allow covers it): a command with an unquoted newline, a `#`,
  a backtick, `$(`, `<(`, `>(`, a parenthesis or a here-doc (`<<`) anywhere in its text
  (false positives inside quotes are accepted); one `shlex` cannot read (an unclosed
  quote); one with an operator other than those below.
- **Split** with `shlex` (posix, `punctuation_chars`, `whitespace_split`, no comment
  characters) on the separators `&&`, `||`, `;`, `|`, `|&`, `&`.
- **Redirections:** a part may write only to `/dev/null` (`>`, `>>`, `2>`, `&>`) or join
  its outputs (`2>&1`); any other redirection leaves it uncovered. The answer is about
  the command, not where it writes.
- **A part's program:** leading `time`, `nohup`, `command` (bare), `nice` (bare) and
  `timeout <seconds>` are skipped; a wrapper with other options leaves the part
  uncovered. A part that starts with a variable assignment (`FOO=1 rm …`) is uncovered.

#### What an answer covers, and what is saved

- **An allow covers a chain only when it covers every part.** A rule covers a part when
  its words are the part's first words (compared as words, quotes removed).
- **A refusal covers a chain when it covers any part,** split coarsely, on every
  joining character (`api._CHAINED`), so `echo $(rm x)` still meets a refusal of `rm`.
- **"Always allow" saves one answer per part not yet covered,** each as a single command
  is saved: the program and its subcommand (`git status`); the whole part for a
  program that runs code given to it (`api._RUNS_CODE`: `bash`, `python`, `eval`, `find`,
  `awk`, `sed`, `make`, `ssh`, `su`, `sudo`, `xargs`, `source`, `.` and others)
  or whose second word is an option (`git -C x status`). With more than 5 such parts, or
  a command that is not read at all, there is no "Always allow".
- **"Never allow"** saves the whole command for a chain, as for a command not read at
  all; for a single command, what "Always allow" would keep. Refusing one part forever
  because of another would surprise.
- **The runtime chooses** the answers to save, once, when it asks: the question carries
  them (`Prompt.details`), the card's button names them ("Always allow cp, echo and
  ls", cut with "…" past 60 characters, all of it in the tooltip) and is not shown when
  there are none. They are saved together, in one settings update under the settings
  lock, each replacing any answer for the same command.
- **Unsandboxed calls:** an allow covers a command whether or not it runs in the
  sandbox, as Claude Code's rules do; a call that asks to leave the sandbox is still
  checked against the policy for leaving it.

Saved answers keep Kaden's format (`Bash: cp`).

### Alternatives considered

- **Not offering "Always allow" for chains.** Honest, but every chained command then
  asks again; Claude Code shows that per-part answers work.
- **`bashlex`** (a full bash parser, GPL-3.0, compatible with the AGPL) for splitting.
  More exact (nested structure, here-docs), but a dependency for what `shlex` with a
  refusal to read anything unusual already makes safe.
- **Allows that skip the sandbox's calls** (an allow from a sandboxed call not covering
  an unsandboxed one). Safer, but not how Claude Code's rules work, and the calls asked
  about are mostly the unsandboxed ones.
- **A built-in list of read-only commands that never ask** (Claude Code's `ls`, `cat`,
  `echo`, …). Kaden lets commands confined to the work folder run, and its automatic
  check judges the rest; a second list is not asked for.

### Consequences

- "Always allow" on a chained command keeps something that comes up again: `cp`, `ls`,
  `echo`, not one string with a temporary file name in it.
- A chain runs unasked only when every part is allowed; a refusal still refuses any part.
- Anything not read with certainty (a newline, a comment, a substitution, a subshell, a
  here-doc, a variable set in front, an unknown operator) is never covered: it is checked
  each time, and its card offers no "Always allow".
- Writing into a file with a redirection is checked each time, even for an allowed
  program; what a program writes through its own arguments (`cp` over any file) is
  allowed with it, as for a single command.
- A plain second word is a subcommand only for programs that have them: "Always allow" on
  `echo x` keeps `echo`, on `cp a b` keeps `cp`.
- `shlex` is not bash: unusual syntax may split differently from the shell; what it
  cannot read is never covered.

## A sandbox on each system

Status: implemented — the shell's sandbox is behind one interface, bubblewrap on Linux and Seatbelt on macOS, with the local services' sockets out of reach

### Problem

[Free in the work folder](conversations.md#free-in-the-work-folder) lets a
sandboxed command run without asking. Its sandbox has two gaps:

- **Linux: local services stay reachable.** The whole system is bound read-only, and a
  read-only bind does not stop `connect()` on a socket file. A command that runs unasked
  can reach `/run/docker.sock` (root on the machine, in effect), the system D-Bus
  (`/run/dbus/system_bus_socket`: polkit lets an active session power off, mount disks,
  change the network), the smartcard daemon, systemd's varlink services, an SSH agent
  under `/run`.
- **macOS: no sandbox at all.** bubblewrap is Linux only, so every command asks there.

Each system's way of confining a process is its own, and the code that uses the sandbox
should not need to know which one runs.

### Decision

A `Sandbox` protocol in `tools/shell_files/sandbox.py`, what the shell needs and not how a
system does it:

```python
class Sandbox(Protocol):
    def wrap(self, command, *, root, tmp, granted) -> list[str]: ...
```

`command` run so that it reads and writes `root` and `tmp` (an empty folder made for
that command by `ShellFilesTools._shell`, removed after it, its `TMPDIR`), reads `granted`
(files the user attached) and the system, and reaches nothing else listed in the table.
It starts in the folder the process is started in, inside `root`. `find()` is called once
when the module is built, off the event loop: it picks the backend this system has and
**probes** it by running `true` in it; a backend that fails the probe (missing,
user namespaces off, nested in another sandbox, a profile the system refuses) is `None`,
and commands ask. `sys.platform` appears only in `find()`.

The table of [free in the work folder](conversations.md#free-in-the-work-folder),
per backend:

| | Linux: bubblewrap | macOS: Seatbelt (`sandbox-exec -p PROFILE`) |
|---|---|---|
| Work folder | `--bind`, read and write | `file-read*`, `file-write*` in it |
| System | `--ro-bind / /` | `file-read*` everywhere not hidden below |
| Home folders | `--tmpfs` over `/home`, `/root`, the user's home | `/Users`, `/var/root`, the user's home not readable; their ancestors' metadata only, so paths resolve |
| `/tmp` | `--tmpfs /tmp`; the command's own `tmp` bound | `/private/tmp` and `/private/var/folders` hidden; the command's own `tmp` |
| Login session's services | `--tmpfs /run/user` (session bus, keychain) | `mach-lookup` denied except a short list of system services (directory lookups, logging, notifications, certificate trust, DNS-SD, preferences daemon, network configuration, fonts); not the Keychain (`com.apple.SecurityServer`), pasteboard, LaunchServices or Apple events |
| Local services | every socket file under `/run` covered with `/dev/null` (`connect()` is refused) | unix sockets denied except mDNSResponder's (DNS) |
| Writes | the work folder and `tmp` only | the work folder, `tmp` and `/dev/null`-like devices only |
| Environment | secret-looking names removed, `TMPDIR=tmp` | the same |
| Processes | `--unshare-pid` | signals and process info only within the sandbox |
| Network | as outside | as outside (IP) |

The `/run` sockets are found each time a command is wrapped (`sandbox.local_sockets`, in
a thread), so a service started after Kaden (Docker) is covered too. The walk stays on
`/run`'s own filesystem (a mounted disk under `/run/media` is not walked) and skips
`/run/user` (hidden whole) and folders the user cannot list, whose sockets the user cannot
find either.

**Abstract sockets are accepted as a gap.** Linux abstract unix sockets (X11's
`@/tmp/.X11-unix/X0`, some D-Bus setups) live in the network namespace, not the
filesystem; only `--unshare-net` closes them, and that takes the network away, which
[free in the work folder](conversations.md#free-in-the-work-folder) declined. A
sandboxed command can therefore talk to an X server that accepts the user without a cookie
(XWayland with `si:localuser`). macOS has no abstract sockets.

### Alternatives considered

- **Close the Linux gap only, macOS keeps asking.** Less code, but macOS users get a
  prompt for every command, the case the work-folder level exists to avoid.
- **Hide only `/run/docker.sock` and `/run/dbus` by name.** Covers the two known cases,
  misses the rest (`/run/pcscd`, `/run/ssh-unix-local`, systemd's varlink sockets,
  `/run/podman`), and each new service would be a new hole.
- **Hide all of `/run`.** Simplest, but `/etc/resolv.conf` often links into `/run`
  (systemd-resolved, NetworkManager) and NixOS keeps its whole system there; DNS or
  every program would break.
- **A seccomp filter refusing `socket(AF_UNIX)`**, as Claude Code's Linux sandbox does.
  Closes abstract sockets too, but needs a BPF program per architecture of our own (or a
  binding to libseccomp that is not on PyPI in maintained form), and breaks programs that
  use unix sockets internally.
- **`--unshare-net` with a proxy for the network.** The strongest; it needs a proxy of
  our own and breaks programs that ignore proxy variables.
- **A denylist of mach services on macOS** (everything but the Keychain). Fewer programs
  break, but `open` (LaunchServices) and `osascript` (Apple events) start programs outside
  the sandbox, and the pasteboard is the user's clipboard: an allowlist is the only one
  that stays shut as macOS adds services.
- **Landlock, or a container.** Declined in
  [free in the work folder](conversations.md#free-in-the-work-folder) for the
  same reasons.

### Consequences

- **macOS commands run unasked in the work folder**, as on Linux.
- **Tests.** The boundary test (`test_a_sandboxed_command_cannot_leave_the_workspace`:
  writing outside, the home folder, the session bus, the system bus, every socket under
  `/run`) runs against whichever backend `find()` returns. The Seatbelt profile is tested
  row by row as text (`tests/test_sandbox.py`) and `find()`'s choice with fakes, on any
  system; the profile itself runs only on the `macos-latest` CI job, where `find()` must
  return Seatbelt (a profile macOS refuses fails the probe there).
- **A wrong profile is a security bug** (as for bubblewrap), and no one has run it on a
  Mac by hand. A profile macOS refuses fails the probe and leaves commands asking, which
  is safe.
- **Hard links on macOS are unchecked.** A command could link a file of the user's that
  is visible (outside the hidden folders, such as one under a user-owned `/usr/local`)
  into the work folder and write it through the link; on Linux the work folder is a bind
  mount of its own and the link fails.
- **A socket that goes away** between the walk and bubblewrap's start makes that command
  fail; it is run again.
- **Programs that need a mach service not on the list fail** in the sandbox on macOS;
  the agent asks to run them outside, as for a tool in the home folder.
- `sandbox-exec` is deprecated by Apple, though Chrome, Claude Code, Codex and Gemini CLI
  rely on it; if it goes, the probe fails and commands ask.
- Programs on macOS that ignore `TMPDIR` and write to `/tmp` fail in the sandbox.
