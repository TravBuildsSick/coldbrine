from __future__ import annotations
from dataclasses import dataclass, field
from .pivot import new_id


@dataclass
class ImageLayer:
    """A PNG placed in the scene. Free-floating until it is bound to >=2 pivots.

    While free, its transform is the stored x / y / rotation / scale. Once
    `pivot_ids` holds two or more pivots, the transform is derived every frame
    from those pivots and `anchors` (image-local pixel coords captured at bind
    time), so the image tracks — and scales with — the joints it is attached to.

    `scale_x` / `scale_y` are a separate, independent-axis pre-stretch of the raw
    pixmap content, meant to be dialled in while the image is still free (before
    attaching). They multiply on top of whichever placement above applies and are
    unaffected by attach/detach, since the uniform placement scale/rotation and
    the pixel-content stretch are orthogonal.
    """
    path: str
    id: str = field(default_factory=new_id)
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    scale: float = 1.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    z_index: int = 0
    pivot_ids: list[str] = field(default_factory=list)
    anchors: list[list[float]] = field(default_factory=list)

    @property
    def bound(self) -> bool:
        return len(self.pivot_ids) >= 2 and len(self.anchors) == len(self.pivot_ids)