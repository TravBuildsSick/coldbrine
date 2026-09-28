from __future__ import annotations
from dataclasses import dataclass, field
from uuid import uuid4


def new_id() -> str:
    return uuid4().hex


# Default joint give. A drag only stretches bones by give set above this
# (see Skeleton._limit_reach); the default is just the solver's softness.
DEFAULT_ELASTICITY = 0.15


@dataclass
class Pivot:
    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=new_id)
    pinned_to: str | None = None
    elasticity: float = DEFAULT_ELASTICITY
    on_bone: str | None = None
    on_bone_t: float = 0.0

    @property
    def position(self) -> tuple[float, float]:
        return self.x, self.y

    def set_position(self, x: float, y: float) -> None:
        self.x = float(x)
        self.y = float(y)