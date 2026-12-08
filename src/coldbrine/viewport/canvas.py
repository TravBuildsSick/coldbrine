from __future__ import annotations
from math import hypot
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen, QPixmap, QSurfaceFormat, QTransform
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem, QGraphicsLineItem,
    QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsSimpleTextItem, QGraphicsScene, QGraphicsView, QRubberBand, QWidget)
from .renderer import BoneItem, ImageLayerItem, bone_pen, LengthHandleItem, PivotItem, TendonItem, tinted_pixmap
from ..editor.tools import Tool
from ..editor.edit_mode import EditMode
from ..model import apply_attachments, apply_pose, capture_pose, resolve_frame
from ..project.settings import get_gpu_canvas, get_zoom_to_focus
from .. import theme as theme_mod
from ..theme import BONE, CANVAS, ION, ONION_AFTER, ONION_BEFORE, PLASMA, TEXT, TEXT_MUTED

# Onion ghost opacity for the nearest frame; each frame further away fades by
# ONION_FALLOFF on top of that (so range=3 gives a visibly receding trail
# instead of three equally-strong ghosts).
ONION_MAX_OPACITY = 0.35
ONION_FALLOFF = 0.55
# Bones/pivots of every rig except the active one are drawn at this opacity,
# so it's always clear which rig a click or drag will act on. Images are
# left at full strength — they're the actual artwork, not editor chrome.
INACTIVE_RIG_OPACITY = 0.45


