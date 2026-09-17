# BoneRig — Animate Mode + Render MVP Spec

## Scope

This spec covers bringing Animate mode from a locked placeholder to a working
MVP, plus the render/export pipeline. Edit mode (rig building) is unchanged
and out of scope here — it already exists and is functional.

## Frame states: Set vs. Posed

Two distinct states, not one:

- **Set** — a frame with committed pose data. Permanent; persists until
  explicitly cleared or overwritten. No distinction between a hand-arranged
  frame and one Solve baked in as an in-between — both are just Set.
- **Posed** — transient, exists only *during* a Solve action. Right-clicking
  a Set frame and marking it "Solve start" makes it Posed (pending);
  right-clicking a second Set frame and marking it "Solve end" makes that
  one Posed too, and Solve fires immediately. The instant Solve completes,
  both frames revert to plain Set — Posed never persists.
- A frame must already be **Set** before it can be marked as a Solve start
  or end — Solve computes a delta between two real arrangements, and there's
  nothing to diff against a blank frame.

This distinction is what makes Solve's start/end selection unambiguous:
rather than the editor guessing which nearby frame you meant (which breaks
down once a range is fully baked and every frame in it is Set), the user
marks the two endpoints explicitly, every time.

## Posing

- Any frame on the timeline can be scrubbed to and Set by hand, at any
  time. There is no requirement to use Solve — hand-posing every frame is
  always valid.
- While arranging a frame, the only available actions are **drag**
  (position) and **rotate**. No structural edits are possible in Animate
  mode: no length handles, no creating/deleting bones/pivots/images, no
  editing groups/anchors/pins. Those are set once in Edit mode and simply
  take effect during posing and during Solve.
- The elastic solver reacts live while arranging a frame, exactly as it does
  in Edit mode — dragging one pivot causes the rest of the rig to settle
  naturally in real time.

## Solve

**Solve(A, B)** is the one core operation, triggered by explicitly marking
two Set frames rather than by a dedicated button the editor has to guess
inputs for:

1. Right-click frame A (must already be Set) → "Mark as Solve start" → A
   becomes Posed (pending).
2. Right-click frame B (must already be Set) → "Solve to this frame (end)"
   → B becomes Posed, and Solve fires immediately using A and B — in
   whichever order they were clicked; the editor sorts them.
3. Solve identifies **changed pivots** — pivots whose position differs
   between A and B — and evenly distributes each one's position delta
   across every frame strictly between A and B (linear distribution; other
   interpolation methods are explicitly deferred, see Out of Scope).
4. At each in-between frame, the elastic solver runs using the interpolated
   changed-pivot positions, so the rest of the rig (elastic give, bone
   rigidity, pins, anchors, fused groups) reacts and settles naturally.
5. **Bake** the result: store the solved pivot positions for every frame in
   the segment (both endpoints become Set again). This overwrites any data
   previously stored in that range.

Solve is a convenience, not a requirement — it exists to fill in a segment
instead of requiring hand-arrangement of every frame.

### UI lock while a Solve pair is pending

From the moment A is marked until Solve completes on B, the editor locks
down to prevent anything that would leave the pose ambiguous mid-selection:

- **Disabled**: all structural tools and actions (Bone/Pin tools, import,
  duplicate, flip, group/ungroup, save/import rig, export, undo, mode
  switching, New/Open/Save), the inspector, and the skeleton tree.
- **Still available**: canvas pan and zoom, and timeline scrubbing — none of
  these touch frame data, so there's no reason to block them. Scrubbing
  around to preview candidate B frames before committing is expected.
- **Cancel** is always available (a dedicated control, plus right-clicking
  the pending start frame again) and drops back to normal with no Solve
  performed.

### Chaining

Repeated use of Solve on adjacent pairs is how a longer timeline gets built:
Set frame 1 → Set frame 2 → Solve(1,2) → Set frame 3 → Solve(2,3), etc. Each
Solve call only considers the two frames explicitly marked — it has no
awareness of motion from an adjacent segment. A single Solve call can also
span a wide gap directly (e.g., Solve(1,4) with nothing Set at 2 or 3) —
same mechanism, just a larger delta divided over more in-between frames.

