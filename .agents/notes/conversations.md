# Conversations

A conversation is the unit the user works in: they can have many, start a new one or
continue from an old one, rename, archive and delete them. Each wakes by itself when its
background work finishes, has its own work folder, in which the agent works without
asking, and takes files the user attaches to a message. Related:
[desktop app](desktop-app.md#a-qt-desktop-app),
[continuous](continuous.md#one-kaden-that-lives-continuously),
[memory as notes](memory.md#memory-as-notes).

## Autonomy in every conversation

Status: implemented — Continuous Mode is retired; every conversation wakes when its background work finishes, and the user controls what the agent sees

### Problem

Kaden had two operating modes. Session Mode was an ordinary chat with many
conversations. Continuous Mode was one conversation per instance that never ended: the
agent could `idle()`, keep background work running, and wake itself when that work
finished (Agent-Controlled activation).

The real value of Continuous Mode is that autonomy, and autonomy does not need a separate
mode. What the mode added besides autonomy worked against the user:

- **The user could not curate what the agent sees.** A model is only as good as its
  context, and choosing that context is the user's main lever. A continuous agent had one
  conversation forever. A derailed thread, a wrong assumption or a finished project stayed
  in its summary and long-term memory, and the archive rule ("never delete") meant it was
  never really gone. There was no fresh start short of a new data folder.
- **Long-term memory was invisible and fixed.** Memory extracts "durable facts" during
  compaction. The user could look at them but not correct, add or remove one. A wrong fact
  was carried into every later conversation of that mode.
- **Two modes doubled the concepts.** A mode picker at launch, a mode fixed per process,
  separate stores, budgets, locks and logs per mode, `peek_other_mode` to bridge them, and
  "run two windows to use both". Non-technical users, the audience of the desktop app,
  should not have to understand any of it.

Separately, conversations could not be managed. Titles were always empty, and renaming and
deletion were out of scope. A long conversation list quickly became unusable.

The guiding principle: **the user controls what the agent sees.** Fresh starts at any time,
continuity when asked for, long-term memory the user can see and change, and the one useful
part of autonomy, carrying on when background work finishes, in every conversation rather
than in a mode of the whole instance.

### Decision

#### One kind of conversation

Every conversation is what a session was: the user can have many, open any of them, and
start a new one when no operation is outstanding. One process runs one agent with one open
conversation.

`Mode` and `Activation` are gone from the contracts (`api.py`, Draft 3). Every signature
that took a mode lost it: `Memory.create_conversation`, `list_conversations`, `search`,
`StartOptions`, `AgentConfig`, `ConversationInfo`. What was per (data folder, mode) is per
data folder: `instance.lock`, `usage.json` and `events.jsonl`.

#### Every conversation wakes when its background work finishes

There is no autonomy setting. When a cycle ends, the wake set is every outstanding
operation; once all of them have terminated the runtime starts the next cycle by itself,
so the agent reports on work it started without the user asking whether it is done.
Besides this, only a step of its plan falling due (a reminder) and a life
([Continuous](continuous.md#one-kaden-that-lives-continuously)) wake the agent without a user message.

- The system prompt and the tools are the same for a conversation's whole life.
- `start()` always leaves the agent IDLE. A resumed conversation has no pending wake-up,
  so it never runs before the user sends a message or activates it; a life's is woken
  again at the times it chose.
- Stop clears a pending wake-up.
- `activate()` is allowed in IDLE for every conversation.
- Permissions and budgets apply to a woken cycle exactly as to a user-started one.

#### Fresh starts and continuity

- **New conversation** is a fresh start: no messages, no summary, long-term memory
  included.
- **Continue from** (`StartOptions.seed_from`) starts a new conversation that knows where an
  earlier one left off. `ConversationInfo.seed_from` records the source. On the new
  conversation's first `maintain`, `SqliteMemory` runs the compaction prompt on the
  source's current summary and as much of its verbatim tail as the light model takes, and
  stores the result as the new conversation's first summary. This runs inside the first
  authorized cycle and is metered. The source is untouched.

#### Long-term memory the user can see and change

One set per store, shared by every conversation, which the user can see and edit and the
agent writes. Its form (a profile and topic notes, saved after each answer) is decided in
[memory as notes](memory.md#memory-as-notes). The `RuntimeAPI` commands (`notes`,
`save_note`, `delete_note`) are allowed in any state, apply from the next assemble, emit
`MemoriesChanged` and are logged by id, without text. They are optional in Memory: the
base class raises `NotImplementedError`, which the runtime re-raises as "this memory module
cannot edit memories", and frontends hide the controls.

#### Searching other conversations

`peek_other_mode` is removed. `recall` takes `scope: "conversation" | "all"`. `"all"`
searches the open conversation and every conversation that is not archived. `Memory.search` takes
`conversation_ids` (None = all), so the runtime decides the scope and Memory stays free of
that policy.

#### Managing conversations

- **Automatic titles.** `maintain` writes a title for an untitled conversation from its
  first user message: a light-model call capped at 20 output tokens. A CoreError or an
  empty answer leaves the title empty for a later `maintain`; the write only fills an empty
  title, so a user's title is final. Until then `ConversationInfo.preview`, the start of
  the first user message, is what frontends show.
- **Rename** (`rename_conversation`; an empty title clears it), **archive**
  (`archive_conversation`; hidden from `list_conversations()` unless `include_archived`, and
  from `recall(scope="all")`; the open conversation stays open) and **delete**
  (`delete_conversation`, below). Each emits `ConversationUpdated(info)` or
  `ConversationDeleted(id)` and is logged without titles. Metadata changes go through one
  Memory method, `update_conversation`, and are not part of the append-only transcript
  archive.

#### Deletion

The archive is append-only except for deletion the user asks for. Archive and forget
control what the agent sees; deletion controls what the disk keeps.

- `delete_conversation(id)` erases the conversation's messages, summaries, search index
  entries and metadata. Long-term entries that came from it stay, their source set to
  None: a fact the user asked Kaden to remember outlives the chat it was said in, as
  saved memories do in other assistants, and the Memory screen is where facts are
  removed. The delete confirmation says so.
  It is refused for the open conversation, which is also the only one that can have
  outstanding operations. Frontends let the user delete the open conversation anyway: they
  start a new chat first (refused while the agent works, like any switch), then delete the
  old one. It is backed by the optional `Memory.delete_conversation`; without
  it the runtime says "this memory module cannot delete conversations".
- A conversation seeded from a deleted one keeps its own summary; its `seed_from` becomes
  None.
- `SqliteMemory` runs with `PRAGMA secure_delete = ON`. Deletion happens in one
  transaction: the conversation is listed in `erasing`, which the no-delete trigger on
  `messages` exempts; each message is removed from the contentless FTS index with its
  original text (so `codec.searchable_text` cannot change without a new schema version);
  everything else is deleted; the FTS index is optimized so no segment keeps
  the terms. Deletion and forgetting then checkpoint the write-ahead log (`TRUNCATE`).
- The event log holds no content, so deletion leaves nothing there: messages, tool calls
  and results are logged by id, kind and size, and titles, previews and the system prompt
  are left out.
- Docs say what deletion does not reach: backups and other copies outside the data folder,
  and what the AI provider already received.
- Frontends ask for confirmation naming the conversation and say it is permanent.

#### Stored data

`SqliteMemory` refuses a store of another version. Lock, usage and
event log are one each per data folder. Kaden carries no code for data folders or
command-line flags of the per-mode versions.

#### Frontends

- **Desktop app.** The sidebar shows titles and offers rename, continue from, archive and
  delete; the spending is shown above the conversation; a Memory window lists, adds, edits and forgets entries. See
  [Desktop app](desktop-app.md#a-qt-desktop-app).

### Alternatives considered

- **An Autonomous mode per conversation** (a switch that woke the agent after background
  work and told it to work without asking). Built and removed. Once waking up applied to
  every conversation, the switch changed one paragraph of instructions; the user can say
  the same in the chat or in the instructions in Settings. Two variants were dropped on
  the way: switching at any time (each switch changed the system prompt and the tools
  mid-conversation, so Claude rejected its earlier thinking blocks and the prompt cache
  was lost) and choosing only before the first message (a lock to explain for no
  behavior).
- **Holding background results until the user's next message.** The agent then never
  acts unprompted, but a user who asked for something slow has to ask "is it done?", which
  reads as the agent forgetting. A wake-up only follows work started in that conversation
  and is bounded by the spending limit.
- **An `idle()` tool for the agent to end its cycle**, optionally naming the operations to
  wait for. Claude Opus 5.5 returns text that precedes a tool call as a hidden progress
  note, so an agent that replied and then called `idle()` appeared to say nothing; told
  not to, it still did. Ending a turn without tool calls already ends the cycle. The cost
  is that the agent waits for all of its background work, never a part of it.
- **A goal loop** (the runtime checks after each turn whether a stated goal is met and
  sends the agent back to work). The one thing that would make an autonomous mode differ
  in behavior without touching permissions. Built later as goals, and removed with them
  ([duties](continuous.md#duties)).
- **Loosening permissions for hands-off runs** (read freely, or anything inside the work
  folder). The shell tool is not a sandbox, and the permission level stays one setting, in
  Settings.
- **Timed wake-ups with no message from the user** (an agent that looks around and acts
  under standing instructions). A different product, closer to a scheduled assistant;
  open-ended spending and no task to finish.
- **A Remember switch per conversation** (off = a private chat that neither uses nor adds
  to long-term memory and cannot search other conversations). The user did not ask for
  it; forgetting an entry and deleting a conversation already cover what the agent keeps.
- **Keep Continuous Mode and add conversation management to sessions.** The smallest
  change. It leaves the unresettable conversation, the invisible long-term memory and the
  two-mode concepts in place, which are the problem.
- **Keep Continuous Mode with a "start over" command.** A reset would be a new
  conversation under another name, plus a mode picker, separate stores and
  `peek_other_mode`. One kind of conversation gives the same thing with fewer concepts.
- **Several conversations running at once in one process, or one lock per conversation so
  two processes share a data folder.** This would let one conversation work
  while the user chats in another, which the two-process setup allowed. A multi-agent
  runtime contradicts "one agent per process" and changes every `RuntimeAPI` command.
  Per-conversation locks need the budget file to be shared safely between processes. Both
  are larger than this change; running a second instance with its own data folder still
  works, without shared memory.
- **Titles from the first message only, with no inference.** Free and deterministic, and
  it is the fallback (`preview`). Model-written titles read much better in a long list, for
  one small light-model call per conversation.
- **Learning facts only during compaction.** Most conversations never grow long enough to
  be compacted; how memory learns is now decided in
  [memory as notes](memory.md#memory-as-notes).
- **Editing long-term memory rows in place.** Simpler, but an edit would silently replace
  what the agent had learned. Revisions keep each change visible and allow an undo later.
- **Erasing what a conversation taught long-term memory with it.** Built first: deleting would leave
  nothing of the chat behind. In use it erased the user's name, which they had asked Kaden
  to remember, and that surprised the user; a saved fact is a standing instruction, not
  part of the chat. Erasing both stays two visible steps (delete, then forget).
- **Archive and forget only, no deletion.** Keeps the archive strictly append-only, so
  nothing is ever lost by accident. But anything sensitive pasted into a chat would stay on
  disk forever, and the user would control what the agent sees but not what Kaden keeps.
  Deletion is explicit and confirmed, so accidental loss stays unlikely.
- **Deleting single messages.** Finer control, but a hole in a transcript breaks the
  pairing of tool calls and results, and summaries already include the message. Deleting
  the conversation is the unit that leaves nothing inconsistent.
- **Keeping migration code for the per-mode versions** (schema 2 stores, per-mode usage,
  lock and log files, `--mode` and `--activation`). The only data folder those versions
  wrote has been converted, so the code would never run again.

### Consequences

- **One coordinated break.** Every module, the desktop app, the launcher and most
  tests changed together, under contract Draft 3. Nothing outside this repository
  implemented the contracts, so nothing else broke.
- **The user curates the context.** New, Continue from, archive, forget and delete
  each change what the agent sees; long-term memory is visible and correctable.
- **Deletion is real but bounded.** Content is overwritten in `memory.db` and the
  write-ahead log, and the event log never holds it, but backups and the provider are out
  of reach. The write-ahead log cannot be emptied while another connection reads the
  store: the checkpoint is then logged as incomplete, and erased text may stay in
  `memory.db-wal` until the next one. One process per data folder (the instance lock)
  makes that rare. The content-free log is less useful for debugging what the agent said or ran;
  the conversation itself has that until it is deleted.
- **Forgetting a fact is deleting its note.** The messages it came from stay, so the
  agent can write it again from them; the user then deletes that note too.
- **The agent can spend without a new message.** A wake-up costs a cycle the user did not
  start by hand. It follows only work the user asked for, budgets apply, and the desktop
  app shows spending above the conversation.
- **The side-by-side setup is gone.** A user who ran a continuous agent next to a session
  in one data folder now runs two data folders, without shared memory.
- **Titles cost a call.** Each new conversation spends one small light-model call, metered
  like any maintenance.

## A folder per conversation

Status: implemented — each conversation has its own work folder, chosen when it starts

### Problem

Kaden had one work folder for the whole app: the Tools' `root`, a module setting that
applied at the next start. Work is organised by project, so a user who wanted the agent in
another project changed Settings, restarted, and every conversation then pointed at that
folder, the old ones included. A conversation about one project should stay with that
project's folder, and starting work somewhere else should be one click, not a restart.

### Decision

#### Conversations keep their folder

- `ConversationInfo.folder` is the conversation's work folder, an absolute path; None
  means the Tools' default and occurs only with Tools that have a fixed folder.
  `Memory.create_conversation(..., folder=)` stores it. SqliteMemory has a `folder`
  column.
- `StartOptions.folder` picks the folder of a new conversation (ValueError with
  `conversation_id`, or when it is not a folder). Without it the new conversation gets the
  `seed_from` conversation's folder, else `Settings.work_folder`, stored as a path, so
  changing the default later moves no conversation.

#### Tools follow the open conversation

- `Tools.use_folder(folder: Path | None)` is optional. The runtime calls it in `start()`,
  before any call of that conversation and with no operation running (start already
  requires that). None means the module's default. The base class raises
  NotImplementedError: such a module has one fixed folder, and `StartOptions.folder` is
  refused.
- `ShellFilesTools.use_folder` sets the root, the boundary check and the sandbox for that
  folder, creating it when missing (a folder deleted since, or a new default). If it
  cannot, `start()` raises ValueError naming the folder and creates nothing.
- The bubblewrap command is built per folder (`_sandbox`); whether bubblewrap works is
  tested once at construction (`_bwrap`).

#### The default folder applies live

`Settings.work_folder` is the folder new conversations get. The runtime hands the folder
over at every `start()`, so changing it needs no restart: it applies to the next new
conversation and does not set `restart_needed`.

#### Frontends

- **Desktop app.** A new chat shows a folder button: recent folders and a folder picker,
  and a chat starts in the one chosen (`Controller.new_in_folder`); an unused chat left
  behind was never stored (a new chat is a draft until its first use). The chat is not used before
  a folder is chosen for it
  ([a desktop chat is given its folder](#a-desktop-chat-is-given-its-folder)).
- `frontends.common.folder_path` shows paths with `~` for the home folder.

### Alternatives considered

- **Passing the folder with every call** (`ToolContext.work_folder`, `confined(call,
  folder)`). Stateless, but two signatures change for a value that is fixed for a
  conversation's whole life, and one agent per process already means one folder at a time.
- **Changing the folder of a running conversation.** Earlier tool results, paths and the
  agent's plan refer to the old folder; a new conversation in the other folder, or
  "Continue from" with a folder, is clearer.
- **Keeping the default folder a module setting with a restart.** Consistent with the
  other Tools options, but a restart for something the runtime can apply at the next
  `start()` is the friction this decision removes.

### Consequences

- Switching projects is one click or one command, and an old conversation reopens where it
  worked, after a restart or a change of the default.
- `Tools` gained an optional method, and `start()` can now fail for a folder that cannot
  be created.
- **The `folder` column is part of the store's schema version** (`SCHEMA_VERSION` in
  `memory/sqlite/memory.py`): a store without it is refused, and Kaden carries no
  migration code.
- **A deleted folder is recreated empty** when its conversation reopens; the agent may be
  confused that its files are gone. The folder is shown, so the user can see why.

## A desktop chat is given its folder

Status: implemented — a new chat in the desktop app works nowhere until the user chooses its folder

Changes the desktop part of [a folder per conversation](#a-folder-per-conversation).

### Problem

Started from the app menu, the desktop app has no meaningful current folder. It fell back
to `~/Kaden`, which it created, so every chat the user had not placed worked there:
files of unrelated tasks piled up in one folder the user never chose, and the project a
chat belonged to was a guess. The user compared it with Claude's desktop app, where a
session is always started on a folder the user picks, and asked for the same.

### Decision

- **No folder of the app's own.** `kaden-desktop`, the window launcher (`kaden/window.py`),
  starts its Tools in the folder it is started in, or the saved work folder, as `kaden`
  does. `~/Kaden` and `run_frontends(default_root=)` are gone.
- **A new chat asks.** `Controller.folder_picked` is true for a chat opened with a
  folder, a conversation id or `seed_from`, and false for a plain new chat. While it is
  false and the chat is unused, the folder button reads "Choose folder", the title has
  no folder tooltip, and sending a message opens the folder
  menu instead (`MainWindow._offer_folders`); what was typed stays in the box.
- **Choosing** is the existing menu: recent folders and "Choose folder…". The folder the
  draft happens to have can be chosen too.
- **Nothing to set beforehand.** The desktop Settings and the welcome have no folder
  field. `Settings.work_folder` remains the runtime's default for a new conversation.
- Tools with one fixed folder (`ConversationInfo.folder` None) are not asked about.

### Alternatives considered

- **Start a new chat in the folder used last.** One click less, and what
  [a folder per conversation](#a-folder-per-conversation) chose in spirit. The user was
  offered it and chose asking every time: the folder is then always a decision, never an
  inheritance.
- **Keep `~/Kaden` as the fallback.** The problem above.
- **Fall back to the home folder.** Nothing in the home folder counts as inside the work
  folder ([free in the work folder](#free-in-the-work-folder)), so every
  action would ask.

### Consequences

- Every new chat costs one click before the first message.
- No folder appears in the user's home that they did not make.

## Free in the work folder

Status: implemented — by default the agent works without asking inside its work folder, which file tools check by path and the shell enforces with a sandbox

### Problem

An agent that asks before each file it writes and each command it runs is tiring to use,
and a task cannot run while the user is away. The natural rule is "do what you like in
your own folder, ask before touching anything else".

The work folder was not a boundary, so that rule could not be offered:

- The file tools accepted any path. A relative path landed in the work folder, an
  absolute one (`~/.ssh/id_rsa`) was read or written as given.
- The shell tool started in the work folder, and its commands reached everything the
  user's account could.

Not asking "inside the work folder" would have meant not asking at all.

### Decision

#### A permission level: free in the work folder

`PermissionPolicy.ALLOW_WORKSPACE`, shown as "Work freely in the work folder, ask before
anything else". A tool call that is **confined** runs without asking; every other call
prompts, read-only ones included. The default, `auto`, builds on it: confined calls run the
same way, and the others are reviewed first
([automatic permissions](permissions.md#automatic-permission-handling)).

| Level | Runs without asking |
|---|---|
| `deny` | nothing |
| `ask` | nothing |
| `allow_read_only` | read-only tools, on any path |
| `allow_workspace` | confined calls |
| `auto` (default) | confined calls, and the calls a review allows |

That is also the strictness order used for an inherited ceiling. Loosening to it in a
running instance is confirmed like any loosening.

#### Tools say whether a call is confined

Only the Tools module knows its work folder and what a call touches, and the runtime owns
the decision. `Tools.confined(call) -> bool` is optional: the base class returns False, so
a Tools module that does not implement it behaves under `allow_workspace` as under `ask`.
The runtime calls it before the permission decision; an exception counts as False.
The permission prompt's `confined` carries the answer to the frontends, whose prompts say whether
the call stays inside the work folder or can reach outside it.

#### File tools: by path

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

#### Shell: a sandbox

The shell tool (`Bash`) takes an argument, `dangerouslyDisableSandbox` (default false).

- **Sandboxed** when the sandbox works: the command runs under
  [bubblewrap](https://github.com/containers/bubblewrap) on Linux or Seatbelt
  (`sandbox-exec`) on macOS, and the call is confined. The tool's description tells the
  model what the sandbox hides.
- **`dangerouslyDisableSandbox: true`**, or no working sandbox: the command runs with the user's rights
  and is not confined, so it prompts.

Inside the sandbox (`shell_files/sandbox.py`; how each system does it is
[A sandbox on each system](permissions.md#a-sandbox-on-each-system)):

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

#### A work folder that cannot be a boundary

When the work folder is `/`, the user's home folder, or contains it, nothing is confined
and every call prompts. A terminal start in `~` is such a folder; the desktop app has the
user choose each chat's folder.

### Alternatives considered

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

### Consequences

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

## Attachments

Status: implemented — the user drops files into a message: images and PDFs the model sees, text files it reads

### Problem

A message was text only. To show the agent a screenshot the user had to describe it, and
to give it a file they typed its path and, when the file was outside the work folder,
answered a permission prompt. The user wants to drop files into the chat, as in Claude's
apps (2026-11-12), with a small preview above the message box for images.

### Decision

- **Three blocks** in a user message (`api.py`): `Image(media_type, data, name)`, the
  picture itself, base64; `Document(path, data, text, pages)`, a PDF with the text of its
  pages; and `File(path, text)`, a text file with its content, or with `text` None when
  it is binary or too large to include. `api.attachment_text` is how each reads as text.
- **`RuntimeAPI.send(text, files=())`** takes the paths of the files the user attached.
  The runtime does not read them: it asks the Tools modules in order for each
  (`Tools.attach(path)`, optional) and puts the first answer into the message. With no
  module that implements it, a file goes as a `File` by its path alone. A path that
  cannot be read raises ValueError and nothing is sent. The text may be empty.
  `MessageQueued` carries the attachments of a message sent while the agent works.
- **The built-in Tools read them** (`tools/shell_files/attachments.py`, in a thread): an
  image (PNG, JPEG, GIF, WebP, up to 5 MB) becomes an `Image`; a PDF (up to 20 MB and 600
  pages, read with pypdf) a `Document`; a Word, Excel or PowerPoint file (.docx, .xlsx,
  .pptx, up to 20 MB) a `File` whose text is the document converted
  (`shell_files/office.py`); a file that decodes as UTF-8 (up to 200 kB) a `File` with its
  content; anything else a `File` without. Attaching is the user's own act, so no
  permission is asked and the file may lie outside the work folder; a relative path is
  taken from the work folder.
- **Cores.** Anthropic sends an `Image` as a base64 image block, a `Document` as a
  base64 document block ahead of the message's text (the model reads its text and sees
  each page), and a `File` as text. Other providers get a `Document`'s extracted text. The
  OpenAI-compatible Core sends an image part, or `attachment_text` in its place for a
  profile whose models take no images (`Profile.images`, off for DeepSeek).
- **Memory** stores both through the generic codec, without a schema change. Image data is
  left out of the search index; a file's text is in it. Summaries and search hits show
  `attachment_text`, shortened like tool output.
- **The context budget** counts an image as about 1500 tokens (`budget._IMAGE_TOKENS`),
  and a PDF as its text plus that much per page.
- **A tool can return pictures and PDFs** with its text: `ToolOutput.attachments`, kept on
  the `ToolResult` block (`Image` and `Document`). Anthropic takes them inside the tool
  result. For the OpenAI-compatible Core a tool message is text, so a PDF goes as its
  text there and a picture in a user message right after the tool results (or as a line
  of text for a profile without vision). A result that arrives late, from a backgrounded
  call, is a text block in a user message and only names them.
- **The file tool** uses that (`Read`): a picture is shown to the model; a PDF is
  read as the text of its pages under `[Page n]` marks, and with `view` goes as a
  document of the pages asked for, at most 20 per call, with that text; Word, Excel and PowerPoint files are converted to text and read by
  lines like any text file. This is how the agent looks at what it finds by itself, and
  it is an ordinary tool call, under the usual permissions.
- **Two ways in, on purpose,** as in Claude's apps: what the user drops goes straight into
  their message (`Tools.attach`: no model step, no permission prompt), and what the agent
  opens comes back as a tool result.
- **`shell_files/office.py`** converts those three with python-docx, openpyxl and
  python-pptx, for both the attachment and the file tool.
- **The desktop app** takes files dropped anywhere on the window or pasted into the
  message box, and a picture pasted from the clipboard, which it saves to a temporary
  folder first. They wait in a strip above the text (`AttachmentStrip`): a 56 px preview
  for what Qt can load as a picture, the name otherwise, each with a ✕. A sent message
  shows its pictures (at most 260 px) and its files' names.

### Alternatives considered

- **Send only the path and let the agent open it.** No contract change, but the model
  cannot look at an image through a file tool, a file outside the work folder asks for
  permission, and a sandboxed shell cannot see it at all.
- **A `Tools.attach` grant** that makes reading a dropped file count as confined. Keeps
  the content out of the transcript, but ties the feature to one Tools module's file tool
  and still does not show images.
- **The runtime reads the files itself.** Built first (`runtime/attachments.py`, with the
  Office conversion in a module beside `api.py` so that the file tool could share it).
  It works, but the runtime then knows file formats and size limits, which is not
  orchestration, and a Tools module that works somewhere else (another machine, a
  container) could not read attachments its own way.
- **The frontend reads the files and sends their bytes.** The headless channel would
  carry megabytes of base64 per message, and every frontend would repeat the reading and
  the limits.
- **A PDF as its extracted text only.** Works with every provider and needs no block of
  its own, but loses what Claude reads from the pages themselves: tables, charts, scans.
  The text is kept in the block as the fallback.
- **One way in: a dropped file as a path the model opens with `Read`.** The runtime
  would treat attachments like any tool call, with no `Tools.attach`. But every attachment
  would cost a model step, a file outside the work folder would ask for permission
  (unless attached paths were pre-approved, which is special treatment again), and the
  model might not open it.
- **`Read` shows a PDF's pages by default,** as Claude Code's Read does. Built first;
  but most PDFs read fine as text at a fraction of the cost, so the pages are on request.
- **Tool results that stay text.** No contract change, but the agent could not look at a
  picture in a project or a scanned PDF it found.
- **Office files through a skill**, the agent running a converter in its shell. No code
  and no dependencies, but it needs the converter installed and the sandbox to see the
  file, and a dropped file would still arrive as a bare path. The user asked for them to
  work like the rest.
- **markitdown**, one library for many formats. It brings pandas for spreadsheets; the
  three libraries used are what it wraps, without that.
- **One `Attachment` block for both.** Cores and frontends would switch on the media type
  everywhere; two blocks say what each is.

### Consequences

- Checked with Opus 5.5: a dropped picture and a text file were both described correctly
  in one reply, for about 6 cents; a two-page PDF was answered from correctly, with its
  page count, for about 7 cents.
- **Cost.** An image is billed as tokens with every request of the conversation; the
  provider's cache softens it. A text file's content is in the transcript once, like any
  message.
- **The archive grows** by every attached image, kept in full as the archive is.
- **Models without vision** only learn that an image was attached.
- What can be attached depends on the Tools module: one without `attach` leaves every
  file a bare path.
- A file that is attached by path only is read by the agent's tools under the usual
  permissions, so one outside the work folder still asks.
- Checked with Opus 5.5: asked to open a picture and a PDF with its file tool, it described
  the picture and quoted page 2 of the PDF, for about 8 cents.
- A PDF read by the tool costs only its text unless the agent asks to view the pages,
  which costs what they cost as images; a PDF without text says to view it.
- A PDF is stored twice over in the archive: its bytes and its text.
- pypdf, python-docx, openpyxl and python-pptx are dependencies.
- An Office file reaches the model as text only: its formatting, pictures and charts do
  not, and a formula comes as its last saved value.
- Not built: the old binary formats (.doc, .xls, .ppt), resizing a picture that is too
  large, and a file picker button.

## State when the duration budget runs out

Status: proposed — SPEC.md says which state and events follow when an exhausted duration budget cancels running operations

### Problem

SPEC.md section 9 says an exhausted duration budget cancels running operations as Stop
does, and that the agent fails with a budget error once they have ended or been abandoned.
It does not say whether the agent passes through STOPPING, whether `StopStalled` is
emitted, or what happens to an idle agent with only background operations. The runtime
does this meanwhile: no STOPPING and no `StopStalled` (it is not the user's Stop);
abandonment is reported by `ToolFinished(ABANDONED)`. Inside a cycle the next budget
check fails the agent with `Failure(BUDGET)`; an idle agent fails with it at once, and the
cancelled outcomes are still appended as `OperationResult`s.

### Proposal

SPEC.md section 9 and the `StopStalled` docstring in `api.py` state the runtime's current
behavior as the contract.

### Alternatives considered

- **Treat it as a Stop** (STOPPING, then `StopStalled` for calls that do not end). One
  path for both, but a frontend would show a Stop the user never asked for.

### Acceptance criteria

- SPEC.md and `api.py` name the state and events, and a runtime test covers the idle case.

### Risks

- None known: it writes down what the runtime does.
