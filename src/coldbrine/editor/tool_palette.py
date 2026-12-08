from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
from .. import theme as theme_mod
from .tools import Tool

_LABELS = {Tool.SELECT: "Select", Tool.MARQUEE: "Box", Tool.BONE: "Bone", Tool.PIN: "Pin",
           Tool.WALL: "Floor/Wall", Tool.MEASURE: "Measure"}


class ToolPalette(QWidget):
    """Small floating box of structure tools, docked over the canvas top-left corner."""

    tool_chosen = Signal(Tool)
    handles_toggled = Signal(bool)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        self._buttons: dict[Tool, QPushButton] = {}
        for tool in _LABELS:
            btn = QPushButton(_LABELS[tool])
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked, t=tool: self._choose(t))
            layout.addWidget(btn)
            self._buttons[tool] = btn
        self.handles_btn = QPushButton("Handles")
        self.handles_btn.setCheckable(True)
        self.handles_btn.setToolTip("Show or hide the transform (length) handles on bones")
        self.handles_btn.toggled.connect(self.handles_toggled)
        layout.addSpacing(6)
        layout.addWidget(self.handles_btn)
        self.adjustSize()
        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)

    def _apply_theme_colors(self) -> None:
        self.setStyleSheet(f"""
            ToolPalette {{
                background: {theme_mod.PANEL_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 8px;
            }}
            QPushButton {{
                background: transparent;
                color: {theme_mod.TEXT_HEX};
                border: none;
                border-radius: 5px;
                padding: 5px 9px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: {theme_mod.HAIRLINE_HEX};
            }}
            QPushButton:checked {{
                background: {theme_mod.PLASMA_HEX};
                color: {theme_mod.PANEL_HEX};
            }}
        """)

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
