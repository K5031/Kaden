# Getting started

## What you need

- Linux or macOS. On macOS there is no ready-made download yet: install it with uv
  (below); its tests run on macOS, but it has not been tried on a Mac by hand. Windows
  is not supported.
- An API key from one provider: [Anthropic](https://platform.claude.com/) (Claude),
  [DeepSeek](https://platform.deepseek.com/) or [OpenAI](https://platform.openai.com/).
  Or no key, with a model on your own computer: see
  [A model on your computer](settings.md#a-model-on-your-computer).

## Install

On Ubuntu 24.04 and 26.04, Fedora 44 and Arch, download the package for your
system from the [latest release](https://github.com/K5031/Kaden/releases/latest) and
install it:

| Your system | Download | Install |
|---|---|---|
| Ubuntu 24.04 or 26.04 | the `.deb` named for it (`noble`, `resolute`) | open it, or `sudo apt install ./kaden-desktop_*.deb` |
| Fedora 44 | the `.rpm` | open it, or `sudo dnf install ./kaden-desktop-*.rpm` |
| Arch | the `.pkg.tar.zst` | `sudo pacman -U kaden-desktop-*.pkg.tar.zst` |

Kaden is then in your apps, and `kaden` (or `kd`) starts it from a terminal. A new
release is installed the same way, over the old one.

### With uv, from PyPI

On other systems, install the released version with [uv](https://docs.astral.sh/uv/).
This needs Python 3.12 or newer (the app is tested on 3.13):

```bash
uv tool install --python 3.13 "kaden[desktop]"
kaden
```

This puts the `kaden` command on your PATH, and `kd`, a shorter name for the same thing.
The `desktop` extra installs what the [desktop app](desktop-app.md) needs; without it,
Kaden can only be [driven by another program](headless.md). A new release:
`uv tool upgrade kaden`.

### From source

To follow changes before they are released, install from a checkout, with the same
Python and uv:

```bash
git clone https://github.com/K5031/Kaden.git
uv tool install --python 3.13 --editable "Kaden[desktop]"
```

For the [natural voice](desktop-app.md#a-natural-voice), which Kaden then installs itself
from its settings, use Python 3.14 instead (`--python 3.14`).

**Updating.** `git pull` in the `Kaden` folder updates the code. When an update adds a
library, install again with `--reinstall` added, then restart Kaden. If you skip it, the
app may not start; started with `kaden` in a terminal, it says which library is missing:

```bash
uv tool install --python 3.13 --editable "Kaden[desktop]" --reinstall
```

Without uv, use a virtual environment (systems such as Arch refuse a system-wide
`pip install`):

```bash
python -m venv ~/.venvs/kaden
~/.venvs/kaden/bin/pip install "kaden[desktop]"
~/.venvs/kaden/bin/kaden
```

## Add your API key

Either export it in your shell profile (`~/.bashrc`, `~/.zshrc`):

```bash
export ANTHROPIC_API_KEY=sk-ant-...     # or DEEPSEEK_API_KEY / OPENAI_API_KEY
```

or start Kaden without one: a welcome window asks for your provider and the key, which is
stored in your system's keychain (see [First start](desktop-app.md#first-start)).
Kaden uses Claude unless you choose another provider.

## First run

```bash
kaden
```

[Air](air.md) opens: one box for talking with Ambient, who lives on your computer. If
no API key is set yet, its settings open on **Provider** for you to paste one. Type and
press Enter.

For work chats in a window of their own, switch to the [desktop app](desktop-app.md)
(**Settings → Kaden** in Air). There, each chat works in one folder, its
**work folder**: click **Choose folder** and pick one made for it, such as
`~/kaden-work`. By default the agent does what it likes inside that folder, and a quick
automatic check decides about anything outside it; what it does not allow, the agent
asks you about in its reply (see [Permissions](settings.md#permissions)).

Type a message and press Enter. The agent can run commands, work with files and search the
web; when it wants to do something it should not decide alone, it asks you first.

Next: [Using Kaden](using-kaden.md).

## Spending

Every message costs money with your provider. Ambient's own time has a daily amount
(**Settings → Ambient** in Air). In the desktop app, set a spending limit in Settings (the
gear at the bottom left) before longer sessions; Kaden stops when it is reached. See
[Settings](settings.md).
