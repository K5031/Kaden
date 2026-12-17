"""The desktop app's look: one palette per system color scheme, a Qt style sheet built
from it, and the few icons the app draws itself.

A custom theme is a JSON file in the data folder's `themes/`, as Claude Code's: a base
(light or dark) and the colours over it, by the names of `Palette`'s fields and `code.<kind>`
for the code in replies (`read_themes`); it is chosen as `custom:<slug>`.

Widgets pick their styling with object names and dynamic properties (`primary`, `tone`,
`role`); custom-painted widgets read `current()` when they paint, so a change of the
system's light or dark setting restyles everything. The zoom scales the app font and every
font size in the style sheet.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget

from kaden.frontends.desktop import syntax


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str  # the conversation and dialogs
    side: str  # the sidebar
    card: str  # tool cards and the header group
    field: str  # text fields and the message box
    line: str  # hairlines and outlines
    track: str  # an off switch
    text: str
    muted: str  # secondary text
    accent: str
    accent_hover: str
    accent_soft: str  # the chosen item: the open conversation, a menu or list choice
    accent_text: str  # text on accent_soft
    on_accent: str  # text on accent
    ok: str
    warning: str
    error: str
    error_bg: str
    error_text: str
    bubble: str  # your messages
    select: str  # the open conversation in the sidebar
    composer: str  # the message box


LIGHT = Palette(
    dark=False, bg="#FFFFFF", side="#F5F5F7", card="#F5F5F7", field="#FFFFFF",
    line="#E3E3E8", track="#C9C9D2", text="#1B1B1F", muted="#6C6C78", accent="#5B5BD6",
    accent_hover="#4C4CC4", accent_soft="#EDEDFC", accent_text="#3E3EA8", on_accent="#FFFFFF",
    ok="#1F8A5B", warning="#9A5B00", error="#C62828", error_bg="#FDECEC",
    error_text="#8E1B1B", bubble="#EFEFF3", select="#E7E7EC", composer="#F4F4F7")
DARK = Palette(
    dark=True, bg="#1A1A1E", side="#131316", card="#232328", field="#202025",
    line="#2F2F36", track="#4A4A55", text="#ECECF0", muted="#9A9AA6", accent="#8C8CF5",
    accent_hover="#A3A3F8", accent_soft="#2A2A48", accent_text="#C9C9FF", on_accent="#14142B",
    ok="#4CC38A", warning="#F3C773", error="#F28B82", error_bg="#3B1F22",
    error_text="#F7B4AE", bubble="#2B2B31", select="#26262C", composer="#26262C")

ICONS = Path(__file__).parent / "icons"
THEMES_DIR = "themes"  # in the data folder: a custom theme per JSON file
CUSTOM = "custom:"  # a custom theme's choice: CUSTOM + its slug (its file's name)
COLOURS = tuple(f.name for f in fields(Palette) if f.name != "dark")
_HEX = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")


LIFE_DIM = 0.65  # of the theme's background over a picture behind Continuous's view
PICTURE_MAX = 3840  # px, its longest side once read: a 4K screen's width


@dataclass(frozen=True)
class LifeBackground:
    """A picture behind Continuous's view: read with its theme, off the GUI thread."""

    image: QImage
    dim: float  # how much of the theme's background lies over it, 0 to 1


@dataclass(frozen=True)
class Appearance:
    """What Settings changes of the look, at once (the theme in use and the zoom are
    choice() and zoom()): what chooses a theme, what sets the zoom, and the custom themes'
    folder (None: there is no data folder)."""

    choose: Callable[[str], None]
    set_zoom: Callable[[float], None]
    folder: Path | None


@dataclass(frozen=True)
class CustomTheme:
    name: str  # shown in the theme menu
    palette: Palette
    code: Mapping[str, str]  # the code colours it changes, by kind (syntax.colors)
    problems: tuple[str, ...]  # what of the file was skipped, and why
    life_background: LifeBackground | None = None


