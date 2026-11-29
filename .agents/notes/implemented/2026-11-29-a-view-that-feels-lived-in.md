# Agent Note: A view that feels lived in

Status: implemented — Continuous's view says what the life is doing at every moment and is lit from above in the theme's accent, so it reads as someone's place rather than a chat

## Problem

Continuous's view ([Continuous](2026-11-23-continuous.md)) is the work chats' view without
the chat list: a transcript, a message box, the life's name. The user found it bland.
Nothing on it said that someone lives there: the status line beside the name showed the
step under way or "Busy" while the life worked, and nothing at all while it rested, which
is most of the time; and it looked exactly like a work chat.

The bigger answers are on the todo list (a visual avatar, its world in a side panel); its
day as a timeline came after ([Continuous as a day](2026-11-29-continuous-as-a-day.md)). This is the first, small step: what is already known, said, and a look
of its own.

## Decision

- **Presence, always.** In the life's view, the status line beside its name says what it
  is doing (`common.life_status`): "Thinking" while the model is asked or Memory's upkeep
  runs, the step under way while it runs tools (`MainWindow._doing`, "Busy" when no step
  is known), "Waiting for you" while a prompt holds it (over the step that asked),
  "Resting" while it is idle, nothing while it is not running (stopping, stopped,
  failed) or while its view is still waking. It follows the view, not the conversation's
  `Duty`. Never when it wakes next: a schedule on show would make it a timer. The work
  chats' status line is `duty_status`, as before: a reminder's time, or nothing.
- **A backdrop of its own.** The window's main area (`MainWindow.main_area`, `#main`, a
  `widgets.Backdrop`) has the property `life` in the life's view; the style sheet (`theme.style_sheet`) paints it
  with a radial glow of the theme's accent from above the top edge, fading into the
  theme's background (alpha `LIFE_GLOW_DARK` 56 or `LIFE_GLOW_LIGHT` 30 of 255), and makes
  the transcript's scroll area, its viewport and the transcript transparent over it. It is
  drawn from the current theme's colours, so every theme, custom ones too, gets its own;
  the work chats' background stays flat. A property change restyles only the widget it is
  set on, so turning the view on or off polishes the main area's descendants again.

## Alternatives considered

- **The avatar first** (the todo's "visual avatar"). Changes the feel most, but needs a
  character, art and a rendering stack; this made the page better now and leaves room
  for it.
- **An image as the backdrop.** Richer, but an asset to make and ship, and one image
  suits one theme; the gradient follows every theme. A theme may add the user's own
  picture instead ([a picture behind Continuous](2026-11-29-a-picture-behind-continuous.md)).
- **When it chose to wake in the status line** ("Resting until 14:30"). Accurate, but a schedule on
  show is what the user asked to remove.

## Consequences

- The view always says something about the life, and looks like a place of its own, at
  the cost of one style rule and a word for each state.
- "Resting" also covers a life idle while its background work runs: true enough for the
  user, who sees it is not doing anything now.
- Turning the view on restyles every widget in the transcript: noticeable only with a very
  long one, and only at the switch.
