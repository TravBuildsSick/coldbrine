from __future__ import annotations
import json
import shutil
from pathlib import Path
from ..model import Animation, Attachment, Bone, BoneGroup, EaseCurve, ImageLayer, Limb, Motion, Pivot, Rig, Skeleton
from .project import FrameBorder, Project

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
    )


def _skeleton_dict(s: Skeleton) -> dict:
    return {
        "name": s.name,
        "pivots": [vars(p) for p in s.pivots.values()],
        "bones": [_bone_dict(b) for b in s.bones.values()],
        "images": [vars(i) for i in s.images.values()],
        "groups": [vars(g) for g in s.groups.values()],
        "limbs": [_limb_dict(l) for l in s.limbs.values()],
    }


def _load_skeleton(raw: dict) -> Skeleton:
    skeleton = Skeleton(name=raw.get("name", "Character"))
    for p in raw.get("pivots", []):
        skeleton.add_pivot(Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}))
    for b in raw.get("bones", []):
        skeleton.add_bone(Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}))
    for i in raw.get("images", []):
        image = _load_image(i)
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


def _dict(project: Project) -> dict:
    # v4: every rig is written the same way — a one-rig project is just a
    # one-element list. Each entry's skeleton/animation shape is exactly
    # v3's top-level shape, so the per-rig reader is also the v3 reader.
    # "frame" and each rig's "active" are optional on load, so v4 files
    # written before they existed still open unchanged.
    return {
        "version": 4,
        "active_rig": project.active_rig_id,
        "frame": vars(project.frame) if project.frame else None,
        "rigs": [
            {
                "id": rig.id,
                "skeleton": _skeleton_dict(rig.skeleton),
                "animation": _animation_dict(rig.animation),
                "attached_to": vars(rig.attached_to) if rig.attached_to else None,
                "active": rig.active,
            }
            for rig in project.rigs.values()
        ],
    }


def save_project(project: Project, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_dict(project), indent=2), encoding="utf-8")


def load_project(path: Path) -> Project:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "rigs" not in data:
        # v1-v3: a single top-level skeleton + animation is a one-rig project.
        rig = Rig(skeleton=_load_skeleton(data["skeleton"]), animation=_load_animation(data.get("animation")))
        return Project(rigs=[rig], path=Path(path))
    rigs = []
    for raw in data["rigs"]:
        kwargs = {
            "skeleton": _load_skeleton(raw.get("skeleton") or {}),
            "animation": _load_animation(raw.get("animation")),
            "attached_to": _load_attachment(raw.get("attached_to")),
            "active": bool(raw.get("active", True)),
        }
        if raw.get("id"):
            kwargs["id"] = raw["id"]
        rigs.append(Rig(**kwargs))
    return Project(rigs=rigs, active_rig_id=data.get("active_rig"), path=Path(path),
                   frame=_load_frame(data.get("frame")))


# -- rig files: a reusable slice of a skeleton, optionally with its images ----

def save_rig(skeleton: Skeleton, path: Path, bone_ids, include_images: bool) -> list[str]:
    """Write the given bones (+ their pivots) to a rig file. When include_images is
    set, attached images are copied into a sibling `<stem>_images/` folder and
    referenced relatively. Returns a list of image names that could not be copied."""
    path = Path(path)
    pivots, bones, images = skeleton.extract(bone_ids)
    if not include_images:
        images = []

    image_dicts: list[dict] = []
    missing: list[str] = []
    if images:
        asset_dir = path.parent / f"{path.stem}_images"
        asset_dir.mkdir(parents=True, exist_ok=True)
        for img in images:
            d = dict(vars(img))
            src = Path(img.path)
            if src.is_file():
                shutil.copy2(src, asset_dir / src.name)
                d["path"] = f"{path.stem}_images/{src.name}"
            else:
                missing.append(src.name)
            image_dicts.append(d)

    payload = {
        "type": "bonerig-rig",
        "version": 1,
        "pivots": [vars(p) for p in pivots],
        "bones": [_bone_dict(b) for b in bones],
        "images": image_dicts,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return missing


def load_rig(path: Path):
    """Parse a rig file into (pivots, bones, images) lists. Relative image paths
    are resolved against the rig file's folder so the renderer finds them."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    pivots = [Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}) for p in data.get("pivots", [])]
    bones = [Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}) for b in data.get("bones", [])]
    images = []
    for i in data.get("images", []):
        image = _load_image(i)
        if image.path and not Path(image.path).is_absolute():
            image.path = str((path.parent / image.path).resolve())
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
    if not include_images:
        images = []

    image_dicts: list[dict] = []
    missing: list[str] = []
    if images:
        asset_dir = path.parent / f"{path.stem}_images"
        asset_dir.mkdir(parents=True, exist_ok=True)
        for img in images:
            d = dict(vars(img))
            src = Path(img.path)
            if src.is_file():
                shutil.copy2(src, asset_dir / src.name)
                d["path"] = f"{path.stem}_images/{src.name}"
            else:
                missing.append(src.name)
            image_dicts.append(d)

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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return missing


def load_limb(path: Path):
    """Parse a limb file into (name, mount_pivot_id, first_joint_pivot_id,
    pivots, bones, images, motions). The three ids/motions use the file's
    *original* pivot ids — the caller must remap them through whatever
    id-map graft_with_map() returns after grafting the pivots/bones in,
    since a fresh copy gets entirely new ids.
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    pivots = [Pivot(**{k: v for k, v in p.items() if k in _PIVOT_FIELDS}) for p in data.get("pivots", [])]
    bones = [Bone(**{k: v for k, v in b.items() if k in _BONE_FIELDS}) for b in data.get("bones", [])]
    images = []
    for i in data.get("images", []):
        image = _load_image(i)
        if image.path and not Path(image.path).is_absolute():
            image.path = str((path.parent / image.path).resolve())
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