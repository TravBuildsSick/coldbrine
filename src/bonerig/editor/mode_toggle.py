from __future__ import annotations
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QWidget
from .. import theme as theme_mod

_WIDTH = 150
_HEIGHT = 28


class ModeToggle(QWidget):
    """Edit/Animate segmented switch — the highlight slides between the two labels."""

    toggled = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_WIDTH, _HEIGHT)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._active = "Edit"
        self._knob = QFrame(self)
        self._knob.setGeometry(2, 2, _WIDTH // 2 - 2, _HEIGHT - 4)
        self._edit_label = QLabel("EDIT", self)
        self._animate_label = QLabel("ANIMATE", self)
        for label in (self._edit_label, self._animate_label):
            label.setAlignment(Qt.AlignCenter)
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._edit_label.setGeometry(0, 0, _WIDTH // 2, _HEIGHT)
        self._animate_label.setGeometry(_WIDTH // 2, 0, _WIDTH // 2, _HEIGHT)
        self._anim = QPropertyAnimation(self._knob, b"geometry", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)

    def _apply_theme_colors(self) -> None:
        self.setStyleSheet(f"""
            ModeToggle {{
                background: {theme_mod.ABYSS_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: {_HEIGHT // 2}px;
            }}
        """)
        self._knob.setStyleSheet(f"""
            QFrame {{
                background: {theme_mod.PLASMA_HEX};
                border-radius: {_HEIGHT // 2 - 2}px;
            }}
        """)
        self._update_label_colors()

    def _update_label_colors(self) -> None:
        on = f"color: {theme_mod.PANEL_HEX}; background: transparent; font-weight: 700;"
        off = f"color: {theme_mod.TEXT_MUTED_HEX}; background: transparent; font-weight: 600;"
        self._edit_label.setStyleSheet(on if self._active == "Edit" else off)
        self._animate_label.setStyleSheet(off if self._active == "Edit" else on)

    def sizeHint(self) -> QSize:
        return QSize(_WIDTH, _HEIGHT)

    def mousePressEvent(self, event) -> None:
        target = "Animate" if self._active == "Edit" else "Edit"
        self.set_active(target)
        self.toggled.emit(target)

    def set_active(self, mode_name: str) -> None:
        if mode_name not in ("Edit", "Animate"):
            return
        self._active = mode_name
        left = 2 if mode_name == "Edit" else _WIDTH // 2
        self._anim.stop()
        self._anim.setStartValue(self._knob.geometry())
        self._anim.setEndValue(QRect(left, 2, _WIDTH // 2 - 2, _HEIGHT - 4))
        self._anim.start()
        self._update_label_colors()
