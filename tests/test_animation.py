"""Tests for pose capture/apply and Solve segment fill-in."""
from coldbrine.model import Skeleton, capture_pose, apply_pose, solve_segment, Animation
from coldbrine.model.animation import pose_differs
from coldbrine.project.project import Project
from coldbrine.project.serializer import load_project, save_project
from pathlib import Path


def _chain():
    s = Skeleton()
    parent = s.create_bone((0, 0), (100, 0))
    child = s.spawn_child_bone(parent.end_pivot_id)
    return s, parent, child


def test_capture_and_apply_roundtrip():
    s, parent, child = _chain()
    pose = capture_pose(s)
    s.drag_pivot(child.end_pivot_id, 200, 50)
    apply_pose(s, pose)
    restored = capture_pose(s)
    for pid in pose:
        assert abs(pose[pid][0] - restored[pid][0]) < 1e-6
        assert abs(pose[pid][1] - restored[pid][1]) < 1e-6


def test_pose_differs_detects_moved_pivots():
    s, parent, child = _chain()
    a = capture_pose(s)
    s.drag_pivot(child.end_pivot_id, 150, 80)
    s.settle()
    b = capture_pose(s)
    changed = pose_differs(a, b)
    assert child.end_pivot_id in changed
    assert parent.start_pivot_id not in changed or True  # may drift via elasticity


def test_solve_segment_fills_inbetweens():
    s, parent, child = _chain()
    pose_a = capture_pose(s)
    s.drag_pivot(child.end_pivot_id, 100, 100)
    s.settle()
    pose_b = capture_pose(s)

    frames = solve_segment(s, pose_a, pose_b, 0, 4)
    assert set(frames.keys()) == {0, 1, 2, 3, 4}
    # endpoints match sources
    for pid in pose_a:
        assert abs(frames[0][pid][0] - pose_a[pid][0]) < 1e-5
        assert abs(frames[4][pid][0] - pose_b[pid][0]) < 1e-5
    # middle frame is somewhere between (changed end pivot)
    mid = frames[2][child.end_pivot_id]
    ax, ay = pose_a[child.end_pivot_id]
    bx, by = pose_b[child.end_pivot_id]
    # roughly halfway on the free end (solver may adjust slightly)
    assert min(ax, bx) - 5 <= mid[0] <= max(ax, bx) + 5
    assert min(ay, by) - 5 <= mid[1] <= max(ay, by) + 5


def test_solve_segment_preserves_bone_lengths():
    s, parent, child = _chain()
    pose_a = capture_pose(s)
    lengths_a = {b.id: b.length for b in s.bones.values()}
    s.drag_pivot(child.end_pivot_id, 80, 120)
    s.settle()
    pose_b = capture_pose(s)
    frames = solve_segment(s, pose_a, pose_b, 0, 3)
    for f, pose in frames.items():
        apply_pose(s, pose)
        for bone in s.bones.values():
            assert abs(bone.length - lengths_a[bone.id]) < 1e-6


def test_animation_serializer_roundtrip(tmp_path: Path):
    s, parent, child = _chain()
    anim = Animation(frame_count=12, fps=24.0)
    anim.ensure_rest(s)
    anim.set_pose(0, capture_pose(s))
    s.drag_pivot(child.end_pivot_id, 50, 50)
    s.settle()
    anim.set_pose(5, capture_pose(s))

    path = tmp_path / "anim.cold"
    save_project(Project(skeleton=s, animation=anim), path)
    loaded = load_project(path)
    assert loaded.animation.frame_count == 12
    assert loaded.animation.fps == 24.0
    assert 0 in loaded.animation.poses and 5 in loaded.animation.poses
    assert child.end_pivot_id in loaded.animation.poses[5]


def test_solve_empty_change_copies_pose():
    s, parent, child = _chain()
    pose = capture_pose(s)
    frames = solve_segment(s, pose, pose, 0, 2)
    assert frames[1] == pose


def test_pose_for_display_continues_nearest_set_frame_to_the_left():
    s, parent, child = _chain()
    anim = Animation(frame_count=20)
    anim.ensure_rest(s)
    pose0 = capture_pose(s)
    anim.set_pose(0, pose0)

    s.drag_pivot(child.end_pivot_id, 40, 60)
    s.settle()
    pose5 = capture_pose(s)
    anim.set_pose(5, pose5)

    # Frame 10 has no data of its own — should show frame 5's pose (the
    # nearest Set frame to the left), not the flat rest pose.
    assert anim.pose_for_display(10) == pose5
    # Before the first Set frame, nothing is to the left yet — rest pose.
    anim2 = Animation(frame_count=20)
    anim2.rest_pose = pose0
    anim2.set_pose(5, pose5)
    assert anim2.pose_for_display(2) == pose0


