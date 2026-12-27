# Tools

The tools the agent calls to act. The runtime, Memory and any number of Tools modules
offer them, and the runtime routes each call to the module that offered it. The built-in
Tools module (`shell-files`, "Shell, files and web") offers the shell, file and web tools
under Claude Code's names and parameters; tool servers (MCP) are one more Tools module.

## Modules provide tools

Status: implemented — Memory and any number of Tools modules offer tools, routed by the runtime; MCP servers are one more Tools module

### Problem

Only two places offered tools: the one Tools module, and the runtime's built-ins (`recall`,
`remember`, `forget`, `TaskOutput`, `TaskStop`). That caused three problems:

- **Memory logic sat in the runtime.** `remember`, `forget` and `recall` are memory
  features, but the runtime decided their wording, when two facts count as the same, and
  how `forget` finds a fact by its text. A different Memory module could change none of it,
  and the runtime had to know long-term facts exist at all.
- **Tools could not be added without code.** Adding and removing tools through MCP servers
  is common practice in agent apps (Claude, ChatGPT, Cursor, VS Code). Kaden ran exactly
  one Tools module, so an MCP module would have replaced shell, files and web instead of
  adding to them.
- **Other modules had tools to give but no way to offer them.** A Core could expose the
  provider's own server tools; a Frontend could offer tools only an interface can run.

### Decision

#### Who offers tools

