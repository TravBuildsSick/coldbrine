# Coldbrine

Python-first 2D skeletal rigging and animation editor.

## Current scope

- Launches into a **welcome page** (New / Open / recent projects); opening a project resumes it in the editor.
- **Edit mode** for building a skeleton, **Animate mode** for posing it and building an animation (see below). Structural edits (bones, pivots, images, groups, pins) only happen in Edit mode; Animate mode is pose-only.
- Bones have two first-class pivots, a fixed length (never stretched by dragging), rotation, and hierarchy.
- Joints are elastic: each pivot has a "give" that lets it drift from where the rigid bones would place it, easing toward a natural limit. A bone can be marked **Rigid** to remove all give.
- **Anchor** a bone so it only ever moves when you drag it directly — pulls from elsewhere in the rig never touch it.
- **Bone groups ("folders")**: organize bones into a named group in the tree; locking a group fuses its bones into one rigid unit — dragging any member carries the rest of the group along.
- Pivots can be pinned to another pivot, or pinned onto a sliding point along another bone (with a **Slide on bone** control in the inspector to move that point afterward) — or merged into an existing pivot.
- **Box select** (marquee): drag a rectangle to select every bone (or, failing that, every pivot) fully enclosed by it; Shift/Ctrl adds to the current selection. Available in both Edit and Animate mode.
- **Duplicate** a selection of bones/pivots/images as a detached copy with fresh names; **Flip H / Flip V** (`H` / `V`) mirrors a selection (or the selected image) about its own bounding box.
- PNG attachments are free-floating layers until bound to ≥2 pivots, at which point they track and scale with those joints. Each image gets a unique display name, has independent **Scale X / Scale Y** and **Flip H / Flip V** while free (baked in permanently, even after attaching), and shows up in the left tree's asset list. The inspector prefills likely attachment points by looking at which pivots actually sit under the image.
- **Multiple rigs per project**: add a new empty rig, duplicate one (animation included), or add every rig out of another rig/project file — each gets fresh IDs, so the same file can be added repeatedly. **Fuse** permanently merges one rig into another at a chosen pivot pair; **Attach** (Shift-drag a pivot onto another rig's pivot in Animate mode) makes one rig follow another from that frame on, until dragged away again.
- **Save Rig… / Add Rig from File… / Save Selected Bones as Rig… / Merge Rig File into Active Rig…**: save a whole rig (skeleton + animation + its attached PNGs) or just a bone selection, and bring rig/project files back in as new rigs or grafted into the active one, always with fresh IDs.
- **Limbs**: save a reusable bone/pivot/image subtree with a mount pivot, optionally carrying recorded **Motions** that replay in the limb's own local frame regardless of where it ends up mounted (see `ANIMATE_MVP_SPEC.md` for the full mechanism).
- Projects, rigs and limbs save as `.cold` files (`project/serializer.py`): a zip holding `manifest.json`, the data as `data.json`, and every attached image under `images/`, so one file is fully portable. Files are written atomically (temp file + rename) so a crash mid-save can't corrupt them. Unsaved changes are tracked by content, with a save/discard/cancel prompt before New, Open, or closing the window.
- **Floors & walls** (Floor/Wall tool, Edit mode): drag out a box that joints can't enter — drags, Solve and gap-blending all keep limbs out of it, and it's shared by every rig. Give one a **Magnet** strength (inspector, 0–100 %) and nearby joints get pulled onto its surface when you let go of a drag and in Solve's in-betweens, so feet stay planted; the joint you're dragging is never pulled, so you can still lift a foot on purpose. Floors/walls are editor-only and never appear in exports. Select one to move it or delete it.
- **Backdrop** (Scene ▸ Set Backdrop…): a PNG shown behind everything. It's fitted to the frame border if there is one (Scene ▸ Fit Backdrop to Frame Border refits it later). With **Scene ▸ Include Backdrop in Export** on, it becomes the background of WebP/MP4 exports — and with no frame border set, the backdrop's own area becomes the exported frame.
- A themed, in-app **file browser** replaces the OS file dialogs everywhere (open/save/import/export): places sidebar (standard folders, current project folder, recently-used folders), breadcrumbs, list/thumbnail views, and a preview pane that shows PNGs and summarizes Coldbrine `.cold` files before you open them.

### Animate mode

- **One timeline for the whole project**: every rig shares the same length, FPS and easing curve, and timeline edits (Set, Clear, Solve, copy/paste, clearing/removing frame ranges, changing the length) apply to every visible rig at once. Each rig still keeps its own keyframes, so a rig added from a file with a longer animation simply grows the timeline.
- The timeline holds a fixed number of frames, each either **Set** (has a committed pose) or empty. Any frame can be scrubbed to and posed by hand at any time — there's no requirement to use Solve.
- **Solve(A, B)**: mark a Set frame as the Solve start (right-click → "Mark as Solve start"), then right-click a second Set frame → "Solve to this frame" to fill in every frame between them by easing from A's pose to B's. Chain adjacent Solves to build a longer animation, or span a wide gap in one call. While a Solve pair is pending, everything except pan/zoom/scrubbing and canceling is locked, so the pose can't be left ambiguous mid-edit.
- **Blend gaps** (timeline toggle, on by default): an empty frame between two Set frames shows a smooth in-between instead of holding the earlier pose. Joints are blended rather than raw positions — each bone swings around its joint and keeps its length — along a curve that also looks at the keys either side, so motion flows through each Set frame instead of stopping or kinking there. Playback, onion skin and export all use it; nothing is baked into keyframes unless you Set or Solve the frame.
- **Easing curves** shape Solve's in-between pacing — a global curve (used everywhere) or a scoped one (this Solve only).
- **Onion skinning** ghosts nearby frames (tinted artwork plus faint bones) on the canvas so you can see motion while posing.
- **Copy/Paste Frames** (`Ctrl+C` / `Ctrl+V`): copy the current frame or a selected range (gaps included, every visible rig) and paste it starting at the playhead, growing the timeline if needed.
- **FPS** control on the timeline sets both playback and export speed.
- **Export**: WebP (alpha channel preserved) or MP4 (solid background baked in). Only bound image layers render — bones, pivots and handles are editor-only chrome and never appear in output.

## Performance

On some X11 setups (seen with an older NVIDIA card on the legacy 470 driver, KWin 6, and a large/high-res screen), the desktop compositor makes every canvas repaint cost roughly 100 ms regardless of what's being drawn, which slows dragging to a few frames a second. Two settings address this (Settings…, both on by default):

- **GPU-accelerated canvas (OpenGL)** — draws the canvas via `QOpenGLWidget` (4× multisampled) instead of Qt's software rasterizer. Falls back to software drawing automatically on headless platforms (no effect on the test suite). Toggling it applies immediately, no restart needed.
- **Pause desktop effects while Coldbrine is open** — sets KWin's `_KDE_NET_WM_BLOCK_COMPOSITING` hint (via `libX11` through `ctypes`, no extra dependency) so the compositor suspends itself while the window is open and resumes automatically when it closes. X11/KWin only; other window managers and platforms ignore it harmlessly. This affects the whole desktop while Coldbrine is open (blur/transparency/etc. pause too) — turn it off to keep those and rely on the GPU canvas alone.

Measured together on the setup above: about 4 fps (freezes up to ~3s) before, 42–45 fps after. See `apply_block_compositing` in `editor/editor.py`, `set_gpu_rendering` in `viewport/canvas.py`, and `x11.py`.

Animation evaluation beyond Solve's linear/eased in-betweening, IK, skin deformation, and the Rust backend are intentionally **not implemented yet**.

## Run

```bash
uv sync
uv run coldbrine
```

Or:

```bash
python -m coldbrine
```

```bash
uv run pytest   # model-layer tests (no GUI)
```

## Controls

**Tools** (toolbar): **Select**, **Box** (marquee), **Bone**, **Pin**, **Floor/Wall**, **Measure** — Bone, Pin and Floor/Wall are Edit-mode only; Select, Box and Measure work in both modes.

- **Select**: click bones/pivots and drag them. Drags stay local: dragging a joint bends only its own limb, from that joint up to the nearest branch joint (a hub where 3+ bones meet) or the root, and whatever hangs below it comes along; dragging a bone swings it around its own joint, carrying the bones below it. Nothing else in the rig moves. Drag the root pivot to move the whole figure; a locked group moves as one piece; lengths never stretch past a joint's give. In Animate mode, Shift-drag a pivot to move the whole rig rigidly (for Attach — see above); a Shift-click that never moves just toggles the pivot into the selection instead.
- **Box**: drag a rectangle to select everything fully inside it (bones take priority over pivots). Shift/Ctrl adds to the existing selection.
- **Bone**: click to place a bone's start (snaps onto an existing pivot under the cursor), click again to place its end — each further click continues the chain from the last bone placed. Right-click or `Esc`/`Enter` ends the chain.
- **Floor/Wall**: drag a rectangle to add a solid floor or wall (see above).
- **Measure** (`M`): drag between two points, or click one and then the other, to read the distance in pixels (plus Δx/Δy) — ends snap onto pivots. `Esc` clears it. Canvas units are pixels, and exports render them 1:1 inside the frame border.
- **Pin**: click a pivot, then click another pivot to pin them together — or click a bone to pin the first pivot onto a sliding point along that bone (it can swing there while both bones stay rigid). Select the pinned pivot afterward to fine-tune its position with **Slide on bone** in the inspector.
- **Import PNG**: bring a transparent PNG into the scene as a free layer (shows up under "— assets —" in the tree, with a name that's kept unique). Adjust **Scale X / Scale Y** and **Flip H / Flip V** while it's free, then select ≥2 joints via the inspector's attachment-point dropdowns (prefilled with a guess) and hit **Attach** — the image then tracks those joints and scales when bone lengths change.
- **Length handle**: the pink dot just past a bone's end. Drag it to move the joint and resize the bone (hidden when the bone is Rigid or in a fused/locked group).
- **Rigid** (inspector): locks a bone's length so joints on it never drift.
- **Anchor** (inspector): the bone only moves when you drag it directly — other bones tugging on the rig never move it.
- **Group / Ungroup** (toolbar): fold selected bones into a named folder; the inspector's **Fuse group** checkbox locks them into one rigid unit.
- **Duplicate** (toolbar, `Ctrl+D`): copy the selected bones/pivots/image as a detached, renamed copy, offset slightly.
- **Flip H / Flip V** (`H` / `V`): mirror the selected bones/pivots, or the selected image, about its own bounding box.
- **Spawn child bone** (`Shift+S`): add a new bone from the selected pivot, continuing that bone's length/rotation.
- **Solve** (`S`): with a Set frame selected, marks it as the Solve start; press again on another Set frame to Solve between them, or to cancel a pending start. See "Animate mode" above.
- **Detach rig** (`Shift+D`): stop the active rig following whatever it's attached to, from the current frame on.
- **Copy / Paste Frames** (`Ctrl+C` / `Ctrl+V`): see "Animate mode" above.
- **Ctrl/Shift-click**: add bones/pivots to the selection (a bone group drags rigidly; Shift-click can mix bones and pivots together).
- **Ctrl+Z**: undo. **Del**: delete selected.
- **Mouse wheel**: zoom. **Middle mouse**: pan.
- **Ctrl+S**: save. **Ctrl+Shift+S** (Save As…). **Ctrl+O**: open.
