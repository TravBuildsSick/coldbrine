from __future__ import annotations
from PySide6.QtCore import QSettings
from ..theme_presets import DEFAULT_THEME_ID, THEMES

_THEME_KEY = "theme_id"
_ZOOM_TO_FOCUS_KEY = "zoom_to_focus"
_SHOW_FRAME_BORDER_KEY = "show_frame_border"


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
