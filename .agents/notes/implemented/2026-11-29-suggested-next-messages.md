# Agent Note: Suggested next messages

Status: implemented — after a reply in a chat, a guess at the user's next message shows greyed in the message box and Tab takes it; a desktop setting, off by default

## Problem

In dev work the next message is often predictable: "run the tests", "commit it", "yes,
do 2". Typing it each time is friction. Claude Code offers prompt suggestions for this: a
small model guesses the next message after a reply, shown as grey text the user takes
with Tab. In plain chatting a guess puts words in the user's mouth, and in Ambient the
user is mostly away, so it should be wanted, not imposed.

## Decision

- **`RuntimeAPI.suggest() -> str`**: the maintenance model's guess at the user's next
  message in the open conversation, from its last `SUGGEST_MESSAGES` (6) messages with
  words, the user's own and the agent's (read back up to 60 messages, past a working
  turn's tool calls and results; never Kaden's notices, hidden ones or a launcher's),
  the end of them up to 4,000 characters, between `<<<` and `>>>` as data
  (`SUGGEST_SYSTEM`). One line, unquoted, or "" when it has none worth offering
  (nothing said yet, an empty answer, over 200 characters, a spent budget or a model
  error, each logged `suggest` without text). Counted against the budget as maintenance
  (`_ask_light`, as recall asks); it does not emit `MaintenanceStarted`, since nothing in
  the conversation changes. `NOT_STARTED` without a conversation. Valid in any state.
  Headless clients get it as every command.
- **The desktop asks, and only when the user wants it.** A setting in the look file
  (`desktop.json`, `suggest`), off by default, on the General page of Settings:
  "Suggest my next message". With it on, once a turn the user started in a chat has run
  and ended (`MainWindow._offer_suggestion`: busy seen, then not), the window asks, and
  shows the answer in place of the message box's hint, with "Tab" after it
  (`MessageBox.suggestion`), if the box is empty, the conversation the same and no turn
  running when it comes; Tab, in an empty box with a suggestion, puts it in the box to
  edit or send. Never in Ambient's view, never sent by itself. Typing drops it, and so
  does anything that makes it another moment's: a turn running, another conversation or
  view (`_suggested`). None is asked after a send the runtime refused, or a turn that was
  stopped or failed.
- **The prompt** (`SUGGEST_SYSTEM`): the user's likely next message in their own voice,
  short, only when the conversation makes one likely (a question asked of them, a step
  offered); else nothing. Not the assistant's words, not a summary.

## Alternatives considered

- **A runtime setting, and a `Suggested` event after each turn.** Every frontend would
  receive suggestions without asking, but a headless client that never shows them would
  pay for them, and the setting would be the runtime's for what only a window shows.
- **The main model**, for better guesses. Several times the cost per turn, for text the
  user mostly ignores.
- **On by default**, as in Claude Code. Kaden is also for chatting, where a guess at what
  the user will say is unwelcome; the user chose off.


## Consequences

- In work chats a likely reply is one key away (`tests/test_suggest.py`,
  `tests/test_desktop_window.py`); with the setting off nothing is asked and nothing
  costs.
- Each suggestion is a maintenance call, about a few hundred tokens of input.
- A guess is never shown over the user's text, in another conversation, or while a turn
  runs: it is dropped.
- The agent's reply can quote what a tool read, so a crafted page could plant a guess;
  it is only ever shown, never sent, and the data is fenced as such.
- The contract grew by one command; the setting is the desktop's, not the runtime's.
