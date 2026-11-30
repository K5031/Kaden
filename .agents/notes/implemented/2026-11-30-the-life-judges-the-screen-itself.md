# Agent Note: The life judges the screen itself

Status: implemented — Spectator gives every settled change to the life, which decides whether to say anything; no smaller model decides for it

Related: [Spectator](2026-11-23-spectator.md),
[the agent owns its working state](2026-11-29-the-agent-owns-its-working-state.md),
[standing watches](2026-11-25-standing-watches.md).

## Problem

[Spectator](2026-11-23-spectator.md) first passed each settled change of the user's
screen to a gate: the maintenance model decided whether the life would want to see it.
The gate chose what the life ever noticed, and the life could neither overrule it nor
know what it turned away. That is the judgment the life owns everywhere else (its notes,
watches, plan). In use the gate turned away the user starting a two-hour video because it
matched no note title; a friendlier prompt only moved the line. A person beside the user
sees the screen and decides for themselves whether to say something. The gate existed
only to save money.

## Decision

- **No gate.** Every settled change Spectator sees fires: the life is woken with the
  picture and may say nothing. No maintenance request is made for it.
- **The rhythm is the life's.** A firing never wakes the life during a turn; it comes in
  at its next one, so it gets at most one screen per turn. The user may add a wait after
  each screen: **Spectator waits after each screen (seconds)**, `spectator_gap`, a number
  of at least 0, 0 by default.
- **Only the newest screen stays a picture.** In each turn's request (`_faded`), the
  pictures of notes of Kaden's (a watch's) older than the newest such note go as a line,
  `FADED_PICTURE`: "[an earlier picture from a watch, no longer shown]". What the life
  said about them stays. A picture the user attached or a tool returned is untouched; the
  archive and the user's view keep every picture.
- **A picture the life's model cannot see does not wake it** (`ModelInfo.sees_images`):
  an outcome that would wake a life as its own time is confirmed and logged
  (`watch_unseen`), as the turn would only get a line of text. A chat's watch, or one
  kept as the user's, comes in as always.
- **What the user sees:** each picture the life was shown, in its timeline (`ShownItem`).

## Alternatives considered

- **Keep the gate with a friendlier prompt** (built and used 2026-11-30). Cheaper on a
  busy screen, but still another mind deciding what the life notices; its taste is the
  problem, not its wording.
- **A fixed gap** (3 minutes, then 1). Each number was a guess; the life's own turns
  already pace it, and the user's daily amount bounds the cost. The user can set one.
- **Random waits.** On average no cheaper than a fixed one, and the user could not tell a
  chosen silence from a pause.
- **Two newest screens as pictures.** Before and after, but the notice says the screen
  changed and the life's own words carry what came before; each picture is about 1,800
  tokens on every turn, and fading further back breaks more of the prompt cache.
- **Keep every picture until compaction.** No code, but each turn carries every screen of
  the session.

## Consequences

- The life sees what the user sees when it settles, and its silence is its own choice
  (`tests/test_watches.py`).
- Cost on a busy screen: about 2–3 cents a look on Sonnet 5.5 (the picture about 0.4¢,
  the rest the cached conversation and the reply), up to one look per turn; bounded by the
  daily amount and the user's wait. A cheaper model for the life's own time costs less.
- Replacing the previous picture with the line changes the prompt from that note on, so
  the cache misses for what follows it: little, as it is near the end.
- Compaction comes as often as before: Memory counts every stored picture (about 1,500
  tokens each) when it decides, faded in the request or not. Fading makes each turn
  cheaper, not the conversation shorter.
- The contract is smaller: `ToolOutput.screen_first`, `Screening` and
  `WatchInfo.screening` are gone.
