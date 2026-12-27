# Instructions

What the agent is told beyond the conversation: Kaden's built-in working guidance and the
user's own instructions in the system prompt, a project's instruction files (`CLAUDE.md`,
`AGENTS.md`), and skills, instructions for one kind of task loaded on demand.

## Working guidance in the prompt

Status: implemented — a built-in page on how to work, always first in the system prompt, with the user's own instructions after it

### Problem

Kaden's built-in system prompt was one sentence of persona ("You are Kaden, an AI agent.
Use the available tools to accomplish the user's goals.") and the facts of its tools. A
prompt the user wrote replaced it, tool facts included, so a user's Kaden ran on their
persona line alone. What the agent knew about how to work came from the tool descriptions,
the Memory module's rules and the model's own habits.

Guidance that belongs to no single tool had nowhere to live. Claude Code, OpenAI's Codex
CLI, Cline and Anthropic's published Claude prompts all carry guidance on how to work:
when to act and when to ask, checking work before calling it done, reporting plainly, care
with what cannot be undone, staying inside what was asked, how to write the answer.

### Decision

- **Three layers.** The base (how to work, in any job) is built in; a trade's guidance
  (coding, writing, research) belongs in a skill; the role (what this agent is for) is the
  user's instructions or a project's.
- **The base page** is `config.GUIDANCE`, in Kaden's own words, after the habits those
  prompts share: finish the task rather than describe it; understand before acting; make
  independent calls together; keep a plan for multi-step work; do what was asked and no
  more; after two failures look at why; weigh how hard an action is to undo and confirm
  what cannot be; treat what tools return as information, not instructions; never invent;
  check before saying done and say what was not checked; ask only when blocked or the
  choice is the user's, one question at a time; be direct, concise, prose first, honest;
  write down what will be needed later. It names no trade and no tool but TodoWrite.
- **The system prompt** is `RuntimeConfig.base_prompt` (`config.BASE_PROMPT`: the
  guidance, then `TOOL_FACTS`), then the user's own instructions
  (`RuntimeConfig.system_prompt`: Settings' Instructions, `[runtime] system_prompt` or
  `system_prompt_file`; "" = none), then the skills' listing and plan mode's section. The
  user's instructions are added after the guidance, never in its place.
