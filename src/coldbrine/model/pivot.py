from __future__ import annotations
from dataclasses import dataclass, field
from uuid import uuid4


def new_id() -> str:
    return uuid4().hex


@dataclass
class Pivot:
    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=new_id)
    pinned_to: str | None = None
    elasticity: float = 0.15
    on_bone: str | None = None
    on_bone_t: float = 0.0

    @property
    def position(self) -> tuple[float, float]:
        return self.x, self.y

    def set_position(self, x: float, y: float) -> None:
        self.x = float(x)
        self.y = float(y)