def read_themes(folder: Path) -> dict[str, CustomTheme]:
    """Blocking: the custom themes in `folder`, by slug; none when it does not exist. A
    name or colour that is wrong is skipped and said in `problems`; the rest applies."""
    themes = {}
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        problems: list[str] = []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            data, problems = {}, [f"not read: {e}"]
        if not isinstance(data, dict):
            data, problems = {}, ["not a JSON object"]
        base = data.get("base", "dark")
        if base not in ("light", "dark"):
            problems.append(f"base {base!r} is neither light nor dark")
            base = "dark"
        overrides = data.get("overrides", {})
        if not isinstance(overrides, dict):
            problems.append("overrides is not an object")
            overrides = {}
        colours: dict[str, str] = {}
        code: dict[str, str] = {}
        kinds = syntax.colors(dark=False)
        for key, value in overrides.items():
            kind = key.removeprefix("code.")
            if key not in COLOURS and not (key.startswith("code.") and kind in kinds):
                problems.append(f"no colour is named {key!r}")
            elif not isinstance(value, str) or not _HEX.fullmatch(value):
                problems.append(f"{key}: {value!r} is not #rrggbb or #rgb")
            else:
                hex_ = value.lower() if len(value) == 7 else "#" + "".join(
                    c * 2 for c in value[1:].lower())
                (code if key.startswith("code.") else colours)[kind] = hex_
        name = data.get("name")
        picture = _read_picture(data, path.parent, problems)
        themes[path.stem] = CustomTheme(
            name if isinstance(name, str) and name.strip() else path.stem,
            replace(DARK if base == "dark" else LIGHT, **colours), code, tuple(problems),
            picture)
    return themes


