<!-- Coldbrine README -->

<p align="center">
  <img src="assets/branding/coldbrine-social-preview.svg" alt="Coldbrine — 2D skeletal rigging and animation" width="100%">
</p>

<h1 align="center">Coldbrine</h1>

<p align="center">
  <strong>Build reusable rigs. Pose characters. Bring motion to life.</strong>
  <br>
  A Python-first 2D skeletal rigging and animation editor.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-75c9e8?style=for-the-badge&labelColor=17283a" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-75c9e8?style=for-the-badge&logo=python&logoColor=white&labelColor=17283a" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/status-early%20development-ff956e?style=for-the-badge&labelColor=17283a" alt="Early development">
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#project-layout">Project layout</a> ·
  <a href="#roadmap-and-current-limitations">Limitations</a>
</p>

---

## About

Coldbrine is an open-source desktop application for building 2D character rigs and animating them. Instead of drawing every frame by hand, you build a reusable skeleton, attach artwork, pose the rig, and create motion on a shared timeline.

The project is in **early development (0.1.0)**. The core rigging workflow, animation timeline, and export paths are actively evolving.

## The editor

<p align="center">
  <img src="assets/4-ixyBW-WumrBB6PoN2oVlPOQYLe3JF-yxIgZ8CxkeKqohtfXTto8aZ44kzq0Qq14sAoJkYUQ-Qb8YDu93dvW-Y0vfptFU7IvdjpmQtEKoCEAHt39MW2KnGURPBj1zCPJa8ySxzHoEDVKk2YV_cm_8xI7p7fpDBm-IHpLpWogW164JLaY5Bqkz7lJZiPLsuX.jpg" alt="Coldbrine editor mockup showing the rigging workspace, character viewport, bone list, properties panel, and animation timeline" width="100%">
</p>

<p align="center">
  <sub>A look at the editing experience: rig controls, artwork viewport, bone properties, and a shared animation timeline.</sub>
</p>

## Features

<table>
  <tr>
    <td width="50%">
      <h3>⚙️ Skeletal rigging</h3>
      Build skeletons from bones and pivots. Configure elastic joint give, create rigid bones, and organize structures into named groups.
    </td>
    <td width="50%">
      <h3>🧩 Reusable components</h3>
      Save and import complete rigs, selected bone structures, and limbs. Imported components receive fresh IDs so they can be reused safely.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>🎞️ Character animation</h3>
      Pose rigs on a shared project timeline. Set key poses, use Solve to fill motion between selected poses, and blend empty gaps.
    </td>
    <td width="50%">
      <h3>👁️ Animation tools</h3>
      Use onion skinning, adjust playback and export FPS, and copy or paste individual frames and ranges across visible rigs.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>🖼️ Artwork attachments</h3>
      Attach transparent PNG artwork to multiple pivots so image layers follow the skeleton. Rigging controls stay out of exported output.
    </td>
    <td width="50%">
      <h3>📦 Portable projects</h3>
      Store projects, rigs, limbs, and attached images in the ZIP-based <code>.cold</code> format, with atomic saves to help protect your work.
    </td>
  </tr>
</table>

## How it works

1. **Build a rig** — create bones and pivots, then organize and constrain the skeleton.
2. **Attach artwork** — connect transparent image layers to the rig so they follow its structure.
3. **Create poses** — switch to Animate mode and set poses on the project timeline.
4. **Shape the motion** — use Solve, blending, and onion skinning to develop the movement.
5. **Export** — render an animated WebP with transparency or an MP4 with a solid background.

A project can contain multiple rigs, all working against the same project-wide timeline.

## Export

| Format | Background |
|---|---|
| Animated WebP | Transparency supported |
| MP4 | Solid background |

Only attached image layers appear in exported animations. Bones, pivots, handles, and other rigging controls are editor-only.

## Quick start

**Requirements:** Python 3.12 or newer.

The recommended setup uses [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/TravBuildsSick/coldbrine.git
cd coldbrine
uv sync
uv run coldbrine
```

You can also launch the package from an environment where its dependencies are installed:

```bash
python -m coldbrine
```

Run the model-layer test suite:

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
assets/branding/ # Coldbrine logo and repository artwork
```

## Roadmap and current limitations

Coldbrine is actively evolving. These systems are not implemented yet:

- Inverse kinematics (IK).
- Skin deformation.
- Animation evaluation systems beyond the current pose blending and Solve workflows.
- The planned Rust backend.

The animation design notes and implementation scope live in [ANIMATE_MVP_SPEC.md](ANIMATE_MVP_SPEC.md).

## Contributing

Bug reports, ideas, and thoughtful feature discussions are welcome. If you're planning a substantial change, open an issue first so the direction can be discussed before you invest time in implementation.

## License

Coldbrine is released under the [MIT License](LICENSE).

---

<p align="center">
  <sub>Coldbrine is an independent open-source project built with Python and PySide6.</sub>
</p>
