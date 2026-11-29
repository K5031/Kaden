# Agent Note: One way to wake at a time

Status: implemented — Ambient's Rest tool is gone: a time to wake is a plan step with a due time, a repeating one is a watch, and ending a turn rests

## Problem

Ambient had three ways to be woken at a time: `Rest` (until a time or for some minutes),
a step of its plan with a due time (`TodoWrite`), and, since [watches it writes
itself](2026-11-29-watches-it-writes-itself.md), a watch whose command prints at that
time. Ending its turn already rested it until something woke it. Ahri called `Rest` four
times in her life, the last on 2026-11-27; she woke by due steps, then replaced her plan
with a clock watch, "so I wake even if Rest fails". `Rest` was the one of the three that
did not survive a restart ([wakes Kaden was closed
for](2026-11-29-wakes-kaden-was-closed-for.md)): a rest's end was kept in memory only.
Three overlapping tools made each choice harder and the prompt longer, and the least
reliable one was the one the prompt named first.

## Decision

- **`Rest` is removed** from `api.DUTY_TOOLS`, the runtime (`_rest_until`, its call,
  `_turn_ended`) and `duty` (`rest_until`, the `CHECK_IN` cause and its "N minutes
  passed; it is 22:15" notice: every message already says when it was sent). A life
  is offered `TodoWrite` like any conversation, and Monitor with its other tools.
- **Ways to wake at a time:** a plan step with a due time (kept with the conversation,
  so it survives a restart and wakes it once at start if it fell due meanwhile), or a
  watch for anything repeating or that a script can notice. Ending the turn rests it until
  something wakes it.
- **The prompt** (`duty.prompt`) names a due step as the time it chooses, at most its
  longest wait ahead, beside what it watches happening.

## Alternatives considered

- **Keep `Rest`, and keep it across restarts.** It would need a field in the stored
  conversation for a tool the agent barely used, and the overlap would stay.
- **Keep `Rest` and drop wakes by due steps for a life.** Due steps are how a chat is
  reminded too, and survive restarts already; `Rest` would need the same.
- **Keep `Rest` because a due step "is not how it thinks of resting"**, the reason
  `Rest` was added ([Ambient](2026-11-23-continuous.md)). That was while Kaden woke it
  every minute, so it rested by tool to stop the nudges; with no such nudge left it rested
  by ending its turn and woke by due steps, then a watch.
- **A timer of Kaden's asking it what it wants to do now** (the user's idea, 2026-11-29).
  "Awake by default" was tried and removed ([Ambient](2026-11-23-continuous.md)): woken
  with nothing new it said "(Still resting.)", a full turn each time. It would also make
  its days Kaden's schedule; a watch of its own does the same when it wants it.

## Consequences

- One tool fewer and a shorter prompt; every time it chooses to wake at survives a
  restart.
- "Nap for two hours" is a plan step due in 120 minutes, heavier to write than `Rest`.
- Its old `Rest` calls stay in its conversation; the tool is not offered any more.
