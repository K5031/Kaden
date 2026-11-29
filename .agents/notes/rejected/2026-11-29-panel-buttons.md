# Agent Note: Panel buttons

Status: rejected — acting on a module's state behind the agent's back leaves it believing what is no longer true; the user asks the agent instead (the user, 2026-11-29)

## Problem

Panels ([panels a Tools module declares](../implemented/2026-11-27-panels-tools-modules-declare.md))
show what a module keeps, read-only. To act on it (stop following a channel, log out),
the user asks the agent, which costs a turn and, in Ambient, interrupts its own time.

## Decision

Not built. The proposal was `PanelButton(id, label, tool, arguments, confirm)` on a
panel's rows, and `RuntimeAPI.press(panel_id, button_id)` running the module's own tool
outside the agent's turn, through the permission system (DENY, never-rules, a parent's
ceiling, protected paths and hooks as for any call; the press standing in for the
person's answer otherwise), unseen by the transcript. First users: Unfollow on a
Bilibili channel and Log out.

The user declined it. A module's tools are the agent's side of the world: a press
changes what the agent relies on (a channel it follows, a login its watches use) without
its knowing, so it goes on believing what is no longer true until something fails. Asking
the agent ("unfollow X") keeps what it knows true, for the cost of one turn, and the
actions in question are rare. Stopping a watch, which the user can do from the Tools pane,
tells the agent for the same reason ([watches the user
sees](../implemented/2026-11-29-watches-the-user-sees.md)).

It also cost more than it gave: every press needs the permission system's answer, since
RuntimeAPI is driven by programs too (headless, the wire, a parent Kaden), so a press is
no proof that a person clicked.

## Alternatives considered

- **Buttons that send the agent a message** ("Unfollow X") instead of calling a tool. The
  agent stays informed, but it is the same as typing the request, with a button's
  promise that it will happen.
- **Telling the agent of each press at its next turn.** It would learn of the change, but
  after the fact, and still a second way to act on its tools beside its own.
- **No gate for a press**, as a person clicked it. RuntimeAPI is also driven by programs,
  so a press is no proof that a person clicked.
