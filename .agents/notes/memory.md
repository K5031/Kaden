# Memory

The Memory module keeps the archive of every conversation (messages, summaries, search)
and the agent's long-term memory. There are two: the built-in one
(`kaden.memory.sqlite`), with a profile and topic notes written by a save pass, and
`kaden.memory.files`, a folder of Markdown files per project written by the agent itself,
as Claude Code keeps memory. Related: [compaction](compaction.md).

## Memory as notes

Status: implemented — long-term memory is a profile and topic notes, an index always in view, saved after each answer

### Problem

Long-term memory was one flat list of short facts ("Is vegetarian"), all of it in every
prompt. It had three problems:

- **It did not scale.** Every fact cost tokens in every request and added noise, however
  unrelated to the conversation.
- **It learned rarely.** New facts were extracted only when a long conversation was
  compacted, and most conversations never got that long; otherwise only what the model
  happened to `remember` was kept.
- **A fact was one line.** "The Kaden project: what it is, what was decided, what is
  next" did not fit.

Agents that remember well keep topic files with a small index always in view and open a
file when it is relevant (Claude Code's memory: a `MEMORY.md` index and one file per fact;
Anthropic's memory tool: a folder of files the model checks before a task), and save as
they go (Claude's app saves "individual topics as you chat"). This copies that pattern
(the user, 2026-11-10).

### Decision

#### What is kept

- **Notes** (`api.MemoryNote`): a title, a one-line description and a text, one per
  project, person or topic. Each change is a revision; a note remembers the conversation
  that last wrote it, and keeps it as none when that conversation is deleted.
- **The profile**: the note titled `api.PROFILE` ("About you"), for who the user is and how
  they want answers. It always exists; it can be emptied but not deleted or renamed.

#### What every request sees

The system prompt gets the profile in full, then the index, one line per other note
("title: description", most recently written first), within the long-term budget. Note
texts are not loaded.

#### Tools

Memory's tools (`kaden.memory.tools`): `recall` (the archive, as before), `read_around`
(a recall hit with the messages before and after it), `read_note`,
`save_note` (creates, or replaces the note with that title, case ignored; the model reads
a note before changing it) and `forget_note`.

#### Saving after each answer

The runtime calls `Memory.maintain` once more after a cycle's last answer, before going
idle, and emits `MemoriesChanged` when it acted. The SQLite Memory then runs its save
pass when the newest message is an answer that calls no tool and comes after the last
saved one: the light model reads the messages since, with the profile, the notes' texts
that fit a budget and the index of the rest, and replies with `<save>` changes (a whole
text) and `<append>` ones (for notes it was shown by title only), or nothing. The prompt
asks for what the user said or decided, not the agent's suggestions, and nothing the
exchange does not state. A failed request is logged and the exchange read again after the
next answer. Compaction writes only the rolling summary.

The pass keeps what stays true and the agent cannot find again (the user, how they want
answers, their decisions and why, lasting facts about their work or setup), skips news,
what files, code or git already say, small talk and one-off requests, and saves a note
shown in full again without what is no longer true. It writes from the notes as it read
them before its request: a `<save>` of a note that changed meanwhile (the user's edit,
the agent's `save_note`) is skipped and logged, so that edit stays; an `<append>` adds to
the current text and still applies.

#### The user's side

`RuntimeAPI.notes`, `save_note` and `delete_note`. The desktop app's Memory window (also
the Memory page of its Settings) lists notes by title and description and opens one in an
editor. Air has none ([one box for Ambient](air.md#one-box-for-ambient)).

#### No migration

The SQLite store has a schema version (`SCHEMA_VERSION`, 11 for `memory.db`); a store of
another version is refused, as for every schema change. The user's store is converted by
hand.

Another Memory, [Memory like Claude Code](#memory-like-claude-code), keeps long-term
memory as a folder of files per project instead and can be chosen in its place.

### Alternatives considered

- **Keep the flat list and add a pass after each answer.** Learns more often, but the list
  still grows into every prompt and facts stay one line.
- **Notes loaded by search** (retrieval by similarity before each request). No index for
  the model to see, so it cannot know what it knows; needs an embedding model or a search
  that guesses relevance.
- **A pass in the background after the answer, outside maintain.** The user would never
  wait for it, but the runtime would need a second kind of Memory work outside cycles, and
  Stop, the budget and the per-conversation serialization would need rules for it.
- **Notes shown to the save pass as Markdown headings.** Tried first: Haiku copied a
  heading ("## Kaden: …") as the title of a new note. They are shown in the same tag form
  the pass writes.

### Consequences

- Memory stays small in every request as it grows, and holds more than one-liners.
- Kaden learns from ordinary conversations without being asked: in a check with Claude
  Haiku 5.5, a self-introduction made a profile and a project note, small talk saved
  nothing, and a later plan was appended to the project note, for about one cent over three
  turns.
- One light request after each answer; the agent stays busy ("Tidying up memory…") for a
  few seconds after the answer is shown.
- Notes listed by title only are not reviewed by the pass: cleaning them would mean
  showing them, which costs the light model's input.
- The pass can save something wrong or miss something; the user sees and edits everything,
  and can tell the agent to correct a note.
- There are no `remember` and `forget` tools and no fact list; a store of an older
  schema must be converted by hand.

## Memory like Claude Code

Status: implemented — a second Memory module, `kaden.memory.files`, keeps long-term memory as Claude Code does: a folder of Markdown files per project, written by the agent itself

Sits beside [Memory as notes](#memory-as-notes), which stays the built-in Memory.

### Problem

The built-in Memory keeps a profile and topic notes in SQLite, written mostly by a save
pass that a light model runs after every answer. In use it kept the wrong things: a note
on the Kaden project that repeated what the repository says, plus news of the day's work.
A light model reading one exchange cannot tell what is worth keeping.

Claude Code keeps memory differently, and well: one Markdown file per fact, typed, with a
`MEMORY.md` index loaded into every session, written by the main agent itself while it
works under written rules. The user wants exactly that (2026-11-11), and wants it as a
test of the architecture: keep the old Memory, build the new one as a module of its own,
and swap it in by configuration, starting from an empty store.

### Decision

#### A module of its own

`kaden.memory.files` (entry point `files`), chosen with
`[memory] factory = "kaden.memory.files:factory"`. Its archive (messages, summaries,
search, conversation metadata) is the built-in one's, shared through the base class
`SqliteArchive` in `kaden.memory.sqlite`, in its own file, `memory-files.db` (the
archive's schema, `SqliteArchive.SCHEMA_VERSION`, 4).
`SqliteMemory`, the built-in Memory, is `SqliteArchive` plus notes, the profile and the
save pass, in `memory.db` (schema 11). A subclass supplies what every request sees of
long-term memory (`_long_term`), what follows an answer (`_after_answer`) and what
deleting a conversation also erases (`_erase`).

#### The folder

- One memory folder per project, outside the project:
  `<data dir>/projects/<key>/memory/` (option `projects`), where `<key>` is the
  project's absolute path with `/` turned into `-` (`-home-k5031-Projects-Kaden`), as
  Claude Code names its project folders. The project is the git repository the
  conversation's work folder is in, the main one when that is a worktree, so every folder
  and worktree of a repository shares one memory; outside a repository it is the work
  folder itself (`folder.project_root`, which reads `.git` and asks no git command). A
  conversation without a folder uses the key `default`.
- In it, `MEMORY.md`, the index, and one `.md` file per memory, in Claude Code's format:

  ```markdown
  ---
  name: <short-kebab-case-slug>
  description: <one-line summary, used to decide relevance>
  metadata:
    type: user | feedback | project | reference
    modified: 2026-11-12T10:20:30.123Z
  ---

  <the fact; for feedback and project, then **Why:** and **How to apply:** lines.
  Related memories linked as [[their-name]].>
  ```

  `modified` is the time the file was written, set on every write by the agent or the
  user (`folder.stamped`), as Claude Code records it.

  `MEMORY.md` holds one line per memory: `- [Title](file.md) — hook`.

#### What every request sees

The memory rules (Claude Code's: the four types, what not to save, saving in two steps,
`MEMORY.md` as pointers only, check before saving, update or delete wrong memories, link
with `[[name]]`) and then the folder's `MEMORY.md`, from the top within the long-term
budget. Memory files are not loaded; the agent opens one when it is relevant.

The index is read when a conversation is first assembled in this process and kept for that
conversation, as Claude Code loads memory once per session: what the agent saves meanwhile
is in the conversation itself (its memory calls), and the start of every request stays the
same, so a provider's prompt cache stays valid. It is read again when the conversation's
rolling summary changes, since the prompt changes then anyway. A change made elsewhere
(the Memory window, another conversation) reaches an open conversation only then, or when
Kaden starts again.

#### The agent's tool

Claude Code writes memory with its ordinary file tools. Kaden's file tools belong to the
Tools module, and modules never reach into each other's storage, so this Memory offers one
tool on its folder, `memory`, with the commands of Anthropic's memory tool, which Claude
models know: `view`, `create`, `str_replace`, `insert`, `delete`, `rename`. `str_replace`
takes the Edit tool's `old_string` and `new_string`, not that tool's `old_str` and
`new_str`: beside Edit, the model gave the memory tool Edit's names, and each such edit
failed once. It is the edit Claude Code makes with Edit itself. Any other argument is
named back as unexpected (`additionalProperties: false`). Paths are
relative to the memory folder; anything that leaves it is refused. No pass after an answer
saves anything, and there is no profile: facts about the user are `user` memories.

#### What keeps it from going wrong

The layout is the smaller part. An agent that writes its own memory can save a wrong
fact, turn one remark into a trait, or leave an entry to go stale; what holds that in
check are the limits on writing, as in Claude Code, where its file tools refuse to change
a file that was not read:

- **Rules in every request** for what may be saved and what may not.
- **Read before write.** The tool changes, deletes or renames a file only if this
  conversation has read it and it is still as it was read (`tool.run_command`, `seen`): a
  memory written by another conversation or by the user is never altered unseen, and one
  that changed meanwhile is read again. `MEMORY.md` counts as read while it is what the
  conversation's prompt shows.
- **Small edits.** `create` writes only a new file; an existing one is changed with
  `str_replace` or `insert`.
- **An index that has to stay short.** As in Claude Code, a conversation is given the
  first 200 lines or 25 kB of `MEMORY.md`, whichever ends first (`folder.loaded_index`).
  A write that takes the index past that stands, but the tool answers with an error
  telling the agent to rewrite it, since what lies beyond is not seen again; from 80 %
  of either limit a write comes with a reminder to keep one line per memory, move detail
  into the memory files and merge or drop stale entries. A memory file has no limit of
  its own.
- **Everything is visible.** The Memory window shows every file, and they are plain files.

#### The contract

The notes API serves both modules. Each file is a `MemoryNote`: its path is the id and the
title, its frontmatter's description the description, its body the text. The notes methods
take `folder`, the conversation's work folder, which the runtime passes and a module with
one memory for all conversations ignores. `MemoryNote.fixed` marks a note that can only be
emptied (the built-in profile), so frontends no longer know the profile's title.

### Alternatives considered

- **Anthropic's names for `str_replace` (`old_str`, `new_str`).** What the memory tool
  has, but the model, which edits everything else with Edit, kept sending Edit's names;
  naming them back only cost it a second try.
- **Replace the built-in Memory.** Built first: the store went to schema 9 without notes,
  and the contract got memory-file methods instead of notes. It works, but leaves no
  choice, needs the user's store converted by hand, and does not show that a Memory can
  be swapped.
- **Refuse a write that takes the index past its limit, and cap each memory file.** Built
  first (200 lines, 4000 characters). Stricter than Claude Code, which lets the write
  stand and reports it, and has no limit per file; the user wants it the same.
- **Topic files that group related memories.** One file per memory is what Claude Code
  does ("one topic file per memory", one index line each): a single fact can be corrected
  or deleted without touching others, and files do not grow into pages.
- **A Memory written from scratch, without the shared archive.** The purest test, but it
  would copy the archive, search and erasure, which have nothing to do with how long-term
  memory is kept.
- **Let the agent use the Tools module's file tools on the memory folder.** Closest to
  Claude Code, but the Tools module would then write Memory's storage, and the folder sits
  outside the work folder, so every save would meet a permission check.
- **Memory-file methods in the contract beside the notes methods.** Frontends would need
  a second Memory window for the same job; a file maps onto a note without loss.

### Consequences

- Swapping Memory needed, outside the new module: the `folder` keyword and `fixed` in the
  contract, the runtime passing the open conversation's folder, frontends reading `fixed`,
  and the archive split out of `SqliteMemory`. Core, Tools and the runtime's loop are
  unchanged, and the same runtime test passes on both modules.
- Switching starts from an empty archive: the other module's conversations stay in their
  file and come back when switched back.
- Memory is written by the model doing the work, one fact per file; when it forgets to
  save, nothing catches it, as in Claude Code.
- Checked with Opus 5.5 in a git repository: a memory saved from a chat in a subfolder
  landed in the repository's memory folder with its `modified` time, and a chat at the
  repository's root answered from it.
- The guards cost a tool call: to change a memory the agent first views it. Checked with
  Opus 5.5: asked to update a memory another conversation wrote, it viewed the file, then
  replaced one sentence.
- An index left over its limit keeps its tail on disk but out of every conversation, until
  the agent rewrites it.
- Memory is per project: what Kaden learns in one project is not seen in another. A
  project is a whole repository, so a chat in a subfolder or a worktree shares its memory.
- The files can be read and edited outside Kaden. Their edits keep no revisions.

## Memory recall

Status: implemented — before the agent answers, the runtime brings up the long-term memory notes relevant to what just came in, as Claude Code does

### Problem

Every request carries the memory index (the notes' titles and one-line descriptions),
and the agent opens a note when it judges it relevant. It often does not: a note is used
only if the agent thinks to look, and the index line alone has to be enough to make it
look. As notes grow in number, their lines grow less telling, and the agent misses what
it knows. A life is woken by things the user did not phrase as a question (a Bilibili
message, a new video), where nothing prompts it to look at all.

Claude Code solves this with recall: before the model answers a message, a small side
call picks the memory files that look relevant to it, and their text is put in front of
the model with the message. The index stays; recall adds what the model would otherwise
have had to think of opening.

### Decision

- **When:** whenever text came in for the agent: the user's messages and notices
  delivered from the inbox (`notify`, a kept watch's firing), and the firings of the
  conversation's own watches, at the start of a cycle or mid-cycle (a queued message).
  Recall (`Runtime._recall`) runs once for what came in, after memory upkeep and right
  before the next inference. Not for the runtime's own prompts (the activation notice, a
  life's "time has passed" notice): they ask nothing memory could answer. Claude Code
  recalls for the user's messages; recalling for notices too is Kaden's own, for a life
  woken by the world.
- **What is chosen from:** the notes `Memory.notes()` lists, less those every request
  already shows (a new `MemoryNote.always_shown`: the built-in profile, the files
  module's `MEMORY.md`), less those already recalled and still in the conversation's
  assembled context, unchanged since. No call when no candidate is left.
- **Not twice:** what is still in view decides. Each recall notice names its notes with
  their id and when they last changed, in a line the runtime reads back from the
  assembled context. A recall that compaction summarized away can come again, and a
  restart forgets nothing.
- **How it is chosen:** one call on the maintenance model (`light`), budgeted and metered
  as maintenance is, charged as the cycle's own time or the user's as the cycle is,
  cancelled by Stop. It sees what came in (capped, marked as data to choose for, never to
  follow) and each candidate's title and description, and answers with at most 5 titles,
  one per line, or nothing. Only exact candidate titles count; anything else is ignored.
  A refused or failed call, or a Memory that fails to list the notes of the conversation's
  folder, recalls nothing and is logged; the turn goes on.
- **How it reaches the agent:** a hidden notice of Kaden's (not in the chat, kept in the
  transcript, as the voice notices are): "From your memory, as you wrote it earlier;
  check what may have changed", then each note's title, its id line, and its text. In
  the transcript, it stays in the cached prefix and says when a note was brought up.
- **What the Memory modules do with it:** the built-in module's save pass skips hidden
  notices of Kaden's, so a recalled note is not saved again as news. The files module's
  memory tool still asks for a note to be viewed before it is edited: recall does not
  count as viewing.
- **The event log** records each recall: how many candidates, and the titles chosen.

### Alternatives considered

- **Recall instead of the index (retrieval only).** Discussed with the user: the index
  tells the agent what it has, so it can look for what retrieval missed; retrieval alone
  fails silently, and drops standing rules most.
- **Embedding search.** A vector index over notes: no call per turn, but a dependency and
  an index to keep, and similarity to the message misses notes whose relevance is not in
  the words (a rule about how to reply). A model reading titles and descriptions is what
  Claude Code does.
- **Recall every note.** Fine at five notes; at a hundred it is the context, and the cost
  that the index exists to avoid. Recalling all while they fit a small budget, and
  choosing only past it, would save the call early on but adds a second path for what
  is not yet a cost.
- **Let the Memory module recall.** It owns the notes, but choosing needs inference, which
  the runtime meters and budgets; modules never call each other.

### Consequences

- What the agent knows comes to it unasked: a Bilibili message from the user brings the
  note on how to answer there, without the agent thinking to open it.
- A call on the maintenance model each time something comes in while there are notes
  to choose from: a fraction of a cent each; a life woken often pays it each time.
- The chooser may pick wrongly; the index stays, so a missed note can still be opened.
- Third parties write what comes in (a Bilibili message) and so steer which notes come
  up: only the agent sees them, but it may then answer that sender. The chooser is told
  that text is data; what to say to whom stays the agent's judgment.
- Recalled text is archived again with each recall, and search finds it there.
- In the files module, a recalled note must still be viewed before the memory tool
  edits it.

## Segment summaries

Status: proposed — keep a summary per stretch of conversation, searchable, each tied to its messages

### Problem

`recall` finds messages by their words. A vague question ("what did we decide about the
sidebar?") often shares few words with the messages that answer it, and a keyword hit is
one message on its own. `read_around` shows a hit with its neighbours, but there is no
overview of a long conversation's stretches to find the right one by meaning first.

SqliteMemory keeps one summary per conversation and replaces it at each compaction: the
new one rewrites the old summary plus the next stretch. Every earlier summary is lost,
and none says which messages it covers on its own.

### Proposal

- **One summary per stretch.** Each compaction also writes a summary of only the messages
  it compacts: from the previous summary's `through_seq` to its own. The rolling summary
  in the context stays as it is; segment summaries are kept alongside it, never replaced.
- **Searchable.** Segment summaries are indexed like messages (FTS5). `recall` returns
  matching summaries with their message range, ahead of or next to message hits.
- **Tied to their messages.** A summary hit names its first and last message, so the
  agent opens the stretch with `read_around`, or a variant that reads a range.
- Storage: a new table with the conversation, the seq range, the text and when it was
  written; a new schema version. Summaries already compacted are not rebuilt.

### Alternatives considered

- **Keep every rolling summary.** No new prompt, but each one repeats and compresses the
  ones before it: a chain of ever-shorter versions of the same history, not a summary of
  each stretch, and none is tied to a range of messages.
- **Return neighbours with every recall hit.** No new storage, but it spends tokens on
  context for hits the agent does not need; `read_around` opens it on demand instead.
- **Embeddings for semantic search.** Finds meaning without a summary per stretch, but
  needs an embedding model or service, a dependency Kaden does not have.

### Acceptance criteria

- A compaction writes one segment summary covering exactly the messages it compacted.
- `recall` finds a segment summary by words in it that no message in its range contains,
  and the hit names the range.
- The agent can open a summary's messages in one call.
- Deleting a conversation deletes its segment summaries.

### Risks

- One more model output per compaction: more tokens, or a combined prompt that must
  produce both the rolling summary and the segment summary reliably.
- A summary hit that reads well but misleads: the raw messages stay the source of truth,
  so the agent should open them before relying on a detail.
- Build only after real use shows `recall` and `read_around` falling short; until then
  the cost is not known to buy anything.

## Published notes

Status: proposed — a Memory module in which an agent keeps its own notes and also sees notes another agent published for it, which it can read but not change; not to be built before a run shows it is needed

Sits on [Memory like Claude Code](#memory-like-claude-code).

### Problem

A Kaden's long-term memory is its own: a folder of notes only it reads and writes. There
is no way for one Kaden to know what another has learned, except by being told in a
message.

The case that asks for it is a fleet (KFM, the "Shared team memory" note there): a
supervising agent reads a project and works something out, and every agent it starts
finds the same thing out again from nothing. The same holds outside a fleet for anyone
who runs several Kadens on one body of work.

Letting every agent read and write one folder is the obvious answer and the wrong one:

- **A supervisor's notes are not for its agents.** They hold what it thinks of their
  work, what its user said in confidence, the budget, plans not yet decided. Most of the
  rest is noise to an agent with one task, paid for at the start of every conversation.
- **A note written below is read above as fact.** An agent that was misled, by a page it
  read or by its own mistake, writes into what every other agent starts with. Nobody
  chose to pass it on.

### Proposal

Notes flow one way: an agent publishes, others read.

- **A module of its own, `kaden.memory.published`**, built on `kaden.memory.files` the
  way that one is built on `SqliteArchive`. The agent's own memory is that module's,
  unchanged: its folder, its rules, its `memory` tool.
- **Two options**, both folders of notes in the same format (an index and one file per
  note):
  - `reads`: folders whose notes this agent sees and cannot change. Their indexes are
    shown beside its own, each under a heading that says whose notes they are and that
    they are read-only; the `memory` tool views their files and refuses every other
    command on them.
  - `publishes`: one folder this agent writes for others, with the commands and guards
    its own memory has. The rules say what belongs there: what the readers need to know
    to do their work, never what is about them or not for them.
- **Nothing about fleets in Kaden.** Who publishes to whom is configuration. KFM's
  Kaden harness writes it per unit: a unit reads what the units above it publish, and a
  unit that can have agents publishes for them.
- What an agent learns still goes up in its report; whoever reads the report decides
  whether it becomes a published note.

### Alternatives considered

- **One memory folder for all** (`kaden.memory.files` with every instance's `projects`
  pointing at one place). A settings change and nothing to build; it fails on both counts
  above.
- **Two options on `kaden.memory.files` itself.** Less code than a module. But that
  module is Claude Code's memory, kept the same on purpose, and every user of it would
  carry rules and a tool path for something only some setups have.
- **Notes as fleet tools in KFM** (publish and read through its tool server). Works for
  any agent program, not only Kaden, and KFM decides who may write. But the notes would
  not be in view when a conversation starts: an agent would have to think to look, and
  KFM would rebuild what Memory already has (the index, its limits, read before write).
- **Everything in messages**, as now. Nothing is known that the sender did not think to
  pass on, and it is written and read again for every agent.

### Acceptance criteria

- A note one instance publishes is in what another instance, configured to read that
  folder, starts its next conversation with.
- The reading instance cannot create, change, rename or delete a published note, and its
  own notes are not visible to the publisher.
- An instance without the two options behaves as `kaden.memory.files` does.
- A fleet's job costs less with published notes than without, measured.

### Risks

- **Not shown to be needed.** No run has had agents pay to learn the same thing twice;
  the agents below a lead have lived for two minutes.
- **Reading is paid for.** Every reader carries the published index in every request;
  it needs the same limits as an agent's own.
- **An open conversation does not see new notes.** The index is read when a conversation
  is first assembled; an agent that runs for hours sees what was published since only if
  it looks.
- **A wrong published note misleads every reader**, and they cannot correct it; only a
  report upward can.
- A reader several ranks down reads several folders: more to carry, and nothing settles
  which note wins when two disagree.

## History as of a snapshot

Status: proposed — a frontend can read the history as of the snapshot it took, so a message is never shown twice or lost

### Problem

To catch up, a frontend takes `snapshot()` (which names the last event, `seq`) and then
awaits `history()`. A message saved while it waits is in that history and also arrives as
a `MessageCommitted` after the snapshot's `seq`, so it would be shown twice; reading the
history first loses it instead. Nothing ties a history to an event number. The window
frontends' shared view model keeps the ids of the messages it has drawn
(`viewmodel.ConversationModel._seen`) and ignores a `MessageCommitted` for one of them.

### Proposal

`history()` takes the snapshot's `seq` and returns the transcript as of that event (or a
message after the snapshot arrives only as `MessageCommitted`). The frontends' lists of
drawn ids go.

### Alternatives considered

- **Frontends remember drawn ids** (what they do today). No contract change, but each
  frontend has to know to do it.

### Acceptance criteria

- A message committed between `snapshot()` and `history()` is shown once, in every
  frontend, without a list of drawn ids.

### Risks

- The Memory module would need to answer "as of" an event, which it does not record today.

## Frontends ask what Memory supports

Status: proposed — a frontend learns whether memory can be listed, edited and deleted before it offers the controls

### Problem

`RuntimeAPI` says frontends hide the memory and delete controls when the Memory module does
not support them, but the only way to find out is to call and catch `NotImplementedError`.
The desktop app shows its Memory action only when `notes()` returns something
(`MainWindow.check_memory`), and can only disable Delete after a delete has failed
(`viewmodel.Controller.can_delete`).

### Proposal

A capability flag on `Settings` or `RuntimeSnapshot` saying whether memory editing and
deletion are supported; the frontends read it to show or hide their controls.

### Alternatives considered

- **Probe and catch** (what frontends do today). No contract change, but a control that
  fails is shown first.

### Acceptance criteria

- With a Memory module that supports neither, no frontend shows memory or delete controls,
  and none is found out by a failed call.

### Risks

- A flag on the snapshot is one more field every program driving Kaden sees.
