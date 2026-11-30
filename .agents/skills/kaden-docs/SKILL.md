---
name: kaden-docs
description: Write or update Kaden's user docs in docs/. Use when a change alters what a user sees or does (commands, keys, settings, defaults, limits), or when asked to write documentation.
---

# Writing Kaden's docs

`docs/` is the user wiki. Working records (designs, reasons, plans) go in
`.agents/notes/`, never here.

- **Which page:** the one for what the reader wants to do: `getting-started.md`
  (install, first run), `using-kaden.md` (doing things), `desktop-app.md` (the window,
  its buttons and keys), `settings.md` (each setting and when it applies), `concepts.md`
  (how Kaden works), `headless.md` (driving it from a program), `writing-modules.md`,
  `development.md` (contributors). `README.md` is the index.
- **Same change:** a change to commands, keys, settings, defaults or limits updates the
  affected page in the same commit. Search `docs/` for the old name or number first.
- **Style:** concise, plain language, second person ("you"), present tense. Name the
  control as the window shows it, in bold (**Spectator**). Say what happens and what it
  costs; leave out how it is built.
- **Links:** relative markdown links; `tests/test_agent_notes.py` checks they resolve.
