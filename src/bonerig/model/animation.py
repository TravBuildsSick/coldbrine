"""Animation data model: poses, frames, and Solve.

A pose is a snapshot of pivot positions for one frame. Frames are either
posed (have stored data) or empty. Solve fills a segment between two posed
frames by linearly distributing changed-pivot deltas and running the elastic
solver at each in-between frame.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .local_frame import local_to_world, mount_frame, world_to_local
from .ease_curve import EaseCurve

if TYPE_CHECKING:
    from .limb import Limb, Motion
    from .skeleton import Skeleton


# pivot_id -> (x, y)
Pose = dict[str, tuple[float, float]]


def capture_pose(skeleton: Skeleton) -> Pose:
    """Snapshot every pivot's current world position."""
    return {pid: (p.x, p.y) for pid, p in skeleton.pivots.items()}


def apply_pose(skeleton: Skeleton, pose: Pose, settle: bool = False) -> None:
    """Write pose positions onto the skeleton's pivots.

    Does not run the solver by default — the pose is already a solved
    snapshot. Call settle=True only when you want elastic snap-back after a
    partial write (e.g. during interactive posing).
    """
    for pid, (x, y) in pose.items():
        pivot = skeleton.pivots.get(pid)
        if pivot is not None:
            pivot.set_position(x, y)
    # Keep on-bone helpers / pins consistent with the new positions.
    skeleton.sync_pins()
    if settle:
        skeleton.settle()


def pose_differs(a: Pose, b: Pose, epsilon: float = 1e-6) -> set[str]:
    """Return pivot ids whose positions differ between two poses."""
    changed: set[str] = set()
    ids = set(a) | set(b)
    for pid in ids:
        ax, ay = a.get(pid, (0.0, 0.0))
        bx, by = b.get(pid, (0.0, 0.0))
        if abs(ax - bx) > epsilon or abs(ay - by) > epsilon:
            changed.add(pid)
    return changed


@dataclass
class Animation:
    """Timeline of poses keyed by frame index (0-based).

    `frame_count` is the total number of frames on the timeline (including
    empty ones). Posed frames are those present in `poses`.
    """
    frame_count: int = 24
    fps: float = 12.0
    poses: dict[int, Pose] = field(default_factory=dict)
    # Rest pose captured when entering Animate mode / when the rig is built.
    # Used as the baseline when scrubbing to an empty frame before any poses exist.
    rest_pose: Pose = field(default_factory=dict)
    # Persistent, project-wide pacing curve — every Solve call samples
    # whichever part of this falls in its own [a, b] range, unless overridden
    # by a scoped curve for that one call (see EditorWindow._solve_scoped_easing,
    # which is intentionally NOT stored here since it's per-Solve scratch data).
    easing: EaseCurve = field(default_factory=EaseCurve)

    def is_posed(self, frame: int) -> bool:
        """Legacy name — same as is_set (committed pose data on the frame)."""
        return frame in self.poses

    def is_set(self, frame: int) -> bool:
        """True if this frame has committed pose data (Set in the MVP sense)."""
        return frame in self.poses

    def get_pose(self, frame: int) -> Pose | None:
        return self.poses.get(frame)

    def set_pose(self, frame: int, pose: Pose) -> None:
        if 0 <= frame < self.frame_count:
            self.poses[frame] = dict(pose)

    def clear_pose(self, frame: int) -> None:
        self.poses.pop(frame, None)

    def clear_range(self, start: int, end: int) -> list[int]:
        """Unset every Set frame in [start, end] (inclusive). Returns the frames cleared."""
        lo, hi = (start, end) if start <= end else (end, start)
        cleared = [f for f in range(lo, hi + 1) if f in self.poses]
        for f in cleared:
            del self.poses[f]
        return cleared

    def remove_range(self, start: int, end: int) -> None:
        """Delete frames [start, end] outright; every later frame shifts left
        to fill the gap and frame_count shrinks by the same amount."""
        lo, hi = (start, end) if start <= end else (end, start)
        n = hi - lo + 1
        self.poses = {
            (f - n if f > hi else f): pose
            for f, pose in self.poses.items()
            if not (lo <= f <= hi)
        }
        self.frame_count = max(2, self.frame_count - n)

    def posed_frames(self) -> list[int]:
        return sorted(f for f in self.poses if 0 <= f < self.frame_count)

    def set_frames(self) -> list[int]:
        """Frame indices that are Set (have committed pose data)."""
        return self.posed_frames()

    def ensure_rest(self, skeleton: Skeleton) -> None:
        if not self.rest_pose:
            self.rest_pose = capture_pose(skeleton)

    def pose_for_display(self, frame: int) -> Pose | None:
        """Pose to show when scrubbing to `frame`.

        Prefer the stored pose; otherwise continue the nearest Set frame to
        the left (an Unset frame is a hold of whatever came before it), and
        only fall back to the captured rest pose if nothing has been Set yet
        at or before this frame.
        """
        if frame in self.poses:
            return self.poses[frame]
        left = [f for f in self.poses if f <= frame]
        if left:
            return self.poses[max(left)]
        return self.rest_pose or None


