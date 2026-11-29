# Agent Note: The agent owns its working state

Status: implemented — what the Ambient agent keeps to work by (its watches, memory notes, plan, scripts) the user reads and asks it to change; the user removes what concerns them and keeps their own side

## Problem

The desktop let the user act directly on what the Ambient agent keeps: a stop button on
each of its watches, Add and Edit on its memory notes, and buttons on module panels were
proposed. Each change happened outside the agent's turns. A stopped watch, a rewritten
note, an unfollowed channel: the agent goes on believing what it last knew, or acts on a
"memory" it never formed, and cannot tell. The user put it plainly: if they do things with
Ahri's tools, it will just confuse her.

## Decision

- **The agent's working state is its own:** its watches, its memory notes, its plan (no
  frontend edits it; `RuntimeAPI.set_plan` stays for programs driving a runtime), its
  scripts and skills. The user sees all of it (the Tools pane lists its watches, its
  settings' Memory page its notes, Files its folder) and changes it by telling the agent.
  - The watches list has no stop button ([watches the user
    sees](2026-11-29-watches-the-user-sees.md)).
  - Its Memory page (`MemoryDialog(its_own=True)`) has no Add, and Open shows a note
    read-only (`NoteDialog(read_only=True)`), under `ITS_MEMORY_HINT`.
  - The watches list is read-only in the user's chats too: the same rule for any agent.
  - Module panels have no buttons ([panel buttons](../rejected/2026-11-29-panel-buttons.md)).
- **What concerns the user stays theirs to remove:** a memory note can be deleted from its
  Memory page without asking it, since what it knows about them is theirs to take back.
  It no longer recalls the note; the messages it came from stay in its conversation.
- **The user's own side stays theirs:** its name and who it is (their words for it, in its
  settings), and their computer (Files opens its folder; Kaden adds no lock).
- The user's own chats keep their Memory window as it was: there the notes are Kaden's
  memory of the user's own conversations, which the user edits as in Claude.

## Alternatives considered

- **Direct edits that tell the agent afterwards** (the watch stop button left a notice
  for its next turn). It learns of the change, but after the fact and as something done
  to it; a note rewritten for it would still be a memory it never formed.
- **Everything read-only, deletion included.** Consistent, but the user could not take
  back something private without the agent's help.
- **No rule, a choice per control.** Each control looked harmless alone; together they
  made the agent's picture of its own state unreliable.

## Consequences

- To change what the agent keeps costs a message, and in Ambient a turn of its own time.
- The agent's picture of its watches, notes and plan matches what is there, except for a
  note the user deleted, which it no longer recalls.
- A runaway watch is still ended at 20 firings an hour, without the user.
