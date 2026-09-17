from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from ..model import Animation, Skeleton


@dataclass
class Project:
    skeleton: Skeleton = field(default_factory=Skeleton)
    animation: Animation = field(default_factory=Animation)
    path: Path | None = None

    @property
    def name(self) -> str:
        return self.path.stem if self.path else self.skeleton.name
