"""Render / export: only bound image layers, no editor chrome.

Transparent Export -> a single animated WebP (alpha preserved).
Video Export -> MP4 with a solid background (green or black).

Both accept an optional `progress_callback(done, total) -> bool` — called
after each frame is rendered. Returning False cancels the export. This
exists so the editor can pump a QProgressDialog and process events per
frame instead of freezing the whole app for the export's duration.

Both also render every frame against one fixed camera box computed once
across the whole animation (see `_animation_bounds`), rather than each
frame auto-cropping to its own content. That fixed box is what makes an
export an actual video: same canvas size and framing on every frame, only
the content moving. Auto-cropping per frame was the root cause of an
earlier version silently failing to produce animated WebP output at all —
Pillow's animated writer requires every frame to be the same pixel size,
which a per-frame auto-crop can't guarantee for any animation with real
movement (confirmed: two poses of the same rig auto-cropped to genuinely
different pixel dimensions).

Every visible (active) rig in the project is rendered, each frame resolved
through `resolve_frame` — the same path playback uses — so attached rigs
land where they appear in the editor. Hidden rigs are left out. The frame
count and fps come from the active rig's timeline (the one the user sees);
shorter rigs hold their last pose.

A project frame border, when set, simply *is* the fixed camera box: it's
passed in as `frame` and used in place of `_animation_bounds`, and the
output is exactly that rectangle at 1 scene unit = 1 pixel (no padding). So
the dashed guide on the canvas and the exported frame are one concept, not
two unrelated "canvas sizes". Content outside the border is cropped, which
is the point of setting one.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QTransform

from ..model import Animation, Rig, Skeleton, resolve_frame

ProgressCallback = Callable[[int, int], bool]
Bounds = tuple[float, float, float, float]  # min_x, min_y, max_x, max_y


class ExportCancelled(Exception):
    """Raised internally when progress_callback returns False. Caller-visible
    export functions catch this and return 0 rather than treating it as a
    failure."""


def _load_pixmap(path: str, cache: dict[str, QPixmap]) -> QPixmap:
    pm = cache.get(path)
    if pm is None:
        pm = QPixmap(path)
        cache[path] = pm
    return pm


def _bound_images(skeletons: list[Skeleton]):
    """(skeleton, image) for every bound image across the given skeletons."""
    return [(sk, img) for sk in skeletons for img in sk.images.values() if img.bound]


def _pose_bounds(skeletons: list[Skeleton], pixmap_cache: dict[str, QPixmap]) -> Bounds | None:
    """World-space bounds of every bound image's transformed pixmap corners,
    for the skeletons' *current* poses. None if nothing bound/loadable."""
    bound = _bound_images(skeletons)
    if not bound:
        return None
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    found = False
    for skeleton, image in bound:
        pm = _load_pixmap(image.path, pixmap_cache)
        if pm.isNull():
            continue
        found = True
        t = skeleton.image_transform(image)
        w, h = pm.width(), pm.height()
        content = QTransform()
        content.rotate(t.rotation)
        content.scale(t.scale * image.scale_x, t.scale * image.scale_y)
        for u, v in ((0, 0), (w, 0), (w, h), (0, h)):
            mapped = content.map(QPointF(u, v))
            x, y = t.tx + mapped.x(), t.ty + mapped.y()
            min_x, max_x = min(min_x, x), max(max_x, x)
            min_y, max_y = min(min_y, y), max(max_y, y)
    return (min_x, min_y, max_x, max_y) if found else None


def _animation_bounds(
    rigs: list[Rig],
    animation: Animation,
    pixmap_cache: dict[str, QPixmap],
) -> Bounds | None:
    """Union of _pose_bounds across every frame of the animation — the one
    fixed camera box every frame gets rendered against."""
    n = animation.frame_count
    skeletons = [r.skeleton for r in rigs]
    union: Bounds | None = None
    for f in range(n):
        resolve_frame(rigs, f)
        b = _pose_bounds(skeletons, pixmap_cache)
        if b is None:
            continue
        if union is None:
            union = b
        else:
            union = (
                min(union[0], b[0]), min(union[1], b[1]),
                max(union[2], b[2]), max(union[3], b[3]),
            )
    return union


