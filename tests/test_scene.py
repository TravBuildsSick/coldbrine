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
