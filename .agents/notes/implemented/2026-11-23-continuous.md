# Agent Note: Continuous

Status: implemented — beside the user's chats, one Kaden lives continuously: it does its own things and talks with the user when either wants to

## Problem

The user wants Kaden to feel alive: someone who lives their own life, does their own
things and is there between conversations, not a worker switched on by events. A chat
only exists when something happens: a turn runs when the user writes or a reminder falls due,
and everything is framed as work. Chats also need the opposite of a life: many fresh
conversations whose context the user controls.

The one-continuous-agent design was tried and retired in
[autonomy into sessions](2026-11-07-autonomy-into-sessions.md), because the user could not
curate what the agent sees and two modes doubled the concepts. A life needs exactly one
continuous conversation; the chats need exactly the curation that note protects. Both
have to hold.

## Decision

### One app, two views

The **Ambient** switch in the title bar (the mode's name to the user; Continuous and "life" in the code and these notes), in the same place in both views, turns the
whole window between the user's chats and the life's view; it is the one way between
them. It changes what is shown, not what runs: the life goes on while the chats are up,
and what it says by itself stays in its view: a dot on the switch says there is something
new, and a notification shows it when the window is not in front. Notices in the chat on
screen mixed its words into an unrelated conversation. Someone who wants an agent to talk
with wants both: the one who is always there, and fresh sessions for work.

### Its own instance

The life is a headless Kaden in `<data dir>/life/` that the app starts with itself and
drives over JSON-RPC (`frontends/life.py`), as it does sub-sessions: its memory, its one
conversation, usage and settings are its own, so it never sees the user's chats or their
memory, and they never see its life. Its view is the window's own, on that runtime,
without the chat list: its name, what it is doing as the status line (the step it is
on, or Thinking, Waiting for you, Resting; never when it wakes next, which would make it a
timer: [a view that feels lived in](2026-11-29-a-view-that-feels-lived-in.md)),
Files, which opens its folder (`home/`) in the user's file manager; its name and who it is
are in its settings (the gear). While its process starts, the view says so.

### Its life

- **A life (`api.Duty`, of the one kind `DutyKind.LIFE`)** on its one conversation, set
  with `set_duty` on every start: who it is, its pace and its model as the app has them
  now. A life is woken again when it is resumed. It is the one way a
  conversation goes on by itself ([no duty mode](2026-11-28-no-duty-mode.md)).
- **Asleep until something wakes it.** After a turn it rests until the user writes,
  something it watches happens, its own background work finishes, or a time it chose
  comes: a step of its plan with a due time, or a watch of its own, at most a day ahead
  ([one way to wake at a time](2026-11-29-one-way-to-wake-at-a-time.md)). Kaden does not
  wake it because time passed. A step that fell due
  while Kaden was closed wakes it once at start ([wakes Kaden was closed
  for](2026-11-29-wakes-kaden-was-closed-for.md)). Its prompt states what
  wakes it as a fact; each message it gets says when it was sent.
- **The first piece of its work to finish wakes it,** not the whole batch: a watcher is
  any tool that waits in the background, and one that finishes while other work runs
  still wakes it. Its plan stays open between turns: it is not sent back to close it.
- **A question it puts to the user does not hold it.** Under the automatic level no
  permission prompt opens ([Auto refuses instead of asking](2026-11-29-auto-refuses-instead-of-asking.md)).
  A permission, question or plan prompt left unanswered for 3 minutes closes by itself, refused or unanswered, with a
  note that the user may be away; the user may be talking to it on Bilibili, where no
  card can be answered.
- **Who it is** is the user's: a name and, if they like, who they are; left empty, it is
  its own to decide. The user can change it at any time. Kaden gives it no role: its
  prompt states facts only (`life.OWN`: it runs continuously on the user's computer),
  never "a life of its own", "companion" or "not an assistant".
- **Its own prompt** (`life.PROMPT`): this computer's tools, a folder of its own the user
  can see (no file is named: a named journal would
  suggest the habit of keeping one), then Kaden's facts about its tools. Not the chats'
  (an assistant's), nor the user's instructions for them.
- **Its own time costs at most a daily amount** (US$1 until the user sets another in its
  settings, or none), on the user's cheaper model;
  talking with the user does not count toward it and is answered with their chosen model.
  A model of its own (`Life.model`, chosen under its gear and kept in life.json) runs all
  it does instead, replies, own time and upkeep: what Continuous costs is mostly its
  replies over a long conversation, which the daily amount does not cover.

Nothing else shapes what it does: abilities (its tools, its folder, the web, Bilibili)
and facts (the user can see its folder), never routines, quotas, schedules or moods.

## Alternatives considered

- **An app of its own.** Built and rolled back the same day: Kaden and the life's app
  were one engine with two frontends, the life's window borrowed the chat window with half
  of it hidden, and a user who wants an agent wants both in one place.
- **Its runtime in the app's process.** No wait while it starts, but two runtimes in one
  process share the exported permission ceiling and each other's failures.
- **Awake by default** (going on a minute after each turn unless it chose to rest). It
  was built after "asleep" first failed, but woken every minute it only said "(Still
  resting.)", a full turn each time: nudges with nothing to do bought nothing. The user
  had it removed.
- **Asleep, waking only at a time it sets itself, before it was woken by the world.**
  Tried with a day as the net: the model ended every turn without setting one, and
  slept a day. Since then the user's Bilibili messages, followed channels and finished
  work wake it, and a due step or a watch of its own makes choosing a time plain.
- **A `Rest` tool beside a plan step's due time.** Added while it was woken every minute
  and kept saying it rested; once nothing woke it but the world and its own times, it
  hardly used `Rest`, which alone did not survive a restart, and it was removed ([one way
  to wake at a time](2026-11-29-one-way-to-wake-at-a-time.md)).
- **A fixed beat** (woken every 15 minutes). A rhythm set for it, and the user does not
  want its behaviour decided in advance.
- **Routines, quotas, a share score and moods,** as Bilibili's "raising a fish" projects
  have. Declined by the user: the more constraints, the more it is faking a person.
- **Standing work with a persona** ("keep the user company", a
  [duty](../rejected/2026-11-11-duties.md)). Still a task on a schedule, with no memory of
  its own and no view.
- **A watcher flag on `ToolSpec`,** so only watchers wake it early and other background
  work keeps the batch rule. Fewer wake-ups with parallel jobs, but MCP servers cannot set
  the flag, and waking early only costs a turn that ends at once.
- **It sees the user's chats.** It could ask how the bug went without being told, but it
  would read everything the user does. Declined: it would feel watched.
  [Spectator](2026-11-23-spectator.md), the user's own switch, can show it the chats
  when they are on screen.
- **Switching views pauses it.** Cheaper, but then it lives only while watched.
- **"Continuous" as the mode's name, and "a life of its own" in what it is told.** The
  name read as bland; "life", "living" and "someone with a life" read as wannabe and
  uncanny to the user, and "companion" or "not their assistant" is a role Kaden would
  hardcode. "Ambient" says how it runs (in the background, there when looked at); who
  it is comes from the user or from it. Without "not an assistant" a model may drift
  toward an assistant's manner; the user's description of it is the place to say
  otherwise.

## Consequences

- One install and one window; the life runs in a second process, so its view waits for it
  to start the first time it is opened in a run.
- A life is paid for by the call: it spends only when something wakes it or it chose a
  time; between those it costs nothing, and does nothing.
- A long life outgrows any context: what it is depends on compaction and its memory.
- Its own time runs on the cheaper model because at Opus prices US$1 a day bought only a
  couple dozen turns. A model of its own that the provider no longer lists stops the life
  from starting, with the error shown, rather than falling back to the chats' model: it
  would quietly run on, and cost, another model than the one chosen.
- Once read, its view stays while the chats show, so switching back is one step with no
  waking line; the price is a hidden view that keeps growing with what it does.
- A switch between the views fades the old picture out over 160 ms. On Wayland the user
  still saw a first-frame shift that X11 and offscreen rendering do not show, cause not
  found; the fade softens it.
