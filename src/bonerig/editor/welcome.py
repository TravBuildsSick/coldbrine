from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget)
from ..project.recent import recent_paths
from ..theme import ION_HEX, TEXT_HEX, TEXT_MUTED_HEX


class WelcomeWindow(QWidget):
    new_requested = Signal()
    open_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("BoneRig")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(12)

        title = QLabel("BoneRig")
        title.setStyleSheet(f"font-size: 32px; font-weight: 600; color: {TEXT_HEX};")
        layout.addWidget(title)
        sub = QLabel("2D skeletal rigging editor")
        sub.setStyleSheet(f"color: {TEXT_MUTED_HEX};")
        layout.addWidget(sub)

        buttons = QHBoxLayout()
        new_btn = QPushButton("New Project")
        new_btn.clicked.connect(self.new_requested)
        open_btn = QPushButton("Open Project…")
        open_btn.clicked.connect(self._open_dialog)
        buttons.addWidget(new_btn)
        buttons.addWidget(open_btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        recent_lbl = QLabel("Recent")
        recent_lbl.setStyleSheet(f"color: {ION_HEX}; font-weight: 600;")
        layout.addWidget(recent_lbl)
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

    def _open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open BoneRig Project", "", "BoneRig JSON (*.json)")
        if path:
            self.open_requested.emit(path)

    def _open_recent(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.UserRole)
        if path:
            self.open_requested.emit(path)