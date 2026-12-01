# Kaden

An AI agent for your computer, in a desktop app. It runs commands, works with
files and searches the web, decides on its own only what is safe and asks you about the
rest, and stops at hard spending limits. Works with Anthropic, DeepSeek and
OpenAI-compatible models.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/K5031/Kaden/main/docs/images/empty-dark.png">
  <img src="https://raw.githubusercontent.com/K5031/Kaden/main/docs/images/empty-light.png" alt="The Kaden desktop app on a new chat">
</picture>

The [desktop app](https://github.com/K5031/Kaden/blob/main/docs/desktop-app.md), ready for a new chat.

- **Chats** in a folder you choose, with Claude Code's tools and ways: shell, files, web,
  plan mode, subagents, hooks and skills, and your project's `CLAUDE.md` or `AGENTS.md`.
- **Ambient:** a Kaden with a life of its own beside your chats, with its own name,
  memory, folder and daily amount. It does its own things, watches what it follows, can
  watch your screen with you, and talks to you when it wants to.
- **Voice:** talk with it, in a voice of your choice; with an NVIDIA GPU, a natural
  voice or one copied from a recording.
- **A desktop mascot** that shows what Kaden is doing and says what it says, and that
  you can type to.
- **Memory** that lasts across chats, and **permissions** it keeps when you always or
  never allow something.

A runtime drives four swappable modules (Core, Memory, Tools, Frontend); see
[`src/kaden/api.py`](https://github.com/K5031/Kaden/blob/main/src/kaden/api.py) and [`SPEC.md`](https://github.com/K5031/Kaden/blob/main/SPEC.md).

## Download

**[Get Kaden from the latest release](https://github.com/K5031/Kaden/releases/latest)**,
for Linux:

| Your system | Download | Install |
|---|---|---|
| Ubuntu 24.04 or 26.04 | the `.deb` named for it (`noble`, `resolute`) | open it, or `sudo apt install ./kaden-desktop_*.deb` |
| Fedora 44 | the `.rpm` | open it, or `sudo dnf install ./kaden-desktop-*.rpm` |
| Arch | the `.pkg.tar.zst` | `sudo pacman -U kaden-desktop-*.pkg.tar.zst` |

Then start **Kaden** from your apps. The first time, it asks which AI provider you use
(Anthropic, DeepSeek or OpenAI) and your key for it. `kaden` also starts it from a
terminal.

### With uv

On other systems, from PyPI. Requires Python 3.12+ (the app is tested on 3.13) and
[uv](https://docs.astral.sh/uv/):

```bash
uv tool install --python 3.13 "kaden[desktop]"
kaden
```

### From source

For the latest changes, or, on Python 3.14, the GPU voice, which Kaden then installs
itself:

```bash
git clone https://github.com/K5031/Kaden.git
uv tool install --python 3.13 --editable "Kaden[desktop]"
kaden
```

[Getting started](https://github.com/K5031/Kaden/blob/main/docs/getting-started.md) has the details.

Kaden works freely in the folder you choose for a chat; anything outside it gets a quick
automatic check, and Kaden asks you when it is unsure. Choose a folder made for it;
your home folder is too broad to count.

## Documentation

The [documentation](https://github.com/K5031/Kaden/blob/main/docs/README.md) covers getting started, using Kaden, settings, the
concepts behind it and development.

## Contributing

See [CONTRIBUTING.md](https://github.com/K5031/Kaden/blob/main/CONTRIBUTING.md).

## License

GNU Affero General Public License, version 3 or later; see [`LICENSE`](https://github.com/K5031/Kaden/blob/main/LICENSE). Contributions
need a signed [Contributor License Agreement](https://github.com/K5031/Kaden/blob/main/CLA.md).
