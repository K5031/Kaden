# Progress

How the agent's work shows while and after it is done: each step as a sentence the model
writes, folded into groups; in Continuous's view, the life's steps as a timeline; and a
pane of the files the life made. Related:
[asking the user](asking-the-user.md),
[continuous](continuous.md#one-kaden-that-lives-continuously),
[Continuous as a day](continuous.md#continuous-as-a-day).

## Step descriptions

Status: implemented — a tool call can carry a plain-language sentence the model writes, shown in place of the tool and its input

### Problem

Frontends showed a tool call as its name and raw arguments (`shell · curl -sL -m 20 …`,
`remember {"text": "…"}`). That means nothing to a non-technical user, and a permission
prompt they cannot read gets clicked away. Claude Code shows a short line per step instead.

### Decision

- A call carries its sentence in an optional argument, `api.DESCRIPTION_ARG`
  (`"step_summary"`), which the tools that want one declare in their own schema: see
  [tools declare their own step summary](tools.md#tools-declare-their-own-step-summary).
  Events, snapshots and the transcript keep it, so frontends show it live and in history.
- Frontends show the description as the step's title and a permission prompt's headline,
  with the exact input below it or in a tooltip (`frontends.common.call_parts`). Once a
  step succeeds its first word is put in the past tense ("Searched the web for …",
  `frontends.common.past_tense`) when it is a verb in Kaden's list; other sentences, and
  failed or refused steps, stay as the model wrote them. Without
  one they show the tool name and its input. No frontend knows any tool by name.
- Steps fold into groups. A run of steps, with the thinking before and between them, shows
  as one closed line until clicked: the latest unfinished step's description and state
  while any runs, then the one step's description, or "N steps" with what went wrong
  ("4 steps · 1 failed"), one rule in `frontends.common.group_title`. Reply text,
  notices and user messages end a group; thinking after a run's last step stays outside
  until a step follows it, so a reply's thinking is never folded away. The desktop app
  derives groups from its items (`viewmodel.step_segments`).
- The automatic permission review leaves the description out of what it judges: the model
  could describe `rm -rf ~/photos` as "tidy up a few files".

### Alternatives considered

- **Group lines by kind of tool** ("Ran 3 commands, read 2 files"). Says more than "5
  steps", but the frontends would have to know the tools again. The count, the failures and
  the live step's own sentence need no tool knowledge.
- **One card per step, always visible.** What shipped first: on a busy turn the cards
  outweighed the answer, and "done" on every card was noise.
- **A fixed sentence per tool in the frontends** ("Search the web for “{query}”"). Built
  first. The frontends had to know the built-in Tools module's tool names, tools from any
  other module got no sentence, and a fixed pattern says what a call touches, not why.
- **A sentence pattern declared in each ToolSpec.** Keeps frontends generic, but every
  module has to write patterns, and patterns still cannot describe complex calls; the
  shell needed a model-written description anyway.
- **A required description.** More consistent titles, but a call without one would fail
  validation and cost a retry; the fallback (name and input) is good enough.

### Consequences

- One way to show a step for every tool that declares a sentence, with a fixed phrase
  (`common.tool_sentence`) for the rest.
- About 10–20 more output tokens per call of a tool that declares it.
- Models sometimes leave it out, smaller ones more often; those steps show the tool and
  its input.
- Simple steps read wordier ("Read your notes" rather than "Read notes.md"); the exact
  input is one hover away.
- The sentence can mislead. Prompts always show the exact input under it, the docs say to
  trust the input, and the review ignores the sentence.
- The answer, not the work, fills the conversation; seeing every step takes one click, which
  matters when checking what the agent did.

## A timeline of what it did

Status: implemented — in Continuous's view, the life's own steps are timeline rows, each with its time on the left and an icon its tool declares

### Problem

Continuous's view is divided by day and each step said when it happened ([Continuous as a
day](continuous.md#continuous-as-a-day)), but its steps still looked like a work chat's:
muted lines with a chevron, the time at the end. What the life did and what the user and
it said looked alike, so its own life did not read as its own. The user asked for "Ahri's
work timeline", which the earlier note had narrowed to times and dividers.

### Decision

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

### Alternatives considered

- **Icons picked by the frontend from tool names.** No new field, but a frontend would
  have to know every module's tools; a tool server's never would.
- **Emoji for icons.** Easy, but they do not follow the theme's colours and look different
  on every platform.
- **A separate timeline pane.** The same events twice, and a second list to keep in step.
- **One continuous line behind the transcript.** Joins the rows into a single rail, but
  drawn by the transcript behind items it does not lay out; each row's own segment, broken
  by the spacing between items, was enough to read as a timeline.

### Consequences

- The life's doings read as a list of things it did at times, apart from its talk.
- A tool server's tools have no icon unless the server's module declares one: they get
  the dot.
- The rail's line shows only within each row: the rows read as a column of marks rather
  than one line.

## What it made

Status: implemented — a Made pane beside Continuous's conversation shows the files the life made; its memory notes are a page of its settings

### Problem

A life comes to have things of its own: Ahri keeps a journal, writes a little book one
piece at a time, made a game, and saved its favourite colour and bird in its memory. The
user saw them only by asking it, which costs a turn and interrupts its time, or through
**Files**, which opens its folder as raw files in the file manager. Nothing in its view
showed that it has things of its own, which is what makes it read as someone rather than a chat.

### Decision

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
  [one Settings window](desktop-app.md#one-settings-window); the chats' `MemoryDialog` on its runtime), to read and delete its notes; read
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

### Alternatives considered

- **Files alone.** The raw folder, in another app, says nothing of which files are its
  writing and which are scratch.
- **Asking it.** A turn each time, and its time interrupted.
- **Its Bilibili channels by calling its tools from the app.** Against "modules never
  call each other" for a frontend; modules show them as panels, in a pane of their own
  ([panels a Tools module declares](modules.md#panels-a-tools-module-declares)).
- **A list widget with icons** (`QListWidget`, `setIconSize`, a delegate for two lines).
  One widget, but a delegate paints every line by hand and the look stays a list's: the
  first version was one, and read as a file browser.
- **The panel in the window's splitter**, beside the main area. Took the window's
  top-right corner from its buttons, and the window's zoom keeps the splitter to two panes.
- **Its notes in the pane** (the first version, a "Keeps in mind" section under its
  files). Notes are working knowledge, not things it made: beside its files the pane read
  as a mix of artifacts and memory, and only the settings page lets the user correct one.

### Consequences

- The life's view shows what it made, at the cost of a panel's width
  while open.
- A folder with many files shows only its 30 newest.
- Its notes take two clicks (the gear, then Memory) instead of one.