def solve_segment(
    skeleton: Skeleton,
    pose_a: Pose,
    pose_b: Pose,
    frame_a: int,
    frame_b: int,
    easing: EaseCurve | None = None,
) -> dict[int, Pose]:
    """Solve between two posed frames and return poses for every frame in [A, B].

    1. Identify changed pivots between A and B.
    2. Distribute each changed pivot's delta across frames strictly between A
       and B (and include A and B themselves) — evenly by default, or paced
       by `easing` if one is given (see EaseCurve.progress_at).
    3. At each frame, set interpolated positions for changed pivots as held
       anchors, run the elastic solver so the rest of the rig settles, then
       capture the resulting pose.

    Overwrites any previously stored data in the range when the caller bakes
    the result into Animation.poses.
    """
    if frame_b <= frame_a:
        return {frame_a: dict(pose_a)}

    changed = pose_differs(pose_a, pose_b)
    n_steps = frame_b - frame_a  # number of intervals
    result: dict[int, Pose] = {}

    # Always bake the endpoints from the source poses (already solved).
    result[frame_a] = dict(pose_a)
    result[frame_b] = dict(pose_b)

    if not changed:
        # Nothing moved — fill intermediates with a copy of A (or B; same).
        for f in range(frame_a + 1, frame_b):
            result[f] = dict(pose_a)
        return result

    for f in range(frame_a + 1, frame_b):
        t = easing.progress_at(frame_a, frame_b, f) if easing is not None else (f - frame_a) / n_steps
        # Build target positions for changed pivots via linear blend.
        targets: dict[str, tuple[float, float]] = {}
        for pid in changed:
            ax, ay = pose_a.get(pid, (0.0, 0.0))
            bx, by = pose_b.get(pid, (0.0, 0.0))
            targets[pid] = (ax + (bx - ax) * t, ay + (by - ay) * t)

        # Start from pose A geometry so non-changed pivots have a sensible base,
        # then overwrite changed ones and solve with those as anchors.
        apply_pose(skeleton, pose_a)
        for pid, (x, y) in targets.items():
            pivot = skeleton.pivots.get(pid)
            if pivot is not None:
                pivot.set_position(x, y)

        skeleton.solve(set(targets.keys()), iterations=24)
        skeleton.settle()
        result[f] = capture_pose(skeleton)

    # Restore endpoint B so the skeleton is left at the end of the segment.
    apply_pose(skeleton, pose_b)
    return result


