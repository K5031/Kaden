# Agent Note: set_duty(None) without a life

Status: proposed — turning off a life that is not on does nothing

## Problem

`RuntimeAPI.set_duty(None)` on a conversation with no life still saves the conversation and
cancels the timer (`orchestrator.set_duty`). Without a life that timer is the reminder for
the plan's next due step, just scheduled by `set_plan`, so the reminder is lost. Only
Continuous calls `set_duty`, always with its life, so nothing hits this today.

## Proposal

`set_duty(None)` with no life does nothing: no save, no timer cancelled.

## Alternatives considered

- **Leave it** (only Continuous calls it). Holds until another frontend or program calls
  it on a plain conversation.

## Acceptance criteria

- A plan's due-step reminder survives `set_duty(None)` on a conversation with no life.

## Risks

- None known.
