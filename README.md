# BoneRig

Python-first 2D bone rigging editor.

## Current scope

- Launches into a **welcome page** (New / Open / recent projects); opening a project resumes it in the editor.
- Edit mode for building and editing a skeleton. Animate mode exists as a deliberate, locked placeholder.
- Bones have two first-class pivots, a fixed length (never stretched by dragging), rotation, and hierarchy.
- Joints are elastic: each pivot has a "give" that lets it drift from where the rigid bones would place it, easing toward a natural limit. A bone can be marked **Rigid** to remove all give.
- **Anchor** a bone so it only ever moves when you drag it directly — pulls from elsewhere in the rig never touch it.
- **Bone groups ("folders")**: organize bones into a named group in the tree; locking a group fuses its bones into one rigid unit — dragging any member carries the rest of the group along.
- Pivots can be pinned to another pivot, or pinned onto a sliding point along another bone (with a **Slide on bone** control in the inspector to move that point afterward) — or merged into an existing pivot.
- **Duplicate** a selection of bones/pivots/images as a detached copy with fresh names; **Flip H / Flip V** mirrors a selection about its own bounding box.
- PNG attachments are free-floating layers until bound to ≥2 pivots, at which point they track and scale with those joints. Each image gets a unique display name, has independent **Scale X / Scale Y** and **Flip H / Flip V** while free (baked in permanently, even after attaching), and shows up in the left tree's asset list.
- Attaching an image is inspector-driven: pick how many attachment points, choose a pivot per dropdown, hit Attach; attached pivots list with a small edit icon to jump to editing that pivot's position.
- **Save Rig… / Import Rig…**: export a bone selection (optionally bundling its attached PNGs into a sidecar folder) and graft it back into any project with fresh IDs.
- Projects serialize to JSON (`project/serializer.py`), versioned and legacy-tolerant.

Animation evaluation, IK, keyframes, skin deformation, and the Rust backend are intentionally **not implemented yet**.

## Run

```bash
uv sync
uv run bonerig
```

Or:

```bash
python -m bonerig
```

```bash
uv run pytest   # model-layer tests (no GUI)
```

## Controls

- **Select**: click bones/pivots; drag free pivots or bones (the rig flexes at its joints; length never stretches).
- **Bone**: drag on empty canvas to create a bone.
- **Pin**: click a pivot, then click another pivot to pin them together — or click a bone to pin the first pivot onto a sliding point along that bone (it can swing there while both bones stay rigid). Select the pinned pivot afterward to fine-tune its position with **Slide on bone** in the inspector.
- **Import PNG**: bring a transparent PNG into the scene as a free layer (shows up under "— assets —" in the tree, with a name that's kept unique). Adjust **Scale X / Scale Y** and **Flip H / Flip V** while it's free, then select ≥2 joints via the inspector's attachment-point dropdowns and hit **Attach** — the image then tracks those joints and scales when bone lengths change.
- **Length handle**: the pink dot just past a bone's end. Drag it to move the joint and resize the bone (hidden when the bone is Rigid or in a fused/locked group).
- **Rigid** (inspector): locks a bone's length so joints on it never drift.
- **Anchor** (inspector): the bone only moves when you drag it directly — other bones tugging on the rig never move it.
- **Group / Ungroup** (toolbar): fold selected bones into a named folder; the inspector's **Fuse group** checkbox locks them into one rigid unit.
- **Duplicate** (toolbar, `Ctrl+D`): copy the selected bones/pivots/image as a detached, renamed copy, offset slightly.
- **Flip H / Flip V** (toolbar): mirror the selected bones/pivots about their own bounding box.
- **Save Rig… / Import Rig…** (toolbar): export selected bones (optionally with their attached PNGs) to a reusable rig file; import grafts one into the current project.
- **Ctrl+click**: add bones/pivots to the selection (a bone group drags rigidly).
- **Ctrl+Z**: undo. **Del**: delete selected.
- **Mouse wheel**: zoom. **Middle mouse**: pan.
- **Ctrl+S**: save. **Ctrl+O**: open.