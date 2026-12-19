# To do

What is wanted and not started, for Kaden. A line each; when one is taken up it gets an
Agent Note (`notes/proposed/`) and leaves this list.

## Found while working

- **Settings' own icons keep the old theme's colour** (2026-12-17): the close × and the
  remove-voice × in an open Settings window are drawn once, so a theme change (or the
  system's light/dark switch) leaves them in the old colour until Settings is reopened.

## From the user

- **Voice on another machine** (2026-12-17): voice is the one costly part while gaming,
  so run it as a service elsewhere, such as another PC of the user's, keeping the gaming
  PC's GPU free. Cloud voice APIs are out (paid apart from any subscription, and what is
  said would leave the user's machines); its note should say "local" then means the
  user's own machines, not one. Kokoro is the light default meanwhile.
- **Stack-chan tools for Ambient** (2026-11-30): the user has a Stack-chan (the small
  open-source M5Stack desk robot with a face and servos) and wants Ahri to control it, as
  tools of her own: its face and expression, where it looks, maybe speaking through it.
  Check first which firmware it runs and how it is reached (Wi-Fi API, serial,
  Bluetooth), and how this meets the avatar item below (both show Kaden's state).
- **The mascot, later levels** (2026-11-28), after [the desktop
  mascot](notes/implemented/2026-11-21-a-desktop-mascot.md): parts as layers (tail, ears and hair
  moving on their own); a rigged 2D model (Live2D-style: physics, lip sync with the voice,
  eyes on the cursor); live generated video from a reference image (heavy on the GPU,
  drifts over long sessions; models to check when taken up). A scene around it,
  wallpaper-level, was also wished for.
- **A more proactive Ambient** (2026-11-28): Ahri messaging the user on its own and
  doing things on its own more often, rather than mostly waiting. Mind what was declined
  under "Following more kinds of things" (quotas on its messages, forced topic switches,
  drives and injected memories), and look first at why it stays quiet today (its prompt,
  its pace, what wakes it, its daily amount). Diagnosed 2026-11-29: a step that fell due
  while Kaden was closed was lost (fixed: [wakes Kaden was closed
  for](notes/implemented/2026-11-29-wakes-kaden-was-closed-for.md)). Open: it chose a
  routine of two messages a day itself (its memory note "reach out to K5", "about once or
  twice a day") and gives each wake about ten seconds; whether and how to change that
  without overriding its judgment is a question of philosophy, left for later.
- **Following more kinds of things, the rest** (2026-11-24), for Ambient. Built-in
  watches on web pages, feeds and repositories were declined as too noisy; it writes its
  own ([watches it writes itself](notes/implemented/2026-11-29-watches-it-writes-itself.md)).
  Spectator covers the screen. Plain facts
  about the world (time, weather) may come with a wake; what the user is doing does not,
  unless they turn Spectator on. Declined: a quota on its messages to the user, forced
  topic switches, drives and injected random memories (they steer what it thinks). Maybe:
  an ability to give one thought to the main model when it seems worth it.