### Fixing a middle frame

To change a frame that already sits between two solved segments: re-arrange
the middle frame by hand (it's still Set, so this is just normal posing),
then run the same two-click Solve gesture twice — once against the frame
before, once against the frame after (they don't need to be adjacent). This
isn't a distinct system feature; it's Solve called twice by the user, using
the same explicit marking as any other Solve. Because marking is always
explicit, this works correctly even after the surrounding range has already
been fully baked — the editor is never guessing which frame you meant.

## Data Model

- No distinction between "keyframe" and "in-between frame" in terms of
  persistent data — a frame either has stored pose data (**Set**) or it
  doesn't (empty). See "Frame states: Set vs. Posed" above for the one
  additional, transient state (**Posed**) that exists only while a Solve
  pair is being marked.
- A **pose** = a snapshot of pivot positions for one frame, produced either
  by hand-arranging or by Solve.
- A **segment** = the range of frames between two Set frames that a single
  Solve call fills in.
- Groups, anchors, pins, rigid bones, and elastic give are Edit-mode-defined
  rig properties. They are not animate-mode-specific — they apply
  identically whether posing by hand or during Solve's per-frame solver
  runs.

## Rendering / Export

- Bones, pivots, tendons, and length handles are editor-only chrome. They
  are never rendered in output, with no exceptions — a bone with no image
  attached is just invisible structure.
- Only bound image layers render, drawn in z-order.
- Two export paths:
  - **Transparent Export** — WebP, alpha channel preserved.
  - **Video Export** — MP4, solid background baked in (green or black,
    chosen at export time), since MP4 has no alpha channel.

## Terminology

| Concept | Term |
|---|---|
| Program name | BoneRig (unchanged) |
| Per-frame stored data | Pose |
| Frame with committed data (permanent) | Set frame |
| Frame marked as a Solve start/end (transient — only during a Solve action) | Posed frame |
| Frame with no data | Empty frame |
| Pivots that differ between two poses | Changed pivots |
| Range of in-between frames Solve fills | Segment |
| The action of manually moving pivots on a frame | Posing |
| The fill-in operation, triggered by explicit Set-frame start/end marking | Solve |
| Backing out of a pending Solve start/end pair | Cancel posing |
| Transparent export | Transparent Export |
| Video export | Video Export |
| A saved, reusable bone/pivot/image subtree | Limb |
| The pivot a Limb is fused onto a host rig by | Mount pivot |
| The pivot at the other end of the mount's bone — defines "true north" with the mount | First joint |
| A recorded, replayable per-frame movement saved with a Limb | Motion |
| Fusing a Limb's mount pivot onto a host pivot | Mounting |

"Solve" is a deliberate choice over "tween" — the operation is a physics
solve (elastic joints, bone-length rigidity, pins/anchors all react), not a
naive linear average of two poses. Worth preserving this distinction in any
future implementation notes so the behavior isn't accidentally simplified
into plain interpolation.

## Reusable Limbs & Motions (post-MVP addendum)

A **Limb** is a saved, reusable chunk of rig — a bone/pivot/image subtree
that can be spawned into any rig, mounted onto it, and (optionally) carries
a recorded **Motion** that can be replayed on it later regardless of where
or which way it ends up mounted.

### Saving a Limb

Extends the existing "Save Rig" mechanism, which already saves any selected
bone subset (not just the whole rig) to a file. Saving a Limb additionally
records two roles within that saved subtree:

- **Mount pivot** (red) — the pivot that will later be fused onto a host
  rig's pivot. Included in the saved data itself, not left behind — the
  mount travels with the limb.
- **First joint** — the pivot at the other end of the mount's bone (the
  first bone off the mount). Together, mount -> first-joint direction
  defines "true north" for this limb — the reference orientation everything
  else is measured against.

Optionally, a Limb also carries one or more named **Motions** — see below.

### Spawning and mounting a Limb

Extends the existing "Import Rig" mechanism, which already grafts a saved
rig file back in as a fresh, detached copy with newly-remapped pivot/bone
IDs. Importing a Limb additionally carries the mount-pivot and
first-joint roles through that ID remapping, so the freshly-spawned copy
still knows which of its (new) pivots is which.

**Mounting** = the user positions/rotates the freshly-spawned, still-
detached limb wherever and however they want it, then fuses its mount
pivot onto a chosen pivot on the host rig using the existing
`merge_pivots` operation (already in the codebase — collapses two pivots
into one, re-pointing every bone that referenced the source to the
target). No new attach mechanism is needed. Whatever position/orientation
the limb was left in at the moment of merging becomes its permanent "true
north" on that host, going forward — this is deliberately user-driven, not
automatic.

Mounting is a structural edit (new bones/pivots added to the host rig,
fused into it) and is therefore Edit-mode only, same as every other
structural operation.

### What survives mounting

Once merged, a Limb's bones are ordinary host bones — structurally
indistinguishable from anything else on the rig. Something has to
remember "this cluster of bones came from Limb X and has these Motions"
after that fusion, or they'd be unfindable again. This reuses the existing
`BoneGroup` mechanism (already used for grouping bones with shared
behavior) rather than inventing a parallel system — extended to also
record the mount pivot, the first-joint bone, and the list of named
Motions that came with the limb.

### Motion: what's recorded, and how it's stored

A Motion is captured from posing/animating a limb (while it's part of some
rig, mounted or not) over some frame range. For every frame in that range,
every pivot belonging to the limb has its position recorded **relative to
the mount's position and the mount -> first-joint direction at that
moment** — never as absolute world coordinates. This is what makes a
Motion replayable later at a different position and facing: it's stored
in the limb's own local frame, not the world's.

### Inserting a Motion

In Animate mode, selecting a mounted limb (or its mount bone) surfaces its
available Motions (via the `BoneGroup` data above) in the inspector.
Picking one:

1. Reads the limb's *current* mount position and mount -> first-joint
   direction on this host (which may differ from how it was originally
   captured, or from how a copy of the same limb was mounted elsewhere).
2. Converts the Motion's stored relative per-frame data into absolute
   world positions using that current position/direction — this is the
   re-orientation step: the whole recorded motion rotates to match
   wherever this particular mount actually faces right now.
3. Merges those computed positions into the timeline for however many
   frames the Motion covers, starting at the currently selected frame,
   extending the timeline's frame count if needed.
4. Merge, not overwrite (see "Solve" above for the same distinction) —
   only this limb's own pivots are touched. Anything else already posed
   on those frames (other limbs, the rest of the body) is left alone.

### Scope: only this limb's subtree moves

A Motion never touches anything outside the limb it was recorded from —
not the rest of the host rig, not whatever the limb is mounted to. This
mirrors the merge-not-overwrite decision above and was confirmed directly
against a diagram: the captured motion is drawn as the chain of pivots
above the mount, with the host body explicitly labeled "nothing changes
here."

### Explicitly out of scope for this addendum

- Retargeting onto a *different-shaped* limb (different bone count/
  lengths than the one the Motion was recorded from). Not needed: a Motion
  only ever plays back on an exact copy of the limb it came from (same
  saved Limb file, spawned and mounted fresh), never on some other,
  differently-proportioned limb. No scaling or bone-count reconciliation
  logic is required.
- Motions are still linear-only per frame in the sense that no new
  interpolation method is introduced here — a recorded Motion is a
  literal per-frame recording (like Set frames), not a curve to be solved
  between.

## Explicitly Out of Scope for MVP

- Audio.
- Camera pan/zoom.
- Easing curves — Solve uses even (linear) delta-distribution only.
- Any interpolation method other than the even-delta-distribution described
  above (alternatives are a deliberate later exploration).
- A dedicated UI/data concept for the "fix a middle frame" workflow — it's
  just Solve called twice.
- A dedicated name/concept for the rendered (rig-hidden) output — "the
  render" is unambiguous without one.
