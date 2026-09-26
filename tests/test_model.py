import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from coldbrine.model import Skeleton
from coldbrine.project.project import Project
from coldbrine.project.serializer import load_project, load_rig, save_project, save_rig


def _write_png(path: Path) -> None:
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b"\x00\xff\x00\x00"  # one opaque red pixel
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw))
           + chunk(b"IEND", b""))
    path.write_bytes(png)


def _chain():
    s = Skeleton()
    parent = s.create_bone((0, 0), (100, 0))
    child = s.spawn_child_bone(parent.end_pivot_id)
    return s, parent, child


def _lengths(s):
    return {b.id: round(b.length, 6) for b in s.bones.values()}


def test_spawn_child_shares_pivot():
    s, parent, child = _chain()
    assert child.start_pivot_id == parent.end_pivot_id
    assert child.parent_id == parent.id
    assert child.id in parent.children


def test_solve_never_changes_bone_length():
    s, parent, child = _chain()
    before = _lengths(s)
    # drag the child's free end far past any reachable position
    s.drag_pivot(child.end_pivot_id, 5000, 5000)
    assert _lengths(s) == before


def test_locked_bone_stays_rigid_when_neighbour_dragged():
    s, parent, child = _chain()
    child.locked = True
    before = round(child.length, 6)
    s.drag_pivot(parent.start_pivot_id, -300, -300)
    assert round(child.length, 6) == before


def test_over_constrained_bone_keeps_length():
    # both ends effectively anchored at a distance != rest length
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    rest = bone.length
    s.pivots[bone.end_pivot_id].pinned_to = bone.start_pivot_id  # pull end onto start
    s.solve(set())
    assert round(bone.length, 6) == round(rest, 6)


def _dist(s, bone):
    a, b = s.pivots[bone.start_pivot_id], s.pivots[bone.end_pivot_id]
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5


def test_joint_give_allows_bounded_drift():
    s, parent, child = _chain()
    rigid = _dist(s, parent)
    s.pivots[child.start_pivot_id].elasticity = 0.5
    s.drag_pivot(child.end_pivot_id, 5000, 0)
    stretched = _dist(s, parent)
    # the joint drifts (parent's ends separate past rest) but never beyond give*length
    assert stretched > rigid
    assert stretched <= parent.length * 1.5 + 1e-6


def test_zero_give_joint_is_rigid():
    s, parent, child = _chain()
    for p in s.pivots.values():
        p.elasticity = 0.0
    s.drag_pivot(child.end_pivot_id, 5000, 0)
    assert abs(_dist(s, parent) - parent.length) < 0.05


def test_move_bones_rigid_group_keeps_all_lengths():
    s, parent, child = _chain()
    before = _lengths(s)
    s.move_bones_rigid([parent.id, child.id], 25, -40)
    assert _lengths(s) == before


def test_merge_pivots_repoints_bones():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    b = s.create_bone((100, 10), (200, 10))
    assert s.merge_pivots(b.start_pivot_id, a.end_pivot_id)
    assert b.start_pivot_id == a.end_pivot_id
    assert len(s.bones_for_pivot(a.end_pivot_id)) == 2


def test_merge_pivots_rejects_bone_collapse():
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    assert not s.merge_pivots(bone.start_pivot_id, bone.end_pivot_id)


def test_resize_bone_changes_length_and_angle():
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    s.resize_bone(bone.id, 0, 200)
    assert abs(bone.length - 200) < 1e-6
    assert abs(bone.rotation - 90) < 1e-6


def test_resize_bone_ignores_locked():
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    bone.locked = True
    s.resize_bone(bone.id, 0, 500)
    assert bone.length == 100


def test_pin_to_bone_slides_along_host():
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    arm = s.create_bone((100, 100), (100, 200))
    assert s.pin_to_bone(arm.start_pivot_id, host.id, 0.5)
    # arm's start now sits at the midpoint of the host rod
    s.sync_pins()
    p = s.pivots[arm.start_pivot_id]
    assert abs(p.x - 100) < 1e-6 and abs(p.y - 0) < 1e-6
    # rotate the host: the pin point follows
    s.set_bone_rotation(host.id, 90)
    s.sync_pins()
    p = s.pivots[arm.start_pivot_id]
    assert abs(p.x - 0) < 1e-6 and abs(p.y - 100) < 1e-6


def test_pin_to_bone_rejects_self():
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    assert not s.pin_to_bone(bone.end_pivot_id, bone.id, 0.5)


