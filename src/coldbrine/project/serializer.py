from __future__ import annotations
import atexit
import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Callable
from ..model import (Animation, Attachment, Bone, BoneGroup, Collider, EaseCurve, ImageLayer, Limb, Motion, Pivot,
    Rig, Skeleton)
from ..model.pivot import new_id
from .project import Backdrop, FrameBorder, Project

_PIVOT_FIELDS = {"x", "y", "id", "pinned_to", "elasticity", "on_bone", "on_bone_t"}
_BONE_FIELDS = {"id", "name", "start_pivot_id", "end_pivot_id", "length", "rotation",
                "parent_id", "children", "locked"}
_IMAGE_FIELDS = {"path", "id", "name", "x", "y", "rotation", "scale", "scale_x", "scale_y",
                  "z_index", "pivot_ids", "anchors"}
_GROUP_FIELDS = {"id", "name", "bone_ids", "locked"}
_LIMB_FIELDS = {"id", "name", "mount_pivot_id", "first_joint_pivot_id", "bone_ids", "pivot_ids", "mounted"}
_ATTACHMENT_FIELDS = {"target_rig_id", "target_pivot_id", "own_pivot_id", "start_frame", "end_frame"}
_FRAME_FIELDS = {"width", "height", "x", "y"}


def _load_image(fields: dict) -> ImageLayer:
    image = ImageLayer(**{k: v for k, v in fields.items() if k in _IMAGE_FIELDS})
    if not image.name:
        image.name = Path(image.path).name if image.path else "image"
    return image


def _bone_dict(b: Bone) -> dict:
    return {
        "id": b.id, "name": b.name, "start_pivot_id": b.start_pivot_id, "end_pivot_id": b.end_pivot_id,
        "length": b.length, "rotation": b.rotation, "parent_id": b.parent_id,
        "children": b.children, "locked": b.locked,
    }


def _motion_dict(m: Motion) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "frame_count": m.frame_count,
        "frames": {
            str(offset): [list(xy) for xy in local_list]
            for offset, local_list in m.frames.items()
        },
    }


def _load_motion(raw: dict) -> Motion:
    frames: dict[int, list[tuple[float, float]]] = {}
    for key, local_list in (raw.get("frames") or {}).items():
        try:
            offset = int(key)
        except (TypeError, ValueError):
            continue
        frames[offset] = [(float(xy[0]), float(xy[1])) for xy in local_list]
    kwargs = {
        "name": raw.get("name", "Motion"),
        "frame_count": int(raw.get("frame_count", 0)),
        "frames": frames,
    }
    if raw.get("id"):
        kwargs["id"] = raw["id"]
    return Motion(**kwargs)


def _limb_dict(limb: Limb) -> dict:
    d = {k: v for k, v in vars(limb).items() if k in _LIMB_FIELDS}
    d["motions"] = [_motion_dict(m) for m in limb.motions]
    return d


def _load_limb(raw: dict) -> Limb:
    limb = Limb(**{k: v for k, v in raw.items() if k in _LIMB_FIELDS})
    limb.motions = [_load_motion(m) for m in raw.get("motions", [])]
    return limb


def _animation_dict(anim: Animation) -> dict:
    return {
        "frame_count": anim.frame_count,
        "fps": anim.fps,
        "rest_pose": {pid: list(xy) for pid, xy in anim.rest_pose.items()},
        "poses": {
            str(frame): {pid: list(xy) for pid, xy in pose.items()}
            for frame, pose in anim.poses.items()
        },
        "easing": anim.easing.to_dict(),
        "blend_gaps": anim.blend_gaps,
        "solved": sorted(f for f in anim.solved if f in anim.poses),
    }


