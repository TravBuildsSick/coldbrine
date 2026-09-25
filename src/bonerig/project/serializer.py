from __future__ import annotations
import json
import shutil
from pathlib import Path
from ..model import (Animation, Attachment, Bone, BoneGroup, Collider, EaseCurve, ImageLayer, Limb, Motion, Pivot,
    Rig, Skeleton)
from ..model.pivot import new_id
from .project import Backdrop, FrameBorder, Project

_PIVOT_FIELDS = {"x", "y", "id", "pinned_to", "elasticity", "on_bone", "on_bone_t"}
_BONE_FIELDS = {"id", "name", "start_pivot_id", "end_pivot_id", "length", "rotation",
                "parent_id", "children", "locked", "anchor"}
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
        "children": b.children, "locked": b.locked, "anchor": b.anchor,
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
    )


def _image_dict(image: ImageLayer, base: Path | None) -> dict:
    """Image paths inside the file's own folder are stored relative to it,
    so a project folder can be moved or shared without breaking its art."""
    d = dict(vars(image))
    if base is not None and image.path:
        try:
            d["path"] = Path(image.path).resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            pass
    return d


def _resolve_image_path(image: ImageLayer, base: Path | None) -> None:
    # Only when the file really is there: older files stored paths relative
    # to wherever the app was launched, and those are left as they were.
    if base is not None and image.path and not Path(image.path).is_absolute():
        candidate = (base / image.path).resolve()
        if candidate.is_file():
            image.path = str(candidate)


def _skeleton_dict(s: Skeleton, base: Path | None = None) -> dict:
    return {
        "name": s.name,
        "pivots": [vars(p) for p in s.pivots.values()],
        "bones": [_bone_dict(b) for b in s.bones.values()],
        "images": [_image_dict(i, base) for i in s.images.values()],
        "groups": [vars(g) for g in s.groups.values()],
        "limbs": [_limb_dict(l) for l in s.limbs.values()],
    }


def _load_skeleton(raw: dict, base: Path | None = None) -> Skeleton:
    skeleton = Skeleton(name=raw.get("name", "Character"))
    for p in raw.get("pivots", []):
        skeleton.add_pivot(Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}))
    for b in raw.get("bones", []):
        skeleton.add_bone(Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}))
    for i in raw.get("images", []):
        image = _load_image(i)
        _resolve_image_path(image, base)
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


def _rig_dict(rig: Rig, base: Path | None = None) -> dict:
    return {
        "id": rig.id,
        "skeleton": _skeleton_dict(rig.skeleton, base),
        "animation": _animation_dict(rig.animation),
        "attached_to": vars(rig.attached_to) if rig.attached_to else None,
        "active": rig.active,
    }


