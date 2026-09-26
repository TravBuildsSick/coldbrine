"""Frame Border dialog: edits the project's fixed output frame (Project.frame).

Unlike SettingsDialog, this one has OK/Cancel: it edits project data that
gets saved with the file (and changes what export renders), not a live
app preference, so a clear "never mind" matters more than live preview.
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout

from ..project.project import FrameBorder


def _spin(lo: float, hi: float, value: float) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(0)
    s.setValue(value)
    return s


class FrameBorderDialog(QDialog):
    def __init__(self, frame: FrameBorder | None, default: FrameBorder, parent=None) -> None:
        """`default` seeds the fields when the project has no frame yet."""
        super().__init__(parent)
        self.setWindowTitle("Frame Border")
        seed = frame or default
        form = QFormLayout(self)
        self.enabled = QCheckBox("Use a fixed frame")
        self.enabled.setToolTip("When on, export renders exactly this rectangle")
        self.enabled.setChecked(frame is not None)
        self.width_spin = _spin(1, 16384, seed.width)
        self.height_spin = _spin(1, 16384, seed.height)
        self.x_spin = _spin(-20000, 20000, seed.x)
        self.y_spin = _spin(-20000, 20000, seed.y)
        form.addRow(self.enabled)
        form.addRow("Width", self.width_spin)
        form.addRow("Height", self.height_spin)
        form.addRow("Left (X)", self.x_spin)
        form.addRow("Top (Y)", self.y_spin)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.enabled.toggled.connect(self._sync_enabled)
        self._sync_enabled(self.enabled.isChecked())

    def _sync_enabled(self, on: bool) -> None:
        for w in (self.width_spin, self.height_spin, self.x_spin, self.y_spin):
            w.setEnabled(on)

    def result_frame(self) -> FrameBorder | None:
        if not self.enabled.isChecked():
            return None
        return FrameBorder(
            width=self.width_spin.value(), height=self.height_spin.value(),
            x=self.x_spin.value(), y=self.y_spin.value(),
        )
