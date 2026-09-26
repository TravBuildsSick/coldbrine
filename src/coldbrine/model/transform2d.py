from __future__ import annotations
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin


@dataclass
class Similarity:
    """Translation + rotation (degrees) + uniform scale, about the image's (0, 0)."""
    tx: float = 0.0
    ty: float = 0.0
    rotation: float = 0.0
    scale: float = 1.0

    def apply(self, u: float, v: float) -> tuple[float, float]:
        a = radians(self.rotation)
        c, s = cos(a) * self.scale, sin(a) * self.scale
        return self.tx + c * u - s * v, self.ty + s * u + c * v

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        a = radians(-self.rotation)
        inv = 1.0 / (self.scale or 1.0)
        c, s = cos(a) * inv, sin(a) * inv
        dx, dy = x - self.tx, y - self.ty
        return c * dx - s * dy, s * dx + c * dy

    def origin(self) -> tuple[float, float]:
        return self.tx, self.ty


def fit_similarity(src_pts, dst_pts) -> Similarity:
    """Least-squares similarity mapping image-space `src_pts` onto world `dst_pts`."""
    pts = list(zip(src_pts, dst_pts))
    n = len(pts)
    if n == 0:
        return Similarity()
    sx = sum(p[0][0] for p in pts) / n
    sy = sum(p[0][1] for p in pts) / n
    dx = sum(p[1][0] for p in pts) / n
    dy = sum(p[1][1] for p in pts) / n
    denom = num_c = num_s = 0.0
    for (ux, uy), (wx, wy) in pts:
        ux -= sx; uy -= sy; wx -= dx; wy -= dy
        denom += ux * ux + uy * uy
        num_c += wx * ux + wy * uy
        num_s += wy * ux - wx * uy
    if denom < 1e-9:
        return Similarity(dx, dy, 0.0, 1.0)
    c, s = num_c / denom, num_s / denom
    scale = hypot(c, s) or 1.0
    rot = degrees(atan2(s, c))
    a = radians(rot)
    tx = dx - scale * (cos(a) * sx - sin(a) * sy)
    ty = dy - scale * (sin(a) * sx + cos(a) * sy)
    return Similarity(tx, ty, rot, scale)