def _read_picture(data: Mapping[str, object], folder: Path, problems: list[str]
                     ) -> LifeBackground | None:
    """Blocking: the theme's picture for Continuous's view, if it names one that reads."""
    dim = data.get("life_background_dim", LIFE_DIM)
    if isinstance(dim, bool) or not isinstance(dim, int | float) or not 0 <= dim <= 1:
        problems.append(f"life_background_dim: {dim!r} is not a number from 0 to 1")
        dim = LIFE_DIM
    named = data.get("life_background")
    if named is None:
        return None
    if not isinstance(named, str) or not named.strip():
        problems.append(f"life_background: {named!r} is not a file's path")
        return None
    try:
        image = QImage(str((folder / Path(named).expanduser()).resolve()))
    except (OSError, RuntimeError, ValueError) as e:  # ~nobody, a NUL in the path
        problems.append(f"life_background: {named} could not be found: {e}")
        return None
    if image.isNull():
        problems.append(f"life_background: {named} could not be read as an image")
        return None
    if max(image.width(), image.height()) > PICTURE_MAX:  # scaled from often: kept small
        image = image.scaled(PICTURE_MAX, PICTURE_MAX, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return LifeBackground(image, float(dim))

_current = LIGHT
_code: Mapping[str, str] = {}  # the chosen custom theme's code colours
_life_background: LifeBackground | None = None  # the chosen custom theme's picture
_custom: dict[str, CustomTheme] = {}
THEMES = ("system", "light", "dark")  # "system" follows the desktop's color scheme
_choice = "system"
ZOOM_LEVELS = (0.67, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
_zoom = 1.0
_base_pt: float | None = None  # the app font's size before any zoom
BASE_PX = 15  # the app's text at 100%, in pixels: Claude's, whatever the desktop's is


def current() -> Palette:
    return _current


def choice() -> str:
    """The theme the user chose: one of THEMES, or CUSTOM + a custom theme's slug."""
    return _choice


def code_colours() -> dict[str, str]:
    """The colour of each kind of token in a reply's code, in the theme in use."""
    return {**syntax.colors(_current.dark), **_code}


def life_background() -> LifeBackground | None:
    """The picture behind Continuous's view in the theme in use, if it has one."""
    return _life_background


def custom() -> Mapping[str, CustomTheme]:
    return _custom


def set_custom(themes: Mapping[str, CustomTheme]) -> None:
    """The custom themes there are (read_themes); the chosen one is applied again by
    set_theme."""
    _custom.clear()
    _custom.update(themes)


def set_theme(app: QApplication, name: str) -> None:
    """Choose a theme; a custom one that is not there (its file gone) is System."""
    global _choice
    known = name in THEMES or name.removeprefix(CUSTOM) in _custom and name.startswith(CUSTOM)
    _choice = name if known else "system"
    apply(app)


def system_is_dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def zoom() -> float:
    return _zoom


def zoom_step(level: float, steps: int) -> float:
    """The level `steps` places up (positive) or down from `level`, stopping at the ends."""
    if steps > 0:
        return next((z for z in ZOOM_LEVELS if z > level), ZOOM_LEVELS[-1])
    return next((z for z in reversed(ZOOM_LEVELS) if z < level), ZOOM_LEVELS[0])


def set_zoom(app: QApplication, level: float) -> None:
    global _zoom
    _zoom = min(max(level, ZOOM_LEVELS[0]), ZOOM_LEVELS[-1])
    _style(app)


def apply(app: QApplication, dark: bool | None = None) -> None:
    """Style the app for `dark`, or for the chosen theme when None, at the zoom."""
    global _current, _code, _life_background
    chosen = _custom.get(_choice.removeprefix(CUSTOM)) if _choice.startswith(CUSTOM) else None
    if dark is None and chosen is not None:
        _current, _code, _life_background = chosen.palette, chosen.code, chosen.life_background
    else:
        if dark is None:
            dark = system_is_dark() if _choice == "system" else _choice == "dark"
        _current, _code, _life_background = DARK if dark else LIGHT, {}, None
    _style(app)


def _style(app: QApplication) -> None:
    """Style the app in the palette in use, at the zoom."""
    global _base_pt
    if _base_pt is None:
        screen = app.primaryScreen()
        _base_pt = BASE_PX * 72 / (screen.logicalDotsPerInch() if screen else 96)
    font = QFont(app.font())
    font.setPointSizeF(_base_pt * _zoom)
    app.setFont(font)
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setPalette(qt_palette(_current))
    app.setStyleSheet(style_sheet(_current, _base_pt * _zoom))


def follow_system(app: QApplication) -> None:
    """Restyle whenever the system switches between light and dark; a chosen light or
    dark theme stays."""
    app.styleHints().colorSchemeChanged.connect(lambda _: apply(app))


def qt_palette(c: Palette) -> QPalette:
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, color in ((roles.Window, c.bg), (roles.WindowText, c.text), (roles.Base, c.field),
                        (roles.AlternateBase, c.card), (roles.Text, c.text),
                        (roles.Button, c.bg), (roles.ButtonText, c.text),
                        (roles.Highlight, c.accent), (roles.HighlightedText, c.on_accent),
                        (roles.ToolTipBase, c.bg), (roles.ToolTipText, c.text),
                        (roles.PlaceholderText, c.muted), (roles.Link, c.accent),
                        (roles.Mid, c.line), (roles.Midlight, c.card), (roles.Light, c.bg),
                        (roles.Dark, c.track), (roles.Shadow, c.track)):
        palette.setColor(role, QColor(color))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(c.muted))
    return palette


# Alpha of the accent's glow at the top of Continuous's view, out of 255: faint, so text
# keeps its contrast.
LIFE_GLOW_DARK = 56
LIFE_GLOW_LIGHT = 30


def style_sheet(c: Palette, base_pt: float) -> str:
    small, side, title, heading = (f"{base_pt * f:.1f}pt" for f in (0.85, 0.92, 1.15, 1.45))
    body = f"{base_pt:.1f}pt"
    chevron = (ICONS / f"chevron-{'dark' if c.dark else 'light'}.svg").as_posix()
    glow = QColor(c.accent)  # Continuous's view: light from above, faint, in any theme
    glow.setAlpha(LIFE_GLOW_DARK if c.dark else LIFE_GLOW_LIGHT)
    lit = f"rgba({glow.red()}, {glow.green()}, {glow.blue()}, {glow.alpha()})"
    return f"""
QMainWindow, QDialog {{ background: {c.bg}; }}
QWidget#sidebar {{ background: {c.side}; }}
QSplitter::handle {{ background: {c.line}; }}
QScrollArea, QWidget#transcript {{ background: {c.bg}; border: none; }}
QFrame#sidePane {{ background: {c.side}; border: 1px solid {c.line}; border-right: none;
    border-top-left-radius: 10px; border-bottom-left-radius: 10px; }}
QFrame#sidePane QScrollArea, QWidget#paneContent {{ background: transparent; border: none; }}
QFrame#paneRow {{ border-radius: 8px; }}
QFrame#panelHeader {{ border-radius: 8px; }}
QFrame#panelHeader:hover {{ background: {c.card}; }}
QToolButton#panelToggle {{ color: {c.muted}; padding: 0; background: transparent; }}
QFrame#paneRow:hover, QFrame#paneRow:focus {{ background: {c.card}; }}
QLabel#paneThumb {{ background: {c.card}; border-radius: 6px; }}
QWidget#main[life="true"] {{ background: qradialgradient(cx: 0.5, cy: -0.15, radius: 1.1,
    fx: 0.5, fy: -0.15, stop: 0 {lit}, stop: 1 {c.bg}); }}
QWidget#main[life="true"] QScrollArea, QWidget#main[life="true"] QWidget#transcript,
QWidget#main[life="true"] QWidget#qt_scrollarea_viewport {{ background: transparent; }}
QToolTip {{ background: {c.bg}; color: {c.text}; border: 1px solid {c.line}; padding: 4px; }}

QLabel[tone="muted"], QLabel:disabled {{ color: {c.muted}; }}
QLabel[tone="ok"] {{ color: {c.ok}; }}
QLabel[tone="warning"] {{ color: {c.warning}; }}
QLabel[tone="error"] {{ color: {c.error}; }}
QLabel[role="strong"] {{ font-weight: 600; }}
QLabel[role="small"] {{ color: {c.muted}; font-size: {small}; }}
QLabel[role="title"] {{ font-size: {title}; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: {heading}; font-weight: 600; }}

QPushButton {{ background: {c.bg}; border: 1px solid {c.line}; border-radius: 8px;
    padding: 6px 12px; }}
QPushButton:hover {{ background: {c.card}; }}
QPushButton:pressed {{ background: {c.line}; }}
QPushButton:focus {{ border-color: {c.accent}; }}
QPushButton:disabled {{ color: {c.muted}; }}
QPushButton[primary="true"] {{ background: {c.accent}; color: {c.on_accent};
    border-color: {c.accent}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {c.accent_hover}; }}
QPushButton[primary="true"]:disabled {{ background: {c.accent_soft}; color: {c.accent_text};
    border-color: {c.accent_soft}; }}
QMessageBox QLabel#qt_msgbox_label {{ font-weight: 600; }}
QMessageBox QLabel#qt_msgbox_informativelabel {{ min-width: 320px; }}
QPushButton[danger="true"] {{ background: {c.error}; color: {c.bg}; border-color: {c.error};
    font-weight: 600; }}
QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px 6px;
    color: {c.muted}; }}
QToolButton:hover {{ background: {c.card}; color: {c.text}; }}
QLabel#reasoning {{ border: none; border-left: 2px solid {c.track}; padding: 2px 0 2px 12px; }}
QProgressBar {{ background: {c.line}; border: none; border-radius: 3px; }}
QProgressBar::chunk {{ background: {c.accent}; border-radius: 3px; }}
QFrame#attachment {{ background: {c.bg}; border: 1px solid {c.line}; border-radius: 8px; }}
QToolButton#removeAttachment {{ background: transparent; border-radius: 9px; padding: 0; }}
QToolButton#removeAttachment:hover {{ background: {c.select}; }}
QToolButton#send {{ background: transparent; border-radius: 8px; padding: 0; }}
QToolButton#send:hover {{ background: {c.select}; }}
QToolButton#send[active="true"] {{ background: {c.accent}; }}
QToolButton#send[active="true"]:hover {{ background: {c.accent_hover}; }}
QToolButton#modelPicker {{ color: {c.muted}; padding: 2px 6px; font-size: {small}; }}
QToolButton#modelPicker:hover {{ background: {c.select}; color: {c.text}; }}
QToolButton#modelPicker::menu-indicator {{ image: none; width: 0; }}
QToolButton#folderPicker {{ color: {c.text}; padding: 8px 14px; border: 1px solid {c.line};
    border-radius: 10px; }}
QToolButton#folderPicker:hover {{ background: {c.select}; }}
QToolButton#folderPicker::menu-indicator {{ image: none; width: 0; }}
QMenu#folderMenu {{ min-width: 260px; padding: 6px; }}
QMenu#folderMenu::item {{ padding: 8px 28px 8px 12px; border-radius: 6px; }}

QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {{ background: {c.field}; color: {c.text};
    border: 1px solid {c.line}; border-radius: 8px; padding: 5px 8px;
    selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border-color: {c.accent}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {c.muted}; background: {c.card}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {c.bg}; border: 1px solid {c.line};
    selection-background-color: {c.accent_soft}; selection-color: {c.accent_text}; }}

QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget#choices::item {{ border: 1px solid {c.line}; border-radius: 8px;
    padding: 8px 10px; margin: 2px 0; }}
QListWidget#choices::item:selected {{ border-color: {c.accent}; background: {c.accent_soft};
    color: {c.accent_text}; }}

QMenu {{ background: {c.bg}; border: 1px solid {c.line}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c.accent_soft}; color: {c.accent_text}; }}
QMenu::item:disabled {{ color: {c.muted}; }}
QMenu::separator {{ height: 1px; background: {c.line}; margin: 4px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c.track}; border: 2px solid transparent;
    border-radius: 5px; background-clip: padding; min-height: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QFrame#header {{ border: none; }}
QPushButton#nav {{ background: transparent; border: none; color: {c.text};
    padding: 7px 10px; text-align: left; font-size: {side}; border-radius: 8px; }}
QListWidget#conversations {{ font-size: {side}; }}
QLabel[role="header"] {{ font-size: {body}; font-weight: 600; }}
QPushButton#nav:hover {{ background: {c.select}; }}
QToolButton#menu {{ padding: 6px; border-radius: 8px; }}
QToolButton#menu:hover {{ background: {c.select}; }}
QToolButton#replyAction {{ padding: 3px; border-radius: 6px; }}
QToolButton#replyAction:hover {{ background: {c.select}; }}
QToolButton#codeCopy {{ padding: 3px; border-radius: 6px; background: transparent; }}
QToolButton#codeCopy:hover {{ background: {c.bubble}; }}
QToolButton#profile {{ color: {c.text}; padding: 6px 8px; }}
QToolButton#windowControl {{ padding: 6px; border-radius: 6px; }}
QDialog#settings {{ border: 1px solid {c.line}; }}
QFrame#settingsHeader {{ border-bottom: 1px solid {c.line}; }}
QFrame#settingRow {{ border-bottom: 1px solid {c.line}; }}
QWidget#settingsPage {{ background: {c.bg}; }}
QListWidget#settingsNav {{ margin-top: 12px; }}
QListWidget#settingsNav::item {{ padding: 0 10px; border-radius: 8px; }}
QListWidget#settingsNav::item:selected, QListWidget#settingsNav::item:hover {{
    background: {c.select}; color: {c.text}; }}
QListWidget#settingsNav::item:disabled {{ background: transparent; color: {c.muted}; }}
QToolButton#windowControl:hover {{ background: {c.select}; }}
QToolButton#titleControl, QToolButton#titleClose {{ padding: 0; border-radius: 0; }}
QToolButton#titleControl:hover {{ background: {c.select}; }}
QToolButton#titleClose:hover {{ background: {c.error}; }}
QToolButton#profile:hover, QToolButton#gear:hover {{ background: {c.select}; }}
QToolButton#profile::menu-indicator {{ image: none; width: 0; }}
QToolButton#menu::menu-indicator {{ image: none; width: 0; }}
QFrame#banner {{ background: {c.error_bg}; border-radius: 8px; }}
QFrame#banner QLabel {{ color: {c.error_text}; }}
QFrame#composer {{ background: {c.composer}; border: 1px solid {c.line}; border-radius: 14px; }}
QFrame#composer[focused="true"] {{ border-color: {c.track}; }}
QFrame#composer QPlainTextEdit {{ background: transparent; border: none; padding: 0; }}
QFrame#user {{ background: {c.bubble}; border-radius: 14px; }}
QFrame#user QLabel {{ color: {c.text}; }}
QFrame#user:disabled {{ background: transparent; border: 1px dashed {c.line}; }}
QFrame#user QLabel:disabled {{ color: {c.muted}; }}
QFrame#tool {{ background: transparent; border: none; border-top: 1px solid {c.line}; }}
QFrame#tool[first="true"] {{ border-top: none; }}
QWidget#stepThought {{ background: transparent; border-top: 1px solid {c.line}; }}
QWidget#stepThought[first="true"] {{ border-top: none; }}
QToolButton#stepArrow {{ background: transparent; border: none; padding: 0; }}
QFrame#stepsHeader {{ background: transparent; }}
QFrame#stepsBody {{ background: transparent; border: 1px solid {c.line}; border-radius: 10px; }}
QFrame#tool QPlainTextEdit {{ background: {c.bg}; }}
QFrame#prompt {{ background: {c.bg}; border: 1px solid {c.line};
    border-left: 3px solid {c.accent}; }}
QFrame#plan {{ background: {c.bg}; border: 1px solid {c.line}; border-radius: 10px; }}
QTextBrowser#reply {{ background: transparent; border: none; padding: 0; }}
"""


def mark(widget: QWidget, name: str, value: object) -> None:
    """Set a styling property and restyle the widget for it."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def icon(kind: str, color: str, size: int = 16) -> QIcon:
    """A line icon: "send" (an up arrow), "stop" (a square), "folder", "gear", "menu" (three
    lines), "plus", "microphone", "speaker", "copy", "check", "folded" and "unfolded" (chevrons), a plan step's "done", "todo" or "dropped", what a tool does
    (api.TOOL_ICONS: "message", "video", "write", "read", "web", "memory", "command",
    "screen"), or a window control:
    "minimize", "maximize", "restore", "close"."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), size / 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
               Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    s = size
    match kind:
        case "send":
            path = QPainterPath(QPointF(s * 0.5, s * 0.82))
            path.lineTo(s * 0.5, s * 0.18)
            path.moveTo(s * 0.22, s * 0.45)
            path.lineTo(s * 0.5, s * 0.18)
            path.lineTo(s * 0.78, s * 0.45)
            painter.drawPath(path)
        case "stop":
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(s * 0.3, s * 0.3, s * 0.4, s * 0.4), 1.5, 1.5)
        case "folder":
            path = QPainterPath(QPointF(s * 0.12, s * 0.78))
            path.lineTo(s * 0.12, s * 0.24)
            path.lineTo(s * 0.4, s * 0.24)
            path.lineTo(s * 0.5, s * 0.36)
            path.lineTo(s * 0.88, s * 0.36)
            path.lineTo(s * 0.88, s * 0.78)
            path.closeSubpath()
            painter.drawPath(path)
        case "gear":  # eight square teeth around a ring, and the hole
            painter.setPen(QPen(QColor(color), size / 11, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            centre = QPointF(s / 2, s / 2)
            outer, inner, teeth = s * 0.44, s * 0.33, 8
            path = QPainterPath()
            for i in range(teeth * 4):
                angle = math.radians(i * 360 / (teeth * 4) - 90 + 360 / (teeth * 8))
                radius = outer if i % 4 in (1, 2) else inner
                point = QPointF(centre.x() + radius * math.cos(angle),
                                centre.y() + radius * math.sin(angle))
                path.moveTo(point) if i == 0 else path.lineTo(point)
            path.closeSubpath()
            painter.drawPath(path)
            painter.drawEllipse(centre, s * 0.13, s * 0.13)
        case "menu":
            painter.setPen(QPen(QColor(color), size / 12, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            for y in (0.3, 0.5, 0.7):
                painter.drawLine(QPointF(s * 0.2, s * y), QPointF(s * 0.8, s * y))
        case "microphone":  # a capsule over a cradle and a stand
            painter.setPen(QPen(QColor(color), size / 11, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawRoundedRect(QRectF(s * 0.38, s * 0.12, s * 0.24, s * 0.44),
                                    s * 0.12, s * 0.12)
            painter.drawArc(QRectF(s * 0.26, s * 0.24, s * 0.48, s * 0.46), 180 * 16, 180 * 16)
            painter.drawLine(QPointF(s * 0.5, s * 0.7), QPointF(s * 0.5, s * 0.86))
        case "speaker":  # a cone and two waves
            painter.setPen(QPen(QColor(color), size / 11, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            path = QPainterPath(QPointF(s * 0.14, s * 0.4))
            for x, y in ((0.3, 0.4), (0.5, 0.22), (0.5, 0.78), (0.3, 0.6), (0.14, 0.6)):
                path.lineTo(s * x, s * y)
            path.closeSubpath()
            painter.drawPath(path)
            for radius in (0.17, 0.33):  # around the cone's mouth
                painter.drawArc(QRectF(s * (0.5 - radius), s * (0.5 - radius),
                                       s * radius * 2, s * radius * 2), -45 * 16, 90 * 16)
        case "plus":
            painter.setPen(QPen(QColor(color), size / 11, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(s * 0.5, s * 0.22), QPointF(s * 0.5, s * 0.78))
            painter.drawLine(QPointF(s * 0.22, s * 0.5), QPointF(s * 0.78, s * 0.5))
        case "done":  # a filled circle with the tick cut out of it
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(s / 2, s / 2), s * 0.44, s * 0.44)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color), size / 9, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            path = QPainterPath(QPointF(s * 0.31, s * 0.52))
            path.lineTo(s * 0.44, s * 0.65)
            path.lineTo(s * 0.69, s * 0.37)
            painter.drawPath(path)
        case "copy":  # two overlapping sheets
            painter.setPen(QPen(QColor(color), size / 12))
            painter.drawRoundedRect(QRectF(s * 0.36, s * 0.36, s * 0.46, s * 0.46), 2, 2)
            path = QPainterPath(QPointF(s * 0.24, s * 0.64))
            path.lineTo(s * 0.18, s * 0.64)
            path.lineTo(s * 0.18, s * 0.18)
            path.lineTo(s * 0.64, s * 0.18)
            path.lineTo(s * 0.64, s * 0.24)
            painter.drawPath(path)
        case "folded" | "unfolded":
            if kind == "folded":  # points right
                points = ((0.4, 0.26), (0.64, 0.5), (0.4, 0.74))
            else:  # points down
                points = ((0.26, 0.4), (0.5, 0.64), (0.74, 0.4))
            path = QPainterPath(QPointF(s * points[0][0], s * points[0][1]))
            for x, y in points[1:]:
                path.lineTo(s * x, s * y)
            painter.drawPath(path)
        case "check":
            painter.setPen(QPen(QColor(color), size / 10, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            path = QPainterPath(QPointF(s * 0.22, s * 0.52))
            path.lineTo(s * 0.42, s * 0.72)
            path.lineTo(s * 0.78, s * 0.3)
            painter.drawPath(path)
        # What a tool does (api.TOOL_ICONS), on Continuous's timeline.
        case "message":  # a speech bubble
            painter.setPen(QPen(QColor(color), size / 12))
            path = QPainterPath()
            path.addRoundedRect(QRectF(s * 0.16, s * 0.2, s * 0.68, s * 0.46), s * 0.12,
                                s * 0.12)
            painter.drawPath(path)
            tail = QPainterPath(QPointF(s * 0.34, s * 0.66))
            tail.lineTo(s * 0.28, s * 0.82)
            tail.lineTo(s * 0.5, s * 0.66)
            painter.drawPath(tail)
        case "video":  # a screen with a play mark
            painter.setPen(QPen(QColor(color), size / 12))
            painter.drawRoundedRect(QRectF(s * 0.14, s * 0.24, s * 0.72, s * 0.52), 2, 2)
            painter.setBrush(QColor(color))
            play = QPainterPath(QPointF(s * 0.43, s * 0.38))
            play.lineTo(s * 0.62, s * 0.5)
            play.lineTo(s * 0.43, s * 0.62)
            play.closeSubpath()
            painter.drawPath(play)
        case "write":  # a pencil
            path = QPainterPath(QPointF(s * 0.24, s * 0.76))
            path.lineTo(s * 0.3, s * 0.56)
            path.lineTo(s * 0.66, s * 0.2)
            path.lineTo(s * 0.8, s * 0.34)
            path.lineTo(s * 0.44, s * 0.7)
            path.closeSubpath()
            painter.setPen(QPen(QColor(color), size / 12))
            painter.drawPath(path)
        case "read":  # a page with lines
            painter.setPen(QPen(QColor(color), size / 12))
            painter.drawRoundedRect(QRectF(s * 0.24, s * 0.14, s * 0.52, s * 0.72), 2, 2)
            for y in (0.34, 0.5, 0.66):
                painter.drawLine(QPointF(s * 0.36, s * y), QPointF(s * 0.64, s * y))
        case "web":  # a globe
            painter.setPen(QPen(QColor(color), size / 12))
            centre = QPointF(s / 2, s / 2)
            painter.drawEllipse(centre, s * 0.34, s * 0.34)
            painter.drawEllipse(centre, s * 0.14, s * 0.34)
            painter.drawLine(QPointF(s * 0.16, s * 0.5), QPointF(s * 0.84, s * 0.5))
        case "memory":  # an open book: two pages from its spine
            painter.setPen(QPen(QColor(color), size / 12, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            for side in (-1, 1):
                page = QPainterPath(QPointF(s * 0.5, s * 0.3))
                page.quadTo(s * (0.5 + side * 0.18), s * 0.2, s * (0.5 + side * 0.38), s * 0.24)
                page.lineTo(s * (0.5 + side * 0.38), s * 0.76)
                page.quadTo(s * (0.5 + side * 0.18), s * 0.72, s * 0.5, s * 0.82)
                painter.drawPath(page)
            painter.drawLine(QPointF(s * 0.5, s * 0.3), QPointF(s * 0.5, s * 0.82))
        case "command":  # a prompt, >_
            path = QPainterPath(QPointF(s * 0.22, s * 0.3))
            path.lineTo(s * 0.42, s * 0.5)
            path.lineTo(s * 0.22, s * 0.7)
            painter.drawPath(path)
            painter.drawLine(QPointF(s * 0.5, s * 0.72), QPointF(s * 0.78, s * 0.72))
        case "screen":  # a monitor
            painter.setPen(QPen(QColor(color), size / 12))
            painter.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.48), 2, 2)
            painter.drawLine(QPointF(s * 0.5, s * 0.66), QPointF(s * 0.5, s * 0.8))
            painter.drawLine(QPointF(s * 0.34, s * 0.8), QPointF(s * 0.66, s * 0.8))
        case "todo" | "dropped":  # a dashed circle
            painter.setPen(QPen(QColor(color), size / 12, Qt.PenStyle.DashLine))
            painter.drawEllipse(QPointF(s / 2, s / 2), s * 0.42, s * 0.42)
        case "minimize":
            painter.drawLine(QPointF(s * 0.25, s * 0.5), QPointF(s * 0.75, s * 0.5))
        case "maximize":
            painter.drawRoundedRect(QRectF(s * 0.27, s * 0.27, s * 0.46, s * 0.46), 1, 1)
        case "restore":
            painter.drawRoundedRect(QRectF(s * 0.25, s * 0.37, s * 0.38, s * 0.38), 1, 1)
            path = QPainterPath(QPointF(s * 0.37, s * 0.37))
            path.lineTo(s * 0.37, s * 0.25)
            path.lineTo(s * 0.75, s * 0.25)
            path.lineTo(s * 0.75, s * 0.63)
            path.lineTo(s * 0.63, s * 0.63)
            painter.drawPath(path)
        case "close":
            painter.drawLine(QPointF(s * 0.3, s * 0.3), QPointF(s * 0.7, s * 0.7))
            painter.drawLine(QPointF(s * 0.7, s * 0.3), QPointF(s * 0.3, s * 0.7))
    painter.end()
    return QIcon(pixmap)


def avatar(letter: str, size: int = 22) -> QIcon:
    """A round badge with a letter: the profile picture of someone without one."""
    c = _current
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(c.accent))
    painter.drawEllipse(QRectF(0, 0, size, size))
    font = QFont(painter.font())
    font.setPixelSize(int(size * 0.5))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor(c.on_accent))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, letter[:1].upper())
    painter.end()
    return QIcon(pixmap)
