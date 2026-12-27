# The board

The board is a window the life (Ahri) opens on the user's desktop and writes on,
Markdown with math and code, filling in as it writes, and closes when done. An add-on,
as it needs Qt's web engine. Related:
[add-ons](modules.md#add-ons),
[the life's expressions](the-life.md#the-lifes-expressions),
[a desktop mascot](mascot.md#a-desktop-mascot).

## The life writes on a board

Status: implemented — the life opens a board on the user's desktop and writes on it, Markdown with math and code, filling in as it writes, and closes it; an add-on, as it needs Qt's web engine

### Problem

Explaining something mathematical in a chat or a speech bubble is poor: a derivation
needs its formulas set out, and the mascot's bubble and voice carry only words. The user
wanted the life (Ahri) to pull up a window and write on it, as a teacher at a board, and
to close it when done. Formulas must look as in any AI app today, which Qt's own text
widgets (no TeX) cannot do.

### Decision

- **A tool, `Board`**, of the built-in Tools, beside `Expression`: `text` (Markdown, with
  math as `$…$` in a line and `$$…$$` on lines of its own, code in fenced blocks naming
  their language) shows on the board, replacing what it showed; `close: true` takes the
  board away. Writing more is writing it all again: the board is never half of two
  calls, and the agent always knows what it shows. Read-only and deferred, like
  `Expression`; a call only answers.
- **Only where it shows, only for a life:** `shown_in="board"`, `life_only=True`. The
  desktop shows `board` only once Qt's web engine loaded at start, and tells the life's
  process so (`--shows`); a chat never gets it.
- **The desktop follows the calls**, as it follows expressions: the life's process sends
  each tool call, and the desktop, knowing a tool by its display (`ToolTitles.shown`), not
  its name, opens the board window with the call's text or closes it
  (`Life.take_shown`: display and arguments).
- **It fills in as it is written**: the life's process passes on a Board call as its
  arguments stream (`Life._streamed`, the text so far read from the unfinished JSON with
  jiter's partial mode; only a board call's arguments are kept), each newer text in place
  of the last. The window replaces the page's text in place by a script (`kadenShow`: no
  reload, KaTeX kept, the end followed), at most every `RENDER_INTERVAL_MS` as a
  streaming reply is; the finished call at once, where the reader is. A formula shows as
  its source until its closing `$` comes. A call refused or stopped while written gives
  back what the board showed, or closes a board that showed nothing finished
  (`BoardWindow.withdraw`).
- **The window**: a normal window, "{name}'s board", that the user may move, resize or
  close (not told to the agent). Brought forward when it opens or a call finishes, not
  at each piece; closed by the user while Ahri writes, it stays closed until a call
  finishes. Its web view is made when it first shows and freed when it closes. Not kept
  over a restart. It follows the app's theme, drawn again when it changes. A page that
  did not load is drawn whole from then on. Links show as their words and pictures as
  their description: the board is not a browser.
- **Rendering**: the Markdown becomes HTML in Python (`markdown-it-py` with
  `mdit-py-plugins`' dollar math, in the `desktop` extra: small, pure Python, testable),
  each formula left as its escaped TeX in an element; in the window, a `QWebEngineView`
  renders the page, and KaTeX (bundled as files with Kaden, MIT; no network) typesets the
  formulas. A code block naming its language gets the chat's syntax colours
  (`syntax.spans`, Pygments).
- **Drawn on the CPU** (`board.load_engine`): Qt Quick's software renderer
  (`QQuickWindow.setGraphicsApi(Software)`; only the board uses Qt Quick) and Chromium
  without its GPU (`--disable-gpu`, added to the user's own `QTWEBENGINE_CHROMIUM_FLAGS`).
  The GPU driver (Mesa's) crashed drawing the board in Qt Quick's renderer; a page of text
  and formulas needs no GPU.
- **Loaded before the app**: Qt's web engine must be imported before the QApplication is
  made, with OpenGL contexts shared; `board.load_engine` does so at start when it is
  installed. One that does not load (a system library missing) leaves the app starting
  without a board (`board.loaded`), rather than not starting.
- **The add-on** (`board`: `pyside6-webengine`) with its row, **Board**, on the life's
  Tools page.

### Alternatives considered

- **Qt's own text (QTextBrowser) with formulas as pictures** (matplotlib's mathtext, or
  LaTeX run to images). No web engine, but mathtext covers a subset of TeX and looks
  unlike what the user knows from AI apps, and real LaTeX is a large install of its own.
- **Markdown in the page** (a JavaScript Markdown library beside KaTeX). No Python
  dependency, but the splitting of math from Markdown, the part that goes wrong, would be
  untested JavaScript.
- **A web engine always installed.** About 120 MB for a feature only a life uses.
- **Appending to the board.** Fewer tokens for a long explanation, but the agent would
  have to keep what is shown in mind, and a call lost (the window closed by the user)
  would leave half of it.
- **The board in the mascot's bubble.** One window fewer, but a bubble is for a line, and
  math wants room.
- **The GPU, as Qt draws by default.** Smoother on a long board, but a driver bug brings
  the whole app down with it.

### Consequences

- With the add-on, Ahri has `Board`: a call opens a window with typeset math and coloured
  code, filling in as she writes; another replaces it; `close` closes it. Without it, in
  a chat, or to a program driving Kaden that declares no `board` display, the tool is not
  offered (`tests/test_board.py`,
  `tests/test_tools_board.py`, `tests/test_life.py`, `tests/test_desktop_window.py`).
- Chromium's memory while the board is open, and none once closed.
- KaTeX does not cover all of LaTeX; what it cannot typeset shows as its source, in red.
- Math is only between dollar signs that touch it (`$a + b$`, so "costs $5 and $10"
  stays text); `\(…\)` and `\[…\]`, which models also write, show as plain text, so the
  tool says to use dollars.
- The page's whole HTML is made again at each paced update, on the GUI thread: fine at a
  board's size.
