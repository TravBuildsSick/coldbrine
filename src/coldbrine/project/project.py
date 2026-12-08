from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from ..model import Animation, Collider, ImageLayer, Skeleton
from ..model.rig import Rig


@dataclass
class FrameBorder:
    """A fixed output frame in scene coordinates: top-left (x, y) plus size.

    Per-project data, not a global setting — it's the canvas one particular
    animation is framed for, so it's saved with the project. When set, it's
    also the export's camera box (see viewport/export.py), so the guide on
    the canvas and the exported frame are the same rectangle.
    """
    width: float
    height: float
    x: float = 0.0
    y: float = 0.0

    def bounds(self) -> tuple[float, float, float, float]:
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass
class Backdrop:
    """A PNG shown behind everything on the canvas, placed with its top-left
    at (x, y) and scaled uniformly. Editor reference only unless `export` is
    set, in which case it's rendered as the animation's background."""
    path: str
    x: float = 0.0
    y: float = 0.0
    scale: float = 1.0
    export: bool = True


class Project:
    """A set of independent rigs, one of which is active (being edited).

    There is one timeline for the whole project: every rig shares the same
    frame count, fps and easing curve (see sync_timeline), and timeline
    edits — Set, Clear, Solve, ranges, length — apply to every visible rig
    together. Each rig still stores its own keyframes in its own Animation,
    since pose data is per-skeleton; only the timeline itself is shared.

    One rig is the ordinary case, not a special mode: Project(skeleton=...,
    animation=...) builds a one-rig project exactly as before. The
    `skeleton` / `animation` properties alias the *active* rig — nearly
    every editor operation means "act on what the user is working on",
    which is exactly the active rig, so those call sites stay unchanged.
    Only code that has to see every rig at once (rendering, frame
    resolution, save, undo) walks `rigs`.
    """

    def __init__(self, skeleton: Skeleton | None = None, animation: Animation | None = None,
                 *, rigs: list[Rig] | None = None, active_rig_id: str | None = None,
                 path: Path | None = None, frame: FrameBorder | None = None,
                 colliders: list[Collider] | None = None, backdrop: Backdrop | None = None) -> None:
        if not rigs:
            rigs = [Rig(skeleton=skeleton or Skeleton(), animation=animation or Animation())]
        self.rigs: dict[str, Rig] = {r.id: r for r in rigs}
        self.active_rig_id = active_rig_id if active_rig_id in self.rigs else rigs[0].id
        self.path = path
        self.frame = frame
        # Floors/walls and the backdrop are scene-level: shared by every rig.
        self.colliders: list[Collider] = list(colliders or [])
        self.backdrop = backdrop
        self.sync_timeline()
        self.sync_obstacles()

    @property
    def active_rig(self) -> Rig:
        return self.rigs[self.active_rig_id]

    @property
    def skeleton(self) -> Skeleton:
        return self.active_rig.skeleton

    @skeleton.setter
    def skeleton(self, value: Skeleton) -> None:
        self.active_rig.skeleton = value

    @property
    def animation(self) -> Animation:
        return self.active_rig.animation

    @animation.setter
    def animation(self, value: Animation) -> None:
        self.active_rig.animation = value

    @property
    def name(self) -> str:
        return self.path.stem if self.path else self.skeleton.name

    def add_rig(self, rig: Rig) -> Rig:
        self.rigs[rig.id] = rig
        self.sync_timeline()
        self.sync_obstacles()
        return rig

    # -- image layer stacking ------------------------------------------------

    def image_stack(self) -> list[tuple[Rig, ImageLayer]]:
        """Every image of every rig, back to front — the one stacking order
        the canvas and export both draw in. z_index is only unique within a
        rig, so ties (two rigs that both start numbering at 1) break by rig
        order, then by the image's order inside its rig."""
        entries = [(img.z_index, ri, ii, rig, img)
                   for ri, rig in enumerate(self.rigs.values())
                   for ii, img in enumerate(rig.skeleton.images.values())]
        entries.sort(key=lambda e: e[:3])
        return [(e[3], e[4]) for e in entries]

    def restack_images(self, front_to_back: list[str]) -> None:
        """Reorder the listed images (ids, front first) and renumber z_index
        so every image has a unique place in the stack. Images not listed —
        those of hidden rigs — keep their slots; the listed ones are dealt
        back into the slots the listed ones already occupied."""
        order = [img for _rig, img in self.image_stack()]
        by_id = {img.id: img for img in order}
        wanted = [by_id[i] for i in dict.fromkeys(reversed(front_to_back)) if i in by_id]
        slots = [i for i, img in enumerate(order) if img in wanted]
        for slot, img in zip(slots, wanted):
            order[slot] = img
        for z, img in enumerate(order):
            img.z_index = z

    def move_image(self, image_id: str, direction: int) -> bool:
        """Move a visible image one step toward the viewer (direction > 0)
        or away (< 0) among the visible images. False if it can't move."""
        visible = [img.id for rig, img in reversed(self.image_stack()) if rig.active]
        if image_id not in visible:
            return False
        i = visible.index(image_id)
        j = i - (1 if direction > 0 else -1)
        if not 0 <= j < len(visible):
            return False
        visible[i], visible[j] = visible[j], visible[i]
        self.restack_images(visible)
        return True

    def sync_obstacles(self) -> None:
        """Point every rig's skeleton at the project's one floors/walls list."""
        for rig in self.rigs.values():
            rig.skeleton.obstacles = self.colliders

    # -- the shared timeline ------------------------------------------------

    def sync_timeline(self) -> None:
        """Make every rig agree on the timeline: the active rig's fps and
        easing curve (one shared EaseCurve object, so editing it edits it for
        all), and the longest frame count any rig has — a rig brought in
        with a longer animation grows the timeline rather than losing frames."""
        source = self.active_rig.animation
        count = max(r.animation.frame_count for r in self.rigs.values())
        for rig in self.rigs.values():
            anim = rig.animation
            anim.frame_count = count
            anim.fps = source.fps
            anim.easing = source.easing
            anim.blend_gaps = source.blend_gaps

    def timeline_rigs(self) -> list[Rig]:
        """The rigs timeline edits act on: every visible one."""
        return [r for r in self.rigs.values() if r.active]

    def set_frames(self) -> set[int]:
        """Frames that are Set on any visible rig."""
        return {f for r in self.timeline_rigs() for f in r.animation.set_frames()}

    def is_set(self, frame: int) -> bool:
        return any(r.animation.is_set(frame) for r in self.timeline_rigs())

    def set_frame_count(self, count: int) -> None:
        """Resize every rig's timeline; keyframes past the new end are dropped."""
        for rig in self.rigs.values():
            anim = rig.animation
            anim.frame_count = count
            for f in [f for f in anim.poses if f >= count]:
                del anim.poses[f]
            anim.solved = {f for f in anim.solved if f < count}

    def set_blend_gaps(self, enabled: bool) -> None:
        for rig in self.rigs.values():
            rig.animation.blend_gaps = enabled

    def set_fps(self, fps: float) -> None:
        for rig in self.rigs.values():
            rig.animation.fps = fps

    def followers_of(self, rig_id: str) -> list[Rig]:
        """Active rigs whose Attachment targets `rig_id`. A hidden follower
        doesn't count — it isn't resolved, so it needs nothing from its
        target while hidden."""
        return [r for r in self.rigs.values()
                if r.active and r.attached_to and r.attached_to.target_rig_id == rig_id]

    def remove_rig(self, rig_id: str) -> bool:
        """Delete a rig for good. Never removes the last rig — a project
        always has one to edit. Any rig that followed it is released
        (attachment cleared), so nothing is left pointing at a rig that no
        longer exists. The active rig moves to the first remaining visible
        rig, if the deleted one was active."""
        if rig_id not in self.rigs or len(self.rigs) == 1:
            return False
        del self.rigs[rig_id]
        for rig in self.rigs.values():
            if rig.attached_to and rig.attached_to.target_rig_id == rig_id:
                rig.attached_to = None
        if self.active_rig_id == rig_id:
            visible = [r for r in self.rigs.values() if r.active]
            self.active_rig_id = (visible or list(self.rigs.values()))[0].id
        return True

    def rig_for_pivot(self, pivot_id: str) -> Rig | None:
        return next((r for r in self.rigs.values() if pivot_id in r.skeleton.pivots), None)

    def rig_for_bone(self, bone_id: str) -> Rig | None:
        return next((r for r in self.rigs.values() if bone_id in r.skeleton.bones), None)

    def rig_for_image(self, image_id: str) -> Rig | None:
        return next((r for r in self.rigs.values() if image_id in r.skeleton.images), None)

    def fuse(self, host_rig_id: str, host_pivot_id: str, other_rig_id: str, other_pivot_id: str) -> bool:
        """Fuse `other` into `host` at the given pivot pair; `other` is removed.

        Its keyframes are dropped (the caller confirms that with the user
        first) — two independent pose timelines can't be meaningfully mixed
        frame by frame. Its rest pose is kept, shifted by the same offset
        absorb() grafts with and carried into host's rest pose, so scrubbing
        an empty frame still has a baseline for the new pivots.

        Attachments are kept consistent: anything that followed a pivot on
        `other` now follows the same (remapped) pivot on `host`, and an
        attachment between the two rigs themselves is dropped, since a rig
        can't follow itself.
        """
        host, other = self.rigs.get(host_rig_id), self.rigs.get(other_rig_id)
        if host is None or other is None or host is other:
            return False
        hp = host.skeleton.pivots.get(host_pivot_id)
        op = other.skeleton.pivots.get(other_pivot_id)
        if hp is None or op is None:
            return False
        dx, dy = hp.x - op.x, hp.y - op.y
        pid_map = host.skeleton.absorb(other.skeleton, host_pivot_id, other_pivot_id)
        if pid_map is None:
            return False

        if host.animation.rest_pose:
            for old_id, new_pid in pid_map.items():
                if new_pid == host_pivot_id or new_pid not in host.skeleton.pivots:
                    continue
                if old_id in other.animation.rest_pose:
                    x, y = other.animation.rest_pose[old_id]
                    host.animation.rest_pose[new_pid] = (x + dx, y + dy)
                else:
                    p = host.skeleton.pivots[new_pid]
                    host.animation.rest_pose[new_pid] = (p.x, p.y)

        del self.rigs[other.id]
        if host.attached_to and host.attached_to.target_rig_id == other.id:
            host.attached_to = None
        for rig in self.rigs.values():
            att = rig.attached_to
            if att and att.target_rig_id == other.id:
                att.target_rig_id = host.id
                att.target_pivot_id = pid_map.get(att.target_pivot_id, att.target_pivot_id)
        if self.active_rig_id not in self.rigs:
            self.active_rig_id = host.id
        return True