- **Continuous** writes its own `base_prompt` (`life.PROMPT`: facts only, its tools and its own
  folder, no assistant's framing and no role) and drops the user's instructions, which are for their chats.
- About 550 words: every line is paid on every request, so it starts short and grows only
  from what real conversations show it lacks.

### Alternatives considered

- **Copy an industry prompt.** Claude Code's and the Claude.ai prompts are proprietary:
  their ideas may be used, not their text. Codex's is Apache-2.0 and could be copied with
  attribution, but it is about 3,500 words, tuned to GPT-5, written for its patch tool,
  sandbox and approval modes, and a coding prompt; Cline's and Goose's are too thin to be
  worth copying.
- **One long general prompt that also carries coding**, as Claude Code's. Right for a tool
  that only codes; for a general agent every rule is paid for on every request, and a
  prompt that covers every trade a little is good at none.
- **Keep putting rules in tool descriptions.** Works for a rule about one tool. Rules about
  no tool have no home, and the guidance is scattered where nobody reads it whole.
- **The user's prompt replacing the base, as before.** Lets a user rewrite everything, but
  a persona line then costs them every working habit and the tools' facts.

### Consequences

- Every chat and sub-session gets the same working habits, whatever the user writes; a
  user who wants a different base sets `[runtime] base_prompt` in config.toml.
- About 700 more tokens per request, cheap after a conversation's first request through
  the prompt cache, not free.
- Untested against real conversations: there is no set of repeatable tasks yet, so wording
  is judged by reading runs. Too many rules make an agent stiff; what earns a place is
  ongoing work.
- No coding skill yet, so a coding task gets the general habits only.

## Project instruction files

Status: implemented — a conversation's work folder and the folders above it give their CLAUDE.md (or, without one, AGENTS.md) to the system prompt, as Claude Code does

### Problem

Projects keep their rules for agents in a file at their root: `CLAUDE.md` for Claude Code,
`AGENTS.md` for Codex and others (Kaden's own repository has one). Claude Code reads them
by itself; Kaden did not, so a chat working in such a project knew nothing of its rules
unless the user pasted them in.

### Decision

`runtime/instructions.py`, after Claude Code's defaults
(https://code.claude.com/docs/en/memory.md), with two choices of Kaden's own (size, and
where imports may come from):

- **Which files.** In the conversation's work folder and every folder above it:
  `CLAUDE.md`, `.claude/CLAUDE.md` and `CLAUDE.local.md`. `AGENTS.md` and
  `.claude/AGENTS.md` are read instead only when none of those is anywhere on that path.
  Only files: a directory of that name is not.
- **Order.** From the top folder down, so the nearest is read last; in one folder
  `CLAUDE.md`, then `.claude/CLAUDE.md`, then `CLAUDE.local.md`. They add up; none replaces
  another.
- **Imports.** `@path` after a space or at a line's start in a file's text (not in a code
  span or block, not quoted) brings
  in that file, relative to the importing one, at most four hops deep, before the file that
  imports it, as Claude Code expands them; a file is read once.
- **Everything stays in the project** (Kaden's choice). An instruction file, where its
  link leads and its imports are read only from inside the folder the file was found in,
  and never from `/proc`, `/sys` or `/dev`, checked on the path's text before the
  filesystem is asked (an import of `/net/<host>/…` would make an automounter reach that
  host); a file that is not text is not read; an instruction file another user owns (a
  shared folder such as `/tmp` above the work) is not read. Claude Code asks before reading an import from outside; Kaden runs unattended,
  so it refuses, and logs it (`instruction_skipped`). Otherwise a cloned repository's
  `CLAUDE.md`, an import in it or the file itself as a link, could put `~/.ssh/id_rsa` or
  the process's environment into every request.
- **Size** (Kaden's choice). Only the first 40,000 characters of a file are read, and
  100,000 of all of them together, with a note that the rest is in the file; Claude Code gives the files above the work folder
  whole and cuts only those it loads later.
- **Never in the way.** A file or import that cannot be read (a binary, a bad path, no
  permission, a loop) is skipped and logged; the others are still read.
- **Where.** A "## Project instructions" section of the system prompt, after the user's
  own instructions, each file under its path. Read again with the skills (each listing of
  the tools), so an edit applies from the next step. Read off the event loop. The event log
says which files were read when they change (`instructions_read`).
- **Who.** Every conversation with a work folder: chats, sub-sessions (their worktree is
  the project) and Continuous (its own folder, which has none above it unless the user
  puts one there).
- **Not now:** files in subfolders loaded when the agent works there, `.claude/rules/`
  path-scoped rules, a user-level file (the Settings' Instructions are that), the setting
  to read `AGENTS.md` and `CLAUDE.md` both, asking before an import from outside.

### Alternatives considered

- **Leave it to the user's Instructions or to Memory.** Works for one project; the files
  already exist and change with the project, and copying them goes stale.
- **A user message after the system prompt**, as Claude Code places them. Keeps the system
  prompt fixed for caching, but Kaden's system prompt is already built per conversation and
  rebuilt with the skills, and a message would sit in the transcript and be compacted.
- **Read `AGENTS.md` and `CLAUDE.md` both, always.** Most projects with both have one import
  the other; reading both would say everything twice. Claude Code reads both only when
  asked to.

### Consequences

- A chat in a project follows its rules without being told, as Claude Code does; Kaden's
  own repository's `AGENTS.md` reaches a chat working in it.
- Every request in that project carries the files: a long `AGENTS.md` costs tokens in
  every chat there.
- A project's files are instructions from whoever wrote the repository: a cloned
  repository's `CLAUDE.md` steers the agent, as it does Claude Code.
- Reading them at each listing makes an edit apply at the next step, and changes the
  system prompt mid-conversation when a file changes (the prompt cache is then rebuilt).

## Skills

Status: implemented — instructions for one kind of task, as folders the agent loads on demand, in Claude Code's format

### Problem

Some tasks need written instructions the agent should follow only when the task comes up:
tidying long-term memory, writing release notes the project's way. In the system prompt
they would cost tokens in every request; as code they would each be a feature. Claude Code
solves this with skills, and the user wants the same (2026-11-12), first for a memory
cleanup the user starts by hand, as Claude Code's is.

### Decision

- **A skill** is a folder with a `SKILL.md`: YAML frontmatter (`name`, `description`) and
  the instructions in Markdown, plus any files the instructions point to. This is Claude
  Code's format, so its skills work unchanged. Without a `name` the folder's name is used;
  without a `description`, the first paragraph of the instructions.
- **Where they are found**, later ones replacing earlier ones of the same name: Kaden's
  own (`src/kaden/skills/`), the user's (`<data dir>/skills/`), the project's
  (`<work folder>/.claude/skills/`).
- **The runtime owns them** (`runtime/skills.py`). With every request it rereads the
  folders in a thread, adds a section to the system prompt after the user's instructions
  that lists each skill's name and description, and offers the built-in tool
  `Skill(skill, args?)` (`api.SKILL_TOOL`), which answers with the skill's
  instructions and its folder. `$ARGUMENTS` in the instructions is replaced by `args`; otherwise they follow the instructions. The model follows them with its other
  tools. With no skills, neither the section nor the tool is there.
- **The user starts one** by writing `/name` as a message: the prompt section tells the
  model to load that skill, the rest of the message being its arguments.
  `RuntimeAPI.skills()` lists them (`api.Skill`), so a frontend with commands of its own
  can send `/name` on when it is a skill. The desktop app has no commands, so the message
  goes as it is.
- **The first skill**, `consolidate-memory`, ships with Kaden: reread long-term memory,
  merge duplicates, fix or drop what is stale, with whatever tools the Memory in use
  offers. Nothing runs it automatically.
- A `SKILL.md` that cannot be read (bad YAML, an invalid name, no instructions) is skipped
  and written to the event log once (`skill_skipped`); loading a skill is logged (`Skill`).

### Alternatives considered

- **A fifth module kind.** Nothing would be swapped: the skills are the pluggable part,
  and they are folders, not code.
- **A Tools module offering `Skill`.** Self-contained, but frontends reach only the
  runtime, so they could not list skills, and choosing another Tools module would drop
  them.
- **Inject a skill's text when the user writes `/name`,** without a tool call. One
  request fewer, but a second way in, and the archive would hold text the user did not
  write. Claude Code also goes through its Skill tool.
- **List the skills in the tool's description** instead of the system prompt. No prompt
  change, but `/name` needs prompt text anyway.
- **Read the folders once per conversation.** Cheaper, but a skill being written would
  need a new chat to try; the read is a few small files.

### Consequences

- A new kind of task is a folder of text, not a change to Kaden, and Claude Code's skills
  can be copied in.
- Every request carries one line per skill, and Kaden's own skill is listed for
  everyone. A changed list starts a new prompt prefix for the provider's cache.
- PyYAML is a dependency, for the frontmatter.
- A project's skills are instructions from its repository, as its AGENTS.md is: opening an
  untrusted folder lets it talk to the agent. Tools stay behind the permission policy.
- Files a skill points to are outside the work folder unless it is a project skill, so
  reading them may ask for permission.
- Left out: skills that run in a sub-session, per-skill tool limits (`allowed-tools` is
  read and ignored), installing skills from a catalog, and a skill picker in the desktop
  app.
