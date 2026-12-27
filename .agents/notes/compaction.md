# Compaction

Compaction replaces the older part of a conversation with a rolling summary, so what is
sent stays within a budget; the newer part stays word for word, and the archive and
`recall` keep every message. Memory compacts within the room the runtime gives it
(`ContextRequest.max_tokens`); the runtime holds the requests a summary is written with.
Related: [memory](memory.md).

## Summaries that resume the work

Status: implemented — a compaction summarizes all but the newest tenth of a conversation, in fixed sections that begin with the work under way and its next step, as Claude Code's summary carries it

Related: [compaction window](#compaction-window),
[Claude Code-style idle compaction](#claude-code-style-idle-compaction),
[segment summaries](memory.md#segment-summaries).

### Problem

A compaction replaced the older half of a conversation with a rolling summary in one
block of prose ("goals, decisions, facts, open tasks and their status"), and kept the
newest half word for word. That half costs: a long chat sent about two thirds of its
window each step, against about half for Claude Code, which summarizes everything. The
user wanted Claude Code's saving. Summarizing more is only safe when the summary can
carry the work on, and the prose asked for neither what was being done nor what comes
next, nor for the user's own words. Claude Code's summary has fixed sections ending
with the current work and the next step; this project's own sessions resume from it
mid-task.

### Decision

- **All but the newest tenth is summarized** (`CompactionConfig.remove_fraction` 0.9,
  `memory.sqlite.COMPACTION`, both Memory modules' default): about a quarter less sent per
  step on a long chat, and compactions about half as often. The newest tenth, with the
  work under way, stays word for word, as `SPEC.md` §8.3 requires some does.
- **The light model reads the whole slice, or less of it**, when it writes the summary
  (with a cold cache: [compaction as Claude Code's](#compaction-as-claude-codes)). The
  slice is about 81% of the window; a maintenance model whose window is smaller (say 200K under the 400K cap) is
  given the largest cut it can read (`_choose_cut`), which can be about half: then the
  saving does not come, and nothing fails. Kaden's defaults (the main model) and Claude's
  1M-window models read it whole.
- **Sections** inside `<summary>`, in Kaden's own words (Claude Code's structure, not its
  text), the work under way **first**, not last as in Claude Code: an overlong summary is
  cut at its end (`_parse_output`), and these sections matter most. A section with
  nothing in it is left out.
  - A chat (`_CHAT_SECTIONS`): the current work, where the summarized part ends; the next
    step, only when the user asked for something not done (else left out, so none is
    invented), with their latest instruction quoted; pending tasks; what the user asked
    for and why; their messages, the recent ones each and older ones where they changed
    what is wanted; key facts; files and code, with the lines worth keeping; errors and
    fixes; problems solved and open.
  - A life (`_LIFE_SECTIONS`, a conversation with a `duty`): what they are doing now;
    what they meant to do next; what has happened; the people and things in their life.
    "They" is said to be the agent. No files and code: a life's work is not a project's.
- **Both prompts**: the light model's (`_SYSTEM_PROMPT`, which says the excerpt is to be
  summarized, not answered, and that the messages after it stay word for word) and the
  one that continues the conversation, in the idle pass or while the cache is warm
  (`_IDLE_PROMPT`, which asks for where the work stands briefly, as its
  details stay in context). The topic list after the summary is unchanged: search
  needs it. The budget is unchanged (`summary_fraction`, 5% of the window: 20K tokens
  at the 400K cap).
- **Not checked on a real conversation first.** The plan was to read summaries the light
  model writes this way on real long conversations before moving `remove_fraction`; the
  user chose to move it at once. The tests check what the prompts ask for, not how well
  a model answers.

### Alternatives considered

- **Summarize everything, as Claude Code.** About a third cheaper per step than half
  (90%: about a quarter), but nothing of the work under way stays word for word, and
  `SPEC.md` §8.3 requires that some does. Claude Code can: its summary is written by the
  main model, and its work is in files it reads again; Ambient's life is not.
- **Half, as before.** The most kept word for word, at about a third more sent per step.
- **A thinking block first** (Claude Code has the model analyse before it writes). Better
  summaries from a weaker model, but output tokens on every compaction, and the light
  model's output budget is the summary's (taken up as an analysis in the prompt, with
  the output budget doubled for it, in [compaction as Claude
  Code's](#compaction-as-claude-codes)).
- **The main model for every summary.** Claude Code's quality, at the cost the change is
  to save; the main model writes it while the cache is warm, in the idle pass and in a
  turn ([compaction as Claude Code's](#compaction-as-claude-codes)).
- **Prose, with "say what is being done" added.** Smaller, but a free-form summary
  rewritten every compaction drifts; fixed sections keep each kind of fact.

### Consequences

- Long conversations cost about a quarter less per step; each compaction summarizes more,
  so the model writing it reads more per compaction, and less of the past stays word for word:
  older detail lives in the summary, the archive and search (`tests/test_memory_sqlite.py`).
- Whether the model writing the summary fills the sections well is unverified: a thin or invented
  section now carries more, as less stays verbatim. Reading a real summary is the check.
- A small window's budget (6K at 128K) may be tight for every section; an overlong
  summary loses its last sections first, the least needed.
- A turn longer than the tenth is cut inside (`_cuts`' fallback, at an assistant message,
  its request kept in view as `_State.task`), which at half happened only for a turn
  longer than half. Its view stays well-formed; with a light model that cannot read the
  whole slice, the cut can fall inside an older turn, whose request is then the one
  kept in view.

## Compaction window

Status: implemented — what is sent is capped at 400K by default, below a 1M window (`compact_window`, as Claude Code's `autoCompactWindow`), and compacted at 90% of it; Continuous caps it at 150K

### Problem

A conversation compacted only when it filled 90% of the model's window grew, on a 1M
window, to about 900K tokens; one that never ends, as Continuous's, only grows. Each
request that finds the prompt cache expired sends all of it again at the cache-write
price. In Ahri's event log (4.3 days, Opus 5.5): 283 wakes; 52 came more than five minutes
after the one before, and so missed the cache; the conversation grew about 37K tokens a
day and stood at about 175K, so each such wake cost about $0.88 and would cost about $4.50
near 900K.

### Decision

- `compact_window`, a runtime setting in tokens (`[runtime]` in config.toml or the saved
  settings), at least 100000 as Claude Code's floor. What is sent, system prompt and tools
  included, is kept to at most that many tokens: `Runtime._context_request` caps the room
  left after the output reserve, and Memory, seeing the smaller `ContextRequest.max_tokens`,
  compacts within it as it does within the window. No new contract field (the
  `ContextRequest.max_tokens` comment names the cap): every share in `CompactionConfig`
  (trigger, summary size, long-term budget) follows the smaller budget, so the summary's
  cap shrinks with it.
- **400K unless set** (`AUTO_COMPACT_WINDOW`), Claude Code's `auto` window on a model with
  a native 1M window: a model with less uses its own; `compact_window` set wins, up to the
  model's window (1000000 for all of a 1M one).
- **Compacted at 90% of it** (`CompactionConfig.trigger_fraction`), a share, so it fits any
  window, small ones included.
- The output reserve stays that of the real window: capping the window instead would cut
  the reply limit with it.
- Continuous writes 150000 into its settings at each start (`life.COMPACT_WINDOW`). Right
  after a compaction about an hour and a quarter of Ahri's life stays word for word (the
  newest tenth: [summaries that resume the work](#summaries-that-resume-the-work); its
  context grows about 224K tokens a day), and the next compaction comes about 10 to 11
  hours later; the rest is in the rolling summary, and the archive and `recall` keep every
  message. The user's chats get 400K, or the model's window when smaller.

### Alternatives considered

- **Idle compaction as Claude Code has it**: compact about an hour after the last request,
  just before its one-hour cache expires, so the summary request reads the warm cache.
  Claude Code's summary is written on the main model, for which the warm cache matters;
  with the summary written on the light model, by estimate compacting just before expiry
  and compacting at the next cold wake cost the same within a cent or two. It needs a
  timer that runs a model request nobody asked for, and it fires in
  Claude Code only from 200K tokens. The saving comes from the conversation being smaller
  afterwards, which the window gives without the timer. Built on top of the window, with
  the summary request reusing the cache on the main model: [Claude Code-style idle
  compaction](#claude-code-style-idle-compaction), and for compactions in a turn
  [compaction as Claude Code's](#compaction-as-claude-codes).
- **Compact at the first request after the cache expired.** Costs nothing extra in cache
  writes, since that request writes all of it anyway, but saves a few cents per compaction
  over compacting whenever the limit is reached; the size limit is what saves.
- **The one-hour cache in place of a window.** Replayed on Ahri's log (5.3 days, Opus 5.5)
  it costs about a quarter less ($36 against $48): 36 wakes came 5 to 60 minutes apart and
  read their context instead of writing it, which outweighs every request writing its new
  part at 2× the input price instead of 1.25×. It is a Core option the user sets in
  config.toml ([settings](../../docs/settings.md)), which Continuous copies, and it
  complements the window rather than replacing it: a wake more than an hour later still
  sends all of it.
- **A `CompactionConfig` option in tokens.** Memory's own option, but a life copies its
  parent's config.toml, and a third-party Memory refuses options it does not know, so
  Continuous could not set it for whichever Memory runs.
- **Claude Code's margin** as the trigger: its docs give 400K compacting at about 367K
  and 1M at about 967K, which fits the window less min(max output, 20K) less 13K. Under
  the 400K cap it compacts within 7K of 90%; on a smaller window it would need Kaden's
  reply reserve (up to a quarter of the window) cut to 20K, with a reply's limit trimmed
  near a full context. The models with such windows are rarely used.
- **The model's whole window for the chats.** The most kept word for word, but a step of
  a long chat on a 1M model sent up to 900K tokens, at 2.25× the cost of one at 400K.
- **100K for Continuous.** Saves an estimated $5 a day rather than $3, but keeps about a
  day of the life word for word, and the summary's share is then a larger part of a small
  context.

### Consequences

- Ahri's wakes after an expired cache cost less, and stop growing with the life's age.
- Ahri remembers all but the last hours of its life only through the summary, its memory
  notes and `recall`; summaries are rewritten more often, so their details fade sooner.
- A long chat on a 1M model costs at most about 400K tokens a step, and keeps less word
  for word than before.
- The life's value is fixed in code: a user who wants another one for Continuous cannot
  set it there.

## Claude Code-style idle compaction

Status: implemented — a long conversation left idle is compacted just before its one-hour prompt cache expires, by a request that continues the conversation's own, as Claude Code does

### Problem

When a long conversation is picked up again after its prompt cache has expired, the first
request sends all of it again at full price. Claude Code avoids this with idle compaction
(`idleCompaction`, on by default, https://code.claude.com/docs/en/settings-reference.md):
with the one-hour cache, a conversation of at least 200K tokens (at least 100K by setting)
that has been idle about an hour is compacted while the cache is still warm. Its summary is
written by the main model in a request that repeats the conversation's system prompt,
tools and messages, so it reads them at the cached price
(https://code.claude.com/docs/en/prompt-caching.md).

Kaden's size limit ([compaction window](#compaction-window)) keeps each
request small, but a summary written by the maintenance model is a request of its own,
which shares no cache with the conversation, and a conversation over the limit is still
sent whole, cold, after a long pause. The user prefers matching Claude Code's
design where there is one.

### Decision

On top of the one-hour cache, which is a Core option (`cache_control` with
`ttl = "1h"`, [settings](../../docs/settings.md)):

- **A timer outside turns.** After a turn whose prompt had at least `idle_compaction`
  tokens (`RuntimeConfig`, Claude Code's 200K by default, 0 = off; Continuous sets 100K,
  as its window is 150K), while the agent stays idle, the
  runtime runs an idle pass 5 minutes before the model's cache of that request expires,
  counted from when the request was sent, and checked by the clock once more before it
  runs (the timer's clock stops while the computer sleeps).
  It runs only when the model reports a cache of an hour or more
  (`ModelInfo.cache_ttl_s`, from the Anthropic Core's options), and not when a compaction
  ran since that request, or when the request it would send no longer starts as that one
  did (another model, system prompt or tools), as nothing would then be read from the
  cache. The runtime's loop runs it, so a message
  a wake or a background operation's result meanwhile ends the pass, so what comes next
  reads the cache as the pass found it; Stop ends it too. It starts no
  turn, says nothing, and is charged as the turn it follows was (a life's own time or
  not).
- **Memory only compacts** (`ContextRequest.idle`): what its next compaction would cut,
  below its threshold too, and nothing else (no title, seed or save pass).
- **The summary request continues the conversation's.** `Completion(in_conversation=True)`
  sends the request a turn would send now (system prompt, tools, assembled context, the
  turns' model and provider options, `maintenance=False`), with Memory's instructions as
  one user message at the end. The model sees the whole conversation rather than a
  transcript, so the SQLite Memory asks it to summarize all of it, as Claude Code's
  compaction does, merged with the summary in its instructions; Memory still cuts where its
  next compaction would, and the newer part stays word for word. An answer that calls a
  tool, or has no `<summary>`, went on with the work and compacts nothing.

The pass is logged as `idle_compaction_scheduled`, `idle_compaction` and
`idle_compaction_end` with its outcome, or `idle_compaction_skipped` and
`idle_compaction_held` with why.

### Alternatives considered

- **Naming where the summary ends** (the first message kept, by its opening and time).
  Summarizes only what is cut, but in a long task with no later message of the user's
  there is nothing to name, and openings repeat ("continue", a tool call); the summary of
  the whole conversation costs a little of its budget on what also stays word for word.
- **The size limit alone** ([compaction window](#compaction-window)). Keeps
  conversations small at every turn with no new mechanism, but a wake an hour later sends
  all of it at full price.
- **Compact at the first request after the cache expired.** Costs no extra cache writes,
  but the summary is read uncached and the turn waits for it.
- **The main model's summaries without the cache reuse.** Better summaries, but each
  reads the older part at full price: about $0.36 for 75K tokens on Opus 5.5, against about
  $0.08 with a warm cache and $0.05 on Haiku.
- **The one-hour cache alone** (a Core option). Replayed on Ahri's log (5.3 days, its
  light-model requests priced as such), it saves about $12.70 of $48 on Opus 5.5, and about
  $6.30 of $26 on Sonnet 5.5: most of the saving, with no new mechanism.
- **Claude Code's 200K for Continuous too.** It never fires under Continuous's 150K
  window. Raising the window instead (250K with 200K) keeps about 17 hours word for word
  rather than 10, for about $1.90 a day more on Sonnet 5.5; with no window at all, about
  $6.80 a day against $3.86. 100K is Claude Code's least.
- **Maintenance options for the summary request** (thinking off, `tool_choice` none).
  Anything that differs from the cached request voids the cache, so the request is a
  turn's and tool calls in the answer are dropped instead.

### Consequences

- Replayed on Ahri's log (5.3 days, keeping half the conversation, as compaction then
  did, and a 3,000-token summary; not measured since it keeps a tenth), the pass from 100K
  fires 4 times and saves about $5.40 beyond the one-hour cache on Opus 5.5 ($30 against
  $36), about $2.90 on Sonnet 5.5. Without the one-hour cache it never runs.
- Two contract additions (`ContextRequest.idle`, `Completion(in_conversation=True)`), one
  field (`ModelInfo.cache_ttl_s`), and a spec change: maintain runs outside a cycle, in
  the idle pass. The runtime holds both requests, so modules still never call each other.
- A conversation compacted at the hour and never opened again paid for a summary for
  nothing; Claude Code accepts this.
- The summary is written by the conversation's model, which may say more, and cost more to
  keep in context, than the maintenance model's.
- A change to the system prompt since the last turn (the built-in notes Memory's index
  after a save, the user's instructions) skips the pass, as all of the request would be a
  cache miss: with that Memory it runs only after exchanges that saved nothing.

## Compaction as Claude Code's

Status: implemented — the summary is written by the main model from the conversation's warm cache, after an analysis; the user compacts on request with a focus (/compact); the files read are put back after it

Related: [summaries that resume the work](#summaries-that-resume-the-work),
[Claude Code-style idle compaction](#claude-code-style-idle-compaction),
[compaction window](#compaction-window).

### Problem

Kaden's compaction summarizes all but the newest tenth, in Claude Code's sections. Four
things Claude Code does were left, and the user wanted all four:

1. **Who writes the summary.** Kaden's compaction in a turn asked the maintenance model
   (Haiku, for this user) to read the older messages afresh; only the idle pass continued
   the conversation's cached request on the main model. Claude Code's summary is the main
   model's, continuing the conversation. The summary carries 90% of it.
2. **Analysis first.** Claude Code has the model go through the conversation before it
   writes the summary.
3. **Compacting on request.** Claude Code's `/compact`, with words on what to keep.
4. **What it was working on, put back.** After compacting, Claude Code attaches the files
   it read most recently, as they are now.

### Decision

#### 1. The main model, from the warm cache

- A compaction in a cycle whose conversation's last request is still in the provider's
  cache (sent within the model's `cache_ttl_s`, less `IDLE_LEAST_LEFT_S`:
  `Runtime._cache_warm`) is written as the idle pass's is: the conversation's next request
  (`Runtime._warm_turn`, built only when Memory asks, under the memory lock, and only if
  it continues the cached one) with the summary request as a last user message
  (`Completion(in_conversation=True)`), on the main model, its thinking a turn's, the
  cache read at a tenth of the price. Its output is capped at what the window leaves.
- **The maintenance model otherwise, and as a fallback in the same compaction**: with a
  cold cache, a model that keeps no cache, a request that cannot be built or no longer
  continues, too little room left for the summary, a call that fails (a CoreError: just
  past the window, say), or an answer that is no summary (a tool call, or cut off). So a
  failed continuation costs one try, not one per step. The idle pass, whose point is the
  cache, does not fall back.
- **Contract:** `Completion.continues` says whether `in_conversation` is offered: in the
  idle pass, and in a cycle while the cache is warm (both maintains of a cycle, before
  inference and after the answer). Memory's compaction uses it whenever offered.
  `Completion.compacted()`: Memory calls it once a compaction's summary is committed,
  so the runtime reports a compaction (and puts files back) only then, not for output
  that was no summary. `ContextRequest.idle` keeps its meaning.

#### 2. An analysis first

- Both prompts ask for `<analysis>`, going through the conversation in order, before
  `<summary>`; `_parse_output` drops a leading one, even cut off by the output limit, so
  it never becomes the summary (a summary quoting the tag keeps it). A summary cut off
  before `</summary>` is no summary: the context is kept, not a half. The output budget
  doubles the summary's for it (`_output_tokens`). Prompt-only: it serves the maintenance
  model, whose thinking the user's `maintenance_options` turn off.

#### 3. `/compact`

- **`RuntimeAPI.compact(focus="")`**, while IDLE, STOPPED or FAILED (BUSY or NOT_STARTED
  refused; a new chat with no messages: NOT_PENDING, "nothing to compact"; a spent
  budget: BUDGET), ending a due idle pass first so the two never compact the same tail
  twice. It runs as the idle pass's task (`Runtime._compact_now`), so Stop, a message
  sent meanwhile, another conversation and shutting down end it as they end that, and
  a second `/compact` while one runs is BUSY: Memory compacts now, below its threshold
  too, and nothing else (`ContextRequest.compact`), its summary keeping
  `ContextRequest.focus`, the user's words (`_focus` in both prompts). It continues the
  conversation when the cache is warm, as any compaction. No turn follows;
  CompactionStarted and CompactionFinished show it.
- **The desktop**: `/compact` or `/compact <focus>` (after a space or a new line) in a
  message box calls it instead of sending; refused, the text stays in the box
  (`viewmodel.COMPACT`, in `Controller.send`, so in the chats' and the life's views
  alike). Headless: the `compact` command, as every RuntimeAPI command is.

#### 4. Files put back

- **`Tools.after_compaction(conversation_id, max_tokens) -> str`**, optional (`""` by
  default): what the agent should see again, in about four characters a token. The
  built-in Tools give the files the conversation read or wrote most recently (their read
  record), newest first, each at most a quarter of the budget, as they are now: opened as
  a confined Read opens them (a regular file in the work folder, reached without links;
  never a pipe or a device), only as much read as fits, binary ones left out. They are not
  recorded as read: the agent saw them through no Read, so changing one still needs one,
  and the guard against overwriting the user's changes holds.
- After a compaction that summarized (`_Completion.compacting`), the runtime asks each
  Tools module under the memory lock, within `AFTER_COMPACTION_SHARE` (5%, as the
  summary's) of the context, and adds what they give as a hidden notice right after
  (`Runtime._put_back`); a module's failure costs its part only. A message sent meanwhile
  comes before it; the notice still comes before the agent's next answer.

### Alternatives considered

- **The main model always**, cache warm or not. Claude Code's quality on every
  compaction, but a cold compaction on Opus reads up to 340K tokens at full price.
- **Thinking switched on for maintenance calls** instead of an analysis. The model's own
  reasoning, but each provider's thinking options differ, and the user turned it off for
  upkeep on purpose.
- **`/compact` as a tool the agent calls.** The agent compacting itself mid-turn is not
  what the user asks for; Claude Code's is the user's command.
- **The runtime finding the files** from the transcript's `Read` calls. The runtime would
  know a tool by its name; the Tools module keeps what was read already.
- **Keeping read results verbatim through compaction.** No new contract, but a file read
  long ago is kept as it was, not as it is, and stays in every request.

### Consequences

- Compactions in a busy conversation are the main model's, at cache prices plus its
  output (the analysis and summary, some thousands of tokens at a turn's output price);
  a cold one costs as before (`tests/test_idle_compaction.py`).
- A summary takes up to twice the output it did, for the analysis
  (`tests/test_memory_sqlite.py`).
- `/compact` works in the desktop and over the wire (`tests/test_compact_command.py`).
- Each compaction adds the files back, up to 5% of the context, to every request until
  the next; their text is current, not what was read (`tests/test_tools_shell_files.py`).
  The notice is an archive message: it is kept, searched with the rest, and moves the
  conversation up the list as any message does (after an idle compaction too). A file
  outside the work folder, read with permission, does not come back.
- A conversation continued from another and compacted in the maintain that writes its
  seed may summarize from a request without the seed (built before it): rare, and the
  archive keeps the messages.
- The contract gained `Completion.continues`, `ContextRequest.compact` and `focus`,
  `RuntimeAPI.compact` and `Tools.after_compaction`: every Memory, Tools module and
  program driving Kaden sees them.
