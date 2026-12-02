"""The board: a window of the life's where it writes Markdown with math, as its Board tool's
calls say. The Markdown is made HTML here, each formula left as its TeX in an element;
the page typesets those with KaTeX, bundled with Kaden. Shown in Qt's web engine, the
board add-on. See .agents/notes/proposed/2026-12-01-the-board.md."""

from __future__ import annotations

import html as html_text
import importlib
import logging
import os
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QUrl
from PySide6.QtGui import QCloseEvent
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtWidgets import QVBoxLayout, QWidget

from kaden.frontends.desktop import syntax, theme

logger = logging.getLogger(__name__)

KATEX = Path(__file__).parent / "katex"
ENGINE = "PySide6.QtWebEngineWidgets"  # the add-on's: the board shows only with it
NO_GPU = "--disable-gpu"  # Chromium's flag: the board's pages drawn on the CPU


def available() -> bool:
    """Whether Qt's web engine is installed. Does not import it."""
    try:
        return find_spec(ENGINE) is not None
    except (ImportError, ValueError):
        return False


loaded = False  # Qt's web engine loaded at start: the board shows only then


def load_engine() -> None:
    """Load Qt's web engine, where installed, as it must be: before the QApplication is
    made, with OpenGL contexts shared. One that does not load (a system library missing)
    leaves the app without a board."""
    global loaded
    if not available():
        return
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    # Drawn on the CPU: a board is a page of text and formulas, and a GPU driver (Mesa's)
    # crashed drawing it in Qt Quick's renderer. Only the board uses Qt Quick.
    QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
    if NO_GPU not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join([*flags, NO_GPU])
    try:
        importlib.import_module(ENGINE)
    except ImportError as e:
        logger.warning("Qt's web engine did not load, so there is no board: %s", e)
        return
    loaded = True


def _highlight(code: str, language: str, _attrs: Any) -> str:
    """A code block in the chat's syntax colours (syntax.spans), escaped; "" (plain, as
    markdown-it escapes it) for a language not named or not known."""
    found: list[tuple[int, int, str]] = []
    for start, length, kind in syntax.spans(code, language):
        if found and start < sum(found[-1][:2]):
            continue  # before what is placed already (a lexer's offsets starting again)
        if found and found[-1][2] == kind and sum(found[-1][:2]) == start:  # one piece
            start, length = found[-1][0], found.pop()[1] + length
        found.append((start, length, kind))
    if not found:
        return ""
    out, at = [], 0
    for start, length, kind in found:
        out.append(html_text.escape(code[at:start]))
        out.append(f'<span class="tok-{kind}">'
                   f'{html_text.escape(code[start:start + length])}</span>')
        at = start + length
    out.append(html_text.escape(code[at:]))
    return "".join(out)


def _markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "highlight": _highlight})
    md.enable("table").enable("strikethrough")
    # A formula's dollar signs hug it ($a + b$): "costs $5 and $10" stays text.
    md.use(dollarmath_plugin, allow_labels=False, allow_space=False, double_inline=True)

    def inline(_renderer: Any, tokens: Any, i: int, *_: Any) -> str:
        return f'<span class="math inline">{html_text.escape(tokens[i].content)}</span>'

    def display(_renderer: Any, tokens: Any, i: int, *_: Any) -> str:
        tex = html_text.escape(tokens[i].content.strip())
        return f'<div class="math display">{tex}</div>\n'

    def display_in_line(_renderer: Any, tokens: Any, i: int, *_: Any) -> str:
        tex = html_text.escape(tokens[i].content.strip())
        return f'<span class="math display">{tex}</span>'

    def nothing(*_: Any) -> str:
        return ""

    def picture(_renderer: Any, tokens: Any, i: int, *_: Any) -> str:
        return html_text.escape(tokens[i].content)  # its words: the board loads nothing
    md.add_render_rule("math_inline", inline)
    md.add_render_rule("math_inline_double", display_in_line)
    md.add_render_rule("math_block", display)
    # Links are their words: one followed would take the board away from what it shows.
    md.add_render_rule("link_open", nothing)
    md.add_render_rule("link_close", nothing)
    md.add_render_rule("image", picture)
    return md


_MD = _markdown()


def html(text: str) -> str:
    """The board's Markdown as HTML: what the agent wrote as HTML shows as text, and each
    formula is its TeX, escaped, in a `math inline` or `math display` element."""
    return _MD.render(text)


# KaTeX typesets each formula in place; one it cannot read shows as its source, in red.
_SCRIPT = """
for (const el of document.querySelectorAll(".math")) {
  katex.render(el.textContent, el, {displayMode: el.classList.contains("display"),
                                    throwOnError: false});
}
"""


def page(text: str, *, dark: bool) -> str:
    """The whole page: the board's HTML in the theme's colours, with KaTeX, read from the
    page's base folder (KATEX)."""
    colors, code = (theme.DARK if dark else theme.LIGHT), syntax.colors(dark)
    if theme.current().dark == dark:
        colors, code = theme.current(), theme.code_colours()  # a custom theme's own
    tokens = "\n".join(f"  .tok-{kind} {{ color: {color}; }}"
                       for kind, color in code.items())
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="katex.min.css">
<script src="katex.min.js"></script>
<style>
  html {{ color-scheme: {"dark" if dark else "light"}; }}
  body {{ background: {colors.bg}; color: {colors.text}; margin: 28px 36px;
         font: 17px/1.55 system-ui, sans-serif; }}
  .math.display {{ margin: 1em 0; overflow-x: auto; }}
  .katex {{ font-size: 1.15em; }}
  table {{ border-collapse: collapse; }}
  th, td {{ border: 1px solid {colors.line}; padding: 4px 10px; }}
  code, pre {{ background: {colors.card}; border-radius: 4px; }}
  pre {{ padding: 8px 12px; overflow-x: auto; }}
{tokens}
</style></head>
<body>{html(text)}<script>{_SCRIPT}</script></body></html>"""


def web_view() -> QWidget:
    """Qt's web engine view (the add-on's). Imported only here, when a board is shown."""
    from PySide6.QtWebEngineWidgets import QWebEngineView

    return QWebEngineView()


class BoardWindow(QWidget):
    """"{name}'s board": shows what a call wrote, replacing what it showed, until a call
    closes it (or the user does). Its view, Chromium's, is made when it is first shown
    and freed when it closes."""

    def __init__(self, name: str, view: Callable[[], QWidget] = web_view) -> None:
        super().__init__()
        self.setWindowTitle(f"{name}'s board")
        self.resize(720, 560)
        self._make_view = view
        self._view: QWidget | None = None
        self._text = ""  # what it shows
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def write(self, text: str) -> None:
        self._text = text
        if self._view is None:
            self._view = self._make_view()
            self._layout.addWidget(self._view)
        self._draw()
        self.show()
        self.raise_()

    def _draw(self) -> None:
        shown: Any = self._view
        shown.setHtml(page(self._text, dark=theme.current().dark),
                      QUrl.fromLocalFile(str(KATEX) + "/"))

    def close_board(self) -> None:
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._view is not None:
            self._view.deleteLater()
            self._view = None
        super().closeEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        """In the theme's colours: drawn again when they change."""
        if event.type() == QEvent.Type.PaletteChange and self._view is not None:
            self._draw()
        super().changeEvent(event)
