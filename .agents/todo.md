# To do

What is wanted and not started, for Kaden. A line each; when one is taken up it gets an
Agent Note (`notes/proposed/`) and leaves this list.

## Found while working

- **A parent started with `--config` gives its children no config** (2026-11-29):
  `child.settings_of` copies `<data dir>/config.toml`, not the file `--config` named, so
  Continuous and sub-sessions run without it. Passing the config's path down to the
  frontends (`InstancePaths`) is a contract change.

## From the user

- **A visual avatar Kaden controls** (2026-11-28), extending the desktop pet note
  (`notes/proposed/2026-11-21-a-desktop-pet.md`): a character in a scene, wallpaper-level
  quality, that shows Kaden's real state (resting, idle, thinking, talking, reacting) and
  that Kaden can also drive itself (an expression tool, its calls followed by the window
  without naming the tool). An original character, Kaden's own mascot (the user's design,
  dark forest with glowing light). Levels: sprite states first; then a rigged 2D model
  (Live2D-style: breathing, blinking, physics, lip sync with the voice, eyes on the
  cursor); later, live generated video from a reference image (head and shoulders, heavy
  on the GPU, drifts over long sessions; models to check when taken up).
- **A more proactive Continuous** (2026-11-28): Ahri messaging the user on its own and
  doing things on its own more often, rather than mostly waiting. Mind what was declined
  under "Following more kinds of things" (quotas on its messages, forced topic switches,
  drives and injected memories), and look first at why it stays quiet today (its prompt,
  its pace, what wakes it, its daily amount).
- **Following more kinds of things, the rest** (2026-11-24), for Continuous. Web pages,
  feeds and repositories have a proposed note; Spectator covers the screen. Plain facts
  about the world (time, weather) may come with a wake; what the user is doing does not,
  unless they turn Spectator on. Declined: a quota on its messages to the user, forced
  topic switches, drives and injected random memories (they steer what it thinks). Maybe:
  an ability to give one thought to the main model when it seems worth it.
