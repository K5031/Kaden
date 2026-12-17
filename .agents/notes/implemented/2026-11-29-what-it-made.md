# Agent Note: What it made

Status: implemented — a Made pane beside Continuous's conversation shows the files the life made; its memory notes are a page of its settings

## Problem

A life comes to have things of its own: Ahri keeps a journal, writes a little book one
piece at a time, made a game, and saved its favourite colour and bird in its memory. The
user saw them only by asking it, which costs a turn and interrupts its time, or through
**Files**, which opens its folder as raw files in the file manager. Nothing in its view
showed that it has things of its own, which is what makes it read as someone rather than a chat.

## Decision

- **A Made pane** (`desktop.made.MadePanel`) beside the life's conversation, under
  the header, opened and closed by a **Made** button next to Files, as an app's
  artifacts pane; it is not shown in the work chats, and leaving the life's view closes it. It sits in the main area's row
  with the conversation, not in the window's splitter, so the window's buttons keep their
  corner and the sidebar's sizing is untouched.
- **Its files:** the ordinary files in its folder (`Life.home`), nested ones too, newest
  first, at most 30 (`MADE_MAX`), read in a thread (`read_made`): each by its title (a
  Markdown or text file's first heading, else its path in the folder), with how long ago
  it changed; hidden files and folders, pipes and devices are left out. A click that
  begins and ends on it, or Return, Enter or Space, opens it in the user's own app; its
  tooltip is its path.
- **Its memory, in its settings:** a **Memory** page in Settings' Ambient group (the
  [one Settings window](2026-12-17-one-settings-window.md); the chats' `MemoryDialog` on its runtime), to read and delete its notes; read
  each time the page is shown.
- **Rows, not a list** (`PaneRow`), in one scrolling column: a square picture, the name,
  and a quieter line under it (when the file changed); a soft highlight under the pointer
  or the keyboard's focus, no selection bar. A picture's picture is its own thumbnail, decoded at that size
  (`QImageReader.setScaledSize`, never whole) and cut square from its middle in the
  reading thread; another file has an icon of its kind (`theme.icon`: "write" for
  Markdown and text, "web" for a page, "read" for the rest). A
  refresh keeps the scroll position and the keyboard's place.
- **Fresh:** read when the panel opens and again when the life's turn ends while it is
  open. Opened while the life wakes, it shows and is read once the life is up.

## Alternatives considered

- **Files alone.** The raw folder, in another app, says nothing of which files are its
  writing and which are scratch.
- **Asking it.** A turn each time, and its time interrupted.
- **Its Bilibili channels by calling its tools from the app.** Against "modules never
  call each other" for a frontend; modules show them as panels, in a pane of their own
  ([panels a Tools module declares](2026-11-27-panels-tools-modules-declare.md)).
- **A list widget with icons** (`QListWidget`, `setIconSize`, a delegate for two lines).
  One widget, but a delegate paints every line by hand and the look stays a list's: the
  first version was one, and read as a file browser.
- **The panel in the window's splitter**, beside the main area. Took the window's
  top-right corner from its buttons, and the window's zoom keeps the splitter to two panes.

- **Its notes in the pane** (the first version, a "Keeps in mind" section under its
  files). Notes are working knowledge, not things it made: beside its files the pane read
  as a mix of artifacts and memory, and only the settings page lets the user correct one.

## Consequences

- The life's view shows what it made, at the cost of a panel's width
  while open.
- A folder with many files shows only its 30 newest.
- Its notes take two clicks (the gear, then Memory) instead of one.