def render_frame(
    skeletons: list[Skeleton],
    size: tuple[int, int] | None = None,
    padding: int = 16,
    background: QColor | None = None,
    bounds: Bounds | None = None,
    pixmap_cache: dict[str, QPixmap] | None = None,
    backdrop=None,
) -> QImage:
    """Rasterize only bound image layers (plus `backdrop`, a project
    Backdrop drawn behind them, if given). Floors/walls, bones and pivots
    are editor-only and never drawn.

    `bounds`, when given, fixes the world-space box used for framing —
    pass the same box (see _animation_bounds) for every frame of a video
    export so the canvas size and camera never change frame to frame. When
    omitted, bounds are computed from this frame's own content only (fine
    for a single still, wrong for an animation — see module docstring).

    If `background` is None the image is transparent (ARGB32). Otherwise
    the solid color is filled first (for MP4-friendly frames).
    """
    pixmap_cache = pixmap_cache if pixmap_cache is not None else {}
    bound = _bound_images(skeletons)

    def _blank() -> QImage:
        w, h = size or (64, 64)
        blank = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        blank.fill(background if background is not None else QColor(0, 0, 0, 0))
        return blank

    if not bound and backdrop is None:
        return _blank()

    if bounds is not None:
        min_x, min_y, max_x, max_y = bounds
    else:
        computed = _pose_bounds(skeletons, pixmap_cache)
        if computed is None:
            return _blank()
        min_x, min_y, max_x, max_y = computed

    pixmaps = []
    for skeleton, image in sorted(bound, key=lambda pair: pair[1].z_index):
        pm = _load_pixmap(image.path, pixmap_cache)
        if pm.isNull():
            continue
        pixmaps.append((image, skeleton.image_transform(image), pm))
    if not pixmaps and backdrop is None:
        return _blank()

    if size is None:
        width = max(1, int(max_x - min_x + 2 * padding))
        height = max(1, int(max_y - min_y + 2 * padding))
    else:
        width, height = size

    out = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    out.fill(background if background is not None else QColor(0, 0, 0, 0))

    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    if size is None:
        ox, oy = -min_x + padding, -min_y + padding
    else:
        bw, bh = max_x - min_x, max_y - min_y
        scale = min(width / max(bw, 1), height / max(bh, 1))
        ox = (width - bw * scale) / 2 - min_x * scale
        oy = (height - bh * scale) / 2 - min_y * scale
        painter.scale(scale, scale)
        ox /= scale
        oy /= scale

    if backdrop is not None:
        # Behind the characters, in the same scene coordinates they use.
        bpm = _load_pixmap(backdrop.path, pixmap_cache)
        if not bpm.isNull():
            painter.save()
            painter.translate(ox + backdrop.x, oy + backdrop.y)
            painter.scale(backdrop.scale, backdrop.scale)
            painter.drawPixmap(0, 0, bpm)
            painter.restore()

    for image, t, pm in pixmaps:
        painter.save()
        painter.translate(ox + t.tx, oy + t.ty)
        painter.rotate(t.rotation)
        painter.scale(t.scale * image.scale_x, t.scale * image.scale_y)
        painter.drawPixmap(0, 0, pm)
        painter.restore()
    painter.end()
    return out


def _iter_rendered_frames(
    rigs: list[Rig],
    animation: Animation,
    *,
    size: tuple[int, int] | None,
    padding: int,
    background: QColor | None,
    progress_callback: ProgressCallback | None,
    frame: Bounds | None = None,
    backdrop=None,
):
    """Yield a rendered QImage per timeline frame, holding the last real
    pose for empty frames the same way playback does (`Animation.pose_for_display`)
    — and using one fixed camera box for every frame (see module docstring).
    Raises ExportCancelled if progress_callback returns False."""
    pixmap_cache: dict[str, QPixmap] = {}
    rigs = [r for r in rigs if r.active]
    bounds = frame if frame is not None else _animation_bounds(rigs, animation, pixmap_cache)
    skeletons = [r.skeleton for r in rigs]

    n = animation.frame_count
    for f in range(n):
        resolve_frame(rigs, f)
        yield render_frame(
            skeletons, size=size, padding=padding, background=background,
            bounds=bounds, pixmap_cache=pixmap_cache, backdrop=backdrop,
        )
        if progress_callback is not None and not progress_callback(f + 1, n):
            raise ExportCancelled()