def _load_rig_entry(raw: dict, base: Path | None) -> Rig:
    kwargs = {
        "skeleton": _load_skeleton(raw.get("skeleton") or {}, base),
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


def _write_json(path: Path, payload: dict) -> None:
    """Write via a temp file + rename, so a crash or full disk mid-save
    leaves the previous file intact instead of a truncated one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Couldn't read {Path(path).name}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{Path(path).name} isn't valid JSON ({exc.msg}, line {exc.lineno})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{Path(path).name} isn't a BoneRig file")
    return data


def _dict(project: Project, base: Path | None = None) -> dict:
    # v4: every rig is written the same way — a one-rig project is just a
    # one-element list. Each entry's skeleton/animation shape is exactly
    # v3's top-level shape, so the per-rig reader is also the v3 reader.
    # "frame" and each rig's "active" are optional on load, so v4 files
    # written before they existed still open unchanged.
    return {
        "version": 4,
        "active_rig": project.active_rig_id,
        "frame": vars(project.frame) if project.frame else None,
        "rigs": [_rig_dict(rig, base) for rig in project.rigs.values()],
        "colliders": [vars(c) for c in project.colliders],
        "backdrop": _backdrop_dict(project.backdrop, base),
    }


def _backdrop_dict(backdrop: Backdrop | None, base: Path | None) -> dict | None:
    if backdrop is None:
        return None
    d = dict(vars(backdrop))
    if base is not None:
        try:
            d["path"] = Path(backdrop.path).resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            pass
    return d


def _load_backdrop(raw: dict | None, base: Path | None) -> Backdrop | None:
    if not raw or not raw.get("path"):
        return None
    try:
        backdrop = Backdrop(**{k: v for k, v in raw.items() if k in {"path", "x", "y", "scale", "export"}})
    except TypeError:
        return None
    if base is not None and not Path(backdrop.path).is_absolute() and (base / backdrop.path).is_file():
        backdrop.path = str((base / backdrop.path).resolve())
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


def save_project(project: Project, path: Path) -> None:
    path = Path(path)
    _write_json(path, _dict(project, path.parent))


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
    data = _read_json(path)
    if data.get("type") == "bonerig-rig":
        return Project(rigs=load_rigs(path))
    if data.get("type") == "bonerig-limb":
        raise ValueError(f"{path.name} is a limb file — use File ▸ Import Limb to add it to a rig")
    base = path.parent
    try:
        if "rigs" not in data:
            # v1-v3: a single top-level skeleton + animation is a one-rig project.
            rig = Rig(skeleton=_load_skeleton(data["skeleton"], base), animation=_load_animation(data.get("animation")))
            return Project(rigs=[rig], path=path)
        rigs = [_load_rig_entry(raw, base) for raw in data["rigs"]]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path.name} isn't a BoneRig project, or is damaged ({exc!r})") from exc
    return Project(rigs=rigs, active_rig_id=data.get("active_rig"), path=path,
                   frame=_load_frame(data.get("frame")), colliders=_load_colliders(data.get("colliders")),
                   backdrop=_load_backdrop(data.get("backdrop"), base))


def load_rigs(path: Path) -> list[Rig]:
    """Every rig in a rig file (one) or a project file (all of them), each
    with brand-new ids — see _fresh_ids — ready to add to a project as
    many times as you like. Attachments between rigs of the same project
    file are kept."""
    path = Path(path)
    data = _read_json(path)
    kind = data.get("type")
    if kind == "bonerig-limb":
        raise ValueError(f"{path.name} is a limb file — use File ▸ Import Limb instead")
    if kind == "bonerig-rig" and "skeleton" in data:
        raws = [{"skeleton": data["skeleton"], "animation": data.get("animation")}]
    elif kind == "bonerig-rig":
        # v1 rig file: a bare slice of bones, no animation.
        raws = [{"skeleton": {"name": data.get("name", path.stem), "pivots": data.get("pivots", []),
                              "bones": data.get("bones", []), "images": data.get("images", [])}}]
    elif isinstance(data.get("rigs"), list):
        raws = data["rigs"]
    elif "skeleton" in data:
        raws = [{"skeleton": data["skeleton"], "animation": data.get("animation")}]
    else:
        raise ValueError(f"{path.name} isn't a BoneRig rig or project file")
    try:
        rigs = [_load_rig_entry(raw, path.parent) for raw in _fresh_ids(raws)]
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
    dup = _load_rig_entry(_fresh_ids(_rig_dict(rig)), None)
    dup.attached_to = None
    return dup


def _bundle_images(images, path: Path) -> tuple[list[dict], list[str]]:
    """Copy each image into a `<stem>_images/` folder beside `path` and
    point at it relatively. Returns (image dicts, names that couldn't be copied)."""
    image_dicts: list[dict] = []
    missing: list[str] = []
    asset_dir = path.parent / f"{path.stem}_images"
    for img in images:
        d = dict(vars(img))
        src = Path(img.path)
        if src.is_file():
            asset_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, asset_dir / src.name)
            d["path"] = f"{path.stem}_images/{src.name}"
        else:
            missing.append(src.name)
        image_dicts.append(d)
    return image_dicts, missing


def save_rig_file(rig: Rig, path: Path, include_images: bool) -> list[str]:
    """Write a whole rig — skeleton, images, groups, limbs and its
    animation — to a rig file (v2). Returns image names that couldn't be
    bundled."""
    path = Path(path)
    skeleton = _skeleton_dict(rig.skeleton, path.parent)
    missing: list[str] = []
    if include_images:
        skeleton["images"], missing = _bundle_images(rig.skeleton.images.values(), path)
    payload = {
        "type": "bonerig-rig",
        "version": 2,
        "name": rig.skeleton.name,
        "skeleton": skeleton,
        "animation": _animation_dict(rig.animation),
    }
    _write_json(path, payload)
    return missing


# -- rig files: a reusable slice of a skeleton, optionally with its images ----

def save_rig(skeleton: Skeleton, path: Path, bone_ids, include_images: bool) -> list[str]:
    """Write the given bones (+ their pivots) to a rig file. When include_images is
    set, attached images are copied into a sibling `<stem>_images/` folder and
    referenced relatively. Returns a list of image names that could not be copied."""
    path = Path(path)
    pivots, bones, images = skeleton.extract(bone_ids)
    image_dicts, missing = _bundle_images(images, path) if include_images else ([], [])

    payload = {
        "type": "bonerig-rig",
        "version": 1,
        "pivots": [vars(p) for p in pivots],
        "bones": [_bone_dict(b) for b in bones],
        "images": image_dicts,
    }
    _write_json(path, payload)
    return missing


def load_rig(path: Path):
    """Parse a rig file into (pivots, bones, images) lists. Relative image paths
    are resolved against the rig file's folder so the renderer finds them."""
    path = Path(path)
    data = _read_json(path)
    if data.get("type") == "bonerig-limb":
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
    images = []
    for i in data.get("images", []):
        image = _load_image(i)
        _resolve_image_path(image, path.parent)
        images.append(image)
    return pivots, bones, images


# -- limb files: a saved, mountable, reusable subtree + its Motions ---------

def save_limb(skeleton: Skeleton, path: Path, limb: Limb, include_images: bool) -> list[str]:
    """Write a Limb — its subtree (bones, their pivots, the mount pivot
    itself) plus every Motion recorded for it — to a file. Mirrors
    save_rig's asset-bundling behavior for images.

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
    path = Path(path)
    pivots, bones, images = skeleton.extract(
        limb.bone_ids, pivot_ids=[limb.mount_pivot_id]
    )
    image_dicts, missing = _bundle_images(images, path) if include_images else ([], [])

    payload = {
        "type": "bonerig-limb",
        "version": 1,
        "name": limb.name,
        "mount_pivot_id": limb.mount_pivot_id,
        "first_joint_pivot_id": limb.first_joint_pivot_id,
        "pivots": [vars(p) for p in pivots],
        "bones": [_bone_dict(b) for b in bones],
        "images": image_dicts,
        "motions": [_motion_dict(m) for m in limb.motions],
    }
    _write_json(path, payload)
    return missing


def load_limb(path: Path):
    """Parse a limb file into (name, mount_pivot_id, first_joint_pivot_id,
    pivots, bones, images, motions). The three ids/motions use the file's
    *original* pivot ids — the caller must remap them through whatever
    id-map graft_with_map() returns after grafting the pivots/bones in,
    since a fresh copy gets entirely new ids.
    """
    path = Path(path)
    data = _read_json(path)
    if data.get("type") != "bonerig-limb":
        raise ValueError(f"{path.name} isn't a limb file")
    pivots = [Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}) for p in data.get("pivots", [])]
    bones = [Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}) for b in data.get("bones", [])]
    images = []
    for i in data.get("images", []):
        image = _load_image(i)
        _resolve_image_path(image, path.parent)
        images.append(image)
    motions = [_load_motion(m) for m in data.get("motions", [])]
    return (
        data.get("name", path.stem),
        data.get("mount_pivot_id"),
        data.get("first_joint_pivot_id"),
        pivots,
        bones,
        images,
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