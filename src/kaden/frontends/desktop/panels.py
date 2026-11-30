"""What the Tools modules keep and what the conversation watches, beside it: one pane, a
collapsible section per panel (api.Panel, Tools.panels) under one for the watches
(api.WatchInfo). See .agents/notes/implemented/2026-11-27-panels-tools-modules-declare.md
and .agents/notes/implemented/2026-11-29-watches-the-user-sees.md."""

from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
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

from kaden.api import TOOL_ICONS, Panel, WatchInfo
from kaden.frontends.desktop import theme
from kaden.frontends.desktop.made import PANE_WIDTH, PaneRow
from kaden.frontends.desktop.widgets import text_label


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

    def __init__(self, panel: Panel, folded: bool,
                 rows: Sequence[PaneRow] | None = None) -> None:
        """`rows`: drawn in place of the panel's own."""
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
        column = QVBoxLayout(self.body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.rows = (list(rows) if rows is not None
                     else [PaneRow(None, row.text, row.detail) for row in panel.rows])
        for row in self.rows:
            column.addWidget(row)
        if not self.rows:
            column.addWidget(text_label("Nothing here.", role="small", tone="muted"))
        layout.addWidget(self.body)
        self.toggle.toggled.connect(self._shown)
        self._shown(self.toggle.isChecked())

    def _shown(self, on: bool) -> None:
        self.body.setVisible(on)
        self.toggle.setIcon(theme.icon("unfolded" if on else "folded",
                                       theme.current().muted, 14))

    def rows_shown(self) -> bool:
        return not self.body.isHidden()


WATCHES = "watches"  # the watches' section's id, apart from the modules' (prefixed)


def watch_detail(watch: WatchInfo, now: float | None = None) -> str:
    """What it last asked to be screened was decided, and why (screen_first); else how
    often it fired since Kaden started, and when last."""
    if (screening := watch.screening) is not None:
        said = "shown" if screening.passed else "passed over"
        return f"{datetime.datetime.fromtimestamp(screening.at):%H:%M} {said}: {screening.why}"
    return fired_detail(watch, now)


def fired_detail(watch: WatchInfo, now: float | None = None) -> str:
    """How often it fired since Kaden started, and when last."""
    if not watch.fired or watch.last_fired_at is None:
        said = "Not fired yet"
    else:
        times = "once" if watch.fired == 1 else f"{watch.fired} times"
        last = datetime.datetime.fromtimestamp(watch.last_fired_at)
        today = datetime.datetime.fromtimestamp(now) if now is not None else None
        same_day = last.date() == (today or datetime.datetime.now()).date()
        said = f"Fired {times}, last at {last:%H:%M}" if same_day else (
            f"Fired {times}, last on {last:%b} {last.day} at {last:%H:%M}")
    return said + (" · kept by its tools" if watch.kept else "")


class PanelsPane(QFrame):
    """The watches of the conversation a view shows, then the panels of its runtime, a
    section each, read-only; a section's folding is kept by its id while the app runs."""

    def __init__(self) -> None:
        super().__init__(objectName="sidePane")  # styled as Continuous's Made pane
        self.setFixedWidth(PANE_WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(objectName="paneScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="paneContent")
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(8, 10, 8, 10)
        self._column.setSpacing(4)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._folded: set[str] = set()
        self._shown: tuple[Any, ...] | None = None

    def show_panels(self, panels: Sequence[Panel], watches: Sequence[WatchInfo] = (),
                    titles: Mapping[str, str] | None = None) -> None:
        """Draw `watches` (each named by what it watches, or else by its tool's title in
        `titles`) and `panels`, unless they are those drawn already."""
        titles = titles or {}
        shown = (tuple(panels), tuple(watches), tuple(titles.get(w.tool) for w in watches),
                 datetime.date.today())  # "last at 19:00" says "on Nov 28" the day after
        if shown == self._shown:
            return
        self._shown = shown
        while (child := self._column.takeAt(0)) is not None:
            if (widget := child.widget()) is not None:
                if isinstance(widget, PanelSection) and not widget.toggle.isChecked():
                    self._folded.add(widget.panel.id)
                elif isinstance(widget, PanelSection):
                    self._folded.discard(widget.panel.id)
                widget.setParent(None)  # gone at once, not when the loop deletes it
                widget.deleteLater()
        if watches:
            rows = [self._watch_row(w, w.about or titles.get(w.tool, w.tool)) for w in watches]
            self._column.addWidget(PanelSection(Panel(WATCHES, "Watches"),
                                                WATCHES in self._folded, rows))
        for panel in panels:
            self._column.addWidget(PanelSection(panel, panel.id in self._folded))
        self._column.addStretch(1)

    def _watch_row(self, watch: WatchInfo, text: str) -> PaneRow:
        """Read-only, as the agent's other tools: it changes them, the user asks it."""
        detail = watch_detail(watch)
        tip = "\n".join(dict.fromkeys((text, detail, fired_detail(watch))))  # each once
        return PaneRow(None, text, detail, tip=tip)

    def watch_rows(self) -> list[PaneRow]:
        return [row for s in self.findChildren(PanelSection) if s.panel.id == WATCHES
                for row in s.rows]

    def sections(self) -> dict[str, list[str]]:
        """Each section's rows, by its title."""
        return {s.panel.title: [row.title for row in s.rows]
                for s in self.findChildren(PanelSection)}