def _frame_size(frame: Bounds, even: bool = False) -> tuple[int, int]:
    """Pixel size of a frame border. `even` rounds up to even dimensions —
    libx264 with yuv420p rejects odd widths/heights."""
    w = max(1, round(frame[2] - frame[0]))
    h = max(1, round(frame[3] - frame[1]))
    if even:
        w, h = w + w % 2, h + h % 2
    return w, h


def export_transparent_webp(
    rigs: list[Rig],
    animation: Animation,
    path: Path,
    padding: int = 16,
    progress_callback: ProgressCallback | None = None,
    frame: Bounds | None = None,
    backdrop=None,
) -> int:
    """Write a single animated WebP with a transparent background.

    Requires Pillow (a hard dependency — see pyproject.toml) since Qt has no
    built-in animated-WebP writer. Raises RuntimeError with a clear message
    on failure; never falls back to a numbered still sequence, since a
    sequence of files isn't "a video".
    """
    from PySide6.QtCore import QBuffer, QIODevice
    import io

    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Transparent Export requires Pillow, which isn't installed. "
            "Run `uv add pillow` (or `pip install pillow`) and try again."
        ) from exc

    path = Path(path)
    pil_frames = []
    try:
        for qimg in _iter_rendered_frames(
            rigs, animation,
            size=_frame_size(frame) if frame else None,
            padding=0 if frame else padding, background=None,
            progress_callback=progress_callback, frame=frame, backdrop=backdrop,
        ):
            # QImage has no direct "give me PIL-compatible bytes" — round-trip
            # through a QBuffer (a real QIODevice). A raw io.BytesIO is NOT
            # one; QImage.save() silently raises TypeError on it, which an
            # earlier version of this function caught with a bare `except`
            # and swallowed.
            qbuffer = QBuffer()
            qbuffer.open(QIODevice.WriteOnly)
            qimg.save(qbuffer, "PNG")
            png_bytes = bytes(qbuffer.data())
            qbuffer.close()
            pil_frames.append(Image.open(io.BytesIO(png_bytes)).convert("RGBA"))
    except ExportCancelled:
        return 0

    if not pil_frames:
        raise RuntimeError("Nothing to export — the timeline has no frames.")

    duration = max(1, round(1000 / max(1.0, animation.fps)))
    try:
        pil_frames[0].save(
            str(path),
            save_all=True,
            append_images=pil_frames[1:],
            duration=duration,
            loop=0,
            format="WEBP",
            lossless=True,
        )
    except Exception as exc:
        raise RuntimeError(f"Writing animated WebP failed: {exc}") from exc
    return len(pil_frames)


def export_video_mp4(
    rigs: list[Rig],
    animation: Animation,
    path: Path,
    background: str = "black",
    size: tuple[int, int] | None = (1280, 720),
    padding: int = 16,
    progress_callback: ProgressCallback | None = None,
    frame: Bounds | None = None,
    backdrop=None,
) -> int:
    """Export MP4 via ffmpeg. `background` is 'black' or 'green'.

    Checks for ffmpeg *before* rendering anything — a missing ffmpeg used to
    only be discovered after every frame had already been rendered to disk,
    which is most of what made this look "locked up": all that work with no
    feedback, followed by a failure. Writes a temporary PNG sequence, then
    shells out to ffmpeg. Returns frame count (0 if canceled).
    """
    import shutil
    import subprocess
    import tempfile

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is required for Video Export and wasn't found on PATH. "
            "Install it (e.g. `sudo apt install ffmpeg`, `brew install ffmpeg`, "
            "or download from ffmpeg.org) and try again."
        )

    path = Path(path)
    bg = QColor(0, 255, 0) if background == "green" else QColor(0, 0, 0)
    if frame is not None:
        size, padding = _frame_size(frame, even=True), 0

    with tempfile.TemporaryDirectory(prefix="coldbrine_export_") as tmp:
        tmp_path = Path(tmp)
        n = 0
        try:
            for f, img in enumerate(_iter_rendered_frames(
                rigs, animation, size=size, padding=padding, background=bg,
                progress_callback=progress_callback, frame=frame, backdrop=backdrop,
            )):
                img.save(str(tmp_path / f"frame_{f:04d}.png"), "PNG")
                n = f + 1
        except ExportCancelled:
            return 0

        cmd = [
            ffmpeg, "-y",
            "-framerate", str(animation.fps),
            "-i", str(tmp_path / "frame_%04d.png"),
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-crf", "18",
            str(path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed:\n{result.stderr[-2000:]}")
    return n
