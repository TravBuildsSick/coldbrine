"""Midnight Orchard — a deep violet void (3B1256, the app's main color) shading
to near-black, lit by a garden of greens, teal, and magenta.

Text is deliberately very off-white (never pure white), warmed slightly pink
to sit against the violet base.
"""
from __future__ import annotations

from PySide6.QtGui import QColor

# --- Base — a tint/shade ramp built around 3B1256, the app's main color -----
# Kept in the same tight, dark cluster as before (all under ~20% lightness)
# so every existing dark-bg/bright-fg contrast relationship still holds —
# PANEL (the main color) is the lightest of the five, same as PANEL sat
# above ABYSS/CANVAS before.
ABYSS = QColor("#130717")
CANVAS = QColor("#1D0D25")
RAISED = QColor("#271035")
HAIRLINE = QColor("#311145")
PANEL = QColor("#3B1256")    # the main color

# --- Structure --------------------------------------------------------------
BONE = QColor("#AE9AB9")
SMOKE = QColor("#876B97")  # tendons, inactive chrome

# --- Garden pops --------------------------------------------------------------
ION = QColor("#26E286")      # pivots, focus — teal-green
PLASMA = QColor("#A21E9F")   # selection, playhead — magenta
ACID = QColor("#5EEA6A")     # posed / set frames — bright green
GEL = QColor("#CB82C5")      # length handles, primary action — light magenta
SHEEN = QColor("#97F0B6")    # hover / secondary glass — light teal
ANCHOR = QColor("#40671E")   # anchor bones (only warm/muted note) — olive

# --- Onion skin (Animate mode ghost frames) ---------------------------------
# Reuse existing garden pops rather than introduce new hues: past frames tint
# magenta (GEL), future frames tint teal (SHEEN) — distinct from each other
# and from ACID/PLASMA (which stay reserved for timeline frame state).
ONION_BEFORE = GEL
ONION_AFTER = SHEEN

# --- Text (very off-white — never pure #FFFFFF) -----------------------------
TEXT = QColor("#F1E6EC")
TEXT_MUTED = QColor("#AE9AB9")
TEXT_DISABLED = QColor("#613E76")

# Hex strings for stylesheets
TEXT_HEX = "#F1E6EC"
TEXT_MUTED_HEX = "#AE9AB9"
ABYSS_HEX = "#130717"
CANVAS_HEX = "#1D0D25"
PANEL_HEX = "#3B1256"
RAISED_HEX = "#271035"
HAIRLINE_HEX = "#311145"
ION_HEX = "#26E286"
PLASMA_HEX = "#A21E9F"
ACID_HEX = "#5EEA6A"
GEL_HEX = "#CB82C5"
SHEEN_HEX = "#97F0B6"


