# Agent Note: Claude's prompt cache

Status: implemented — every turn request asks Claude to cache the conversation, and what changes often is kept out of the system prompt so the cache holds

## Problem

Each turn sends the whole conversation again. Anthropic bills a prefix read from its
prompt cache at a fraction of the input price, but only when the request asks for caching,
and only up to the first thing that changed: a change in the system prompt, the tools or
an earlier message makes the next request write the conversation again, at a premium,
instead of reading it.

Several things that would naturally sit in the system prompt change often: the current
time, the agent's plan, the git branch of the work folder, Memory's index.

## Decision

- **Every turn request is cached.** It carries top-level
  `cache_control: {"type": "ephemeral"}` (`anthropic._cached`): the API marks the end of
  the request, so the next one reads the conversation so far from the cache. A
  `cache_control` configured in the Core's or the model's options is sent as it is;
  `ttl = "1h"` there makes `ModelInfo.cache_ttl_s` 3600, else it is 300.
- **The runtime's one-off requests are not** (`InferenceRequest.maintenance`: titles,
  summaries, the save pass, permission reviews): nothing would read what they wrote, so
  they would only pay the write premium. A configured `cache_control` is dropped from
  them; `maintenance_options` may set one.
- **Cost.** Written tokens count as input at the input price; the premium (25 %, or 100 %
  for an hour's cache) is added as `Usage.extra_cost_usd`.
- **What changes often stays out of the system prompt:**
  - *The time.* The system prompt has no clock. In the request only, the first text of
    every user message, Kaden's notices included, starts with its own sending time
    (`[Sent Wed 2026-11-11 10:15 +01:00] `), from its stored `created_at`, so a message
    reads the same in every request. Tool results are not stamped; `TodoWrite`'s answer
    gives the time.
  - *The plan* is in view through the agent's own `TodoWrite` call while that call is
    among the request's messages, and in the system prompt only otherwise
    ([no duty mode](2026-11-28-no-duty-mode.md)).
  - *The environment* (work folder, git branch, platform) is taken once per conversation
    and folder, so a branch switch mid-task does not rebuild the prompt.
  - *Memory.* The files Memory keeps each conversation's index as it started
    ([memory like Claude Code](2026-11-11-memory-like-claude-code.md)).
  - *Voice* is switched by hidden notices, not a section of the system prompt
    ([voice conversation](2026-11-12-voice-conversation.md)).

## Alternatives considered

- **The current time in the system prompt.** It would change every request and void the
  cache each time.
- **The plan in the system prompt.** Each plan update rewrote the conversation: on Opus
  5.5 a task with three updates cost $0.27, against $0.09 with the plan in the call.
- **Caching the one-off requests too.** Only the write premium, for a prefix nothing
  reads again.

## Consequences

- Measured on Opus 5.5: a second turn's 11.5k tokens of prompt cost $0.003 instead of
  $0.046. After a memory write with the files Memory, the next request read its whole
  prompt from the cache.
- Every turn pays the write premium on what is new, also when nothing reads it before the
  cache expires.
- What still rewrites the conversation: a life's change, a new rolling summary, and the
  built-in notes Memory, whose index in the system prompt changes with every save.
- A long conversation picked up after the cache expired is sent whole again;
  [idle compaction](2026-11-28-claude-code-style-idle-compaction.md) works within the
  hour's cache to make that cheaper.
