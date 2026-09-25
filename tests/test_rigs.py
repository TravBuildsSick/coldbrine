import json
from pathlib import Path

from bonerig.model import Animation, Attachment, Rig, Skeleton, capture_pose, resolve_frame
from bonerig.project.project import Project
from bonerig.project.serializer import load_project, save_project


def _arm(origin=(0.0, 0.0), name="Arm"):
    s = Skeleton(name=name)
    ox, oy = origin
    upper = s.create_bone((ox, oy), (ox + 100, oy))
    lower = s.spawn_child_bone(upper.end_pivot_id)
    return s, upper, lower


def test_v3_file_loads_as_one_rig_project(tmp_path: Path):
    s, upper, lower = _arm()
    v3 = {
        "version": 3,
        "skeleton": {
            "name": "Old",
            "pivots": [vars(p) for p in s.pivots.values()],
            "bones": [{k: v for k, v in vars(b).items()} for b in s.bones.values()],
            "images": [], "groups": [], "limbs": [],
        },
        "animation": {"frame_count": 10, "fps": 8.0, "rest_pose": {}, "poses": {"3": {upper.start_pivot_id: [1, 2]}}},
    }
    path = tmp_path / "old.json"
    path.write_text(json.dumps(v3), encoding="utf-8")

    project = load_project(path)
    assert len(project.rigs) == 1
    assert project.skeleton.name == "Old"
    assert set(project.skeleton.bones) == {upper.id, lower.id}
    assert project.animation.frame_count == 10
    assert project.animation.poses[3][upper.start_pivot_id] == (1.0, 2.0)
    assert project.active_rig.attached_to is None

    # ...and re-saving it upgrades to v4 without losing anything.
    save_project(project, path)
    again = load_project(path)
    assert json.loads(path.read_text())["version"] == 4
    assert set(again.skeleton.bones) == {upper.id, lower.id}
    assert again.animation.poses[3][upper.start_pivot_id] == (1.0, 2.0)


def test_v4_roundtrip_keeps_every_rig_active_id_and_attachment(tmp_path: Path):
    a, a_upper, _ = _arm(name="A")
    b, b_upper, _ = _arm((500, 0), name="B")
    rig_a = Rig(skeleton=a, animation=Animation(frame_count=12))
    rig_b = Rig(skeleton=b, animation=Animation(frame_count=30, fps=24.0))
    rig_b.attached_to = Attachment(rig_a.id, a_upper.end_pivot_id, b_upper.start_pivot_id, 4, 9)
    project = Project(rigs=[rig_a, rig_b], active_rig_id=rig_b.id)

    path = tmp_path / "multi.json"
    save_project(project, path)
    loaded = load_project(path)

    assert list(loaded.rigs) == [rig_a.id, rig_b.id]
    assert loaded.active_rig_id == rig_b.id
    assert loaded.skeleton.name == "B"
    assert loaded.animation.fps == 24.0
    # One shared timeline: the longest rig's length wins, for every rig.
    assert [r.animation.frame_count for r in loaded.rigs.values()] == [30, 30]
    att = loaded.rigs[rig_b.id].attached_to
    assert att == Attachment(rig_a.id, a_upper.end_pivot_id, b_upper.start_pivot_id, 4, 9)
    assert loaded.rigs[rig_a.id].attached_to is None


def test_project_keeps_one_timeline_across_rigs():
    a, _, _ = _arm(name="A")
    b, _, _ = _arm((500, 0), name="B")
    project = Project(rigs=[Rig(skeleton=a, animation=Animation(frame_count=12, fps=8.0))])
    added = project.add_rig(Rig(skeleton=b, animation=Animation(frame_count=40, fps=30.0)))
    anims = [r.animation for r in project.rigs.values()]
    assert [x.frame_count for x in anims] == [40, 40]
    assert [x.fps for x in anims] == [8.0, 8.0]  # the active rig's fps is the project's
    assert anims[0].easing is anims[1].easing

    added.animation.poses[35] = {}
    project.set_frame_count(20)
    assert [x.frame_count for x in anims] == [20, 20]
    assert 35 not in added.animation.poses


