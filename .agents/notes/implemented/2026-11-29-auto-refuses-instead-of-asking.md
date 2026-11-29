# Agent Note: Auto refuses instead of asking

Status: implemented — under the automatic level a review "no" refuses the call with its reason, as Claude Code's auto mode does

## Problem

Under the automatic level ([automatic permissions](2026-11-10-auto-permissions.md)), a
call the review did not allow opened a permission card, and the turn waited on it. Kaden is
built to work unattended: the user starts work and walks away, Ambient runs while nobody
watches, and a sub-session's card sits in a conversation nobody has open. A card holds
everything until the user comes back, and in Ambient it closes by itself after 3 minutes
with nothing done. Claude Code's auto mode never waits: its classifier refuses the action,
the agent is told why and carries on, and asks in chat if it needs it.

## Decision

- Under `PermissionPolicy.AUTO`, a call the review does not allow (a "no", an unclear
  answer, a failed review, an exhausted budget) is refused at once in `Runtime._gate`: a
  `REFUSED` result with `review.refusal(reason)`. That text gives the reviewer's reason,
  then Claude Code's advice in Kaden's own words: go on with what does not need it, don't
  get the same effect another way, and if it is needed, finish what can be done, say in the
  reply what and why, and try again once the user agrees. It adds that the user can choose
  a level that asks. The decision is logged as `DENY` `by: "review"`.
- No permission prompt opens under Auto; a card opened at another level before the user
  switched stays until answered. The user sees the step as declined, with the reason in
  its result, and the agent's reply. Nothing new to click. `REVIEW_PROMPT` asks for a
  reason that names "the user", since the agent and the user both read it.
- A later yes is not remembered: the retry is reviewed again, and the review sees the user's
  new message, since only what the user wrote counts as what they asked.
- Protected paths still go to the review under Auto
  ([protected paths](2026-11-27-protected-paths.md)); a "no" refuses them too.
- The other levels (allow workspace, read only, ask) keep their cards, in Ambient with the
  3-minute close. A non-interactive frontend under Auto gets the same refusal with the
  reason. Sub-sessions and Ambient run at the user's level, so under Auto they show no
  permission cards either. Questions, plans and proposals are not permission cards and stay.
- The level is shown as "Decide automatically, ask me in chat when unsure".

### Sub-sessions: the parent's words are not the user's

A child's task and its follow-ups come from the parent agent. Counted as the user's words,
they would let the parent answer a refusal with "the user agrees", and the child's retry
would pass with no person involved. So:

- `RuntimeAPI.send(..., for_user=[...])` makes a message the launcher's
  (`Author.LAUNCHER`): a request (`Message.is_request`: it reads to the model as one, and
  gives the title and preview), but not the user's words (`from_user` is false). The list
  is what the user wrote in the launcher's conversation; the child's review counts it,
  older than what the user types into the child itself. It lives in the runtime only.
- `SubSessions` sends the task and every SendMessage that way, with the parent
  conversation's user words (`SubSessions.user_words`, which the desktop app and the
  headless frontend set with `frontends.sessions.user_words(runtime)`). The user words
  take effect when the message is delivered. Agent's description tells the parent that its
  own words do not count: for the user's OK it asks the user, then messages the child.

## Alternatives considered

- **Keep the card, with a timeout everywhere.** Ambient does this at the levels that ask;
  the work still stops for minutes per call, and a card opened later finds the moment gone.
- **Remember the refused call and let an identical retry through after the user's next
  message.** Saves a review, but the retry must match exactly, and a message about
  something else would let it through.
- **Suggest `propose` in the refusal.** A one-click card that does not block, but its click
  skips the review and adds a second way to approve; the user chose one way, in words.
- **Fall back to cards after repeated refusals** (Claude Code pauses auto mode after a run of
  denials). Brings back the wait this removes; the user asked for no cards under Auto.
- **Marking the parent's messages as Kaden's notices.** Simple, but the child's review
  would then see no request at all and refuse nearly everything outside its folder.
- **Keeping cards in sub-sessions under Auto.** A person decides, but the parent's call
  waits on a card in a conversation nobody has open.
- **Storing the user's words with the launcher's message.** Would survive a restart of the
  child, but needs a field in the archive's schema; a restarted child is stricter until the
  parent writes to it again, which fails closed.
- **Claude Code's refusal text word for word.** Parts of it name Claude Code's own tools and
  settings; Kaden keeps its structure in its own words.

## Consequences

- Under Auto nothing waits on the user: unattended work, Ambient and sub-sessions keep going.
- A wrong "no" costs a round trip in chat instead of a click, and a vague yes may not
  convince the review: the user then says plainly what to allow, or switches level.
- A sub-session is as free as the user's own words allow, and no freer: the parent agent
  cannot argue for the child's calls. A child started again on its conversation has no
  user words until the parent sends it a message.
- Without a card there is no "Always allow" under Auto: to save one, the user picks a level
  that asks.
