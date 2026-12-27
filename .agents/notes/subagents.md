# Subagents

The agent hands self-contained tasks to subagents (sub-sessions): separate headless Kaden
children, each with its own context, started with Claude Code's `Agent` tool. The
frontend hosts them through `kaden.frontends.sessions.SubSessions`; the desktop app lists
them under their conversation and opens each like a conversation of its own, and
Continuous runs its own unattended. Related:
[headless units](modules.md#headless-units-and-the-fleet-bridge),
[permissions](permissions.md#auto-refuses-instead-of-asking).

## Sub-sessions

Status: implemented — the frontend hosts sub-sessions: it starts headless Kaden children for the agent, lists them under their conversation, and opens each like a conversation of its own

### Problem

The user uses an app (the Claude desktop app) where an agent hands self-contained tasks to
sub-sessions. They work on their own, report back, and the user can open any of them to see
what it is doing. Kaden could not do this. An agent can only work in its one conversation; a
long side task fills its context and blocks the conversation while it runs.

[Headless units](modules.md#headless-units-and-the-fleet-bridge) made the child easy: a
Kaden started with `--headless` takes a task as its first message and answers it. What is
missing is the host. In the Claude app the app itself starts and holds every session, so
listing and peeking are trivial. In Kaden the user-facing host is the frontend.

### Decision

#### Frontends may offer tools

- `Frontend.tools()`, optional (default none): Tools modules the frontend runs, offered
  after every other module's. `run_instance` builds the frontend before the runtime, so it
  passes them into the runtime's Tools list. They are ordinary Tools modules: judged,
  gated, counted and closed like any other ([module-provided
  tools](tools.md#modules-provide-tools)).

#### The sub-session manager

`kaden.frontends.sessions.SubSessions`, a Tools module with no UI code, which the
desktop app creates and offers. It offers:

- `Agent(description, prompt, run_in_background, model, budget_usd, isolation)`, Claude Code's
  subagent tool ([all of Claude Code's tools](tools.md#all-of-claude-codes-tools)):
  starts a child, a separate Kaden agent with its own context, in the conversation's
  work folder, with `prompt` as its first message, titled `description`. The agent calls it on
  its own judgment when a subagent pays, on the model the call names or the
  conversation's ([subagents on the agent's own
  judgment](#subagents-on-the-agents-own-judgment)). The call waits for the
  child, or with `run_in_background` runs in the background, and returns the child's last
  reply, whole, once it is done: its turn has ended and no background work of its own
  still runs. A child that needs something says so in that reply
  ([no duty mode](continuous.md#no-duty-mode)).
  With `isolation: "worktree"` it works in a git worktree of its own
  ([subagents in worktrees](#subagents-in-worktrees)).
- `SendMessage(to, message)`: answers the child or gives it more to do, then waits
  the same way.
- A child is stopped with `TaskStop` on the call that waits for it.

How a child runs:

- `<python> -m kaden --headless --data-dir <data>/sessions/<id>`: its own data folder,
  with the parent's configuration file (the one it was started with,
  `InstancePaths.config_file`) and `settings.toml` copied in, its spending limit set to
  `budget_usd` when it has one (none by default, never the parent's) and its work folder
  set to the conversation's. Keys come from the same OS
  keychain. The permission ceiling passes down as for any child process.
- The manager starts its conversation and sends it the task. The child has no life
  ([duty](continuous.md#duties)): it does not go on by itself after its turn,
  as Claude Code's subagents do not.
- A permission prompt in the child waits for the user, as in the parent; the parent's call
  keeps waiting meanwhile. Under the automatic level none opens: the child is refused and
  says so in its reply ([Auto refuses instead of asking](permissions.md#auto-refuses-instead-of-asking)).
  The task and every SendMessage are the parent agent's (`Author.LAUNCHER`), carrying what
  the user wrote in the parent conversation; the child's review counts that, never the
  parent's text. A life's children, which nobody opens, run unattended instead
  ([subagents for Continuous](#subagents-for-continuous)).
- Cancelling the call (Stop, `TaskStop`) stops the child; closing the
  parent stops every child that is working. A child that is done or stopped is closed
  once no view has it open.
- Each child's record (`session.json` in its folder) keeps it listed after a restart.
  Opening one that is not running starts it again on its own conversation; **Resume** lets
  one that was stopped or failed carry on with its task. Nothing resumes by itself after a
  restart (SPEC 11).
- When a child stops working and no call of the parent's waits for it (the user talked to
  it), the parent gets a notice in its conversation, as the Claude app sends a note when a
  session ends a turn.
- While it runs the call's progress line is the child's current step, so the step card in
  the parent conversation shows it live.

#### Opening a child

`SubSessions.open(child)` returns a `RemoteRuntime` (`kaden.frontends.remote`): a
RuntimeAPI over the child's channel. Every command but `restart` is a request;
`snapshot()`, which must answer at once, is read on opening and kept current from the
events. `kaden.frontends.wire` turns the channel's JSON back into API values. A frontend
therefore shows a child with the same code as its own conversation.

#### What the user sees

- **Desktop app:** the sidebar is a tree, as in the Claude app. Conversations are grouped
  by project (their folder) under headings that fold, and each conversation's children
  are listed under it, with a dot while they work and their state as the second line.
  Clicking a child shows it in the conversation area: its messages and steps, its
  permission cards, Stop, and a message box that talks to it. Clicking a conversation goes
  back; the child keeps working. Memory, tool servers and settings stay the window's own.
- **Row actions:** open, resume, stop, rename, archive and delete.
- The parent conversation shows each child as a step, with its final reply as the result.

### Alternatives considered

- **A Tools module owns the children, outside the frontend.** No frontend change, but the
  frontend cannot see a module, so listing and peeking would need a new path from
  frontends through the runtime to that module.
- **The runtime owns them,** as it owns operations. Listing would be natural through
  RuntimeAPI, but the runtime would carry sub-sessions, which SPEC 1 keeps out of Kaden
  and every module and frontend would pay for.
- **Waiting for the KFM.** The right home for fleets, but not built, and a person using
  one window wants the Claude app's behaviour now.
- **Children in the same process.** Faster to start, but SPEC 4.3 has one agent per
  process, and a child's crash or runaway loop would take the parent with it.
- **Refusing a child's permission prompts,** since nobody watches it. Simpler, and shipped
  first, but a child could then do only what its policy allowed, and the user wanted the
  Claude app's behaviour, where a session asks the user.
- **A window per child,** or a plain text view of its work. Less code than switching the
  conversation area, but not what the Claude app does, and the plain view could not show
  steps, prompts or a message box.
- **Resuming children by themselves after a restart,** as long-running app sessions do.
  Convenient, but SPEC 11 keeps a crash from quietly repeating an action; one click is the
  price.
- **Children that go on by themselves,** on a goal with check-ins until they declared it
  reached. Built first; a child that ended its turn unfinished carried on, but goals went
  with duty mode ([no duty mode](continuous.md#no-duty-mode)), and Claude
  Code's subagents work until their turn ends.
- **A real tree widget** for the sidebar. Native folding, but the rows' drawing, menus and
  shortcuts are built on a list; headings and indented rows in the same list keep them.

### Consequences

- The agent can run side tasks in parallel without filling its own context, and the user
  opens, talks to, approves and stops each as in the Claude app.
- **Cost.** Each child is a full agent with its own context. A spending limit caps it only
  when the user or the agent sets one, as with Claude's sub-agents; the parent's own limit
  does not include it.
- **A child's work fits in its turns.** One that ends its turn before the task is done
  stops there; the parent reads its reply and sends it on.
- **Children wait for approvals.** A child whose step needs the user's OK waits until the
  user opens it; the sidebar says so. Routing prompts to a supervisor agent is the KFM's
  escalation, not built.
- **Stopped on quit.** Working children stop with the window; they stay listed, and a click
  on Resume, not Kaden itself, lets them carry on.
- **Notices wake the parent.** Each notice is a request the parent pays for.
- **The channel protocol carries all of RuntimeAPI,** so it is a larger contract: a
  renamed API type or field breaks reopening a child run by an older Kaden.
- **Bundles.** A child is started as `python -m kaden` with the parent's interpreter; a
  packaged app whose interpreter cannot do that cannot start children.

## Subagents on the agent's own judgment

Status: implemented — the agent starts subagents when it judges them useful, as Claude Code's does, and may run one on a model it names

### Problem

A subagent ([sub-sessions](#sub-sessions)) started only when the user asked
for the work, and proposed ([proposals](asking-the-user.md#proposals)) when it was
the agent's own idea, as the Claude app asks before starting a session the agent thought
of; not as Claude Code, whose agent "automatically uses" its subagents "when appropriate"
(https://code.claude.com/docs/en/sub-agents): a search across many files, independent
parts of a task, bulky side work whose result is small. So the agent did that work
in its own context, which fills sooner and costs more per step, or stopped to ask about
something Claude Code would just do. The user prefers matching Claude Code's design where
there is one.

Claude Code controls what this costs with the model: a subagent's definition names one,
and the `Agent` call takes a `model` alias that overrides it (the call's model, then the
definition's, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the conversation's). Its built-in
Explore uses the conversation's model on the API, so cheap searches come from the agent
choosing a cheaper model, not from a default.

### Decision

- **The agent decides.** `Agent`'s description (`sessions.START`) says to start one on
  the agent's own judgment when it pays: self-contained work whose steps the conversation
  does not need (a search across many files, reading a large output, independent parts
  done at once), not what a few calls do; and that each is billed apart. `propose` stays
  for everything else the agent thinks of.
- **A `model` argument**, as Claude Code's per-call one: a model the runtime lists, by id
  or name (`RuntimeAPI.list_models`, which the desktop frontend hands `SubSessions` as
  `list_models`), listed in the argument's description, as Claude Code's aliases are in
  its schema; the argument is left out where nothing lists them. One the child could not
  start on (unknown, no known context window, no prices under a spending limit) is an
  error before anything starts. The description suggests a cheaper model for searching
  and reading, the conversation's for work that needs its judgment.
- **Without it, the conversation's model now** (`current_model`, from the frontend's
  snapshot), not the saved default: the model menu's choice is not saved. The child's
  settings, copied from the parent's, get the model (`SubSessions._prepare`, as it sets
  `budget`); with another than the conversation's, the child's maintenance model is the
  parent's, which without one of its own is the parent's main model. The model is in the
  sub-session's record.
- **Limits stay as they are:** the user's limit per sub-session, `budget_usd`, the
  permission ceiling, and prompts that wait for the user where the child is open.
- **Continuous has them too,** from its own process, unattended and charged to its day
  ([subagents for Continuous](#subagents-for-continuous)).

### Alternatives considered

- **Keep proposing.** Nothing runs that the user did not see, but the agent
  either works in its own context or interrupts the user for routine side work.
- **Subagents it starts by itself always on the maintenance model.** Cheapest, but
  Claude Code has no such rule, and some side work needs the main model's judgment; the
  agent choosing per call is Claude Code's way.
- **Subagent types** (Explore and Plan: read-only, without the project's instruction
  files). Claude Code's, but a second mechanism beside the model; worth it only if the
  model argument is not enough.
- **Starting on its own only for read-only work.** Safer, but a rule Claude Code does not
  have, and the permission ceiling already bounds what a child may do.

### Consequences

- Side work a subagent does well no longer fills the conversation or waits on a card.
- **Cost the user did not approve.** Each subagent starts its own context and is billed
  apart from the conversation; a few on the conversation's model can cost more than the
  work saved. The user's limit per sub-session caps each, not how many, and in the chats a
  child's spending is not counted against the parent's budget.
- **Too eager or too shy** rests on the description's wording. The evaluations
  (`evals/run.py`) start Kaden headless without `--subagents`, so `Agent` is not offered
  and none measures it; one needs the runner to start it with `--subagents` first.
- [Sub-sessions](#sub-sessions) and [proposals](asking-the-user.md#proposals)
  say the agent starts one on its own judgment.

## Subagents in worktrees

Status: implemented — `Agent` takes Claude Code's `isolation: "worktree"`, so a subagent works on its own branch in its own git worktree

### Problem

[Sub-sessions](#sub-sessions) all work in the conversation's folder. Two
subagents that edit code, or a subagent and its parent, then edit the same checkout: one's
half-done change breaks the other's tests, and their work cannot be reviewed or dropped
apart. Claude Code solves this with `isolation: "worktree"` on its `Agent` tool, and the
user wants Kaden to match Claude Code.

### Decision

`Agent(description, prompt, run_in_background, model, budget_usd, isolation)`. With
`isolation: "worktree"`:

- The conversation's folder must be inside a git repository with a commit. If it is not,
  or the conversation has no folder, the call is an error saying so, and no subagent
  starts.
- The manager adds a git worktree of the repository where Claude Code puts them:
  `<repository>/.claude/worktrees/agent-<conversation>-<id>`, on a new branch
  `worktree-agent-<conversation>-<id>` from the repository's `HEAD`. The subagent's work
  folder is the same place inside the worktree as the conversation's folder is inside the
  repository.
- When the subagent's process has quit (it is done, failed or stopped, and no view has it
  open), a worktree with no changes (nothing in `git status`, no commit past where it
  started) is removed with its branch. One with changes is kept.
- The call's result names the worktree's path and branch while it exists, or says it was
  removed; a call that ends waits for that tidying first.
- Starting a subagent's process again (opening, resuming or messaging it) adds a removed
  worktree again, on the same branch name from the same starting commit.
- Deleting a sub-session removes its worktree only when it has no changes: changed code
  is the user's, and is never erased with a session's record.

The git work is `git` run as a subprocess (`kaden.frontends.worktrees`), off the event
loop. Adding, removing and starting a child's process run one at a time per manager, so a
worktree is never removed under a process that is starting in it.

#### EnterWorktree and ExitWorktree are not built

Claude Code's `EnterWorktree` moves its own session into a new worktree, and
`ExitWorktree` moves it back. In Kaden a conversation's folder is fixed for its life:
`ConversationInfo.folder` is set when it starts, the runtime hands it to the Tools modules
(`use_folder`) only on opening a conversation, its long-term memory notes and project
skills are found by it, and the desktop app lists conversations under it. Moving a
conversation would change the Memory contract (a folder that can be updated), the runtime
(switching folders between calls) and every frontend, and would split the conversation's
memory notes between two folders. A new conversation can be given a worktree's folder,
and `Agent` with `isolation` keeps parallel work apart.

### Alternatives considered

- **The worktree in the sub-session's data folder.** Kept out of the repository, and gone
  with the sub-session. But deleting a session would then erase the code it wrote, and it
  differs from Claude Code, whose worktrees the user already knows where to find.
- **Keep every worktree,** removing none. Simpler, but each subagent that only read code
  would leave a folder and a branch behind; Claude Code removes those.
- **Remove on `done` only.** A stopped or failed subagent that changed nothing would leave
  its worktree too, for no reason.
- **Build EnterWorktree and ExitWorktree** with a folder that a conversation can change.
  See above: it changes three contracts for what a new conversation already does.

### Consequences

- Subagents can change code in parallel, each on a branch the user can review, merge or
  drop, and the parent's checkout stays as it was.
- `.claude/worktrees/` shows as untracked in a repository that does not ignore it, as in
  Claude Code.
- A worktree starts from the last commit: uncommitted changes in the parent's checkout are
  not in it.
- Git must be installed; without it the call is an error.
- A subagent's result can take up to the child's stop grace (10 s) longer, while its
  process quits and its worktree is checked.
- Kaden's own conversation cannot move into a worktree, as Claude Code's session can.

## Subagents for Continuous

Status: implemented — the life has the chats' `Agent` and `SendMessage`, its subagents never wait on a prompt, and what they spend counts toward its day

### Problem

Continuous ([Continuous as a day](continuous.md#continuous-as-a-day)) had no
subagents: only the desktop app offered `Agent`, to the chats it hosts ([subagents on the
agent's own judgment](#subagents-on-the-agents-own-judgment)). The life's own context
filled with side work a helper would do, and its conversation never ends, so all of it is
sent again on every wake. The user wants the life to hand work off as the chats do, with
the same tool, rather than through a `kaden -p` command from its shell ([a print
mode](modules.md#a-print-mode-for-agents-and-scripts)).

Three things stood in the way. The life is a headless Kaden child the app drives
(`frontends/life.py`), and its process offered no `Agent`. Its user is usually away, and
a subagent's prompts wait for the user where the child is open in the app. And a child
pays for itself, outside the life's daily amount (`Budget.max_cost_usd_per_day`).

### Decision

- **The life's process hosts its subagents.** The headless frontend runs `SubSessions`
  when launched with `--subagents` (`Frontend.tools`), as the desktop frontend does for
  its chats, and gives it the views of its runtime the desktop gives (`list_models`,
  `current_model`) plus `day_left`, what is left of its day. A helper's model by default
  is the life's own (`Duty.model`, the cheaper one its own time runs on), else the
  conversation's. `Life` starts its process
  with `--subagents`. The children are separate processes, in `<life folder>/sessions/`,
  so a crashed or runaway helper cannot take the life down; they run on the life's
  settings, as a chat's run on the chats'. A headless host shows no children, so its
  `SubSessions` is unattended.
- **Nobody answers an unattended child.** An unattended `SubSessions` starts its children
  with `--unattended`, whose headless frontend declares no interactive permissions
  (`FrontendInfo.interactive_permissions=False`). The runtime puts no prompt before the
  person (SPEC 16.5): a call that needs permission is refused, AskUserQuestion and
  ExitPlanMode are answered at once as unanswerable (`Runtime._reply`), and `propose` and
  a wrap-up option with a call are refused (`_make_proposal`). The child goes on and says
  in its reply what it could not do.
- **Words that fit the life.** An unattended host's `Agent` description
  (`SubSessions.list_tools`) drops "the user can open and talk to each" and "billed
  apart", and says instead that nobody answers a helper, so `prompt` must hold all it
  needs and it skips what needs approval, and that its spending comes out of the life's
  daily amount, at most what is left of the day; `budget_usd` names the day, not the
  user's limit per sub-session. The life's base prompt (`life.PROMPT`) says it can hand
  self-contained side work to a helper, on a cheaper model for searching and reading,
  and that helpers are paid from its daily amount, so not for what a few steps of its own
  would do; without it, a life framed as living rather than working might never reach
  for the tool.
- **Its spending counts toward the life, as it goes.** `ToolContext.charge(usd)` counts
  what a call spends beyond Kaden's own inference; the runtime adds it to its usage as
  inference is (`Runtime._charge_call`, logged as `call_charged`), to the day's cost when
  the call was started in a life's own time. An unattended `SubSessions` charges a child's
  spending to the first call waiting on it (`SubSession.payers`, from the call's start
  until the child's process has quit), on each `UsageUpdated`; what it spent while no
  call waited is kept and charged to the next one. Nobody else talks to an unattended
  child, and it is closed once done.
- **Its day is a ceiling.** A child starts with a limit of at most the day left (with
  `budget_usd` and the user's limit per sub-session, as in the chats); once the day is
  spent, `Agent` and `SendMessage` are refused, and every running child is stopped,
  its result saying the day's amount is spent.
- **As in the chats otherwise:** `model`, `run_in_background`, `budget_usd`, `isolation`,
  the user's limit per sub-session, and the permission ceiling (the life's own policy).
- **Not shown in the app.** The app sees only the life's steps: the `Agent` call and its
  progress line, the child's current step. Listing the helpers in the life's view needs
  its process to expose its `SubSessions` over the channel; later.

### Alternatives considered

- **A print mode** (`kaden -p` from the life's shell, [a print
  mode](modules.md#a-print-mode-for-agents-and-scripts)). Also unattended and charged back, but it
  needs a new launcher mode, limits passed down by environment and a report file read
  back, and the life would drive helpers through Bash instead of the chats' tool. It stays
  proposed for scripts and agents with only a shell.
- **The app hosts the life's subagents.** Its desktop `SubSessions` could list them, but
  the life's tools run in its own process, and a tool there cannot reach the app's
  module: modules never call each other, and the channel carries RuntimeAPI only.
- **The parent answers its children's prompts.** The life's `SubSessions` could reply to
  each `PromptOpened` with a refusal; but a question or plan has no refusing reply, and the
  prompt would still have opened.
- **Charging once, when the call ends** (a cost on `ToolOutput`). Simpler, but the day
  would not see what running children spend, so several could each spend all of it.
- **A limit only, no charge.** Each child capped at the day left; the life's day would
  still not count what they spent, and the next ones would get the same amount again.
- **Charging the chats' subagents too.** The same mechanism would count them toward a
  chat's budget, but there the user talks to children outside any call, so their
  spending would be counted only in part; not asked for, and left as it is.

### Consequences

- The life hands self-contained work to helpers on a model it picks, and its own context
  keeps only their replies.
- A helper that needed the user does less, and says so; the life can tell the user.
- Its day covers its helpers. Children working at once may overshoot it by a request
  each, as the runtime's own limits do; a request in flight when a child is stopped is
  not heard, so not counted.
- Only the day is a ceiling: the parent's `max_cost_usd`, where it has one, counts the
  helpers' spending but does not cap or stop them (a life has none of its own).
- A helper of a turn the user started is held to the day too, though that turn does not
  count toward it, and runs on the life's cheaper model unless the call names one:
  `SubSessions` cannot tell whose turn a call is in.
- Each helper starts a process (a few seconds) and keeps a data folder in the life's.
- The user cannot open a helper or see its work beyond the step line.
