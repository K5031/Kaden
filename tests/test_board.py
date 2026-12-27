"""The board's window: Markdown made HTML in Python, its math left as TeX for KaTeX in
the page (.agents/notes/the-board.md#the-life-writes-on-a-board)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from kaden.frontends.desktop import board


@pytest.fixture(autouse=True)
def engine_state(monkeypatch):
    """Loading the engine changes the process: what loaded, Chromium's flags, Qt Quick's
    renderer. Each test's stays its own."""
    from PySide6.QtQuick import QQuickWindow

    monkeypatch.setattr(board, "loaded", board.loaded)
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "")
    backend = QQuickWindow.sceneGraphBackend()
    yield
    QQuickWindow.setSceneGraphBackend(backend)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_markdown_becomes_html_with_its_math_kept_as_tex():
    page = board.html("# Euler\n\nSo $e^{i\\pi} + 1 = 0$, and\n\n$$\\int_0^1 x\\,dx = "
                      "\\frac{1}{2}$$\n\n- *one* step")
    assert "<h1>Euler</h1>" in page and "<em>one</em>" in page
    assert '<span class="math inline">e^{i\\pi} + 1 = 0</span>' in page
    assert '<div class="math display">\\int_0^1 x\\,dx = \\frac{1}{2}</div>' in page


def test_math_is_not_read_as_markdown_and_html_is_not_run():
    """An underscore or star in TeX is not emphasis; the agent's HTML is shown as text."""
    page = board.html("$a_1 * b_2 * c$ and <script>alert(1)</script> and $x<y$")
    assert '<span class="math inline">a_1 * b_2 * c</span>' in page
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert '<span class="math inline">x&lt;y</span>' in page


def test_the_page_typesets_with_the_bundled_katex():
    """No network: KaTeX's files are Kaden's own."""
    page = board.page("$x$", dark=True)
    assert 'src="katex.min.js"' in page and 'href="katex.min.css"' in page
    assert (board.KATEX / "katex.min.js").is_file()
    assert any((board.KATEX / "fonts").glob("KaTeX_Main-Regular.woff2"))
    assert "http" not in page.split("<body")[0]


def test_the_board_window_shows_writes_and_closes(qapp):
    """A call's text replaces what it showed; close hides it. The view is made when it is
    first shown."""
    made: list = []
    fake = fake_view_class()

    def view():
        made.append(fake())
        return made[-1]
    window = board.BoardWindow("Ahri", view)
    assert window.windowTitle() == "Ahri's board" and not made
    window.write("$x$")
    assert window.isVisible() and len(made) == 1 and "math inline" in made[0].html
    window.write("Now $y$")
    assert len(made) == 1 and ">y<" in made[0].html and ">x<" not in made[0].html
    window.close_board()
    assert not window.isVisible()
    window.write("again")
    assert window.isVisible()
    window.close_board()


def fake_view_class():
    from PySide6.QtWidgets import QLabel

    class FakeView(QLabel):
        html = ""

        def setHtml(self, html: str, base: object = None) -> None:
            self.html = html
    return FakeView


def test_the_desktop_shows_boards_only_with_the_web_engine_loaded(monkeypatch):
    """Without the add-on, or with one that did not load, the life is not offered the
    Board tool: nothing would show it."""
    from kaden.frontends import desktop

    monkeypatch.setattr(board, "loaded", False)
    assert desktop.shows() == ("expression",)
    monkeypatch.setattr(board, "loaded", True)
    assert desktop.shows() == ("expression", "board")


def test_the_web_engine_is_loaded_before_the_app_is_made(monkeypatch):
    """Qt's rule: QtWebEngineWidgets is imported, and OpenGL contexts shared, before the
    QApplication; nothing is loaded without the add-on, and one that fails to load (a
    missing system library) leaves Kaden starting without a board."""
    import importlib

    from PySide6.QtCore import QCoreApplication, Qt

    loaded: list[str] = []
    monkeypatch.setattr(importlib, "import_module", lambda name: loaded.append(name))
    monkeypatch.setattr(board, "loaded", False)
    monkeypatch.setattr(board, "available", lambda: False)
    board.load_engine()
    assert loaded == [] and not board.loaded
    monkeypatch.setattr(board, "available", lambda: True)
    board.load_engine()
    assert loaded == [board.ENGINE] and board.loaded
    assert QCoreApplication.testAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    def broken(name: str) -> None:
        raise ImportError("libnss3.so: cannot open shared object file")
    monkeypatch.setattr(importlib, "import_module", broken)
    monkeypatch.setattr(board, "loaded", False)
    board.load_engine()
    assert not board.loaded


def test_dollar_amounts_stay_text():
    """A price is not math: math's dollar signs hug their formula."""
    page = board.html("It costs $5 and $10 today, so $a + b$ and $5$.")
    assert "It costs $5 and $10 today" in page
    assert '<span class="math inline">a + b</span>' in page
    assert '<span class="math inline">5</span>' in page


def test_double_dollars_in_a_line_stay_in_its_paragraph():
    page = board.html("Text $$x^2$$ more")
    assert page.strip() == ('<p>Text <span class="math display">x^2</span> more</p>')


def test_links_and_pictures_are_text():
    """The board is not a browser: a link would take the board away from what it shows,
    and a picture from the web does not load in it."""
    page = board.html("[the docs](https://example.com) and ![a cat](https://e.com/c.png)")
    assert "<a" not in page and "<img" not in page
    assert "the docs" in page and "a cat" in page


