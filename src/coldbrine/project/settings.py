from __future__ import annotations
from PySide6.QtCore import QSettings
from ..theme_presets import DEFAULT_THEME_ID, THEMES

_THEME_KEY = "theme_id"
_ZOOM_TO_FOCUS_KEY = "zoom_to_focus"
_SHOW_FRAME_BORDER_KEY = "show_frame_border"
_GPU_CANVAS_KEY = "gpu_canvas"
_BLOCK_COMPOSITING_KEY = "block_compositing"
_TIMELINE_ADVANCED_KEY = "timeline_advanced"
_BONE_WIDTH_KEY = "bone_width"
_PIVOT_SIZE_KEY = "pivot_size"
_HANDLE_SIZE_KEY = "handle_size"
_SHOW_HANDLES_KEY = "show_handles"

# Bone line width in scene units, so it scales with zoom like the artwork
# does. Medium is the long-standing look; Heavy/Thick are for 1200px-class
# PNGs, Fine/Hairline for small sprites that would otherwise be buried.
BONE_WIDTH_PRESETS: list[tuple[str, float]] = [
    ("Hairline", 1.0), ("Fine", 2.0), ("Medium", 4.0), ("Thick", 8.0), ("Heavy", 14.0),
]
DEFAULT_BONE_WIDTH = 4.0

# Pivot dot radius in scene units (zoom-scaled like the bones). Helper pivots
# are drawn at 4/7 of this. Medium is the long-standing look.
PIVOT_SIZE_PRESETS: list[tuple[str, float]] = [
    ("Pin", 1.5), ("Tiny", 2.5), ("Small", 4.0), ("Medium", 7.0), ("Large", 10.0),
]
DEFAULT_PIVOT_SIZE = 7.0

# Length-handle (the dot past each bone's tip) radius in scene units. Medium
# is the long-standing look.
HANDLE_SIZE_PRESETS: list[tuple[str, float]] = [
    ("Pin", 2.5), ("Tiny", 4.0), ("Medium", 6.0), ("Large", 9.0), ("Huge", 13.0),
]
DEFAULT_HANDLE_SIZE = 6.0


def get_theme_id() -> str:
    raw = QSettings().value(_THEME_KEY, DEFAULT_THEME_ID)
    if raw not in THEMES:
        return DEFAULT_THEME_ID  # e.g. a saved theme id that no longer exists
    return raw


def set_theme_id(theme_id: str) -> None:
    QSettings().setValue(_THEME_KEY, theme_id)


def get_zoom_to_focus() -> bool:
    # type=bool: the INI backend on Linux returns bools as "true"/"false" strings.
    return QSettings().value(_ZOOM_TO_FOCUS_KEY, False, type=bool)


def set_zoom_to_focus(enabled: bool) -> None:
    QSettings().setValue(_ZOOM_TO_FOCUS_KEY, enabled)


# Only whether the guide is *shown* lives here — a per-user view preference.
# The border itself is per-project data (Project.frame), saved in the file.
def get_show_frame_border() -> bool:
    return QSettings().value(_SHOW_FRAME_BORDER_KEY, True, type=bool)


def set_show_frame_border(show: bool) -> None:
    QSettings().setValue(_SHOW_FRAME_BORDER_KEY, show)


def get_gpu_canvas() -> bool:
    return QSettings().value(_GPU_CANVAS_KEY, True, type=bool)


def set_gpu_canvas(enabled: bool) -> None:
    QSettings().setValue(_GPU_CANVAS_KEY, enabled)


def get_block_compositing() -> bool:
    return QSettings().value(_BLOCK_COMPOSITING_KEY, True, type=bool)


def set_block_compositing(enabled: bool) -> None:
    QSettings().setValue(_BLOCK_COMPOSITING_KEY, enabled)


def get_timeline_advanced() -> bool:
    return QSettings().value(_TIMELINE_ADVANCED_KEY, False, type=bool)


def set_timeline_advanced(on: bool) -> None:
    QSettings().setValue(_TIMELINE_ADVANCED_KEY, on)


def get_bone_width() -> float:
    raw = QSettings().value(_BONE_WIDTH_KEY, DEFAULT_BONE_WIDTH, type=float)
    return raw if any(abs(raw - w) < 1e-6 for _label, w in BONE_WIDTH_PRESETS) else DEFAULT_BONE_WIDTH


def set_bone_width(width: float) -> None:
    QSettings().setValue(_BONE_WIDTH_KEY, width)


def get_pivot_size() -> float:
    raw = QSettings().value(_PIVOT_SIZE_KEY, DEFAULT_PIVOT_SIZE, type=float)
    return raw if any(abs(raw - r) < 1e-6 for _label, r in PIVOT_SIZE_PRESETS) else DEFAULT_PIVOT_SIZE


def set_pivot_size(radius: float) -> None:
    QSettings().setValue(_PIVOT_SIZE_KEY, radius)


def get_handle_size() -> float:
    raw = QSettings().value(_HANDLE_SIZE_KEY, DEFAULT_HANDLE_SIZE, type=float)
    return raw if any(abs(raw - r) < 1e-6 for _label, r in HANDLE_SIZE_PRESETS) else DEFAULT_HANDLE_SIZE


def set_handle_size(radius: float) -> None:
    QSettings().setValue(_HANDLE_SIZE_KEY, radius)


def get_show_handles() -> bool:
    return QSettings().value(_SHOW_HANDLES_KEY, False, type=bool)


def set_show_handles(show: bool) -> None:
    QSettings().setValue(_SHOW_HANDLES_KEY, show)