def _load_animation(raw: dict | None) -> Animation:
    if not raw:
        return Animation()
    poses: dict[int, dict] = {}
    for key, pose in (raw.get("poses") or {}).items():
        try:
            frame = int(key)
        except (TypeError, ValueError):
            continue
        poses[frame] = {pid: (float(xy[0]), float(xy[1])) for pid, xy in pose.items()}
    rest = {
        pid: (float(xy[0]), float(xy[1]))
        for pid, xy in (raw.get("rest_pose") or {}).items()
    }
    return Animation(
        frame_count=int(raw.get("frame_count", 24)),
        fps=float(raw.get("fps", 12.0)),
        poses=poses,
        rest_pose=rest,
        easing=EaseCurve.from_dict(raw.get("easing")),
        blend_gaps=bool(raw.get("blend_gaps", True)),
        solved={int(f) for f in (raw.get("solved") or []) if int(f) in poses},
    )


# Maps an image's on-disk path to what gets stored in the file (see _Embedder).
Embed = Callable[[str], str]


def _image_dict(image: ImageLayer, embed: Embed | None) -> dict:
    d = dict(vars(image))
    if embed is not None and image.path:
        d["path"] = embed(image.path)
    return d


def _load_images(raws, extracted: dict[str, str]) -> list[ImageLayer]:
    images = []
    for raw in raws:
        image = _load_image(raw)
        image.path = extracted.get(image.path, image.path)
        images.append(image)
    return images


def _skeleton_dict(s: Skeleton, embed: Embed | None = None) -> dict:
    return {
        "name": s.name,
        "pivots": [vars(p) for p in s.pivots.values()],
        "bones": [_bone_dict(b) for b in s.bones.values()],
        "images": [_image_dict(i, embed) for i in s.images.values()],
        "groups": [vars(g) for g in s.groups.values()],
        "limbs": [_limb_dict(l) for l in s.limbs.values()],
    }


def _load_skeleton(raw: dict, extracted: dict[str, str]) -> Skeleton:
    skeleton = Skeleton(name=raw.get("name", "Character"))
    for p in raw.get("pivots", []):
        skeleton.add_pivot(Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}))
    for b in raw.get("bones", []):
        skeleton.add_bone(Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}))
    for image in _load_images(raw.get("images", []), extracted):
        skeleton.images[image.id] = image
    for g in raw.get("groups", []):
        group = BoneGroup(**{k: v for k, v in g.items() if k in _GROUP_FIELDS})
        skeleton.groups[group.id] = group
    for l in raw.get("limbs", []):
        limb = _load_limb(l)
        skeleton.limbs[limb.id] = limb
    return skeleton


def _load_attachment(raw: dict | None) -> Attachment | None:
    if not raw:
        return None
    try:
        return Attachment(**{k: v for k, v in raw.items() if k in _ATTACHMENT_FIELDS})
    except TypeError:
        return None  # missing a required field — drop it rather than fail the whole load


def _load_frame(raw: dict | None) -> FrameBorder | None:
    if not raw:
        return None
    try:
        frame = FrameBorder(**{k: float(v) for k, v in raw.items() if k in _FRAME_FIELDS})
    except (TypeError, ValueError):
        return None
    return frame if frame.width > 0 and frame.height > 0 else None


def _rig_dict(rig: Rig, embed: Embed | None = None) -> dict:
    return {
        "id": rig.id,
        "skeleton": _skeleton_dict(rig.skeleton, embed),
        "animation": _animation_dict(rig.animation),
        "attached_to": vars(rig.attached_to) if rig.attached_to else None,
        "active": rig.active,
    }


def _load_rig_entry(raw: dict, extracted: dict[str, str]) -> Rig:
    kwargs = {
        "skeleton": _load_skeleton(raw.get("skeleton") or {}, extracted),
        "animation": _load_animation(raw.get("animation")),
        "attached_to": _load_attachment(raw.get("attached_to")),
        "active": bool(raw.get("active", True)),
    }
    if raw.get("id"):
        kwargs["id"] = raw["id"]
    return Rig(**kwargs)


