from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget
from .. import theme as theme_mod
from ..model import DRAG_MODES


class DragModePalette(QWidget):
    """Small floating box showing the active pivot drag mode (limb/ragdoll/
    stiff/chain) and letting it be clicked to change, docked over the canvas
    top-right corner. Mirrors ToolPalette's look; see Skeleton.drag_pivot."""

    mode_chosen = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        label = QLabel("Drag:")
        label.setObjectName("dragModeLabel")
        layout.addWidget(label)
        self._buttons: dict[str, QPushButton] = {}
        for mode_id, mode_label in DRAG_MODES:
            btn = QPushButton(mode_label)
            btn.setCheckable(True)
            btn.setToolTip(f"{mode_label} (G cycles)")
            btn.clicked.connect(lambda _checked, m=mode_id: self._choose(m))
            layout.addWidget(btn)
            self._buttons[mode_id] = btn
        self.adjustSize()
        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)

    def _apply_theme_colors(self) -> None:
        self.setStyleSheet(f"""
            DragModePalette {{
                background: {theme_mod.PANEL_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 8px;
            }}
            QLabel#dragModeLabel {{
                color: {theme_mod.TEXT_HEX};
                font-weight: 600;
                padding-left: 3px;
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

    def _choose(self, mode_id: str) -> None:
        self.set_active(mode_id)
        self.mode_chosen.emit(mode_id)

    def set_active(self, mode_id: str) -> None:
        for m, btn in self._buttons.items():
            btn.setChecked(m == mode_id)

    def reposition(self, top: int) -> None:
        """Dock below the tool palette, at a fixed x so this never depends on
        the canvas's (resize-driven) width."""
        if self.parentWidget() is None:
            return
        self.move(10, top)
        self.raise_()
