from __future__ import annotations
import copy
import re
from dataclasses import dataclass, field
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path
from .bone import Bone
from .bone_group import BoneGroup
from .image_layer import ImageLayer
from .limb import Limb
from .pivot import DEFAULT_ELASTICITY, Pivot, new_id
from .transform2d import Similarity, fit_similarity


# Pivot drag behaviors, in hotkey cycle order: (id, label). See Skeleton.drag_pivot.
DRAG_MODES = (("limb", "Limb"), ("ragdoll", "Ragdoll"), ("stiff", "Stiff"), ("chain", "Chain"))


@dataclass
class Skeleton:
    name: str = "Character"
    pivots: dict[str, Pivot] = field(default_factory=dict)
    bones: dict[str, Bone] = field(default_factory=dict)
    images: dict[str, ImageLayer] = field(default_factory=dict)
    groups: dict[str, BoneGroup] = field(default_factory=dict)
    limbs: dict[str, Limb] = field(default_factory=dict)
    # Pivots the current interactive drag keeps still (see _local_move);
    # the drag-release settle() honours and then clears it.
    _drag_fixed: set[str] = field(default_factory=set, repr=False, compare=False)
    # The project's floors/walls (shared list, set by Project.sync_obstacles).
    # Joints are kept out of them by solve() and every interactive drag.
    obstacles: list = field(default_factory=list, repr=False, compare=False)

    def collide(self, skip=()) -> bool:
        """Push every joint that's inside a floor/wall out through its nearest
        side. `skip` pivots stay put. Returns True if anything moved."""
        if not self.obstacles:
            return False
        moved = False
        for pid, pivot in self.pivots.items():
            if pid in skip or pivot.on_bone in self.bones or pivot.pinned_to in self.pivots:
                continue
            for obstacle in self.obstacles:
                x, y = obstacle.push_out(pivot.x, pivot.y)
                if (x, y) != (pivot.x, pivot.y):
                    pivot.set_position(x, y)
                    moved = True
        return moved

    def _stiff_collide(self, grabbed: str) -> bool:
        """Push the whole rig out of every floor/wall as one rigid piece —
        unlike collide(), which pushes each joint out independently and, if
        applied here, would compress the bones between a joint that's been
        pushed out and one (like `grabbed`) that keeps moving. Repeatedly
        finds whichever pivot needs the biggest push-out and applies that
        same offset to every pivot, until nothing's left inside."""
        if not self.obstacles:
            return False
        moved = False
        for _ in range(8):
            worst, worst_mag = None, 1e-9
            for pid, pivot in self.pivots.items():
                if pid == grabbed or pivot.on_bone in self.bones or pivot.pinned_to in self.pivots:
                    continue
                for obstacle in self.obstacles:
                    x, y = obstacle.push_out(pivot.x, pivot.y)
                    mag = hypot(x - pivot.x, y - pivot.y)
                    if mag > worst_mag:
                        worst_mag, worst = mag, (x - pivot.x, y - pivot.y)
            if worst is None:
                break
            self._translate_pivots(self.pivots, *worst)
            moved = True
        return moved

    def add_pivot(self, pivot: Pivot) -> Pivot:
        self.pivots[pivot.id] = pivot
        return pivot

    def add_bone(self, bone: Bone) -> Bone:
        self.bones[bone.id] = bone
        if bone.parent_id and bone.parent_id in self.bones:
            parent = self.bones[bone.parent_id]
            if bone.id not in parent.children:
                parent.children.append(bone.id)
        return bone

    def create_bone(self, start_xy: tuple[float,float], end_xy: tuple[float,float], parent_id: str|None=None,
                    name: str|None=None, start_pivot_id: str|None=None, end_pivot_id: str|None=None) -> Bone:
        start = self.pivots[start_pivot_id] if start_pivot_id in self.pivots else self.add_pivot(Pivot(*start_xy))
        end = self.pivots[end_pivot_id] if end_pivot_id in self.pivots else self.add_pivot(Pivot(*end_xy))
        bone = Bone.from_points(name or f"Bone {len(self.bones)+1}", start, end)
        bone.parent_id = parent_id
        self.add_bone(bone)
        return bone

    def spawn_child_bone(self, pivot_id: str, length: float|None=None, rotation: float|None=None,
                         end_xy: tuple[float,float]|None=None) -> Bone|None:
        if pivot_id not in self.pivots:
            return None
        owners = self.bones_for_pivot(pivot_id)
        owner = next((b for b in owners if b.end_pivot_id == pivot_id), owners[0] if owners else None)
        pivot = self.pivots[pivot_id]
        if end_xy is None:
            if owner is None and (length is None or rotation is None):
                return None
            length = owner.length if length is None else length
            rotation = owner.rotation if rotation is None else rotation
            end_xy = (pivot.x + cos(radians(rotation)) * length, pivot.y + sin(radians(rotation)) * length)
        return self.create_bone(pivot.position, end_xy, parent_id=owner.id if owner else None, start_pivot_id=pivot_id)

    def remove_bone(self, bone_id: str) -> None:
        bone = self.bones.pop(bone_id, None)
        if not bone:
            return
        self.remove_from_group(bone_id)
        if bone.parent_id in self.bones:
            parent = self.bones[bone.parent_id]
            if bone_id in parent.children:
                parent.children.remove(bone_id)
        for child_id in list(bone.children):
            if child_id in self.bones:
                self.bones[child_id].parent_id = None
        for helper in [p for p in self.pivots.values() if p.on_bone == bone_id]:
            self.remove_pivot(helper.id)
        for pivot_id in (bone.start_pivot_id, bone.end_pivot_id):
            if not self.bones_for_pivot(pivot_id):
                self.remove_pivot(pivot_id)

    def bones_for_pivot(self, pivot_id: str) -> list[Bone]:
        return [b for b in self.bones.values() if pivot_id in (b.start_pivot_id, b.end_pivot_id)]

    def bone_segment(self, bone: Bone) -> tuple[float, float, float, float]:
        """The bone drawn as a rigid rod: from its start pivot, exactly `length` toward its end pivot."""
        a = self.pivots[bone.start_pivot_id]
        b = self.pivots[bone.end_pivot_id]
        dx, dy = b.x - a.x, b.y - a.y
        d = hypot(dx, dy) or 1.0
        return a.x, a.y, a.x + dx / d * bone.length, a.y + dy / d * bone.length

    def remove_pivot(self, pivot_id: str) -> None:
        self.pivots.pop(pivot_id, None)
        for p in self.pivots.values():
            if p.pinned_to == pivot_id:
                p.pinned_to = None
        for helper in [p for p in self.pivots.values() if p.on_bone and p.on_bone not in self.bones]:
            self.remove_pivot(helper.id)
        for img in self.images.values():
            if pivot_id in img.pivot_ids:
                img.pivot_ids = []
                img.anchors = []

    def subtree_bone_ids(self, bone_id: str) -> list[str]:
        result: list[str] = []
        stack = [bone_id]
        while stack:
            current = stack.pop()
            if current in self.bones and current not in result:
                result.append(current)
                stack.extend(self.bones[current].children)
        return result

    def translate_bone(self, bone_id: str, dx: float, dy: float) -> None:
        if bone_id not in self.bones:
            return
        self._local_move(self._pivots_of(self.subtree_bone_ids(bone_id)), dx, dy)

    # -- local posing: what an interactive drag is allowed to move ----------
    #
    # A drag only disturbs the part of the rig it belongs to. Whatever hangs
    # below the grabbed point comes along rigidly; the chain of joints above
    # it bends, up to the nearest branch joint (3+ bones meet — a shoulder or
    # hip hub) or the root, which stays put; the rest of the rig doesn't move.
    # Before this, every other pivot was free, so each bone split its
    # correction between both ends and pulling a hand dragged the whole body.

    def downstream_pivots(self, pivot_id: str) -> set[str]:
        """Every pivot hanging below `pivot_id`: the far ends of bones that
        start there, and everything below those."""
        out: set[str] = set()
        stack = [pivot_id]
        while stack:
            pid = stack.pop()
            for b in self.bones.values():
                if b.start_pivot_id == pid and b.end_pivot_id not in out and b.end_pivot_id != pivot_id:
                    out.add(b.end_pivot_id)
                    stack.append(b.end_pivot_id)
        return out

    def _chain_above(self, pivot_id: str) -> list[str]:
        """Joints above `pivot_id` that bend to follow it, nearest first,
        ending with the joint that stays put (a branch joint or the root) —
        or [] if nothing is above it."""
        chain: list[str] = []
        current = pivot_id
        while True:
            parent = next((b for b in self.bones.values() if b.end_pivot_id == current), None)
            if parent is None:
                return chain
            joint = parent.start_pivot_id
            if joint == pivot_id or joint in chain:
                return chain
            chain.append(joint)
            is_root = not any(b.end_pivot_id == joint for b in self.bones.values())
            if is_root or len(self.bones_for_pivot(joint)) >= 3:
                return chain  # the last entry is the fixed base
            current = joint

    def _local_move(self, pivot_ids, dx: float, dy: float) -> None:
        seeds = [pid for pid in dict.fromkeys(pivot_ids) if pid in self.pivots]
        if len(seeds) == 1 and self._follow_root(seeds[0], dx, dy):
            return
        # A locked group is one rigid piece: touching any of it moves all of it.
        for pid in list(seeds):
            for bone in self.bones_for_pivot(pid):
                group = self.group_for_bone(bone.id)
                if group and group.locked:
                    seeds.extend(p for p in self._pivots_of(group.bone_ids) if p not in seeds)
        carried = set(seeds)
        for pid in seeds:
            carried |= self.downstream_pivots(pid)
        self._translate_pivots(carried, dx, dy)
        self.collide(skip=set(self.pivots) - carried)
        chains = {pid: self._chain_above(pid) for pid in seeds}
        bending = {j for chain in chains.values() for j in chain[:-1]} - carried
        self._drag_fixed = set(self.pivots) - carried - bending
        self.solve(carried, fixed=self._drag_fixed)
        for pid, chain in chains.items():
            if chain and chain[-1] not in carried:
                self._limit_reach([*reversed(chain), pid], carried)
        if self.collide(skip=self._drag_fixed):
            self.solve(set(), iterations=12, fixed=self._drag_fixed)
        self._apply_pins()

    def _follow_root(self, pivot_id: str, dx: float, dy: float) -> bool:
        """Dragging a chain's root pulls the chain along behind it like a rope:
        each joint trails toward where it was, one bone length from the joint
        ahead of it, so pulling drags the body after it and pushing folds it
        back. Moving everything below the root by the same offset instead used
        to slide the whole rig as one frozen piece. False when this isn't a
        free root (anything above it, or a locked group on it), so the normal
        drag applies."""
        if any(b.end_pivot_id == pivot_id for b in self.bones.values()):
            return False
        below = [b for b in self.bones.values() if b.start_pivot_id == pivot_id]
        if not below or any((g := self.group_for_bone(b.id)) and g.locked for b in below):
            return False
        root = self.pivots[pivot_id]
        root.set_position(root.x + dx, root.y + dy)
        self._finish_trail(pivot_id, self._trail([pivot_id], downstream_only=True))
        return True

    def fit_lengths(self) -> None:
        """Pull any bone whose ends sit outside its elastic give back to its
        length, keeping its angle and carrying everything below it along.
        Bones already within their give are left exactly as they are."""
        roots = [b.start_pivot_id for b in self.bones.values()
                 if not any(o.end_pivot_id == b.start_pivot_id for o in self.bones.values())]
        seen, queue = set(roots), list(dict.fromkeys(roots))
        while queue:
            lead = self.pivots[queue.pop(0)]
            for bone in self.bones.values():
                if bone.start_pivot_id != lead.id or bone.end_pivot_id in seen:
                    continue
                end = self.pivots[bone.end_pivot_id]
                vx, vy = end.x - lead.x, end.y - lead.y
                dist = hypot(vx, vy)
                if dist > 1e-9 and abs(dist / bone.length - 1.0) > self.bone_give(bone) + 1e-6:
                    k = bone.length / dist
                    dx, dy = lead.x + vx * k - end.x, lead.y + vy * k - end.y
                    self._translate_pivots({end.id} | self.downstream_pivots(end.id), dx, dy)
                seen.add(end.id)
                queue.append(end.id)
        self.sync_pins()

    def _trail(self, leaders: list[str], downstream_only: bool) -> set[str]:
        """Rope-follow outward from `leaders` (already moved): each joint
        reached is set one bone length from the joint that reached it, on
        the side where it already was. Returns every pivot placed."""
        moved, queue = set(leaders), list(leaders)
        while queue:
            lead = self.pivots[queue.pop(0)]
            for bone in self.bones.values():
                if bone.start_pivot_id == lead.id:
                    other_id = bone.end_pivot_id
                elif bone.end_pivot_id == lead.id and not downstream_only:
                    other_id = bone.start_pivot_id
                else:
                    continue
                if other_id in moved:
                    continue
                other = self.pivots[other_id]
                vx, vy = other.x - lead.x, other.y - lead.y
                dist = hypot(vx, vy)
                if dist < 1e-9:
                    sign = 1.0 if other_id == bone.end_pivot_id else -1.0
                    vx, vy, dist = sign * cos(radians(bone.rotation)), sign * sin(radians(bone.rotation)), 1.0
                other.set_position(lead.x + vx / dist * bone.length, lead.y + vy / dist * bone.length)
                moved.add(other_id)
                queue.append(other_id)
        return moved

    def _finish_trail(self, grabbed: str, moved: set[str]) -> None:
        self._drag_fixed = set(self.pivots) - moved
        if self.collide(skip=self._drag_fixed | {grabbed}):
            self.solve({grabbed}, iterations=12, fixed=self._drag_fixed)
        self._apply_pins()

    def _chain_drag(self, pivot_id: str, x: float, y: float) -> None:
        parent = next((b for b in self.bones.values() if b.end_pivot_id == pivot_id), None)
        p = self.pivots[pivot_id]
        if parent is None:
            p.set_position(x, y)  # a root: nothing is nearer the root, so it just leads
        else:
            # Swing about the fixed parent joint at the bone's length.
            j = self.pivots[parent.start_pivot_id]
            vx, vy = x - j.x, y - j.y
            dist = hypot(vx, vy)
            if dist < 1e-9:
                return
            p.set_position(j.x + vx / dist * parent.length, j.y + vy / dist * parent.length)
        self._finish_trail(pivot_id, self._trail([pivot_id], downstream_only=True))

    def _limit_reach(self, path: list[str], carried: set[str]) -> None:
        """Walk a bent chain from its fixed base out to the grabbed point and
        pull in any joint that ended up beyond its bone's longest stretch —
        so a drag past arm's length straightens the arm and leaves the hand
        short of the cursor, instead of stretching bones or pulling the base."""
        for j, k in zip(path, path[1:]):
            bone = next((b for b in self.bones.values()
                         if {b.start_pivot_id, b.end_pivot_id} == {j, k}), None)
            if bone is None:
                return
            pj, pk = self.pivots[j], self.pivots[k]
            dx, dy = pk.x - pj.x, pk.y - pj.y
            dist = hypot(dx, dy)
            # A drag past arm's length straightens the limb at its real
            # length. Only give deliberately raised above the default lets a
            # pull stretch a bone; the default is just the solver's softness.
            reach = bone.length * (1.0 + max(0.0, self.bone_give(bone) - DEFAULT_ELASTICITY))
            if dist <= reach or dist < 1e-9:
                continue
            scale = reach / dist
            sx, sy = pj.x + dx * scale - pk.x, pj.y + dy * scale - pk.y
            # The grabbed point drags everything hanging off it along with it.
            moving = carried if k == path[-1] else {k}
            self._translate_pivots(moving, sx, sy)

    def swing_bone(self, bone_id: str, from_xy: tuple[float, float], to_xy: tuple[float, float]) -> None:
        """Rotate a bone about its start joint by the angle the pointer swept
        from `from_xy` to `to_xy`, carrying everything below it. Nothing above
        the bone moves — grabbing an upper arm swings the arm, not the body."""
        bone = self.bones.get(bone_id)
        if bone is None:
            return
        origin = self.pivots[bone.start_pivot_id]
        ox, oy = origin.x, origin.y
        turn = atan2(to_xy[1] - oy, to_xy[0] - ox) - atan2(from_xy[1] - oy, from_xy[0] - ox)
        c, s = cos(turn), sin(turn)
        moving = {bone.end_pivot_id} | self.downstream_pivots(bone.end_pivot_id)
        moving.discard(bone.start_pivot_id)
        for pid in moving:
            p = self.pivots[pid]
            rx, ry = p.x - ox, p.y - oy
            p.set_position(ox + rx * c - ry * s, oy + rx * s + ry * c)
        self._drag_fixed = set(self.pivots) - moving
        # A swing into a floor/wall bends at the contact instead of passing through.
        if self.collide(skip=self._drag_fixed):
            self.solve(set(), iterations=12, fixed=self._drag_fixed)
        self._apply_pins()

    def pin_pivot(self, pivot_id: str, target_pivot_id: str) -> bool:
        if pivot_id == target_pivot_id or pivot_id not in self.pivots or target_pivot_id not in self.pivots:
            return False
        # Prevent a trivial two-node cycle.
        current = target_pivot_id
        seen = set()
        while current and current not in seen:
            seen.add(current)
            if current == pivot_id:
                return False
            current = self.pivots[current].pinned_to if current in self.pivots else None
        self.pivots[pivot_id].pinned_to = target_pivot_id
        self.sync_pins()
        return True

    def merge_pivots(self, source_id: str, target_id: str) -> bool:
        if source_id == target_id or source_id not in self.pivots or target_id not in self.pivots:
            return False
        for bone in self.bones.values():
            ends = {bone.start_pivot_id, bone.end_pivot_id}
            if source_id in ends and target_id in ends:
                return False  # would collapse this bone to zero length
        for bone in self.bones.values():
            if bone.start_pivot_id == source_id:
                bone.start_pivot_id = target_id
            if bone.end_pivot_id == source_id:
                bone.end_pivot_id = target_id
        for pivot in self.pivots.values():
            if pivot.pinned_to == source_id:
                pivot.pinned_to = target_id
        self.pivots.pop(source_id, None)
        for bone in self.bones_for_pivot(target_id):
            bone.update_from_points(self.pivots[bone.start_pivot_id], self.pivots[bone.end_pivot_id])
        self.sync_pins()
        return True

    def pin_to_bone(self, pivot_id: str, bone_id: str, t: float) -> bool:
        """Pin a bone-end pivot to a sliding point along another bone.

        Creates an invisible helper pivot locked to param `t` (0..1) of the host
        bone's rod, then pins `pivot_id` to it. The pinned bone can then swing
        around that point while both bones stay rigid.
        """
        if pivot_id not in self.pivots or bone_id not in self.bones:
            return False
        if bone_id in {b.id for b in self.bones_for_pivot(pivot_id)}:
            return False  # can't pin a bone to itself
        ax, ay, bx, by = self.bone_segment(self.bones[bone_id])
        t = max(0.0, min(1.0, t))
        helper = self.add_pivot(Pivot(ax + (bx - ax) * t, ay + (by - ay) * t))
        helper.on_bone = bone_id
        helper.on_bone_t = t
        self.pivots[pivot_id].pinned_to = helper.id
        self.sync_pins()
        return True

    def unpin_pivot(self, pivot_id: str) -> None:
        pivot = self.pivots.get(pivot_id)
        if not pivot:
            return
        target = self.pivots.get(pivot.pinned_to) if pivot.pinned_to else None
        pivot.pinned_to = None
        if target is not None and target.on_bone and not self.bones_for_pivot(target.id):
            # drop the now-orphaned on-bone helper
            self.remove_pivot(target.id)

    def set_pin_slide(self, pivot_id: str, t: float) -> bool:
        """Slide a bone-pinned pivot's anchor point along its host bone (0=start, 1=end)."""
        pivot = self.pivots.get(pivot_id)
        if not pivot or not pivot.pinned_to:
            return False
        helper = self.pivots.get(pivot.pinned_to)
        if not helper or helper.on_bone not in self.bones:
            return False
        helper.on_bone_t = max(0.0, min(1.0, t))
        self.settle()
        return True

    def sync_pins(self) -> None:
        self._apply_pins()

    def roots(self) -> list[Bone]:
        return [b for b in self.bones.values() if b.parent_id is None]

    def children_of(self, bone_id: str) -> list[Bone]:
        bone = self.bones.get(bone_id)
        return [self.bones[c] for c in bone.children if c in self.bones] if bone else []

    # -- bone groups ("folders") -------------------------------------------

    def create_group(self, name: str, bone_ids) -> BoneGroup:
        group = BoneGroup(name=name)
        self.groups[group.id] = group
        self.add_to_group(group.id, bone_ids)
        return group

    def group_for_bone(self, bone_id: str) -> BoneGroup | None:
        return next((g for g in self.groups.values() if bone_id in g.bone_ids), None)

    def add_to_group(self, group_id: str, bone_ids) -> None:
        group = self.groups.get(group_id)
        if not group:
            return
        for bid in bone_ids:
            if bid not in self.bones:
                continue
            other = self.group_for_bone(bid)
            if other is not None and other is not group:
                other.bone_ids.remove(bid)
            if bid not in group.bone_ids:
                group.bone_ids.append(bid)

    def remove_from_group(self, bone_id: str) -> None:
        group = self.group_for_bone(bone_id)
        if group:
            group.bone_ids.remove(bone_id)

    def remove_group(self, group_id: str) -> None:
        self.groups.pop(group_id, None)

    def set_group_locked(self, group_id: str, locked: bool) -> bool:
        group = self.groups.get(group_id)
        if not group:
            return False
        group.locked = locked
        return True

    def is_effectively_locked(self, bone_id: str) -> bool:
        """True if this bone can't stretch/lengthen — either locked itself, or a
        member of a locked group (which fuses the whole group as one rigid bone)."""
        bone = self.bones.get(bone_id)
        if not bone:
            return False
        if bone.locked:
            return True
        group = self.group_for_bone(bone_id)
        return bool(group and group.locked)

    # -- limbs (reusable, mountable subtrees) -------------------------------

    def limb_for_bone(self, bone_id: str) -> Limb | None:
        return next((l for l in self.limbs.values() if bone_id in l.bone_ids), None)

    def limb_for_pivot(self, pivot_id: str) -> Limb | None:
        return next(
            (l for l in self.limbs.values() if pivot_id in l.pivot_ids or pivot_id == l.mount_pivot_id),
            None,
        )

    def mount_limb(self, limb: Limb, host_pivot_id: str) -> bool:
        """Fuse a detached limb's mount pivot onto a host pivot.

        Uses the existing merge_pivots — no separate attach mechanism.
        Whatever position/orientation the limb was left in at the moment of
        this call becomes its permanent "true north" on this host, since
        mount_frame() (local_frame.py) always reads the *current* pivot
        positions live, not anything captured at mount time.

        merge_pivots collapses the limb's own mount pivot away (it becomes
        the host's pivot id), so the limb's bookkeeping has to follow that:
        pivot_ids drops it, mount_pivot_id becomes the host's id.
        """
        if limb.mounted or host_pivot_id not in self.pivots:
            return False
        if not self.merge_pivots(limb.mount_pivot_id, host_pivot_id):
            return False
        limb.pivot_ids = [pid for pid in limb.pivot_ids if pid != limb.mount_pivot_id]
        limb.mount_pivot_id = host_pivot_id
        limb.mounted = True
        return True

    def absorb(self, other: "Skeleton", own_pivot_id: str, other_pivot_id: str) -> dict[str, str] | None:
        """Fuse a whole second rig into this one at a single joint — the
        same graft-then-merge_pivots mechanism mount_limb uses, applied to
        every bone/pivot/image of `other` instead of a limb's subtree.

        `other` is grafted in shifted so its chosen pivot lands exactly on
        ours *before* merging. merge_pivots moves nothing — it just points
        the source pivot's bones at the target and recomputes their
        length/rotation from wherever the target already is — so merging
        two rigs that sit apart on the canvas would stretch the joining
        bones across the gap. mount_limb gets away without this because the
        user positions a limb first; whole rigs can be anywhere.

        graft() doesn't carry groups or limbs, so those are copied here,
        remapped through the graft's id maps. Bone names are kept as-is
        (not renumbered): they're the other rig's user-facing names.

        `other` itself is left untouched. Returns other's old pivot id ->
        this skeleton's pivot id (the merged pivot maps to own_pivot_id),
        or None if nothing was changed.
        """
        own = self.pivots.get(own_pivot_id)
        theirs = other.pivots.get(other_pivot_id)
        if own is None or theirs is None:
            return None
        pivots, bones, images = other.extract(
            list(other.bones), pivot_ids=list(other.pivots), image_ids=list(other.images)
        )
        offset = (own.x - theirs.x, own.y - theirs.y)
        _, pid_map, bid_map = self._graft_impl(pivots, bones, images, offset, rename=False)
        if not self.merge_pivots(pid_map[other_pivot_id], own_pivot_id):
            return None  # unreachable with fresh ids, but never leave half a fuse
        pid_map[other_pivot_id] = own_pivot_id

        for group in other.groups.values():
            copy_ = BoneGroup(name=group.name, locked=group.locked,
                              bone_ids=[bid_map[b] for b in group.bone_ids if b in bid_map])
            self.groups[copy_.id] = copy_
        for limb in other.limbs.values():
            copy_ = copy.deepcopy(limb)
            copy_.id = new_id()
            copy_.mount_pivot_id = pid_map.get(limb.mount_pivot_id, limb.mount_pivot_id)
            copy_.first_joint_pivot_id = pid_map.get(limb.first_joint_pivot_id, limb.first_joint_pivot_id)
            copy_.bone_ids = [bid_map[b] for b in limb.bone_ids if b in bid_map]
            # Order matters: Motions are positional against pivot_ids (see Limb).
            copy_.pivot_ids = [pid_map[p] for p in limb.pivot_ids if p in pid_map]
            self.limbs[copy_.id] = copy_
        return pid_map

    # -- duplicate / graft -------------------------------------------------

    def extract(self, bone_ids, pivot_ids=(), image_ids=()):
        """Gather a self-contained slice: the given bones, every pivot they touch,
        their on-bone helper pivots, plus any free pivots / images asked for and
        images whose every bound pivot falls inside the slice. Returns references."""
        bset = [bid for bid in dict.fromkeys(bone_ids) if bid in self.bones]
        bidset = set(bset)
        bones = [self.bones[bid] for bid in bset]
        pids: list[str] = []
        seen: set[str] = set()

        def want(pid: str) -> None:
            if pid in self.pivots and pid not in seen:
                seen.add(pid)
                pids.append(pid)

        for b in bones:
            want(b.start_pivot_id)
            want(b.end_pivot_id)
        for pid in pivot_ids:
            want(pid)
        for p in self.pivots.values():
            if p.on_bone in bidset:
                want(p.id)

        pidset = set(pids)
        image_ids = set(image_ids)
        images = [
            img for img in self.images.values()
            if img.id in image_ids
            or (img.pivot_ids and all(pid in pidset for pid in img.pivot_ids))
        ]
        return [self.pivots[pid] for pid in pids], bones, images

    def _next_bone_number(self) -> int:
        n = 0
        for b in self.bones.values():
            m = re.fullmatch(r"Bone (\d+)", b.name)
            if m:
                n = max(n, int(m.group(1)))
        return n + 1

    def graft(self, pivots, bones, images, offset=(0.0, 0.0), rename: bool = False) -> list[str]:
        """Copy the given pivots/bones/images into this skeleton with fresh ids,
        remapping every internal reference. References that point outside the set
        are dropped (parent -> root, pin -> unpinned). When `rename` is set, each
        grafted bone takes the next free "Bone N" name. Returns the new bone ids."""
        new_bone_ids, _pid_map, _bid_map = self._graft_impl(pivots, bones, images, offset, rename)
        return new_bone_ids

    def graft_with_map(self, pivots, bones, images, offset=(0.0, 0.0), rename: bool = False):
        """Same as graft(), but also returns the old-id -> new-id maps for
        pivots and bones — needed by Limb import, which has to follow a
        specific pivot (the mount) and bone through the id remap rather than
        just getting a flat list of new bone ids back."""
        return self._graft_impl(pivots, bones, images, offset, rename)

    def _graft_impl(self, pivots, bones, images, offset, rename: bool):
        dx, dy = offset
        next_num = self._next_bone_number()
        pid_map = {p.id: new_id() for p in pivots}
        bid_map = {b.id: new_id() for b in bones}

        for p in pivots:
            np = copy.deepcopy(p)
            np.id = pid_map[p.id]
            np.set_position(np.x + dx, np.y + dy)
            np.pinned_to = pid_map.get(np.pinned_to)
            if np.on_bone in bid_map:
                np.on_bone = bid_map[np.on_bone]
            else:
                np.on_bone = None
                np.on_bone_t = 0.0
            self.add_pivot(np)

        for b in bones:
            nb = copy.deepcopy(b)
            nb.id = bid_map[b.id]
            nb.start_pivot_id = pid_map.get(b.start_pivot_id, b.start_pivot_id)
            nb.end_pivot_id = pid_map.get(b.end_pivot_id, b.end_pivot_id)
            nb.parent_id = bid_map.get(b.parent_id)
            nb.children = [bid_map[c] for c in b.children if c in bid_map]
            if rename:
                nb.name = f"Bone {next_num}"
                next_num += 1
            self.bones[nb.id] = nb
            parent = self.bones.get(nb.parent_id)
            if parent and nb.id not in parent.children:
                parent.children.append(nb.id)

        z = 1 + max((img.z_index for img in self.images.values()), default=0)
        for img in images:
            ni = copy.deepcopy(img)
            ni.id = new_id()
            ni.name = self.unique_image_name(img.name or Path(img.path).name)
            ni.z_index = z
            z += 1
            remapped = [pid_map[pid] for pid in img.pivot_ids if pid in pid_map]
            if len(remapped) == len(img.pivot_ids):
                ni.pivot_ids = remapped
            else:
                ni.pivot_ids = []
                ni.anchors = []
            if not ni.pivot_ids:
                ni.x += dx
                ni.y += dy
            self.images[ni.id] = ni

        return [bid_map[b.id] for b in bones], pid_map, bid_map

    def duplicate(self, bone_ids, pivot_ids=(), image_ids=(), offset=(24.0, 24.0)) -> list[str]:
        return self.graft(*self.extract(bone_ids, pivot_ids, image_ids), offset=offset, rename=True)

    def flip(self, bone_ids, pivot_ids=(), axis: str = "h") -> bool:
        """Mirror the given bones (+ pivots) about the center of their own bounding
        box — x for a horizontal flip, y for a vertical one. Bone lengths are an
        isometry of reflection, so they're untouched; rotation is recomputed to
        match the mirrored direction. Pins into the mirrored set still win (they're
        reapplied afterward), so a pin to something outside the selection holds."""
        pivots, bones, _ = self.extract(bone_ids, pivot_ids)
        real = [p for p in pivots if p.on_bone not in self.bones]
        if not real:
            return False
        xs = [p.x for p in real]
        ys = [p.y for p in real]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        for p in real:
            if axis == "h":
                p.set_position(2 * cx - p.x, p.y)
            else:
                p.set_position(p.x, 2 * cy - p.y)
        for b in bones:
            start, end = self.pivots.get(b.start_pivot_id), self.pivots.get(b.end_pivot_id)
            if start and end:
                b.update_from_points(start, end)
        self.sync_pins()
        return True

    def _pivots_of(self, bone_ids) -> set[str]:
        pids: set[str] = set()
        for bid in bone_ids:
            bone = self.bones.get(bid)
            if bone:
                pids.add(bone.start_pivot_id)
                pids.add(bone.end_pivot_id)
        return pids

    def _translate_pivots(self, pivot_ids, dx: float, dy: float) -> None:
        for pid in pivot_ids:
            pivot = self.pivots.get(pid)
            if pivot:
                pivot.set_position(pivot.x + dx, pivot.y + dy)

    def bone_give(self, bone: Bone) -> float:
        """How far this bone's ends may drift from its rest length, as a fraction."""
        if self.is_effectively_locked(bone.id):
            return 0.0
        a = self.pivots.get(bone.start_pivot_id)
        b = self.pivots.get(bone.end_pivot_id)
        return max(a.elasticity if a else 0.0, b.elasticity if b else 0.0)

    def attract(self, skip=()) -> set[str]:
        """Pull joints near a magnetic floor/wall onto it (see Collider.attract).
        Returns the pivots that moved."""
        pulled: set[str] = set()
        for obstacle in self.obstacles:
            if obstacle.magnet <= 0:
                continue
            for pid, pivot in self.pivots.items():
                if pid in skip or pivot.on_bone in self.bones or pivot.pinned_to in self.pivots:
                    continue
                x, y = obstacle.attract(pivot.x, pivot.y)
                if (x, y) != (pivot.x, pivot.y):
                    pivot.set_position(x, y)
                    pulled.add(pid)
        return pulled

    def solve(self, anchors, iterations: int = 24, fixed=(), attract: bool = True) -> None:
        """Relax bones back toward their rest length; joints keep the slack, never the bones.

        `anchors` are pivots the user is holding — they never move. A bone's length is
        an invariant here: the only thing that flexes is how far a shared joint is
        allowed to drift from where each rigid bone would place it, governed by the
        joint pivot's elasticity with a gentle, progressively firmer pull-back.
        `fixed` pivots stay exactly where they are.
        """
        held = set(anchors)
        fixed = set(fixed)

        def hard_fixed(pid: str) -> bool:
            # Structurally immovable — nothing the solver does can budge it.
            # Distinct from merely "held" (a live drag target): a drag target
            # still has to stay within reach of a hard-fixed point on the
            # same bone, rather than being exempted from that bone's rigid
            # length the moment both ends look "fixed" for any reason.
            p = self.pivots.get(pid)
            return bool(p and (pid in fixed or p.pinned_to in self.pivots
                               or p.on_bone in self.bones))

        for _ in range(max(1, iterations)):
            self._apply_pins(skip=held)
            for bone in self.bones.values():
                a = self.pivots.get(bone.start_pivot_id)
                b = self.pivots.get(bone.end_pivot_id)
                if a is None or b is None:
                    continue
                a_held, b_held = bone.start_pivot_id in held, bone.end_pivot_id in held
                af = hard_fixed(bone.start_pivot_id) or a_held
                bf = hard_fixed(bone.end_pivot_id) or b_held
                if af and bf:
                    if a_held == b_held:
                        # Both held (moved together, e.g. a rigid multi-bone
                        # drag — already in sync) or both hard-fixed for
                        # independent reasons with no active drag to referee —
                        # neither has a valid move to make here.
                        continue
                    # Exactly one end is currently held. A live drag always
                    # contests a static lock on that same point, so the held
                    # end gives way (gets pulled back to the bone's max
                    # reach) while the other, undragged end stays put.
                    af, bf = not a_held, not b_held
                dx, dy = b.x - a.x, b.y - a.y
                dist = hypot(dx, dy) or 1e-6
                rest = bone.length
                give = self.bone_give(bone)
                max_drift = give * rest
                over = dist - rest
                if max_drift < 1e-6:
                    target = rest
                else:
                    t = over / max_drift
                    # eased toward the limit: near-linear early, asymptotically approaching ±max_drift
                    eased = t / (1.0 + abs(t))
                    target = rest + max_drift * eased
                ux, uy = dx / dist, dy / dist
                if af:
                    b.set_position(a.x + ux * target, a.y + uy * target)
                elif bf:
                    a.set_position(b.x - ux * target, b.y - uy * target)
                else:
                    mx, my = (a.x + b.x) * 0.5, (a.y + b.y) * 0.5
                    a.set_position(mx - ux * target * 0.5, my - uy * target * 0.5)
                    b.set_position(mx + ux * target * 0.5, my + uy * target * 0.5)
            self.collide(skip=fixed)
        self._apply_pins(skip=held)
        if attract and self.obstacles:
            # Once per solve (not per iteration, which would compound it into
            # a hard snap): magnetic floors pull nearby free joints on, then the
            # rest of the rig re-settles around those grounded points.
            grounded = self.attract(skip=held | fixed)
            if grounded:
                self.solve(held | grounded, iterations=8, fixed=fixed, attract=False)

    def _apply_pins(self, skip=()) -> None:
        skip = set(skip)
        for pivot in self.pivots.values():
            if pivot.on_bone in self.bones:
                ax, ay, bx, by = self.bone_segment(self.bones[pivot.on_bone])
                t = pivot.on_bone_t
                pivot.set_position(ax + (bx - ax) * t, ay + (by - ay) * t)
        for pivot in self.pivots.values():
            if pivot.id not in skip and pivot.pinned_to in self.pivots:
                target = self.pivots[pivot.pinned_to]
                pivot.set_position(target.x, target.y)

    def move_bone_rigid(self, bone_id: str, dx: float, dy: float) -> None:
        self.move_bones_rigid([bone_id], dx, dy)

    def move_bones_rigid(self, bone_ids, dx: float, dy: float) -> None:
        """Translate the given bones as one rigid group (and whatever hangs
        below them); only the chains above them bend — see _local_move."""
        ids = [bid for bid in bone_ids if bid in self.bones]
        if not ids:
            return
        self._local_move(self._pivots_of(ids), dx, dy)

    def drag_pivot(self, pivot_id: str, x: float, y: float, mode: str = "limb") -> None:
        """Move a pivot toward (x, y). `mode` (see DRAG_MODES) picks what the
        rest of the rig does: "limb" bends the chain above and carries what
        hangs below; "ragdoll" makes every other joint trail loosely behind;
        "stiff" moves the whole rig as one rigid piece; "chain" moves only
        this pivot and what's beyond it (away from the root), swinging it
        about its parent joint — nothing nearer the root moves."""
        if pivot_id not in self.pivots:
            return
        p = self.pivots[pivot_id]
        dx, dy = x - p.x, y - p.y
        if mode == "stiff":
            self._translate_pivots(self.pivots, dx, dy)
            # Resolve colliders now, not at settle(): every pivot is about to
            # be marked fixed below, which would otherwise make settle()'s
            # own collide() a no-op (fixed pivots are always skipped) and
            # leave the rig clipped inside a floor/wall for good. Pushed out
            # as one rigid piece (_stiff_collide), not pivot-by-pivot like
            # collide() — collide() pushing each joint out independently
            # while the grabbed pivot keeps moving compresses the bones
            # between them, which "stiff" must never do.
            self._stiff_collide(pivot_id)
            self._drag_fixed = set(self.pivots)
            self._apply_pins()
        elif mode == "ragdoll":
            p.set_position(x, y)
            self._finish_trail(pivot_id, self._trail([pivot_id], downstream_only=False))
        elif mode == "chain":
            self._chain_drag(pivot_id, x, y)
        else:
            self._local_move([pivot_id], dx, dy)

    def settle(self) -> None:
        """Run the solver to rest — call once when a drag ends for the elastic
        snap-back. Right after a drag, the part of the rig that drag kept
        still stays still here too."""
        fixed, self._drag_fixed = self._drag_fixed, set()
        self.solve(set(), iterations=60, fixed=fixed)

    def resize_bone(self, bone_id: str, x: float, y: float, gap: float = 0.0) -> None:
        """Drag the length handle: aim the bone at (x, y) and set its length to reach it."""
        bone = self.bones.get(bone_id)
        if not bone or self.is_effectively_locked(bone_id):
            return
        start = self.pivots[bone.start_pivot_id]
        dx, dy = x - start.x, y - start.y
        dist = hypot(dx, dy)
        bone.set_length(max(1.0, dist - gap))
        bone.set_rotation(degrees(atan2(dy, dx)))
        bone.sync_end_from_start(start, self.pivots[bone.end_pivot_id])
        self.solve({bone.start_pivot_id})

    # -- images -------------------------------------------------------------

    def unique_image_name(self, base: str) -> str:
        """`base` if free, else `base (1)`, `base (2)`, ... — so two imports of the
        same file (or two grafted copies) stay tellable apart in the asset list."""
        existing = {img.name for img in self.images.values()}
        if base not in existing:
            return base
        n = 1
        while f"{base} ({n})" in existing:
            n += 1
        return f"{base} ({n})"

    def add_image(self, path: str, x: float = 0.0, y: float = 0.0, name: str | None = None) -> ImageLayer:
        z = 1 + max((img.z_index for img in self.images.values()), default=0)
        image = ImageLayer(path=path, name=self.unique_image_name(name or Path(path).name), x=x, y=y, z_index=z)
        self.images[image.id] = image
        return image

    def remove_image(self, image_id: str) -> None:
        self.images.pop(image_id, None)

    def image_transform(self, image: ImageLayer) -> Similarity:
        if image.bound and all(pid in self.pivots for pid in image.pivot_ids):
            dst = self._image_dst_points(image.pivot_ids)
            return fit_similarity([tuple(a) for a in image.anchors], dst)
        return Similarity(image.x, image.y, image.rotation, image.scale)

    def _image_dst_points(self, pivot_ids) -> list[tuple[float, float]]:
        """World points these pivots fit against, in `pivot_ids` order.

        When an image is bound to exactly one bone's own two endpoints, track
        that bone's rigid rendered segment (always exactly `bone.length`
        apart) instead of the raw pivots. A non-rigid bone's pivots can drift
        a little whenever *anything else* in the connected rig moves (normal
        joint "give" rippling through the solve) — for a same-bone image that
        drift was visible as an unrelated resize/skew. Spanning multiple
        joints still deliberately tracks live pivot positions, since that's
        what lets an image stretch across the joints it's skinned to.
        """
        bone = self._sole_bone_for(pivot_ids)
        if bone is not None:
            ax, ay, bx, by = self.bone_segment(bone)
            return [(ax, ay) if pid == bone.start_pivot_id else (bx, by) for pid in pivot_ids]
        return [(self.pivots[pid].x, self.pivots[pid].y) for pid in pivot_ids]

    def _sole_bone_for(self, pivot_ids) -> Bone | None:
        if len(pivot_ids) != 2:
            return None
        wanted = set(pivot_ids)
        for bone in self.bones.values():
            if {bone.start_pivot_id, bone.end_pivot_id} == wanted:
                return bone
        return None

    def attach_image_layer(self, image_id: str, pivot_ids) -> bool:
        """Bind an image to >=2 pivots, freezing where each pivot sits in image space."""
        image = self.images.get(image_id)
        pids = [pid for pid in dict.fromkeys(pivot_ids) if pid in self.pivots]
        if not image or len(pids) < 2:
            return False
        current = self.image_transform(image)
        dst = self._image_dst_points(pids)
        image.pivot_ids = pids
        image.anchors = [list(current.inverse(x, y)) for x, y in dst]
        return True

    def detach_image_layer(self, image_id: str) -> None:
        image = self.images.get(image_id)
        if not image:
            return
        current = self.image_transform(image)
        image.x, image.y, image.rotation, image.scale = current.tx, current.ty, current.rotation, current.scale
        image.pivot_ids = []
        image.anchors = []

    def set_bone_end_from_geometry(self, bone_id: str, end_xy: tuple[float,float]) -> None:
        bone = self.bones[bone_id]
        start = self.pivots[bone.start_pivot_id]
        end = self.pivots[bone.end_pivot_id]
        end.set_position(*end_xy)
        bone.update_from_points(start, end)
        self.sync_pins()

    def set_bone_rotation(self, bone_id: str, rotation: float) -> None:
        bone = self.bones[bone_id]
        bone.set_rotation(rotation)
        bone.sync_end_from_start(self.pivots[bone.start_pivot_id], self.pivots[bone.end_pivot_id])
        self.solve({bone.start_pivot_id})

    def set_bone_length(self, bone_id: str, length: float) -> None:
        bone = self.bones[bone_id]
        bone.set_length(length)
        bone.sync_end_from_start(self.pivots[bone.start_pivot_id], self.pivots[bone.end_pivot_id])
        self.solve({bone.start_pivot_id})