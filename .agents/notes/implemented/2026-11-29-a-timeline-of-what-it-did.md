# Agent Note: A timeline of what it did

Status: implemented — in Continuous's view, the life's own steps are timeline rows, each with its time on the left and an icon its tool declares

## Problem

Continuous's view is divided by day and each step said when it happened ([Continuous as a
day](2026-11-29-continuous-as-a-day.md)), but its steps still looked like a work chat's:
muted lines with a chevron, the time at the end. What the life did and what the user and
it said looked alike, so its own life did not read as its own. The user asked for "Ahri's
work timeline", which the earlier note had narrowed to times and dividers.

## Decision

- **Tools declare an icon**, as they declare a title: `ToolSpec.icon`, one of
  `api.TOOL_ICONS` (message, video, write, read, web, memory, command, screen), which no
  model sees. The runtime passes them to frontends with the titles
  (`RuntimeSnapshot.tool_icons`, `ToolTitles.icons`), said again when either changes; a
  child's travel over the channel the same way (`remote`). Kaden's own tools declare
  theirs: Bilibili messages, follows and login "message", its videos, danmaku, comments,
  frames and feed "video", Write, Edit and NotebookEdit "write", Read, Glob and Grep
  "read", WebFetch and WebSearch "web", Memory's tools "memory", Bash "command", the
  screen "screen". `theme.icon` draws each as a line icon in the theme's colours.
- **Timeline rows in the life's view.** A step is always shown in a group, alone too, so
  the group's row is its place on the timeline: a `StepGroup` with `timed` begins with a
  time in a fixed column on the left (`messages.WHEN_WIDTH`) and a `RailMark`, a thin line
  through the row with, on it, the icon of a step's tool in a small disc, else a dot. Both
  are the step its title names: the one under way, else its last. Opened, its steps are as
  in a chat, with no time or mark of their own, and open as before, from the keyboard too.
  A failed step says so after the words. The mark's drawn icon is kept until the theme's
  colour changes. The user's messages and the life's replies stay as they are, so its
  doings and its words to the user stand apart. The work chats' steps are as before.

## Alternatives considered

- **Icons picked by the frontend from tool names.** No new field, but a frontend would
  have to know every module's tools; a tool server's never would.
- **Emoji for icons.** Easy, but they do not follow the theme's colours and look different
  on every platform.
- **A separate timeline pane.** The same events twice, and a second list to keep in step.
- **One continuous line behind the transcript.** Joins the rows into a single rail, but
  drawn by the transcript behind items it does not lay out; each row's own segment, broken
  by the spacing between items, was enough to read as a timeline.

## Consequences

- The life's doings read as a list of things it did at times, apart from its talk.
- A tool server's tools have no icon unless the server's module declares one: they get
  the dot.
- The rail's line shows only within each row: the rows read as a column of marks rather
  than one line.
