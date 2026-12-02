# Agent Note: Claude Code-style idle compaction

Status: implemented — a long conversation left idle is compacted just before its one-hour prompt cache expires, by a request that continues the conversation's own, as Claude Code does

## Problem

When a long conversation is picked up again after its prompt cache has expired, the first
request sends all of it again at full price. Claude Code avoids this with idle compaction
(`idleCompaction`, on by default, https://code.claude.com/docs/en/settings-reference.md):
with the one-hour cache, a conversation of at least 200K tokens (at least 100K by setting)
that has been idle about an hour is compacted while the cache is still warm. Its summary is
written by the main model in a request that repeats the conversation's system prompt,
tools and messages, so it reads them at the cached price
(https://code.claude.com/docs/en/prompt-caching.md).

Kaden's size limit ([compaction window](2026-11-27-compaction-window.md)) keeps each
request small, but its summaries are written by the maintenance model in a request of
their own, which shares no cache with the conversation, and a conversation over the limit
is still sent whole, cold, after a long pause. The user prefers matching Claude Code's
design where there is one.

## Decision

On top of the one-hour cache, which is a Core option (`cache_control` with
`ttl = "1h"`, [settings](../../../docs/settings.md)):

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

## Alternatives considered

- **Naming where the summary ends** (the first message kept, by its opening and time).
  Summarizes only what is cut, but in a long task with no later message of the user's
  there is nothing to name, and openings repeat ("continue", a tool call); the summary of
  the whole conversation costs a little of its budget on what also stays word for word.

- **The size limit alone** ([compaction window](2026-11-27-compaction-window.md)). Keeps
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

## Consequences

- Replayed on Ahri's log (5.3 days, keeping half the conversation, as compaction then
  did, and a 3,000-token summary; not measured since it keeps a tenth), the pass from 100K fires 4 times and saves about $5.40 beyond the one-hour
  cache on Opus 5.5 ($30 against $36), about $2.90 on Sonnet 5.5. Without the one-hour
  cache it never runs.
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