def _fresh_ids(data):
    """Deep copy of a serialized structure with every object id (any value
    stored under an "id" key) swapped for a new one, everywhere it appears —
    as a value or as a dict key (poses are keyed by pivot id). This is what
    lets the same rig file be loaded into one project any number of times:
    each copy gets its own ids, and every internal reference (bones →
    pivots, images → pivots, limbs, groups, attachments between rigs of the
    same file) still lines up."""
    ids: dict[str, str] = {}

    def collect(node) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("id"), str):
                ids.setdefault(node["id"], new_id())
            for v in node.values():
                collect(v)
        elif isinstance(node, list):
            for v in node:
                collect(v)

    def remap(node):
        if isinstance(node, dict):
            return {ids.get(k, k): remap(v) for k, v in node.items()}
        if isinstance(node, list):
            return [remap(v) for v in node]
        if isinstance(node, str):
            return ids.get(node, node)
        return node

    collect(data)
    return remap(data)


# -- the .cold container -------------------------------------------------------
# A .cold file is a zip: manifest.json (what kind of file it is), data.json
# (everything below, as JSON) and images/ holding a copy of every image the
# data refers to, so one file carries its own art.

_FORMAT_VERSION = 1
_MANIFEST = "manifest.json"
_DATA = "data.json"
_IMAGE_DIR = "images/"
_extract_dirs: list[str] = []


class _Embedder:
    """Collects the image files a save should carry. embed() returns the
    name to store in place of the on-disk path; a file that isn't there
    keeps its path and is reported in `missing`."""

    def __init__(self) -> None:
        self.files: dict[str, Path] = {}
        self.missing: list[str] = []
        self._names: dict[Path, str] = {}

    def embed(self, path: str) -> str:
        src = Path(path)
        if not src.is_file():
            self.missing.append(src.name)
            return path
        src = src.resolve()
        if src in self._names:
            return self._names[src]
        name, n = f"{_IMAGE_DIR}{src.name}", 2
        while name in self.files:
            name, n = f"{_IMAGE_DIR}{src.stem}-{n}{src.suffix}", n + 1
        self.files[name] = src
        self._names[src] = name
        return name


def _write_cold(path: Path, kind: str, payload: dict, embedder: _Embedder) -> list[str]:
    """Write via a temp file + rename, so a crash or full disk mid-save
    leaves the previous file intact instead of a truncated one. Returns
    image names that couldn't be embedded."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    manifest = {"format": "coldbrine", "version": _FORMAT_VERSION, "type": kind}
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_MANIFEST, json.dumps(manifest, indent=2))
            zf.writestr(_DATA, json.dumps(payload, indent=2))
            for name, src in embedder.files.items():
                zf.write(src, name, compress_type=zipfile.ZIP_STORED)  # PNGs are already compressed
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return embedder.missing


def _open_cold(path: Path) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(path)
    except OSError as exc:
        raise ValueError(f"Couldn't read {Path(path).name}: {exc}") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{Path(path).name} isn't a Coldbrine file") from exc
    try:
        manifest = json.loads(zf.read(_MANIFEST))
    except (KeyError, ValueError) as exc:
        zf.close()
        raise ValueError(f"{Path(path).name} isn't a Coldbrine file") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != "coldbrine":
        zf.close()
        raise ValueError(f"{Path(path).name} isn't a Coldbrine file")
    if manifest.get("version", 0) > _FORMAT_VERSION:
        zf.close()
        raise ValueError(f"{Path(path).name} was saved by a newer version of Coldbrine")
    return zf


def _read_data(zf: zipfile.ZipFile, path: Path) -> dict:
    try:
        data = json.loads(zf.read(_DATA))
    except KeyError as exc:
        raise ValueError(f"{Path(path).name} is damaged (no {_DATA})") from exc
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ValueError(f"{Path(path).name} is damaged ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{Path(path).name} isn't a Coldbrine file")
    return data


def read_data(path: Path) -> dict:
    """The file's data.json, without unpacking any images."""
    with _open_cold(path) as zf:
        return _read_data(zf, path)


