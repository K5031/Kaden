# Using Kaden

## Starting

`kaden` (or `kd`, or Kaden in your app menu) opens [Air](air.md), the box for talking with
Ambient, or the [desktop app](desktop-app.md) on your most recent conversation if you chose
it. Run while Air is open, it shows or hides the box. The command returns at once; the
app runs on its own. It
needs a display: without one, `kaden` says so and exits.

| Option | Does |
|---|---|
| `--conversation ID` | Open this conversation first (desktop app) |
| `--data-dir DIR`, `--config FILE` | Use another data folder or config file (Ambient and sub-sessions get that config too) |
| `--show-config` | Print the settings Kaden would use, then exit |
| `--headless` | Run without a screen, for [another program to drive](headless.md) |
| `--model ID`, `--maintenance-model ID` | Override the models for this run |
| `--permissions auto\|allow_workspace\|allow_read_only\|ask\|deny` | Override the [permission level](settings.md#permissions) for this run |

This page says what Kaden does; [Desktop app](desktop-app.md#using-it) lists where each
thing is in the window.

## Talking to the agent

Type a message and press Enter. While the agent works you can keep typing; your messages
are queued and delivered when it is ready. A message Kaden cannot take (the spending limit
is reached, say) goes back into the message box with its files. Its reasoning, replies and
tool calls appear in the conversation as they happen. Each step reads as a short sentence: the agent's own
where the tool asks for one, such as a command ("List the files"), else what the tool
does ("Read notes.md", or the name a tool server gives its tool), with the exact input
below it. The steps between two replies, and the agent's thinking between them, fold
into one line that shows the step under way, then the last step and any that failed
("Read main.py · 1 failed"); click it to see them all, the same step done again
right after counted on one line ("Checked memory ×2").

### Talking with Kaden

You can talk instead of typing, and hear the replies instead of reading them. The
message box has a button for each; use either alone or both:

- **The microphone button: you talk.** Kaden sends what you said once you have been
  silent for about a second, and listens again when it is done. You can type in between.
- **The speaker button: Kaden answers aloud.** It reads each reply while it is still
  being written, whether you said or typed your message. The conversation is on screen
  as usual.
- Click a button again to turn its half off; the other goes on.
- **Only words are read.** Code, tables, links and symbols stay on screen.
- **Esc stops the reading** of that reply, and Kaden listens again if the microphone is
  on. So does sending a typed message, in the message box or beside the mascot: what you
  say now comes first. You cannot talk over it: while it speaks, it does not listen.
- **It plays on your system's default sound output.** Switch it (say, from speakers to
  headphones) and the next sentence plays on the new one.
- **The agent knows its replies are read aloud**, so it answers briefly, in plain
  sentences, without emoji, kaomoji or symbols, until you turn the speaker off.
- **Speech runs on your computer.** What you say is not sent to a speech service; only
  the text goes to the model, as when you type. The first time, Kaden asks to download
  the speech models (about 830 MB) into its data folder. Each is checked against its
  known checksum; one that does not match is not kept, and you can try again.
- **In a new chat, choose its folder first**, also when you talk: until then, what you
  say is not sent and the folder menu opens.
- **Pick its voice** in **Settings → Voice**: Heart (the default), Bella,
  Nicole, Michael or Fenrir. With the natural voice installed, **Voice provider** above
  it chooses who speaks: **Kokoro** (the default), light, with the five above (on the
  CPU, so a game keeps your GPU), or **Chatterbox**, natural, with its own voice and any
  you add from a recording (on the GPU, about 5 GB of its memory). **Play** lets you
  hear one first.
- **Turning voice on waits for it to load**: a few seconds, about 13 with the natural
  voice. When you turn the microphone and the speaker both off, voice is freed again
  (about 5 GB of GPU memory with the natural voice), so the next time waits once more.
  Turn on **Settings → Voice → Load voice at start** to have it loaded in the
  background when Kaden starts instead; it then stays in memory while Kaden runs.
- **A natural voice** with an NVIDIA GPU: install the `voice-gpu` extra (see
  [Desktop app](desktop-app.md#a-natural-voice)) and choose **Chatterbox** as the voice
  provider. Kaden then hears you with Whisper, which gets more of your words right, and
  speaks with Chatterbox, in its own voice
  (**Natural**) or one copied from a recording: **Settings → Voice → Add…**,
  10 to 30 seconds of one person speaking clearly, as WAV, MP3, FLAC, OGG, Opus or M4A (as
  voice messages are saved). Kaden keeps a clean copy (the first half minute of talking,
  long pauses cut); your file is untouched. The voice takes the file's name. A recording
  in another language works too; Kaden still speaks English. **×** beside it removes a
  copied voice (your own file of the recording stays). Its models are about 4.8 GB.
- **English only** for now.

### Attaching files

Click **+** in the message box, drop files on the window or paste them, then send. A
message can be attachments only.

- **A picture** (PNG, JPEG, GIF or WebP, up to 5 MB) is shown to the model, so you can ask
  about a screenshot or a photo, and the agent is told where the file is, so it can copy or
  keep it. With a model that cannot see pictures (DeepSeek), the agent is only told that
  one was attached, and where. A pasted picture is saved to a temporary folder that is
  cleared when the computer restarts.
- **A PDF** (up to 20 MB and 600 pages) goes to Claude whole: it reads the text and sees
  every page, so tables, charts and scans work. Other providers get the text of its pages.
  Either way the agent is told where it is.
- **A Word, Excel or PowerPoint file** (.docx, .xlsx, .pptx) goes as its text: a
  document's headings, paragraphs and tables, a workbook's sheets row by row, a deck's
  slides with their notes. Formatting, pictures and charts in them are not included.
- **A text file** (up to 200 kB) goes with its content and its path, so the agent can read
  it at once and knows where it is, also when it is outside the work folder.
- **Any other file** (binary, or larger) goes by its path only; the agent opens it with
  its tools if it needs to.

Attachments are kept with the conversation and shown again when you reopen it. A picture
or a PDF adds to what every later message of that conversation costs; a PDF is charged
by the page.

The agent can also open these by itself when it comes across them, with its file tool:

- **A picture** is shown to the model, so it can look at a screenshot or a diagram in your
  project.
- **A PDF** is read as the text of its pages, all of them or a range. When the text is
  not enough (a scan, a chart, a layout), the agent can ask to look at the pages
  themselves, up to 20 at a time. That costs far more, and only Claude sees them; other
  providers get the text again.
- **A Word, Excel or PowerPoint file** is read as its text.

In the list of steps, such a result names what it returned (`[image: chart.png]`).

## Approving actions

When the agent wants to use a tool that the permission level does not allow on its own,
Kaden asks. At the Auto level it never does: what the automatic check does not allow is
refused, and the agent asks you in its reply if it needs it (see
[Permissions](settings.md#permissions)). The question starts with what the agent says the
step does ("Remove the old build folder"), followed by its exact input. That sentence is
the agent's own words: if it doesn't match the input, trust the input.

| Answer | Effect |
|---|---|
| Allow once | Runs this one call |
| Allow for this conversation | Runs this tool without asking again in this conversation, until you quit (not in the Ambient view, whose conversation never ends) |
| Always allow | Never asks about calls like it again; kept in Settings → Permissions |
| Deny | The agent is told the call was refused; ▾ beside it has **Never allow** |

The permission level is set in [Settings](settings.md#permissions).

### Plan mode

For a bigger change, have the agent plan first. Choose **Plan mode** in the permission
picker under the message box (it then reads "Plan mode"), or the agent turns it on itself.
In plan mode the agent only looks around: it reads and searches, and anything that would
change something is refused. When its plan is ready, a card above the message box shows it:

| Answer | Effect |
|---|---|
| Approve | Plan mode ends and the agent carries out the plan |
| Approve and… | The same, after setting the permission level you pick |
| Keep planning | The agent stays in plan mode and waits for you |

Or type what to change: the agent revises the plan. Turning plan mode off in the picker
approves a plan that waits. Plan mode lasts until the plan is approved, you turn it off,
or you switch conversations.

### Proposals

When the agent has an idea of its own you may not want (tidying a folder, a follow-up
message), it proposes it instead of doing it. A card shows what it would do and why,
with **Approve** and **Dismiss**. The agent carries on meanwhile. Approve runs exactly that step, without asking again, and the agent is
told the result; Dismiss tells it you said no. Proposals still open when you quit, stop the
agent or switch conversations are withdrawn.

### The plan

For a task with several steps, the agent writes a plan first and ticks the steps off as it
works: ✓ done, ◐ under way, ○ still to do, and struck through for steps it dropped. A quick
question gets no plan.

- **The checklist is part of the conversation.** It sits under the newest message while
  the agent works and is gone when the agent stops.
- **The agent finishes its plan before it stops.** If it ends a turn with steps open, Kaden
  sends it back once to do them or close them. When the turn ends, Kaden ticks off any
  step still open. A step stays open only when it waits for a reminder's time or for
  background work.

### Reminders

Ask Kaden to remind you of something, or to do something later ("remind me at 9 to call
Sam", "check the build again in ten minutes"). It gives a step of its plan a due time, and
is woken when the time comes, without a message from you. Next to the conversation's title,
**Reminder at 09:00** shows while one is waiting.

- **The conversation has to be open in Kaden** at that time. A reminder that came due
  while it was closed, or while Kaden was not running, is not sent late by itself: the
  agent sees it with your next message.
- **Stop** puts reminders off until your next message.

### Questions

When the agent needs your choice to go on (which database, which approach), it asks and
waits. A card above the message box shows each question with its choices: pick one, or
several where it says you may, and press **Send**. Or type your answer instead. The agent
carries on with your answers in the same turn.

### The wrap-up card

When the agent needs you to decide something, it ends its turn with a card above the message
box: the question, up to three buttons with its recommendation first, and sometimes a short
recap of what is done and what is not. Other answers have no card.

- Most buttons send their text as your message, as if you had typed it.
- One button may do the thing itself ("Yes, push" runs the push). Kaden runs exactly what
  the agent proposed, and the agent picks up from the result.
- Type any other answer instead, or close the card with ✕. Once you send anything, the card
  goes away, and a button that would have done something is withdrawn.
- The card comes back if you reopen the conversation before answering. After a restart a
  button that would have done something just sends its text.

## Keys

| Key | Does |
|---|---|
| Enter | Send the message; Shift+Enter starts a new line |
| Esc | Stop the agent; running tools are cancelled. While Kaden reads a reply aloud, stop the reading |
| Ctrl+N | New chat |
| Ctrl+, | Open Settings |
| Ctrl + and Ctrl −, Ctrl+0 | Make everything larger or smaller; back to normal |
| F2, Delete | Rename or delete the conversation selected in the list |
| F1 | Open this documentation |
| Ctrl+Q | Quit |

A message that is only a [skill](concepts.md#skills)'s name after a slash, such as
`/consolidate-memory`, runs that skill.

## Conversations and memory

The sidebar lists your conversations, grouped by folder; **☰ → View → Show archived
conversations** includes archived ones. A new chat is listed once you send its first
message, and is not kept if you leave it before. Click one to open it. Right-click one to
rename it, archive it to hide it, delete it for good, or **Continue in a new
conversation**, which starts a new one from where that one left off. Deleting asks first
and cannot be undone; deleting the open conversation opens a new chat in its place. You
can only switch conversations while the agent is not working. See
[Deleting](concepts.md#deleting) for what deletion does and does not reach.

**Settings → Memory** shows long-term memory: About you and the notes Kaden keeps across
conversations (see [Memory](concepts.md#memory)). Kaden writes them after each answer, and
the agent saves, reads or deletes one when it needs to, which shows as a step. You can add,
edit or delete notes yourself; About you can be emptied but not deleted. Deleting a note
does not delete the messages it came from.

## Folders

Each conversation works in one folder: its commands run there and its files are read and
written there. A new chat asks for its folder before its first message: pick a recent one
or choose another (see [Using it](desktop-app.md#using-it)). The conversation keeps that
folder when you come back to it; hover its title to see it. **Continue in a new
conversation** keeps the earlier conversation's folder.

## The web

The agent can search the web and read web pages, for anything recent or that it is not
sure of. It links the pages its answer relies on.

With Claude as the AI provider, searches run on Anthropic's side: reliable, with the
sources listed under the answer. Each search costs about 1 cent on your Anthropic account,
plus the tokens of the pages it reads, and counts toward your spending limit. If web search
is switched off for your Anthropic account, Kaden uses its own. With other providers,
Kaden's own search goes to DuckDuckGo and other search engines. Pages are fetched from the
sites themselves. Anything the agent has
read can end up in a search or an address, so keep secrets out of what you share with it.
It reads public pages only, not pages on your computer or your local network. Some sites
refuse programs that read them (Kaden says so and looks elsewhere), and search engines
sometimes turn searches away for a while; Kaden tries a search again before it gives up.

### Bilibili

The agent can watch Bilibili videos the way a visitor does, without logging in: a video's
details and its subtitles (where they are open to visitors), its danmaku at their moments,
its top comments, and pictures of it at moments it picks (where ffmpeg is installed). Give
it a BV id or a link, b23.tv ones too. It finds videos through web search: Bilibili's own
search turns programs away.

It can also have an account of its own, for example the Ambient agent:

1. Make the account yourself on Bilibili (it needs a phone number), and switch the
   Bilibili app on your phone to it.
2. Ask the agent to log in ("log into your Bilibili"). A QR code appears in the step's
   card: scan it with the app and confirm. No password goes through Kaden; the login is
   kept in your system keychain, for that agent's Kaden only (the Ambient agent's account is not
   your chats').
3. Logged in, it can follow and unfollow channels, list what it follows, and read the new
   videos from them, or watch them: from then on, whenever they post, it is told (a burst
   together, a few minutes after the first), also after Kaden restarts, until it stops
   watching. A channel it just followed brings no old uploads with it: only what is
   posted from then on is new.

Logged in, it can also send private messages, to an account by its UID or a link to its
space page, and read the messages people send it. A message it sends is its last word for
that turn: it writes nothing after it, so a reply on Bilibili is not repeated in Kaden. Its inbox is watched for it: while a
conversation is going (a message either way in the last five minutes) it gets a new
message within about 5 seconds, otherwise within 30. Whose messages wake it is a
setting, **Woken by Bilibili messages** (Settings → Tools, of your chats or of
Ambient): from accounts it follows (the default), from anyone, or from no one. The rest
wait unread until it reads its messages, and it is told how many are waiting. What was
in the inbox before its first look is not news: the first look shows the latest few, and
counts the rest as read. A new
follow counts within ten minutes. To talk with the Ambient agent from the
Bilibili app, tell it your UID (on your profile page) and write to its account; follow it
from yours, or Bilibili may hold its messages back until you reply. Messages to it count
as its own time: on a day its own time is spent, they reach it the next day (your
messages in the app always reach it).

Ask it to log out to forget the login. It still cannot comment, like or post. Others can
see whom an account follows, and Bilibili may restrict an account that looks automated.

## Looking at your screen

Ask the agent to look at your screen ("what does this error on my screen mean?") and it
takes a screenshot of your screen and sees it, also when you talk to it.

- **It asks first**, like any action outside the work folder. At the permission level
  Auto it looks when your message asks for it, and otherwise does not.
- **With more than one screen, it sees the one Kaden's window is on** (or was last on,
  while the window is closed). To let it see every screen, set **Screenshots show** to
  **Every screen** in Settings → Tools, of your chats or of Ambient (it applies
  after a restart). A Kaden that never had its window open sees every screen. On macOS
  it sees the main display only, whichever setting.
- **Everything on that screen is sent to the model**: close what you do not want it to
  see.
- **It only looks.** It cannot click or type on your desktop.
- **On Linux** it asks your desktop for the picture (GNOME, KDE and others, through the
  desktop portal); your desktop may ask you to allow it. Without a portal the agent does
  not have this tool.
- **On macOS** Kaden needs the Screen Recording permission (System Settings → Privacy &
  Security → Screen Recording, for Kaden or the terminal you started it from). Without it
  the agent says so instead of looking.

A screenshot costs about as much as a page of text each time, and stays in the
conversation like an attached picture.

### Letting Ambient watch your screen

In Ambient you can let them watch your screen while you use the computer, and say
something when they want to, as someone beside you would. The screen button next to
their name turns it on and off at once, and is lit while they can see; the same switch
is **Spectator** in their settings. It is off until you turn it on, and they are
told each time you turn it on or off.

- **It looks every 5 seconds** and only acts when the screen changed and then settled,
  not while a video plays or a page scrolls. An unchanged screen costs no model calls.
  **Spectator looks every** in their settings changes how often, down to 2 seconds
  (it applies after they restart: **Restart now** in their settings).
- **They decide what to say.** Each settled change wakes them with the picture, and they
  say something or stay quiet, as someone beside you would. A screen that changes while
  they are thinking waits for them, so they get at most one each time they think.
  **Spectator waits after each screen** in their settings adds a wait after each one
  (none by default). If their own model cannot see pictures, nothing wakes them.
- **You see what they were shown.** Each screen appears in their view as "Shown at
  12:03" with the picture.
- **Only the newest screen stays a picture** in what they think with; the ones before
  are a line each, and what they said about them stays.
- **Each screen they are shown counts toward their daily amount**, about 2 to 3 cents on
  Sonnet 5.5 (a cheaper model for their own time costs less). A picture on its way when you turn it
  off never reaches them.
- **With more than one screen, they watch the one Kaden's window is on.** Move the
  window to another screen and they watch that one from then on. The other screens are
  never sent.
- **Everything on that screen is sent to the AI provider**, Kaden's own window included.
  Turn it off before you open something private.
- On Linux it uses the same desktop portal as the screenshot tool.

## More tools (MCP)

Tool servers give Kaden more tools: GitHub, a database, your calendar, and many more.
They use MCP, the Model Context Protocol, which most AI apps support; servers are listed on
their makers' sites and at github.com/modelcontextprotocol/servers.

To add one, open **Settings → Tool servers** and give it:

- a **name**, such as `github`; its tools appear as `mcp__github__…`;
- a **command** to start it (`npx -y @modelcontextprotocol/server-github`) or its **URL**;
- any **variables** it needs, one per line as `NAME=value`, such as an access token. Values
  are kept in your system's keychain, never in a file; leave a value empty to keep it.

When your servers offer many tools, the agent sees them by name and loads the ones it
needs as it goes, so that they do not make every request larger.

Servers start with the next start of Kaden: press **Restart now**. A server that fails to
start is left out; the others still work.

A tool server is someone else's program running with your permissions, so add only ones
you trust. Kaden treats each of its actions as reaching outside the work folder: it checks
or asks before it runs (see [Permissions](settings.md#permissions)).

## Long-running tools

A tool that takes longer than about 10 seconds moves to the background: the agent can keep
working, and the result arrives in the conversation when it finishes. A shell command runs
until it ends (at most 10 minutes) unless the agent starts it in the background. Each running tool
has a card with **Cancel**.

### Watches of its own

The agent can watch something with a command it writes itself (the `Monitor` tool, as in
Claude Code): a script in its folder that checks a feed, a page or a price, and prints a
line only when there is something new. The command keeps running in the background, in
the work folder and in the same sandbox as its shell commands where there is one, and each line it prints
wakes the agent with that line. What counts as new is up to the script, so a page that
changes on every load does not wake it.

- Lines printed close together come as one message, cut at 4,000 characters; lines
  printed while the agent is busy come with the next.
- A watch that fires more than 20 times in an hour is stopped, and the agent is told to
  tighten its filter.
- The command exiting ends the watch, with its exit code. The agent ends one itself with
  `TaskStop`; it is reminded which are running once the start of one has been compacted
  away.
- Watches start again when Kaden does: the command runs anew.
- **Tools** in the title bar lists the conversation's watches: what each watches, and how
  often it fired since Kaden started and when last. To stop one, ask the agent. A watch
  that comes with a tool, such as Bilibili's inbox, ends when you log that tool out.

## Quitting

Closing the window keeps Kaden running in the system tray, so Ambient, reminders and
background work go on; click its icon there to open the window again. **Quit** (in ☰,
your name's menu or the tray icon's), or Ctrl+Q, quits: tools still running are
cancelled, and your conversations are saved and can be continued later. On a desktop
without a system tray, closing the window quits.

When Kaden, or the Ambient agent, waits on your answer (a permission, a question) while the
window is not in front, a desktop notification says so ("Ahri needs your answer: …");
clicking it opens the window where the question is. The Ambient agent does not wait long: a
question left unanswered for 3 minutes closes by itself, the action is not taken, and they
go on, so they can still answer you elsewhere (on Bilibili, say) and ask you there.

## Backups

While the desktop app runs, it backs up your chats and Ambient once a day, into
`~/.kaden/backups/`, one folder per day (`2026-11-25`), laid out like `~/.kaden`. It keeps
the last 7 days, one backup for each of the 4 weeks and 6 months before that, and deletes
the rest. The speech models are not backed up; they can be downloaded again. If a backup
fails, a notice in the chat says why.

The backups are on the same disk as Kaden. To keep them safe from the disk failing, copy
`~/.kaden/backups` somewhere else now and then.

To restore from a backup:

1. Quit Kaden (**Quit**, not only closing the window).
2. Put back what you want from the backup folder: its `life` folder for Ambient, or
   its files for your chats.
3. Next to each database you put back (`memory-files.db`, `memory.db`), delete its
   `-wal` and `-shm` files if there are any: they belong to the database you replaced.

For example, to put Ambient back as it was on 25 November:

```bash
rm -rf ~/.kaden/life
cp -a ~/.kaden/backups/2026-11-25/life ~/.kaden/life
```
