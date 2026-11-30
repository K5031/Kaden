# Agent Note: Frontends ask what Memory supports

Status: proposed — a frontend learns whether memory can be listed, edited and deleted before it offers the controls

## Problem

`RuntimeAPI` says frontends hide the memory and delete controls when the Memory module does
not support them, but the only way to find out is to call and catch `NotImplementedError`.
The desktop app shows its Memory action only when `notes()` returns something, and can
only disable Delete after a delete has failed (`ConversationModel.can_delete`).

## Proposal

A capability flag on `Settings` or `RuntimeSnapshot` saying whether memory editing and
deletion are supported; the frontends read it to show or hide their controls.

## Alternatives considered

- **Probe and catch** (what frontends do today). No contract change, but a control that
  fails is shown first.

## Acceptance criteria

- With a Memory module that supports neither, no frontend shows memory or delete controls,
  and none is found out by a failed call.

## Risks

- A flag on the snapshot is one more field every program driving Kaden sees.
