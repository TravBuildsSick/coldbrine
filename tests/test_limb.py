"""Tests for Limb/Motion: mounting a detached limb, capturing and inserting
a Motion (including the cross-skeleton reorientation that a first version
of this got wrong — see capture_motion/insert_motion docstrings), merge
semantics, and the limb file round trip."""
from math import hypot
from pathlib import Path

from bonerig.model import Animation, Limb, Skeleton, capture_motion, capture_pose, insert_motion
from bonerig.model.local_frame import mount_frame, world_to_local
from bonerig.model.pivot import Pivot
from bonerig.project.serializer import load_limb, save_limb


def _arm(mount_xy=(0.0, 0.0), joint_xy=(0.0, -40.0), hand_xy=(0.0, -80.0)):
    """A torso pivot + a two-bone arm hanging off it, tagged as a Limb."""
    s = Skeleton()
    torso = s.add_pivot(Pivot(*mount_xy))
    upper = s.create_bone(mount_xy, joint_xy, start_pivot_id=torso.id)
    lower = s.create_bone(joint_xy, hand_xy, start_pivot_id=upper.end_pivot_id)
    limb = Limb(
        name="Arm",
        mount_pivot_id=torso.id,
        first_joint_pivot_id=upper.end_pivot_id,
        bone_ids=[upper.id, lower.id],
        pivot_ids=[upper.end_pivot_id, lower.end_pivot_id],
        mounted=True,
    )
    s.limbs[limb.id] = limb
    return s, torso, upper, lower, limb


def test_mount_limb_fuses_pivot_and_updates_bookkeeping():
    host = Skeleton()
    torso = host.add_pivot(Pivot(0, 0))
    mount = host.add_pivot(Pivot(100, 100))
    upper = host.create_bone((100, 100), (140, 100), start_pivot_id=mount.id)
    lower = host.create_bone((140, 100), (180, 100), start_pivot_id=upper.end_pivot_id)
    limb = Limb(
        name="Arm", mount_pivot_id=mount.id, first_joint_pivot_id=upper.end_pivot_id,
        bone_ids=[upper.id, lower.id], pivot_ids=[upper.end_pivot_id, lower.end_pivot_id],
        mounted=False,
    )
    host.limbs[limb.id] = limb

    assert host.bones_for_pivot(torso.id) == []
    ok = host.mount_limb(limb, torso.id)
    assert ok
    assert limb.mounted
    assert limb.mount_pivot_id == torso.id
    assert mount.id not in host.pivots  # merged away
    assert mount.id not in limb.pivot_ids
    assert len(host.bones_for_pivot(torso.id)) == 1


def test_mount_limb_fails_onto_unknown_pivot():
    s, torso, upper, lower, limb = _arm()
    limb.mounted = False
    assert s.mount_limb(limb, "not-a-real-pivot-id") is False
    assert limb.mounted is False


def test_capture_then_insert_same_skeleton_roundtrips():
    s, torso, upper, lower, limb = _arm()
    anim = Animation(frame_count=10, fps=12.0)
    anim.rest_pose = capture_pose(s)
    anim.set_pose(0, capture_pose(s))
    s.drag_pivot(lower.end_pivot_id, 30, -60)
    s.settle()
    anim.set_pose(4, capture_pose(s))

    motion = capture_motion(s, anim, limb, "Wave", 0, 4)
    assert motion.frame_count == 5
    assert limb.motions == [motion]

    written = insert_motion(s, anim, limb, motion, start_frame=0)
    for f in (0, 4):
        assert hypot(*[a - b for a, b in zip(written[f][lower.end_pivot_id], anim.get_pose(f)[lower.end_pivot_id])]) < 1e-6


