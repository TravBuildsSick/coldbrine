from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
from ..theme import HAIRLINE_HEX, PANEL_HEX, PLASMA_HEX, TEXT_HEX
from .tools import Tool

_LABELS = {Tool.SELECT: "Select", Tool.BONE: "Bone", Tool.PIN: "Pin"}


class ToolPalette(QWidget):
    """Small floating box of structure tools, docked over the canvas top-left corner."""

    tool_chosen = Signal(Tool)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ToolPalette {{
                background: {PANEL_HEX};
                border: 1px solid {HAIRLINE_HEX};
                border-radius: 8px;
            }}
            QPushButton {{
                background: transparent;
                color: {TEXT_HEX};
                border: none;
                border-radius: 5px;
                padding: 5px 9px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: {HAIRLINE_HEX};
            }}
            QPushButton:checked {{
                background: {PLASMA_HEX};
                color: {PANEL_HEX};
            }}
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        self._buttons: dict[Tool, QPushButton] = {}
        for tool in (Tool.SELECT, Tool.BONE, Tool.PIN):
            btn = QPushButton(_LABELS[tool])
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked, t=tool: self._choose(t))
            layout.addWidget(btn)
            self._buttons[tool] = btn
        self.adjustSize()

    def _choose(self, tool: Tool) -> None:
        self.set_active(tool)
        self.tool_chosen.emit(tool)

    def set_active(self, tool: Tool) -> None:
        for t, btn in self._buttons.items():
            btn.setChecked(t is tool)

    def set_enabled_tools(self, enabled: set[Tool]) -> None:
        for t, btn in self._buttons.items():
            btn.setEnabled(t in enabled)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.move(10, 10)
        self.raise_()
