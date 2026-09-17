from __future__ import annotations
from dataclasses import dataclass, field
from .pivot import new_id


@dataclass
class BoneGroup:
    """A named folder of bones. Locking it fuses its member bones into one rigid
    unit: each member is treated as give=0 in the solver (same as `Bone.locked`),
    so a connected chain of them holds its shape and any drag on one member
    carries the whole group along, exactly as a single locked bone would."""
    name: str
    bone_ids: list[str] = field(default_factory=list)
    id: str = field(default_factory=new_id)
    locked: bool = False