class RigCanvas(QGraphicsView):
    pivot_right_clicked = Signal(str, QPoint)
    hovered_changed = Signal(object)

    def __init__(self, editor) -> None:
        super().__init__()
        # Must happen before anything else grabs self.viewport() (the rubber
        # band below is parented to it), since setViewport deletes the old one.
        self.set_gpu_rendering(get_gpu_canvas())
        self.setMouseTracking(True)
        self.editor = editor
        self.scene = QGraphicsScene(self)
        # Fixed, generous bounds so scene.clear()/rebuild() (called on every
        # drag mouse-move) never lets Qt's auto-tracked scene rect shrink and
        # regrow — that was causing the view/scrollbars to jump on every
        # rebuild while dragging.
        self.scene.setSceneRect(-20000, -20000, 40000, 40000)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setBackgroundBrush(QBrush(CANVAS))
        # QBrush(CANVAS) copies the color at construction time, so it won't
        # track later apply_theme() mutations on its own — refresh it
        # explicitly whenever the theme changes.
        theme_mod.theme_manager.theme_changed.connect(
            lambda _id: self.setBackgroundBrush(QBrush(CANVAS))
        )
        self.setDragMode(QGraphicsView.NoDrag)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        # NOT AnchorUnderMouse: selecting an item toggles inspector rows,
        # which resizes the splitter pane holding this view. AnchorUnderMouse
        # would then re-anchor on wherever the mouse happens to be (often not
        # even over the canvas), producing a harsh, unrelated jump. Keeping
        # the current view center fixed across a resize is what actually
        # reads as stable.
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.tool = Tool.SELECT
        self.mode = EditMode()
        self.skeleton = None
        self.items = {}
        # (kind, id) -> the Skeleton that item belongs to. Ids are uuids, so
        # unique across rigs; this just saves re-searching every rig to find
        # an item's owner when styling.
        self._owner = {}
        self.drag_pivot_id = None
        # Shift-drag in Animate: the grabbed pivot of a rig being moved
        # rigidly (and snapped/attached on release — see EditorWindow.
        # finish_rigid_drag).
        self.rigid_pivot_id = None
        self._rigid_press = None
        self.drag_bone_id = None
        self.drag_length_id = None
        self.drag_image_id = None
        self._last_scene = None
        self._drag_pushed = False
        self._dragging = False
        # Bone tool: click to set where a bone starts, click again to place
        # its end. bone_origin is that start — an existing pivot id, or a
        # bare scene point before the first bone of a new chain exists —
        # and each placed bone moves it to the new end pivot, so the ghost
        # keeps stretching from the chain tip. None = nothing started.
        self.bone_origin: str | QPointF | None = None
        self._ghost_pos: QPointF | None = None
        self._ghost_items: list[QGraphicsItem] = []
        # Floor/Wall tool: drag origin of the box being drawn, and its preview.
        self.wall_origin: QPointF | None = None
        self._wall_end: QPointF | None = None
        self._wall_items: list[QGraphicsItem] = []
        self.drag_collider_id: str | None = None
        # Measure tool: the two ends, and whether the second is still
        # following the mouse (mid-drag, or waiting for a second click).
        self.measure_a: QPointF | None = None
        self.measure_b: QPointF | None = None
        self._measure_dragging = False
        self._measure_waiting = False
        self._measure_items: list[QGraphicsItem] = []
        # Box select: drag origin in viewport coords, and whether it adds to
        # the existing selection (Shift/Ctrl held at press).
        self.marquee_origin = None
        self._marquee_additive = False
        self._rubber_band = QRubberBand(QRubberBand.Rectangle, self.viewport())
        self.pin_source = None
        self.pan_start = None
        # While True (a Solve start/end pair is pending), only pan (middle-drag)
        # and wheel-zoom are allowed — no drag, rotate, or any structural edit.
        self.posing_locked = False
        # Onion skin (Animate mode only) — ghost frames drawn behind the
        # current pose. See set_onion_skin / _build_onion_skins.
        self.onion_skin_enabled = False
        self.onion_range = 1
        # "keys": the nearest keyframes the user posed, before and after.
        # "solved": the last frames a Solve generated, before only.
        self.onion_mode = "keys"
        # Frame border guide (Project.frame). The editor owns this flag and
        # the persisted preference behind it; see set_frame_border_visible.
        self.show_frame_border = True
        self._image_ranks: dict[str, int] = {}
        # Bone line width in scene units (a per-user preference the editor owns).
        self.bone_width = 4.0
        self.pivot_size = 7.0
        # Length handles: radius, and whether they are drawn / grabbable at all.
        # Off by default: dragging a handle is the only way to resize a bone
        # on the canvas (the inspector's Length field is the other).
        self.handle_size = 6.0
        self.show_handles = False

    def set_gpu_rendering(self, enabled: bool) -> None:
        """Draw the canvas with OpenGL instead of Qt's software rasterizer.

        On some X11 setups (seen on NVIDIA + KWin) pushing a software-painted
        frame to the screen costs ~100 ms for a canvas-sized area no matter
        what's in it, which made every drag crawl at a few frames a second.
        The GPU path sidesteps that. Headless platforms have no GL, so they
        keep the software path."""
        gpu = enabled and QGuiApplication.platformName() not in ("offscreen", "minimal")
        if gpu == isinstance(self.viewport(), QOpenGLWidget):
            return
        if gpu:
            fmt = QSurfaceFormat()
            fmt.setSamples(4)  # the GL paint engine only antialiases via multisampling
            viewport = QOpenGLWidget()
            viewport.setFormat(fmt)
            self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        else:
            viewport = QWidget()
            self.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        band = getattr(self, "_rubber_band", None)
        self.setViewport(viewport)
        if band is not None:
            self._rubber_band = QRubberBand(QRubberBand.Rectangle, self.viewport())
        self.viewport().setMouseTracking(True)

    def set_skeleton(self, skeleton) -> None:
        self.skeleton = skeleton
        self.rebuild()

    def set_onion_skin(self, enabled: bool, onion_range: int | None = None, mode: str | None = None) -> None:
        self.onion_skin_enabled = enabled
        if mode in ("keys", "solved"):
            self.onion_mode = mode
        if onion_range is not None:
            self.onion_range = max(1, onion_range)
        self.rebuild()

    def reset_interaction(self) -> None:
        self.drag_pivot_id = self.drag_bone_id = self.drag_length_id = self.drag_image_id = None
        self.rigid_pivot_id = None
        self._last_scene = None
        self._dragging = False
        self.bone_origin = None
        self._draw_bone_ghost()
        self.wall_origin = self._wall_end = None
        self.drag_collider_id = None
        self.measure_a = self.measure_b = None
        self._measure_dragging = self._measure_waiting = False
        self._draw_overlays()
        self.marquee_origin = None
        self._rubber_band.hide()
        self.pin_source = None

    # -- rendering --------------------------------------------------------

    def set_bone_width(self, width: float) -> None:
        self.bone_width = width
        self.rebuild()

    def set_pivot_size(self, radius: float) -> None:
        self.pivot_size = radius
        self.rebuild()

    def set_handle_size(self, radius: float) -> None:
        self.handle_size = radius
        self.rebuild()

    def set_handles_visible(self, visible: bool) -> None:
        self.show_handles = visible
        self.rebuild()

    def set_frame_border_visible(self, visible: bool) -> None:
        self.show_frame_border = visible
        self.rebuild()

    def _rigs(self) -> list:
        """Every visible rig in the project, active first — hit-testing
        relies on that order so the rig being edited always wins over one
        behind it. Hidden rigs aren't drawn, so they can't be hit either."""
        project = getattr(self.editor, "project", None)
        if project is None:
            return []
        rigs = [r for r in project.rigs.values() if r.active]
        rigs.sort(key=lambda r: r.skeleton is not self.skeleton)
        return rigs

    def _skeletons(self) -> list:
        return [r.skeleton for r in self._rigs()] or [self.skeleton]

    def rebuild(self) -> None:
        self._ghost_items = []  # scene.clear() deletes them
        self._wall_items = []
        self._measure_items = []
        self.scene.clear()
        self.items.clear()
        self._owner.clear()
        if not self.skeleton:
            return
        skeletons = self._skeletons()
        for skeleton in skeletons:
            skeleton.sync_pins()
        # One front-to-back order across all rigs, the same one the Layers panel lists.
        project = getattr(self.editor, "project", None)
        self._image_ranks = ({img.id: n for n, (_rig, img) in enumerate(project.image_stack())}
                             if project is not None and hasattr(project, "image_stack") else {})

        if self.mode.name == "Animate" and self.rigid_pivot_id is None:
            # Live-follow while posing a target rig. Skipped during a
            # Shift-drag, which is the one gesture allowed to pull an
            # attached rig off its target.
            apply_attachments(self._rigs(), getattr(self.editor, "_anim_frame", 0))
        if self.mode.name == "Animate" and self.onion_skin_enabled:
            self._build_onion_skins()

        for skeleton in skeletons:
            self._build_skeleton(skeleton, active=skeleton is self.skeleton)
        self._build_backdrop()
        self._build_colliders()
        self._build_frame_border()
        self._style_selection()
        self._draw_bone_ghost()
        self._draw_overlays()

    def _build_backdrop(self) -> None:
        """The project's backdrop PNG, behind everything; never hit-testable."""
        backdrop = getattr(getattr(self.editor, "project", None), "backdrop", None)
        if backdrop is None:
            return
        item = QGraphicsPixmapItem(QPixmap(backdrop.path))
        item.setTransformationMode(Qt.SmoothTransformation)
        item.setPos(backdrop.x, backdrop.y)
        item.setScale(backdrop.scale)
        item.setZValue(-20000)
        item.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(item)

    def _build_colliders(self) -> None:
        """Floors/walls: hatched boxes over the artwork but under bones.
        Editor-only — export never draws them."""
        for collider in getattr(getattr(self.editor, "project", None), "colliders", ()):
            item = QGraphicsRectItem(collider.x, collider.y, collider.width, collider.height)
            fill = QColor(TEXT_MUTED)
            fill.setAlpha(110)
            item.setBrush(QBrush(fill, Qt.BDiagPattern))
            item.setZValue(-100)
            self.scene.addItem(item)
            self.items[("collider", collider.id)] = item
            self._owner[("collider", collider.id)] = None

    def _collider_at(self, pos: QPointF) -> str | None:
        for collider in reversed(getattr(self.editor.project, "colliders", [])):
            if (collider.x <= pos.x() <= collider.x + collider.width
                    and collider.y <= pos.y() <= collider.y + collider.height):
                return collider.id
        return None

    def _build_frame_border(self) -> None:
        """Dashed guide for the project's frame border — the region export
        renders. Muted text color rather than an accent: PLASMA/SHEEN already
        mean selection/hover, and this must never read as either. Not in
        self.items, and takes no mouse buttons, so it's invisible to every
        hit test and click passes straight through to whatever is under it."""
        frame = getattr(getattr(self.editor, "project", None), "frame", None)
        if frame is None or not self.show_frame_border:
            return
        rect = QGraphicsRectItem(frame.x, frame.y, frame.width, frame.height)
        pen = QPen(TEXT_MUTED, 1.5, Qt.DashLine)
        pen.setCosmetic(True)  # constant on-screen width at any zoom
        rect.setPen(pen)
        rect.setBrush(Qt.NoBrush)
        rect.setAcceptedMouseButtons(Qt.NoButton)
        rect.setZValue(10)  # over artwork and bones, under pivots/handles
        self.scene.addItem(rect)

    def _build_skeleton(self, skeleton, active: bool) -> None:
        for image in sorted(skeleton.images.values(), key=lambda i: i.z_index):
            item = ImageLayerItem(image.id, image.path)
            t = skeleton.image_transform(image)
            item.setPos(t.tx, t.ty)
            content = QTransform()
            content.rotate(t.rotation)
            content.scale(t.scale * image.scale_x, t.scale * image.scale_y)
            item.setTransform(content)
            item.setZValue(-1000 + self._image_ranks.get(image.id, image.z_index))
            item.setOpacity(1.0 if image.bound else 0.7)
            self.scene.addItem(item)
            self._track(("image", image.id), item, skeleton)

        chrome_opacity = 1.0 if active else INACTIVE_RIG_OPACITY
        for bone in skeleton.bones.values():
            ax, ay, bx, by = skeleton.bone_segment(bone)
            item = BoneItem(bone.id, self.bone_width)
            item.setLine(ax, ay, bx, by)
            item.setOpacity(chrome_opacity)
            self.scene.addItem(item)
            self._track(("bone", bone.id), item, skeleton)
            end = skeleton.pivots[bone.end_pivot_id]
            if hypot(end.x - bx, end.y - by) > 1.5:
                tendon = TendonItem(bone.id)
                tendon.setLine(bx, by, end.x, end.y)
                tendon.setOpacity(chrome_opacity)
                self.scene.addItem(tendon)
            # Length handles are Edit-mode structure chrome, and only for the
            # rig actually being edited.
            if (active and self.show_handles and self.mode.name != "Animate"
                    and not skeleton.is_effectively_locked(bone.id)):
                hx, hy = self._length_handle_pos(bone)
                handle = LengthHandleItem(bone.id, radius=self.handle_size)
                handle.setPos(hx, hy)
                handle.setZValue(50)
                self.scene.addItem(handle)
                self._track(("length", bone.id), handle, skeleton)

        for pivot in skeleton.pivots.values():
            helper = pivot.on_bone in skeleton.bones
            item = PivotItem(pivot.id, radius=self.pivot_size * 4 / 7 if helper else self.pivot_size, helper=helper)
            item.setPos(pivot.x, pivot.y)
            item.setZValue(20)
            item.setOpacity(chrome_opacity)
            self.scene.addItem(item)
            if not helper:
                self._track(("pivot", pivot.id), item, skeleton)

    def _track(self, key, item, skeleton) -> None:
        self.items[key] = item
        self._owner[key] = skeleton

    def _length_handle_pos(self, bone) -> tuple[float, float]:
        ax, ay, bx, by = self.skeleton.bone_segment(bone)
        dx, dy = bx - ax, by - ay
        d = hypot(dx, dy) or 1.0
        gap = min(22.0, bone.length * 0.3)
        return bx + dx / d * gap, by + dy / d * gap

    def _build_onion_skins(self) -> None:
        """Draw faint ghost copies of nearby keyframes' bound images behind the
        current pose. Which frames: the user's own keys either side of the
        playhead (default), or the last Solve-generated frames before it —
        see onion_mode. Only bound images are ghosted — an unbound (free-
        floating) image doesn't move with the pose, so a ghost of it would
        just be a tinted duplicate of what's already on screen.

        This works by temporarily resolving every rig to each ghost frame
        (resolve_frame — the same path playback uses, so attached rigs ghost
        where they'd really be), reading off the resulting image transforms,
        then restoring every rig to whatever pose it held on entry — so the
        real draw loop right after this call sees the current frame exactly
        as it would have without onion skin. Ghost frames are bounded by the
        active rig's timeline, the one the user is looking at.
        """
        project = getattr(self.editor, "project", None)
        anim_frame = getattr(self.editor, "_anim_frame", None)
        if project is None or anim_frame is None:
            return
        rigs = [r for r in project.rigs.values() if r.active]
        current = [(rig.skeleton, capture_pose(rig.skeleton)) for rig in rigs]
        try:
            if self.onion_mode == "solved":
                frames = sorted({f for r in rigs for f in r.animation.solved_frames()})
                after: list[int] = []
            else:
                frames = sorted({f for r in rigs for f in r.animation.user_frames()})
                after = [f for f in frames if f > anim_frame][:self.onion_range]
            before = [f for f in frames if f < anim_frame][::-1][:self.onion_range]
            for distance, frame in enumerate(before, 1):
                self._draw_onion_frame(frame, distance, rigs, ONION_BEFORE)
            for distance, frame in enumerate(after, 1):
                self._draw_onion_frame(frame, distance, rigs, ONION_AFTER)
        finally:
            for skeleton, pose in current:
                apply_pose(skeleton, pose)

    def _draw_onion_frame(self, frame: int, distance: int, rigs, tint: QColor) -> None:
        if frame < 0 or frame >= self.editor.project.animation.frame_count:
            return
        resolve_frame(rigs, frame)
        opacity = ONION_MAX_OPACITY * (ONION_FALLOFF ** (distance - 1))
        for rig in rigs:
            skeleton = rig.skeleton
            # Ghost bones too, so every part of the rig ghosts the same way
            # whether or not it has artwork bound to it.
            bone_pen = QPen(tint, 2)
            bone_pen.setCosmetic(True)
            for bone in skeleton.bones.values():
                ax, ay, bx, by = skeleton.bone_segment(bone)
                line = QGraphicsLineItem(ax, ay, bx, by)
                line.setPen(bone_pen)
                line.setZValue(-4000 - distance)
                line.setOpacity(min(1.0, opacity * 1.6))
                line.setAcceptedMouseButtons(Qt.NoButton)
                self.scene.addItem(line)
            for image in sorted(skeleton.images.values(), key=lambda i: i.z_index):
                if not image.bound:
                    continue
                t = skeleton.image_transform(image)
                item = ImageLayerItem(f"onion-{frame}-{image.id}", image.path,
                                      pixmap=tinted_pixmap(image.path, tint))
                item.setPos(t.tx, t.ty)
                content = QTransform()
                content.rotate(t.rotation)
                content.scale(t.scale * image.scale_x, t.scale * image.scale_y)
                item.setTransform(content)
                # Always behind every real (current-frame) item, regardless of
                # z_index, and ordered among themselves by recency.
                item.setZValue(-5000 - distance)
                item.setOpacity(opacity)
                # Deliberately not added to self.items — ghosts aren't
                # selectable/hit-testable (_image_at etc. only look at
                # self.items), and scene.clear() at the top of rebuild()
                # sweeps them away on the next call regardless.
                self.scene.addItem(item)

    def _style_selection(self) -> None:
        sel = self.editor.selection
        fuse_partner = getattr(self.editor, "fuse_partner", None)
        bone_pivots = set()
        for bid in sel.bone_ids:
            b = self.skeleton.bones.get(bid)
            if b:
                bone_pivots |= {b.start_pivot_id, b.end_pivot_id}
        for (kind, object_id), item in self.items.items():
            owner = self._owner.get((kind, object_id), self.skeleton)
            if kind == "bone":
                chosen = object_id in sel.bone_ids
                b = owner.bones.get(object_id)
                item.setPen(bone_pen(PLASMA if chosen else BONE, self.bone_width, selected=chosen))
            elif kind == "pivot":
                if object_id in sel.pivot_ids or object_id == fuse_partner:
                    item.setBrush(QBrush(PLASMA))
                elif object_id in bone_pivots:
                    item.setBrush(QBrush(ION))
                else:
                    item.setBrush(QBrush(ION))
            elif kind == "image":
                img = owner.images.get(object_id)
                bound = img.bound if img else False
                item.setOpacity(1.0 if (object_id == sel.image_id or bound) else 0.6)
            elif kind == "collider":
                collider = next((c for c in self.editor.project.colliders if c.id == object_id), None)
                chosen = object_id == getattr(sel, "collider_id", None)
                magnetic = collider is not None and collider.magnet > 0
                pen = QPen(PLASMA if chosen else (ION if magnetic else TEXT_MUTED), 2.5 if chosen else 1.5)
                if magnetic and not chosen:
                    pen.setStyle(Qt.DashLine)  # dashed outline = magnetic surface
                pen.setCosmetic(True)
                item.setPen(pen)

    # -- interaction -----------------------------------------------------

    def mousePressEvent(self, event) -> None:
        scene_pos = self.mapToScene(event.position().toPoint())
        if event.button() == Qt.MiddleButton:
            self.pan_start = event.position().toPoint(); self.setCursor(Qt.ClosedHandCursor); return
        if event.button() == Qt.RightButton:
            if self.tool is Tool.BONE and self.bone_origin is not None:
                self._cancel_bone_draw()
                return
            if self.mode.name == "Edit" and not self.posing_locked:
                pivot_id = self._pivot_at(scene_pos)
                if pivot_id:
                    self.pivot_right_clicked.emit(pivot_id, event.globalPosition().toPoint())
            return
        if self.posing_locked:
            # Pending Solve pair: pan/zoom/scrub only. Finish or cancel via
            # the timeline's right-click menu / Cancel posing button.
            return
        if not self.skeleton:
            super().mousePressEvent(event); return

        animating = self.mode.name == "Animate"
        # Structure tools are Edit-only.
        if not self.mode.can_use(self.tool):
            return

        if self.tool is Tool.MARQUEE:
            self.marquee_origin = event.position().toPoint()
            self._marquee_additive = bool(event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
            self._rubber_band.setGeometry(QRect(self.marquee_origin, QSize()))
            self._rubber_band.show()
            return

        pivot_id = self._pivot_at(scene_pos)
        bone_id = self._bone_at(scene_pos)
        additive = bool(event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))

        if self.tool is Tool.SELECT and not pivot_id and not bone_id:
            # Nothing on the active rig here — maybe another rig. Ctrl-click
            # on another rig's pivot (Edit mode) marks the second half of a
            # Fuse pair without changing the active rig; any other click on
            # another rig makes it the active one and carries on as a normal
            # click on it.
            hit = self._other_rig_at(scene_pos, include_images=not animating)
            if hit is not None:
                rig, kind, object_id = hit
                if additive and kind == "pivot" and self.editor.can_fuse_with(object_id):
                    self.editor.set_fuse_partner(object_id)
                    return
                self.editor.set_active_rig(rig.id)
                pivot_id = self._pivot_at(scene_pos)
                bone_id = self._bone_at(scene_pos)

        if animating and pivot_id and event.modifiers() & Qt.ShiftModifier:
            # Shift-drag: move this whole rig rigidly by the grabbed pivot,
            # to snap/attach it onto another rig's pivot on release. A
            # modifier on purpose — plain drags are posing, and proximity
            # alone must never attach anything. A Shift-click that never
            # moves is a multi-select toggle instead (see mouseReleaseEvent),
            # so the move only starts once the pointer actually travels.
            self._drag_pushed = False
            self.rigid_pivot_id = pivot_id
            self._rigid_press = scene_pos
            self._last_scene = scene_pos
            self._dragging = True
            return

        if self.tool is Tool.BONE:
            self._bone_click(scene_pos, pivot_id)
            return

        if self.tool is Tool.PIN:
            self._pin_press(scene_pos, pivot_id, bone_id)
            return

        if self.tool is Tool.WALL:
            self.wall_origin = self._wall_end = QPointF(scene_pos)
            return

        if self.tool is Tool.MEASURE:
            self._measure_press(scene_pos)
            return

        # SELECT — available in both Edit and Animate (posing).
        self._drag_pushed = False
        # Length handles are structure edits — Edit mode only.
        if not animating:
            length_id = self._length_handle_at(scene_pos)
            if length_id:
                self.editor.select_bone(length_id)
                self.drag_length_id = length_id
                self._dragging = True
                return
        if pivot_id:
            if additive:
                self.editor.toggle_pivot(pivot_id)
            else:
                self.editor.select_pivot(pivot_id)
            if (pivot_id in self.editor.selection.pivot_ids
                    and not self.skeleton.pivots[pivot_id].pinned_to):
                self.drag_pivot_id = pivot_id
                self._last_scene = scene_pos
                self._dragging = True
            return
        if bone_id:
            if additive:
                self.editor.toggle_bone(bone_id)
            elif bone_id not in self.editor.selection.bone_ids:
                self.editor.select_bone(bone_id)
            if bone_id in self.editor.selection.bone_ids:
                self.drag_bone_id = bone_id
                self._last_scene = scene_pos
                self._dragging = True
            return
        # Floors/walls and free images are scene setup — Edit only.
        if not animating:
            collider_id = self._collider_at(scene_pos)
            if collider_id:
                self.editor.select_collider(collider_id)
                self.drag_collider_id = collider_id
                self._last_scene = scene_pos
                self._dragging = True
                return
            image_id = self._image_at(scene_pos)
            if image_id:
                self.editor.select_image(image_id)
                if not self.skeleton.images[image_id].bound:
                    self.drag_image_id = image_id
                    self._last_scene = scene_pos
                    self._dragging = True
                return
        if not additive:
            self.editor.selection.clear()
            self.editor._after_selection_change()

    def _pin_press(self, scene_pos, pivot_id, bone_id) -> None:
        if self.pin_source is None:
            if pivot_id:
                self.pin_source = pivot_id
                self.editor.select_pivot(pivot_id)
                self.editor.statusBar().showMessage("Pin tool: click a target pivot, or a bone to pin onto it")
            return
        if pivot_id and pivot_id != self.pin_source:
            self.editor.push_undo()
            ok = self.skeleton.pin_pivot(self.pin_source, pivot_id)
            self.editor.statusBar().showMessage("Pivot pinned" if ok else "Could not create that pin")
        elif bone_id:
            t = self._param_on_bone(bone_id, scene_pos)
            self.editor.push_undo()
            ok = self.skeleton.pin_to_bone(self.pin_source, bone_id, t)
            self.editor.statusBar().showMessage("Pinned onto bone" if ok else "Could not pin onto that bone")
        else:
            return
        self.pin_source = None
        self.editor._refresh_tree()
        self.rebuild()

    def _begin_drag_undo(self) -> None:
        if not self._drag_pushed:
            self.editor.push_undo()
            self._drag_pushed = True

    def _update_hover(self, event) -> None:
        dragging = any((self.drag_pivot_id, self.drag_bone_id, self.drag_length_id, self.drag_image_id,
                         self.rigid_pivot_id, self.pan_start is not None))
        if dragging or not self.skeleton:
            self.hovered_changed.emit(None)
            return
        pos = self.mapToScene(event.position().toPoint())
        pivot_id = self._pivot_at(pos)
        if pivot_id:
            self.hovered_changed.emit(("pivot", pivot_id))
            return
        bone_id = self._bone_at(pos)
        if bone_id:
            self.hovered_changed.emit(("bone", bone_id))
            return
        image_id = self._image_at(pos)
        if image_id:
            self.hovered_changed.emit(("image", image_id))
            return
        self.hovered_changed.emit(None)

    def mouseMoveEvent(self, event) -> None:
        self._update_hover(event)
        if self.posing_locked and self.pan_start is None:
            return
        if self.pan_start is not None:
            delta = event.position().toPoint() - self.pan_start
            self.pan_start = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return
        if self.marquee_origin is not None:
            self._rubber_band.setGeometry(QRect(self.marquee_origin, event.position().toPoint()).normalized())
            return
        if self.tool is Tool.BONE:
            self._ghost_pos = self.mapToScene(event.position().toPoint())
            self._draw_bone_ghost()
            return
        if self.tool is Tool.WALL:
            if self.wall_origin is not None:
                self._wall_end = self.mapToScene(event.position().toPoint())
                self._draw_overlays()
            return
        if self.tool is Tool.MEASURE:
            if self._measure_dragging or self._measure_waiting:
                self.measure_b = self._measure_point(self.mapToScene(event.position().toPoint()))
                self._draw_overlays()
                self._report_measure()
            return
        # Posing (pivot/bone drag) is allowed when allows_pose_changes even if
        # structure changes are locked. Length/image structure drags still require Edit.
        pos = self.mapToScene(event.position().toPoint())
        animating = self.mode.name == "Animate"
        if animating and not getattr(self.mode, "allows_pose_changes", False):
            return
        if not animating and not self.mode.allows_structure_changes:
            return

        if self.rigid_pivot_id:
            dx, dy = pos.x() - self._last_scene.x(), pos.y() - self._last_scene.y()
            if not dx and not dy:
                return
            if not self._drag_pushed:
                press = self._rigid_press
                if hypot(pos.x() - press.x(), pos.y() - press.y()) < self._threshold(4):
                    return
                self.editor.select_pivot(self.rigid_pivot_id)
            self._begin_drag_undo()
            # Pivots only: in Animate a rigid move is a pose change, and free
            # images are structure (they aren't part of any pose).
            for pivot in self.skeleton.pivots.values():
                pivot.set_position(pivot.x + dx, pivot.y + dy)
            self._last_scene = pos
            self.rebuild()
            return
        if self.drag_length_id:
            self._begin_drag_undo()
            self.skeleton.resize_bone(self.drag_length_id, pos.x(), pos.y(), gap=self._handle_gap(self.drag_length_id))
            self.rebuild()
            return
        if self.drag_collider_id:
            collider = next((c for c in self.editor.project.colliders if c.id == self.drag_collider_id), None)
            if collider is not None:
                self._begin_drag_undo()
                collider.x += pos.x() - self._last_scene.x()
                collider.y += pos.y() - self._last_scene.y()
                self._last_scene = pos
                self.editor.push_rigs_out_of_colliders()
                self.rebuild()
            return
        if self.drag_image_id:
            self._begin_drag_undo()
            img = self.skeleton.images[self.drag_image_id]
            img.x += pos.x() - self._last_scene.x()
            img.y += pos.y() - self._last_scene.y()
            self._last_scene = pos
            self.rebuild()
            return
        if self.drag_bone_id:
            dx, dy = pos.x() - self._last_scene.x(), pos.y() - self._last_scene.y()
            if not dx and not dy:
                return
            self._begin_drag_undo()
            selected = self.editor.selection.bone_ids
            bone = self.skeleton.bones.get(self.drag_bone_id)
            if len(selected) > 1 and self.drag_bone_id in selected:
                self.skeleton.move_bones_rigid(selected, dx, dy)
            elif bone and self.skeleton.is_effectively_locked(bone.id):
                self.skeleton.move_bone_rigid(self.drag_bone_id, dx, dy)
            else:
                self.skeleton.swing_bone(self.drag_bone_id, (self._last_scene.x(), self._last_scene.y()),
                                         (pos.x(), pos.y()))
            self._last_scene = pos
            self.rebuild()
            return
        if self.drag_pivot_id:
            dx, dy = pos.x() - self._last_scene.x(), pos.y() - self._last_scene.y()
            if not dx and not dy:
                return
            self._begin_drag_undo()
            pivot = self.skeleton.pivots[self.drag_pivot_id]
            self.skeleton.drag_pivot(self.drag_pivot_id, pivot.x + dx, pivot.y + dy, self.editor.drag_mode)
            self._last_scene = pos
            self.rebuild()

    def _handle_gap(self, bone_id) -> float:
        bone = self.skeleton.bones[bone_id]
        return min(22.0, bone.length * 0.3)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton:
            self.pan_start = None; self.setCursor(Qt.ArrowCursor); return
        if self.marquee_origin is not None and event.button() == Qt.LeftButton:
            self._finish_marquee(event.position().toPoint())
            self.marquee_origin = None
            self._rubber_band.hide()
            return
        if self.wall_origin is not None and event.button() == Qt.LeftButton:
            a, b = self.wall_origin, self.mapToScene(event.position().toPoint())
            self.wall_origin = self._wall_end = None
            self._draw_overlays()
            rect = QRectF(a, b).normalized()
            if rect.width() >= self._threshold(4) and rect.height() >= self._threshold(4):
                self.editor.add_collider(rect.x(), rect.y(), rect.width(), rect.height())
            return
        if self.tool is Tool.MEASURE and event.button() == Qt.LeftButton:
            self._measure_release()
            return
        if self.drag_collider_id is not None:
            self.drag_collider_id = None
            self._last_scene = None
            self._dragging = False
            return
        rigid = self.rigid_pivot_id if self._drag_pushed else None
        clicked = self.rigid_pivot_id if not self._drag_pushed else None
        self.rigid_pivot_id = None
        if clicked is not None:
            self._last_scene = None
            self._dragging = False
            self.editor.toggle_pivot(clicked)
            return
        if rigid is not None:
            self._last_scene = None
            self._dragging = False
            self.editor.finish_rigid_drag(rigid)
            return
        settled = self._dragging and self._drag_pushed
        self.drag_pivot_id = self.drag_bone_id = self.drag_length_id = self.drag_image_id = None
        self._last_scene = None
        self._dragging = False
        if settled:
            self.skeleton.settle()
            self.rebuild()
            # Notify editor so Animate mode can bake the pose for the current frame.
            if hasattr(self.editor, "on_pose_edited"):
                self.editor.on_pose_edited()

    # -- measure tool / drawing overlays ----------------------------------

    def _measure_point(self, pos: QPointF) -> QPointF:
        """Snap onto a pivot (on any visible rig) under the cursor, else the raw point."""
        for skeleton in self._skeletons():
            pid = self._pivot_at(pos, skeleton)
            if pid:
                p = skeleton.pivots[pid]
                return QPointF(p.x, p.y)
        return QPointF(pos)

    def _measure_press(self, pos: QPointF) -> None:
        point = self._measure_point(pos)
        if self._measure_waiting:  # second click of a click-click measure
            self.measure_b = point
            self._measure_waiting = False
        else:
            self.measure_a = self.measure_b = point
            self._measure_dragging = True
        self._draw_overlays()
        self._report_measure()

    def _measure_release(self) -> None:
        if not self._measure_dragging:
            return
        self._measure_dragging = False
        a, b = self.measure_a, self.measure_b
        if a is not None and b is not None and hypot(b.x() - a.x(), b.y() - a.y()) < self._threshold(3):
            # A click without a drag: the far end follows the mouse until the next click.
            self._measure_waiting = True
            self.editor.statusBar().showMessage("Measure: click the second point · Esc to clear")

    def _report_measure(self) -> None:
        a, b = self.measure_a, self.measure_b
        if a is None or b is None:
            return
        dx, dy = b.x() - a.x(), b.y() - a.y()
        self.editor.statusBar().showMessage(
            f"Measure: {hypot(dx, dy):.1f} px   (Δx {abs(dx):.1f}, Δy {abs(dy):.1f})   · Esc to clear")

    def _draw_overlays(self) -> None:
        """Floor/Wall box preview and the measure line. Like the bone ghost,
        these take no mouse input and are redrawn after every rebuild."""
        for item in self._wall_items + self._measure_items:
            if item.scene() is self.scene:
                self.scene.removeItem(item)
        self._wall_items, self._measure_items = [], []

        if self.wall_origin is not None and self._wall_end is not None:
            box = QGraphicsRectItem(QRectF(self.wall_origin, self._wall_end).normalized())
            pen = QPen(PLASMA, 1.5, Qt.DashLine)
            pen.setCosmetic(True)
            box.setPen(pen)
            fill = QColor(TEXT_MUTED)
            fill.setAlpha(90)
            box.setBrush(QBrush(fill, Qt.BDiagPattern))
            self._add_overlay(box, self._wall_items)

        a, b = self.measure_a, self.measure_b
        if a is not None and b is not None:
            line = QGraphicsLineItem(a.x(), a.y(), b.x(), b.y())
            pen = QPen(PLASMA, 1.5, Qt.DashLine)
            pen.setCosmetic(True)
            line.setPen(pen)
            self._add_overlay(line, self._measure_items)
            for end in (a, b):
                r = self._threshold(4)
                dot = QGraphicsEllipseItem(end.x() - r, end.y() - r, r * 2, r * 2)
                dot.setPen(pen)
                dot.setBrush(QBrush(PLASMA))
                self._add_overlay(dot, self._measure_items)
            label = QGraphicsSimpleTextItem(f"{hypot(b.x() - a.x(), b.y() - a.y()):.1f} px")
            label.setBrush(QBrush(TEXT))
            label.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            label.setPos((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
            label.setTransform(QTransform.fromTranslate(8, -20))
            self._add_overlay(label, self._measure_items)

    def _add_overlay(self, item: QGraphicsItem, bucket: list) -> None:
        item.setZValue(110)
        item.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(item)
        bucket.append(item)

    def _bone_origin_point(self) -> QPointF | None:
        origin = self.bone_origin
        if isinstance(origin, str):
            pivot = self.skeleton.pivots.get(origin) if self.skeleton else None
            if pivot is None:  # undone, deleted, or the active rig changed
                self.bone_origin = None
                return None
            return QPointF(pivot.x, pivot.y)
        return origin

    def _bone_click(self, pos: QPointF, pivot_id: str | None) -> None:
        """First click sets the start (snapping to a pivot under the cursor);
        each click after that places a bone's end and carries on from it."""
        start = self._bone_origin_point()
        if start is None:
            self.bone_origin = pivot_id or QPointF(pos)
            if pivot_id:
                self.editor.select_pivot(pivot_id)
            self.editor.statusBar().showMessage("Bone tool: click to place the end · right-click or Esc to stop")
            self._draw_bone_ghost()
            return
        if hypot(pos.x() - start.x(), pos.y() - start.y()) < self._threshold(5):
            return
        end_xy = (pos.x(), pos.y())
        self.editor.push_undo()
        if isinstance(self.bone_origin, str):
            bone = self.skeleton.spawn_child_bone(self.bone_origin, end_xy=end_xy)
        else:
            bone = self.skeleton.create_bone((start.x(), start.y()), end_xy)
        if bone is None:
            self.editor._undo_stack.pop()
            self.editor._update_undo_action()
            return
        self.bone_origin = bone.end_pivot_id
        self.rebuild(); self.editor._refresh_tree(); self.editor.select_bone(bone.id)
        self.editor.statusBar().showMessage("Bone placed · click to add the next one · right-click or Esc to stop")

    def _cancel_bone_draw(self) -> None:
        self.bone_origin = None
        self._draw_bone_ghost()
        self.editor.statusBar().showMessage("Bone chain ended · click to start a new one")

    def _draw_bone_ghost(self) -> None:
        """Translucent preview of what the next Bone-tool click will make:
        just a start marker before anything is placed (ringed when it would
        snap onto an existing pivot), then a bone stretching from the chain
        tip to the cursor. Takes no mouse input, so hit tests ignore it."""
        for item in self._ghost_items:
            if item.scene() is self.scene:
                self.scene.removeItem(item)
        self._ghost_items = []
        if (self.tool is not Tool.BONE or self._ghost_pos is None or not self.skeleton
                or not self.mode.can_use(Tool.BONE) or self.posing_locked):
            return
        cursor = self._ghost_pos
        start = self._bone_origin_point()
        if start is None:
            hover = self._pivot_at(cursor)
            pivot = self.skeleton.pivots[hover] if hover else None
            self._add_ghost_pivot(QPointF(pivot.x, pivot.y) if pivot else cursor, snapped=pivot is not None)
            return
        line = QGraphicsLineItem(start.x(), start.y(), cursor.x(), cursor.y())
        pen = bone_pen(BONE, self.bone_width)
        pen.setStyle(Qt.DashLine)
        line.setPen(pen)
        self._add_ghost(line, opacity=0.6)
        if not isinstance(self.bone_origin, str):
            self._add_ghost_pivot(start)
        self._add_ghost_pivot(cursor)
        label = QGraphicsSimpleTextItem(f"{hypot(cursor.x() - start.x(), cursor.y() - start.y()):.0f}")
        label.setBrush(QBrush(TEXT))
        label.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        label.setPos(cursor.x(), cursor.y())
        # Offset in screen pixels, not scene units, so it clears the cursor at any zoom.
        label.setTransform(QTransform.fromTranslate(12, 8))
        self._add_ghost(label, opacity=0.8)

    def _add_ghost_pivot(self, at: QPointF, snapped: bool = False) -> None:
        radius = 10.0 if snapped else 7.0
        dot = QGraphicsEllipseItem(-radius, -radius, radius * 2, radius * 2)
        dot.setPos(at)
        dot.setBrush(Qt.NoBrush if snapped else QBrush(ION))
        dot.setPen(QPen(PLASMA if snapped else TEXT, 2))
        self._add_ghost(dot, opacity=0.9 if snapped else 0.55)

    def _add_ghost(self, item: QGraphicsItem, opacity: float) -> None:
        item.setOpacity(opacity)
        item.setZValue(100)
        item.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(item)
        self._ghost_items.append(item)

    def _finish_marquee(self, end: QPoint) -> None:
        sel = self.editor.selection
        drag = end - self.marquee_origin
        if abs(drag.x()) < 3 and abs(drag.y()) < 3:
            if not self._marquee_additive:
                self.editor.select_none()
            return
        rect = QRectF(self.mapToScene(self.marquee_origin), self.mapToScene(end)).normalized()
        sk = self.skeleton
        inside = lambda x, y: rect.contains(QPointF(x, y))
        bone_ids = []
        for bone in sk.bones.values():
            ax, ay, bx, by = sk.bone_segment(bone)
            if inside(ax, ay) and inside(bx, by):
                bone_ids.append(bone.id)
        # The selection holds bones or pivots, not both — bones win.
        if bone_ids:
            if self._marquee_additive:
                bone_ids = list(sel.bone_ids) + [b for b in bone_ids if b not in sel.bone_ids]
            self.editor.select_bones(bone_ids)
            return
        pivot_ids = [p.id for p in sk.pivots.values() if p.on_bone not in sk.bones and inside(p.x, p.y)]
        if pivot_ids:
            if self._marquee_additive:
                pivot_ids = list(sel.pivot_ids) + [p for p in pivot_ids if p not in sel.pivot_ids]
            self.editor.select_pivots(pivot_ids)
        elif not self._marquee_additive:
            self.editor.select_none()

    def keyPressEvent(self, event) -> None:
        if (event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape) and self.tool is Tool.BONE
                and self.bone_origin is not None):
            self._cancel_bone_draw()
            return
        if event.key() == Qt.Key_Escape and self.tool is Tool.MEASURE and self.measure_a is not None:
            self.measure_a = self.measure_b = None
            self._measure_dragging = self._measure_waiting = False
            self._draw_overlays()
            self.editor.statusBar().clearMessage()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovered_changed.emit(None)
        self._ghost_pos = None
        self._draw_bone_ghost()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        focus = self._zoom_focus_point() if get_zoom_to_focus() else None
        if focus is not None:
            self._zoom_about(QPointF(self.mapFromScene(focus)), factor)
        else:
            self._zoom_about(event.position(), factor)

    def _zoom_focus_point(self) -> QPointF | None:
        """Scene position "Zoom to focus" should hold still: the primary
        selected pivot, else the midpoint of the primary selected bone. None
        when nothing is focused, so the caller falls back to the pointer."""
        if not self.skeleton:
            return None
        sel = self.editor.selection
        pivot = self.skeleton.pivots.get(sel.pivot_id) if sel.pivot_id else None
        if pivot:
            return QPointF(pivot.x, pivot.y)
        bone = self.skeleton.bones.get(sel.bone_id) if sel.bone_id else None
        if bone:
            ax, ay, bx, by = self.skeleton.bone_segment(bone)
            return QPointF((ax + bx) / 2, (ay + by) / 2)
        return None

    def _zoom_about(self, view_pos: QPointF, factor: float) -> None:
        """Scale so the scene point under view_pos stays under view_pos.

        Deliberately not left to Qt's AnchorUnderMouse: Qt anchors on a
        private "last mouse move" scene point that only the base-class
        mousePressEvent/mouseMoveEvent update. This view overrides both
        without calling super() (forwarding would hand every move to scene
        items), so that point goes stale and zoom snapped some unrelated
        spot — usually the scene origin — under the cursor. Doing the same
        math here from an explicit point also lets "Zoom to focus" anchor on
        the selection instead of the pointer.
        """
        anchor_scene = self.mapToScene(view_pos.toPoint())
        previous = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.scale(factor, factor)
        self.setTransformationAnchor(previous)
        drift = self.mapFromScene(anchor_scene) - view_pos.toPoint()
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + drift.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + drift.y())

    # -- hit testing ---------------------------------------------------

    def _threshold(self, px: float) -> float:
        return px / max(self.transform().m11(), 0.01)

    def _pivot_at(self, pos: QPointF, skeleton=None) -> str | None:
        skeleton = skeleton or self.skeleton
        best, best_d = None, self._threshold(12)
        for pivot in skeleton.pivots.values():
            if pivot.on_bone in skeleton.bones:
                continue
            d = hypot(pos.x() - pivot.x, pos.y() - pivot.y)
            if d < best_d:
                best, best_d = pivot.id, d
        return best

    def _length_handle_at(self, pos: QPointF) -> str | None:
        if not self.show_handles:
            return None
        best, best_d = None, self._threshold(max(10.0, self.handle_size + 4))
        for bone in self.skeleton.bones.values():
            if self.skeleton.is_effectively_locked(bone.id):
                continue
            hx, hy = self._length_handle_pos(bone)
            d = hypot(pos.x() - hx, pos.y() - hy)
            if d < best_d:
                best, best_d = bone.id, d
        return best

    def _param_on_bone(self, bone_id: str, pos: QPointF) -> float:
        ax, ay, bx, by = self.skeleton.bone_segment(self.skeleton.bones[bone_id])
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        if length2 == 0:
            return 0.0
        return max(0.0, min(1.0, ((pos.x() - ax) * dx + (pos.y() - ay) * dy) / length2))

    def _bone_at(self, pos: QPointF, skeleton=None) -> str | None:
        skeleton = skeleton or self.skeleton
        # Wide bones stay grabbable across their whole drawn width.
        best, best_d = None, max(self._threshold(10), self.bone_width * 0.75)
        for bone in skeleton.bones.values():
            ax, ay, bx, by = skeleton.bone_segment(bone)
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0 if length2 == 0 else max(0, min(1, ((pos.x() - ax) * dx + (pos.y() - ay) * dy) / length2))
            px, py = ax + t * dx, ay + t * dy
            d = hypot(pos.x() - px, pos.y() - py)
            if d < best_d:
                best, best_d = bone.id, d
        return best

    def _image_at(self, pos: QPointF, skeleton=None) -> str | None:
        skeleton = skeleton or self.skeleton
        hit = None
        for (kind, image_id), item in self.items.items():
            if kind != "image" or self._owner.get((kind, image_id)) is not skeleton:
                continue
            # Transparent pixels aren't part of the hitbox, so a layer never
            # steals clicks from one beneath it where it isn't actually drawn.
            if item.opaque_at(item.mapFromScene(pos)):
                if hit is None or item.zValue() >= self.items[("image", hit)].zValue():
                    hit = image_id
        return hit

    def _other_rig_at(self, pos: QPointF, include_images: bool):
        """(rig, kind, id) for the first non-active rig with a pivot, bone
        or (optionally) image under `pos`, or None. Only consulted when the
        active rig has nothing there — see mousePressEvent."""
        for rig in self._rigs():
            if rig.skeleton is self.skeleton:
                continue
            for kind, finder in (("pivot", self._pivot_at), ("bone", self._bone_at)):
                found = finder(pos, rig.skeleton)
                if found:
                    return rig, kind, found
            if include_images:
                found = self._image_at(pos, rig.skeleton)
                if found:
                    return rig, "image", found
        return None