- **The runtime** offers only the tools about its own operations (`api.BUILTIN_TOOLS`,
  `api.DUTY_TOOLS`, `Skill` and `ToolSearch`: see
  [all of Claude Code's tools](#all-of-claude-codes-tools)). Their names are reserved
  (`api.RESERVED_TOOL_NAMES`).
- **Memory** may offer tools: optional `Memory.list_tools()` and `Memory.execute(call,
  ctx)`. `kaden.memory.tools` has `recall`, `read_around` and the note tools (`read_note`, `save_note`,
  `forget_note`, see [memory as notes](memory.md#memory-as-notes)), built only on the
  Memory contract, with their wording and title matching; the SQLite Memory offers them. A module that cannot edit long-term memory offers `recall` and `read_around` only, and one
  that offers nothing gets no memory tools.
- **Tools modules**, any number of them, in configured order.

Core tools are offered by `Core.list_tools` ([provider web search](providers.md#the-providers-own-web-search)).
A Frontend offers whole Tools modules with `Frontend.tools()`, after every other module's
([sub-sessions](subagents.md#sub-sessions)).

#### The runtime routes

- Before each request the runtime lists the runtime's tools, then Memory's, then each
  Tools module's (`Runtime._offered_tools`). A name already offered is dropped from the
  later module and logged (`duplicate_tool_dropped`). Each call goes to the module that
  offered its name.
- Memory tools run like the runtime's own: never gated, outside the tool-call budget, and
  cancelled by Stop. They read and change only Kaden's memory, which the user manages in
  the Memory window. After one that is not read-only the runtime emits `MemoriesChanged`.
- A Tools module's call is judged (`confined`) and run by the module that offered it.
  Every Tools module that takes folders gets the conversation's folder; all are closed at
  shutdown.
- `ToolContext.conversation_id` names the open conversation, which `recall`,
  `read_around` and `save_note` need.

#### MCP

- `kaden.tools.mcp` is a Tools module over the official `mcp` SDK. Each server is a
  command Kaden starts or a URL, held open by a task of its own (the SDK must open and close
  a connection in the same task). Tools are named `mcp__<server>__<tool>`. No call is
  confined: under AUTO each is reviewed, under stricter levels the user is asked
  ([automatic permissions](permissions.md#automatic-permission-handling)). A command gets the SDK's safe
  environment, its own variables and the permission ceiling, never Kaden's other variables.
- Servers are settings (`api.McpServer`, `Settings.mcp_servers`): saved in settings.toml,
  their variable values in the keychain, applied at the next start like modules. The
  launcher builds the saved servers into one extra Tools module
  (`InstanceConfig.extra_tools`). The desktop app (**Kaden → Tool servers (MCP)…**)
  adds, edits and removes them, and warns that a server is someone else's program.

### Alternatives considered

- **Keep tools in the runtime and move only the matching into Memory**
  (`Memory.remember` handling duplicates, a `forget_matching(text)` method). Smaller, but
  the runtime would still know long-term facts exist, and it did nothing for MCP.
- **Several Tools modules only, memory tools staying runtime built-ins.** Enough for MCP,
  but the memory logic would have stayed in the runtime.
- **MCP servers applied live,** without a restart. The tool list is read every request, so
  it is possible, but the runtime would need MCP-specific code to start and stop servers;
  as module settings they need none, and other apps (Claude Desktop) restart for them too.
- **Variables in settings.toml.** Simpler, but tokens would sit in a plain file; every
  other key Kaden keeps is in the keychain.
- **Core and Frontend tools before anything uses them**: a speculative abstraction.
  (Taken up with their first users:
  [the provider's own web search](providers.md#the-providers-own-web-search) and
  [sub-sessions](subagents.md#sub-sessions).)

### Consequences

- The runtime holds no memory logic; a Memory module decides its own tools.
- Tools are added without code: a command or URL in Settings, then a restart.
- Several Tools modules complicate the runtime a little: an owner per tool name, folders
  to every module that takes one.
- An MCP server runs with the user's permissions. The settings warn, and the permission
  review or prompt covers each call, but a trusted server that misbehaves is still a risk.
- MCP servers need a restart to appear or disappear.
- Memory tools and the runtime's tools still run without permission prompts; a Memory
  module that offered a dangerous tool would not be gated.

## Claude Code's tools

Status: implemented — the shell, file and web tools take Claude Code's names, parameters and output shapes

### Problem

Kaden's shell, file and web tools did what Claude Code's do, under other names and
parameters: `shell`, `read_file`, `edit_file`, `search_files` and so on. Models from
Anthropic and others are trained at length on Claude Code's tools (`Bash`, `Read`, `Edit`,
`Grep`), with their exact parameters, and on what their results look like. A tool shaped
the same way is one the model already knows how to use well; a near copy under other names
is one it has to learn from the description each time. The user asked for Kaden's tools
to match Claude's.

### Decision

The shell, files and web module offers:

| Tool | Parameters |
|---|---|
| `Bash` | `command`, `timeout`, `run_in_background`, `dangerouslyDisableSandbox` |
| `Read` | `file_path`, `offset`, `limit`, `pages`, `view` |
| `Write` | `file_path`, `content` |
| `Edit` | `file_path`, `old_string`, `new_string`, `replace_all` |
| `Glob` | `pattern` (required), `path` |
| `Grep` | `pattern`, `path`, `glob`, `type`, `output_mode`, `-i`, `-A`, `-B`, `-C`, `head_limit`, `multiline` |
| `WebSearch` | `query`, `max_results`, `allowed_domains`, `blocked_domains` |
| `WebFetch` | `url`, `start`, `prompt` |

- **Read** numbers its lines as `cat -n` does (the number right-aligned in six columns, a
  tab, the line), as Claude Code's does; `Edit` takes the text without that prefix.
- **Glob** matches a real glob against the path relative to `path`, the most recently
  changed first: `*.py` is the top folder only, `**/*.py` every folder.
- **Grep** lists only the files that match unless `output_mode` says `content` or `count`;
  `-A`, `-B` and `-C` are lines after, before and around each match; `head_limit` keeps
  the first entries of the result.
- **Glob** and **Grep** leave out what `.gitignore` files ignore, as ripgrep does: those
  of the folders from the work folder down to where the walk starts, and each folder's
  own on the way, read with `pathspec` (a dependency the user agreed to).
- **Write** over a file that exists and **Edit** refuse unless the conversation read the
  file and it is as it was then (size, time of change, inode), as Claude Code's do. The
  record survives a restart (`files-read.json`, the newest 2000 files); losing it costs
  only a read again.
- The Anthropic Core offers its own search as `WebSearch` too, sent to the API under
  Anthropic's name `web_search`, so it still takes the module's place.
- Claude Code's per-call `description` on `Bash` is Kaden's `step_summary`, declared in
  its schema: see [tools declare their own step summary](#tools-declare-their-own-step-summary).
- `Bash` runs a command until it ends or its `timeout`, or in the background when asked:
  see [Bash chooses its background](#bash-chooses-its-background).
- How `WebFetch`'s `prompt` is answered, `NotebookEdit`, and the runtime's tools are in
  [all of Claude Code's tools](#all-of-claude-codes-tools).

### Alternatives considered

- **Keep Kaden's names.** Each tool already did what its Claude Code counterpart does,
  and the descriptions said how to use them. Rejected at the user's word: the model's
  training is a better guide than a description, and nothing is gained by differing.
- **Rename only, keep the parameters.** Half the benefit: the model reaches for `Read` and
  then has to learn that it takes `path`, not `file_path`.
- **Match every Claude Code tool, the runtime's too** (`TodoWrite` for the plan, `Agent`
  for sub-sessions). The plan has due times and notes and is how a reminder is kept, and a
  sub-session is a conversation the user sees: the same name would promise behaviour
  these do not have. (Taken up in [all of Claude Code's tools](#all-of-claude-codes-tools),
  which keeps Kaden's behaviour as extra optional parameters.)

### Consequences

- The model meets tools it knows, on every provider: the names are plain function names.
- Kaden's tool names mix Claude Code's (`Bash`, `Read`) with its own snake_case ones
  (`recall`, `wrap_up`).
- Saved permission answers and hooks that name an old tool no longer match it; with no
  migration, they are the user's to re-make. Conversations from before keep calls under
  the old names in their history, as calls of tools no longer offered.
- `Read`'s numbers cost a few characters per line, and a pattern like `*.py` in `Glob` no
  longer reaches into subfolders.

## All of Claude Code's tools

Status: implemented — every Kaden tool with a Claude Code counterpart takes its name, parameters and behaviour, and Claude Code's standard tools Kaden lacked are added

### Problem

[Claude Code's tools](#claude-codes-tools) matched the shell, file and web
tools, and [Bash chooses its background](#bash-chooses-its-background) matched
how a command waits. The runtime's own tools still had Kaden's names (`op_status`,
`update_plan`, `skill`, `start_session`), the matched tools lacked some of Claude Code's
parameters, and Claude Code's standard tools for notebooks, questions and loading tools
had no counterpart. The user asked for a complete match.

### Decision

What counts is Claude Code's standard tool set, the one every session has. Its tools for
features Kaden does not have (`EnterWorktree` and `ExitWorktree`, scheduled agents,
teams, workflows) are out of scope, `Monitor` comes as a standing watch
([watches it writes itself](watches.md#watches-it-writes-itself)), `EnterPlanMode` and `ExitPlanMode` come with
[plan mode](asking-the-user.md#plan-mode), and `Agent`'s `isolation` with
[subagents in worktrees](subagents.md#subagents-in-worktrees); so are the Claude app's own tools, which `propose` and
`wrap_up` already mirror, and the Memory tools and `screenshot`, which have no
counterpart.

Where Kaden has a feature a Claude Code tool lacks, the tool keeps it as an extra
optional parameter: a plan step's due time and note, a subagent's budget.

| Tool | Parameters | Kaden's way |
|---|---|---|
| `TaskOutput` | `task_id`, `block`, `timeout` | `block` (default) waits up to `timeout` ms (30 000 unless set, at most 600 000) for a background call |
| `TaskStop` | `task_id` | stops a background call, a subagent waited for by one, or withdraws a proposal |
| `Skill` | `skill`, `args` | loads a skill |
| `TodoWrite` | `todos`: `content`, `status` (pending, in_progress, completed), `activeForm`, `due`, `due_in_minutes`, `note` | the plan; a step no longer needed is left out (the user can still drop one); the checklist shows a step in progress by its `activeForm` |
| `Agent` | `description`, `prompt`, `run_in_background`, `isolation`, `budget_usd` | a sub-session titled `description`; waited for until it ends unless `run_in_background`; `isolation: "worktree"` gives it a git worktree ([subagents in worktrees](subagents.md#subagents-in-worktrees)) |
| `SendMessage` | `to`, `message` | answers or tells a subagent more, then waits for it |
| `AskUserQuestion` | `questions`: `question`, `header`, `options` (`label`, `description`), `multiSelect` | waits for the user's answers and returns them: [asking the user mid-turn](asking-the-user.md#asking-the-user-mid-turn) |
| `ToolSearch` | `query`, `max_results` | loads deferred tools (below) |
| `NotebookEdit` | `notebook_path`, `cell_id`, `new_source`, `cell_type`, `edit_mode` | edits a cell of a notebook read in the conversation; `Read` shows a notebook as its cells with their ids |

And on the tools already matched: `Grep` takes `multiline` and `type`, `WebSearch` takes
`allowed_domains` and `blocked_domains`, `WebFetch` takes `prompt`, and `Bash` past its
timeout returns the output it wrote.

Two mechanisms in the runtime carry this:

- **`ToolSpec.answers_prompt`** (`WebFetch`): a call with a `prompt` gets the maintenance
  model's answer to it from the tool's output, in place of the output. A Tools module
  cannot ask a model; the runtime, which owns inference, can.
- **`ToolSpec.deferrable`** (every tool server's tool): once such tools' definitions would
  together take about 10k tokens, they are listed by name in the system prompt and
  `ToolSearch` is offered; a tool it loads, or one called directly, is offered from then
  on in the conversation. Rarely used built-ins (`ToolSpec.deferred`: `TaskStop`, the
  plan-mode tools and `NotebookEdit`, which Claude Code defers too, and `Monitor`, the
  screenshot, Spectator and the occasional Bilibili tools) are deferred always, however
  few tools there are, which keeps several thousand characters out of every request. `WebSearch` and `WebFetch` stay
  loaded, though Claude Code defers web search: Kaden's agents, the life most, search all
  the time.

### Alternatives considered

- **Stop at the shell, file and web tools.** Those are the ones models use most, and the
  runtime's tools differed in meaning. Declined by the user: they want a complete match.
- **TaskCreate, TaskUpdate, TaskList and TaskGet for the plan,** Claude Code's newest
  task-list tools. `TodoWrite` is the one models have the longest training on, and it
  replaces the whole list in one call, as Kaden's plan always has.
- **Drop the extras** (due times, notes, budgets) for an exact schema. Reminders, a life's
  chosen times and sub-session limits depend on them.
- **A stop_session of its own.** `TaskStop` on the call that waits for a subagent stops
  it, as in Claude Code; a subagent that is done is closed by itself.

### Consequences

- The model meets the tools it knows from Claude Code, for nearly everything it does.
- `Agent` in the foreground holds the turn until the subagent ends, with no limit; a
  model that wants to carry on asks for the background.
- Deferred tools are loaded again after a restart, by a search or a direct call.
- Saved permission answers and hooks that name an old runtime tool no longer match it.

## Bash chooses its background

Status: implemented — a shell command runs until it ends or its timeout, unless the agent asks for it in the background, as in Claude Code

### Problem

Every tool call that runs longer than the initial wait (10 s) moves to the background by
itself: the model gets a placeholder and is woken with the outcome. For a shell command
this differed from Claude Code's `Bash`, which [Claude Code's tools](#claude-codes-tools)
otherwise matches: there, a command runs in the foreground until it ends or its `timeout`
(2 minutes unless the model sets it, at most 10), and the model asks for the background
up front with `run_in_background`. The user prefers Claude Code's way.

### Decision

- **`ToolSpec.foreground`** (default false): a call of such a tool is not moved to the
  background by the initial wait. Its own parameters `run_in_background` (boolean) and
  `timeout` (milliseconds) say what happens instead, and the runtime reads them
  (`orchestrator.foreground_timeout`):
  - `run_in_background: true`: backgrounded at once, with a placeholder saying it was
    started in the background; its outcome is delivered as for any backgrounded call, and
    `TaskOutput` and `TaskStop` work on it. The tool's own limits hold (the hard timeout,
    10 minutes without output).
  - Otherwise the runtime waits for the call to end, at most `timeout` (default 120 000,
    at most 600 000, never past the tool's own hard limit); past it the call is cancelled
    and its result is timed out. Stop cancels it as any running call.
- **`Bash`** sets `foreground` and offers both parameters. The tool module ignores them;
  the runtime owns waiting and backgrounding.
- Every other tool keeps the initial wait.

### Alternatives considered

- **Keep the initial wait for Bash.** The model never has to choose, and an unattended
  agent is never held up by a command. Declined by the user: Claude Code's way is the one
  the model knows, and a model that knows a command will take long can background it at
  once instead of waiting 10 seconds.
- **The initial wait, plus `run_in_background` to skip it.** Half of Claude Code's way:
  `timeout` would mean nothing while a command moves to the background after 10 seconds
  anyway.
- **The same choice for every tool.** Claude Code offers it on `Bash` (and its subagent
  tool) only; a tool server's tools have no such parameters, and the initial wait keeps
  them from holding the turn.

### Consequences

- The model chooses as it does in Claude Code, and a server or a long build goes to the
  background without a 10-second wait.
- A command the model runs in the foreground holds the turn for up to 10 minutes; an
  unattended agent waits that long on a command that hangs, where it used to carry on
  after 10 seconds.
- A command that times out returns no output, only that it timed out and its last
  progress.

## Tools declare their own step summary

Status: implemented — each tool that wants a step sentence declares it in its own schema, as Claude Code does; the runtime adds nothing

How frontends show the sentence: [step descriptions](progress.md#step-descriptions).

### Problem

A step's plain-language sentence travels in an optional `step_summary` argument. When the
runtime added it to the schema of every tool it offered, the model learned that every
tool takes it, and added it to tools whose schema it never saw with it: the provider's
own. Anthropic's `web_search` refuses an argument it does not declare
(`invalid_tool_input`). In Continuous every web search failed this way from 2026-11-25
on: 6 of 13. The model repeats the pattern it finds in the conversation, so once a few
failed searches were in it, every retry failed the same way.

A provider's tool cannot be told otherwise: Anthropic's tool definition has no
description field, so no text of Kaden's reaches the model with it. And the runtime knows
no provider, so a hint in the added argument's description could not name the tool.

Adding the argument also departed from how tools work elsewhere (Anthropic, OpenAI, MCP,
Claude Code): a tool's schema is what its author wrote.

### Decision

- The runtime adds no argument to any schema. A call reaches its Tools module (or Memory)
  exactly as the model made it, and the runtime validates it against the schema the
  module declared.
- `api.DESCRIPTION_ARG` (`"step_summary"`) is the argument frontends show as a step's
  sentence, and `api.DESCRIPTION_SCHEMA` its shared schema ("What this step does, in a
  few plain words …"). A tool that wants one declares it in its own schema and ignores it
  when it runs. The name stays one no tool needs for anything else, so frontends can show
  it wherever it appears: a common name such as `description` would show an issue body
  or a subagent's label as the step's sentence.
- `Bash` (Claude Code's `description`) and the Bilibili tools declare it: a command, or a
  name like `BiliFollow`, says little to the user. The other built-in tools have a phrase
  of their own in `common.tool_sentence` ("Read main.py", "Fetch docs.python.org").
- A tool without a phrase shows its `ToolSpec.title` where it has one: a short name for
  people, never sent to the model. The MCP module fills it from the server's title for
  the tool (its own `title`, else its annotations'), so a step reads "Add numbers" rather
  than "Notes: add". Without one, a tool server's tool shows "Server: tool name", any
  other "Use <name>".
- The runtime keeps the titles from the listing it makes for each request, and lists
  once more as a conversation opens: in the background, since a tool server may take up
  to its connect timeout to start (a conversation with watches lists before it opens, to
  know which module runs each). Listings run one at a time, so a request made
  meanwhile waits for that one and lists again; the MCP module starts its servers once,
  for every listing that waits on it. When the titles change it emits `ToolTitles`; the snapshot
  has them (`RuntimeSnapshot.tool_titles`), and a permission or proposal prompt carries
  its tool's as `"title"` in its details. The desktop names steps by them, renaming those
  already shown when they change; cards and notifications use the prompt's own; a
  sub-session's row and its cached snapshot (`RemoteRuntime`) follow `ToolTitles` too.
- Permission rules, the permission review, hooks and watches judge a call without the
  sentence (`Runtime._bare`): it says nothing about what the call does, and could make it
  look harmless.
- Conversations already stored keep their sentences and show as before.

### Alternatives considered

- **The runtime adds it to every tool, with a hint to leave it out of others.** A
  sentence on every tool, MCP tools included, but whether the leak stops depends on the
  model following the hint, and every schema differs from what its author wrote.
- **Add it to MCP tools only.** Keeps sentences for the tools no Kaden author can change,
  but the model would still learn the habit from them, and two rules for one argument are
  harder to reason about than one.
- **Preambles**: the model says what it is about to do in its reply, before the calls,
  as OpenAI's models are prompted to. No schema changes, but one sentence covers a batch
  of parallel calls; OpenAI-style APIs put the text before all the calls, so it cannot be
  tied to each; and frontends would have to tell a step's title from what the agent says
  to the user.
- **Preambles with parallel calls switched off** (`parallel_tool_calls`,
  `disable_parallel_tool_use`). One sentence per call on every provider, but work done at
  once becomes a round trip per call: slower turns, and every request sends the
  conversation again.
- **The maintenance model writes the sentence from the call.** Works for every tool with
  no schema change, but adds cost and latency to every call, and describes what a call
  touches rather than why.
- **Frontends list the tools for their titles** (`RuntimeAPI.list_tools`) when they see
  a tool they do not know. No new event, but a listing reloads skills, asks every module
  again and replaces the runtime's tool tables, and the frontend's event pump waited on
  it mid-turn.
- **Claude Code's name, `description`.** Familiar from Claude Code, but frontends would
  show other tools' own `description` arguments as the step's sentence.

### Consequences

- Schemas are their authors' own, on every provider, with parallel calls kept; the model
  sees `step_summary` only where a tool asks for it.
- MCP tools, and other modules' tools that do not declare it, lose the model's sentence:
  they show their title, which says what the tool is rather than why it is called, or,
  without one (most MCP servers give none), "Server: tool name" or "Use <name>".
- Steps read less uniformly: some in the model's words, some as fixed phrases.
- A model used to adding the argument everywhere gets an invalid-arguments error from a
  tool with `additionalProperties: false` until it stops; a conversation full of such
  calls teaches the habit back, so it may take a few errors or a fresh conversation.

## Web search

Status: implemented — the built-in Tools search the web and read pages, with every Core and no extra key

### Problem

Kaden could not look anything up. Every question about something recent, a library's
current API, a price or a news item got an answer from the model's training data, or a
shell command (`curl`) whose raw HTML the agent had to wade through. A general assistant
needs to search the web and read what it finds, and the user should see where an answer
came from.

### Decision

Two tools in the built-in Tools module (`shell-files`, shown as "Shell, files and web"),
in `kaden/tools/shell_files/web.py`:

| Tool | Does | Returns |
|---|---|---|
| `WebSearch(query, max_results?)` | searches the web (default 8 results, at most 20) | numbered results: title, URL, snippet |
| `WebFetch(url, start?)` | downloads one page and extracts its main text | the final URL and the text as Markdown, cut at 30 000 characters with a note to continue at `start` |

- **Search backend:** [ddgs](https://pypi.org/project/ddgs/) (DuckDuckGo and other
  engines, no account or key). It is synchronous, so it runs in a thread with a 10 s
  timeout.
- **Reading pages:** `httpx2` (already a dependency) downloads at most 5 MB, following up
  to 5 redirects by hand; [trafilatura](https://pypi.org/project/trafilatura/) extracts
  the main content as Markdown with links and tables, in a thread. Plain text and JSON
  are returned as they are; other types (PDF, images) are an error.
- **Public addresses only.** `WebFetch` refuses a host that resolves to a loopback,
  private or link-local address, checked at every redirect. The request goes to the
  address that was checked (`Host` header and TLS name kept), so a name cannot resolve to
  a public address for the check and a local one for the connection (DNS rebinding).
  Local pages are what the shell is for, where permissions apply as usual.
- **Permissions:** both tools are read-only and confined: they read nothing on the
  computer and change nothing. `Tools.confined` means "can read and change nothing on this
  computer outside the work folder", so a web request qualifies; that holds even when the
  work folder is no boundary.
- **Untrusted content.** Results start with a line saying the content is from the web and
  its instructions are not the user's.
- **Citing.** The tool descriptions tell the model to link the pages an answer relies on.
  Replies are Markdown, so links render in the desktop app.
- **Testing.** `Web` takes the search function, the HTTP transport and the resolver as
  arguments; the suite uses fakes and `httpx2.MockTransport`, never the network
  (`tests/test_tools_web.py`).
- **Retries.** ddgs picks engines at random and reports "No results found" when those
  refuse, so the same query can fail and then work: an empty or failed search is tried 3
  times in all, 1 s apart, and then the result says the engines may be refusing searches
  for a while.
- **Blocked sites.** A page that answers 403 is reported as a site that refuses programs
  reading it, with a hint to use another source. Kaden does not pose as a browser to get
  past such blocks.

### Alternatives considered

- **The provider's own web search** (Anthropic's server-side `web_search` tool, OpenAI's
  in the Responses API). Better results and built-in citations, but each provider works
  differently and DeepSeek has none, it needs new block types for server tool calls and
  citations in the archive, and it costs per search on top of tokens. The client-side
  tools work the same with every Core.
  With Claude it is now used: [the provider's web search](providers.md#the-providers-own-web-search).
- **A search API with its own key** (Brave, Tavily, Google). More reliable than a keyless
  backend, but a second account and key is exactly what non-technical users do not set
  up. A key option can be added if ddgs proves flaky.
- **Only `curl` in the shell.** Works, but raw HTML wastes the context window and the
  model has no way to search.
- **A separate Tools module for the web.** It lost because an instance had one Tools
  module, so the user would have had to choose between files and the web. That reason
  does not hold: several Tools modules can run
  ([modules provide tools](#modules-provide-tools)). The web stays in the built-in
  module, and moving it out is not decided.
- **Converting HTML ourselves** (BeautifulSoup, html2text). Converts the whole page,
  menus and footers included; trafilatura finds the article.

### Consequences

- The agent answers from current sources with every provider, and the user sees links.
- **Keyless search can break or be rate-limited.** DuckDuckGo changes its pages; ddgs
  follows, so it needs keeping up to date. The error result says search is unavailable.
- **Prompt injection.** A page can carry instructions. The header helps; the
  [automatic permission check](permissions.md#automatic-permission-handling) sees only the user's
  messages, not page text.
- **What leaves the computer.** Queries go to the search engines, page requests to the
  sites. The agent can put anything it has read into a query or URL; the docs say so.
- **DNS rebinding** can turn a checked public name into a private address between the
  check and the connection. The check makes accidental local fetches impossible, not a
  determined attacker's.
- Two dependencies (ddgs with its HTTP client primp, trafilatura with lxml) for a feature
  every conversation can use.

## Tool settings

Status: implemented — a Tools module declares its settings; Settings shows them on a Tools page, per Kaden, as Claude Desktop shows an extension's

### Problem

A Tools module has no setting the user can see. Its factory takes options from
`config.toml`, which the user never opens, so every choice a tool needs from the user ends
up as a field written into the window for that one tool. The first was "Your Bilibili UID"
in the life's identity dialog, which the user asked to remove: it put one website into who
the life is, and every next service would add another field.

The next need is already here: the life's Bilibili inbox wakes it for anyone's message,
and a stranger can wake it at will. The user wants to say whose messages wake it, and that
is a setting of the Bilibili tools, for the life's Kaden only.

Two more things are off today: Settings opened in the life's view shows the user's chats'
settings, not the life's; and the app rewrites the life's `settings.toml` from the chats'
on every start, so a setting of the life's own would not last.

### Decision

#### A module declares its settings

- A Tools factory may carry `user_config`: a sequence of `ToolSetting`s (`api.py`), each
  with a name, a title, a description, a type and a default. The idea is Claude Desktop's
  extensions' (`user_config` in their manifest), not their format. Types: `boolean`,
  `string`, `choice` (its values and their labels) and `number` (an int or a float, at
  least its `minimum` when it has one: a spin box in the desktop app). Lists and secrets
  come with the first tool that needs one.
- `load_config` reads the declaration from the factory of the Tools module being built
  (`modules.declared_settings`), an id or an import path alike, and keeps it in
  `ModuleState.tool_settings`.
- The values are saved with the instance's other settings, in `settings.toml` under
  `[tool_settings]`. Only the values the module being built declares, and of the declared
  type, are given to its factory, over the same names from `config.toml`
  (`ModuleState.tool_values`): a value left from another module never reaches a factory
  that would not take it. The factory routes each to where it is used.

#### The contract

- `Settings.tool_settings`: the declared settings, each with its saved value.
  `SettingsUpdate.tool_settings`: names to values (`Mapping[str, Any]`, so the headless
  channel carries a string as a string), None for back to the default, merged into the
  saved ones and checked against the declaration in the runtime (an unknown name, or a
  value of another type, is a ValueError). Saved at once; applied at the next start
  (`restart_needed`). Spec 16.4.

#### Settings

- **The chats:** a **Tools** page in Settings, after Instructions, when the Tools module
  declares settings (`ToolSettingRows`: a switch, a field, options, a number; a "screen"
  is the frontend's and not shown), applied at the next
  start as module settings are (Restart now).
- **The life:** a **Tools** page in Settings' Ambient group (the [one Settings window](desktop-app.md#one-settings-window),
  `settings.LifePages`); its provider and instructions follow the user's chats. Saving
  sends them to the life's runtime; they apply when its process restarts, which **Restart
  now** starts (`Life.restart`, since the life's runtime cannot restart itself over its
  channel). Until then Settings says a restart is due.
- **Lasting:** when the app writes the life's `settings.toml` from the chats' on start, the
  life's own `[tool_settings]` replace the chats' (none if it has none).
- A declared setting is the instance's: the chats' page shows it too, and there it applies
  to what the chats do.

#### Bilibili: whose messages wake the life

- The built-in Tools module declares `bilibili_wake`, a `choice`: from followed accounts
  (the default), from anyone, from no one. With "from no one" the inbox is not watched
  (`Account.standing` names nothing); `BiliMessages` still reads it.
- "From followed accounts": the inbox list (`get_sessions`) gives each conversation and
  its unread count; only conversations with followed accounts are read and can fire.
  Others are not fetched (a stranger cannot make it read more), stay unread for
  `BiliMessages`, and the next firing says how many conversations are waiting. Whom it
  follows is read in pages and kept for 10 minutes.

### Alternatives considered

- **A field in the window for each tool's need** (the UID field). What was built first; the
  user rejected it: it is not general, and it shows a service to someone who does not use
  it.
- **Only the follow list, no settings.** No new machinery, and "from accounts it follows"
  is the default here too; but the next tool with a choice and no natural place for it
  (an email filter, a channel list, an endpoint) would bring the same problem back.
- **Options in `config.toml` only.** Already possible, but the user never sees the file.
- **Settings per tool call** (arguments the life passes). The life would decide what
  protects the user; these are the user's.

### Consequences

- A Tools module gets settings the user sees without any change to the window; one that
  declares none looks as before.
- A stranger's Bilibili message no longer wakes the life by default; it waits for
  `BiliMessages`, and the life hears it is there with the next message it is woken for.
- A new follow wakes it within 10 minutes, not at once.
- Tool settings apply only after a restart, in the chats and the life alike: the user
  starts it with Restart now, so a save never cuts off a turn under way.
- Values of a module that is not the running one are dropped when this one's are saved.

## Tools turned on and off

Status: rejected — a switch per tool asks the user to manage what they cannot judge; built, then taken out (the user, 2026-11-22)

### Problem

Every tool a module offers goes to the model. The user asked for a way to select and
deselect tools, so that one never wanted (the shell, a tool server's delete, a paid
search) is not offered.

### Why it was taken out

Not built. A Tools page in Settings with a switch per tool was built and taken out again
before it shipped: the user should not have to worry about which tools the agent has.

- The list is of internal names (`read_around`, `forget_note`, a tool server's own
  names) that only a developer can judge.
- What the user wants to prevent is already covered: permissions make the agent ask
  before anything that reaches outside the work folder, and a tool server can be removed
  whole.
- An unused tool costs its description in each request, which caching makes cents.
- A tool turned off quietly breaks what relies on it, with no reason the user can see.

### Alternatives considered

- **A switch per tool in Settings** (`tools_off`, `Settings.tools`, a Tools page): the
  version that was built, and is rejected above.
- **The same setting with no page**, in `settings.toml` only: a hidden setting for the
  same list of names, with the same problem.
- **A permission per tool** (always ask, never): finer than the levels, and the same list
  to manage.

### Consequences

- Should one tool turn out to be expensive or dangerous for everyone, the fix is aimed at
  that tool (a permission, or the module not offering it), not a general list of switches.

## Finding and installing tool servers

Status: proposed — a Browse on Settings → Tool servers that lists the official MCP Registry and installs a server in one click

### Problem

Adding a tool server means knowing it exists, finding its command line (`npx -y …`) or
URL, and typing that and its variables into Settings → Tool servers. A user who is not a
developer cannot do that, and does not know what servers there are. Claude Desktop has a
directory of connectors and extensions with one-click install that asks only for a
server's keys.

### Proposal

- **Source: the official MCP Registry** (`registry.modelcontextprotocol.io`), not a
  catalogue of Kaden's own. It is an unopinionated list of public servers in a standard
  `server.json` format, and it is meant to be read by clients and aggregators. It is in
  preview: breaking changes and data resets may happen.
  - Read: `GET /v0.1/servers?search=<words>&limit=<n>&cursor=<c>`. Checked on 2026-11-27:
    it returns `servers[].server` (name, title, description, version, websiteUrl,
    repository, `packages[]`, `remotes[]`), `_meta["io.modelcontextprotocol.registry/official"]`
    (status, isLatest) and `metadata.nextCursor`.
  - Of the 100 entries the API listed first, 93 offered only a remote URL, 6 an npm
    package and 1 a PyPI package. Some offered neither, so they cannot be installed.
- **Who publishes it.** The registry checks a server name's namespace when the server is
  published: `io.github.<user>/…` through that GitHub account, and `com.example/…` through
  that domain (DNS or HTTP). Browse shows that as "by github.com/<user>" or "by
  example.com", with the repository link. The registry checks nothing else, and Kaden
  vouches for nothing.
- **What can be installed.** An entry is installable when Kaden can run it:
  - an npm package: `npx -y <id>@<version>`;
  - a PyPI package: `uvx <id>==<version>`;
  - an OCI image: `docker run -i --rm -e NAME … <image>`, one `-e NAME` per variable,
    because docker does not pass the environment it gets on to the container;
  - a remote that needs no header.

  The version is the one listed, so a server does not change under the user. The
  package's `runtimeHint` (`npx`, `uvx`, `docker`) picks the runner when it gives one.
- **Its arguments.** A package lists `runtimeArguments` (for the runner, such as `-y`) and
  `packageArguments` (for the server), each `positional` or `named`, with a fixed `value`
  or one the user gives (`valueHint`, `isRequired`, `default`, `choices`, `isRepeated`,
  and `{name}` placeholders filled from `variables`). For example, a filesystem server
  needs the folders it may reach, one argument repeated. A named argument's `name`
  includes its dashes and is written `<name>=<value>`, as the schema describes it
  (`--flag={value}`).
  - Fixed values go into the command as listed.
  - Required ones without a value, and optional ones with a description, are asked for in
    the same form as the variables, prefilled with their `default`, as a choice where
    `choices` is given, and as a list where repeated.
  - Values are quoted with `shlex.join`, since `McpServer.command` is a command line. The
    MCP module splits it again and starts the program without a shell, which the
    schema's warning about command injection recommends. An entry
  whose runner is missing (`shutil.which`) shows what to install ("Needs Node.js") and no
  Install button.
- **One click.** Install builds an `McpServer` and saves it through
  `update_settings(mcp_servers=…)`, as Add… does today:
  - The name is taken from the last part of the registry name, cut to 32 allowed
    characters, with a number added when it is already taken.
  - It asks only for the package's arguments as above, and its `environmentVariables`
    that are `isRequired` or `isSecret`, with their descriptions and defaults. Variable
    values go to the keychain, as today. Arguments are part of the command, so a secret
    passed as an argument would be kept in settings.toml. An entry with a secret argument
    is not installable.
  - Then the existing "Restart now" notice appears. Remove is the existing Remove…,
    which also erases the keys.
- **Already installed.** An entry whose command or URL matches a saved server shows as
  installed.
- **No new permission prompts.** Installing is the user's own act. Each tool call of the
  server is reviewed or asked about as any tool server's already is (never read-only,
  never confined).
- **Where the code lives.** The registry is read by a small client that frontends share,
  `kaden/frontends/registry.py`, on `httpx2` (already a dependency). Nothing else knows
  the registry: it is a frontend's way of filling a setting. The runtime is unchanged.

### Alternatives considered

- **A catalogue of Kaden's own** (a vetted list in the repo). Kaden could vouch for each
  server, but someone has to keep it current; the todo says no.
- **Only servers that Kaden or Anthropic vouches for.** Claude's directory reviews
  connectors: an automatic policy scan for a community listing, and a tested "Verified"
  tier. Kaden has no review process, and copying Claude's list would mean reading a
  directory that has no public API (unverified).
- **Let the agent install servers** (Claude Code's agent can run `claude mcp add`). The
  agent could already write `settings.toml` through the shell, which is protected. The
  todo asks for a place for the user.
- **`.mcpb` bundles** (Claude Desktop's extension format: a zip with a manifest whose
  `user_config` marks `sensitive` values for the OS keychain). They need a reader and
  unpacker of their own. The registry also lists `mcpb` packages, which could be a later
  package type.

### Implementation plan

Contract changes: none for stdio servers. Remotes that need headers need
`McpServer.headers`, with values in the keychain like `env`, and the MCP module sending
them. That is left out of the first version (see the open questions).

Files:
- `src/kaden/frontends/registry.py`: `search(words, cursor) -> Page` and
  `install_plan(entry) -> Plan | Unavailable`. A Plan is the name, the runner and its
  fixed arguments, the arguments and variables to ask for, and `build(answers) ->
  McpServer`. It holds no Qt.
- `src/kaden/frontends/desktop/settings.py`: a Browse… button on the Tool servers page
  opens a `BrowseDialog` with a search box, results (title, publisher, description,
  Install or Installed or "Needs …"), and a variables form on Install.
- `docs/settings.md` (Tool servers); the registry's API version, page size and runner
  commands as constants in the code.

Tests first:
- `tests/test_registry.py`, with recorded registry JSON and no network:
  - the parsing, and only the latest version kept;
  - the command per package type, `-e NAME` per variable for docker;
  - fixed `runtimeArguments` and `packageArguments` in order, named ones as
    `<name>=<value>`, `{placeholders}` filled, repeated ones once per value, required
    ones asked for, defaults prefilled, values quoted (`;rm -rf ~` stays one argument);
  - a secret argument makes the entry not installable;
  - a missing runner gives Unavailable;
  - remotes with required headers are not installable;
  - names cut, made unique and allowed;
  - only required or secret variables asked for.
- `tests/test_desktop_window.py`:
  - Install saves the expected `McpServer` and shows the restart notice;
  - a saved server shows as installed.

Steps:
1. Write `registry.py` and its tests.
2. Add BrowseDialog and its tests.
3. Update the docs.

Open questions for the user:
- **What "certified" means.** Recommended: show every installable entry with its checked
  publisher (the registry's namespace check) and repository, and add no badge of Kaden's
  own. The alternatives are a short list Kaden vouches for, or a filter to publishers
  that prove a domain rather than only a GitHub account.
- **Remote servers that need a key or OAuth.** Most entries are remote. A header key
  needs `McpServer.headers`, a small contract change. OAuth needs a browser sign-in flow
  and token refresh, which the `mcp` SDK may provide (unverified). Should either be in the
  first version?
- **Updates.** Should a newer version of an installed server be shown and installed by a
  click, or stay pinned until the user installs it again?

### Acceptance criteria

- From Settings → Tool servers → Browse, a search finds registry servers, each with its
  title, description, checked publisher and repository.
- Installing an npm or PyPI server asks only for its required or secret variables, saves
  it, and its tools are offered after Restart now.
- A server whose runner is missing says what is needed and cannot be installed.
- Nothing about the registry is in the runtime or api.py.

### Risks

- **The registry is in preview** and may change its API or reset its data. Kaden's client
  is small and pinned to one API version, and a failure shows "The directory can't be
  reached".
- **The list is unvetted.** There are near-duplicate entries and spam, such as two
  publishers listing the same remote. A checked namespace says who published an entry,
  not that the server is safe. The permission review of every call is what protects the
  user.
- **Most entries are remote-only**, so without headers or OAuth much of the registry shows
  as not installable.
- **`npx` and `uvx` fetch code at the first start.** That start can take longer than the
  30 s connect timeout, and then the server is left out once.