def test_motion_reorients_onto_a_differently_facing_host():
    """The core guarantee: a Motion captured on one skeleton facing one way
    replays correctly on a *different* skeleton mounted facing a different
    way — the whole point of storing it in the mount's local frame rather
    than as absolute positions. A first implementation got this wrong by
    keying Motion.frames by literal pivot id, which only ever matched the
    exact skeleton it was captured from."""
    source, s_torso, s_upper, s_lower, source_limb = _arm(
        mount_xy=(0, 0), joint_xy=(0, -40), hand_xy=(0, -80),
    )
    anim = Animation(frame_count=10, fps=12.0)
    anim.rest_pose = capture_pose(source)
    anim.set_pose(0, capture_pose(source))
    source.drag_pivot(s_lower.end_pivot_id, 30, -60)
    source.settle()
    anim.set_pose(4, capture_pose(source))
    motion = capture_motion(source, anim, source_limb, "Wave", 0, 4)

    # A second, independent skeleton with the same limb shape, mounted
    # facing sideways (+x) instead of up (-y).
    host, h_torso, h_upper, h_lower, host_limb = _arm(
        mount_xy=(200, 200), joint_xy=(240, 200), hand_xy=(280, 200),
    )
    h_anim = Animation(frame_count=10, fps=12.0)
    h_anim.rest_pose = capture_pose(host)

    written = insert_motion(host, h_anim, host_limb, motion, start_frame=0)

    ref = mount_frame(host, host_limb.mount_pivot_id, host_limb.first_joint_pivot_id)
    recovered_local = world_to_local(*written[4][h_lower.end_pivot_id], ref)
    original_local = motion.frames[4][host_limb.pivot_ids.index(h_lower.end_pivot_id)]
    assert hypot(recovered_local[0] - original_local[0], recovered_local[1] - original_local[1]) < 0.5


def test_insert_motion_merges_without_touching_other_pivots():
    s, torso, upper, lower, limb = _arm()
    other = s.create_bone((50, 50), (90, 50))
    anim = Animation(frame_count=20, fps=12.0)
    anim.rest_pose = capture_pose(s)
    anim.set_pose(0, capture_pose(s))
    s.drag_pivot(lower.end_pivot_id, 30, -60)
    s.settle()
    anim.set_pose(4, capture_pose(s))
    motion = capture_motion(s, anim, limb, "Wave", 0, 4)

    for f in (10, 12, 14):
        s.drag_pivot(other.end_pivot_id, 90 + f, 50 + f)
        s.settle()
        anim.set_pose(f, capture_pose(s))
    other_before = {f: anim.get_pose(f)[other.end_pivot_id] for f in (10, 12, 14)}

    insert_motion(s, anim, limb, motion, start_frame=10)

    for f in (10, 12, 14):
        assert anim.get_pose(f)[other.end_pivot_id] == other_before[f]
    # The limb's own pivot did get new data somewhere in the inserted range.
    assert any(lower.end_pivot_id in (anim.get_pose(f) or {}) for f in range(10, 15))


def test_insert_motion_extends_frame_count_when_needed():
    s, torso, upper, lower, limb = _arm()
    anim = Animation(frame_count=5, fps=12.0)
    anim.rest_pose = capture_pose(s)
    anim.set_pose(0, capture_pose(s))
    s.drag_pivot(lower.end_pivot_id, 30, -60)
    s.settle()
    anim.set_pose(4, capture_pose(s))
    motion = capture_motion(s, anim, limb, "Wave", 0, 4)

    insert_motion(s, anim, limb, motion, start_frame=3)
    assert anim.frame_count >= 3 + motion.frame_count


def test_save_and_load_limb_file_roundtrip(tmp_path: Path):
    s, torso, upper, lower, limb = _arm()
    anim = Animation(frame_count=10, fps=12.0)
    anim.rest_pose = capture_pose(s)
    anim.set_pose(0, capture_pose(s))
    s.drag_pivot(lower.end_pivot_id, 30, -60)
    s.settle()
    anim.set_pose(4, capture_pose(s))
    capture_motion(s, anim, limb, "Wave", 0, 4)

    path = tmp_path / "arm.json"
    missing = save_limb(s, path, limb, include_images=False)
    assert missing == []

    name, mount_id, joint_id, pivots, bones, images, motions = load_limb(path)
    assert name == "Arm"
    assert mount_id == torso.id
    assert joint_id == upper.end_pivot_id
    assert {b.id for b in bones} == set(limb.bone_ids)
    assert len(motions) == 1
    assert motions[0].name == "Wave"
    assert motions[0].frames[4] == limb.motions[0].frames[4]


def test_graft_with_map_preserves_pivot_order_for_motion_positional_lookup():
    """The whole positional-Motion scheme depends on graft preserving list
    order end to end (see save_limb's docstring). Pin that down directly."""
    s, torso, upper, lower, limb = _arm()
    pivots, bones, images = s.extract(limb.bone_ids, pivot_ids=[limb.mount_pivot_id])
    host = Skeleton()
    new_bone_ids, pid_map, bid_map = host.graft_with_map(pivots, bones, images)
    expected_order = [pid_map[p.id] for p in pivots if p.id != limb.mount_pivot_id]
    assert expected_order == [pid_map[upper.end_pivot_id], pid_map[lower.end_pivot_id]]
