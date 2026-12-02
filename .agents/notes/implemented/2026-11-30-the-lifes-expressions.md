# Agent Note: The life's expressions

Status: implemented — the agent can make its desktop mascot show an expression, with what it says or on its own, by a tool the desktop follows without knowing its name

Related: [a desktop mascot](2026-11-21-a-desktop-mascot.md).

## Problem

[The desktop mascot](2026-11-21-a-desktop-mascot.md) shows what Kaden is doing, but not
how the life feels about it: a mascot pack's expressions (`happy`, `pouting`, `waving`)
were never shown. The user wants the life to drive them itself. The mascot is the desktop
app's; the life runs in another process, and modules never call each other.

## Decision

- **A tool, `Expression`** (`tools/shell_files/expression.py`): one argument,
  `expression`, one of a fixed list, `EXPRESSIONS`: happy, laughing, cheering, waving,
  surprised, pouting, embarrassed, sad. Read-only and deferred (loaded with ToolSearch
  when wanted); a call only answers. Its description says it is for a moment that calls
  for it, and that nothing shows without a character. It runs unasked
  (`ShellFilesTools.confined`): it touches nothing, and a permission card would make the
  mascot ask instead. Every agent whose frontend shows expressions has it; the mascot shows the life's and the chats',
  not a sub-session's.
- **The desktop follows its calls without knowing it by name:** `ToolSpec.shown_in =
  "expression"` marks such a tool; it is offered only to a frontend that shows
  expressions (`FrontendInfo.shows`: the desktop app, and the life's process, told by
  the app with `--shows`), and the runtime names such tools to frontends as it names
  titles and icons (`RuntimeSnapshot.shown_tools`, `ToolTitles.shown`; see
  [add-ons](../proposed/2026-11-30-add-ons.md)). On a `ToolStarted` of
  one, the window shows the call's `expression` on the mascot for a few seconds
  (`Mascot.express`, `EXPRESS_S` 4 s): the chats' through the window's controller
  (`MainWindow._mascot_heard`), the life's through `Life.take_shown` (each call with its display).
- **A pack has any of the list.** One it lacks shows nothing; a pack's own pictures
  outside the list are never asked for.

## Alternatives considered

- **The pack's own list, kept current by the desktop** (as the window's screen is,
  [Spectator watches Kaden's screen](2026-11-30-spectator-watches-kadens-screen.md)). Any
  custom expression would work, but each pack change would change the tool's description
  and its prompt; a fixed list is the same for every pack made to it, and was the one
  chosen.
- **Expressions inferred from what it says** (a happy word, a happy face). No tool, but
  a guess at the life's mood by someone else, which its own choice beats.
- **Markup in its reply** (`[happy]`). No contract change, but the text the user reads
  and the archive carry it.
- **Offered to the life only.** The Tools do not know which conversation has a life;
  deferred, the tool costs the chats one name in their prompt.

## Consequences

- The life can wave, laugh or pout on the user's desktop, and the desktop knows no tool
  by name (`tests/test_tools_expression.py`, `tests/test_life.py`,
  `tests/test_desktop_window.py`, `tests/test_call_descriptions.py`).
- A call shows as a step in the conversation, as any tool's does.
- The contract carries displays in general (`ToolSpec.shown_in`, `FrontendInfo.shows`,
  `RuntimeSnapshot.shown_tools`, `ToolTitles.shown`), of which expressions are one.
- A pack made for a custom expression cannot have it shown; the list grows in code.
