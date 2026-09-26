from .project import Project
from .serializer import load_project, load_rig, open_rig, save_project, save_rig

# recent.py needs Qt; import lazily so model tests can load without PySide6.
def add_recent(*args, **kwargs):
    from .recent import add_recent as _add
    return _add(*args, **kwargs)


def recent_paths(*args, **kwargs):
    from .recent import recent_paths as _paths
    return _paths(*args, **kwargs)


__all__ = [
    "Project",
    "load_project",
    "save_project",
    "save_rig",
    "load_rig",
    "open_rig",
    "add_recent",
    "recent_paths",
]
