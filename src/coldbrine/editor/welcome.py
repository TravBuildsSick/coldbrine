from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget)
from ..project.recent import recent_paths
from .. import theme as theme_mod
from .file_browser import PROJECT_FILTERS, get_open_path


class WelcomeWindow(QWidget):
    new_requested = Signal()
    open_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Coldbrine")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(12)

        self._title = QLabel("Coldbrine")
        layout.addWidget(self._title)
        self._sub = QLabel("2D skeletal rigging editor")
        layout.addWidget(self._sub)

        buttons = QHBoxLayout()
        new_btn = QPushButton("New Project")
        new_btn.clicked.connect(self.new_requested)
        open_btn = QPushButton("Open Project…")
        open_btn.clicked.connect(self._open_dialog)
        buttons.addWidget(new_btn)
        buttons.addWidget(open_btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        self._recent_lbl = QLabel("Recent")
        layout.addWidget(self._recent_lbl)
        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)
        self.recent_list = QListWidget()
        self.recent_list.itemActivated.connect(self._open_recent)
        for p in recent_paths():
            item = QListWidgetItem(f"{Path(p).name}      {p}")
            item.setData(Qt.UserRole, p)
            self.recent_list.addItem(item)
        if self.recent_list.count() == 0:
            self.recent_list.addItem("No recent projects")
            self.recent_list.setEnabled(False)
        layout.addWidget(self.recent_list, 1)

    def _apply_theme_colors(self) -> None:
        self._title.setStyleSheet(f"font-size: 32px; font-weight: 600; color: {theme_mod.TEXT_HEX};")
        self._sub.setStyleSheet(f"color: {theme_mod.TEXT_MUTED_HEX};")
        self._recent_lbl.setStyleSheet(f"color: {theme_mod.ION_HEX}; font-weight: 600;")

    def _open_dialog(self) -> None:
        path = get_open_path(self, "Open Project", "project", PROJECT_FILTERS)
        if path:
            self.open_requested.emit(str(path))

    def _open_recent(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.UserRole)
        if path:
            self.open_requested.emit(path)