def test_single_rig_constructor_still_works():
    s, _, _ = _arm()
    anim = Animation(frame_count=5)
    project = Project(skeleton=s, animation=anim)
    assert project.skeleton is s and project.animation is anim
    assert len(project.rigs) == 1


def test_absorb_grafts_shifted_onto_host_pivot_without_stretching():
    a, a_upper, a_lower = _arm(name="A")
    b, b_upper, b_lower = _arm((400, 300), name="B")
    b.create_group("Grp", [b_upper.id])
    host_pivot = a_lower.end_pivot_id
    b_lengths = sorted(round(x.length, 6) for x in b.bones.values())

    pid_map = a.absorb(b, host_pivot, b_upper.start_pivot_id)

    assert pid_map is not None and pid_map[b_upper.start_pivot_id] == host_pivot
    assert len(a.bones) == 4
    fused = [x for x in a.bones.values() if x.id not in (a_upper.id, a_lower.id)]
    assert sorted(round(x.length, 6) for x in fused) == b_lengths
    assert any(x.start_pivot_id == host_pivot for x in fused)
    assert len(a.pivots) == 3 + 3 - 1  # one pair merged
    assert any(g.name == "Grp" and len(g.bone_ids) == 1 for g in a.groups.values())
    assert len(b.bones) == 2  # source rig left untouched


def test_project_fuse_removes_other_rig_drops_keys_and_retargets_attachments():
    a, _, a_lower = _arm(name="A")
    b, b_upper, b_lower = _arm((400, 300), name="B")
    c, c_upper, _ = _arm((900, 0), name="C")
    rig_a = Rig(skeleton=a)
    rig_a.animation.ensure_rest(a)
    rig_b = Rig(skeleton=b)
    rig_b.animation.set_pose(0, capture_pose(b))
    rig_c = Rig(skeleton=c)
    rig_c.attached_to = Attachment(rig_b.id, b_lower.end_pivot_id, c_upper.start_pivot_id, 0)
    project = Project(rigs=[rig_a, rig_b, rig_c], active_rig_id=rig_b.id)

    assert project.fuse(rig_a.id, a_lower.end_pivot_id, rig_b.id, b_upper.start_pivot_id)

    assert set(project.rigs) == {rig_a.id, rig_c.id}
    assert project.active_rig_id == rig_a.id
    assert not rig_a.animation.poses  # B's keyframes dropped, A had none
    assert len(rig_a.animation.rest_pose) == len(a.pivots)
    att = rig_c.attached_to
    assert att.target_rig_id == rig_a.id and att.target_pivot_id in a.pivots


def _two_rigs_attached():
    a, a_upper, _ = _arm(name="A")
    b, b_upper, _ = _arm((500, 500), name="B")
    rig_a, rig_b = Rig(skeleton=a), Rig(skeleton=b)
    target = a_upper.end_pivot_id
    own = b_upper.start_pivot_id
    rig_a.animation.set_pose(0, capture_pose(a))
    moved = capture_pose(a)
    moved[target] = (moved[target][0], moved[target][1] + 50)
    rig_a.animation.set_pose(5, moved)
    rig_b.animation.set_pose(0, capture_pose(b))
    rig_b.attached_to = Attachment(rig_a.id, target, own, start_frame=2, end_frame=8)
    return rig_a, rig_b, target, own


