# Asking the user

How the agent puts something to the user and how the user answers: whatever waits on the
user (a permission, a question, a plan, a proposal) is one kind of prompt, a turn that
leaves a decision ends with a wrap-up card, some tools end the turn, and a window can
offer a guess at the user's next message. Related:
[progress](progress.md),
[all of Claude Code's tools](tools.md#all-of-claude-codes-tools),
[sub-sessions](subagents.md#sub-sessions).

## One way to answer the agent

Status: implemented — whatever waits on the person (a permission, a question, a plan, a proposal) is one kind of prompt in the contract, settled by one command

### Problem

Each thing that waits on the person grew the contract on its own: permission prompts,
proposals, [questions](#asking-the-user-mid-turn) and
[plans](#plan-mode) each had their own event pair, snapshot field and
command, and their own case in the remote client, in the desktop app and in KFM's
harness. Every new waiting tool added another set. All four are the same thing: the
agent's work waits until the person replies.

### Decision

- **`Prompt(id, kind, text, call, details, words)`** (`api.py`): something that waits on
  the person. `kind` is a `PromptKind`: `permission`, `question`, `plan` or `proposal`;
  `text` says in a line what it asks, for a frontend with no card for the kind; `call` is
  the tool call it is about; `details` holds the kind's own data; `words` says whether a
  message in the person's own words answers it. `PromptKind` documents each kind's
  details and reply in one place.
- **`PromptOpened(prompt)`** and **`PromptClosed(prompt_id, reply)`** (reply None: it ended
  unanswered: Stop, a withdrawn proposal), **`RuntimeSnapshot.prompts`**, and
  **`RuntimeAPI.respond(prompt_id, reply)`**: a `Decision` for a permission, the answers by
  question for a question, `{approve, feedback, permissions}` for a plan, true or false
  for a proposal; a reply the kind does not take is a `ValueError`.
- The runtime keeps one table of open prompts (`Runtime._open`). The state is
  `AWAITING_PERMISSION` while any prompt but a proposal is open; a proposal waits beside
  the agent's work. A message sent while a prompt that takes words is open answers it,
  and is kept as the person's message after its result.
- Decisions nobody was asked for (policy, saved rules, the automatic review, grants) are
  no longer events; the event log records each as before.
- The desktop app has a card per kind and `AnyPromptCard` for any other: the prompt's
  text and a reply in words. The remote client, the headless channel and KFM's harness
  handle every kind through the same event and command.

### Alternatives considered

- **Keep one set per kind.** Each is typed exactly, but every new waiting tool grows the
  contract, every frontend and KFM.
- **One command, typed events per kind.** Halves the growth; a new kind still needs a new
  event that every client must learn.

### Consequences

- A new kind of thing to ask the person needs no change to the contract, the wire, the
  remote client or KFM; the desktop app shows it with the generic card until it is
  given its own.
- `details` and `reply` are loosely typed: a frontend that misreads a kind's shape fails
  at run time, not at a type check. The shapes live on `PromptKind`.
- Frontends no longer see automatic permission decisions as events.

## Asking the user mid-turn

Status: implemented — AskUserQuestion holds the turn until the user answers, as in Claude Code, and its answers are the call's result

### Problem

[All of Claude Code's tools](tools.md#all-of-claude-codes-tools) first made
`AskUserQuestion` end the turn, shown as a card, with the answers coming as the user's next
message. In Claude Code the call waits for the answers and returns them as its result, and
the agent goes on in the same turn. The user asked for Claude Code's way.

### Decision

- **The call waits.** `AskUserQuestion` is a runtime built-in that emits
  a question prompt (`PromptOpened`, kind `question`, see [one way to answer the agent](#one-way-to-answer-the-agent)) and waits, as a
  permission prompt does: the state is `AWAITING_PERMISSION` while it is open, and
  `RuntimeSnapshot.prompts` holds it for a frontend that attaches late. Other calls in the message run as usual.
- **Answering:** `RuntimeAPI.respond(call_id, answers)`, the answers by question,
  each the option labels chosen (joined with ", " for a multiple choice) or the user's own
  words. A message sent while a question is open answers it in the user's own words: the
  result says the answer is the message that follows, and the message is the user's,
  appended right after the result, so it shows in the conversation and counts as what the
  user asked. That is how a program without the command (headless, a fleet) answers.
  Either way `PromptClosed(call_id, answers)` follows, and the result
  reads as Claude Code's: the questions and the answers.
- **Stop** cancels the wait: the call ends as cancelled and `PromptClosed(call_id, None)` is emitted.
- **The desktop app** shows the open question as a card above the message box
  (`QuestionCard`): each question with its header and options, one to pick or several for
  a multiple choice, and Send once each question has an answer. A reply typed instead
  answers in words.
- **KFM's harness** reports the question as the unit asking (`Asked`) and resting; the
  supervisor's next message reaches Kaden as a message, which answers it.

### Alternatives considered

- **Keep ending the turn.** No wait to manage, and an unattended agent never sits in one.
  Declined by the user: they want Claude Code's behaviour.
- **A permission request carrying the questions.** Reuses the prompt machinery, but a
  decision is allow or deny, not answers; every frontend would need a second meaning for
  the same event.

### Consequences

- The agent gets its answers in the same turn, as the result of its call.
- An agent that asks while running unattended waits until someone answers; in a life, a
  question left unanswered for a while closes by itself.
- A message with attached files does not answer a question; it is queued for after it.

## Plan mode

Status: implemented — Claude Code's plan mode: the agent only looks around until the user approves its plan

### Problem

For a large change, the user wants to see and agree to the agent's approach before
anything is edited or run. Claude Code has plan mode for this: the agent (with
`EnterPlanMode`) or the user turns it on, the agent may then only read, and it presents
its plan with `ExitPlanMode`; the user approves it, optionally choosing how much the agent
may then do without asking, or sends it back. Lowering Kaden's permission level does not
do this: it turns every call into a prompt instead of keeping the agent to reading.

### Decision

- **A mode the runtime owns**, for the open conversation, in memory:
  `RuntimeAPI.set_plan_mode(on)` turns it on or off in any state with a conversation open;
  `PlanModeChanged(on)` follows a change, and `RuntimeSnapshot.plan_mode` holds it.
  Opening another conversation leaves it, as the conversation's grants are left.
- **What runs in it:** calls of read-only tools (`ToolSpec.read_only`) and the runtime
  built-ins that change nothing outside the conversation (`api.PLAN_MODE_TOOLS`: the todo
  list, questions, the mode's two tools, `wrap_up` and `TaskStop`). Every other call is refused (`REFUSED`) before hooks and permissions,
  with a reason that tells the agent to present its plan with `ExitPlanMode`. The
  permission level still applies to the calls that run. While it is on, the system prompt
  says so (`PLAN_MODE_PROMPT`).
- **`EnterPlanMode`**, no parameters, as in Claude Code: turns the mode on.
- **`ExitPlanMode`**, parameter `plan` (markdown), as in Claude Code's tool before it read
  the plan from a file. Outside plan mode it is an error; in it, it emits
  a plan prompt (`PromptOpened`, kind `plan`, see [one way to answer the agent](#one-way-to-answer-the-agent)) and waits, as `AskUserQuestion` does (state
  `AWAITING_PERMISSION`, `RuntimeSnapshot.prompts`).
- **Answering:** `RuntimeAPI.respond(call_id, {approve, feedback, permissions})`.
  Approval ends plan mode, after setting the permission level through `update_settings`
  when `permissions` is given; the result is the approved plan and the agent goes on in the
  same turn. Sent back, plan mode stays and the result quotes the user's feedback. A
  message sent while a plan waits sends it back, the message following the result as the
  user's own, as for a question; turning plan
  mode off approves it. `PromptClosed(call_id, reply)` follows; Stop ends the
  wait as cancelled, with `approved` None.
- **The desktop app:** "Plan mode" is the last entry of the permission picker under the
  message box, whose label reads "Plan mode" while it is on. A waiting plan is a card above
  the message box (`PlanApprovalCard`): the plan, **Approve**, **Approve and…** with the
  permission levels, and **Keep planning**; a reply typed instead sends it back with that
  reply.
- **Headless and remote:** the command and events go over the wire as they are.
- **KFM:** nobody approves a unit's plan, so KFM's Kaden harness approves it at once,
  keeping the unit's permissions, and reports the plan as what the unit said.

### Alternatives considered

- **The plan in a file the agent writes,** as Claude Code's newest `ExitPlanMode` reads it.
  The file must live outside the work folder, so writing it would need a permission
  exception for one path in plan mode, through the Tools module, and the review and the
  sandbox would ask about it. The `plan` parameter is the one models were trained on longest.
- **Plan mode as a permission level.** Permission levels are a saved setting for every
  conversation, and lowering them makes calls prompt rather than be refused, so the agent
  would keep asking to edit instead of planning.
- **Asking the user before `EnterPlanMode` takes effect,** as Claude Code does. Entering
  only narrows what the agent may do, and a third kind of wait would reach every frontend
  and KFM; the user leaves the mode from the picker at any time.
- **Subagents in plan mode** (Claude Code's read-only Explore agent). Kaden's subagent
  has all of the parent's tools, so `Agent` is refused like any call that changes things.

### Consequences

- The user can agree to an approach before anything changes, and the agent meets the
  tools it knows from Claude Code.
- An agent in plan mode cannot hand research to a subagent; it reads for itself.
- An agent in a life that enters plan mode waits a while for the user's approval, as it
  does for a question; left unanswered, it carries on still in plan mode, told the plan
  was not approved. In a KFM fleet it never waits.
- A plan approved "and" a looser level changes the setting for every conversation, as the
  picker does.
- Plan mode is gone after a restart; a plan that waited is interrupted with its call.

## Proposals

Status: implemented — the agent proposes any tool call; the user approves or dismisses it on a card; Kaden runs exactly that call on approval and wakes the agent with the outcome

### Problem

The agent sometimes has an idea the user did not ask for and may not want: a cleanup, a
follow-up message to someone. Doing it unasked oversteps; asking in prose
leaves the user to type "yes", and nothing holds the agent to doing exactly what was
agreed. The Claude app solves this with cards: the agent proposes, the user clicks, and
only then does the work start.

[Sub-sessions](subagents.md#sub-sessions) built that for one tool:
`Agent` had an own-initiative mode that made a proposal in the sidebar. Any other
action had no such path, and every new tool would have needed its own.

Permission prompts are not the same thing. A prompt comes from the user's policy and holds
the call until it is answered; a proposal is the agent's choice to ask first, and nothing
waits on it.

### Decision

#### The tool

- `propose(call, reason)`, a runtime built-in offered in every request: `call` is
  `{name, arguments}` of a tool the agent could call now (a Tools module's, the
  frontend's), `reason` one line on why.
  Kaden validates it like a call (known name, arguments match the schema); an invalid one
  is an error result at once.
- The call returns at once with a placeholder, like a backgrounded call: the proposal is an
  operation with the `propose` call's id. The agent carries on or ends its turn.
- On **Approve**, Kaden runs exactly the proposed call: the user's click is its
  permission, so it is not asked about again; budgets apply. The user's standing
  refusals ("never allow") and hooks still hold: a refusal is the user's own answer given
  ahead, and a hook their own rule, which a click on one call does not set aside. Its result becomes the operation's
  outcome. On **Dismiss**, the outcome is "dismissed". Either wakes the agent.
- A pending proposal does not hold back other wake-ups: it is left out of the wake set,
  and its outcome wakes the agent by itself.
- `TaskStop` withdraws a proposal; Stop withdraws them all, as it cancels all operations,
  and so does opening another conversation, since a proposal belongs to its conversation.
  A restart ends them as interrupted, like any operation. Waiting does not count toward
  the duration budget, as a permission prompt does not.

#### The contract

- A proposal is a prompt of kind `proposal` ([one way to answer the agent](#one-way-to-answer-the-agent)): its id, the proposed `ToolCall`,
  details `reason` and `card`; `PromptOpened`, `PromptClosed(id, reply)` (None:
  withdrawn); `RuntimeSnapshot.prompts`;
  `RuntimeAPI.respond(proposal_id, accept)`. The headless channel and the remote
  runtime carry them.

#### Frontends

- A card where permission cards are: "Kaden proposes: <the call's step sentence>", the
  reason, **Approve** and **Dismiss**.

#### The wrap-up card

- An option of a [wrap-up card](#wrap-up-card) may carry a call: it is a
  proposal with `card=True` and the `wrap_up` call's id, shown on that card instead of its
  own, and a user message withdraws it.

#### Sub-sessions

- `Agent` has no mode of its own: the agent starts a subagent on its own judgment
  when one pays ([subagents on the agent's own
  judgment](subagents.md#subagents-on-the-agents-own-judgment)), and proposes one only as it would
  any other call it is unsure the user wants.

### Alternatives considered

- **Per-tool proposal modes** (as `Agent` had). Each tool would need its own
  states and UI; the agent's way of asking would differ by tool.
- **A question tool** (`ask_user(question, options)`), with the agent acting on the answer.
  General, but nothing holds the agent to doing what was approved, and it needs another
  turn to act.
- **Permission prompts with a "later" button.** Reuses a card, but a prompt is the policy's,
  holds its call, and blocks other calls behind a barrier; a proposal is the agent's and
  blocks nothing.
- **Proposals kept across restarts** (the Claude app keeps cards a week). Better, but an
  operation never outlives its process; not needed yet.

### Consequences

- Any action can be put to the user the same way, and what runs is exactly what was
  approved; new tools need nothing to support it.
- `Agent` and the sub-session states are simpler.
- **Approval fatigue.** An agent that proposes everything is as tiring as one that asks in
  prose; the tool's description asks it to propose only its own ideas the user may not
  want, not what the user asked for, nor side work it hands to a subagent.
- **Lost on quit, stop and switching.** Pending proposals end with the process, with Stop
  and when another conversation opens.
- Every request carries one more tool schema (about 150 tokens).

## Wrap-up card

Status: implemented — when the user has a decision to make, the agent ends its turn with a card: a question, up to three options, one of which may run a call, and an optional recap

### Problem

A turn often ends with a decision for the user: push or not, which fix first,
carry on or stop. The user then scrolls back to see what changed, types "yes", or retypes an
option the agent just listed. The Claude app ends such a turn with one box: a short recap of
what is done and not done, one question, and buttons, the agent's pick first. A button
either sends a reply or runs an action (commit, create a PR) directly, and typing something
else still works. Its own ideas for later are separate cards.

[Proposals](#proposals) are Kaden's separate cards: one tool call, Approve or
Dismiss, pending while the agent works on.

### Decision

- **A built-in `wrap_up(question, options, recap?)`,** in `BUILTIN_TOOLS`, offered in every
  request, only for a turn that leaves the user a decision. `options` are one to three, each
  a `label` written as the user would say it and, for at most one of them, a `call` to run;
  `recap` is one or two sentences when the decision needs them. The description says to
  call it alone, last.
- **It ends the turn.** It declares `ToolSpec.ends_turn` ([tools that end the
  turn](#tools-that-end-the-turn)): when it is the only call in its message,
  the cycle ends as after an answer that calls no tool, and no further request is paid
  for. Called with other tools, it is an error result and the cycle goes on.
- **An option with a call is a proposal.** The runtime validates the call as `propose`
  does and starts a `Proposal` with `card=True` and the `wrap_up` call's id; the wrap-up
  result is BACKGROUNDED. Clicking the option approves it (`respond`), so exactly
  that call runs ungated and its result wakes the agent. A user message withdraws it first:
  its cancelled outcome is appended before the message, and the request that answers the
  message is the only one.
- **Frontends read the card from the transcript.** `common.card_of(call)` gives a `Card`
  for `wrap_up`. A frontend shows the newest one while
  no user message follows it, so it survives a restart and shows again on reopening. The
  `wrap_up` call is not shown as a step, and a card proposal is not shown as its own card.
- **A click on an option sends its label as an ordinary message,** unless it is the option
  with a call and that proposal is pending: then it approves the proposal. After a restart
  the proposal is gone and the option just sends its label. ✕ puts the card away in that
  window only. Desktop: `WrapUpCard` above the message box with the permission and proposal
  cards, the first option drawn as the main button.
- **Headless clients** see the call and the card proposal like any other;
  `docs/headless.md` says what they mean.

### Alternatives considered

- **Merging `propose` into the card** (one tool for replies, actions and the agent's own
  ideas). One mechanism, but a proposal is pending while the agent works on and several can
  be open, while the card is the end of a turn; one tool would still need both behaviours.
  The Claude app keeps them apart too.
- **A card after every working turn,** recap only when there is no decision, as the Claude
  app does. There the recap is the session's status in a sidebar of many sessions; in
  Kaden the answer right above already says what was done, so the card would repeat it and
  cost output tokens on every working turn.
- **Replies only, no recap or actions** (`suggest_replies`). Smaller, but the user still
  scrolls back for what changed, and "Yes, push" costs a request in which the agent pushes.
- **Markup in the answer's text** (a block frontends strip). No tool and no extra request
  either, but every frontend and headless client must parse and hide it, and a model that
  half-writes the block leaves markup in the answer.
- **A runtime event and snapshot field for the open card.** Explicit, but it duplicates
  what the transcript already holds and needs its own persistence.

### Consequences

- Answering a pending decision is one click, costs no extra request, and an action runs
  exactly as shown.
- Every request carries one more tool schema, about 350 tokens; only turns that end with a
  decision pay for the card's output.
- The model may add a card where none is needed, or write labels as itself ("I'll push").
  The description guards against both; if real use shows it is not enough, the base system
  prompt should say it too.
- Closing the card is per window and not saved: it comes back on reopening.
- A frontend that ignores the card loses only the shortcut: the answer's text still says
  what was done and asks the question.

## Tools that end the turn

Status: implemented — a tool declares that a successful call of it ends the turn (`ToolSpec.ends_turn`), as LangChain's `return_direct`; the runtime names no tool for it

### Problem

Some calls are the agent's whole answer. When the life replied to the user on Bilibili,
the reply had gone out; yet the runtime asked the model again, and the model wrote a recap
("I replied on Bilibili. I said …"), which, in a turn the user did not start in Kaden,
reaches the user as a second message. In Ahri's archive (2026-11-23 to 27), 61 of its 146
messages from its own turns came after a Bilibili message, 49 of them such recaps. The
user had told it not to, and it had saved that as a memory note, yet it went on. Each
recap was also one more request over the whole conversation.

### Decision

- `ToolSpec.ends_turn: bool = False`. After a batch of calls in which every call
  succeeded (OK or backgrounded) and at least one declares it, `_cycle_body` ends the
  cycle as after an answer without text: no further request. A failed call in the batch,
  of any tool, keeps the turn going, so the model can react.
- `wrap_up` declares it; the runtime checks the field, not the name. Its rule that it is
  called alone in its message stays its own.
- `BiliMessage` declares it, and its description says that sending ends the turn: other
  work comes first, and several messages go in one batch.

### Alternatives considered

- **A runtime rule for wakes that come as the user** (a watch with `as_user`): their
  closing text is not forwarded. Names no tool, but it is a rule written for one observed
  mistake, and the extra request still happens.
- **A line in the life's prompt** ("after answering through a tool, end without text").
  The user's own instruction, saved in memory, did not stop it; a prompt line is the same
  kind of instruction.
- **Leave it to the model.** Costs nothing to build, but the recaps went on.

### Consequences

- No recap follows a message the life sent, and no request is paid for one.
- After sending, the model cannot do more in that turn: what it wanted to do after the
  message waits for its next wake.
- A tool that declares it wrongly cuts turns short; tool servers cannot declare it.

## Suggested next messages

Status: implemented — after a reply in a chat, a guess at the user's next message shows greyed in the message box and Tab takes it; a desktop setting, off by default

### Problem

In dev work the next message is often predictable: "run the tests", "commit it", "yes,
do 2". Typing it each time is friction. Claude Code offers prompt suggestions for this: a
small model guesses the next message after a reply, shown as grey text the user takes
with Tab. In plain chatting a guess puts words in the user's mouth, and in Ambient the
user is mostly away, so it should be wanted, not imposed.

### Decision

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

### Alternatives considered

- **A runtime setting, and a `Suggested` event after each turn.** Every frontend would
  receive suggestions without asking, but a headless client that never shows them would
  pay for them, and the setting would be the runtime's for what only a window shows.
- **The main model**, for better guesses. Several times the cost per turn, for text the
  user mostly ignores.
- **On by default**, as in Claude Code. Kaden is also for chatting, where a guess at what
  the user will say is unwelcome; the user chose off.

### Consequences

- In work chats a likely reply is one key away (`tests/test_suggest.py`,
  `tests/test_desktop_window.py`); with the setting off nothing is asked and nothing
  costs.
- Each suggestion is a maintenance call, about a few hundred tokens of input.
- A guess is never shown over the user's text, in another conversation, or while a turn
  runs: it is dropped.
- The agent's reply can quote what a tool read, so a crafted page could plant a guess;
  it is only ever shown, never sent, and the data is fenced as such.
- The contract grew by one command; the setting is the desktop's, not the runtime's.