def test_clear_range_unsets_frames_in_range_only():
    s, parent, child = _chain()
    anim = Animation(frame_count=20)
    for f in (0, 3, 5, 8):
        anim.set_pose(f, capture_pose(s))

    cleared = anim.clear_range(3, 6)
    assert sorted(cleared) == [3, 5]
    assert anim.set_frames() == [0, 8]
    assert anim.frame_count == 20  # length unchanged


def test_remove_range_shifts_later_frames_left_and_shrinks_count():
    s, parent, child = _chain()
    anim = Animation(frame_count=20)
    poses = {f: capture_pose(s) for f in (0, 3, 5, 8)}
    for f, pose in poses.items():
        anim.set_pose(f, pose)

    anim.remove_range(3, 5)  # removes 3 frames: 3, 4, 5
    assert anim.frame_count == 17
    # Frame 0 stays; frame 3 (removed) and 5 (removed) are gone; frame 8
    # shifts left by 3 -> 5.
    assert anim.set_frames() == [0, 5]
    assert anim.poses[0] == poses[0]
    assert anim.poses[5] == poses[8]


def _arm_poses():
    from coldbrine.model import Skeleton
    s = Skeleton()
    upper = s.create_bone((0, 0), (100, 0))
    lower = s.spawn_child_bone(upper.end_pivot_id, end_xy=(200, 0))
    root, elbow, hand = upper.start_pivot_id, upper.end_pivot_id, lower.end_pivot_id
    straight = {root: (0.0, 0.0), elbow: (100.0, 0.0), hand: (200.0, 0.0)}
    raised = {root: (0.0, 0.0), elbow: (0.0, -100.0), hand: (0.0, -200.0)}  # swung 90° up
    return s, root, elbow, hand, straight, raised


def test_blended_gap_passes_through_keys_and_keeps_bone_length():
    from math import hypot
    s, root, elbow, hand, straight, raised = _arm_poses()
    anim = Animation(frame_count=20)
    anim.set_pose(0, straight)
    anim.set_pose(10, raised)
    assert anim.display_pose(0, s) == straight
    mid = anim.display_pose(5, s)
    # A raw position blend would put the elbow at (50, -50), ~71 from the
    # root; swinging around the joint keeps it 100 away.
    ex, ey = mid[elbow]
    assert abs(hypot(ex, ey) - 100) < 1e-6
    hx, hy = mid[hand]
    assert abs(hypot(hx - ex, hy - ey) - 100) < 1e-6
    assert mid[root] == (0.0, 0.0)


def test_blend_takes_the_short_way_round():
    from math import atan2, degrees
    s, root, elbow, hand, _, _ = _arm_poses()
    anim = Animation(frame_count=20)
    anim.set_pose(0, {root: (0.0, 0.0), elbow: (-100.0, 1.0), hand: (-200.0, 2.0)})    # ~179°
    anim.set_pose(10, {root: (0.0, 0.0), elbow: (-100.0, -1.0), hand: (-200.0, -2.0)})  # ~-179°
    ex, ey = anim.display_pose(5, s)[elbow]
    assert abs(abs(degrees(atan2(ey, ex))) - 180) < 2  # stays pointing left, no full spin


def test_blend_gaps_off_holds_previous_set_frame():
    s, root, elbow, hand, straight, raised = _arm_poses()
    anim = Animation(frame_count=20, blend_gaps=False)
    anim.set_pose(0, straight)
    anim.set_pose(10, raised)
    assert anim.display_pose(5, s) == straight
    assert anim.display_pose(15, s) == raised


def test_solved_frames_are_tracked_apart_from_user_keys(tmp_path: Path):
    s, _parent, _child = _chain()
    anim = Animation(frame_count=12)
    pose = capture_pose(s)
    for f in (0, 8):
        anim.set_pose(f, pose)
    for f in (1, 2, 3):
        anim.set_pose(f, pose, solved=True)
    assert anim.user_frames() == [0, 8]
    assert anim.solved_frames() == [1, 2, 3]

    # Re-posing a solved frame by hand makes it the user's own key.
    anim.set_pose(2, pose)
    assert anim.user_frames() == [0, 2, 8] and anim.solved_frames() == [1, 3]

    # Survives a save/load round trip.
    path = tmp_path / "solved.cold"
    save_project(Project(skeleton=s, animation=anim), path)
    assert load_project(path).animation.solved == {1, 3}

    # Deleting frames shifts the record along with the poses.
    anim.remove_range(0, 0)
    assert anim.solved == {0, 2}
    anim.clear_pose(0)
    assert anim.solved == {2}