def _cleanup_extracted() -> None:
    for d in _extract_dirs:
        shutil.rmtree(d, ignore_errors=True)


def _read_cold(path: Path) -> tuple[dict, dict[str, str]]:
    """(data, extracted): the file's data plus a map from each embedded
    image's stored name to a real file on disk the renderer can open.
    Images are unpacked into a temp folder that lives until the app exits,
    since the open project keeps pointing at them (and re-saving copies
    them back in)."""
    with _open_cold(path) as zf:
        data = _read_data(zf, path)
        extracted: dict[str, str] = {}
        members = [n for n in zf.namelist() if n.startswith(_IMAGE_DIR) and not n.endswith("/")]
        if members:
            if not _extract_dirs:
                atexit.register(_cleanup_extracted)
            out = Path(tempfile.mkdtemp(prefix="coldbrine_"))
            _extract_dirs.append(str(out))
            for n in members:
                # Flatten to the base name: a crafted "images/../../x" can't escape the folder.
                target = out / f"{len(extracted)}_{Path(n).name}"
                try:
                    target.write_bytes(zf.read(n))
                except (zipfile.BadZipFile, OSError) as exc:
                    raise ValueError(f"{Path(path).name} is damaged ({exc})") from exc
                extracted[n] = str(target)
    return data, extracted


def _dict(project: Project, embed: Embed | None = None) -> dict:
    # v4: every rig is written the same way — a one-rig project is just a
    # one-element list. "frame" and each rig's "active" are optional on load.
    return {
        "version": 4,
        "active_rig": project.active_rig_id,
        "frame": vars(project.frame) if project.frame else None,
        "rigs": [_rig_dict(rig, embed) for rig in project.rigs.values()],
        "colliders": [vars(c) for c in project.colliders],
        "backdrop": _backdrop_dict(project.backdrop, embed),
    }


def _backdrop_dict(backdrop: Backdrop | None, embed: Embed | None) -> dict | None:
    if backdrop is None:
        return None
    d = dict(vars(backdrop))
    if embed is not None:
        d["path"] = embed(backdrop.path)
    return d


def _load_backdrop(raw: dict | None, extracted: dict[str, str]) -> Backdrop | None:
    if not raw or not raw.get("path"):
        return None
    try:
        backdrop = Backdrop(**{k: v for k, v in raw.items() if k in {"path", "x", "y", "scale", "export"}})
    except TypeError:
        return None
    backdrop.path = extracted.get(backdrop.path, backdrop.path)
    return backdrop


def _load_colliders(raw) -> list[Collider]:
    out = []
    for c in raw or []:
        try:
            out.append(Collider(**{k: float(v) if k != "id" else v for k, v in c.items()
                                   if k in {"x", "y", "width", "height", "id", "magnet"}}))
        except (TypeError, ValueError):
            continue
    return out


def save_project(project: Project, path: Path) -> list[str]:
    """Write the project with every image embedded. Returns image names
    that couldn't be embedded (their files were missing)."""
    embedder = _Embedder()
    return _write_cold(path, "coldbrine-project", _dict(project, embedder.embed), embedder)


def project_snapshot(project: Project) -> str:
    """Everything save_project would write, as one string — compared
    against the last saved/loaded snapshot to tell whether there are
    unsaved changes."""
    return json.dumps(_dict(project), sort_keys=True)


