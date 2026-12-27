# Providers

The Cores that talk to AI providers: the Anthropic Core (`core/anthropic/`) for Claude,
and the OpenAI-compatible Core (`core/openai_compat/`), which reads what a server does
differently from stock chat completions from a profile (DeepSeek, a local model). What
each provider needs (reasoning replayed, thinking shown or turned off for upkeep, the
prompt cache, tools the provider runs itself) is handled inside its Core. Related:
[maintenance marker](instances.md#maintenance-marker),
[web search](tools.md#web-search).

## DeepSeek through OpenAI-compatible profiles

Status: implemented — the OpenAI-compatible Core reads provider differences from a `Profile`

### Problem

DeepSeek speaks the chat completions API, so `kaden.core.openai_compat` almost works
against it, but not reliably:

- Thinking mode requires the reasoning of earlier assistant turns to be sent back in a
  `reasoning_content` field; stock chat completions has no such field, so requests fail
  with 400.
- The key and base URL differ, and a DeepSeek instance must not pick up or send the user's
  OpenAI credentials (`OPENAI_API_KEY`, org and project headers).
- Thinking counts against `max_tokens`, and `/models` reports a 393216-token output limit,
  so a summary request can end with reasoning only and no text.
- DeepSeek has its own transient finish reasons, and prices that `/models` doesn't report.

Constraints: modules are self-contained, and generic Core code has no provider-name
branches.

### Decision

A `Profile` is plain data describing what a server does differently from stock chat
completions. Generic code reads its fields and never a provider name. The factory option
`profile` selects one; `"openai"` (the default) is stock behavior.

| Field | `deepseek` |
|---|---|
| `base_url` | `https://api.deepseek.com`; with it set, nothing is read from the OpenAI environment and the org/project headers are suppressed |
| `api_key_env`, `api_key_required` | `DEEPSEEK_API_KEY`, required at construction |
| `models` | `deepseek-flash`, `deepseek-v4-pro`: `max_output_tokens` 64000 and peak prices |
| `transient_finish_reasons` | `insufficient_system_resource`, `aborted` → `TransientCoreError` |
| `reasoning_input_field` | `reasoning_content` |
| `images` | `False`: its models take no images, so an attached one goes as a line of text |
| `maintenance_options` | `{"thinking": {"type": "disabled"}}` |

- **Reasoning replay.** Every assistant message carries the field on every request: the
  same model's reasoning, else `""`. Reasoning from another model is never replayed.
- **Maintenance requests.** A request with `InferenceRequest.maintenance` set runs with
  `maintenance_options`: thinking off, so a summary can't be all reasoning (see
  [maintenance marker](instances.md#maintenance-marker)). User `options` override the
  profile.
- **Model config.** User `models` entries merge over the profile's, field by field, so
  overriding a context window keeps the prices.
- **Other profiles.** `local`, for a model on the user's own machine, adds `free` and
  `server_props`: see [a local model](#a-local-model).

### Live checks

Against `deepseek-flash` (DeepSeek-V4.1-Flash-1017) and `deepseek-v4-pro` on 2026-10-30.
Several results differ from DeepSeek's docs:

- Omitting `reasoning_content` from an assistant tool-call turn answers 400 when the call
  id is unknown to the server. A known id is accepted and billed as if replayed (the
  server keeps recent reasoning itself), so a test with fresh ids is the one that catches
  it. The 400 also comes on a request without `tools` while thinking is on, though the
  docs say reasoning is ignored there; it did not come with thinking off, for a tool turn
  followed by later messages, or for text-only turns, though the docs say all turns.
- `""` as the field is accepted by both models; a turn holding only reasoning is dropped;
  consecutive user messages are accepted.
- Thinking counts against `max_tokens`: at 20 the answer is reasoning only, with finish
  reason `length`. Replayed reasoning counts as input tokens, and the runtime's estimate
  counts it too.
- Overflow is a 400 with code-less wording ("This model's maximum context length is
  ..."), which the shared message match turns into `ContextOverflowError`.
- `prompt_tokens_details.cached_tokens` equals `prompt_cache_hit_tokens`.
- Usage arrives only on the last chunk: a cancelled stream reports none, and the runtime
  charges its estimate, all of it at the uncached price.
- Not seen live: `insufficient_system_resource`, `aborted`, and `tool_choice` set to
  `required` or a function in thinking mode (a 400 per the docs; it is configuration, so it
  surfaces as a permanent error).

### Alternatives considered

- **A separate DeepSeek Core module.** Duplicates nearly all of the OpenAI-compatible Core
  for a handful of differences.
- **`if provider == "deepseek"` branches.** Ruled out by the constraints; differences would
  scatter through the code.
- **Sending the reasoning field only on tool-call turns** (what DeepSeek's docs suggest).
  Live, requests without tools also failed with thinking on.
- **Omitting the field when no reasoning is known.** Live, an omitted field is rejected
  whenever the server no longer has the call's reasoning; `""` was accepted everywhere tried.
- **Changing `_common.py` so configured prices survive.** Left alone on request; merging
  happens inside `kaden.core.openai_compat`.

### Consequences

- Every provider difference sits in one visible place, and the generic path stays testable
  with the stock profile.
- `max_output_tokens` is 64000 (DeepSeek's thinking default) instead of the reported
  393216, which would let the runtime reserve a quarter of the window for output.
- One price per model, the peak one: DeepSeek's off-peak price is half the peak price, on
  a UTC schedule that also follows Chinese public holidays, so costs read up to 2x high. A
  cost budget can stop a run early but never overspend, and only DeepSeek is affected, so
  `ModelInfo` keeps one price; a Core filling `Usage.cost_usd` itself would fix it.
- Setting `thinking` in the Core's `options` turns thinking back on for maintenance; a
  summary that comes back empty then compacts nothing, so the pass is wasted, not
  harmful.
- Prices are dated 2026-10-30 and nothing refreshes them.
- `insufficient_system_resource`, `aborted` and `tool_choice` with thinking were not seen
  live.

## A local model

Status: implemented — a `local` profile of the OpenAI-compatible Core, for a model served on the user's own machine

### Problem

The user wants Kaden, Ambient especially, to run on a model on their own machine so it
costs no API money, starting with Qwen4-35B-A3B (Alibaba, 2026-12-04: an open-weight,
multimodal mixture of experts, about 35B parameters with 3B active, 1M-token context,
reasoning on by default). Their machine has an RTX 5060 Laptop GPU with 8 GB and 30 GB
of RAM. They chose llama.cpp's `llama-server`, which Unsloth documents for this model.

`kaden.core.openai_compat` already talks to any chat completions server through
`base_url`. Used bare against `llama-server`, though, it falls short:

- The user has to write `config.toml` (factory, base URL), and nothing in Settings offers
  a local model.
- `/v1/models` reports no context window `llama-server` serves (only the training one,
  1M, under `meta`), so the runtime refuses the model until one is configured.
- A model has no prices, so a cost budget (and Ambient's daily amount) refuses it.
- Qwen4 expects its earlier reasoning back (`reasoning_content`, "preserve thinking"),
  and thinks through titles, summaries and permission reviews.
- A model served without its vision projector (`--mmproj`) fails a request with a
  picture, and the runtime assumes every OpenAI-compatible model sees them.

### Decision

A `local` profile, and `local_factory` registered as the `local` Core ("Local model"),
so it is a choice in Air's Provider page and the desktop app's settings as the others are.
Generic code keeps reading profile fields, never a provider name (see
[DeepSeek through OpenAI-compatible profiles](#deepseek-through-openai-compatible-profiles)).

| Field | `local` |
|---|---|
| `base_url` | `http://localhost:8080/v1`, `llama-server`'s default; the `base_url` option changes it in `config.toml` |
| `api_key_env` | `LLAMA_API_KEY` (what `llama-server --api-key` reads), optional; the factory has no `key_name`, so Settings asks for no key |
| `free` (new) | every model costs 0 unless `models` gives it prices |
| `server_props` (new) | `/props` at the server's root: its `default_generation_settings.n_ctx` is the context window, its `modalities.vision` whether the model sees pictures |
| `reasoning_input_field` | `reasoning_content` |
| `maintenance_options` | `{"chat_template_kwargs": {"enable_thinking": false}}` |

- **Prices.** Applied after the configuration, so a `models` entry with prices keeps them
  and every other price is 0: cost budgets and Ambient's daily amount accept the model.
- **Context window.** Configured, then `/props`, then what `/v1/models` reports. `n_ctx`
  is the slot's context, what one request may use. A server without `/props` (Ollama, LM
  Studio) leaves it to the `models` option, as today.
- **Pictures.** `modalities.vision` false sends pictures as lines of text, read when the
  models are listed (the runtime lists them at start), so Spectator and attachments
  degrade instead of failing.
- **Overflow.** `llama-server` answers a request past the context with an
  `exceed_context_size_error` whose code is the number 400; the shared wording match
  (`_common.py`) knows its "available context size", so it is a `ContextOverflowError`.
- **Settings.** The factory has no `key_name`, so both settings windows turn the API key
  field off while it is chosen (`asks_for_key`), and the desktop app's first-start window,
  which is about keys, does not offer it.
- **Maintenance.** `enable_thinking` is Qwen's template switch, which `llama-server` passes
  to the chat template; templates that don't use it ignore it.

### Alternatives considered

- **A separate local Core module.** Duplicates the OpenAI-compatible Core for a handful of
  differences, the reason DeepSeek became a profile.
- **A server address field in Settings.** Needs Core settings in the contract (today only
  Tools modules declare settings). The default address fits the server the user chose;
  `config.toml` covers the rest.
- **Probing the usual ports (8080, 11434, 1234).** Guesses which server answers, and a
  second server on the machine would be picked silently.
- **Ollama as the default.** It unloads an idle model, which suits gaming, but Qwen4's
  GGUFs with vision are uncertain there, and it reports no served context window.
- **The training context from `/v1/models` `meta.n_ctx_train`.** 1M for Qwen4, far more
  than what is served on this machine; the runtime would size conversations past what
  the server takes.

### Consequences

- The user picks the local model in Settings without writing `config.toml`, as long as
  `llama-server` runs on its default port.
- `reasoning_content` on input, `chat_template_kwargs` and the `/props` fields follow
  llama.cpp's server as documented; none was checked live against Qwen4, since no server
  was installed on the user's machine when this was built.
- A server address other than the default, and the context window of servers without
  `/props`, still need `config.toml`.
- `llama-server` holds the model (about 17-25 GB for the 3 and 4 bit quants) while it
  runs, which weighs on gaming; Kaden does not start or stop it.
- Replaying reasoning, as Qwen recommends, fills a small served context sooner.
- A cost budget never stops a local model, which is right for money but leaves the
  token and duration limits as the only brakes.

## Claude's thinking

Status: implemented — the Anthropic Core asks for a summary of the thinking, replays a thinking block only while what preceded it is unchanged, and the runtime times it

### Problem

The Claude models Kaden uses think before they answer, and their thinking raises three
problems:

- **Silence.** By the API's default (`display: "omitted"`) the thinking blocks stream
  empty, and on Opus 5.5 the notes between tool calls come back as thinking too: the user
  sees nothing for the whole thought, then the whole answer at once.
- **Replay.** A thinking block is bound to what preceded it. Replayed after the system
  prompt, the tool set or an earlier message changed (the user edited the instructions, a
  compaction), the API answers 400 ("bound to a different conversation"), and every later
  request of the conversation fails the same way.
- **Upkeep.** Titles, summaries, the save pass and permission reviews are the runtime's
  own requests; thinking there costs time and tokens for nothing, but some models refuse
  to turn it off with `{"type": "disabled"}`.

The user also wanted to see how long the model thought, as Claude's app shows it.

### Decision

- **Thinking is shown.** For models that always think (`claude-opus-5*`,
  `claude-sonnet-5*`, `claude-haiku-5*`, Fable, Mythos; `anthropic._ALWAYS_THINKS`), a
  request without `thinking` in the merged options gets
  `{"type": "adaptive", "display": "summarized"}` (`_thinking_shown`). A `thinking`
  configured in the Core's or the model's options is sent as it is.
- **Replayed only while bound.** The Core stores a fingerprint of what preceded each
  thinking block (`Prefix`: SHA-256 of the system prompt, the sorted tool definitions and
  every earlier turn without its thinking) in the block's `state["prefix"]`, and replays
  the block only while the fingerprint matches; a block without one, or another model's,
  is not replayed. The fingerprint does not see a change inside the answer itself: where
  an answer thought again after a tool Anthropic ran and that tool goes back as text (an
  earlier turn's search, another model), the reasoning after it in that answer is left
  out too (`to_messages`). Nothing retries behind this: a request the API still rejects
  fails with the API's message.
- **Off for upkeep, as each model takes it.** The Core option `maintenance_options` is
  merged over the others in the runtime's own requests (`InferenceRequest.maintenance`,
  see [maintenance marker](instances.md#maintenance-marker)), so
  `thinking = { type = "disabled" }` there leaves the same model thinking in a turn. The
  Core says it as each model takes it, in any request (`_thinking_as_taken`): Sonnet 5.5
  answers 400 to `disabled` and takes `{"type": "between_tools"}` instead (at effort
  `high` or below: a configured `xhigh` or `max` is held to `high`), which no other model
  takes; Opus 5.5, Fable and Mythos refuse both, as their thinking is always on, so
  they get the least of it: `{"type": "adaptive"}` at effort `low`, unless the
  configuration sets an effort.
- **How long it thought** is measured by the runtime, not the Core (`_Stream.thought`):
  from the model call's start, or its last output that was not reasoning, to the first
  output after reasoning that is not reasoning, summed over the call. It is kept in
  `Reasoning.seconds` on the message's first reasoning block, so a reopened conversation
  shows the same "Thought for 4s".

### Alternatives considered

- **The API's default, `display: "omitted"`.** The long silence above.
- **`display: "updates"`** (a beta). Shows only the notes between tool calls;
  `summarized` shows those and the reasoning, which the Thinking section already holds.
- **The API's `prefix_mismatch_behavior: "drop_block"`** (beta
  `thinking-binding-controls-2026-08-01`). It drops every block after the first mismatch
  on each request unless the failing blocks are removed from the history, which the Core
  cannot do, and it is accepted only with adaptive thinking.
- **Timing only between reasoning deltas.** Gave 0.001 s on Opus 5.5, which sends its
  thinking summary in one piece once the thinking is over.

### Consequences

- The user sees the model's reasoning as it comes; `display` changes what is shown, not
  what is billed.
- After the instructions change or a compaction, the model no longer gets its earlier
  thinking back, and the conversation goes on instead of failing on every request.
- Which models always think, and which refuse `disabled`, are name patterns in the Core;
  a new model family needs them updated.
- A model call without streamed reasoning stores no time, and its line reads "Thought".

## Claude's prompt cache

Status: implemented — every turn request asks Claude to cache the conversation, and what changes often is kept out of the system prompt so the cache holds

### Problem

Each turn sends the whole conversation again. Anthropic bills a prefix read from its
prompt cache at a fraction of the input price, but only when the request asks for caching,
and only up to the first thing that changed: a change in the system prompt, the tools or
an earlier message makes the next request write the conversation again, at a premium,
instead of reading it.

Several things that would naturally sit in the system prompt change often: the current
time, the agent's plan, the git branch of the work folder, Memory's index.

### Decision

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
    ([no duty mode](continuous.md#no-duty-mode)).
  - *The environment* (work folder, git branch, platform) is taken once per conversation
    and folder, so a branch switch mid-task does not rebuild the prompt.
  - *Memory.* The files Memory keeps each conversation's index as it started
    ([memory like Claude Code](memory.md#memory-like-claude-code)).
  - *Voice* is switched by hidden notices, not a section of the system prompt
    ([voice conversation](voice.md#voice-conversation)).

### Alternatives considered

- **The current time in the system prompt.** It would change every request and void the
  cache each time.
- **The plan in the system prompt.** Each plan update rewrote the conversation: on Opus
  5.5 a task with three updates cost $0.27, against $0.09 with the plan in the call.
- **Caching the one-off requests too.** Only the write premium, for a prefix nothing
  reads again.

### Consequences

- Measured on Opus 5.5: a second turn's 11.5k tokens of prompt cost $0.003 instead of
  $0.046. After a memory write with the files Memory, the next request read its whole
  prompt from the cache.
- Every turn pays the write premium on what is new, also when nothing reads it before the
  cache expires.
- What still rewrites the conversation: a life's change, a new rolling summary, and the
  built-in notes Memory, whose index in the system prompt changes with every save.
- A long conversation picked up after the cache expired is sent whole again;
  [idle compaction](compaction.md#claude-code-style-idle-compaction) works
  within the hour's cache to make that cheaper.

## The provider's own web search

Status: implemented — a Core may offer tools its provider runs; with Claude, Anthropic's web search replaces Kaden's free search

### Problem

Kaden's own `WebSearch` goes through `ddgs`, which reads search engines' public pages
without an API. The engines turn some of those requests away, and `ddgs` then reports "No
results found": common queries failed about one time in three (2026-11-10). Retrying lowers
the misses but cannot remove them, and engines may block more over time. Anthropic runs web
search on its side for API customers: reliable, with citations, billed to the same key at
about $10 per 1 000 searches.

### Decision

#### A Core may offer tools its provider runs

- `Core.list_tools()`, optional (default none): tools the provider runs during the
  request itself. The runtime offers them after its built-ins and Memory's and before the
  Tools modules', so Kaden's own `WebSearch` (a Tools module's) is dropped while the
  provider's is offered, and comes back when it is not. The runtime never runs, gates or
  counts them: they touch nothing on the user's computer. The Core turns each into the
  provider's own tool by name.
- Each use comes back in the Completed message as a `ServerToolUse` block: the provider's
  id, the tool name and input, a one-line `summary` the Core writes ("Searched the web for
  …"), a readable `content` (the pages found), `is_error`, and opaque `state` the Core
  replays to its own provider. Storage, search and other providers use the summary and
  content; other Cores send them as text, so a model switch keeps what was found.
- `Usage.extra_cost_usd` carries what a provider charges beyond tokens; the budget adds
  it to the cost.
- Frontends show a `ServerToolUse` as a finished step (`frontends.common.provider_step`).

#### The Anthropic Core

- Offers `WebSearch`, sent as Anthropic's `web_search`: `web_search_20260209` (dynamic
  filtering) where the model has it, else `web_search_20250305`, at most 5 searches per
  request, $0.01 each.
- Keeps every server-side block of a turn as the API sent it. With dynamic filtering the
  model runs code that calls the search, and the blocks refer to each other by id, so they
  are kept together, in their order, on the turn's first shown use, which is placed
  where they begin, and sent back unchanged. The thinking and text the model wrote
  between them, and up to its last thought after them, are kept among them, where they
  came: a thought is bound to everything before it, and the API refuses one replayed
  after content it did not see when it was written. They are shown as thinking and text
  all the same, but sent only from there while the server blocks go back as they came. A
  thought among them is left out once what it is bound to changed (the system prompt,
  tools or history), or once Memory shortened the answer (which drops its thinking and
  cuts its text). When the API will not take them back, every search of the turn goes as
  text. The filtering code is not shown as a step.
- Sends them back only within the turn that made them (after the user's latest message):
  the results hold the pages' text, which every later request would pay for again. Earlier
  turns' searches go as text; the model searches again when it needs more.
- Continues a turn the API paused (`pause_turn`) within the same request, up to 5 times;
  a turn still paused after that ends cut short, with any search still running as a failed
  step.
- Lists the sources cited in the answer as a final "Sources:" line of links.
- Falls back on a 400: web search switched off for the account turns it off for the
  instance; server blocks the API will not take back (a 400 that names one) are sent
  again as text.

Kaden's own search stays for other providers: [web search](tools.md#web-search).

### Alternatives considered

- **Retries only** (shipped first). Fewer misses, same cause.
- **A search API with its own key** (Brave, Tavily, Exa). Reliable, but another account,
  and paid beyond a small free tier; the user declined it.
- **The provider's search as a Tools module.** A Tools module cannot see inside the
  provider's request; the search runs there, mid-answer.
- **Sending searches back in every later request.** Best recall of what was read, but in a
  test with Opus 5.5 the second turn cost about three times the first.
- **One block per use and result,** replayed pair by pair. Simpler, but dynamic filtering's
  blocks refer to each other across pairs, and the API refused the reordered set.

### Consequences

- Search with Claude is reliable and cites its sources; nothing changes with DeepSeek or
  OpenAI.
- Cost: about 1 cent per search plus its results as input tokens; on Opus a searched answer
  costs roughly 10 to 15 cents (2026-11-10). The spending limit covers both.
- Later turns know which pages were found but not their text; the model searches or reads
  a page again when it needs more.
- The message format has one more block type, which every Core, Memory and frontend
  handles.
- The token estimate counts the thinking and text kept among replayed server blocks
  twice (as their own blocks and inside the server blocks' state), though they are sent
  once: it errs high by their length, which only moves compaction a little earlier. The
  runtime does not read a Core's state to avoid it.
