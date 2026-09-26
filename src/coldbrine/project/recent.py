from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QSettings

_KEY = "recent"
_CAP = 10


def recent_paths() -> list[str]:
    raw = QSettings().value(_KEY, []) or []
    if isinstance(raw, str):
        raw = [raw]
    out: list[str] = []
    for p in raw:
        if p and Path(p).is_file() and p not in out:
            out.append(p)
    return out[:_CAP]


def add_recent(path: str | Path) -> None:
    path = str(Path(path))
    entries = [p for p in recent_paths() if p != path]
    entries.insert(0, path)
    QSettings().setValue(_KEY, entries[:_CAP])