"""Limb: a saved, reusable bone/pivot/image subtree that can be spawned into
any rig, mounted onto it (fusing its mount pivot onto a chosen host pivot),
and — once mounted — can play back a recorded Motion: a per-frame movement
stored relative to the mount pivot's position and the mount -> first-joint
direction, so it replays correctly no matter where or which way the limb
ends up mounted.

Fusing the mount pivot into a host pivot (see Skeleton.mount_limb) makes the
limb's bones structurally ordinary — indistinguishable from anything else on
the rig. Limb is what stays behind afterward to make that cluster of bones,
and its Motions, findable again.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .pivot import new_id


@dataclass
class Motion:
    """A recorded, replayable movement for a Limb.

    `frames` maps a frame index (0-based, relative to the start of the
    recording — not a timeline frame number) to a list of (local_x,
    local_y) positions, positionally matched to the owning Limb's
    `pivot_ids` (frames[offset][i] is the position of pivot_ids[i]) —
    *not* keyed by literal pivot id. A Motion has to replay on a freshly
    grafted copy of the limb with entirely new ids (or a different host
    skeleton's copy of the same limb file), so the literal ids it was
    captured from mean nothing there; positional order survives a graft
    intact (graft preserves list order), so that's what a Motion is
    actually keyed by.

    Positions are in the limb's own local frame (origin = mount pivot,
    +x axis = mount -> first-joint direction) *at the moment of capture*,
    never in world/absolute coordinates — that's what makes a Motion
    replayable at a different position or facing later (see
    model/local_frame.py).
    """
    name: str
    frame_count: int
    frames: dict[int, list[tuple[float, float]]] = field(default_factory=dict)
    id: str = field(default_factory=new_id)


@dataclass
class Limb:
    """A Limb, from the moment it's spawned (still detached) through being
    mounted onto a host rig.

    `mount_pivot_id` and `first_joint_pivot_id` are the two roles a saved
    Limb file always carries (see project/serializer.py's save_limb): the
    pivot that gets fused onto a host, and the pivot at the other end of
    its bone, whose direction from the mount defines "true north" for this
    limb — both for recording a Motion and for replaying one later.

    `mounted` is False for a freshly-spawned, still-floating copy, and True
    once Skeleton.mount_limb has fused it onto a host pivot. Mounting
    replaces `mount_pivot_id` with the host's own pivot id (the limb's
    original mount pivot is gone — merged away) and drops it from
    `pivot_ids`, since it's no longer this limb's own pivot.
    """
    name: str
    mount_pivot_id: str
    first_joint_pivot_id: str
    bone_ids: list[str] = field(default_factory=list)
    pivot_ids: list[str] = field(default_factory=list)
    motions: list[Motion] = field(default_factory=list)
    mounted: bool = False
    id: str = field(default_factory=new_id)

    def motion(self, motion_id: str) -> Motion | None:
        return next((m for m in self.motions if m.id == motion_id), None)
