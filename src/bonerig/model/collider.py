from __future__ import annotations
from dataclasses import dataclass, field
from .pivot import new_id


MAGNET_REACH = 120.0


@dataclass
class Collider:
    """A solid floor or wall: an axis-aligned box joints can't enter.

    Scene-level (shared by every rig in a project) and editor-only — it's
    never drawn in exports. A floor is just a wide, flat one.
    """
    x: float
    y: float
    width: float
    height: float
    id: str = field(default_factory=new_id)
    # 0..1. Pulls nearby joints onto the surface when a drag is let go and
    # in Solve's in-betweens, so feet stay planted. Reach grows with it,
    # up to MAGNET_REACH px at full strength.
    magnet: float = 0.0

    def contains(self, px: float, py: float) -> bool:
        return self.x < px < self.x + self.width and self.y < py < self.y + self.height

    def push_out(self, px: float, py: float) -> tuple[float, float]:
        """(px, py) moved out through the nearest side, if it's inside."""
        if not self.contains(px, py):
            return px, py
        exits = (
            (px - self.x, (self.x, py)),
            (self.x + self.width - px, (self.x + self.width, py)),
            (py - self.y, (px, self.y)),
            (self.y + self.height - py, (px, self.y + self.height)),
        )
        return min(exits, key=lambda e: e[0])[1]

    def attract(self, px: float, py: float) -> tuple[float, float]:
        """(px, py) pulled toward the nearest point on this box's outline, by
        `magnet` of the gap, if it's within reach; unchanged otherwise."""
        if self.magnet <= 0 or self.contains(px, py):
            return px, py
        cx = min(max(px, self.x), self.x + self.width)
        cy = min(max(py, self.y), self.y + self.height)
        gap = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5
        if gap < 1e-9 or gap > MAGNET_REACH * self.magnet:
            return px, py
        return px + (cx - px) * self.magnet, py + (cy - py) * self.magnet
