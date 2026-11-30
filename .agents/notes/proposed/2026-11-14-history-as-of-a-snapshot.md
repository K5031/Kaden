# Agent Note: History as of a snapshot

Status: proposed — a frontend can read the history as of the snapshot it took, so a message is never shown twice or lost

## Problem

To catch up, a frontend takes `snapshot()` (which names the last event, `seq`) and then
awaits `history()`. A message saved while it waits is in that history and also arrives as
a `MessageCommitted` after the snapshot's `seq`, so it would be shown twice; reading the
history first loses it instead. Nothing ties a history to an event number. The desktop
frontend keeps the ids of the messages it has drawn (`ConversationModel._seen`) and
ignores a `MessageCommitted` for one of them.

## Proposal

`history()` takes the snapshot's `seq` and returns the transcript as of that event (or a
message after the snapshot arrives only as `MessageCommitted`). The frontends' lists of
drawn ids go.

## Alternatives considered

- **Frontends remember drawn ids** (what they do today). No contract change, but each
  frontend has to know to do it.

## Acceptance criteria

- A message committed between `snapshot()` and `history()` is shown once, in every
  frontend, without a list of drawn ids.

## Risks

- The Memory module would need to answer "as of" an event, which it does not record today.
