from __future__ import annotations
from PySide6.QtCore import QSettings
from ..theme_presets import DEFAULT_THEME_ID, THEMES

_THEME_KEY = "theme_id"


def get_theme_id() -> str:
    raw = QSettings().value(_THEME_KEY, DEFAULT_THEME_ID)
    if raw not in THEMES:
        return DEFAULT_THEME_ID  # e.g. a saved theme id that no longer exists
    return raw


def set_theme_id(theme_id: str) -> None:
    QSettings().setValue(_THEME_KEY, theme_id)
