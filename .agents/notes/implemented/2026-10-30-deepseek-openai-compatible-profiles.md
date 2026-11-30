# Agent Note: DeepSeek through OpenAI-compatible profiles

Status: implemented — the OpenAI-compatible Core reads provider differences from a `Profile`

## Problem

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

## Decision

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
| `maintenance_options` | `{"thinking": {"type": "disabled"}}` |

- **Reasoning replay.** Every assistant message carries the field on every request: the
  same model's reasoning, else `""`. Reasoning from another model is never replayed.
- **Maintenance requests.** A request with `InferenceRequest.maintenance` set runs with
  `maintenance_options`: thinking off, so a summary can't be all reasoning (see
  [maintenance marker](2026-11-02-maintenance-marker.md)). User `options` override the
  profile.
- **Model config.** User `models` entries merge over the profile's, field by field, so
  overriding a context window keeps the prices.

## Live checks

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

## Alternatives considered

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

## Consequences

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
