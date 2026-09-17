"""Settings dialog. Scoped to just theme selection for now — structured so
more settings (a QFormLayout section per topic) can be added later without
redesigning it.

Deliberately no OK/Cancel/Apply distinction: selecting a theme applies and
persists it immediately (live preview), and there's just one Close button.
An Apply/Cancel split would need to define what "Cancel" restores to, which
isn't worth the complexity for a single settings screen — see the handoff
thread with ChatGPT, which flagged this same ambiguity.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from .. import theme as theme_mod
from ..project.settings import get_theme_id, set_theme_id
from ..theme_presets import DEFAULT_THEME_ID, THEMES, Theme

_SWATCH_SIZE = QSize(96, 28)


def _swatch_icon(t: Theme) -> QIcon:
    """A small strip of the theme's panel + five accent colors, so the list
    shows what a theme looks like without having to select it first."""
    pixmap = QPixmap(_SWATCH_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    colors = [t.panel, t.ion, t.plasma, t.acid, t.gel, t.sheen]
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    w = _SWATCH_SIZE.width() / len(colors)
    for i, hex_color in enumerate(colors):
        p.fillRect(int(i * w), 0, int(w) + 1, _SWATCH_SIZE.height(), QColor(hex_color))
    p.end()
    return QIcon(pixmap)


class SettingsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        root.addWidget(QLabel("Appearance"))

        self.theme_list = QListWidget()
        self.theme_list.setIconSize(_SWATCH_SIZE)
        self._ids: list[str] = []
        for theme in THEMES.values():
            item = QListWidgetItem(_swatch_icon(theme), theme.name)
            self.theme_list.addItem(item)
            self._ids.append(theme.id)
        current_id = get_theme_id()
        if current_id in self._ids:
            self.theme_list.setCurrentRow(self._ids.index(current_id))
        self.theme_list.currentRowChanged.connect(self._on_row_changed)
        root.addWidget(self.theme_list)

        button_row = QHBoxLayout()
        self.restore_btn = QPushButton("Restore Default")
        self.restore_btn.clicked.connect(self._restore_default)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        button_row.addWidget(self.restore_btn)
        button_row.addStretch()
        button_row.addWidget(close_btn)
        root.addLayout(button_row)

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._ids):
            self._apply(self._ids[row])

    def _restore_default(self) -> None:
        if DEFAULT_THEME_ID in self._ids:
            self.theme_list.setCurrentRow(self._ids.index(DEFAULT_THEME_ID))
        else:
            self._apply(DEFAULT_THEME_ID)

    def _apply(self, theme_id: str) -> None:
        theme_mod.apply_theme(theme_id)
        set_theme_id(theme_id)
