from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from .. import theme as theme_mod


class HoverCard(QWidget):
    """Small popup near the cursor — an asset's name and what it's connected to."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(2)
        self._title = QLabel(self)
        self._body = QLabel(self)
        layout.addWidget(self._title)
        layout.addWidget(self._body)
        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)
        self.hide()

    def _apply_theme_colors(self) -> None:
        self.setStyleSheet(f"""
            HoverCard {{
                background: {theme_mod.PANEL_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 6px;
            }}
        """)
        self._title.setStyleSheet(f"color: {theme_mod.TEXT_HEX}; font-weight: 700; background: transparent;")
        self._body.setStyleSheet(f"color: {theme_mod.TEXT_MUTED_HEX}; background: transparent;")

    def show_for(self, global_pos, title: str, lines: list[str]) -> None:
        self._title.setText(title)
        self._body.setText("\n".join(lines) if lines else "—")
        self.adjustSize()
        self.move(global_pos.x() + 16, global_pos.y() + 16)
        self.show()
