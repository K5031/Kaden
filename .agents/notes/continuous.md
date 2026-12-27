# Continuous

Continuous (Ambient, the mode's name to the user; Continuous and "life" in the code and
these notes) is one Kaden that lives continuously beside the user's chats: a headless
instance in `<data dir>/life/` with one conversation, woken by the world and by times it
chooses, never by a schedule of Kaden's. Its expressions, voice and its view of the
screen are in [the life](the-life.md).

## One Kaden that lives continuously

Status: implemented — beside the user's chats, one Kaden lives continuously: it does its own things and talks with the user when either wants to

### Problem

The user wants Kaden to feel alive: someone who lives their own life, does their own
things and is there between conversations, not a worker switched on by events. A chat
only exists when something happens: a turn runs when the user writes or a reminder falls
due, and everything is framed as work. Chats also need the opposite of a life: many fresh
conversations whose context the user controls.

The one-continuous-agent design was tried and retired in
[autonomy into sessions](conversations.md#autonomy-in-every-conversation), because the
user could not curate what the agent sees and two modes doubled the concepts. A life
needs exactly one continuous conversation; the chats need exactly the curation that note
protects. Both have to hold.

### Decision

#### One app, two views

In the desktop app, the **Ambient** switch in the title bar, in the same place in both
views, turns the whole window between the user's chats and the life's view; it is the one way between them. It
changes what is shown, not what runs: the life goes on while the chats are up, and what
it says by itself stays in its view: a dot on the switch says there is something new, and
a notification shows it when the window is not in front. Notices in the chat on screen
mixed its words into an unrelated conversation. Someone who wants an agent to talk with
wants both: the one who is always there, and fresh sessions for work. Air shows only the
life ([one box for Ambient](air.md#one-box-for-ambient)).

#### Its own instance

The life is a headless Kaden in `<data dir>/life/` that the app starts with itself and
drives over JSON-RPC (`frontends/life.py`), as it does sub-sessions: its memory, its one
conversation, usage and settings are its own, so it never sees the user's chats or their
memory, and they never see its life. Its view is the window's own, on that runtime,
without the chat list: its name, what it is doing as the status line (the step it is on,
or Thinking, Waiting for you, Resting; never when it wakes next, which would make it a
timer: [a view that feels lived in](desktop-app.md#a-view-that-feels-lived-in)),
and Files, which opens its folder (`home/`) in the user's file manager; its name and who
it is are in its pages of Settings (the gear in its view; in Air, the Ambient page). While its process starts, the view says so.

#### Its life

- **A life (`api.Duty`, of the one kind `DutyKind.LIFE`)** on its one conversation, set
  with `set_duty` on every start: who it is, its pace and its model as the app has them
  now. A life is woken again when it is resumed. It is the one way a conversation goes on
  by itself ([no duty mode](#no-duty-mode)).
- **Asleep until something wakes it.** After a turn it rests until the user writes,
  something it watches happens, its own background work finishes, or a time it chose
  comes: a step of its plan with a due time, or a watch of its own, at most a day ahead
  ([one way to wake at a time](#one-way-to-wake-at-a-time)). Kaden does not wake it
  because time passed. A step that fell due while Kaden was closed wakes it once at start
  ([wakes Kaden was closed for](#wakes-kaden-was-closed-for)). Its prompt states what
  wakes it as a fact; each message it gets says when it was sent.
- **The first piece of its work to finish wakes it,** not the whole batch: a watcher is
  any tool that waits in the background, and one that finishes while other work runs
  still wakes it. Its plan stays open between turns: it is not sent back to close it.
- **A question it puts to the user does not hold it.** Under the automatic level no
  permission prompt opens
  ([Auto refuses instead of asking](permissions.md#auto-refuses-instead-of-asking)).
  A permission, question or plan prompt left unanswered for 3 minutes closes by itself,
  refused or unanswered, with a note that the user may be away; the user may be talking
  to it on Bilibili, where no card can be answered.
- **Who it is** is the user's: a name and, if they like, who they are; left empty, it is
  its own to decide. The user can change it at any time. Kaden gives it no role: its
  prompt states facts only (`life.OWN`: it runs continuously on the user's computer),
  never "a life of its own", "companion" or "not an assistant".
- **Its own prompt** (`life.PROMPT`): this computer's tools, a folder of its own the user
  can see (no file is named: a named journal would suggest the habit of keeping one),
  then Kaden's facts about its tools. Not the chats' (an assistant's), nor the user's
  instructions for them.
- **Its own time costs at most a daily amount** (US$1 until the user sets another in its
  settings, or none), on the user's cheaper model; talking with the user does not count
  toward it and is answered with their chosen model. A model of its own (`Life.model`,
  chosen on its General page of Settings, or Air's Ambient page, and kept in life.json) runs all it does instead, replies, own
  time and upkeep: what Continuous costs is mostly its replies over a long conversation,
  which the daily amount does not cover.

Nothing else shapes what it does: abilities (its tools, its folder, the web, Bilibili)
and facts (the user can see its folder), never routines, quotas, schedules or moods.

### Alternatives considered

- **An app of its own.** Built and rolled back the same day: Kaden and the life's app
  were one engine with two frontends, the life's window borrowed the chat window with
  half of it hidden, and a user who wants an agent wants both in one place.
- **Its runtime in the app's process.** No wait while it starts, but two runtimes in one
  process share the exported permission ceiling and each other's failures.
- **Awake by default** (going on a minute after each turn unless it chose to rest). It
  was built after "asleep" first failed, but woken every minute it only said "(Still
  resting.)", a full turn each time: nudges with nothing to do bought nothing. The user
  had it removed.
- **Asleep, waking only at a time it sets itself, before it was woken by the world.**
  Tried with a day as the net: the model ended every turn without setting one, and slept
  a day. Since then the user's Bilibili messages, followed channels and finished work
  wake it, and a due step or a watch of its own makes choosing a time plain.
- **A `Rest` tool beside a plan step's due time.** Added while it was woken every minute
  and kept saying it rested; once nothing woke it but the world and its own times, it
  hardly used `Rest`, which alone did not survive a restart, and it was removed
  ([one way to wake at a time](#one-way-to-wake-at-a-time)).
- **A fixed beat** (woken every 15 minutes). A rhythm set for it, and the user does not
  want its behaviour decided in advance.
- **Routines, quotas, a share score and moods,** as Bilibili's "raising a fish" projects
  have. Declined by the user: the more constraints, the more it is faking a person.
- **Standing work with a persona** ("keep the user company", a [duty](#duties)). Still a
  task on a schedule, with no memory of its own and no view.
- **A watcher flag on `ToolSpec`,** so only watchers wake it early and other background
  work keeps the batch rule. Fewer wake-ups with parallel jobs, but MCP servers cannot set
  the flag, and waking early only costs a turn that ends at once.
- **It sees the user's chats.** It could ask how the bug went without being told, but it
  would read everything the user does. Declined: it would feel watched.
  [Spectator](spectator.md#watching-the-users-screen), the user's own switch, can show it the
  chats when they are on screen.
- **Switching views pauses it.** Cheaper, but then it lives only while watched.
- **"Continuous" as the mode's name, and "a life of its own" in what it is told.** The
  name read as bland; "life", "living" and "someone with a life" read as wannabe and
  uncanny to the user, and "companion" or "not their assistant" is a role Kaden would
  hardcode. "Ambient" says how it runs (in the background, there when looked at); who it
  is comes from the user or from it. Without "not an assistant" a model may drift toward
  an assistant's manner; the user's description of it is the place to say otherwise.

### Consequences

- One install and one window; the life runs in a second process, so its view waits for
  it to start the first time it is opened in a run.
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

## One way to wake at a time

Status: implemented — Ambient's Rest tool is gone: a time to wake is a plan step with a due time, a repeating one is a watch, and ending a turn rests

### Problem

Ambient had three ways to be woken at a time: `Rest` (until a time or for some minutes),
a step of its plan with a due time (`TodoWrite`), and, since
[watches it writes itself](watches.md#watches-it-writes-itself), a watch
whose command prints at that time. Ending its turn already rested it until something
woke it. Ahri called `Rest` four times in her life, the last on 2026-11-27; she woke by
due steps, then replaced her plan with a clock watch, "so I wake even if Rest fails".
`Rest` was the one of the three that did not survive a restart
([wakes Kaden was closed for](#wakes-kaden-was-closed-for)): a rest's end was kept in
memory only. Three overlapping tools made each choice harder and the prompt longer, and
the least reliable one was the one the prompt named first.

### Decision

- **`Rest` is removed** from `api.DUTY_TOOLS`, the runtime (`_rest_until`, its call,
  `_turn_ended`) and `duty` (`rest_until`, the `CHECK_IN` cause and its "N minutes
  passed; it is 22:15" notice: every message already says when it was sent). A life is
  offered `TodoWrite` like any conversation, and Monitor with its other tools.
- **Ways to wake at a time:** a plan step with a due time (kept with the conversation, so
  it survives a restart and wakes it once at start if it fell due meanwhile), or a watch
  for anything repeating or that a script can notice. Ending the turn rests it until
  something wakes it.
- **The prompt** (`duty.prompt`) names a due step as the time it chooses, at most its
  longest wait ahead, beside what it watches happening.

### Alternatives considered

- **Keep `Rest`, and keep it across restarts.** It would need a field in the stored
  conversation for a tool the agent barely used, and the overlap would stay.
- **Keep `Rest` and drop wakes by due steps for a life.** Due steps are how a chat is
  reminded too, and survive restarts already; `Rest` would need the same.
- **Keep `Rest` because a due step "is not how it thinks of resting"**, the reason `Rest`
  was added ([one Kaden that lives continuously](#one-kaden-that-lives-continuously)).
  That was while Kaden woke it every minute, so it rested by tool to stop the nudges;
  with no such nudge left it rested by ending its turn and woke by due steps, then a
  watch.
- **A timer of Kaden's asking it what it wants to do now** (the user's idea, 2026-11-29).
  "Awake by default" was tried and removed
  ([one Kaden that lives continuously](#one-kaden-that-lives-continuously)): woken with
  nothing new it said "(Still resting.)", a full turn each time. It would also make its
  days Kaden's schedule; a watch of its own does the same when it wants it.

### Consequences

- One tool fewer and a shorter prompt; every time it chooses to wake at survives a
  restart.
- "Nap for two hours" is a plan step due in 120 minutes, heavier to write than `Rest`.
- Its old `Rest` calls stay in its conversation; the tool is not offered any more.

## Wakes Kaden was closed for

Status: implemented — a life whose plan step fell due while Kaden was closed wakes for it when Kaden starts, instead of sleeping on to the next one

### Problem

The user feels Continuous mostly waits instead of reaching out or doing things on its
own. Its data folder shows why on 2026-11-29. It had planned a morning wake for 09:30
("Morning: reread journal, wander, add a piece to strange-true-things.md, then send K5
the find on Bilibili"). Kaden was closed from 02:39 to 11:03. When Kaden started again,
the next wake was set for 19:00. The morning step was never done, and nothing was sent.

`duty.next_wake` counted only times still ahead, on the grounds that a step past its time
has woken the life already. That holds while Kaden runs. A step that fell due while Kaden
was closed never woke it at all: it was skipped without a word, and the life slept on to
its next time.

The life's own time is the times it chose. From 2026-11-28 on, those were two plan steps
a day, 09:30 and 19:00, each followed by one Bilibili message. If Kaden is not running at
one of them, half that day's own life is lost. The morning one is most at risk, because
the computer is often off or Kaden is still closed then.

### Decision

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
  that had the plan in view: it does not wake the life. A step left open after its wake
  therefore does not wake it again at every restart. The user restarts Kaden often (15
  starts on 2026-11-29 alone).
- Any turn ends `_closed_since`: one the user starts has the plan in view too.
- It wakes once, however many steps it missed. The plan in its prompt shows which steps
  are open and when they were due.
- Every time a life chooses to wake at is a plan step or a watch, so all of them survive
  a restart ([one way to wake at a time](#one-way-to-wake-at-a-time)).

### Alternatives considered

- **Say what was missed in the next notice** ("While Kaden was closed, a step fell due at
  09:30"). The life would still sleep until its next time, often the evening.
- **Wake at start whenever an open step is past due.** Simpler, but a step the life left
  open after waking for it would wake it at every start.
- **Keep Rest across restarts.** It needed a new field in the stored conversation, which
  means a new schema version, for a tool the life hardly used; `Rest` was removed instead
  ([one way to wake at a time](#one-way-to-wake-at-a-time)).

### Consequences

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
  override its judgment (see the declined ideas in
  [one Kaden that lives continuously](#one-kaden-that-lives-continuously)).

## No duty mode

Status: implemented — duties and goals are gone; Continuous's life is the one way a conversation goes on by itself, and sub-sessions work as Claude Code's subagents do

### Problem

A conversation could be given a duty ("keep doing it until I turn it off") or a goal
("until it is done", with `finish_goal` and `ask_for_help`), and would then check in by
itself on a schedule ([duties](#duties)). Continuous covers standing work of the agent's
own, and sub-sessions were the one thing that used goals. The user found duty mode
redundant and wanted it gone from Kaden, sub-sessions and the headless `--duty`/`--goal`
flags included.

### Decision

- `DutyKind` has only `LIFE`, its default. `Duty` (instruction, kind, intervals, model) is
  a life, which only a person sets (`RuntimeAPI.set_duty`); Continuous does, for its own
  conversation ([one Kaden that lives continuously](#one-kaden-that-lives-continuously)).
  The stored form (`"kind": "life"`) and the wire form between Continuous and its process
  are those the life always had, so no Memory store is refused. Sub-session records
  (`session.json`) with the fields of a goal (`question`, `has_goal`) are not read: they
  are skipped as unreadable. A stored duty of another kind does not read, like any
  unknown enum value; over the channel, `set_duty` with another kind is an
  invalid-params error.
- There is no `finish_goal`, `ask_for_help`, `HelpNeeded` or
  `RuntimeSnapshot.help_needed`, no `## Your duty` prompt, no check-in at a maximum
  interval, no **Set a duty…** in the desktop app and no headless `--duty` or `--goal`
  (argparse refuses them).
- **Sub-sessions are plain tasks**, as Claude Code's subagents
  ([sub-sessions](subagents.md#sub-sessions)): the child starts with the task
  as its first message and works until its turn ends. It is done when it is idle with no
  background work and no queued message, and its last reply, whole, is the result the
  parent gets. A child that needs something says so in that reply, and the parent answers
  with SendMessage; mid-turn questions and permission prompts still reach the user.
  Stopped or failed children can be resumed.
- A headless client gives a unit its task with `start` and `send`
  ([headless units](modules.md#headless-units-and-the-fleet-bridge)). KFM, which started Kaden
  with `--duty`/`--goal`, changes in its own repository.

### The plan and reminders

What duty mode built for every conversation stays:

- **The plan.** `api.PlanItem`: text, status (todo, doing, done, dropped), optional due
  time and note. The agent replaces the whole list with the runtime built-in `TodoWrite`,
  offered in every open conversation; the user edits it with `RuntimeAPI.set_plan`. It is
  in view through the agent's own `TodoWrite` call while that call is among the request's
  messages; otherwise (the user edited it, the conversation was opened again, the call
  was summarized away) it is in the system prompt. Compaction never loses it, and an
  update does not change the prompt, which keeps the provider's cache valid
  ([Claude's prompt cache](providers.md#claudes-prompt-cache)).
- **When to make one** is said in `TodoWrite`'s description (a task that edits files,
  runs more than one command or has several steps gets a plan with its first tool call; a
  plain answer or a single action none), not in the system prompt, which the user can
  replace.
- **Closing it.** While a conversation without a life has open steps, the plan section
  asks for the plan to be brought up to date before the turn ends. A turn that ends in a
  plain reply with steps open that wait for nothing is sent back once with a notice
  (`Runtime._send_back`); when the turn ends, steps still open are marked done
  (`_close_plan`), as Claude's app checks off its task list. The user asked for that,
  knowing a step may be ticked that was not done. Steps with a due time, a life's plan
  and a turn with background work running are left alone.
- **Shown as a checklist.** The desktop app draws the newest `TodoWrite` call as one
  checklist under the newest message while the agent works, and removes it when the agent
  stops or a new turn starts, as Claude's app shows its task list; the user chose this
  behaviour after comparing the two apps.
- **Stored as metadata** with the life (`ConversationInfo.duty`, `plan`) by the optional
  `Memory.save_duty`. Memory knows nothing of their meaning; the runtime reads them to
  schedule. "Continue from" copies neither.
- **Reminders.** Without a life, an open step that falls due wakes the agent, once
  (`duties.next_reminder`, `duties.reminder`), not sooner than
  `RuntimeConfig.reminder_min_s` after a turn ends. Opening a conversation counts every
  step already due as reminded: it waits for the user, so a crash never repeats an
  action. Stop and a failure put reminders off until the next message. Frontends show the
  next one from `DutyScheduled` ("Reminder at …").
- **Notices.** A cycle the runtime starts by itself begins with a notice of the cause,
  and the event log records it. The agent knows the time because every user message,
  notices included, reaches the model with the time it was sent.

### Alternatives considered

- **Remove only the desktop's Set a duty…** Smallest change, but duty mode would stay in
  the contract and the runtime for sub-sessions and KFM: the user asked for the mode
  itself to go.
- **Keep goals for sub-sessions.** Children would still check in until `finish_goal`;
  rejected by the user with the rest of duty mode.
- **Drop `DutyKind` and make `Duty` the life.** Cleaner names, but the stored and wire
  forms change: the stored conversations need a schema version, which refuses the whole
  store, or code that reads both forms, which the rules forbid.

For the plan and reminders that stay:

- **Due steps that wake only with a duty.** The first design: the agent set due times
  anyway and waited for a wake-up that never came, and "remind me" is a natural thing to
  ask in any chat.
- **A "wake me in…" tool without a plan.** Simpler, but what the agent decided would live
  only in the transcript, nobody could see where the work stands, and the agent forgets
  to call it.
- **The plan as a memory note.** Notes are long-term memory shared by every conversation,
  and the runtime could not read due times from them without knowing how a Memory module
  stores notes.

### Consequences

- One way for a conversation to go on by itself (a life), one for "later" in any chat (a
  reminder); fewer concepts in the contract, the desktop app and the docs.
- A sub-session with long-lived background work (a dev server, a watcher left running)
  never counts as done, so the parent's `Agent` call waits until it or the user stops it
  (`TaskStop`); the tool's description tells the agent not to leave such work running in
  one.
- A sub-session does not go on by itself after its turn ends: long work it would have
  spread over check-ins has to fit in its turns, or the parent sends it on.
- The names stay a duty's (`Duty`, `set_duty`, `save_duty`, `DutyScheduled`,
  `runtime/duty.py`) for a life, the price of keeping the stored and wire forms.
- KFM does not work until it is changed.

## set_duty(None) without a life

Status: proposed — turning off a life that is not on does nothing

### Problem

`RuntimeAPI.set_duty(None)` on a conversation with no life still saves the conversation
and cancels the timer (`orchestrator.set_duty`). Without a life that timer is the
reminder for the plan's next due step, just scheduled by `set_plan`, so the reminder is
lost. Only Continuous calls `set_duty`, always with its life, so nothing hits this today.

### Proposal

`set_duty(None)` with no life does nothing: no save, no timer cancelled.

### Alternatives considered

- **Leave it** (only Continuous calls it). Holds until another frontend or program calls
  it on a plain conversation.

### Acceptance criteria

- A plan's due-step reminder survives `set_duty(None)` on a conversation with no life.

### Risks

- None known.

## The agent owns its working state

Status: implemented — what the Ambient agent keeps to work by (its watches, memory notes, plan, scripts) the user reads and asks it to change; the user removes what concerns them and keeps their own side

### Problem

The desktop let the user act directly on what the Ambient agent keeps: a stop button on
each of its watches, Add and Edit on its memory notes, and buttons on module panels were
proposed. Each change happened outside the agent's turns. A stopped watch, a rewritten
note, an unfollowed channel: the agent goes on believing what it last knew, or acts on a
"memory" it never formed, and cannot tell. The user put it plainly: if they do things
with Ahri's tools, it will just confuse her.

### Decision

- **The agent's working state is its own:** its watches, its memory notes, its plan (no
  frontend edits it; `RuntimeAPI.set_plan` stays for programs driving a runtime), its
  scripts and skills. In the desktop app the user sees all of it (the Tools pane lists its
  watches, its Memory page in Settings its notes, Files its folder); Air shows none of it
  ([one box for Ambient](air.md#one-box-for-ambient)). The user changes it by telling the
  agent.
  - The watches list has no stop button
    ([watches the user sees](watches.md#watches-the-user-sees)).
  - Its Memory page (`MemoryDialog(its_own=True)`) has no Add, and Open shows a note
    read-only (`NoteDialog(read_only=True)`), under `ITS_MEMORY_HINT`.
  - The watches list is read-only in the user's chats too: the same rule for any agent.
  - Module panels have no buttons
    ([panel buttons](modules.md#panel-buttons)).
- **What concerns the user stays theirs to remove:** a memory note can be deleted from
  its Memory page without asking it, since what it knows about them is theirs to take
  back. It no longer recalls the note; the messages it came from stay in its
  conversation.
- **The user's own side stays theirs:** its name and who it is (their words for it, in
  its settings), and their computer (Files opens its folder; Kaden adds no lock).
- The user's own chats keep their Memory window as it was: there the notes are Kaden's
  memory of the user's own conversations, which the user edits as in Claude.

### Alternatives considered

- **Direct edits that tell the agent afterwards** (the watch stop button left a notice
  for its next turn). It learns of the change, but after the fact and as something done
  to it; a note rewritten for it would still be a memory it never formed.
- **Everything read-only, deletion included.** Consistent, but the user could not take
  back something private without the agent's help.
- **No rule, a choice per control.** Each control looked harmless alone; together they
  made the agent's picture of its own state unreliable.

### Consequences

- To change what the agent keeps costs a message, and in Ambient a turn of its own time.
- The agent's picture of its watches, notes and plan matches what is there, except for a
  note the user deleted, which it no longer recalls.
- A runaway watch is still ended at 20 firings an hour, without the user.

## Continuous as a day

Status: implemented — Continuous's view is divided by day, and its own steps say when they happened, so it reads as days of a life rather than a log

### Problem

Continuous's view
([a view that feels lived in](desktop-app.md#a-view-that-feels-lived-in))
showed the life's conversation as the work chats do: one transcript, top to bottom. Its
own actions ("Sent you my morning find on Bilibili", "Replied to your Bilibili message")
were lines between the user's messages and its replies, with nothing saying when. A life
spans days; read back, it was one undivided stream. Once its wake-up notices were hidden,
steps from wakes hours apart also folded into one line, as steps of one turn do.

### Decision

- **Day dividers.** `ConversationModel(days=True)`, the life's model only, adds a
  `DayItem` before a message on another local day than the one before it (`_divide`),
  named by `day_label`: "Today", "Yesterday", the weekday within a week, else the date.
  Within an earlier page added above (`prepend`), the page has its own dividers, and the
  one that began the shown part is dropped when the page ends on that same day. The view
  draws it as a centred, muted line (`messages.DayLine`).
- **When each step happened.** A `ToolItem` keeps when its message was committed
  (`created_at`, set as the message is rendered). In the life's view (`timed`), each step
  and folded group shows it, at the start of its row on the timeline
  ([a timeline of what it did](progress.md#a-timeline-of-what-it-did)).
- **Wakes are lines of their own.** In the life's view, a step more than ten minutes
  after the step before (`conversation.STEP_GAP_S`) begins a group of its own
  (`step_segments(gap_s=...)`): steps of one turn come seconds apart, a life's next wake
  hours later, and nothing the user sees divides them now.
- The work chats are as they were: a chat is one sitting, rarely a day apart.

### Alternatives considered

- **A separate timeline beside the chat.** A second list to keep in step with the first,
  and the same events shown twice.
- **Dividers in every chat.** Most chats are one sitting; a divider there is noise.
- **Dividing steps by turn** (where a cycle began). Exact, but the transcript keeps no
  mark of it the view can see now that the wake-up notice is hidden; a gap of minutes is
  what a person sees as "later" anyway.

### Consequences

- Icons for each kind of step, which this left out, are in
  [a timeline of what it did](progress.md#a-timeline-of-what-it-did).
- The life's view reads as days, and its own actions as things it did at a time.
- A single step that runs more than ten minutes, followed by another, shows as two lines
  in the life's view.
- Dividers are named when they are made: one shown past midnight still says "Today"
  until the view is built again.

## A picture behind Continuous

Status: implemented — a custom theme may name an image that fills Continuous's view, dimmed under the text

### Problem

Continuous's view is lit from above in the theme's accent
([a view that feels lived in](desktop-app.md#a-view-that-feels-lived-in)),
which every theme gets for free but no one can make their own. The user wants a picture
of their own behind it, as people do with wallpapers and terminal backgrounds; that note
passed on shipping an image because one picture suits one theme. The user's own picture,
chosen with their theme, does not have that problem.

### Decision

- **In a custom theme** ([custom themes](desktop-app.md#custom-themes)):
  `life_background`, the path of an image, relative to the theme's file unless absolute,
  and `life_background_dim`, how much of the theme's background lies over it, from 0 to 1
  (`theme.LIFE_DIM`, 0.65, when left out), so text keeps its contrast. A missing or
  unreadable image, or a dim out of range, is skipped and said in the theme's problems, as
  a wrong colour is; the rest of the theme applies.
- **Read with the theme** (`theme.read_themes`, in the thread that reads theme files, at
  start and on every change): the image is loaded there as a `QImage`, which is safe off
  the GUI thread, never on the event loop, and shrunk to at most 3840 px on its longest
  side (`theme.PICTURE_MAX`). A path that cannot be resolved (`~nobody`) is a problem of
  that theme, never of the others. `theme.life_background()` is the chosen custom theme's
  (`theme.LifeBackground`: the image and its dim), None for the built-in themes.
- **Drawn behind the view:** the window's main area is a `widgets.Backdrop`. In
  Continuous's view, with a picture, it draws the image scaled to cover it (cropped, never
  stretched, centred), then the theme's background at the dim over it; otherwise what the
  style sheet paints (the accent glow there, the flat background in the chats). It is
  scaled to the screen's own pixels (sharp at any pixel ratio) and kept for the image,
  size and ratio, so scrolling does not scale it again; a new size is scaled quickly at
  once and smoothly 150 ms after resizing stops (`widgets.RESCALE_MS`), so dragging the
  window's edge never waits on a smooth scale. Kaden ships no picture: it is the user's
  file.

### Alternatives considered

- **A setting in Settings with a file picker.** Easier to find, but a second place for
  how the app looks; themes already own that, and a picture goes with the colours chosen
  for it.
- **Stretching or tiling the image.** Distorts or repeats it; covering keeps its shape.
- **Blurring it.** Helps text further, but a blur costs a pass per size and loses the
  picture; the dim is enough and the user chooses how much.

### Consequences

- Anyone can give Continuous a place of their own with a picture and a line of JSON,
  saved and seen at once.
- The picture lives in memory decoded, at most 4K (about 33 MB), while its theme is read;
  while the window is resized it is briefly drawn rougher.
- Editing only the picture, not the theme file, is seen at the next theme reload: the
  theme folder's watcher follows the JSON files.

## Duties

Status: rejected — removed: duty mode was redundant beside Continuous, the user's call (2026-11-28); see [no duty mode](#no-duty-mode)

### Problem

The user's direction (2026-11-10) made Kaden the unit of a fleet of agents that works
without supervision: on a goal until it is reached, or on a duty ("be the marketing
team") indefinitely. A conversation never started work on its own, could not react to the
outside world while other work ran, and nobody could see where its work stood without
reading the transcript.

### What was built

Built, then removed. A person gave a conversation a duty (an instruction, kept up until a
person ended it) or a goal (also ended when the agent called `finish_goal` with a
report), from **☰ → Set a duty…** or headless `--duty`/`--goal`. The agent kept a plan,
checked in on a schedule (the earliest due step, else at least every hour), and paused
itself with `ask_for_help` when only its supervisor could unblock it. Sub-sessions ran
their task as a goal.

The user found duty mode redundant: Continuous
([one Kaden that lives continuously](#one-kaden-that-lives-continuously)) covers standing
work of the agent's own, and sub-sessions work as Claude Code's subagents do. What it
built that stays (the plan, reminders, waking on the first operation to finish, a life's
schedule) is described in [no duty mode](#no-duty-mode) and
[one Kaden that lives continuously](#one-kaden-that-lives-continuously).

### Alternatives considered

Kept because each is tempting should standing work come back:

- **The KFM drives it,** sending "continue" or the next task. Kaden stays as it is, but
  the judgment of what to do next moves into the fleet manager, which is meant only to
  carry messages.
- **A fixed heartbeat** ("every 30 minutes"). Predictable, but it wakes when nothing
  happened and is late when something did. The duty's maximum interval was this, and a
  life that was woken every minute only said it was still resting.
- **The model may turn standing work on.** Convenient ("keep doing this"), but a vague
  message could start something that spends money indefinitely.
- **A separate mode,** as Continuous Mode was. Retired for good reasons
  ([autonomy into sessions](conversations.md#autonomy-in-every-conversation)).
- **No way for the agent to pause.** Simpler, but a blocked agent on a schedule wakes
  every interval, finds itself still blocked and spends a request each time; that is why
  `ask_for_help` existed, and why a life sleeps until something wakes it instead.

### Consequences

- Standing work is a life's (Continuous) or the user's to ask for again; reminders cover
  "do this later" in any chat.
