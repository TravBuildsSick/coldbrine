"""Settings dialog: theme selection plus a small Viewport section —
structured so more settings (a QFormLayout section per topic) can be added
later without redesigning it.

Deliberately no OK/Cancel/Apply distinction: selecting a theme or toggling a
checkbox applies and persists it immediately (live preview), and there's just
one Close button.
An Apply/Cancel split would need to define what "Cancel" restores to, which
isn't worth the complexity for a single settings screen — see the handoff
thread with ChatGPT, which flagged this same ambiguity.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from .. import theme as theme_mod
from ..project.settings import (BONE_WIDTH_PRESETS, DEFAULT_BONE_WIDTH, DEFAULT_HANDLE_SIZE, DEFAULT_PIVOT_SIZE,
    HANDLE_SIZE_PRESETS, PIVOT_SIZE_PRESETS, get_handle_size, set_handle_size,
    get_block_compositing, get_bone_width, get_gpu_canvas, get_pivot_size, get_theme_id, get_zoom_to_focus,
    set_block_compositing, set_bone_width, set_gpu_canvas, set_pivot_size, set_theme_id, set_zoom_to_focus)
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

        root.addWidget(QLabel("Viewport"))
        self.zoom_to_focus = QCheckBox("Zoom to focus")
        self.zoom_to_focus.setToolTip(
            "Wheel zoom centers on the selected bone or pivot instead of the mouse pointer.\n"
            "With nothing selected, zoom still follows the pointer."
        )
        self.zoom_to_focus.setChecked(get_zoom_to_focus())
        self.zoom_to_focus.toggled.connect(set_zoom_to_focus)
        root.addWidget(self.zoom_to_focus)
        self.bone_width = QComboBox()
        for label, width in BONE_WIDTH_PRESETS:
            self.bone_width.addItem(f"{label} ({width:g})", width)
        self.bone_width.setToolTip(
            "How thick bones are drawn. Bones are always see-through over artwork.\n"
            "Thick/Heavy suit 1200px-class PNGs; Hairline/Fine suit small sprites."
        )
        self.bone_width.setCurrentIndex(max(0, self.bone_width.findData(get_bone_width())))
        self.bone_width.currentIndexChanged.connect(self._set_bone_width)
        bone_row = QFormLayout()
        bone_row.addRow("Bone thickness", self.bone_width)
        self.pivot_size = QComboBox()
        for label, radius in PIVOT_SIZE_PRESETS:
            self.pivot_size.addItem(f"{label} ({radius:g})", radius)
        self.pivot_size.setToolTip(
            "How big pivot dots are drawn. Pin/Tiny keep them out of the way on\n"
            "small sprites or crowded rigs; clicking a pivot still has a generous hit area."
        )
        self.pivot_size.setCurrentIndex(max(0, self.pivot_size.findData(get_pivot_size())))
        self.pivot_size.currentIndexChanged.connect(self._set_pivot_size)
        bone_row.addRow("Pivot size", self.pivot_size)
        self.handle_size = QComboBox()
        for label, radius in HANDLE_SIZE_PRESETS:
            self.handle_size.addItem(f"{label} ({radius:g})", radius)
        self.handle_size.setToolTip(
            "How big the transform (length) handles past each bone tip are drawn.\n"
            "The grab area grows with them. Toggle them on/off from the tool palette."
        )
        self.handle_size.setCurrentIndex(max(0, self.handle_size.findData(get_handle_size())))
        self.handle_size.currentIndexChanged.connect(self._set_handle_size)
        bone_row.addRow("Handle size", self.handle_size)
        root.addLayout(bone_row)
        self.gpu_canvas = QCheckBox("GPU-accelerated canvas (OpenGL)")
        self.gpu_canvas.setToolTip(
            "Draw the canvas on the graphics card. Much smoother on most systems;\n"
            "turn off if the canvas shows up blank or glitchy."
        )
        self.gpu_canvas.setChecked(get_gpu_canvas())
        self.gpu_canvas.toggled.connect(self._set_gpu_canvas)
        root.addWidget(self.gpu_canvas)
        self.block_compositing = QCheckBox("Pause desktop effects while Coldbrine is open")
        self.block_compositing.setToolTip(
            "Asks KDE's compositor to pause while this window is open — makes the canvas\n"
            "many times smoother on slower graphics setups. Desktop effects and window\n"
            "transparency come back as soon as Coldbrine closes. No effect outside KDE/X11."
        )
        self.block_compositing.setChecked(get_block_compositing())
        self.block_compositing.toggled.connect(self._set_block_compositing)
        root.addWidget(self.block_compositing)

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
        self.zoom_to_focus.setChecked(False)
        self.bone_width.setCurrentIndex(self.bone_width.findData(DEFAULT_BONE_WIDTH))
        self.pivot_size.setCurrentIndex(self.pivot_size.findData(DEFAULT_PIVOT_SIZE))
        self.handle_size.setCurrentIndex(self.handle_size.findData(DEFAULT_HANDLE_SIZE))
        self.gpu_canvas.setChecked(True)
        self.block_compositing.setChecked(True)
        if DEFAULT_THEME_ID in self._ids:
            self.theme_list.setCurrentRow(self._ids.index(DEFAULT_THEME_ID))
        else:
            self._apply(DEFAULT_THEME_ID)

    def _set_bone_width(self, index: int) -> None:
        width = self.bone_width.itemData(index)
        if width is None:
            return
        set_bone_width(width)
        canvas = getattr(self.parent(), "canvas", None)
        if canvas is not None:
            canvas.set_bone_width(width)

    def _set_pivot_size(self, index: int) -> None:
        radius = self.pivot_size.itemData(index)
        if radius is None:
            return
        set_pivot_size(radius)
        canvas = getattr(self.parent(), "canvas", None)
        if canvas is not None:
            canvas.set_pivot_size(radius)

    def _set_handle_size(self, index: int) -> None:
        radius = self.handle_size.itemData(index)
        if radius is None:
            return
        set_handle_size(radius)
        canvas = getattr(self.parent(), "canvas", None)
        if canvas is not None:
            canvas.set_handle_size(radius)

    def _set_gpu_canvas(self, enabled: bool) -> None:
        set_gpu_canvas(enabled)
        canvas = getattr(self.parent(), "canvas", None)
        if canvas is not None:
            canvas.set_gpu_rendering(enabled)

    def _set_block_compositing(self, enabled: bool) -> None:
        set_block_compositing(enabled)
        editor = self.parent()
        if hasattr(editor, "apply_block_compositing"):
            editor.apply_block_compositing(enabled)

    def _apply(self, theme_id: str) -> None:
        theme_mod.apply_theme(theme_id)
        set_theme_id(theme_id)
