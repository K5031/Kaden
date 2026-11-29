# Agent Note: Following web pages and feeds

Status: rejected — built-in watches on pages and feeds would wake the life for changes it does not care about; it writes its own watches instead (the user, 2026-11-29)

## Problem

[Continuous](../implemented/2026-11-23-continuous.md) is woken from outside only by what
it watches ([standing watches](../implemented/2026-11-25-standing-watches.md)), and the
only sources were Bilibili's. Anything else it cares about, a blog, a project's releases,
a page that changes, it could only check by waking on a timer and looking.

## Decision

Not built. The proposal was two watch tools in the built-in module: `WatchPage`, firing
with a diff of a page's main text (trafilatura) whenever it changed, and `WatchFeed`,
firing with an RSS or Atom feed's new entries, repositories followed through GitHub's
own feeds (`/releases.atom`, `/tags.atom`, `/commits/<branch>.atom`).

The user declined it as too noisy: a page's main text changes on most loads (dates,
counters, "trending" lists), and which part of a page matters is the life's to know, not
the tool's. A built-in watch would wake it, at a wake's cost, for every such change.

The life writes its own watches instead
([watches it writes itself](../implemented/2026-11-29-watches-it-writes-itself.md)): a
command of its own that prints only what it counts as news. A feed or a GitHub release
feed is a few lines of script.

## Alternatives considered

- **A judge on each change** (the maintenance model decides whether a diff matters,
  given an `about` argument). It would cut the noise, but adds a model call per change and
  a second opinion between the life and what it chose to follow.
- **Comparing HTML, or hashes only.** HTML changes on every load (ads, tokens, counters);
  a hash says that something changed, not what.
- **changedetection.io** (a self-hosted service with selectors and filters, calling a
  webhook). A second program to install and run, and Kaden has no inbound webhook.