def load_project(path: Path) -> Project:
    """Open a project file. A rig file opens too, as a new unsaved project
    holding that rig (with no path, so Save asks where to put the project
    rather than overwriting the rig file)."""
    path = Path(path)
    data, extracted = _read_cold(path)
    if data.get("type") == "coldbrine-rig":
        return Project(rigs=_rigs_from(data, extracted, path))
    if data.get("type") == "coldbrine-limb":
        raise ValueError(f"{path.name} is a limb file — use File ▸ Import Limb to add it to a rig")
    try:
        rigs = [_load_rig_entry(raw, extracted) for raw in data["rigs"]]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path.name} isn't a Coldbrine project, or is damaged ({exc!r})") from exc
    return Project(rigs=rigs, active_rig_id=data.get("active_rig"), path=path,
                   frame=_load_frame(data.get("frame")), colliders=_load_colliders(data.get("colliders")),
                   backdrop=_load_backdrop(data.get("backdrop"), extracted))


def load_rigs(path: Path) -> list[Rig]:
    """Every rig in a rig file (one) or a project file (all of them), each
    with brand-new ids — see _fresh_ids — ready to add to a project as
    many times as you like. Attachments between rigs of the same project
    file are kept."""
    path = Path(path)
    data, extracted = _read_cold(path)
    return _rigs_from(data, extracted, path)


def _rigs_from(data: dict, extracted: dict[str, str], path: Path) -> list[Rig]:
    kind = data.get("type")
    if kind == "coldbrine-limb":
        raise ValueError(f"{path.name} is a limb file — use File ▸ Import Limb instead")
    if kind == "coldbrine-rig" and "skeleton" in data:
        raws = [{"skeleton": data["skeleton"], "animation": data.get("animation")}]
    elif kind == "coldbrine-rig":
        # A selection rig file (save_rig): a bare slice of bones, no animation.
        raws = [{"skeleton": {"name": data.get("name", path.stem), "pivots": data.get("pivots", []),
                              "bones": data.get("bones", []), "images": data.get("images", [])}}]
    elif isinstance(data.get("rigs"), list):
        raws = data["rigs"]
    else:
        raise ValueError(f"{path.name} isn't a Coldbrine rig or project file")
    try:
        rigs = [_load_rig_entry(raw, extracted) for raw in _fresh_ids(raws)]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path.name} is damaged ({exc!r})") from exc
    ids = {r.id for r in rigs}
    for rig in rigs:
        if rig.attached_to and rig.attached_to.target_rig_id not in ids:
            rig.attached_to = None
    return rigs


def clone_rig(rig: Rig) -> Rig:
    """An independent copy of `rig` — skeleton, images and animation — with
    fresh ids. Its attachment is dropped: the copy starts free."""
    dup = _load_rig_entry(_fresh_ids(_rig_dict(rig)), {})
    dup.attached_to = None
    return dup


def save_rig_file(rig: Rig, path: Path) -> list[str]:
    """Write a whole rig — skeleton, images, groups, limbs and its
    animation — to a rig file (v2). Returns image names that couldn't be
    embedded."""
    embedder = _Embedder()
    payload = {
        "type": "coldbrine-rig",
        "version": 2,
        "name": rig.skeleton.name,
        "skeleton": _skeleton_dict(rig.skeleton, embedder.embed),
        "animation": _animation_dict(rig.animation),
    }
    return _write_cold(path, "coldbrine-rig", payload, embedder)


# -- rig files: a reusable slice of a skeleton, with its images ---------------

def save_rig(skeleton: Skeleton, path: Path, bone_ids) -> list[str]:
    """Write the given bones (+ their pivots and attached images) to a rig
    file. Returns image names that couldn't be embedded."""
    pivots, bones, images = skeleton.extract(bone_ids)
    embedder = _Embedder()
    payload = {
        "type": "coldbrine-rig",
        "version": 1,
        "pivots": [vars(p) for p in pivots],
        "bones": [_bone_dict(b) for b in bones],
        "images": [_image_dict(i, embedder.embed) for i in images],
    }
    return _write_cold(path, "coldbrine-rig", payload, embedder)


