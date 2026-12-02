# Agent Note: Compaction as Claude Code's

Status: implemented — the summary is written by the main model from the conversation's warm cache, after an analysis; the user compacts on request with a focus (/compact); the files read are put back after it

Related: [summaries that resume the work](2026-12-02-summaries-that-resume-the-work.md),
[Claude Code-style idle compaction](2026-11-28-claude-code-style-idle-compaction.md),
[compaction window](2026-11-27-compaction-window.md).

## Problem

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

## Decision

### 1. The main model, from the warm cache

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
  past the window, say), or an answer that is no summary (a tool call, or cut off). So a failed continuation costs one try, not one per step. The
  idle pass, whose point is the cache, does not fall back.
- **Contract:** `Completion.continues` says whether `in_conversation` is offered: in the
  idle pass, and in a cycle while the cache is warm (both maintains of a cycle, before
  inference and after the answer). Memory's compaction uses it whenever offered.
  `Completion.compacted()`: Memory calls it once a compaction's summary is committed,
  so the runtime reports a compaction (and puts files back) only then, not for output
  that was no summary. `ContextRequest.idle` keeps its meaning.

### 2. An analysis first

- Both prompts ask for `<analysis>`, going through the conversation in order, before
  `<summary>`; `_parse_output` drops a leading one, even cut off by the output limit, so
  it never becomes the summary (a summary quoting the tag keeps it). A summary cut off
  before `</summary>` is no summary: the context is kept, not a half. The output budget doubles the summary's for it
  (`_output_tokens`). Prompt-only: it serves the maintenance model, whose thinking the
  user's `maintenance_options` turn off.

### 3. `/compact`

- **`RuntimeAPI.compact(focus="")`**, while IDLE, STOPPED or FAILED (BUSY or NOT_STARTED
  refused; a new chat with no messages: NOT_PENDING, "nothing to compact"; a spent
  budget: BUDGET), ending a due idle pass first so the two never compact the same tail
  twice. It runs as the idle pass's task (`Runtime._compact_now`), so Stop, a message
  sent meanwhile, another conversation and shutting down end it as they end that, and
  a second `/compact` while one runs is BUSY: Memory compacts now, below its threshold too, and nothing else
  (`ContextRequest.compact`), its summary keeping `ContextRequest.focus`, the user's words
  (`_focus` in both prompts). It continues the conversation when the cache is warm, as
  any compaction. No turn follows; CompactionStarted and CompactionFinished show it.
- **The desktop**: `/compact` or `/compact <focus>` (after a space or a new line) in a
  message box calls it instead of sending; refused, the text stays in the box (`viewmodel.COMPACT`, in `Controller.send`, so in the chats' and the life's
  views alike). Headless: the `compact` command, as every RuntimeAPI command is.

### 4. Files put back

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

## Alternatives considered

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

## Consequences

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
