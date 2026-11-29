# Agent Note: Continuous as a day

Status: implemented — Continuous's view is divided by day, and its own steps say when they happened, so it reads as days of a life rather than a log

## Problem

Continuous's view ([a view that feels lived in](2026-11-29-a-view-that-feels-lived-in.md))
showed the life's conversation as the work chats do: one transcript, top to bottom. Its
own actions ("Sent you my morning find on Bilibili", "Replied to your Bilibili message")
were lines between the user's messages and its replies, with nothing saying when. A life
spans days; read back, it was one undivided stream. Once its wake-up notices were hidden,
steps from wakes hours apart also folded into one line, as steps of one turn do.

## Decision

- **Day dividers.** `ConversationModel(days=True)`, the life's model only, adds a
  `DayItem` before a message on another local day than the one before it (`_divide`),
  named by `day_label`: "Today", "Yesterday", the weekday within a week, else the date.
  Within an earlier page added above (`prepend`), the page has its own dividers, and the
  one that began the shown part is dropped when the page ends on that same day. The view
  draws it as a centred, muted line (`messages.DayLine`).
- **When each step happened.** A `ToolItem` keeps when its message was committed
  (`created_at`, set as the message is rendered). In the life's view (`timed`), a step
  that went well shows its time ("09:31") where a failed one shows its state, and a folded
  group shows the time of the step its title names, its last.
- **Wakes are lines of their own.** In the life's view, a step more than ten minutes after
  the step before (`conversation.STEP_GAP_S`) begins a group of its own
  (`step_segments(gap_s=...)`): steps of one turn come seconds apart, a life's next wake
  hours later, and nothing the user sees divides them now.
- The work chats are as they were: a chat is one sitting, rarely a day apart.

## Alternatives considered

- **A separate timeline beside the chat.** A second list to keep in step with the first,
  and the same events shown twice.
- **Icons for each kind of step** (Bilibili, writing, memory). Adds to the look, but needs
  icons per tool and a way for a tool to declare one; the time is what the view lacked.
- **Dividers in every chat.** Most chats are one sitting; a divider there is noise.
- **Dividing steps by turn** (where a cycle began). Exact, but the transcript keeps no
  mark of it the view can see now that the wake-up notice is hidden; a gap of minutes is
  what a person sees as "later" anyway.

## Consequences

- The life's view reads as days, and its own actions as things it did at a time.
- A single step that runs more than ten minutes, followed by another, shows as two lines
  in the life's view.
- Dividers are named when they are made: one shown past midnight still says "Today"
  until the view is built again.
