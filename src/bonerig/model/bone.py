from __future__ import annotations
from dataclasses import dataclass, field
from math import atan2, cos, degrees, hypot, radians, sin
from .pivot import Pivot, new_id


@dataclass
class Bone:
    name: str
    start_pivot_id: str
    end_pivot_id: str
    length: float
    rotation: float
    id: str = field(default_factory=new_id)
    parent_id: str | None = None
    children: list[str] = field(default_factory=list)
    locked: bool = False
    anchor: bool = False

    @classmethod
    def from_points(cls, name: str, start: Pivot, end: Pivot) -> "Bone":
        dx, dy = end.x - start.x, end.y - start.y
        return cls(name, start.id, end.id, hypot(dx, dy), degrees(atan2(dy, dx)))

    def update_from_points(self, start: Pivot, end: Pivot) -> None:
        dx, dy = end.x - start.x, end.y - start.y
        self.length = max(1.0, hypot(dx, dy))
        self.rotation = degrees(atan2(dy, dx))

    def set_rotation(self, angle: float) -> None:
        self.rotation = float(angle)

    def set_length(self, length: float) -> None:
        self.length = max(1.0, float(length))

    def end_from_start(self, start: Pivot) -> tuple[float, float]:
        a = radians(self.rotation)
        return start.x + cos(a) * self.length, start.y + sin(a) * self.length

    def sync_end_from_start(self, start: Pivot, end: Pivot) -> None:
        end.set_position(*self.end_from_start(start))

    def direction(self) -> tuple[float, float]:
        a = radians(self.rotation)
        return cos(a), sin(a)