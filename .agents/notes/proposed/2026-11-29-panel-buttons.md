# Agent Note: Panel buttons

Status: proposed — a module's panel offers buttons that run the module's own tools, through the permission system, without a turn

## Problem

Panels ([panels a Tools module declares](../implemented/2026-11-27-panels-tools-modules-declare.md))
show what a module keeps, read-only. To act on it (stop following a channel, log out),
the user still asks the agent, which costs a turn and, in Continuous, interrupts its own
time.

## Proposal

- `PanelButton(id, label, tool, arguments, confirm: str | None = None)`. A click runs the
  module's own tool with those arguments. `confirm` is a question the frontend asks
  first, for something that cannot be undone. A button may name only a tool of the same
  module, which the runtime checks, so a panel never makes modules call each other.
- A part may be a button, or a row may carry buttons.
- `RuntimeAPI.press(panel_id, button_id)` runs the button's call.
  - **It goes through the permission system as any call does.** RuntimeAPI is also
    driven by programs (headless, the wire, a parent Kaden), so a press is no proof that
    a person clicked. Hooks run before and after it. `_gate` applies everything that does
    not depend on who asked:
    - the DENY policy, the parent's ceiling included, since `_effective_policy` lowers
      the policy to it;
    - the user's never-rules;
    - protected paths.

    What the press replaces is only the question the gate would ask of the person: the
    review under AUTO, or the prompt under stricter levels. The press counts as that
    answer (ALLOW_ONCE, logged `by="press"`), unless a ceiling is set or the call has a
    protected reason. In those two cases the gate runs unchanged: a child Kaden's panel
    gets no shortcut that its agent's calls lack.
  - **Any tool of the module, with any arguments.** The module, installed code, writes
    both, as it writes what its tools do, so a button is no wider than the module's own
    code. The gate above is what keeps a driving program inside the ceiling.
  - It is not added to the transcript: the agent was not part of it, and the module's next
    panel shows the effect.
  - It is logged in the event log (`panel_press`, the tool, the outcome).
  - It returns the `ToolOutput` or the refusal, and a frontend shows an error in a
    notice.
  - **When it can run.** In any state once `start()` has run, as `cancel_operation`.
    Before that it raises `Refusal.NOT_STARTED`, and there are no panels to press then,
    since the runtime reads `Tools.panels()` from `start()` on. After `start()` a
    conversation is always open, and the call runs with its ToolContext, as a call of the
    runtime's own. If a call of the agent's that is not read-only is running on the same
    module, the press waits for it, as such calls wait for each other.
- The desktop draws a button with its label, its call in the tooltip, and the existing
  `confirm()` dialog when it has `confirm`.
- First user: the Bilibili panel's Unfollow on each channel (`BiliFollow`,
  `follow: false`) and Log out (`BiliLogin`, `log_out: true`, with confirm).

## Alternatives considered

- **Buttons send the agent a message** ("Unfollow X") instead of calling a tool. The agent
  learns of it, but a click costs a turn and tokens, and the agent may decline.
- **No gate for a press**, as a person clicked it. RuntimeAPI is also driven by programs
  (headless, the wire, a parent Kaden), so a press is no proof that a person clicked.

## Acceptance criteria

- A button runs its module's tool without a prompt or transcript entry, and the panel
  shows the result. The DENY policy, never-rules, a parent's ceiling, protected paths and
  hooks hold for it as for any call; a button naming another module's tool is refused;
  before `start()` a press raises NOT_STARTED.

## Risks

- **A panel can mislead.** A button's label is the module's own text over a call the user
  does not see; the desktop shows the call in the button's tooltip.
- **Calls that bypass the agent's view.** A button can change what the agent relies on,
  such as unfollowing a channel it watches; it finds out the next time it looks.
- Open question: should the agent be told of a press at its next turn?
