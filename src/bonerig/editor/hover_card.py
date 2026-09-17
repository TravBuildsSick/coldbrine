from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from ..theme import HAIRLINE_HEX, PANEL_HEX, TEXT_HEX, TEXT_MUTED_HEX


class HoverCard(QWidget):
    """Small popup near the cursor — an asset's name and what it's connected to."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet(f"""
            HoverCard {{
                background: {PANEL_HEX};
                border: 1px solid {HAIRLINE_HEX};
                border-radius: 6px;
            }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(2)
        self._title = QLabel(self)
        self._title.setStyleSheet(f"color: {TEXT_HEX}; font-weight: 700; background: transparent;")
        self._body = QLabel(self)
        self._body.setStyleSheet(f"color: {TEXT_MUTED_HEX}; background: transparent;")
        layout.addWidget(self._title)
        layout.addWidget(self._body)
        self.hide()

    def show_for(self, global_pos, title: str, lines: list[str]) -> None:
        self._title.setText(title)
        self._body.setText("\n".join(lines) if lines else "—")
        self.adjustSize()
        self.move(global_pos.x() + 16, global_pos.y() + 16)
        self.show()