def app_stylesheet() -> str:
    """Global Qt stylesheet — dark glass chrome, off-white type."""
    return f"""
    QWidget {{
        background-color: {PANEL_HEX};
        color: {TEXT_HEX};
        font-size: 13px;
    }}
    QMainWindow, QDialog {{
        background-color: {ABYSS_HEX};
    }}
    QToolBar {{
        background-color: {RAISED_HEX};
        border: none;
        border-bottom: 1px solid {HAIRLINE_HEX};
        spacing: 4px;
        padding: 4px;
    }}
    QToolBar QToolButton {{
        background-color: transparent;
        color: {TEXT_HEX};
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 4px 8px;
    }}
    QToolBar QToolButton:hover {{
        background-color: {HAIRLINE_HEX};
        border-color: {SHEEN_HEX};
        color: {SHEEN_HEX};
    }}
    QToolBar QToolButton:pressed {{
        background-color: {CANVAS_HEX};
        color: {PLASMA_HEX};
    }}
    QStatusBar {{
        background-color: {RAISED_HEX};
        color: {TEXT_MUTED_HEX};
        border-top: 1px solid {HAIRLINE_HEX};
    }}
    QLabel {{
        color: {TEXT_HEX};
        background: transparent;
    }}
    QTreeWidget, QListWidget {{
        background-color: {CANVAS_HEX};
        color: {TEXT_HEX};
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 4px;
        outline: none;
    }}
    QTreeWidget::item:selected, QListWidget::item:selected {{
        background-color: {HAIRLINE_HEX};
        color: {PLASMA_HEX};
    }}
    QTreeWidget::item:hover, QListWidget::item:hover {{
        background-color: {RAISED_HEX};
    }}
    QGroupBox {{
        background-color: {RAISED_HEX};
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 6px;
        margin-top: 10px;
        padding-top: 8px;
        color: {TEXT_HEX};
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 4px;
        color: {SHEEN_HEX};
    }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background-color: {CANVAS_HEX};
        color: {TEXT_HEX};
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 4px;
        padding: 3px 6px;
        selection-background-color: {PLASMA_HEX};
        selection-color: {ABYSS_HEX};
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {ION_HEX};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 18px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {RAISED_HEX};
        color: {TEXT_HEX};
        selection-background-color: {HAIRLINE_HEX};
        selection-color: {PLASMA_HEX};
        border: 1px solid {HAIRLINE_HEX};
    }}
    QPushButton {{
        background-color: {RAISED_HEX};
        color: {TEXT_HEX};
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 4px;
        padding: 5px 12px;
    }}
    QPushButton:hover {{
        border-color: {SHEEN_HEX};
        color: {SHEEN_HEX};
    }}
    QPushButton:pressed {{
        background-color: {CANVAS_HEX};
        color: {PLASMA_HEX};
    }}
    QPushButton:disabled {{
        color: {TEXT_MUTED_HEX};
        border-color: {HAIRLINE_HEX};
    }}
    QCheckBox {{
        color: {TEXT_HEX};
        spacing: 6px;
    }}
    QCheckBox::indicator {{
        width: 14px;
        height: 14px;
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 3px;
        background: {CANVAS_HEX};
    }}
    QCheckBox::indicator:checked {{
        background: {ION_HEX};
        border-color: {ION_HEX};
    }}
    QSplitter::handle {{
        background-color: {HAIRLINE_HEX};
        width: 2px;
        height: 2px;
    }}
    QScrollBar:vertical {{
        background: {CANVAS_HEX};
        width: 10px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {HAIRLINE_HEX};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QScrollBar:horizontal {{
        background: {CANVAS_HEX};
        height: 10px;
        margin: 0;
    }}
    QScrollBar::handle:horizontal {{
        background: {HAIRLINE_HEX};
        border-radius: 4px;
        min-width: 24px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0;
    }}
    QMenu {{
        background-color: {RAISED_HEX};
        color: {TEXT_HEX};
        border: 1px solid {HAIRLINE_HEX};
    }}
    QMenu::item:selected {{
        background-color: {HAIRLINE_HEX};
        color: {PLASMA_HEX};
    }}
    QMenuBar {{
        background-color: {PANEL_HEX};
        color: {TEXT_HEX};
        border-bottom: 1px solid {HAIRLINE_HEX};
        padding: 2px 4px;
    }}
    QMenuBar::item {{
        background: transparent;
        padding: 4px 10px;
        border-radius: 4px;
    }}
    QMenuBar::item:selected, QMenuBar::item:pressed {{
        background-color: {HAIRLINE_HEX};
        color: {PLASMA_HEX};
    }}
    QFileDialog, QInputDialog {{
        background-color: {PANEL_HEX};
    }}
    QTreeView, QListView, QAbstractItemView {{
        background-color: {CANVAS_HEX};
        color: {TEXT_HEX};
        border: 1px solid {HAIRLINE_HEX};
        border-radius: 4px;
        outline: none;
        selection-background-color: {HAIRLINE_HEX};
        selection-color: {PLASMA_HEX};
    }}
    QHeaderView::section {{
        background-color: {RAISED_HEX};
        color: {TEXT_MUTED_HEX};
        border: none;
        border-bottom: 1px solid {HAIRLINE_HEX};
        padding: 4px;
    }}
    QMessageBox {{
        background-color: {PANEL_HEX};
        color: {TEXT_HEX};
    }}
    """
