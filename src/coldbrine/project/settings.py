from __future__ import annotations
from PySide6.QtCore import QSettings
from ..theme_presets import DEFAULT_THEME_ID, THEMES

_THEME_KEY = "theme_id"
_ZOOM_TO_FOCUS_KEY = "zoom_to_focus"
_SHOW_FRAME_BORDER_KEY = "show_frame_border"
_GPU_CANVAS_KEY = "gpu_canvas"
_BLOCK_COMPOSITING_KEY = "block_compositing"
_TIMELINE_ADVANCED_KEY = "timeline_advanced"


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
