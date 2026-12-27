# Instances

An instance is one Kaden: the modules it is built from, its per-instance runtime
settings, and its data folder (`~/.kaden` by default), which holds everything a person
has with it. This note covers how an instance is configured, how the runtime marks its
own requests to the Core, and how the data folder is backed up. Related:
[settings](desktop-app.md#settings-for-non-technical-users),
[swappable modules](modules.md#swappable-modules-from-within-the-app),
[providers](providers.md).

## Instance config file

Status: implemented — modules and per-instance runtime settings come from a TOML file

### Problem

The launcher has to know which Core, Memory, Tools and Frontend to build, and the runtime
settings that belong to one instance (model, maintenance model, permission policy, budget)
need a home that persists between launches. Command-line flags alone cannot carry a budget
limit reliably: usage persists in the data directory, so a limit given per launch could
change or be forgotten. Contract issue 8.3 asked where these settings live.

### Decision

A TOML file per instance: `--config FILE` (must exist), else `<data dir>/config.toml`
(optional). Read with stdlib `tomllib` in `src/kaden/__main__.py`.

```toml
[core]                      # also [memory], [tools], [frontend]
factory = "kaden.core.openai_compat:factory"
options = { profile = "deepseek" }

[runtime]
model = "deepseek-flash"
maintenance_model = "deepseek-flash"
permissions = "ask"

[runtime.budget]            # the Budget fields; unset = unlimited
max_cost_usd = 5.0
```

- **Modules.** Each section takes `factory` and `options`, which map onto `ModuleSpec`. A
  section left out gets its default factory (`DEFAULT_FACTORIES`: Anthropic Core, SQLite
  Memory, shell/file Tools, [Air](air.md#one-box-for-ambient)). A module chosen in the app by id replaces
  the one named here (see
  [swappable modules](modules.md#swappable-modules-from-within-the-app)).
- **Runtime.** Only per-instance settings: `model`, `maintenance_model`, `permissions`,
  `budget`, the system prompt, `base_prompt`
  ([working guidance in the prompt](instructions.md#working-guidance-in-the-prompt)),
  `compact_window` ([compaction window](compaction.md#compaction-window)) and
  `idle_compaction` ([idle compaction](compaction.md#claude-code-style-idle-compaction)).
  Tuning fields (retries, timeouts) stay at their code defaults.
- **Hooks.** `[[hooks]]` entries, the user's commands run before or after a tool call, are
  read from the file too (`hooks.parse`).
- **System prompt.** `system_prompt` (inline) or `system_prompt_file` (a path relative to
  the config file, read at startup) replaces the default prompt; setting both, an empty
  prompt or a missing file stops startup. The runtime still appends its Continuous-mode
  instructions.
- **Effective config.** `kaden --show-config` prints the config the instance would run
  with as TOML (written with `tomli-w`) and exits without building any module: defaults
  filled in, the default system prompt in full, values under keys that name a key, token,
  secret or password redacted. Unset settings that only the Core resolves (the model) are
  listed as comments.
- **Precedence.** Settings saved through `RuntimeAPI.update_settings`
  (`<data dir>/settings.toml`, see
  [settings](desktop-app.md#settings-for-non-technical-users)), module choices
  among them, override the file; `--model`, `--maintenance-model` and `--permissions`
  override both; `--conversation` is merged over the frontend options.
- **Strict.** Unknown sections or keys, wrong types and negative budgets stop startup with
  a one-line message naming the file.
- **Keys.** Not in the file: each Core reads its own environment variable, then the OS
  keychain, and refuses a missing key at construction. That one-line message, like any
  module that rejects its options, opens the frontend's settings with it.

User docs: `docs/settings.md`.

### Alternatives considered

- **A `--core` flag.** Covers only the Core, and nothing persists per instance.
- **Modules only, no `[runtime]` section.** Leaves budgets unsettable and makes the
  permission policy depend on how the instance was launched.
- **Model under `[core]`.** Closer to the Core it depends on, but the model is runtime
  state (`select_model`, maintenance model, price checks).
- **Every `RuntimeConfig` field in the file.** Tuning knobs nobody needs; they can be added
  to `[runtime]` later without breaking existing files.
- **Writing a full default config on first run.** The copy goes stale when defaults change;
  `--show-config` prints the current defaults on demand instead.
- **Appending the configured prompt to the default.** Safer for the built-in tool
  instructions, but leaves no way to change or remove default wording; replacing it, with
  `--show-config` showing the default to start from, keeps full control.
- **A hand-written TOML writer for `--show-config`.** Stdlib reads TOML but cannot write it;
  `tomli-w` is the established writer and handles nested option tables and multiline
  strings.
- **A launcher API-key check.** Provider-specific; the Cores check their own keys.

### Consequences

- The file is a direct serialization of `InstanceConfig` (spec 16.1 lists modules as
  factory paths), so adding a module never touches the launcher.
- A typo cannot silently run an instance without its budget.
- Defaults live in one place (code), so a missing file still runs; `--show-config` makes
  them visible.
- A replaced system prompt drops the default's explanation of background operations,
  recall and peek_other_mode unless the user keeps it; the tools' own descriptions remain.
- `tomli-w` is one more dependency.
- The tools `root` defaults to the current directory only when `[tools]` has no options.

## Maintenance marker

Status: implemented — `InferenceRequest.maintenance` marks the runtime's own requests: Memory's, its other one-off requests and the permission review

### Problem

A Core needs to tell a conversation turn from a Memory maintenance call (compaction
summary, long-term notes), because a provider may need different options for it: the
DeepSeek profile turns thinking off for maintenance so reasoning cannot use up a summary's
token limit. Inferring maintenance from "the request has no tools" ties two unrelated
facts together: a tool-less turn would silently lose thinking, and maintenance with tools
would silently think.

### Decision

- `InferenceRequest.maintenance: bool = False` in `api.py`. The runtime sets it on every
  request made through the `Completion` it hands to Memory (`runtime/orchestrator.py`),
  which its other one-off requests to the maintenance model also use (`_ask_light`), and
  on the permission review (`_review`); turns never carry it. SPEC 16.2 states the rule.
- The OpenAI-compatible Core applies its profile's `maintenance_options` when the flag is
  set; user `options` still win over them (see
  [DeepSeek profiles](providers.md#deepseek-through-openai-compatible-profiles)).
- The Anthropic Core leaves such a request uncached and merges its `maintenance_options`
  (a Core option, empty by default) over the model's options: thinking can be off for a
  summary and on for a turn of the same model. It is a setting, not a default. Some
  models refuse `thinking: disabled` (Opus 5.5, Sonnet 5.5, Fable, Mythos); the Core sends
  it as each model takes it ([Claude's thinking](providers.md#claudes-thinking)).

### Alternatives considered

- **Infer maintenance from a request without tools.** Works only while every turn offers
  built-in tools; couples maintenance detection to tool offering.
- **Pass `light` through instead.** `light` selects the cheaper model; a Completion without
  `light` is still maintenance.

### Consequences

- The runtime's intent is explicit, so neither side relies on how the other uses tools.
- The default of `False` keeps existing Cores and callers valid.
- It is a contract change: every Core sees the field, though only those that need it read it.

## Backups

Status: implemented — the window frontends keep daily backups of Kaden's data folder, the user's chats and Continuous alike, thinned to 7 daily, 4 weekly and 6 monthly

### Problem

Everything a person has with Kaden is in its data folder: their chats (the archive and the
memory folders), and Continuous, whose life is its whole identity (its one conversation,
its memory files, its home). One damaged database, a mistaken deletion or a
careless move of the folder loses it for good. Moving the life's folder by hand already
cost it its memory index once (2026-11-23). There is no backup of any of it.

### Decision

- **What:** the data folder (`~/.kaden`), the life's folder in it included, except what
  can be had again: the speech models and the prepared voice recordings (`voice/`, 5.6
  GB), the backups themselves, and the instance lock. A database (any `*.db`) is copied
  with SQLite's online backup (`sqlite3.Connection.backup`), so the copy is whole and
  consistent while Kaden, or the life's process, writes to it; its `-wal` and `-shm`
  files are not copied, as the copy has none to go with. Every other file is copied as
  it is. About 11 MB, copied in 0.03 s (2026-11-25).
- **When:** the window frontend (Air or the desktop app) makes one when it starts unless one was made today, and checks
  every hour while it runs, so a day it runs gets one. In the background, off the event
  loop.
- **Where:** `~/.kaden/backups/<yyyy-mm-dd>/`, plain folders laid out as the data folder.
  A backup is written under a temporary name and renamed when whole, so a folder with a
  date is a complete backup.
- **How many:** after each backup, the folder is thinned as restic's `--keep-daily 7
  --keep-weekly 4 --keep-monthly 6` does (grandfather-father-son): the newest backup of
  each of the last 7 days that have one, of each of the last 4 weeks, and of each of the
  last 6 months; one backup may count for more than one of these. The rest are deleted.
  About 17 backups, reaching back half a year.
- **Restoring:** by hand, described in the docs (Using Kaden, Backups): quit Kaden, then
  put the backup's files back, removing the `-wal` and `-shm` files beside each database
  put back.
- **A failure** is said once, until a backup succeeds again: as a notice in the desktop
  app's conversation on screen, as a reply in Air's box.
- **Shared code:** `runtime/backup.py` copies a data folder and thins backups; it reads no
  module's format and knows only "a database is a `*.db` file". The window frontends,
  which are what runs day to day, start it (`backup.keep_backed_up`).

### Alternatives considered

- **30 daily backups.** Simpler, but reaches back only a month with nearly twice the
  copies; the user asked for the usual standard, which is the thinned one.
- **Only Continuous.** Its life is its identity, but the user's chats are as irreplaceable,
  and both are small.
- **Copying the database files as they are.** Simple, but a copy taken while the database
  is written can be torn; SQLite's backup is made for this.
- **A backup tool (restic, Borg).** Deduplicated and with off-site targets, but another
  program to install and run for 11 MB of data.
- **Backups in the runtime, for every instance.** Headless instances (KFM's units, sub-
  sessions) would back themselves up too, which nobody asked for; their data folders are
  the fleet's or the parent's to keep.

### Consequences

- A day the app runs leaves a complete backup of the chats and the life, consistent while
  both run (checked on the user's data: every database whole, with what was still in its
  `-wal` file); about 17 backups, near 190 MB at today's size.
- The backups are on the same disk: they do not survive the disk dying or the computer
  being lost (the 3-2-1 rule wants a copy elsewhere). Copying the backups folder
  elsewhere is left to the user, as the docs say.
- Restoring is by hand and can go wrong: a stale `-wal` file applied to a restored
  database damages it, so the docs say to remove them.
- Only the window frontends back up: a data folder used only headless or from the terminal
  has none.
