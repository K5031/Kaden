# Agent Note: A print mode, for agents and scripts

Status: proposed — `kaden -p "task"` runs one task and prints the final reply, as `claude -p` does, with the spending and permissions of the Kaden that started it passed down

## Problem

Another program can drive Kaden only through the headless frontend ([headless
units](../implemented/2026-11-11-headless-units.md)): start it, speak JSON-RPC on its
stdin and stdout, start a conversation, send the task, follow its events, read the
reply, and answer its prompts, which wait until someone does. That suits a fleet manager or the desktop app, not a script, a cron job or an
agent that has only a shell. Claude Code covers that case with print mode: `claude -p
"task"` runs non-interactively and prints the result
(https://code.claude.com/docs/en/headless).

The user wants Ahri (Continuous) to hand work to Kaden agents this way, from its shell,
rather than through subagents ([subagents on the agent's own
judgment](../implemented/2026-11-28-subagents-on-their-own.md) keeps those to the chats): Ahri runs
unattended, and a subagent waiting on a prompt would wait until the user came back. Two
things stand in the way besides the command: a Kaden started from a shell pays for
itself, outside the daily amount of the life that started it, and nothing bounds how deep
such Kadens may start others.

## Proposal

- **`kaden -p TEXT`** (`--print`): a new conversation in the data folder (`--data-dir`,
  default as now), TEXT as its first message, run until the turn ends with no background
  work left, as a sub-session is done; the final reply on stdout, nothing else; exit 0, or
  non-zero with the failure on stderr (budget spent, model error, Stop by a signal). The
  options of a normal start apply (`--model`, `--permissions`, `--config`, and
  `--conversation ID` to continue one instead), and a new `--max-cost` sets its spending
  limit.
- **Nobody answers.** Print mode runs a frontend of its own that declares no interactive
  permissions (`FrontendInfo.interactive_permissions=False`, which makes the runtime deny
  what would prompt; no frontend sets it today). AskUserQuestion, ExitPlanMode and the
  other prompts are answered as unanswerable, as Stop ends them, so the agent goes on
  without; the reply says what it could not do.
- **The parent's limits pass down**, by environment, as the permission ceiling does
  (`KADEN_PERMISSION_CEILING`): a Kaden started by a tool of another Kaden gets the
  parent's ceiling, at most the parent's spending left (its budget, or a life's daily
  amount left) as its own limit, and a depth one more than the parent's; past a depth of
  3 it refuses to start. The new variables are named in `api.py` beside
  `PERMISSION_CEILING_ENV`, and tools that launch subprocesses pass them through as they
  pass that one. A life's own process starts without the app's ceiling
  (`life.Life._prepare`), so what it starts gets the life's own policy as its ceiling.
- **The child's spending is charged to the parent.** The parent's runtime sets a report
  file in the child's environment; the child writes what it has spent there as it goes,
  and the parent charges it when the tool call that started the child ends (its own
  time, for a life's own turn), so a life's daily amount covers the Kadens it started.

## Alternatives considered

- **Subagents for Ahri** (the `Agent` tool, hosted by the app). Its children show in the
  app, but their prompts wait for a user who is away, and it needs the app to host a
  headless child's children.
- **A script over `--headless`.** Works today with no change, but each agent writes its
  own JSON-RPC client, and the spending escapes the parent's limits all the same.
- **The fleet manager (KFM).** The place for ranks, verification and escalation between
  units ([headless units](../implemented/2026-11-11-headless-units.md)), but a separate
  program not yet built; a print mode is useful without it, and the KFM can use it.
- **Leaving the spending uncounted, with `--max-cost` only.** Simpler, but a life could
  spend any amount by starting Kadens; its daily amount would mean nothing.

## Acceptance criteria

- `kaden -p "say hi"` prints the reply and exits 0; an exhausted budget, a model failure
  or a refused start exits non-zero with the reason on stderr and nothing on stdout.
- A call that would prompt is refused, and the run goes on to its reply.
- Started from a Kaden's Bash: the child's permissions are at most the parent's, its
  spending limit at most what the parent has left, and what it spent is charged to the
  parent once the call ends (a life's day included); a fourth level refuses to start.
- `docs/headless.md` (or a page of its own) shows the command for scripts and agents.

## Risks

- **A spec and contract change:** SPEC says launched instances "have their own
  independent budgets", and `api.py` names the variables tools must pass through; both
  change with this.

- **"Knows nothing of other units"** ([headless
  units](../implemented/2026-11-11-headless-units.md)): passing limits down and charging
  spending back makes a Kaden aware of the Kadens it started, if only through its
  environment and a report file; the permission ceiling already does the first half.
- **Spending reported late or not at all:** a child killed before it writes its report,
  or one started in a way that drops the environment (`env -i`, a container), is not
  charged; the limit it was given still bounds it.
- **A slow, silent tool call:** a long task holds the shell call; Bash's timeout (10
  minutes at most) ends it, so long work goes in the background (`run_in_background`).
- Each child is a full Kaden process, with its own data folder: starting one costs
  seconds, and data folders pile up unless the caller removes them.
