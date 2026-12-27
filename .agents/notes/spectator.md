# Spectator

What the life (Continuous) takes in of the world beside the user's words: their screen
while they let it (Spectator, `ScreenWatch`), Bilibili videos as a viewer does, and a
Bilibili account of its own that it follows channels and messages people with. Related:
[seeing the screen](platforms.md#seeing-the-screen),
[standing watches](watches.md#standing-watches),
[Continuous](continuous.md#one-kaden-that-lives-continuously),
[the life judges the screen itself](the-life.md#the-life-judges-the-screen-itself),
[the agent owns its working state](continuous.md#the-agent-owns-its-working-state),
[panel buttons](modules.md#panel-buttons),
[desktop control](platforms.md#desktop-control),
[tool settings](tools.md#tool-settings).

## Watching the user's screen

Status: implemented — while the user lets it, the life watches their screen: a cheap change filter, then a wake with the picture

### Problem

The user wants the life to be there while they use the computer: see what they are doing
(a game, a video, code) and say something when it has something to say, as a friend
sitting beside them would. The `screenshot` tool looks only when asked, and nothing that
wakes the life tells it what the user is doing.

Two earlier choices have to hold:

- [Continuous](continuous.md#one-kaden-that-lives-continuously) declined the life seeing the user's
  chats: it would feel watched.
- What the user is doing does not come with a wake (the todo's "following more kinds of
  things").

Both are about the life learning what the user does without the user choosing it.
Spectator is the user choosing it: a switch of theirs, off by default, and while it is
off nothing about the screen reaches the life.

### Decision

#### Two layers

1. **Change filter** (`ScreenWatch`, `kaden.tools.shell_files.spectator`): a capture
   every `LOOK_S` (5 s; the user's **Spectator looks every**, `spectator_every`, a number
   of at least 2 s), cut to the screen Kaden's window is on ([Spectator watches Kaden's
   screen](#spectator-watches-kadens-screen)), shrunk to a 64 × 36
   greyscale thumbnail (Pillow), compared with
   the thumbnail of the last outcome it gave: the mean difference of pixels, 0–1. Above
   `CHANGE` (0.08) it looks once more and gives an outcome only if that look is within
   `CHANGE` of it (a settled screen, not a scroll or a video in motion). Comparing with
   the last outcome, not the last look, lets slow change add up. Once an outcome is
   delivered it looks again after the user's **Spectator waits after each screen**
   (`spectator_gap`, 0 by default). A failed capture (a locked screen, say) gives
   nothing, and it keeps looking. What it gave becomes the comparison only in
   `ToolOutput.confirm`, so an outcome never delivered is given again. One look runs at
   a time: a second call (the agent's own, beside the kept watch) is refused for good.
2. **The life**: each outcome fires the watch, waking the life as its own time, within
   its daily amount, by `[Watch w4, ScreenWatch] The user's screen now.` and the line
   `spectator.SAY` (they see it too: comment, don't describe, or say nothing), with the
   picture as a JPEG of at most 1568 px on the long edge. It decides whether to say anything, and
   only the newest screen stays a picture in what it thinks with: see [the life judges the
   screen itself](the-life.md#the-life-judges-the-screen-itself).

#### The contract

- **Pictures in firings:** a watch outcome's attachments go into its notice as pictures.
  A watch that ends before its outcome is delivered drops it, whether or not the tool
  gave a `release`: turning the switch off drops a picture still on its way.
- **`ModelInfo.sees_images`**: False where a Core sends pictures as a line of text
  (`openai_compat` profiles with `images=False`, DeepSeek's); an outcome with pictures
  that would wake a life as its own time on a model that cannot see them does not wake
  it. Any other outcome comes in as always, its pictures as text where they cannot be
  seen.
- **Quick switches:** a "boolean" `ToolSetting` with an `icon` (`ToolSetting.quick`).
  `update_settings` saves it as any tool setting, then hands the value to every Tools
  module (`Tools.apply_setting`, which ignores names it did not declare) and reads the
  standing watches again (`_keep_standing_soon`), so a watch starts or ends without a
  restart or a turn. What the Tools have is what their factory was given, config.toml's
  options included (`ModuleState.tools_given`). A life is told at its next turn, which
  this does not start: `[The user turned off Spectator]`. A "screen" setting applies at
  once too ([Spectator watches Kaden's screen](#spectator-watches-kadens-screen));
  other tool settings apply at the next start. `RuntimeAPI` gains nothing: a program driving Kaden sees a new field
  only.

#### The built-in module

- The setting **Spectator** (`spectator`, quick, `screen` icon, off by default).
  While it is on and there is a way to capture, the module offers `ScreenWatch`
  (`ToolSpec.watch`, read-only, deferred, titled "Spectator") and names it among its
  standing watches (not `as_user`). Standing watches are kept only on a conversation with
  a life, so only the life watches.
- Its description says that pictures of the screen Kaden's window is on, the window
  included, go to the provider each time it changes and settles, and that each screen
  shown counts toward the daily amount.

#### The desktop

- Each picture the life was shown appears in its timeline as "Shown at 12:03" with the
  picture (`ShownItem`, for any note of Kaden's that carries pictures). A firing is
  otherwise the runtime's word to the life, hidden in its view; a picture of the user's
  screen is theirs to see leave.
- A button per quick switch in the life's view header, after Files, Made and Tools: the
  switch's icon, accented while on; its tooltip says the title, on or off, and the
  description. A click applies it at once. The same setting shows in the life's settings.
- The frontend knows quick switches, not this setting: it draws any.
- It is the user's switch, not the life's: no tool changes it.

### Alternatives considered

- **The life takes screenshots when it likes** (the existing tool). No new code, but it
  would need a timer to look, which Continuous declined, and could not know a change
  happened.
- **Fixed interval firings** (a picture every 10 minutes). Pays a wake for every
  unchanged screen, and wakes it because time passed.
- **A smaller model judging each change first** (the first build). Cheaper on a busy
  screen, but another mind chose what the life noticed: see [the life judges the screen
  itself](the-life.md#the-life-judges-the-screen-itself).
- **How often as a choice** (2, 5, 15 or 60 s): no number type needed, but the user
  wanted any value; a number with a floor gives that and keeps captures from running
  back to back.
- **Looking as fast as captures come back.** Keeps a core busy decoding full-screen PNGs,
  and two looks a fraction of a second apart look "settled" mid-scroll.
- **A screen stream through the ScreenCast portal** (PipeWire): the way to watch at
  video rate on Wayland, with one consent; needs bindings with C parts. Portal screenshots
  a few seconds apart were checked on KDE (2026-11-30): no flash, no prompt.
- **Change detection by OCR or window titles.** Says what changed; window titles are not
  readable on Wayland, OCR is a heavy dependency.
- **Firings as the user's own messages** (`as_user`). Free of the daily amount, but an
  evening of film would cost without bound.
- **The switch applied at the next start** (the life's settings, as other tool settings).
  No runtime change, but each click restarts the life (a few seconds) and cuts off the
  turn under way; a privacy pause has to be instant and is used often.
- **A `RuntimeAPI` command for the switch.** A command every program driving Kaden would
  carry for one button; `update_settings` already carries tool settings.
- **The watch re-reads `settings.toml` itself.** No runtime change, but a module reading
  the runtime's file, and a watch listed as running while it does nothing.
- **A frontend toggle that knows the setting by name**: the frontend would know a tool.
- **Leaving Kaden's own window out.** The desktop frontend knows its focus, the watch
  runs in the life's process; a contract change for one case, and the user chose to
  share the screen.

### Consequences

- With the switch off nothing is captured and the life has no `ScreenWatch`; turning it
  on or off acts at once and costs no turn (`tests/test_watches.py`,
  `tests/test_tools_spectator.py`, `tests/test_desktop_window.py`).
- Everything on screen goes to the provider: chats with Kaden, a password field, a bank
  page. The docs say to turn it off first.
- The thresholds (`LOOK_S`, `CHANGE`) are first guesses, checked against a day of use on
  KDE.
- Pillow is a direct dependency.

## Spectator watches Kaden's screen

Status: implemented — with more than one screen, Spectator watches only the one Kaden's window is on, which the desktop app keeps the Tools told of, and Screenshot shows only it unless the user chose every screen

### Problem

[Spectator](#watching-the-users-screen) captured the whole desktop: with two screens side
by side, both went to the provider, and shrunk to 1568 px on the long edge each got about
half the width, so text on either was hard to read. The user wants it to watch one
screen: the one Kaden's window is on. Only the desktop app knows where its window is; the
watch runs in the life's Tools, in another process, and modules never call each other.

### Decision

- **A setting type for it:** `ToolSetting.type == "screen"` (in `TOOL_SETTING_TYPES`): the
  screen a frontend's window is on. A frontend that knows it keeps it current; no one
  types it, so settings screens do not show it (`ToolSettingRows` skips it). Its value is
  a string, `"x y w h W H"`: the window's screen and the whole desktop in the frontend's
  logical pixels; `""` (the default) for the whole desktop.
- **Applied at once, quietly:** as a quick switch is (`ToolSetting.live`,
  `ModuleSettings.take_live`, `Tools.apply_setting`), but the life is not told and
  standing watches are not read again: it changes what a watch sees, not whether it runs.
  A value that is not `""` or six finite numbers with sizes above 0 is refused
  (`modules.takes`).
- **The desktop app** sends it through `update_settings` to each runtime whose Tools
  declare one, the chats' and the life's (`MainWindow._tell_screen`): when the window
  first shows, when a process of the life's starts (shown or not), when its view comes
  up, and whenever the window moves to another screen (`QWindow.screenChanged`). It knows
  the type, not the setting, sends only a changed value, one send at a time so a quick
  move back is not lost, and only logs a failure (a runtime closing meanwhile).
- **The built-in Tools** declare `spectator_screen` ("Kaden's screen"). `ScreenWatch.screen`
  crops each capture before comparing or sending (`screen.within`): the screen's share of
  the desktop, applied to the picture. When the picture's proportions are more than 2 %
  from the desktop's (`SAME_SHAPE`: a capture of one display only, as macOS's), it keeps
  the whole picture.
- **After a move** the first look compares the new screen with the last one given, so it
  counts as a change, and the life sees the screen Kaden moved to once it settles.
- **Screenshot too**, by the user's setting **Screenshots show** (`screenshot_screens`,
  on the Tools page): **Kaden's screen** by default, cut the same way (`Screen.area`,
  kept current with `spectator_screen`), so another screen never leaves the computer
  unless the user chose **Every screen**. The value saved last counts while no window
  is open (a chat before the window shows, a program driving the same data folder);
  where none was ever saved, it shows every screen. On macOS `screencapture -x` takes
  the main display only, which `within` leaves whole: there the setting changes nothing.
  A cut too large as a PNG goes as a JPEG.

### Alternatives considered

- **A choice of screen in the life's settings** (by name, from `kscreen-doctor`). Static,
  KDE-only, and a change waits for a restart.
- **The screen Kaden's window is not on** (Kaden as a companion on one screen). The user
  chose Kaden's own screen.
- **The frontend writing `spectator_screen` by name.** The frontend would know a tool.
- **The Tools asking the window manager where Kaden's window is.** Wayland has no common
  way to ask.
- **Screenshot always every screen**, as asked for: the agent sees what the user may
  mean on any screen, but a screen with something private on it goes to the provider
  with every look.
- **A `RuntimeAPI` command for the window's screen.** Every program driving Kaden would
  carry it; `update_settings` already carries tool settings.

### Consequences

- One screen goes to the provider, at about twice the detail it had beside another
  (`tests/test_tools_spectator.py`); the setting applies with no restart and no word to
  the life (`tests/test_watches.py`); the window sends it (`tests/test_desktop_window.py`).
- The crop assumes the portal's picture is the logical layout scaled evenly: true on the
  user's two screens at 1.5 (5121 × 1601 for a 3414 × 1067 layout). With screens of
  different scale factors it may not be, and the crop would be off.
- Each move to another screen writes `settings.toml` once, in each runtime.
- The contract grows by a setting type and `ToolSetting.live`; `RuntimeAPI` gains nothing.

## Watching Bilibili

Status: implemented — Kaden's built-in tools read Bilibili as a viewer does, without logging in: a video's details and subtitles, its danmaku, its comments, and frames of it to look at

### Problem

[Continuous](continuous.md#one-kaden-that-lives-continuously) has its own time and
little to do with it: the web search and a page reader. The user wants it to watch videos,
as people on Bilibili set agents to ("养鱼", raising a fish), and to have that ability, not
a routine for using it.

### Decision

Four tools in the built-in Tools module (`tools/shell_files/bilibili.py`), beside
`WebSearch` and `WebFetch`, for every agent:

| Tool | What it gives |
|---|---|
| `BiliVideo` | A video's details (title, uploader, description, length, counts, parts) and its subtitles where it has any open to visitors |
| `BiliDanmaku` | Its danmaku, each at its moment in the video |
| `BiliComments` | Its top comments, with their likes and top replies |
| `BiliFrames` | Pictures of it at the moments asked for, as images |

- **No search of its own.** Bilibili answers a visitor's search with its check against
  automated visitors (`v_voucher`, a captcha); passing it means posing as a browser
  (forged fingerprints and tickets), which Kaden does not do. Videos are found with
  `WebSearch` (`site:bilibili.com …`) and links the user gives; the tools take a BV id or
  any link to a video.
- **As a visitor:** no login, so nothing it does can act as the user, and subtitles that
  Bilibili gives logged-in viewers only are missing. A life may get an account of its
  own: [a Bilibili account of its own](#a-bilibili-account-of-its-own).
- **Light:** Bilibili's own web API over the HTTP client Kaden has (`httpx2`), with its
  request signing (WBI) and a visitor's cookie; frames are cut from the video's stream by
  the system's `ffmpeg`, offered only where it is installed. No new library.
- Read-only network calls: the permission system treats them as the web tools are.

### Alternatives considered

- **Agent-Reach** (114k stars, a command-line tool over yt-dlp). Widely maintained and
  broad, but Bilibili as text only, no frames; the user chose Kaden's own.
- **bilibili-skill and other tool servers.** Complete, but unvetted (no users) or heavy,
  and a tool server a life would need its own settings for.
- **yt-dlp in the shell.** Nothing to build, but no search, no comments, and every agent
  working it out each time.

### Consequences

- Any agent, a life included, can take in a Bilibili video as a viewer does:
  what is said where subtitles are open, the danmaku, the comments, and pictures of it.
- Bilibili changes its API and its checks against automated visitors; when it does,
  these tools break until Kaden follows, as there is no wider project to fix them.
- Many videos have no subtitles open to visitors, and finding videos goes through a web
  search rather than Bilibili's own.

## A Bilibili account of its own

Status: implemented — the life (Continuous) logs into a Bilibili account of its own by a QR code, follows channels, is woken by their new videos, and messages people

### Problem

Nothing happens in the life's world unless it goes looking or the user writes: it starts
every activity from its own head, in one burst. The user wants input to reach it from the
world, starting with Bilibili, where it can watch videos as a visitor
([watching Bilibili](#watching-bilibili)). A visitor cannot follow a channel,
and Bilibili's channel pages are the part most likely to be closed to visitors. The user
wants the life to have an account of its own, and to be able to message them on it.

### Decision

#### The account is the instance's, and the user makes it

- The user creates the account on Bilibili (it needs a phone number and a verification
  code, which only the user handles).
- A login belongs to one Kaden instance: the one whose tools logged in, in practice the
  life's (`<data dir>/life`). The user's chats could log in an account of their own the
  same way. Nothing done with the life's account acts as the user, which is what the
  visitor-only rule of [watching Bilibili](#watching-bilibili) protects.
  The visitor tools (`bilibili.py`) never use a login.

#### Logging in without a password, as a tool

- **`BiliLogin`** (`tools/shell_files/bili_account.py`), a tool of the built-in Tools
  module, does the whole login, so nothing outside that module knows Bilibili. Without a
  login it asks Bilibili's web QR login for a code (`passport.bilibili.com/x/passport-login/
  web/qrcode/generate`) and returns it at once as a picture (drawn with `segno`), which the
  step's card in the window shows. The user scans it with the Bilibili app, switched to
  the life's account, and confirms. The module polls (`…/poll`, every 2 s, `POLL_S`) in the
  background for the code's 3 minutes (`CODE_S`). Calling `BiliLogin` again says whether
  it worked and which account it is; `log_out` forgets the login. No password passes
  through Kaden.
- A tool returns only when it finishes, so the code comes back at once and the wait is
  the module's.
- The login (Bilibili's cookies `SESSDATA`, `bili_jct`, `DedeUserID`, `DedeUserID__ckMd5`,
  `sid`, `buvid3`, and its `refresh_token`) is kept in the system keychain (service
  `kaden`, as API keys are) under `bilibili-login:<data dir>` (`login_name`). A file in the
  data folder, `bilibili-account` (no secret in it), says there is a login, and only then is
  the keychain asked: sub-sessions and a fleet's agents, which never log in, never touch
  it.
- `BiliLogin` is deferred (`ToolSpec.deferred`), as Claude Code defers its rarely used
  built-ins: named in the system prompt, described once loaded with ToolSearch or called.
- A step's card shows a tool's pictures (`ToolResult.attachments`, the desktop's
  `ToolItem.pictures`), for any tool that returns them.
- Cookies never appear in tool output (the archive keeps everything) or on a command line.

#### What the account adds

The account's tools are offered only while the instance has a login (checked each time
the tools are listed, so a login reaches the life on its next turn); until then only
`BiliLogin` is.

| Tool | What it does |
|---|---|
| `BiliFollow` | Follow, or with `follow: false` unfollow, a channel (uploader id or space link); deferred |
| `BiliFollowing` | The channels the account follows; deferred |
| `BiliFeed` | New videos from followed channels since it last looked |
| `BiliWatchFeed` | A [standing watch](watches.md#standing-watches): told of each burst of new videos, until stopped |
| `BiliMessage` | Send a private message to an account by its UID or a link to its space page; a sent message ends the turn ([tools that end the turn](asking-the-user.md#tools-that-end-the-turn)) |
| `BiliMessages` | Messages people sent the account since it last looked, with who sent them |
| `BiliWatchMessages` | A watch of the inbox, kept by the module while logged in |

- `BiliVideo` (a visitor tool) shows the uploader's id, so a channel can be followed from a
  video.
- `BiliWatchFeed` reads the account's feed (`x/polymer/web-dynamic/v1/feed/all`, video
  posts) every 10 minutes (`FEED_CHECK_S`), up to 3 pages while a whole page is new, and
  finishes 5 minutes (`BATCH_S`) after the first new video, with everything new; the
  runtime delivers that as a notice that wakes the life, and watches again, also after a
  restart. A watch rides out a feed that fails to load; a login that is gone ends it.
- A video is new when it was not delivered and was posted after the last look, less an
  hour (`LATE_S`: Bilibili may list a video late, and a new follow's past uploads are not
  news). What was delivered is kept by post id in `bilibili-feed.json` (the newest 1000),
  marked only once the outcome is in the conversation (`ToolOutput.confirm`). The first
  look shows the latest 10. `BiliFeed` delivers the same way.
- `BiliWatchMessages` is kept by the module (`Tools.standing_watches`) whenever the
  instance is logged in. It reads the inbox (`api.vc.bilibili.com …/get_sessions`, then
  `…/fetch_session_msgs`) every 30 s (`MESSAGE_CHECK_S`), or every 5 s (`MESSAGE_ACTIVE_S`)
  for 5 minutes after a message either way. Whose messages wake it is the user's tool
  setting `bilibili_wake` ([tool settings](tools.md#tool-settings)): from
  followed accounts (the default), from anyone, or from no one, which keeps no watch.
- A message's wake counts as the life's own time, within its daily amount: anyone can write
  to an account, and a stranger's messages must not spend beyond it. The user's message
  on a spent day reaches it the next day; their message in the app always does at once.
- What was delivered is kept by sender and message number (`msg_seqno`) in
  `bilibili-messages.json`, marked only once the outcome is in the conversation. The first
  look shows the latest 10.
- Following goes through `x/relation/modify` (with the csrf from `bili_jct`), the follow
  list through `x/relation/followings` (paged), sending through `…/web_im/v1/web_im/
  send_msg`.
- A refusal from Bilibili (a follow refused, a check against automated accounts) is
  reported as it is; the tools do not retry it. When the login stops working, the tools
  say so and that `BiliLogin` gives a new code.
- Nothing is posted in public: no comments, danmaku or likes. Following is the one thing
  others can see, and `BiliFollow` says so.

### Alternatives considered

- **The channel's video list as a visitor** (`x/space/wbi/arc/search`). No account, but
  the endpoint most likely to answer a visitor with Bilibili's check against automated
  visitors, which Kaden does not get around. Not tried, since the user wants an account.
- **The user's own account.** Already logged in, but the life would act as the user, and
  the user would see its follows in their own feed.
- **The window logs in** (a QR code in the life's identity dialog, the login written to the
  keychain for the Tools module to read). The window would know Bilibili's login, and a
  frontend would hand a Tools module a secret outside the contract.
- **Messages with the user's account only** (a UID the user set in the life's identity
  dialog, passed to its tools as an option). It held the life to the user's account, but
  put one website in who the life is, and the tool worked only once set up. The user wants
  the tool general.
- **The user's messages waking it as the user's.** Their Bilibili message would reach it on
  a spent day too, but the tool cannot tell the user from anyone else, and a stranger's
  messages would spend outside the daily amount.
- **A general accounts mechanism in the contract** (modules declare accounts, Settings
  logs in). Complete, but machinery for one account; worth it once a second module needs
  a login.
- **A password login.** Bilibili's password login goes through a captcha (geetest);
  QR login needs neither a password nor a captcha.
- **Watching channels in the runtime, outside tool calls.** New runtime machinery for one
  kind of input; a watch tool and [standing watches](watches.md#standing-watches) do it
  for any module.

### Consequences

- The life follows channels, wakes on their new videos in one wake per burst, and talks
  with people, the user included, on Bilibili; without a login everything works as for a
  visitor.
- **No refresh of the login.** Bilibili can ask for a refresh before the cookies expire
  (`x/passport-login/web/cookie/info`); its refresh flow needs RSA-OAEP. The
  `refresh_token` is kept, but the flow is not built: when the login stops working the user
  scans a new code.
- **Bilibili's checks against automated accounts** may restrict the account; new accounts
  following through the API are a known trigger. Following is public.
- **The account is as safe as the keychain:** the life's shell could read the entry and
  act as the account beyond these tools, as it could an API key. The sandbox hides the
  keychain's bus; without it, nothing does.
- **Cost:** each delivered batch or message is a wake on the life's full context; a busy
  follow list or inbox spends the daily amount sooner, and once it is spent, wakes wait for
  the next day.
- Bilibili limits messages to an account that does not follow back (often one until it is
  answered); the user following the life's account avoids that.

## Following web pages and feeds

Status: rejected — built-in watches on pages and feeds would wake the life for changes it does not care about; it writes its own watches instead (the user, 2026-11-29)

### Problem

[Continuous](continuous.md#one-kaden-that-lives-continuously) is woken from outside only by what
it watches ([standing watches](watches.md#standing-watches)), and the
only sources were Bilibili's. Anything else it cares about, a blog, a project's releases,
a page that changes, it could only check by waking on a timer and looking.

### Decision

Not built. The proposal was two watch tools in the built-in module: `WatchPage`, firing
with a diff of a page's main text (trafilatura) whenever it changed, and `WatchFeed`,
firing with an RSS or Atom feed's new entries, repositories followed through GitHub's
own feeds (`/releases.atom`, `/tags.atom`, `/commits/<branch>.atom`).

The user declined it as too noisy: a page's main text changes on most loads (dates,
counters, "trending" lists), and which part of a page matters is the life's to know, not
the tool's. A built-in watch would wake it, at a wake's cost, for every such change.

The life writes its own watches instead
([watches it writes itself](watches.md#watches-it-writes-itself)): a
command of its own that prints only what it counts as news. A feed or a GitHub release
feed is a few lines of script.

### Alternatives considered

- **A judge on each change** (the maintenance model decides whether a diff matters,
  given an `about` argument). It would cut the noise, but adds a model call per change and
  a second opinion between the life and what it chose to follow.
- **Comparing HTML, or hashes only.** HTML changes on every load (ads, tokens, counters);
  a hash says that something changed, not what.
- **changedetection.io** (a self-hosted service with selectors and filters, calling a
  webhook). A second program to install and run, and Kaden has no inbound webhook.
