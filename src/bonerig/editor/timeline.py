"""Timeline widget for Animate mode.

Solve is triggered by right-clicking two set frames on the bar (see
TimelineBar.frame_right_clicked / EditorWindow._on_timeline_right_click) —
not by a dedicated button. While a Solve start/end pair is pending, the rest
of the UI is locked (see TimelineWidget.set_locked); the bar itself stays
interactive so the user can still scrub and right-click to finish or cancel.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from .. import theme as theme_mod
from ..theme import (
    ABYSS, ACID, HAIRLINE, ION, PLASMA, TEXT, TEXT_MUTED,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

MIN_PX_PER_FRAME = 6.0
MAX_PX_PER_FRAME = 160.0
DEFAULT_PX_PER_FRAME = 24.0
CELL_GAP = 2  # px between frame squares, so they read as discrete tiles
LIFT_PX = 7.0  # how far the current frame rises off the bar at full lift
LIFT_SCALE = 0.12  # how much bigger the current frame gets at full lift
LIFT_MS = 240  # pop-up animation duration
# Reserved space above/below the normal cell row so the lifted current
# frame (which rises LIFT_PX, briefly overshoots past that via the OutBack
# easing, and casts a shadow below) never gets clipped by the widget's own
# bounds — QWidget clips painting to its own rect by default.
TOP_MARGIN = 13.0
BOTTOM_MARGIN = 8.0


class TimelineBar(QWidget):
    """Clickable frame strip: posed frames are marked, current frame highlighted.

    Left-click scrubs. Right-click opens the Solve start/end menu (built by
    the owning TimelineWidget/EditorWindow) — always enabled, even while the
    rest of the timeline controls are locked for a pending Solve.

    Each frame is a fixed pixel width (`_px_per_frame`, see set_zoom) rather
    than "whatever fits the current widget width" — that's what lets the
    bar grow wider than its visible area and sit inside a horizontal
    QScrollArea (see TimelineWidget) instead of squeezing every frame into
    view no matter how many there are.

    Frames render as small rounded squares with a gap between them, not a
    flush solid strip. Whichever one is current additionally animates a
    "lift" — it rises, grows slightly, and gets a drop shadow + glowing
    border, drawn on top of its neighbors — whenever the current frame
    changes, via `_lift_anim` (a QVariantAnimation with an OutBack easing
    curve, which is what gives it the little pop/overshoot on the way up
    rather than a flat linear rise).
    """

    frame_clicked = Signal(int)
    frame_right_clicked = Signal(int, QPoint)
    range_selected = Signal(int, int)
    delete_range_requested = Signal(int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(44)
        self.setMaximumHeight(60)
        self.setFocusPolicy(Qt.StrongFocus)
        self._frame_count = 24
        self._current = 0
        self._set_frames: set[int] = set()
        self._pending: set[int] = set()  # transient Solve start/end (Posed)
        self._px_per_frame = DEFAULT_PX_PER_FRAME
        # Range selection: plain click sets the anchor; shift-click sorts
        # (anchor, clicked) into an inclusive (lo, hi) selection, used by
        # Delete/Backspace to request a multi-frame delete.
        self._range_anchor: int | None = None
        self._selected_range: tuple[int, int] | None = None
        self._apply_width()

        # The current-frame "pop up off the page" animation. Runs from 0
        # (flat, level with every other frame) to 1 (fully lifted) whenever
        # the current frame changes — see set_state.
        self._lift = 0.0
        self._lift_anim = QVariantAnimation(self)
        self._lift_anim.setDuration(LIFT_MS)
        self._lift_anim.setEasingCurve(QEasingCurve.OutBack)
        self._lift_anim.setStartValue(0.0)
        self._lift_anim.setEndValue(1.0)
        self._lift_anim.valueChanged.connect(self._on_lift_value)

    def _on_lift_value(self, value) -> None:
        self._lift = float(value)
        self.update()

    def selected_range(self) -> tuple[int, int] | None:
        return self._selected_range

    def clear_selection(self) -> None:
        self._range_anchor = None
        self._selected_range = None
        self.update()

    def _apply_width(self) -> None:
        self.setFixedWidth(max(1, int(self._frame_count * self._px_per_frame)))

    def set_zoom(self, px_per_frame: float) -> None:
        self._px_per_frame = max(MIN_PX_PER_FRAME, min(MAX_PX_PER_FRAME, px_per_frame))
        self._apply_width()
        self.update()

    def zoom(self) -> float:
        return self._px_per_frame

    def frame_x(self, frame: int) -> float:
        """X position of a frame's left edge, in this widget's own
        coordinates — used by TimelineWidget to scroll a frame into view."""
        return frame * self._px_per_frame

    def set_state(
        self,
        frame_count: int,
        current: int,
        set_frames: set[int],
        pending: set[int] | None = None,
    ) -> None:
        prev_current = self._current
        self._frame_count = max(1, frame_count)
        self._current = max(0, min(current, self._frame_count - 1))
        self._set_frames = set(set_frames)
        self._pending = set(pending or ())
        self._apply_width()
        if self._current != prev_current:
            self._lift_anim.stop()
            self._lift = 0.0
            self._lift_anim.start()
        self.update()

    def _frame_at(self, x: float) -> int:
        cell = self._px_per_frame
        frame = int(x / cell)
        return max(0, min(frame, self._frame_count - 1))

    def _cell_color(self, i: int) -> QColor:
        if i in self._pending:
            return QColor(ION)  # transient "Posed" — Solve start/end pending
        if i in self._set_frames:
            return QColor(ACID)
        return QColor(HAIRLINE)

    def _cell_rect(self, i: int, h: int) -> QRectF:
        cell = self._px_per_frame
        x = i * cell
        top = TOP_MARGIN
        bottom = h - BOTTOM_MARGIN
        return QRectF(x + CELL_GAP / 2, top, cell - CELL_GAP, max(4.0, bottom - top))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, ABYSS)
        n = self._frame_count
        cell = self._px_per_frame
        radius = min(6.0, cell / 4)

        for i in range(n):
            if i == self._current:
                continue  # drawn last, on top, with the lift effect
            rect = self._cell_rect(i, h)
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            p.fillPath(path, self._cell_color(i))
            if i in self._pending:
                # Non-color cue for "Posed / pending Solve" so the ION-vs-ACID
                # distinction doesn't rest on hue alone — flagged during the
                # theme-system review as an accessibility gap.
                pen = QPen(TEXT)
                pen.setWidthF(1.5)
                pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            if cell >= 10:
                p.setPen(QPen(TEXT_MUTED))
                p.drawText(rect, Qt.AlignCenter, str(i))

        if self._selected_range is not None:
            lo, hi = self._selected_range
            x0 = int(lo * cell)
            x1 = int((hi + 1) * cell)
            overlay = QColor(PLASMA)
            overlay.setAlpha(70)
            p.fillRect(x0, 0, x1 - x0, h, overlay)

        self._paint_current_frame(p, h, radius)
        p.end()

    def _paint_current_frame(self, p: QPainter, h: int, radius: float) -> None:
        """Draw the current frame lifted off the page: risen, slightly
        larger, with a soft drop shadow and a glowing border — on top of
        every other cell. `self._lift` (0..1, can briefly overshoot past 1
        thanks to the OutBack easing) drives all of it."""
        rect = self._cell_rect(self._current, h)
        lift = self._lift
        cx, cy = rect.center().x(), rect.center().y()

        # Soft shadow: a few decreasing-alpha rounded rects offset down —
        # QPainter has no native blur, this fakes one cheaply.
        if lift > 0.01:
            shadow_offset = 3.0 * lift
            for k, alpha in ((3, 30), (2, 45), (1, 60)):
                shadow_rect = QRectF(rect)
                shadow_rect.translate(0, shadow_offset + k)
                shadow = QColor(0, 0, 0, alpha)
                path = QPainterPath()
                path.addRoundedRect(shadow_rect, radius, radius)
                p.fillPath(path, shadow)

        p.save()
        # Rise and grow around the cell's own center, then draw it on top.
        p.translate(cx, cy - LIFT_PX * lift)
        scale = 1.0 + LIFT_SCALE * lift
        p.scale(scale, scale)
        p.translate(-cx, -cy)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.fillPath(path, self._cell_color(self._current))
        glow = QPen(QColor(PLASMA))
        glow.setWidthF(1.5 + 1.5 * lift)
        p.setPen(glow)
        p.drawPath(path)
        if self._px_per_frame >= 10:
            p.setPen(QPen(ABYSS))
            p.drawText(rect, Qt.AlignCenter, str(self._current))
        p.restore()

    def mousePressEvent(self, event) -> None:
        if self._frame_count <= 0:
            return
        self.setFocus()
        frame = self._frame_at(event.position().x())
        if event.button() == Qt.RightButton:
            self.frame_right_clicked.emit(frame, event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        if event.modifiers() & Qt.ShiftModifier and self._range_anchor is not None:
            lo, hi = sorted((self._range_anchor, frame))
            self._selected_range = (lo, hi)
            self.update()
            self.range_selected.emit(lo, hi)
            self.frame_clicked.emit(frame)
            return
        self._range_anchor = frame
        self._selected_range = None
        self.update()
        self.frame_clicked.emit(frame)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self._selected_range is not None:
            lo, hi = self._selected_range
            self.delete_range_requested.emit(lo, hi)
            event.accept()
            return
        super().keyPressEvent(event)


class EaseCurveBar(QWidget):
    """A small Kdenlive-style keyframe strip: click empty space to drop a
    marker (value from vertical position, frame from horizontal), drag an
    existing one to reposition it, right-click one to delete it. The value
    (0..100, top = 100) ramps linearly between consecutive markers — see
    model.EaseCurve, which this only displays/edits; it holds no curve data
    of its own beyond what's handed to it via set_markers.

    Shares the same per-frame pixel width as TimelineBar (set_zoom /
    set_frame_count) so the two stay aligned inside synced-scroll
    QScrollAreas — see TimelineWidget.
    """

    markers_changed = Signal(object)
    # object, not dict — PySide6 marshals Signal(dict) through QVariantMap,
    # which only supports string keys; our frame numbers are ints, so a
    # plain Signal(dict) silently delivers {} instead of raising. Signal(object)
    # passes the Python dict through untouched.

    PAD_TOP = 8.0
    PAD_BOTTOM = 8.0
    HIT_RADIUS = 9.0
    MARKER_R = 4.5

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(46)
        self._frame_count = 24
        self._px_per_frame = DEFAULT_PX_PER_FRAME
        self._markers: dict[int, float] = {}
        self._scoped = False
        self._dragging_frame: int | None = None
        self._apply_width()

    @property
    def _accent(self) -> QColor:
        # Resolved live off the theme module's QColor singletons (mutated in
        # place by apply_theme) rather than cached, so a theme switch is
        # reflected on the next repaint without this widget needing to know
        # about theme_changed itself.
        return theme_mod.PLASMA if self._scoped else theme_mod.ION

    def _apply_width(self) -> None:
        self.setFixedWidth(max(1, int(self._frame_count * self._px_per_frame)))

    def set_frame_count(self, frame_count: int) -> None:
        self._frame_count = max(1, frame_count)
        self._apply_width()
        self.update()

    def set_zoom(self, px_per_frame: float) -> None:
        self._px_per_frame = max(MIN_PX_PER_FRAME, min(MAX_PX_PER_FRAME, px_per_frame))
        self._apply_width()
        self.update()

    def zoom(self) -> float:
        return self._px_per_frame

    def set_scoped(self, scoped: bool) -> None:
        self._scoped = scoped
        self.update()

    def set_markers(self, markers: dict[int, float]) -> None:
        self._markers = dict(markers)
        self._dragging_frame = None
        self.update()

    def _frame_x(self, frame: int) -> float:
        return frame * self._px_per_frame + self._px_per_frame / 2

    def _value_y(self, value: float) -> float:
        h = self.height() - self.PAD_TOP - self.PAD_BOTTOM
        return self.PAD_TOP + (100.0 - value) / 100.0 * h

    def _frame_at(self, x: float) -> int:
        frame = int(x / self._px_per_frame)
        return max(0, min(frame, self._frame_count - 1))

    def _value_at(self, y: float) -> float:
        h = self.height() - self.PAD_TOP - self.PAD_BOTTOM
        if h <= 0:
            return 0.0
        value = 100.0 * (1.0 - (y - self.PAD_TOP) / h)
        return max(0.0, min(100.0, value))

    def _marker_near(self, pos: QPointF) -> int | None:
        best, best_dist = None, self.HIT_RADIUS
        for frame, value in self._markers.items():
            dx = pos.x() - self._frame_x(frame)
            dy = pos.y() - self._value_y(value)
            dist = (dx * dx + dy * dy) ** 0.5
            if dist <= best_dist:
                best, best_dist = frame, dist
        return best

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, ABYSS)
        # Faint reference lines at 0/50/100 so the value axis reads at a glance.
        p.setPen(QPen(HAIRLINE))
        for value in (0.0, 50.0, 100.0):
            y = self._value_y(value)
            p.drawLine(QPointF(0, y), QPointF(w, y))

        frames = sorted(self._markers)
        if frames:
            path = QPainterPath()
            path.moveTo(0, self._value_y(self._markers[frames[0]]))
            for f in frames:
                path.lineTo(self._frame_x(f), self._value_y(self._markers[f]))
            path.lineTo(w, self._value_y(self._markers[frames[-1]]))
            pen = QPen(self._accent)
            pen.setWidthF(2.0)
            p.setPen(pen)
            p.drawPath(path)
            for f in frames:
                center = QPointF(self._frame_x(f), self._value_y(self._markers[f]))
                p.setBrush(self._accent)
                p.setPen(QPen(ABYSS))
                p.drawEllipse(center, self.MARKER_R, self.MARKER_R)
        else:
            p.setPen(QPen(TEXT_MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "Click to add a pacing marker")
        p.end()

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        if event.button() == Qt.RightButton:
            hit = self._marker_near(pos)
            if hit is not None:
                del self._markers[hit]
                self.update()
                self.markers_changed.emit(dict(self._markers))
            return
        if event.button() != Qt.LeftButton:
            return
        hit = self._marker_near(pos)
        if hit is None:
            frame = self._frame_at(pos.x())
            value = self._value_at(pos.y())
            self._markers[frame] = value
            hit = frame
        self._dragging_frame = hit
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging_frame is None:
            return
        pos = event.position()
        new_frame = self._frame_at(pos.x())
        new_value = self._value_at(pos.y())
        if new_frame != self._dragging_frame:
            self._markers.pop(self._dragging_frame, None)
            self._dragging_frame = new_frame
        self._markers[new_frame] = new_value
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_frame is not None:
            self._dragging_frame = None
            self.markers_changed.emit(dict(self._markers))


class TimelineWidget(QWidget):
    """Bottom timeline: scrubber, posed markers, mark/clear pose, playback.

    Solve itself has no button here — right-click a set frame on the bar to
    start it, right-click another set frame to finish it (see the bar's
    frame_right_clicked signal, handled by EditorWindow). `cancel_posing_btn`
    is the only control that stays enabled while a Solve pair is pending.
    """

    frame_changed = Signal(int)
    frame_right_clicked = Signal(int, QPoint)
    mark_requested = Signal()
    clear_requested = Signal()
    cancel_posing_requested = Signal()
    play_toggled = Signal(bool)
    frame_count_changed = Signal(int)
    fps_changed = Signal(int)
    blend_gaps_toggled = Signal(bool)
    copy_requested = Signal()
    paste_requested = Signal()
    frames_clear_requested = Signal(int, int)
    frames_remove_requested = Signal(int, int)
    onion_skin_toggled = Signal(bool)
    onion_range_changed = Signal(int)
    ease_mode_toggled = Signal(str)  # "global" or "scoped"
    ease_markers_changed = Signal(object)  # dict[int, float] — see EaseCurveBar.markers_changed

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._playing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        self.bar = TimelineBar()
        self.bar.frame_clicked.connect(self._on_bar_click)
        self.bar.frame_right_clicked.connect(self.frame_right_clicked.emit)
        self.bar.range_selected.connect(self._on_range_selected)
        self.bar.delete_range_requested.connect(self._on_delete_range_requested)
        self.bar_scroll = QScrollArea()
        self.bar_scroll.setWidget(self.bar)
        self.bar_scroll.setWidgetResizable(False)
        self.bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bar_scroll.setFixedHeight(68)
        root.addWidget(self.bar_scroll)

        self.pending_label = QLabel("")
        self.pending_label.setVisible(False)
        root.addWidget(self.pending_label)

        self.range_label = QLabel("")
        self.range_label.setVisible(False)
        root.addWidget(self.range_label)

        # -- Ease curve strip: Solve's pacing, Kdenlive-keyframe style ------
        # A second synced-scroll strip under the main bar. "Global" edits the
        # persistent, project-wide curve (Animation.easing); "This Solve"
        # edits a scratch curve that only exists for the currently-pending
        # Solve call and is discarded once it fires or is canceled — see
        # EditorWindow._solve_scoped_easing. Only one is ever displayed/
        # edited at a time; the toggle buttons pick which.
        ease_row = QHBoxLayout()
        self.ease_global_btn = QPushButton("Global")
        self.ease_global_btn.setCheckable(True)
        self.ease_global_btn.setChecked(True)
        self.ease_global_btn.setToolTip("Edit the persistent pacing curve used by every Solve.")
        self.ease_global_btn.clicked.connect(lambda: self._set_ease_mode("global"))
        self.ease_scoped_btn = QPushButton("This Solve")
        self.ease_scoped_btn.setCheckable(True)
        self.ease_scoped_btn.setEnabled(False)
        self.ease_scoped_btn.setToolTip(
            "Edit a one-off pacing curve for just the Solve that's currently pending. "
            "Only available while a Solve start/end pair is pending."
        )
        self.ease_scoped_btn.clicked.connect(lambda: self._set_ease_mode("scoped"))
        self.ease_clear_btn = QPushButton("Clear curve")
        self.ease_clear_btn.setToolTip("Remove every marker from whichever curve is shown above.")
        self.ease_clear_btn.clicked.connect(self._clear_ease_curve)
        ease_row.addWidget(QLabel("Ease:"))
        ease_row.addWidget(self.ease_global_btn)
        ease_row.addWidget(self.ease_scoped_btn)
        ease_row.addWidget(self.ease_clear_btn)
        ease_row.addStretch()
        root.addLayout(ease_row)

        self.ease_bar = EaseCurveBar()
        self.ease_bar.markers_changed.connect(self.ease_markers_changed.emit)
        self.ease_scroll = QScrollArea()
        self.ease_scroll.setWidget(self.ease_bar)
        self.ease_scroll.setWidgetResizable(False)
        self.ease_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.ease_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ease_scroll.setFixedHeight(54)
        root.addWidget(self.ease_scroll)
        # Keep the two strips scrolled together — they share the same frame
        # axis, so scrubbing/zooming one should carry the other along.
        self._syncing_scroll = False
        self.bar_scroll.horizontalScrollBar().valueChanged.connect(self._sync_ease_scroll)
        self.ease_scroll.horizontalScrollBar().valueChanged.connect(self._sync_bar_scroll)

        row = QHBoxLayout()
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedWidth(28)
        self.zoom_out_btn.setToolTip("Zoom timeline out")
        self.zoom_out_btn.clicked.connect(lambda: self._zoom_by(1 / 1.4))
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(28)
        self.zoom_in_btn.setToolTip("Zoom timeline in")
        self.zoom_in_btn.clicked.connect(lambda: self._zoom_by(1.4))
        self.prev_btn = QPushButton("◀")
        self.prev_btn.setFixedWidth(32)
        self.prev_btn.clicked.connect(self._prev)
        self.next_btn = QPushButton("▶")
        self.next_btn.setFixedWidth(32)
        self.next_btn.clicked.connect(self._next)
        self.play_btn = QPushButton("Play")
        self.play_btn.setCheckable(True)
        self.play_btn.toggled.connect(self._play_toggled)
        self.frame_label = QLabel("Frame 0 / 23")
        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(0, 23)
        self.frame_spin.valueChanged.connect(self._spin_changed)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(2, 600)
        self.count_spin.setValue(24)
        self.count_spin.setPrefix("len ")
        self.count_spin.setToolTip(
            "Timeline length in frames. Applies when you finish typing "
            "(Enter/Tab/click away), not on every keystroke — typing \"50\" "
            "over a shorter length used to briefly commit \"5\" first and "
            "delete everything past frame 5."
        )
        self.count_spin.editingFinished.connect(self._count_changed)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self.copy_requested.emit)
        self.paste_btn = QPushButton("Paste")
        self.paste_btn.clicked.connect(self.paste_requested.emit)
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 60)
        self.fps_spin.setValue(12)
        self.fps_spin.setSuffix(" fps")
        self.fps_spin.setToolTip("Playback and export speed, in frames per second.")
        self.fps_spin.valueChanged.connect(self._fps_changed)
        self.mark_btn = QPushButton("Set frame")
        self.mark_btn.setToolTip("Commit the current arrangement onto this frame (makes it Set).")
        self.mark_btn.clicked.connect(self.mark_requested.emit)
        self.clear_btn = QPushButton("Clear set")
        self.clear_btn.clicked.connect(self.clear_requested.emit)
        self.cancel_posing_btn = QPushButton("Cancel Solve")
        self.cancel_posing_btn.setEnabled(False)
        self.cancel_posing_btn.clicked.connect(self.cancel_posing_requested.emit)
        self.onion_btn = QPushButton("Onion Skin")
        self.onion_btn.setCheckable(True)
        self.onion_btn.setToolTip(
            "Show faint ghosts of nearby frames — magenta behind, teal ahead — "
            "to preview motion while posing."
        )
        self.onion_btn.toggled.connect(self.onion_skin_toggled.emit)
        self.blend_btn = QPushButton("Blend gaps")
        self.blend_btn.setCheckable(True)
        self.blend_btn.setChecked(True)
        self.blend_btn.setToolTip(
            "Empty frames between two Set frames show a smooth in-between —\n"
            "joints swing and motion flows through each Set frame.\n"
            "Off: an empty frame holds the Set frame before it."
        )
        self.blend_btn.toggled.connect(self._blend_toggled)
        self.onion_spin = QSpinBox()
        self.onion_spin.setRange(1, 5)
        self.onion_spin.setValue(1)
        self.onion_spin.setPrefix("±")
        self.onion_spin.setToolTip("How many frames of ghosting to show on each side.")
        self.onion_spin.valueChanged.connect(self.onion_range_changed.emit)

        # Only controls that mutate frame *data* lock during a pending Solve.
        # Scrubbing (prev/next/spin/bar/play) stays available per MVP spec.
        self._lockable = (
            self.count_spin,
            self.mark_btn,
            self.clear_btn,
            self.copy_btn,
            self.paste_btn,
        )
        row.addWidget(self.zoom_out_btn)
        row.addWidget(self.zoom_in_btn)
        row.addWidget(self.prev_btn)
        row.addWidget(self.frame_spin)
        row.addWidget(self.next_btn)
        row.addWidget(self.play_btn)
        for w in self._lockable:
            row.addWidget(w)
        row.addWidget(self.fps_spin)
        row.addWidget(self.frame_label)
        row.addWidget(self.cancel_posing_btn)
        row.addWidget(self.blend_btn)
        row.addWidget(self.onion_btn)
        row.addWidget(self.onion_spin)
        row.addStretch()
        root.addLayout(row)

        self._current = 0
        self._frame_count = 24
        self._set_frames: set[int] = set()
        self._pending: set[int] = set()
        self._ease_mode = "global"
        self._block = False

        self._apply_theme_colors()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme_colors)

    def _apply_theme_colors(self) -> None:
        style = f"color: {theme_mod.PLASMA_HEX};"
        self.pending_label.setStyleSheet(style)
        self.range_label.setStyleSheet(style)

    def set_state(
        self,
        frame_count: int,
        current: int,
        set_frames: set[int],
        pending: set[int] | None = None,
        ease_markers: dict[int, float] | None = None,
        ease_mode: str = "global",
        scoped_available: bool = False,
        fps: float = 12.0,
        blend_gaps: bool = True,
    ) -> None:
        self._block = True
        self.fps_spin.setValue(round(fps))
        self.blend_btn.setChecked(blend_gaps)
        self._frame_count = max(1, frame_count)
        self._current = max(0, min(current, self._frame_count - 1))
        self._set_frames = set(set_frames)
        self._pending = set(pending or ())
        self.frame_spin.setRange(0, self._frame_count - 1)
        self.frame_spin.setValue(self._current)
        self.count_spin.setValue(self._frame_count)
        self.bar.set_state(self._frame_count, self._current, self._set_frames, self._pending)
        if self._current in self._pending:
            tag = "  (Posed — pending Solve)"
        elif self._current in self._set_frames:
            tag = "  (Set)"
        else:
            tag = "  (Unset)"
        self.frame_label.setText(f"Frame {self._current} / {self._frame_count - 1}{tag}")

        self._ease_mode = ease_mode
        self.ease_bar.set_frame_count(self._frame_count)
        self.ease_bar.set_markers(ease_markers or {})
        self.ease_bar.set_scoped(ease_mode == "scoped")
        self.ease_global_btn.setChecked(ease_mode == "global")
        self.ease_scoped_btn.setChecked(ease_mode == "scoped")
        self.ease_scoped_btn.setEnabled(scoped_available)

        self._scroll_to_current()
        self._block = False

    def _blend_toggled(self, on: bool) -> None:
        if not self._block:
            self.blend_gaps_toggled.emit(on)

    def _fps_changed(self, value: int) -> None:
        if not self._block:
            self.fps_changed.emit(value)

    def _set_ease_mode(self, mode: str) -> None:
        if mode == self._ease_mode:
            return
        self.ease_mode_toggled.emit(mode)

    def _clear_ease_curve(self) -> None:
        self.ease_bar.set_markers({})
        self.ease_markers_changed.emit({})

    def _sync_ease_scroll(self, value: int) -> None:
        if self._syncing_scroll:
            return
        self._syncing_scroll = True
        self.ease_scroll.horizontalScrollBar().setValue(value)
        self._syncing_scroll = False

    def _sync_bar_scroll(self, value: int) -> None:
        if self._syncing_scroll:
            return
        self._syncing_scroll = True
        self.bar_scroll.horizontalScrollBar().setValue(value)
        self._syncing_scroll = False

    def _scroll_to_current(self) -> None:
        """Keep the current frame visible when scrubbing/playing at a zoom
        level where the whole timeline doesn't fit — without this, a zoomed
        -in long timeline would need manual scrolling to follow playback."""
        x = self.bar.frame_x(self._current)
        half_frame = self.bar.zoom() / 2
        self.bar_scroll.ensureVisible(int(x + half_frame), self.bar.height() // 2, 40, 0)

    def _zoom_by(self, factor: float) -> None:
        self.bar.set_zoom(self.bar.zoom() * factor)
        self.ease_bar.set_zoom(self.bar.zoom())
        self._scroll_to_current()

    def set_locked(self, locked: bool, pending_text: str = "") -> None:
        """Disable everything except the scrub bar and Cancel while a Solve
        start/end pair is pending. The bar stays interactive on purpose —
        scrubbing doesn't touch frame data, and right-click is how the
        pending pose gets finished or canceled."""
        for w in self._lockable:
            w.setEnabled(not locked)
        self.cancel_posing_btn.setEnabled(locked)
        self.pending_label.setText(pending_text)
        self.pending_label.setVisible(locked)

    def current_frame(self) -> int:
        return self._current

    def clear_range_selection(self) -> None:
        self.bar.clear_selection()
        self.range_label.setVisible(False)

    def _on_bar_click(self, frame: int) -> None:
        if frame != self._current:
            self.frame_changed.emit(frame)

    def _prev(self) -> None:
        if self._current > 0:
            self.frame_changed.emit(self._current - 1)

    def _next(self) -> None:
        if self._current < self._frame_count - 1:
            self.frame_changed.emit(self._current + 1)

    def _spin_changed(self, value: int) -> None:
        if self._block:
            return
        if value != self._current:
            self.frame_changed.emit(value)

    def _count_changed(self) -> None:
        if self._block:
            return
        self.frame_count_changed.emit(self.count_spin.value())

    def _play_toggled(self, on: bool) -> None:
        self._playing = on
        self.play_btn.setText("Stop" if on else "Play")
        self.play_toggled.emit(on)

    def _on_range_selected(self, lo: int, hi: int) -> None:
        set_count = sum(1 for f in range(lo, hi + 1) if f in self._set_frames)
        unset_count = (hi - lo + 1) - set_count
        self.range_label.setText(
            f"Frames {lo}–{hi} selected · {set_count} Set / {unset_count} Unset "
            "— press Delete to clear or remove"
        )
        self.range_label.setVisible(True)

    def _on_delete_range_requested(self, lo: int, hi: int) -> None:
        set_count = sum(1 for f in range(lo, hi + 1) if f in self._set_frames)
        box = QMessageBox(self)
        box.setWindowTitle("Delete frames")
        box.setText(
            f"Frames {lo}–{hi} ({hi - lo + 1} frames, {set_count} Set).\n\n"
            "Clear their pose data (they become Unset, timeline length stays "
            "the same), or remove them outright and shift everything after "
            "them left?"
        )
        clear_btn = box.addButton("Clear (Unset)", QMessageBox.AcceptRole)
        remove_btn = box.addButton("Remove && Shift", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is clear_btn:
            self.frames_clear_requested.emit(lo, hi)
        elif clicked is remove_btn:
            self.frames_remove_requested.emit(lo, hi)
