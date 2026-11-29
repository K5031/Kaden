# Agent Note: Wakes Kaden was closed for

Status: implemented — a life whose plan step fell due while Kaden was closed wakes for it when Kaden starts, instead of sleeping on to the next one

## Problem

The user feels Continuous mostly waits instead of reaching out or doing things on its
own. Its data folder shows why on 2026-11-29. It had planned a morning wake for 09:30
("Morning: reread journal, wander, add a piece to strange-true-things.md, then send K5
the find on Bilibili"). Kaden was closed from 02:39 to 11:03. When Kaden started again,
the next wake was set for 19:00. The morning step was never done, and nothing was sent.

`duty.next_wake` counted only times still ahead, on the grounds that a step past its time
has woken the life already. That holds while Kaden runs. A step that fell due while
Kaden was closed never woke it at all: it was skipped without a word, and the life slept
on to its next time.

The life's own time is the times it chose. From 2026-11-28 on, those were two plan steps
a day, 09:30 and 19:00, each followed by one Bilibili message. If Kaden is not running at
one of them, half that day's own life is lost. The morning one is most at risk, because
the computer is often off or Kaden is still closed then.

## Decision

- When Kaden starts a life again, an open plan step that fell due after the agent last
  answered (its newest assistant message) and before now wakes it, after its shortest
  wait, with the usual notice ("A step in your plan is due."). `_repair`, which reads the
  history at start anyway, returns that time; the orchestrator keeps it as
  `_closed_since` until the next turn, and `duty.next_wake(closed_since=...)` counts such
  a step as due now.
- Not the conversation's last message: the answers `_repair` writes at start for calls a
  crash left in flight are messages too, and a start closed before the wake fired would
  then hide the step at the next start.
- A step due before the agent last answered has had its wake, or fell due during a turn
  that had the plan in view: it does not wake the life. A step left open after its wake therefore
  does not wake it again at every restart. The user restarts Kaden often (15 starts on
  2026-11-29 alone).
- Any turn ends `_closed_since`: one the user starts has the plan in view too.
- It wakes once, however many steps it missed. The plan in its prompt shows which steps
  are open and when they were due.
- Every time a life chooses to wake at is a plan step or a watch, so all of them
  survive a restart ([one way to wake at a time](2026-11-29-one-way-to-wake-at-a-time.md)).

## Alternatives considered

- **Say what was missed in the next notice** ("While Kaden was closed, a step fell due at
  09:30"). The life would still sleep until its next time, often the evening.
- **Wake at start whenever an open step is past due.** Simpler, but a step the life left
  open after waking for it would wake it at every start.
- **Keep Rest across restarts.** It needed a new field in the stored conversation, which
  means a new schema version, for a tool the life hardly used; `Rest` was removed instead
  ([one way to wake at a time](2026-11-29-one-way-to-wake-at-a-time.md)).

## Consequences

- A morning step the life planned while Kaden was closed is done when Kaden starts, late
  but not lost.
- A life closed for days wakes at start for a step that is days old. Its notice says only
  that a step is due; its plan shows when, and it knows the time.
- A step the user sets to a time already past, while Kaden runs, does not wake the life
  then (the user's edit starts no turn), but does at the next start.
- A wake whose turn failed before the agent answered wakes it again at the next start.
- Chats without a life are unchanged: a reminder missed while Kaden was closed waits for
  the user's next message.
- This fixes only the cause the logs prove. The other reason the life waits is its own
  choice: it wrote itself a memory note to message the user "about once or twice a day",
  and gives each wake about ten seconds, one step and one message. How proactive it
  should be is open in `.agents/todo.md` ("A more proactive Continuous"). Code does not
  override its judgment (see the declined ideas in [Continuous](2026-11-23-continuous.md)).
