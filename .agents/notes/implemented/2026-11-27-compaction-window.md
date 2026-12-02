# Agent Note: Compaction window

Status: implemented — what is sent is capped at 400K by default, below a 1M window (`compact_window`, as Claude Code's `autoCompactWindow`), and compacted at 90% of it; Continuous caps it at 150K

## Problem

A conversation compacted only when it filled 90% of the model's window grew, on a 1M
window, to about 900K tokens; one that never ends, as Continuous's, only grows. Each
request that finds the prompt cache expired sends all of it again at the cache-write
price. In Ahri's event log (4.3 days, Opus 5.5): 283 wakes; 52 came more than five minutes
after the one before, and so missed the cache; the conversation grew about 37K tokens a
day and stood at about 175K, so each such wake cost about $0.88 and would cost about $4.50
near 900K.

## Decision

- `compact_window`, a runtime setting in tokens (`[runtime]` in config.toml or the saved
  settings), at least 100000 as Claude Code's floor. What is sent, system prompt and tools
  included, is kept to at most that many tokens: `Runtime._context_request` caps the room
  left after the output reserve, and Memory, seeing the smaller `ContextRequest.max_tokens`,
  compacts within it as it does within the window. No new contract field (the `ContextRequest.max_tokens` comment names the cap): every share in
  `CompactionConfig` (trigger, summary size, long-term budget) follows the smaller budget,
  so the summary's cap shrinks with it.
- **400K unless set** (`AUTO_COMPACT_WINDOW`), Claude Code's `auto` window on a model with
  a native 1M window: a model with less uses its own; `compact_window` set wins, up to the
  model's window (1000000 for all of a 1M one).
- **Compacted at 90% of it** (`CompactionConfig.trigger_fraction`), a share, so it fits any
  window, small ones included.
- The output reserve stays that of the real window: capping the window instead would cut
  the reply limit with it.
- Continuous writes 150000 into its settings at each start (`life.COMPACT_WINDOW`). Right
  after a compaction about an hour and a quarter of Ahri's life stays word for word (the
  newest tenth: [summaries that resume the
  work](2026-12-02-summaries-that-resume-the-work.md); its context grows about 224K
  tokens a day), and the next compaction comes about 10 to 11 hours later; the rest is in the rolling
  summary, and the archive and `recall` keep every message. The user's chats get 400K, or the model's
  window when smaller.

## Alternatives considered

- **Idle compaction as Claude Code has it**: compact about an hour after the last request,
  just before its one-hour cache expires, so the summary request reads the warm cache.
  Claude Code's summary is written on the main model, for which the warm cache matters;
  Kaden's is written on the light model, so by estimate compacting just before expiry
  and compacting at the next cold wake cost the same within a cent or two. It needs a
  timer that runs a model request nobody asked for, and it fires in
  Claude Code only from 200K tokens. The saving comes from the conversation being smaller
  afterwards, which the window gives without the timer. Built on top of the window, with
  the summary request reusing the cache: [Claude Code-style idle
  compaction](2026-11-28-claude-code-style-idle-compaction.md).
- **Compact at the first request after the cache expired.** Costs nothing extra in cache
  writes, since that request writes all of it anyway, but saves a few cents per compaction
  over compacting whenever the limit is reached; the size limit is what saves.
- **The one-hour cache in place of a window.** Replayed on Ahri's log (5.3 days, Opus 5.5)
  it costs about a quarter less ($36 against $48): 36 wakes came 5 to 60 minutes apart and
  read their context instead of writing it, which outweighs every request writing its new
  part at 2× the input price instead of 1.25×. It is a Core option the user sets in
  config.toml ([settings](../../../docs/settings.md)), which Continuous copies, and it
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
- **100K for Continuous.** Saves an estimated $5 a day rather than $3, but keeps about a day of
  the life word for word, and the summary's share is then a larger part of a small context.

## Consequences

- Ahri's wakes after an expired cache cost less, and stop growing with the life's age.
- Ahri remembers all but the last hours of its life only through the summary, its memory notes
  and `recall`; summaries are rewritten more often, so their details fade sooner.
- A long chat on a 1M model costs at most about 400K tokens a step, and keeps less word
  for word than before.
- The life's value is fixed in code: a user who wants another one for Continuous cannot
  set it there.
