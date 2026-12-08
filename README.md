# Coldbrine

<p align="center">
  <img src="assets/branding/coldbrine-mark.svg" alt="Coldbrine logo" width="160">
</p>

**A Python-first 2D skeletal rigging and animation editor.**

Coldbrine is a desktop tool for building reusable 2D character rigs, posing them, and creating animations from those rigs. Its workflow is built around editable skeletons, elastic joints, reusable rig components, and a shared project timeline.

> **Status:** Early development (0.1.0). The editor, rigging workflow, animation timeline, and export paths are under active development. Some advanced animation systems are intentionally not implemented yet.

## What you can do

### Build and edit rigs

- Create skeletons from bones and pivots. Bones keep fixed lengths while joints provide configurable elastic give; bones can be made rigid.
- Organize bones into named groups. Fuse a group to move its members as one rigid unit.
- Pin pivots together or constrain a pivot to slide along another bone.
- Select, duplicate, mirror, and rearrange parts of a rig.
- Attach transparent PNG artwork to two or more pivots so image layers follow the skeleton.
- Work with multiple rigs in one project, including duplicated rigs and rigs imported from other project or rig files.

### Reuse rig components

- Save and import complete rigs, selected bone structures, and reusable limbs.
- Imported components receive fresh IDs, so the same source can be added more than once.
- Limbs can carry recorded motions in their own local coordinate frame, allowing a motion to be replayed after the limb is mounted elsewhere.

### Animate

- Switch between **Edit** and **Animate** modes. Structural changes happen in Edit mode; Animate mode is for posing.
- Use one project-wide timeline shared by all rigs.
- Set poses on any frame, then use **Solve** to fill the frames between two explicitly selected poses.
- Blend empty gaps between set poses, adjust playback/export FPS, and use onion skinning while posing.
- Copy and paste individual frames or ranges across the visible rigs.

### Render and export

- Export animated WebP with transparency.
- Export MP4 with a solid background.
- Only attached image layers appear in the output. Bones, pivots, handles, and other rigging controls remain editor-only.

### Keep projects portable

Projects, rigs, and limbs use the `.cold` file format: a ZIP-based package containing structured project data and any attached images. Saves are written atomically to help protect against interrupted writes.

## Quick start

Coldbrine requires **Python 3.12 or newer**.

The recommended setup uses [uv](https://docs.astral.sh/uv/):

```bash
git clone git@github.com:TravBuildsSick/coldbrine.git
cd coldbrine
uv sync
uv run coldbrine
```

You can also launch the package from an environment where its dependencies are installed:

```bash
python -m coldbrine
```

Run the model-layer test suite with:

```bash
uv run pytest
```

## Project layout

```text
src/coldbrine/
├── editor/      # Application UI and editing workflows
├── model/       # Bones, pivots, skeletons, and animation data
├── project/     # Project state, settings, and serialization
└── viewport/    # Canvas and rendering
tests/           # Automated tests
```

## Current limitations

Coldbrine is actively evolving. The following are **not implemented yet**:

- Inverse kinematics (IK).
- Skin deformation.
- Animation evaluation systems beyond the current pose blending and Solve workflows.
- The planned Rust backend.

The animation design notes and implementation scope are documented in [ANIMATE_MVP_SPEC.md](ANIMATE_MVP_SPEC.md).

## Contributing

Issues, bug reports, and thoughtful feature discussions are welcome. If you're planning a substantial change, open an issue first so the direction can be discussed before you invest time in implementation.

## License

Coldbrine is released under the [MIT License](LICENSE).
