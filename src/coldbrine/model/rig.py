"""Rig: one Skeleton + its own Animation, as an independent unit in a
multi-rig project, plus the Animate-mode Attachment that lets one rig ride
on another rig's pivot without either of them being structurally changed.

Two rigs relate in one of two ways:

- Fuse (Edit mode, Skeleton.absorb): permanent. The second rig's bones and
  pivots are grafted into the first, one pivot pair is merged, and the
  second Rig ceases to exist. Undoable only through the normal undo stack.
- Attach (Animate mode, Attachment): reversible. Both rigs stay separate
  and keep animating independently; at display time the attached rig is
  translated so its snapped pivot sits on the target pivot. Nothing about
  the offset is ever written into either rig's own pose data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .animation import Animation, apply_pose
from .pivot import new_id
from .skeleton import Skeleton


@dataclass
class Attachment:
    """This rig follows another rig's pivot over [start_frame, end_frame).

    Deliberately a single slot per rig, not a history of spans: attaching
    again replaces whatever was there. Chains (A follows B follows C) are
    also deliberately unsupported for now — resolve_frame relies on "every
    target is itself unattached" to get away with a two-pass order.

    `own_pivot_id` is the pivot of *this* rig that was snapped onto the
    target — that's the point held fixed to the target, so it's the
    attached rig's effective root for as long as the attachment holds.
    """
    target_rig_id: str
    target_pivot_id: str
    own_pivot_id: str
    start_frame: int
    end_frame: int | None = None  # exclusive; None = to the end of the timeline

    def covers(self, frame: int) -> bool:
        return self.start_frame <= frame and (self.end_frame is None or frame < self.end_frame)


@dataclass
class Rig:
    """`active` False hides a rig without touching any of its data: it's
    skipped by frame resolution, rendering and export, and turning it back
    on restores it exactly as it was. Deleting a rig is the permanent
    counterpart (Project.remove_rig)."""
    skeleton: Skeleton = field(default_factory=Skeleton)
    animation: Animation = field(default_factory=Animation)
    attached_to: Attachment | None = None
    id: str = field(default_factory=new_id)
    active: bool = True

    def translate(self, dx: float, dy: float) -> None:
        """Move the whole rig — pivots, free images, and every stored pose —
        so it looks the same, just somewhere else."""
        for pivot in self.skeleton.pivots.values():
            pivot.set_position(pivot.x + dx, pivot.y + dy)
        for image in self.skeleton.images.values():
            if not image.pivot_ids:
                image.x += dx
                image.y += dy
        anim = self.animation
        anim.rest_pose = {pid: (x + dx, y + dy) for pid, (x, y) in anim.rest_pose.items()}
        anim.poses = {f: {pid: (x + dx, y + dy) for pid, (x, y) in pose.items()} for f, pose in anim.poses.items()}

    def release(self, frame: int) -> None:
        """Stop following the target from `frame` onward. Releasing at or
        before the span's start leaves nothing of it, so the record goes."""
        att = self.attached_to
        if att is None:
            return
        if frame <= att.start_frame:
            self.attached_to = None
        elif att.end_frame is None or frame < att.end_frame:
            att.end_frame = frame


def attachment_offset(rig: Rig, rigs_by_id: dict[str, Rig], frame: int) -> tuple[float, float] | None:
    """How far `rig` must be translated on `frame` so its snapped pivot sits
    on its target pivot — or None if no attachment applies on that frame
    (none set, frame outside the span, or target rig/pivot gone).

    Reads both pivots' *current* positions, so the target rig must already
    be showing `frame` when this is called.
    """
    att = rig.attached_to
    if att is None or not att.covers(frame):
        return None
    target = rigs_by_id.get(att.target_rig_id)
    if target is None or target is rig or not target.active:
        return None
    tp = target.skeleton.pivots.get(att.target_pivot_id)
    own = rig.skeleton.pivots.get(att.own_pivot_id)
    if tp is None or own is None:
        return None
    return tp.x - own.x, tp.y - own.y


def apply_attachments(rigs: Iterable[Rig], frame: int) -> None:
    """Second half of resolve_frame on its own: shift each attached rig onto
    its target's *current* pivot position, without re-applying any poses.

    Idempotent — once a rig sits on its target the offset is zero — so the
    canvas can call this on every rebuild during a drag, which is what lets
    an attached rig follow its target live while the target is being posed.
    """
    rigs = [r for r in rigs if r.active]
    by_id = {r.id: r for r in rigs}
    for rig in rigs:
        offset = attachment_offset(rig, by_id, frame)
        if offset is None:
            continue
        dx, dy = offset
        for pivot in rig.skeleton.pivots.values():
            pivot.set_position(pivot.x + dx, pivot.y + dy)


def resolve_frame(rigs: Iterable[Rig], frame: int) -> None:
    """Put every rig into its displayed state for `frame`, attachments applied.

    The single place attachments take effect. Every rig's own pose is
    applied first, so by the time an attached rig is placed its target is
    already showing this frame — correct for any rig set, since chains
    aren't allowed. A rig past its own frame_count simply holds its last
    Set pose (pose_for_display already continues the nearest Set frame to
    the left).

    The attach offset is a pure translation recomputed every frame. That
    makes it translation-invariant with respect to the rig's own pose data:
    capturing the on-screen (already offset) pose straight back into the
    attached rig's Animation — as posing does — and resolving it again
    later lands in exactly the same place, so no inverse transform is ever
    needed when saving.

    Inactive (hidden) rigs are skipped entirely — they keep whatever state
    they were last shown in, which is what makes re-showing one lossless.

    Free (unbound) images are deliberately NOT offset: they're structure,
    not pose, and aren't restored by apply_pose, so offsetting them every
    frame would accumulate drift.
    """
    rigs = [r for r in rigs if r.active]
    for rig in rigs:
        pose = rig.animation.display_pose(frame, rig.skeleton)
        if pose:
            apply_pose(rig.skeleton, pose)
            # A key stored before a bone's length was changed in Edit would
            # otherwise show that bone squashed or pulled apart.
            rig.skeleton.fit_lengths()
    apply_attachments(rigs, frame)
