# Agent Note: A picture behind Continuous

Status: implemented — a custom theme may name an image that fills Continuous's view, dimmed under the text

## Problem

Continuous's view is lit from above in the theme's accent ([a view that feels lived
in](2026-11-29-a-view-that-feels-lived-in.md)), which every theme gets for free but no
one can make their own. The user wants a picture of their own behind it, as people do with
wallpapers and terminal backgrounds; that note passed on shipping an image because one
picture suits one theme. The user's own picture, chosen with their theme, does not have
that problem.

## Decision

- **In a custom theme** ([custom themes](2026-11-28-custom-themes.md)):
  `life_background`, the path of an image, relative to the theme's file unless absolute,
  and `life_background_dim`, how much of the theme's background lies over it, from 0 to
  1 (`theme.LIFE_DIM`, 0.65, when left out), so text keeps its contrast. A missing or
  unreadable image, or a dim out of range, is skipped and said in the theme's problems,
  as a wrong colour is; the rest of the theme applies.
- **Read with the theme** (`theme.read_themes`, in the thread that reads theme files,
  at start and on every change): the image is loaded there as a `QImage`, which is safe
  off the GUI thread, never on the event loop, and shrunk to at most 3840 px on its
  longest side (`theme.PICTURE_MAX`). A path that cannot be resolved (`~nobody`) is a
  problem of that theme, never of the others. `theme.life_background()` is the chosen
  custom theme's (`theme.LifeBackground`: the image and its dim), None for the built-in
  themes.
- **Drawn behind the view:** the window's main area is a `widgets.Backdrop`. In
  Continuous's view, with a picture, it draws the image scaled to cover it (cropped,
  never stretched, centred), then the theme's background at the dim over it; otherwise
  what the style sheet paints (the accent glow there, the flat background in the chats).
  It is scaled to the screen's own pixels (sharp at any pixel ratio) and kept for the
  image, size and ratio, so scrolling does not scale it again; a new size is scaled
  quickly at once and smoothly 150 ms after resizing stops (`widgets.RESCALE_MS`), so
  dragging the window's edge never waits on a smooth scale. Kaden ships no picture: it
  is the user's file.

## Alternatives considered

- **A setting in Settings with a file picker.** Easier to find, but a second place for
  how the app looks; themes already own that, and a picture goes with the colours chosen
  for it.
- **Stretching or tiling the image.** Distorts or repeats it; covering keeps its shape.
- **Blurring it.** Helps text further, but a blur costs a pass per size and loses the
  picture; the dim is enough and the user chooses how much.

## Consequences

- Anyone can give Continuous a place of their own with a picture and a line of JSON,
  saved and seen at once.
- The picture lives in memory decoded, at most 4K (about 33 MB), while its theme is
  read; while the window is resized it is briefly drawn rougher.
- Editing only the picture, not the theme file, is seen at the next theme reload: the
  theme folder's watcher follows the JSON files.