def test_image_binds_to_two_pivots_and_scales():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    img = s.add_image("x.png", 0, 0)
    assert s.attach_image_layer(img.id, [a.start_pivot_id, a.end_pivot_id])
    t0 = s.image_transform(img)
    base_scale = t0.scale
    # lengthen the bone -> pivots spread -> image scales up
    s.resize_bone(a.id, 300, 0)
    t1 = s.image_transform(img)
    assert t1.scale > base_scale * 1.5


def test_image_attach_needs_two_pivots():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    img = s.add_image("x.png")
    assert not s.attach_image_layer(img.id, [a.start_pivot_id])


def test_remove_child_keeps_shared_pivot():
    s, parent, child = _chain()
    shared = parent.end_pivot_id
    s.remove_bone(child.id)
    assert shared in s.pivots
    assert child.id not in parent.children


def test_serializer_roundtrip_preserves_sharing_and_elasticity(tmp_path: Path):
    s, parent, child = _chain()
    s.pivots[child.start_pivot_id].elasticity = 0.3
    child.locked = True
    path = tmp_path / "rig.cold"
    save_project(Project(skeleton=s), path)
    loaded = load_project(path).skeleton

    assert len(loaded.bones) == 2
    assert loaded.bones[child.id].start_pivot_id == loaded.bones[parent.id].end_pivot_id
    assert loaded.bones[child.id].locked
    assert loaded.pivots[child.start_pivot_id].elasticity == 0.3


def test_roundtrip_images_and_bone_pins(tmp_path: Path):
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    arm = s.create_bone((100, 100), (100, 200))
    s.pin_to_bone(arm.start_pivot_id, host.id, 0.4)
    img = s.add_image("hero.png", 10, 20)
    s.attach_image_layer(img.id, [host.start_pivot_id, host.end_pivot_id])

    path = tmp_path / "rig.cold"
    save_project(Project(skeleton=s), path)
    loaded = load_project(path).skeleton

    assert any(p.on_bone == host.id for p in loaded.pivots.values())
    limg = next(iter(loaded.images.values()))
    assert limg.bound and limg.path == "hero.png"
    loaded.sync_pins()  # on-bone helper resolves without error


def test_anchor_bone_ignores_pull_from_elsewhere():
    s, parent, child = _chain()
    parent.anchor = True
    before = {pid: (round(p.x, 6), round(p.y, 6)) for pid, p in s.pivots.items()
              if pid in (parent.start_pivot_id, parent.end_pivot_id)}
    lengths = _lengths(s)
    s.drag_pivot(child.end_pivot_id, 400, 400)
    s.settle()
    after = {pid: (round(p.x, 6), round(p.y, 6)) for pid, p in s.pivots.items()
             if pid in (parent.start_pivot_id, parent.end_pivot_id)}
    assert after == before
    assert _lengths(s) == lengths


def test_without_anchor_the_joint_does_drift():
    s, parent, child = _chain()
    s.pivots[parent.end_pivot_id].elasticity = 0.5
    before = (s.pivots[parent.end_pivot_id].x, s.pivots[parent.end_pivot_id].y)
    s.drag_pivot(child.end_pivot_id, 400, 400)
    assert (s.pivots[parent.end_pivot_id].x, s.pivots[parent.end_pivot_id].y) != before


def test_duplicate_makes_a_detached_copy():
    s, parent, child = _chain()
    orig_pivots = set(s.pivots)
    orig_bones = set(s.bones)
    new_ids = s.duplicate([parent.id, child.id])

    assert len(new_ids) == 2
    assert not set(new_ids) & orig_bones
    assert len(s.bones) == 4 and len(s.pivots) == 6
    new_pivots = set(s.pivots) - orig_pivots
    assert len(new_pivots) == 3
    # relationship + lengths preserved
    np, nc = (s.bones[new_ids[0]], s.bones[new_ids[1]])
    if np.parent_id is not None:
        np, nc = nc, np
    assert nc.parent_id == np.id and nc.id in np.children
    assert round(np.length, 6) == round(parent.length, 6)
    # duplicates get fresh sequential names, not the originals'
    assert {np.name, nc.name} == {"Bone 3", "Bone 4"}
    assert parent.name == "Bone 1" and child.name == "Bone 2"
    # originals untouched, copy offset
    assert s.pivots[parent.start_pivot_id].position == (0, 0)
    dup_start = s.pivots[np.start_pivot_id]
    assert (dup_start.x, dup_start.y) == (24, 24)


