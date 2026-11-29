"""What the Tools modules keep, beside the conversation: one pane, a collapsible section per
panel (api.Panel, Tools.panels). See
.agents/notes/implemented/2026-11-27-panels-tools-modules-declare.md."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from kaden.api import TOOL_ICONS, Panel
from kaden.frontends.desktop import theme
from kaden.frontends.desktop.widgets import text_label
from kaden.frontends.desktop.world import WORLD_WIDTH, WorldRow


class _Header(QFrame):
    """A section's header: a click anywhere on it folds or unfolds the section."""

    def __init__(self, section: PanelSection) -> None:
        super().__init__(objectName="panelHeader")
        self._section = section
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event: Any) -> None:
        self._section.toggle.click()


class PanelSection(QFrame):
    """One module's panel: its title, icon and note in a header that folds it, its rows
    under it."""

    def __init__(self, panel: Panel, folded: bool) -> None:
        super().__init__(objectName="panelSection")
        self.panel = panel
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(2)
        self.header = _Header(self)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(8, 6, 8, 4)
        head.setSpacing(8)
        self.toggle = QToolButton(objectName="panelToggle", checkable=True)
        self.toggle.setChecked(not folded)
        self.toggle.setText(panel.title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setAccessibleName(panel.title)  # checkable: its state is said with it
        head.addWidget(self.toggle)
        if panel.icon in TOOL_ICONS:
            mark = QLabel()
            mark.setPixmap(theme.icon(panel.icon, theme.current().muted, 16).pixmap(16, 16))
            head.insertWidget(0, mark)
        note = text_label(panel.note, role="small", tone="muted")
        note.setVisible(bool(panel.note))
        head.addWidget(note)
        head.addStretch(1)
        layout.addWidget(self.header)
        self.body = QWidget()
        rows = QVBoxLayout(self.body)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(2)
        self.rows = [WorldRow(None, row.text, row.detail) for row in panel.rows]
        for row in self.rows:
            rows.addWidget(row)
        if not self.rows:
            rows.addWidget(text_label("Nothing here.", role="small", tone="muted"))
        layout.addWidget(self.body)
        self.toggle.toggled.connect(self._shown)
        self._shown(self.toggle.isChecked())

    def _shown(self, on: bool) -> None:
        self.body.setVisible(on)
        self.toggle.setIcon(theme.icon("unfolded" if on else "folded",
                                       theme.current().muted, 14))

    def rows_shown(self) -> bool:
        return not self.body.isHidden()


class PanelsPane(QFrame):
    """The panels of the runtime a view shows, a section each; a section's folding is kept
    by its panel's id while the app runs."""

    def __init__(self) -> None:
        super().__init__(objectName="world")  # styled as Continuous's World pane
        self.setFixedWidth(WORLD_WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(objectName="worldScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="worldContent")
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(8, 10, 8, 10)
        self._column.setSpacing(4)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._folded: set[str] = set()
        self._shown: tuple[Panel, ...] | None = None

    def show_panels(self, panels: Sequence[Panel]) -> None:
        """Draw `panels`, unless they are those drawn already."""
        panels = tuple(panels)
        if panels == self._shown:
            return
        self._shown = panels
        while (child := self._column.takeAt(0)) is not None:
            if (widget := child.widget()) is not None:
                if isinstance(widget, PanelSection) and not widget.toggle.isChecked():
                    self._folded.add(widget.panel.id)
                elif isinstance(widget, PanelSection):
                    self._folded.discard(widget.panel.id)
                widget.setParent(None)  # gone at once, not when the loop deletes it
                widget.deleteLater()
        for panel in panels:
            self._column.addWidget(PanelSection(panel, panel.id in self._folded))
        self._column.addStretch(1)

    def sections(self) -> dict[str, list[str]]:
        """Each section's rows, by its title."""
        return {s.panel.title: [row.title for row in s.rows]
                for s in self.findChildren(PanelSection)}
