# Agent Note: The life's expressions

Status: proposed — the life can make its desktop mascot show an expression, with what it says or on its own

Related: [a desktop mascot](../implemented/2026-11-21-a-desktop-mascot.md).

## Problem

[The desktop mascot](../implemented/2026-11-21-a-desktop-mascot.md) shows what Kaden is
doing, but not how the life feels about it: a mascot pack's expressions (`happy`,
`pouting`, `waving`) are never shown. The user wants the life to drive them itself. The
mascot is the desktop app's; the life runs in another process, and modules never call
each other.

## Proposal

- **A tool of the life's** to show an expression for a few seconds (`Mascot.express`),
  with what it says or on its own.
- **The desktop follows its calls without knowing the tool by name:** a `ToolSpec`
  declares it shows an expression (a field the snapshot carries, as it carries
  `tool_titles` and `tool_icons`), and the call's `expression` argument names the picture.
  An expression the pack lacks shows nothing.
- **Which expressions there are** is the pack's, which the life's Tools do not see. One
  of: a fixed list of common expressions the tool offers, a pack having any of them; or
  the list kept current by the desktop, as the window's screen is ([Spectator watches
  Kaden's screen](../implemented/2026-11-30-spectator-watches-kadens-screen.md)).

## Alternatives considered

- **Expressions inferred from what it says** (a happy word, a happy face). No tool, but
  a guess at the life's mood by someone else, which its own choice beats.
- **Markup in its reply** (`[happy]`). No contract change, but the text the user reads
  and the archive carry it.

## Acceptance criteria

- A call of the tool shows that expression on the mascot, and the state again after.
- The desktop knows no tool by name.

## Risks

- The life may overuse it; its description says it is for a moment that calls for it.