def capture_motion(
    skeleton: Skeleton,
    animation: Animation,
    limb: Limb,
    name: str,
    start_frame: int,
    end_frame: int,
) -> Motion:
    """Record a Motion for `limb` from the animation's existing frames
    [start_frame, end_frame] (inclusive).

    At each frame, shows that frame the same way scrubbing would
    (pose_for_display), then records every one of the limb's own pivots —
    never the mount pivot itself — relative to the limb's mount frame *at
    that same frame* (see model/local_frame.py), positionally matched to
    `limb.pivot_ids` order (see Motion's docstring for why — not keyed by
    literal pivot id, since those mean nothing once this plays back on a
    freshly grafted copy with new ids). Recomputing the reference per
    frame, rather than once at start_frame, is what lets a limb that
    itself travels during the source recording (e.g. a whole arm being
    swung) still capture only its own relative motion, decoupled from that
    travel — the diagram this was specced from draws the mount and its
    first joint as the two points that are always "true," never as part of
    the recorded motion itself.
    """
    from .limb import Motion as _Motion  # local import: skeleton.py doesn't need Motion

    frames: dict[int, list[tuple[float, float]]] = {}
    for f in range(start_frame, end_frame + 1):
        pose = animation.pose_for_display(f)
        if pose:
            apply_pose(skeleton, pose)
        ref = mount_frame(skeleton, limb.mount_pivot_id, limb.first_joint_pivot_id)
        local: list[tuple[float, float]] = []
        for pid in limb.pivot_ids:
            pivot = skeleton.pivots.get(pid)
            local.append(world_to_local(pivot.x, pivot.y, ref) if pivot is not None else (0.0, 0.0))
        frames[f - start_frame] = local
    motion = _Motion(name=name, frame_count=end_frame - start_frame + 1, frames=frames)
    limb.motions.append(motion)
    return motion


def insert_motion(
    skeleton: Skeleton,
    animation: Animation,
    limb: Limb,
    motion: Motion,
    start_frame: int,
) -> dict[int, Pose]:
    """Play `motion` back onto `limb`, merged into `animation` starting at
    `start_frame` (extending frame_count if needed).

    `motion.frames[offset]` is positionally matched to `limb.pivot_ids` —
    frames[offset][i] belongs to pivot_ids[i] on *this* skeleton, which may
    have entirely different literal ids than whatever skeleton the motion
    was captured from (see Motion's docstring). At each target frame, the
    limb's mount frame is read from wherever the mount actually is *on
    that frame* — via pose_for_display, so an independently-animated mount
    (e.g. a shoulder already moving from another Solve segment) gets
    followed rather than frozen to a single instant. The motion's stored
    local data is converted to world positions against that frame, the
    solver runs so the rest of the limb (elastic give, pins) settles
    naturally — the same mechanism Solve uses for its in-between frames —
    and only this limb's own pivots are written into that frame's pose.
    Anything else already posed on that frame (other limbs, the rest of
    the body) is left untouched.
    """
    if animation.frame_count < start_frame + motion.frame_count:
        animation.frame_count = start_frame + motion.frame_count

    written: dict[int, Pose] = {}
    for offset in range(motion.frame_count):
        target_frame = start_frame + offset
        existing = animation.get_pose(target_frame) or {}
        base = animation.pose_for_display(target_frame)
        if base:
            apply_pose(skeleton, base)
        ref = mount_frame(skeleton, limb.mount_pivot_id, limb.first_joint_pivot_id)
        local = motion.frames.get(offset, [])
        targets: dict[str, tuple[float, float]] = {}
        for pid, (lx, ly) in zip(limb.pivot_ids, local):
            if pid in skeleton.pivots:
                targets[pid] = local_to_world(lx, ly, ref)
        for pid, (x, y) in targets.items():
            skeleton.pivots[pid].set_position(x, y)
        if targets:
            skeleton.solve(set(targets.keys()), iterations=24)
        skeleton.settle()

        full = capture_pose(skeleton)
        merged = dict(existing)
        for pid in limb.pivot_ids:
            if pid in full:
                merged[pid] = full[pid]
        animation.set_pose(target_frame, merged)
        written[target_frame] = merged
    return written