def test_duplicate_remaps_internal_pin():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    b = s.create_bone((0, 50), (100, 50))
    s.pin_pivot(b.start_pivot_id, a.start_pivot_id)
    new_ids = s.duplicate([a.id, b.id])
    nb = s.bones[new_ids[1]]
    na = s.bones[new_ids[0]]
    pinned = s.pivots[nb.start_pivot_id].pinned_to
    assert pinned == na.start_pivot_id
    assert pinned not in (a.start_pivot_id,)


def test_flip_horizontal_mirrors_x_about_bbox_center():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    b = s.create_bone((100, 50), (200, 50))
    assert s.flip([a.id, b.id], axis="h")
    # combined bbox x range 0..200 -> center 100
    assert s.pivots[a.start_pivot_id].x == 200 and s.pivots[a.start_pivot_id].y == 0
    assert s.pivots[a.end_pivot_id].x == 100
    assert s.pivots[b.start_pivot_id].x == 100
    assert s.pivots[b.end_pivot_id].x == 0
    assert round(a.length, 6) == 100.0 and round(b.length, 6) == 100.0


def test_flip_vertical_mirrors_y_and_leaves_x():
    s = Skeleton()
    a = s.create_bone((0, 0), (0, 100))
    assert s.flip([a.id], axis="v")
    assert s.pivots[a.start_pivot_id].y == 100 and s.pivots[a.end_pivot_id].y == 0
    assert s.pivots[a.start_pivot_id].x == 0


def test_group_lock_fuses_bones_so_dragging_one_moves_the_other():
    s = Skeleton()
    root = s.create_bone((0, 0), (100, 0))
    child = s.spawn_child_bone(root.end_pivot_id)
    group = s.create_group("Arm", [root.id, child.id])
    s.set_group_locked(group.id, True)
    assert s.is_effectively_locked(root.id) and s.is_effectively_locked(child.id)

    root_start_before = (s.pivots[root.start_pivot_id].x, s.pivots[root.start_pivot_id].y)
    root_len_before, child_len_before = root.length, child.length
    # drag just the child's own pivots rigidly (mirrors canvas's move_bone_rigid path
    # taken when a bone is effectively locked) and let the rest of the group follow
    s.move_bone_rigid(child.id, 50, 30)
    s.settle()
    # the root bone's far end followed rigidly instead of stretching/drifting
    assert s.pivots[root.start_pivot_id].x != root_start_before[0] or s.pivots[root.start_pivot_id].y != root_start_before[1]
    assert round(root.length, 6) == round(root_len_before, 6)
    assert round(child.length, 6) == round(child_len_before, 6)


def test_group_unlock_restores_independent_movement():
    s = Skeleton()
    root = s.create_bone((0, 0), (100, 0))
    child = s.spawn_child_bone(root.end_pivot_id)
    group = s.create_group("Arm", [root.id, child.id])
    s.set_group_locked(group.id, False)
    assert not s.is_effectively_locked(root.id)


def test_remove_bone_drops_it_from_its_group():
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    b = s.create_bone((100, 0), (100, 100))
    group = s.create_group("G", [a.id, b.id])
    s.remove_bone(a.id)
    assert a.id not in group.bone_ids and b.id in group.bone_ids


def test_set_pin_slide_moves_along_host():
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    arm = s.create_bone((50, 0), (50, 100))
    assert s.pin_to_bone(arm.start_pivot_id, host.id, 0.25)
    assert s.set_pin_slide(arm.start_pivot_id, 0.75)
    p = s.pivots[arm.start_pivot_id]
    assert abs(p.x - 150) < 1e-6 and abs(p.y - 0) < 1e-6
    # bone length preserved after the slide's settle
    assert round(arm.length, 6) == 100.0


def test_set_pin_slide_clamps_and_rejects_unpinned():
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    arm = s.create_bone((50, 0), (50, 100))
    s.pin_to_bone(arm.start_pivot_id, host.id, 0.5)
    assert s.set_pin_slide(arm.start_pivot_id, 5.0)
    helper_id = s.pivots[arm.start_pivot_id].pinned_to
    assert s.pivots[helper_id].on_bone_t == 1.0
    assert not s.set_pin_slide(host.start_pivot_id, 0.5)  # not pinned to anything


