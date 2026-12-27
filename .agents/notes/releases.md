# Releases

How Kaden gets to people who don't install from source: a tag builds system packages
for Linux and attaches them to a GitHub release, PyPI and a Homebrew tap are proposed
for `uv tool install` and Macs, and a scripted demo is proposed for the README. Related:
[desktop app](desktop-app.md#a-qt-desktop-app),
[macOS, the rest](platforms.md#macos-the-rest),
[Windows](platforms.md#windows).

## Releases people can download

Status: implemented — a tag builds the app (`kaden-desktop`, the window launcher) as system packages for current Ubuntu, Fedora and Arch, attached to a GitHub release; the README leads with the download

### Problem

Installing from source is a developer's way: clone the repository, install uv, and
install from the checkout on the command line. Someone who wants to try the app turns away
at the first step without a download on GitHub.

Briefcase builds the app as a package
([the desktop app note](desktop-app.md#a-qt-desktop-app)), and
`packaging/build-linux.sh` builds one for the machine it runs on; something has to build
them for others and put them where people look.

### Decision

#### A tag makes a release

- Pushing a tag `v<version>` runs `.github/workflows/release.yml` on GitHub's Ubuntu
  runners. It checks the tag against the version in `pyproject.toml` (`[project]` and
  `[tool.briefcase]` carry the same one), builds, and creates the GitHub release with the
  files and the version's section of `CHANGELOG`.
- What it builds: Briefcase's system packages, each in a Docker image of its system, each
  installed with the system's own installer, which also brings what Qt needs from the
  system (`system_runtime_requires`):
  - a **.deb** for Ubuntu 24.04 and one for 26.04;
  - an **.rpm** for Fedora 44 (not 45: its Python 3.15 has no build of sherpa-onnx,
    the speech library, yet);
  - an **Arch package** (`.pkg.tar.zst`).
  A system package runs on its system's own Python, with Kaden's libraries built for that
  Python: one package per release, not one for "24.04 or newer". Each adds `kaden` and
  `kd` beside `kaden-desktop`, as `packaging/build-linux.sh` does for a local build.
- Before the release, each package is installed with its system's installer in a fresh
  image of that system and started (`packaging/try-linux.sh`): `kaden --help` answers,
  and `kaden-desktop` (the window launcher, which opens Air unless the settings name
  another frontend), drawn off screen, is still running after 30 s.
- Run by hand, the workflow only builds (its packages are the run's artifacts), to try a
  change before a tag.
- The GPU voice (PyTorch) is not packaged: several GB for a few users. The packages have
  the normal voice; the GPU voice stays an install from source.

#### The README leads with the download

"Download" first: which package of the latest release fits which system, how to install
it, and that the app asks for a provider's key on first start. Installing from source
moves to Getting started, for other systems, the GPU voice and contributors.

#### Outside it

- **PyPI and Homebrew:** [Homebrew and PyPI](#homebrew-and-pypi).
- **macOS and Windows:** [macOS, the rest](platforms.md#macos-the-rest) and
  [Windows](platforms.md#windows).
- **Flathub, AUR:** not published.

### Alternatives considered

- **An AppImage**, one file for any Linux, downloaded and run. Briefcase warns against
  it: in its words, AppImage "has proven to be highly unreliable as a distribution
  platform", cannot use pre-compiled wheels and has significant problems with PySide;
  its local build also failed in Briefcase's own template. Building one with other tools
  would be a packaging pipeline of Kaden's own.
- **Flatpak as the main download.** Flatpak sandboxes the
  app: the agent's shell would run inside the sandbox, not on the user's computer, unless
  every command goes through `flatpak-spawn --host`, which needs a permission that
  defeats the sandbox. Kaden's purpose is to work on the user's computer. Ubuntu also
  ships without Flatpak.
- **PyPI only.** One line, but it needs uv or pipx first: still a terminal install.
- **An install script** (`curl … | sh`). Common, but asks people to run a script from the
  web in a terminal, which is what this decision is meant to spare them.
- **PyInstaller instead of Briefcase.** Briefcase already builds Kaden and makes the
  system packages too.

### Consequences

- A release needs nothing run on the maintainer's machine; a tag that does not match the
  version fails before building, and a package that does not install and start on a fresh
  system stops the release.
- Only the releases built for are covered: other distributions, and releases whose
  Python differs, install from source. Arch moves to a new Python before a release is
  rebuilt; until then its package does not start.
- What a system must provide is listed by hand from Qt's requirements; a missing one shows
  only on a system without it.
- Unsigned downloads: browsers and systems may warn.
- The keychain needs a Secret Service (GNOME Keyring, KWallet); without one the app says
  so when saving a key.
- Each package is large: about 190 MB to download and 630 MB installed (Qt and Kaden's
  libraries).

## Homebrew and PyPI

Status: proposed — each release is published to PyPI from the release workflow, and a tap of the user's own (`K5031/homebrew-kaden`) installs it with Homebrew's Python application formula, Qt and numpy from Homebrew's own formulae

### Problem

On a Mac, people install command-line apps with Homebrew. Kaden has no Homebrew formula
and no PyPI package. A Mac user must clone the repository and install uv
(see [releases people can download](#releases-people-can-download), which ships Linux
packages only).

A Homebrew formula for a Python app is built from PyPI's files, so PyPI comes first.

### Proposal

#### PyPI, from the release workflow

- The release workflow (`.github/workflows/release.yml`) gains a `pypi` job after
  the GitHub release. It runs `uv build` (sdist and wheel) and `uv publish`, with PyPI's
  trusted publishing: the job has `id-token: write`, and no token is stored. The PyPI
  project `kaden` is created with this repository and workflow as its trusted publisher
  (a step the user does once on pypi.org).
- The package is the same `kaden` with its `desktop` extra, so
  `uv tool install "kaden[desktop]"` also works on Linux and macOS.
- Run by hand, the workflow builds but does not publish, as for the Linux packages.
- **Built:** the `pypi` job (after the GitHub release, so a release that fails its
  CHANGELOG check is not published; run by hand it builds and runs the wheel), the source
  package limited to Kaden (`only-include`: a Briefcase build's environments left in the
  checkout made `uv build` refuse), the README's links made full GitHub addresses for
  PyPI's page, and `tests/test_packaging.py`. Not tried on TestPyPI: its trusted
  publisher would be a second one to set up, for a job whose build is tried each run.
  The name is claimed by the first tag: no upload by hand (it would take the version
  number from the release).

#### The tap

- A repository `K5031/homebrew-kaden` with `Formula/kaden.rb`. `brew install
  k5031/kaden/kaden` finds it with no `brew tap` first.
- The formula is Homebrew's standard Python application: `include
  Language::Python::Virtualenv`, `depends_on "python@3.14"`, a `resource` per Python
  dependency (sdists, as Homebrew's pip helper builds without binary wheels), and
  `virtualenv_install_with_resources`. That helper installs each resource and Kaden itself
  without resolving dependencies (`std_pip_args`), so what Kaden's metadata requires by
  name is not checked at install: the formula's own list is what gets installed.
- It installs plain `kaden`, not `kaden[desktop]`. The extra names `pyside6-essentials`,
  `pyside6-addons` and `sherpa-onnx`, which have no sdist Homebrew can build
  (`pyside6-*`, `shiboken6`, `sherpa-onnx-core` ship wheels only, per `uv.lock`), and
  Homebrew's `pyside` formula does not provide those distribution names. The desktop's
  pure-Python needs (`qasync`, `pygments`) are listed as resources by hand, and PySide6
  comes from `depends_on "pyside"` (Qt 6 and PySide6, bottled for Apple Silicon), whose
  modules the virtualenv sees through Homebrew's site-packages (unverified: the
  formula may need a `.pth` file for it, as homebrew-core formulae that use `pyside` do).
  Kaden checks no distribution metadata at run time, only imports, so this works.
- `brew update-python-resources` is run with `--exclude-packages` for what comes from
  formulae, and the hand-listed desktop resources are kept.
- Compiled dependencies of the base install, from `uv.lock`: `numpy`, `pillow`,
  `cryptography`, `cffi`, `pyyaml`, `lxml`, `regex`, `charset-normalizer` (pure wheel
  fallback), and Rust ones `pydantic-core`, `rpds-py`, `jiter` and `primp` (from `ddgs`;
  Rust plus BoringSSL, so also `cmake` and `go` at build time, unverified). Those Homebrew
  has formulae for (`numpy`, `pillow`, `cryptography`, `libyaml`-backed `pyyaml`;
  unverified each) are `depends_on`; the rest build from sdist, with
  `depends_on "rust" => :build` and `libxml2`/`libxslt` for `lxml`, as homebrew-core's
  Python apps do. `primp` is the hardest: if it does not build, `ddgs` is left out: it is
  imported only when Kaden's own web search runs (`tools/shell_files/web.py`), so that
  tool fails with an import error while the provider's web search still works. Saying so
  plainly is a small code change.
- The resources are generated, not written: `brew update-python-resources kaden` after
  the version and checksum change. A workflow in the tap does that when a release is
  published (a `repository_dispatch` from Kaden's release workflow), opens a pull
  request, and runs `brew test-bot` on macOS.
- `test do` runs `kaden --help` and checks the version.
- `kaden`, `kd` and `kaden-desktop` are installed. The app starts from the
  terminal. A Launchpad entry comes with the cask, later.

#### Not now

- **The voice.** `sherpa-onnx` ships binary wheels. Building it from its sdist builds
  onnxruntime (CMake, a long build, and whether it works under Homebrew is unverified).
  The formula installs without the voice. Turning voice on then says it needs
  `uv tool install "kaden[desktop]"` (today a missing `sherpa_onnx` fails at import when
  the voice starts; that message is a small code change). If the build turns out to
  work, the voice goes in.
- **A cask** for a `.dmg`: once one is signed (see
  [macOS, the rest](platforms.md#macos-the-rest)).
- **homebrew-core.** It requires a notable project (stars, users) and builds from source
  on its own CI. The user's tap first.

### Alternatives considered

- **The formula installs with `uv tool install` or pip with wheels.** One line, all wheels
  (voice included), and fast. But Homebrew's rules and `brew audit` expect resources with
  checksums, and an install that downloads at install time cannot be reproduced or cached
  as a bottle. In a private tap it would work (unverified whether Homebrew's build sandbox
  allows the network), but it is the pattern Homebrew asks formulae not to use.
- **PySide6 as a resource.** Its sdist builds Qt bindings against a Qt install. Homebrew's
  `pyside` formula already has that, bottled.
- **No PyPI, the formula builds from the GitHub tag's tarball.** Possible for Kaden itself,
  but its dependencies still come from PyPI, and PyPI is wanted anyway (`uv tool install`).
- **A cask only (the `.dmg`).** The usual way for a GUI app, but it waits for signing.
  Unsigned casks trip Gatekeeper on every update.

### Acceptance criteria

- Pushing a version tag publishes `kaden` to PyPI with no token in the repository's
  secrets, and `uv tool install "kaden[desktop]"` from PyPI starts the app on Linux.
- On a Mac with Homebrew, `brew install k5031/kaden/kaden` installs from bottles where
  Homebrew has them, and `kaden --help` and `kaden-desktop` run.
- A new release opens a pull request in the tap with the new resources, and
  `brew test-bot` passes on it.

### Risks

- Python 3.14 versus Homebrew's: if `pyside` and `numpy` are built for another
  `python@3.x`, the formula must use that one (unverified which `pyside` uses today).
- The resource list is long (Kaden's dependencies pull in about 80 packages). A
  dependency with a broken sdist breaks the formula until it is pinned.
- Rust builds make an install from source slow when no bottle exists. A tap has no
  bottles unless its CI uploads them (`brew test-bot` with `brew pr-pull`, unverified for
  a user tap).
- A PyPI name, once published, is held by the project: the first release should be one
  the user is happy to have public.

### Implementation plan

Files: `.github/workflows/release.yml` (a `pypi` job; a dispatch to the tap),
`pyproject.toml` (sdist includes; the project's links), `README.md` and
`docs/getting-started.md` (install with `uv tool` and Homebrew), and a new repository
`K5031/homebrew-kaden` (`Formula/kaden.rb`, `.github/workflows/update.yml`,
`.github/workflows/tests.yml`).

1. Done: `tests/test_packaging.py` builds both packages (the wheel from the sdist) and
   checks the wheel holds Kaden's every file; the `pypi` job runs the wheel's
   `kaden --help` with the desktop extra.
2. Done: the `pypi` job (not tried on TestPyPI, above).
3. The tap repository with a formula written by `brew create --python` and
   `brew update-python-resources`, installed on a Mac (the runner, then the user's).
4. The dispatch from Kaden's release to the tap's update workflow.
5. Docs.

Open questions for the user:
- ~~Create the PyPI project `kaden` now, or at the first release?~~ At the first release,
  from the workflow (the user, 2026-11-30).
- Without the voice in the Homebrew install for now: fine?
- Create the `K5031/homebrew-kaden` repository (it must be made by you, on GitHub)?

## A scripted README demo

Status: proposed — paused by the user (2026-11-27); a script in the repo records the real desktop app working through a scripted task, so the demo can be redone when the UI changes

### Problem

The README shows still screenshots. What sets Kaden apart (steps folding as it works, a
permission card, a summary at the end) only shows in motion. A screen recording made by
hand goes stale with every UI change, shows whatever is in the user's data folder, and
costs model calls each time it is redone.

### Proposal

`scripts/readme_demo.py` records a demo with no display, no model and none of the user's
data, and writes `docs/images/demo-light.gif`, `demo-dark.gif` and `demo.mp4`.

- **The real app, drawn offscreen.** `QT_QPA_PLATFORM=offscreen`, the app styled by
  `theme.apply`, and a real `MainWindow` with its `Controller`, set up in-process as
  `tests/test_desktop_window.py` does (`open_window`). The offscreen platform renders
  widgets and `QWidget.grab()` returns their pixels (checked here with PySide6 on this
  machine), so no Xvfb is needed. The window is 1280 × 800.
- **A stand-in model.** `tests.fakes.core.ScriptedCore` replays the scene's steps, with
  `Step.chunks` and `Step.delay` so replies stream at a readable pace. Its tool calls are
  real calls to the built-in Tools module (`shell_files`), in a temporary work folder, so
  steps show real output. Memory is the real SQLite module in its own temporary data
  folder. Nothing touches `~/.kaden` or a keychain entry.
- **The script drives the window as a person would:** it types into the composer and
  sends, waits for each card or step with the tests' `eventually`, and clicks the card's
  button by its text. A drawn pointer (a small arrow painted onto each frame) moves to a
  button before it is clicked, since an offscreen window has no cursor.
- **Frames.** A `QTimer` grabs the window 25 times a second (the grab has to run on the
  GUI thread); each frame is composited onto a plain backdrop (the window's rounded
  corners are transparent) and handed to a writer thread through a queue. The thread
  writes it as raw BGRA to ffmpeg's standard input (`-f rawvideo`), so no frame files
  pile up and a slow ffmpeg (1280 × 800 at 25 fps is about 100 MB/s) never blocks the
  event loop the scene's timing runs on. A frame that comes late repeats the last one,
  keeping the timing true.
- **Outputs.** The MP4 (H.264, `yuv420p`) at full size, for uploading where the README
  embeds video. GIFs at 960 px wide, 15 fps, encoded in ffmpeg's two passes
  (`palettegen`, then `paletteuse`, in one command with `split`), one per theme for the
  README's `<picture>` light/dark switch.
- **Honesty.** The README says, under the demo, that the replies are scripted and the
  steps are real.

#### The scene (about 40 s)

1. The empty new chat. The user types "Make me a little lighthouse game in one HTML
   file" and sends.
2. Thinking streams, then steps run and fold as they finish: read the folder, write
   `lighthouse.html` (a short real game from the script), read it back to check it.
3. Writing the file opens a permission card; the pointer clicks **Always allow …** (the
   button reads "Always allow" and the rule; the script matches it by that prefix).
4. The steps fold into one line ("3 steps"); the summary reply streams.
5. Maybe: the Ambient switch flipped, showing the life's view (open question).

### Alternatives considered

- **A screen recording made by hand** (OBS, Spectacle). Shows the real desktop, but it
  is redone by hand at every UI change, may show the user's data, and costs model calls.
- **Xvfb and a screen recorder.** A real X display, so window decorations and the cursor
  come for free; but this machine has no Xvfb, and it records under X11, not the
  Wayland session users see. The app draws its own frame, so the offscreen grab loses
  nothing that matters.
- **A real model with a fixed prompt.** Real replies, but every take costs money and
  differs, and a replay of a script is what makes it redoable at all.
- **Frames saved as PNG files, joined afterwards.** Simple to debug, but ~1 000 large
  files per take; piping to ffmpeg does the same in one step. Kept as a `--frames` flag
  only if debugging needs it.
- **gifski for the GIF.** Higher quality on gradients, but another tool to install; the
  UI is flat colours, where ffmpeg's palette passes do well.

### Acceptance criteria

- `uv run python scripts/readme_demo.py` makes the three files on Linux with ffmpeg on
  `PATH`, in about the scene's length, touching nothing outside its temporary folders
  and `docs/images/`.
- Two runs give the same scene (the same frames up to timing jitter).
- The GIFs stay small enough for a README (aim: under 8 MB each; GitHub's exact limit for
  repository images is unverified).
- A change to the UI needs no change to the script unless a button's text or the flow
  changes; the script fails clearly (which step it waited for) when it does.

### Risks

- **Fonts offscreen.** The offscreen platform can miss fonts; the frames are checked
  against the app on screen, and the script sets the same font the app uses.
- **Timing.** The grab timer and the scripted streaming share the event loop; a slow
  machine drops frames, which repeat, so motion stutters rather than speeds up.
- **The script ages.** It relies on button texts (the "Always allow" prefix) and the
  composer; a flow change breaks it, loudly.
- **Embedding the MP4.** GitHub plays a video uploaded through its web editor in a
  README (unverified for the current GitHub); the GIF works everywhere.

### Implementation plan

The script is a tool, not a feature: one smoke test (`tests/test_readme_demo.py`) runs
the scene with ffmpeg replaced by a sink that counts frames, and checks it reaches the
summary and writes nothing outside its folders.

Steps:
1. `scripts/readme_demo.py`: set up the runtime (ScriptedCore, shell_files, SQLite
   memory, temporary folders, the `allow_read_only` policy, so reads pass and the write
   asks), the window, the grab timer and the ffmpeg pipe.
2. The scene as data at the top of the script: the user's text, the model's steps, the
   clicks.
3. The pointer overlay and the backdrop.
4. Run it in both themes; add the GIFs to the README with the scripted-replies line.
5. `docs/development.md`: how to redo the demo; sizes, fps and the scene as constants in
   the script.

#### Open questions for the user

- Is the scene right, or should it show something else (Continuous, voice, memory)?
- Should the Ambient switch be in it (about 8 s more)?
- The desktop app, or Air, which `kaden-desktop` opens by default ([one box for Ambient](air.md#one-box-for-ambient))?
- GIF in the README with the MP4 linked, or the MP4 embedded with the GIF as fallback?
