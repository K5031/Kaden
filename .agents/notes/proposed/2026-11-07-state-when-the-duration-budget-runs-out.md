# Agent Note: State when the duration budget runs out

Status: proposed — SPEC.md says which state and events follow when an exhausted duration budget cancels running operations

## Problem

SPEC.md section 9 says an exhausted duration budget cancels running operations as Stop
does, and that the agent fails with a budget error once they have ended or been abandoned.
It does not say whether the agent passes through STOPPING, whether `StopStalled` is
emitted, or what happens to an idle agent with only background operations. The runtime
does this meanwhile: no STOPPING and no `StopStalled` (it is not the user's Stop);
abandonment is reported by `ToolFinished(ABANDONED)`. Inside a cycle the next budget
check fails the agent with `Failure(BUDGET)`; an idle agent fails with it at once, and the
cancelled outcomes are still appended as `OperationResult`s.

## Proposal

SPEC.md section 9 and the `StopStalled` docstring in `api.py` state the runtime's current
behavior as the contract.

## Alternatives considered

- **Treat it as a Stop** (STOPPING, then `StopStalled` for calls that do not end). One
  path for both, but a frontend would show a Stop the user never asked for.

## Acceptance criteria

- SPEC.md and `api.py` name the state and events, and a runtime test covers the idle case.

## Risks

- None known: it writes down what the runtime does.