def test_image_scale_xy_survives_roundtrip_and_attach(tmp_path: Path):
    s = Skeleton()
    a = s.create_bone((0, 0), (100, 0))
    img = s.add_image("x.png", 0, 0)
    img.scale_x, img.scale_y = 2.0, 0.5
    assert s.attach_image_layer(img.id, [a.start_pivot_id, a.end_pivot_id])
    # binding derives the placement transform (uniform); content pre-stretch is untouched
    assert img.scale_x == 2.0 and img.scale_y == 0.5

    path = tmp_path / "rig.cold"
    save_project(Project(skeleton=s), path)
    loaded = load_project(path).skeleton
    limg = next(iter(loaded.images.values()))
    assert (limg.scale_x, limg.scale_y) == (2.0, 0.5)


def test_duplicate_images_get_unique_names():
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    img = s.add_image("hero.png", 0, 0)
    s.attach_image_layer(img.id, [host.start_pivot_id, host.end_pivot_id])
    new_ids = s.duplicate([host.id])
    dup_img = next(i for i in s.images.values() if i.id != img.id)
    assert dup_img.name == "hero.png (1)"


def test_add_image_dedupes_names():
    s = Skeleton()
    a = s.add_image("x.png")
    b = s.add_image("x.png")
    c = s.add_image("x.png")
    assert {a.name, b.name, c.name} == {"x.png", "x.png (1)", "x.png (2)"}


def test_save_rig_lone_roundtrip(tmp_path: Path):
    s, parent, child = _chain()
    child.anchor = True
    path = tmp_path / "r.cold"
    assert save_rig(s, path, [parent.id, child.id]) == []
    pivots, bones, images = load_rig(path)
    assert len(bones) == 2 and len(pivots) == 3 and images == []
    assert any(b.anchor for b in bones)


def test_save_rig_embeds_images(tmp_path: Path):
    src = tmp_path / "hero.png"
    _write_png(src)
    s = Skeleton()
    host = s.create_bone((0, 0), (200, 0))
    img = s.add_image(str(src), 0, 0)
    s.attach_image_layer(img.id, [host.start_pivot_id, host.end_pivot_id])

    path = tmp_path / "out" / "rig.cold"
    missing = save_rig(s, path, [host.id])
    assert missing == []
    assert list(path.parent.iterdir()) == [path]  # no sibling image folder
    art = src.read_bytes()
    src.unlink()  # the rig file alone must be enough

    pivots, bones, images = load_rig(path)
    assert len(images) == 1
    assert Path(images[0].path).read_bytes() == art


def test_project_file_carries_its_images(tmp_path: Path):
    a, b = tmp_path / "a" / "hero.png", tmp_path / "b" / "hero.png"
    for f, colour in ((a, 1), (b, 2)):
        f.parent.mkdir()
        _write_png(f)
        f.write_bytes(f.read_bytes() + bytes([colour]))  # same name, different art
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    for f in (a, b, a):  # a is used twice: stored once
        img = s.add_image(str(f), 0, 0)
        s.attach_image_layer(img.id, [bone.start_pivot_id, bone.end_pivot_id])
    path = tmp_path / "out" / "hero.cold"
    assert save_project(Project(skeleton=s), path) == []

    with zipfile.ZipFile(path) as zf:
        assert sorted(zf.namelist()) == ["data.json", "images/hero-2.png", "images/hero.png", "manifest.json"]
    art = {f: f.read_bytes() for f in (a, b)}
    a.unlink()
    b.unlink()

    loaded = load_project(path).skeleton
    got = [Path(i.path).read_bytes() for i in loaded.images.values()]
    assert got == [art[a], art[b], art[a]]


def test_missing_image_is_reported_and_keeps_its_path(tmp_path: Path):
    s = Skeleton()
    bone = s.create_bone((0, 0), (100, 0))
    img = s.add_image(str(tmp_path / "gone.png"), 0, 0)
    s.attach_image_layer(img.id, [bone.start_pivot_id, bone.end_pivot_id])
    path = tmp_path / "p.cold"
    assert save_project(Project(skeleton=s), path) == ["gone.png"]
    assert next(iter(load_project(path).skeleton.images.values())).path == str(tmp_path / "gone.png")


@pytest.mark.parametrize("content", [b'{"version": 4, "rigs": []}', b"garbage"])
def test_non_cold_files_are_rejected(tmp_path: Path, content: bytes):
    path = tmp_path / "x.cold"
    path.write_bytes(content)
    with pytest.raises(ValueError, match="isn't a Coldbrine file"):
        load_project(path)
