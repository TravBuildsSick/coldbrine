from __future__ import annotations
from math import hypot
from PySide6.QtCore import QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QTransform
from PySide6.QtWidgets import QGraphicsColorizeEffect, QGraphicsScene, QGraphicsView
from .renderer import BoneItem, ImageLayerItem, LengthHandleItem, PivotItem, TendonItem
from ..editor.tools import Tool
from ..editor.edit_mode import EditMode
from ..model import apply_pose, capture_pose
from ..theme import ANCHOR, BONE, CANVAS, ION, ONION_AFTER, ONION_BEFORE, PLASMA

# Onion ghost opacity for the nearest frame; each frame further away fades by
# ONION_FALLOFF on top of that (so range=3 gives a visibly receding trail
# instead of three equally-strong ghosts).
ONION_MAX_OPACITY = 0.35
ONION_FALLOFF = 0.55


class RigCanvas(QGraphicsView):
    pivot_right_clicked = Signal(str, QPoint)
    hovered_changed = Signal(object)

    def __init__(self, editor) -> None:
        super().__init__()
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
        self.setDragMode(QGraphicsView.NoDrag)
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
        self.drag_pivot_id = None
        self.drag_bone_id = None
        self.drag_length_id = None
        self.drag_image_id = None
        self._last_scene = None
        self._drag_pushed = False
        self._dragging = False
        self.draw_start = None
        self.pin_source = None
        self.pan_start = None
        # While True (a Solve start/end pair is pending), only pan (middle-drag)
        # and wheel-zoom are allowed — no drag, rotate, or any structural edit.
        self.posing_locked = False
        # Onion skin (Animate mode only) — ghost frames drawn behind the
        # current pose. See set_onion_skin / _build_onion_skins.
        self.onion_skin_enabled = False
        self.onion_range = 1

    def set_skeleton(self, skeleton) -> None:
        self.skeleton = skeleton
        self.rebuild()

    def set_onion_skin(self, enabled: bool, onion_range: int | None = None) -> None:
        self.onion_skin_enabled = enabled
        if onion_range is not None:
            self.onion_range = max(1, onion_range)
        self.rebuild()

    def reset_interaction(self) -> None:
        self.drag_pivot_id = self.drag_bone_id = self.drag_length_id = self.drag_image_id = None
        self._last_scene = None
        self._dragging = False
        self.draw_start = None
        self.pin_source = None

    # -- rendering --------------------------------------------------------

    def rebuild(self) -> None:
        self.scene.clear()
        self.items.clear()
        if not self.skeleton:
            return
        self.skeleton.sync_pins()

        if self.mode.name == "Animate" and self.onion_skin_enabled:
            self._build_onion_skins()

        for image in sorted(self.skeleton.images.values(), key=lambda i: i.z_index):
            item = ImageLayerItem(image.id, image.path)
            t = self.skeleton.image_transform(image)
            item.setPos(t.tx, t.ty)
            content = QTransform()
            content.rotate(t.rotation)
            content.scale(t.scale * image.scale_x, t.scale * image.scale_y)
            item.setTransform(content)
            item.setZValue(-1000 + image.z_index)
            item.setOpacity(1.0 if image.bound else 0.7)
            self.scene.addItem(item)
            self.items[("image", image.id)] = item

        for bone in self.skeleton.bones.values():
            ax, ay, bx, by = self.skeleton.bone_segment(bone)
            item = BoneItem(bone.id)
            item.setLine(ax, ay, bx, by)
            self.scene.addItem(item)
            self.items[("bone", bone.id)] = item
            end = self.skeleton.pivots[bone.end_pivot_id]
            if hypot(end.x - bx, end.y - by) > 1.5:
                tendon = TendonItem(bone.id)
                tendon.setLine(bx, by, end.x, end.y)
                self.scene.addItem(tendon)
            # Length handles are Edit-mode structure chrome only.
            if self.mode.name != "Animate" and not self.skeleton.is_effectively_locked(bone.id):
                hx, hy = self._length_handle_pos(bone)
                handle = LengthHandleItem(bone.id)
                handle.setPos(hx, hy)
                handle.setZValue(50)
                self.scene.addItem(handle)
                self.items[("length", bone.id)] = handle

        for pivot in self.skeleton.pivots.values():
            helper = pivot.on_bone in self.skeleton.bones
            item = PivotItem(pivot.id, radius=4.0 if helper else 7.0, helper=helper)
            item.setPos(pivot.x, pivot.y)
            item.setZValue(20)
            self.scene.addItem(item)
            if not helper:
                self.items[("pivot", pivot.id)] = item
        self._style_selection()

    def _length_handle_pos(self, bone) -> tuple[float, float]:
        ax, ay, bx, by = self.skeleton.bone_segment(bone)
        dx, dy = bx - ax, by - ay
        d = hypot(dx, dy) or 1.0
        gap = min(22.0, bone.length * 0.3)
        return bx + dx / d * gap, by + dy / d * gap

    def _build_onion_skins(self) -> None:
        """Draw faint ghost copies of nearby frames' bound images behind the
        current pose. Only bound images are ghosted — an unbound (free-
        floating) image doesn't move with the pose, so a ghost of it would
        just be a tinted duplicate of what's already on screen.

        This works by temporarily writing each ghost frame's pose onto the
        live skeleton (the same trick Solve/motion playback use), reading
        off the resulting image transforms, then restoring the skeleton to
        whatever pose it held on entry — so the real draw loop right after
        this call sees the current frame exactly as it would have without
        onion skin.
        """
        project = getattr(self.editor, "project", None)
        anim_frame = getattr(self.editor, "_anim_frame", None)
        if project is None or anim_frame is None:
            return
        animation = project.animation
        current_pose = capture_pose(self.skeleton)
        try:
            for distance in range(1, self.onion_range + 1):
                self._draw_onion_frame(anim_frame - distance, distance, animation, ONION_BEFORE)
            for distance in range(1, self.onion_range + 1):
                self._draw_onion_frame(anim_frame + distance, distance, animation, ONION_AFTER)
        finally:
            apply_pose(self.skeleton, current_pose)

    def _draw_onion_frame(self, frame: int, distance: int, animation, tint: QColor) -> None:
        if frame < 0 or frame >= animation.frame_count:
            return
        pose = animation.pose_for_display(frame)
        if not pose:
            return
        apply_pose(self.skeleton, pose)
        opacity = ONION_MAX_OPACITY * (ONION_FALLOFF ** (distance - 1))
        for image in sorted(self.skeleton.images.values(), key=lambda i: i.z_index):
            if not image.bound:
                continue
            t = self.skeleton.image_transform(image)
            item = ImageLayerItem(f"onion-{frame}-{image.id}", image.path)
            item.setPos(t.tx, t.ty)
            content = QTransform()
            content.rotate(t.rotation)
            content.scale(t.scale * image.scale_x, t.scale * image.scale_y)
            item.setTransform(content)
            # Always behind every real (current-frame) item, regardless of
            # z_index, and ordered among themselves by recency.
            item.setZValue(-5000 - distance)
            item.setOpacity(opacity)
            effect = QGraphicsColorizeEffect()
            effect.setColor(tint)
            effect.setStrength(0.85)
            item.setGraphicsEffect(effect)
            # Deliberately not added to self.items — ghosts aren't
            # selectable/hit-testable (_image_at etc. only look at
            # self.items), and scene.clear() at the top of rebuild()
            # sweeps them away on the next call regardless.
            self.scene.addItem(item)

    def _style_selection(self) -> None:
        sel = self.editor.selection
        bone_pivots = set()
        for bid in sel.bone_ids:
            b = self.skeleton.bones.get(bid)
            if b:
                bone_pivots |= {b.start_pivot_id, b.end_pivot_id}
        for (kind, object_id), item in self.items.items():
            if kind == "bone":
                chosen = object_id in sel.bone_ids
                b = self.skeleton.bones.get(object_id)
                if chosen:
                    colour, width = PLASMA, 5
                elif b and b.anchor:
                    colour, width = ANCHOR, 4
                else:
                    colour, width = BONE, 4
                item.setPen(item.pen().__class__(colour, width))
            elif kind == "pivot":
                if object_id in sel.pivot_ids:
                    item.setBrush(QBrush(PLASMA))
                elif object_id in bone_pivots:
                    item.setBrush(QBrush(ION))
                else:
                    item.setBrush(QBrush(ION))
            elif kind == "image":
                img = self.skeleton.images.get(object_id)
                bound = img.bound if img else False
                item.setOpacity(1.0 if (object_id == sel.image_id or bound) else 0.6)

    # -- interaction -----------------------------------------------------

    def mousePressEvent(self, event) -> None:
        scene_pos = self.mapToScene(event.position().toPoint())
        if event.button() == Qt.MiddleButton:
            self.pan_start = event.position().toPoint(); self.setCursor(Qt.ClosedHandCursor); return
        if event.button() == Qt.RightButton:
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
        if animating and self.tool is not Tool.SELECT:
            return

        pivot_id = self._pivot_at(scene_pos)
        bone_id = self._bone_at(scene_pos)

        if self.tool is Tool.BONE:
            if not pivot_id and not bone_id:
                self.draw_start = scene_pos
            return

        if self.tool is Tool.PIN:
            self._pin_press(scene_pos, pivot_id, bone_id)
            return

        # SELECT — available in both Edit and Animate (posing).
        additive = bool(event.modifiers() & Qt.ControlModifier)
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
            if pivot_id in self.editor.selection.pivot_ids and not self.skeleton.pivots[pivot_id].pinned_to:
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
        # Free image drag is a structure/placement edit — Edit only.
        if not animating:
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
                         self.pan_start is not None, self.draw_start is not None))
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
        if self.draw_start is not None:
            return
        # Posing (pivot/bone drag) is allowed when allows_pose_changes even if
        # structure changes are locked. Length/image structure drags still require Edit.
        pos = self.mapToScene(event.position().toPoint())
        animating = self.mode.name == "Animate"
        if animating and not getattr(self.mode, "allows_pose_changes", False):
            return
        if not animating and not self.mode.allows_structure_changes:
            return

        if self.drag_length_id:
            self._begin_drag_undo()
            self.skeleton.resize_bone(self.drag_length_id, pos.x(), pos.y(), gap=self._handle_gap(self.drag_length_id))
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
                self.skeleton.translate_bone(self.drag_bone_id, dx, dy)
            self._last_scene = pos
            self.rebuild()
            return
        if self.drag_pivot_id:
            dx, dy = pos.x() - self._last_scene.x(), pos.y() - self._last_scene.y()
            if not dx and not dy:
                return
            self._begin_drag_undo()
            pivot = self.skeleton.pivots[self.drag_pivot_id]
            self.skeleton.drag_pivot(self.drag_pivot_id, pivot.x + dx, pivot.y + dy)
            self._last_scene = pos
            self.rebuild()

    def _handle_gap(self, bone_id) -> float:
        bone = self.skeleton.bones[bone_id]
        return min(22.0, bone.length * 0.3)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton:
            self.pan_start = None; self.setCursor(Qt.ArrowCursor); return
        if self.draw_start is not None and event.button() == Qt.LeftButton:
            end = self.mapToScene(event.position().toPoint())
            if hypot(end.x() - self.draw_start.x(), end.y() - self.draw_start.y()) >= 5:
                self.editor.push_undo()
                bone = self.skeleton.create_bone((self.draw_start.x(), self.draw_start.y()), (end.x(), end.y()))
                self.rebuild(); self.editor._refresh_tree(); self.editor.select_bone(bone.id)
            self.draw_start = None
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

    def leaveEvent(self, event) -> None:
        self.hovered_changed.emit(None)
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    # -- hit testing ---------------------------------------------------

    def _threshold(self, px: float) -> float:
        return px / max(self.transform().m11(), 0.01)

    def _pivot_at(self, pos: QPointF) -> str | None:
        best, best_d = None, self._threshold(12)
        for pivot in self.skeleton.pivots.values():
            if pivot.on_bone in self.skeleton.bones:
                continue
            d = hypot(pos.x() - pivot.x, pos.y() - pivot.y)
            if d < best_d:
                best, best_d = pivot.id, d
        return best

    def _length_handle_at(self, pos: QPointF) -> str | None:
        best, best_d = None, self._threshold(10)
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

    def _bone_at(self, pos: QPointF) -> str | None:
        best, best_d = None, self._threshold(10)
        for bone in self.skeleton.bones.values():
            ax, ay, bx, by = self.skeleton.bone_segment(bone)
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0 if length2 == 0 else max(0, min(1, ((pos.x() - ax) * dx + (pos.y() - ay) * dy) / length2))
            px, py = ax + t * dx, ay + t * dy
            d = hypot(pos.x() - px, pos.y() - py)
            if d < best_d:
                best, best_d = bone.id, d
        return best

    def _image_at(self, pos: QPointF) -> str | None:
        hit = None
        for (kind, image_id), item in self.items.items():
            if kind != "image":
                continue
            if item.mapRectToScene(item.boundingRect()).contains(pos):
                if hit is None or item.zValue() >= self.items[("image", hit)].zValue():
                    hit = image_id
        return hit