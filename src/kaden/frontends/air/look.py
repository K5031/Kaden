"""Air's look: two colours and a grey, following the system's light or dark, Fusion with
nothing drawn but text and hairlines."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory


@dataclass(frozen=True)
class Colours:
    bg: str
    text: str
    muted: str
    line: str


LIGHT = Colours(bg="#FBFBFA", text="#111111", muted="#8A8A86", line="#E4E4E0")
DARK = Colours(bg="#0E0E0F", text="#EDEDEA", muted="#77777A", line="#232325")


def system_is_dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def current() -> Colours:
    return DARK if system_is_dark() else LIGHT


def apply(app: QApplication, dark: bool | None = None) -> None:
    """Style the app for `dark`, or the system's scheme when None."""
    c = current() if dark is None else DARK if dark else LIGHT
    app.setStyle(QStyleFactory.create("Fusion"))
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, colour in ((roles.Window, c.bg), (roles.WindowText, c.text),
                         (roles.Base, c.bg), (roles.AlternateBase, c.bg), (roles.Text, c.text),
                         (roles.Button, c.bg), (roles.ButtonText, c.text),
                         (roles.Highlight, c.text), (roles.HighlightedText, c.bg),
                         (roles.ToolTipBase, c.bg), (roles.ToolTipText, c.text),
                         (roles.PlaceholderText, c.muted), (roles.Link, c.text),
                         (roles.Mid, c.line), (roles.Midlight, c.line), (roles.Light, c.bg),
                         (roles.Dark, c.muted), (roles.Shadow, c.muted)):
        palette.setColor(role, QColor(colour))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(c.muted))
    app.setPalette(palette)
    app.setStyleSheet(style_sheet(c))


def follow_system(app: QApplication) -> None:
    app.styleHints().colorSchemeChanged.connect(lambda _: apply(app))


def style_sheet(c: Colours) -> str:
    return f"""
QWidget#airBox {{ background: {c.bg}; border: 1px solid {c.line}; }}
QLineEdit#airInput {{ background: transparent; border: none; color: {c.text};
                      font-size: 17px; padding: 4px 0; }}
QLabel#airStatus {{ color: {c.muted}; font-size: 12px; }}
QTextBrowser#airReply {{ background: transparent; border: none; color: {c.text};
                         font-size: 14px; padding-top: 10px; border-top: 1px solid {c.line}; }}
QLabel#airPrompt {{ color: {c.text}; font-size: 14px; padding-top: 10px;
                    border-top: 1px solid {c.line}; }}
QTextBrowser#airHistory {{ background: transparent; border: none;
                           border-top: 1px solid {c.line}; color: {c.text}; font-size: 14px;
                           padding-top: 6px; }}
QPushButton#airChoice {{ background: transparent; border: none; color: {c.muted};
                         font-size: 13px; padding: 2px 0; }}
QPushButton#airChoice:hover {{ color: {c.text}; text-decoration: underline; }}

QDialog#airSettings, QDialog#airSettings QWidget {{ background: {c.bg}; color: {c.text}; }}
QListWidget#airPages {{ border: none; border-right: 1px solid {c.line}; font-size: 14px;
                        padding: 24px 0; outline: none; }}
QListWidget#airPages::item {{ padding: 7px 24px; color: {c.muted}; }}
QListWidget#airPages::item:selected {{ color: {c.text}; background: transparent; }}
QLabel#airHeading {{ font-size: 22px; padding-bottom: 8px; }}
QLabel#airHint {{ color: {c.muted}; font-size: 12px; }}
QLabel#airError {{ font-size: 13px; }}
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background: transparent; border: none; border-bottom: 1px solid {c.line};
    padding: 5px 0; selection-background-color: {c.text}; selection-color: {c.bg}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus,
QSpinBox:focus {{ border-bottom: 1px solid {c.text}; }}
QComboBox QAbstractItemView {{ border: 1px solid {c.line}; background: {c.bg}; }}
QPushButton {{ background: transparent; border: 1px solid {c.line}; padding: 6px 16px; }}
QPushButton:hover {{ border-color: {c.text}; }}
QPushButton:disabled {{ color: {c.muted}; border-color: {c.line}; }}
QCheckBox {{ spacing: 10px; }}
QScrollArea {{ border: none; }}
"""