def test_resolve_frame_follows_target_only_inside_the_span():
    rig_a, rig_b, target, own = _two_rigs_attached()
    b_rest = dict(rig_b.animation.poses[0])

    resolve_frame([rig_b, rig_a], 1)  # before span: B at its own pose
    assert rig_b.skeleton.pivots[own].position == b_rest[own]

    resolve_frame([rig_b, rig_a], 6)  # inside span, target moved at frame 5
    t = rig_a.skeleton.pivots[target]
    assert rig_b.skeleton.pivots[own].position == (t.x, t.y)
    assert t.y == 50.0

    resolve_frame([rig_b, rig_a], 8)  # end is exclusive: released
    assert rig_b.skeleton.pivots[own].position == b_rest[own]
    assert rig_b.animation.poses[0] == b_rest  # never baked into B's own data


def test_capturing_resolved_pose_is_stable_under_reresolve():
    rig_a, rig_b, target, own = _two_rigs_attached()
    resolve_frame([rig_a, rig_b], 3)
    rig_b.animation.set_pose(3, capture_pose(rig_b.skeleton))
    snapshot = capture_pose(rig_b.skeleton)
    resolve_frame([rig_a, rig_b], 0)
    resolve_frame([rig_a, rig_b], 3)
    # Approximate: the target's in-between position (gap blending) isn't a
    # round number, so re-applying the offset can differ in the last bit.
    again = capture_pose(rig_b.skeleton)
    assert again.keys() == snapshot.keys()
    assert all(abs(again[k][0] - snapshot[k][0]) < 1e-9 and abs(again[k][1] - snapshot[k][1]) < 1e-9 for k in again)


def test_release_trims_or_clears_the_span():
    rig_a, rig_b, _, _ = _two_rigs_attached()
    rig_b.release(5)
    assert rig_b.attached_to.end_frame == 5
    rig_b.release(2)
    assert rig_b.attached_to is None


def test_hidden_rig_is_left_exactly_as_it_was():
    rig_a, rig_b, target, own = _two_rigs_attached()
    resolve_frame([rig_a, rig_b], 0)
    rig_a.active = False
    frozen = capture_pose(rig_a.skeleton)
    resolve_frame([rig_a, rig_b], 6)  # A moved at frame 5, but it's hidden
    assert capture_pose(rig_a.skeleton) == frozen


def test_follower_of_hidden_target_resolves_to_its_own_pose():
    rig_a, rig_b, target, own = _two_rigs_attached()
    rig_a.active = False
    resolve_frame([rig_a, rig_b], 6)
    assert rig_b.skeleton.pivots[own].position == rig_b.animation.poses[0][own]


def test_followers_of_ignores_hidden_followers():
    rig_a, rig_b, _, _ = _two_rigs_attached()
    project = Project(rigs=[rig_a, rig_b])
    assert project.followers_of(rig_a.id) == [rig_b]
    rig_b.active = False
    assert project.followers_of(rig_a.id) == []


def test_remove_rig_releases_followers_and_keeps_one_rig():
    rig_a, rig_b, _, _ = _two_rigs_attached()
    project = Project(rigs=[rig_a, rig_b], active_rig_id=rig_a.id)
    assert project.remove_rig(rig_a.id)
    assert list(project.rigs) == [rig_b.id]
    assert rig_b.attached_to is None
    assert project.active_rig_id == rig_b.id
    assert not project.remove_rig(rig_b.id)  # never the last one


def test_active_flag_and_frame_border_roundtrip(tmp_path: Path):
    from bonerig.project.project import FrameBorder
    rig_a, rig_b, _, _ = _two_rigs_attached()
    rig_b.active = False
    project = Project(rigs=[rig_a, rig_b], frame=FrameBorder(640, 360, -10, 20))
    path = tmp_path / "p.json"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded.rigs[rig_a.id].active and not loaded.rigs[rig_b.id].active
    assert loaded.frame == FrameBorder(640, 360, -10, 20)

    # v4 written before these keys existed still loads: all visible, no frame.
    data = json.loads(path.read_text())
    del data["frame"]
    for r in data["rigs"]:
        del r["active"]
    path.write_text(json.dumps(data))
    older = load_project(path)
    assert older.frame is None and all(r.active for r in older.rigs.values())
