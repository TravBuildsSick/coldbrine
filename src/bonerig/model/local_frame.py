"""World <-> local conversions for a Limb's mount frame.

A limb's local frame: origin = the mount pivot's position, +x axis = the
direction from the mount to its first joint. This is the coordinate system
a Motion is recorded in (model/limb.py) and replayed against — recomputed
fresh from wherever the mount actually is/faces each time, so the same
Motion works regardless of where or which way the limb ends up mounted.
"""
from __future__ import annotations

from math import atan2, cos, sin

Frame = tuple[float, float, float]  # origin_x, origin_y, angle_radians


def mount_frame(skeleton, mount_pivot_id: str, first_joint_pivot_id: str) -> Frame:
    """The limb's current local frame, read live off the skeleton."""
    mount = skeleton.pivots[mount_pivot_id]
    joint = skeleton.pivots[first_joint_pivot_id]
    angle = atan2(joint.y - mount.y, joint.x - mount.x)
    return mount.x, mount.y, angle


def world_to_local(x: float, y: float, frame: Frame) -> tuple[float, float]:
    ox, oy, angle = frame
    dx, dy = x - ox, y - oy
    c, s = cos(-angle), sin(-angle)
    return dx * c - dy * s, dx * s + dy * c


def local_to_world(lx: float, ly: float, frame: Frame) -> tuple[float, float]:
    ox, oy, angle = frame
    c, s = cos(angle), sin(angle)
    return ox + lx * c - ly * s, oy + lx * s + ly * c