def load_rig(path: Path):
    """Parse a rig file into (pivots, bones, images) lists, with embedded
    images unpacked where the renderer can find them."""
    path = Path(path)
    data, extracted = _read_cold(path)
    if data.get("type") == "coldbrine-limb":
        raise ValueError(f"{path.name} is a limb file — use File ▸ Import Limb instead")
    if "rigs" in data or "skeleton" in data:
        # A v2 rig file or a project: take the active (or only) rig's skeleton.
        if "skeleton" in data:
            data = data["skeleton"]
        else:
            rigs = data["rigs"] or [{}]
            data = next((r for r in rigs if r.get("id") == data.get("active_rig")), rigs[0]).get("skeleton", {})
    pivots = [Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}) for p in data.get("pivots", [])]
    bones = [Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}) for b in data.get("bones", [])]
    return pivots, bones, _load_images(data.get("images", []), extracted)


# -- limb files: a saved, mountable, reusable subtree + its Motions ---------

def save_limb(skeleton: Skeleton, path: Path, limb: Limb) -> list[str]:
    """Write a Limb — its subtree (bones, their pivots, the mount pivot
    itself) plus every Motion recorded for it — to a file, with its images
    embedded the same way save_rig does.

    The mount pivot is included explicitly via extract()'s pivot_ids
    parameter, since — once mounted — it's a host pivot extract() would
    otherwise have no reason to pull in (nothing in the limb's own
    bone_ids necessarily touches it after mount_limb rewrites pivot_ids).

    IMPORTANT — ordering: a Motion's frames are positional, matched by
    index against limb.pivot_ids (see Limb/Motion docstrings), never
    keyed by literal pivot id. That only stays correct if `pivots`' order
    here — which becomes the file's "pivots" array order, which becomes
    load_limb's returned order, which becomes the freshly-grafted copy's
    pivot_ids order — is never reshuffled anywhere along that chain. Every
    step here uses plain list comprehensions specifically to preserve it;
    don't swap any of them for a set or an unordered dict.
    """
    pivots, bones, images = skeleton.extract(
        limb.bone_ids, pivot_ids=[limb.mount_pivot_id]
    )
    embedder = _Embedder()
    payload = {
        "type": "coldbrine-limb",
        "version": 1,
        "name": limb.name,
        "mount_pivot_id": limb.mount_pivot_id,
        "first_joint_pivot_id": limb.first_joint_pivot_id,
        "pivots": [vars(p) for p in pivots],
        "bones": [_bone_dict(b) for b in bones],
        "images": [_image_dict(i, embedder.embed) for i in images],
        "motions": [_motion_dict(m) for m in limb.motions],
    }
    return _write_cold(path, "coldbrine-limb", payload, embedder)


def load_limb(path: Path):
    """Parse a limb file into (name, mount_pivot_id, first_joint_pivot_id,
    pivots, bones, images, motions). The three ids/motions use the file's
    *original* pivot ids — the caller must remap them through whatever
    id-map graft_with_map() returns after grafting the pivots/bones in,
    since a fresh copy gets entirely new ids.
    """
    path = Path(path)
    data, extracted = _read_cold(path)
    if data.get("type") != "coldbrine-limb":
        raise ValueError(f"{path.name} isn't a limb file")
    pivots = [Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}) for p in data.get("pivots", [])]
    bones = [Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}) for b in data.get("bones", [])]
    motions = [_load_motion(m) for m in data.get("motions", [])]
    return (
        data.get("name", path.stem),
        data.get("mount_pivot_id"),
        data.get("first_joint_pivot_id"),
        pivots,
        bones,
        _load_images(data.get("images", []), extracted),
        motions,
    )


def open_rig(path: Path) -> Project:
    """Load a bare rig file as a fresh project (ids kept as-is)."""
    pivots, bones, images = load_rig(path)
    skeleton = Skeleton()
    for p in pivots:
        skeleton.add_pivot(p)
    for b in bones:
        skeleton.add_bone(b)
    for image in images:
        skeleton.images[image.id] = image
    return Project(skeleton=skeleton, path=None)