def test_closing_the_board_drops_its_view(qapp):
    """Chromium's view is freed when the board closes, by the agent or the user, and made
    again when it writes."""
    made: list = []
    fake = fake_view_class()

    def view():
        made.append(fake())
        return made[-1]
    window = board.BoardWindow("Ahri", view)
    window.write("$x$")
    window.close_board()
    assert window._view is None
    window.write("$y$")
    assert len(made) == 2
    window.close()  # by the user
    assert window._view is None


def test_a_theme_change_redraws_the_board(qapp):
    made: list = []
    fake = fake_view_class()

    def view():
        made.append(fake())
        return made[-1]
    window = board.BoardWindow("Ahri", view)
    window.write("$x$")
    made[0].html = ""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    QApplication.sendEvent(window, QEvent(QEvent.Type.PaletteChange))
    assert "math inline" in made[0].html
    window.close_board()


def test_code_is_coloured_as_in_the_chat():
    """A block that names its language gets the chat's syntax colours; one that does not,
    or names one unknown, stays plain; its text is escaped either way."""
    page = board.html('```python\ndef f(x):\n    return "a<b"  # hi\n```')
    assert '<span class="tok-keyword">def</span>' in page
    assert '<span class="tok-string">&quot;a&lt;b&quot;</span>' in page
    assert '<span class="tok-comment"># hi</span>' in page
    plain = board.html("```\nif x < 1: pass\n```")
    assert "tok-" not in plain and "if x &lt; 1: pass" in plain
    assert "tok-" not in board.html("```nosuchlanguage\nif x\n```")
    css = board.page("x", dark=False)
    assert ".tok-keyword" in css


def test_code_is_never_repeated_whatever_its_lexer_says():
    """Pygments' nodejsrepl lexer starts its offsets again on each line: a piece before
    what was written already is left plain, never written twice."""
    page = board.html("```nodejsrepl\n> x = 1\n1\n```")
    import re

    text = re.sub(r"<[^>]+>", "", page)
    assert text.count("x = 1") == 1


def test_the_board_is_drawn_without_the_gpu(monkeypatch):
    """A board is a page of text and formulas: drawn on the CPU, Qt Quick's software
    renderer and Chromium without its GPU, as the GPU driver crashed drawing it (Mesa's,
    in Qt Quick's renderer). The user's own Chromium flags are kept."""
    import importlib

    from PySide6.QtQuick import QQuickWindow

    monkeypatch.setattr(importlib, "import_module", lambda name: None)
    monkeypatch.setattr(board, "available", lambda: True)
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--lang=fr")
    board.load_engine()
    assert QQuickWindow.sceneGraphBackend() == "software"
    flags = __import__("os").environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert "--lang=fr" in flags and "--disable-gpu" in flags
    board.load_engine()  # once only
    assert __import__("os").environ["QTWEBENGINE_CHROMIUM_FLAGS"].split().count(
        "--disable-gpu") == 1


def live_view_class():
    """A stand-in for the web view that has a page to run scripts on, as Qt's has."""
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QLabel

    class Page:
        def __init__(self) -> None:
            self.scripts: list[str] = []

        def runJavaScript(self, script: str) -> None:
            self.scripts.append(script)

    class LiveView(QLabel):
        loadFinished = Signal(bool)

        def __init__(self) -> None:
            super().__init__()
            self.html, self.loads, self._page = "", 0, Page()

        def setHtml(self, html: str, base: object = None) -> None:
            self.html, self.loads = html, self.loads + 1

        def page(self) -> Page:
            return self._page
    return LiveView


def test_the_board_follows_the_writing_in_place_and_paced(qapp):
    """As she writes: the page loaded once, then its text replaced in place by a script
    (no reload, KaTeX kept), at most every RENDER_INTERVAL_MS with the latest text; the
    finished call drawn at once."""
    import time

    from kaden.frontends.desktop.messages import RENDER_INTERVAL_MS

    made: list = []
    live = live_view_class()

    def view():
        made.append(live())
        return made[-1]
    window = board.BoardWindow("Ahri", view)
    window.write("# Eu", streaming=True)
    shown = made[0]
    assert shown.loads == 1 and "Eu" in shown.html  # the first: the page itself
    shown.loadFinished.emit(True)
    for text in ("# Eul", "# Eule", "# Euler"):
        window.write(text, streaming=True)
    assert shown.page().scripts == []  # paced: none yet
    until = time.monotonic() + RENDER_INTERVAL_MS / 1000 * 3
    while time.monotonic() < until:  # Qt's loop, for its timer
        qapp.processEvents()
        time.sleep(0.01)
    [script] = shown.page().scripts
    assert "Euler" in script and shown.loads == 1  # the latest, in place
    window.write("# Euler\n\n$x$")  # finished: at once
    assert len(shown.page().scripts) == 2 and "math inline" in shown.page().scripts[-1]
    window.close_board()


def test_a_withdrawn_or_closed_board_and_a_page_that_failed(qapp):
    """A call withdrawn while written: what was there before, or no board when nothing
    was. Closed by the user while she writes: it stays closed until a call finishes. A page
    that did not load is drawn whole again, not left frozen."""
    made: list = []
    live = live_view_class()

    def view():
        made.append(live())
        return made[-1]
    window = board.BoardWindow("Ahri", view)
    window.write("first", streaming=True)
    window.withdraw()  # nothing finished before it
    assert not window.isVisible()
    window.write("done")
    window.write("next, ha", streaming=True)
    made[-1].loadFinished.emit(True)
    window.withdraw()
    assert window.isVisible() and window._text == "done"
    window.close()  # by the user
    window.write("more", streaming=True)
    assert not window.isVisible()
    window.write("finished")
    assert window.isVisible()
    shown = made[-1]
    shown.loadFinished.emit(False)  # the page did not load
    loads = shown.loads
    window.write("again")
    assert shown.loads == loads + 1  # drawn whole
    window.close_board()
