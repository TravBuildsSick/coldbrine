from pathlib import Path

from coldbrine.model import Collider, Rig, Skeleton
from coldbrine.project.project import Backdrop, Project
from coldbrine.project.serializer import load_project, save_project


def _leg():
    s = Skeleton()
    thigh = s.create_bone((0, 0), (0, 100))
    shin = s.spawn_child_bone(thigh.end_pivot_id, end_xy=(0, 200))
    return s, thigh, shin


def test_push_out_uses_nearest_side():
    floor = Collider(0, 100, 500, 50)
    assert floor.push_out(10, 105) == (10, 100)   # just under the top → pushed up onto it
    assert floor.push_out(10, 90) == (10, 90)     # outside → untouched


def test_dragged_foot_cannot_go_through_the_floor():
    s, thigh, shin = _leg()
    project = Project(rigs=[Rig(skeleton=s)], colliders=[Collider(-500, 210, 1000, 100)])
    assert s.obstacles is project.colliders
    foot = shin.end_pivot_id
    s.drag_pivot(foot, 0, 260)   # try to push the foot into the floor
    s.settle()
    assert s.pivots[foot].y <= 210 + 1e-6


def test_magnetic_floor_grounds_a_released_foot_but_not_a_held_one():
    s, thigh, shin = _leg()
    floor = Collider(-500, 230, 1000, 100, magnet=1.0)
    Project(rigs=[Rig(skeleton=s)], colliders=[floor])
    foot = shin.end_pivot_id
    s.drag_pivot(foot, 20, 195)            # held: the magnet leaves it where the user put it
    assert abs(s.pivots[foot].y - 195) < 1e-6
    s.settle()                              # let go: pulled down onto the floor
    assert abs(s.pivots[foot].y - 230) < 1.0

    s2, _, shin2 = _leg()
    Project(rigs=[Rig(skeleton=s2)], colliders=[Collider(-500, 230, 1000, 100, magnet=0.0)])
    s2.drag_pivot(shin2.end_pivot_id, 20, 195)
    s2.settle()
    assert s2.pivots[shin2.end_pivot_id].y < 210  # no magnet: stays off the floor


def test_colliders_and_backdrop_roundtrip(tmp_path: Path):
    s, _, _ = _leg()
    art = tmp_path / "bg.png"
    art.write_bytes(b"not really a png")
    project = Project(rigs=[Rig(skeleton=s)], colliders=[Collider(1, 2, 3, 4, magnet=0.5)],
                      backdrop=Backdrop(str(art), x=5, y=6, scale=2.0, export=False))
    path = tmp_path / "scene.cold"
    save_project(project, path)
    loaded = load_project(path)
    c = loaded.colliders[0]
    assert (c.x, c.y, c.width, c.height, c.magnet) == (1, 2, 3, 4, 0.5)
    assert loaded.skeleton.obstacles is loaded.colliders
    b = loaded.backdrop
    assert (b.x, b.y, b.scale, b.export) == (5, 6, 2.0, False)
    assert Path(b.path).read_bytes() == b"not really a png"


def _two_image_project():
    a, b = Skeleton(name="A"), Skeleton(name="B")
    p = Project(rigs=[Rig(skeleton=a), Rig(skeleton=b)])
    imgs = [a.add_image("a1.png"), a.add_image("a2.png"), b.add_image("b1.png")]
    return p, imgs


def test_image_stack_is_one_order_across_rigs_and_ties_are_stable():
    p, (a1, a2, b1) = _two_image_project()
    b1.z_index = a1.z_index  # a tie between rigs
    assert [i.name for _r, i in p.image_stack()] == ["a1.png", "b1.png", "a2.png"]


def test_restack_images_renumbers_uniquely_and_keeps_hidden_rig_slots():
    p, (a1, a2, b1) = _two_image_project()
    hidden = list(p.rigs.values())[1]
    hidden.active = False
    p.restack_images([a1.id, a2.id])            # front first: a1 now in front of a2
    assert [i.name for _r, i in p.image_stack()].index("a1.png") > [i.name for _r, i in p.image_stack()].index("a2.png")
    assert b1.z_index == [i for _r, i in p.image_stack()].index(b1)  # hidden image kept its slot
    assert sorted(i.z_index for _r, i in p.image_stack()) == [0, 1, 2]
    assert len({i.z_index for _r, i in p.image_stack()}) == 3


def test_move_image_steps_toward_and_away_from_viewer():
    p, (a1, a2, b1) = _two_image_project()
    b1.z_index = 3                              # back→front: a1, a2, b1
    assert p.move_image(a1.id, 1)               # forward past a2
    assert [i.name for _r, i in p.image_stack()] == ["a2.png", "a1.png", "b1.png"]
    assert p.move_image(a1.id, 1)               # forward past b1 (other rig)
    assert [i.name for _r, i in p.image_stack()] == ["a2.png", "b1.png", "a1.png"]
    assert not p.move_image(a1.id, 1)           # already frontmost
    assert not p.move_image(a2.id, -1)          # already backmost
