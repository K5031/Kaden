# Agent Note: Claude's thinking

Status: implemented — the Anthropic Core asks for a summary of the thinking, replays a thinking block only while what preceded it is unchanged, and the runtime times it

## Problem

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

## Decision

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
  see [maintenance marker](2026-11-02-maintenance-marker.md)), so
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

## Alternatives considered

- **The API's default, `display: "omitted"`.** The long silence above.
- **`display: "updates"`** (a beta). Shows only the notes between tool calls;
  `summarized` shows those and the reasoning, which the Thinking section already holds.
- **The API's `prefix_mismatch_behavior: "drop_block"`** (beta
  `thinking-binding-controls-2026-08-01`). It drops every block after the first mismatch
  on each request unless the failing blocks are removed from the history, which the Core
  cannot do, and it is accepted only with adaptive thinking.
- **Timing only between reasoning deltas.** Gave 0.001 s on Opus 5.5, which sends its
  thinking summary in one piece once the thinking is over.

## Consequences

- The user sees the model's reasoning as it comes; `display` changes what is shown, not
  what is billed.
- After the instructions change or a compaction, the model no longer gets its earlier
  thinking back, and the conversation goes on instead of failing on every request.
- Which models always think, and which refuse `disabled`, are name patterns in the Core;
  a new model family needs them updated.
- A model call without streamed reasoning stores no time, and its line reads "Thought".
