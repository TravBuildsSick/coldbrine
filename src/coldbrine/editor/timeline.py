"""Timeline widget for Animate mode, laid out like a video/motion editor
(SVGator-style): a seconds ruler across the top with a draggable playhead,
and one track row per visible rig showing its keyframes as diamonds, joined
by a bar wherever the frames between them are in-betweened.

Solve is triggered by right-clicking two set frames on the bar (see
TimelineBar.frame_right_clicked / EditorWindow._on_timeline_right_click) —
not by a dedicated button. While a Solve start/end pair is pending, the rest
of the UI is locked (see TimelineWidget.set_locked); the bar itself stays
interactive so the user can still scrub and right-click to finish or cancel.

Everything user-facing here is time (m:ss.cc), but the model stays keyed by
whole frames: the conversion happens only at this UI boundary (see
seconds_to_frame / format_time), so any time the user enters or scrubs to
snaps to a real frame.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF, QValidator
from .. import theme as theme_mod
from ..project.settings import get_timeline_advanced, set_timeline_advanced
from ..theme import (
    ABYSS, ACID, HAIRLINE, ION, PANEL, PLASMA, RAISED, SMOKE, TEXT, TEXT_MUTED,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

MIN_PX_PER_FRAME = 2.0
MAX_PX_PER_FRAME = 160.0
DEFAULT_PX_PER_FRAME = 16.0
RULER_H = 26.0
TRACK_H = 22.0
HEADER_W = 128
# Candidate spacings between labelled ruler ticks, in seconds; the ruler
# uses the finest one that lands on whole frames at the current fps and
# leaves room for its label at the current zoom.
RULER_STEPS = (0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0)
RULER_MIN_PX = 64.0
MINOR_TICK_MIN_PX = 4.0  # below this, per-frame ticks would smear together
FRAME_PANEL_MIN_PX = 5.0  # likewise for the faint per-frame panels in tracks


def seconds_to_frame(seconds: float, fps: float) -> int:
    return round(seconds * max(1.0, fps))


def frame_to_seconds(frame: int, fps: float) -> float:
    return frame / max(1.0, fps)


def _clock(seconds: float) -> str:
    cs = round(seconds * 100)
    minutes, cs = divmod(cs, 6000)
    return f"{minutes}:{cs // 100:02d}.{cs % 100:02d}"


def format_time(frame: int, fps: float) -> str:
    """The one display format for timeline times: m:ss.cc, e.g. "0:01.50".
    Hundredths keep every frame distinct up to 100 fps (fps_spin tops out at 60)."""
    return _clock(frame_to_seconds(frame, fps))


def format_span(lo: int, hi: int, fps: float) -> str:
    return format_time(lo, fps) if lo == hi else f"{format_time(lo, fps)}–{format_time(hi, fps)}"


_TIME_RE = re.compile(r"\s*(?:(\d+):)?(\d*)(?:\.(\d{0,2}))?\s*s?\s*")


def parse_time(text: str) -> float | None:
    """Seconds from "m:ss.cc" or plain seconds ("1.5", "1.5s")."""
    m = _TIME_RE.fullmatch(text)
    if not m or not (m.group(1) or m.group(2) or m.group(3)):
        return None
    minutes = int(m.group(1) or 0)
    whole = int(m.group(2) or 0)
    frac = int((m.group(3) or "0").ljust(2, "0"))
    return minutes * 60 + whole + frac / 100


class TimeSpin(QDoubleSpinBox):
    """A seconds spinbox that reads and writes m:ss.cc, like the rest of the timeline."""

    def __init__(self, prefix: str = "") -> None:
        super().__init__()
        self.setDecimals(2)
        self.setPrefix(prefix)
        self.setKeyboardTracking(False)
        self.setMaximum(24 * 3600)

    def textFromValue(self, value: float) -> str:
        return _clock(value)

    def valueFromText(self, text: str) -> float:
        value = parse_time(text.removeprefix(self.prefix()))
        return self.value() if value is None else value

    def validate(self, text: str, pos: int):
        body = text.removeprefix(self.prefix())
        if not _TIME_RE.fullmatch(body):
            return QValidator.State.Invalid, text, pos
        value = parse_time(body)
        ok = value is not None and self.minimum() <= value <= self.maximum()
        return (QValidator.State.Acceptable if ok else QValidator.State.Intermediate), text, pos


@dataclass
class Track:
    """One timeline row: a rig's name and the frames it has keys on."""
    name: str
    keys: set[int] = field(default_factory=set)
    active: bool = False


class TimelineBar(QWidget):
    """Ruler + tracks, video-editor style.

    Click or drag anywhere (ruler or tracks) to scrub: the playhead follows
    the pointer frame by frame while the button is held, like a video seek
    bar. Left/Right step one frame, Home/End jump to the ends, Ctrl+wheel
    zooms. Shift-click selects a range (Delete clears/removes it).
    Right-click opens the Solve start/end menu (built by EditorWindow) —
    always enabled, even while the rest of the timeline is locked for a
    pending Solve.

    Each frame is a fixed pixel width (`_px_per_frame`, see set_zoom), so the
    bar can grow wider than its visible area and sit inside a horizontal
    QScrollArea (see TimelineWidget). Frames stay visible as faint panels in
    every track and as minor ticks on the ruler.
    """

    frame_clicked = Signal(int)
    frame_right_clicked = Signal(int, QPoint)
    range_selected = Signal(int, int)
    delete_range_requested = Signal(int, int)
    zoom_requested = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self._frame_count = 24
        self._current = 0
        self._tracks: list[Track] = [Track("Scene")]
        self._pending: set[int] = set()  # transient Solve start (Posed)
        self._px_per_frame = DEFAULT_PX_PER_FRAME
        self._fps = 12.0
        self._blend = True
        # Range selection: plain click sets the anchor; shift-click sorts
        # (anchor, clicked) into an inclusive (lo, hi) selection, used by
        # Delete/Backspace to request a multi-frame delete.
        self._range_anchor: int | None = None
        self._selected_range: tuple[int, int] | None = None
        self._scrubbing = False
        self._apply_size()

    def selected_range(self) -> tuple[int, int] | None:
        return self._selected_range

    def clear_selection(self) -> None:
        self._range_anchor = None
        self._selected_range = None
        self.update()

    def content_height(self) -> int:
        return int(RULER_H + TRACK_H * len(self._tracks))

    def _apply_size(self) -> None:
        self.setFixedSize(max(1, int(self._frame_count * self._px_per_frame)), self.content_height())

    def set_zoom(self, px_per_frame: float) -> None:
        self._px_per_frame = max(MIN_PX_PER_FRAME, min(MAX_PX_PER_FRAME, px_per_frame))
        self._apply_size()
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
        tracks: list[Track],
        pending: set[int] | None = None,
        fps: float = 12.0,
        blend: bool = True,
    ) -> None:
        self._fps = fps
        self._blend = blend
        self._frame_count = max(1, frame_count)
        self._current = max(0, min(current, self._frame_count - 1))
        self._tracks = list(tracks) or [Track("Scene")]
        self._pending = set(pending or ())
        self._apply_size()
        self.update()

    def _frame_at(self, x: float) -> int:
        return max(0, min(int(x / self._px_per_frame), self._frame_count - 1))

    def _center_x(self, frame: int) -> float:
        return (frame + 0.5) * self._px_per_frame

    def _label_interval(self) -> int:
        """Frames between labelled ruler ticks."""
        fps = max(1.0, self._fps)
        min_frames = RULER_MIN_PX / self._px_per_frame
        if min_frames <= 1:
            return 1
        for step in RULER_STEPS:
            frames = step * fps
            if abs(frames - round(frames)) < 1e-6 and frames >= min_frames:
                return round(frames)
        return max(1, -int(-min_frames // 1))  # fractional fps: every Nth frame

    def _ruler_label(self, frame: int) -> str:
        # SVGator-style: "1s", "1.5s" — the exact m:ss.cc is on the playhead.
        return f"{round(frame_to_seconds(frame, self._fps), 2):g}s"

    # -- painting ------------------------------------------------------------

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, ABYSS)
        visible = event.rect()
        lo = max(0, self._frame_at(visible.left()) - 1)
        hi = min(self._frame_count - 1, self._frame_at(visible.right()) + 1)
        self._paint_tracks(p, w, lo, hi)
        if self._selected_range is not None:
            a, b = self._selected_range
            overlay = QColor(PLASMA)
            overlay.setAlpha(60)
            p.fillRect(QRectF(self.frame_x(a), RULER_H, (b - a + 1) * self._px_per_frame, h - RULER_H), overlay)
        self._paint_ruler(p, w, lo, hi)
        self._paint_playhead(p, h)
        p.end()

    def _paint_tracks(self, p: QPainter, w: int, lo: int, hi: int) -> None:
        cell = self._px_per_frame
        for row, track in enumerate(self._tracks):
            top = RULER_H + row * TRACK_H
            # One solid strip per track, with a thin line marking each frame.
            strip = QPainterPath()
            strip.addRoundedRect(QRectF(0.5, top + 2, w - 1, TRACK_H - 5), 4, 4)
            p.fillPath(strip, PANEL if track.active else HAIRLINE)
            if cell >= FRAME_PANEL_MIN_PX:
                divider = QColor(ABYSS)
                divider.setAlpha(110)
                p.setPen(QPen(divider))
                for f in range(max(lo, 1), hi + 1):
                    p.drawLine(QPointF(f * cell, top + 4), QPointF(f * cell, top + TRACK_H - 5))
            mid = top + TRACK_H / 2 - 0.5
            keys = sorted(track.keys)
            # The bar between two keys: solid when the frames between them
            # are in-betweened (Blend gaps on), faint when they just hold.
            bar = QColor(ACID)
            bar.setAlpha(150 if self._blend else 60)
            pen = QPen(bar)
            pen.setWidthF(3.0 if self._blend else 1.5)
            p.setPen(pen)
            for a, b in zip(keys, keys[1:]):
                if b >= lo and a <= hi:
                    p.drawLine(QPointF(self._center_x(a), mid), QPointF(self._center_x(b), mid))
            size = max(3.0, min(6.0, cell * 0.45))
            for f in keys:
                if lo <= f <= hi:
                    self._diamond(p, self._center_x(f), mid, size, ION if f in self._pending else ACID,
                                  dashed=f in self._pending)

    def _diamond(self, p: QPainter, x: float, y: float, r: float, color: QColor, dashed: bool = False) -> None:
        poly = QPolygonF([QPointF(x, y - r), QPointF(x + r, y), QPointF(x, y + r), QPointF(x - r, y)])
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        p.fillPath(path, QColor(color))
        pen = QPen(TEXT if dashed else ABYSS)
        pen.setWidthF(1.2)
        if dashed:
            # Non-color cue for "Posed / pending Solve", so ION-vs-ACID isn't
            # carried by hue alone.
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _paint_ruler(self, p: QPainter, w: int, lo: int, hi: int) -> None:
        cell = self._px_per_frame
        p.fillRect(QRectF(0, 0, w, RULER_H), RAISED)
        p.setPen(QPen(HAIRLINE))
        p.drawLine(QPointF(0, RULER_H - 0.5), QPointF(w, RULER_H - 0.5))
        font = p.font()
        font.setPixelSize(10)
        p.setFont(font)
        every = self._label_interval()
        minor = 1 if cell >= MINOR_TICK_MIN_PX else max(1, every // 5)
        for f in range(lo - lo % minor, hi + 1, minor):
            if f % every == 0:
                continue
            x = f * cell
            p.setPen(QPen(SMOKE))
            p.drawLine(QPointF(x, RULER_H - 5), QPointF(x, RULER_H - 1))
        p.setPen(QPen(TEXT_MUTED))
        for f in range(lo - lo % every, hi + 1, every):
            x = f * cell
            p.drawLine(QPointF(x, RULER_H - 10), QPointF(x, RULER_H - 1))
            p.drawText(QRectF(x + 3, 2, RULER_MIN_PX * 2, RULER_H - 12),
                       Qt.AlignLeft | Qt.AlignVCenter, self._ruler_label(f))

    def _paint_playhead(self, p: QPainter, h: int) -> None:
        """A handle on the ruler and a line down through every track, like a
        video editor's playhead. It sits at the current frame's center."""
        x = self._center_x(self._current)
        line = QPen(PLASMA)
        line.setWidthF(1.5)
        p.setPen(line)
        p.drawLine(QPointF(x, RULER_H - 8), QPointF(x, h))
        hw = 5.5
        handle = QPolygonF([
            QPointF(x - hw, RULER_H - 17), QPointF(x + hw, RULER_H - 17),
            QPointF(x + hw, RULER_H - 9), QPointF(x, RULER_H - 3), QPointF(x - hw, RULER_H - 9),
        ])
        path = QPainterPath()
        path.addPolygon(handle)
        path.closeSubpath()
        p.fillPath(path, QColor(PLASMA))

    # -- input ---------------------------------------------------------------

    def mousePressEvent(self, event) -> None:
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
        self._scrubbing = True
        self.update()
        self.frame_clicked.emit(frame)

    def mouseMoveEvent(self, event) -> None:
        if not self._scrubbing:
            return
        frame = self._frame_at(event.position().x())
        if frame != self._current:
            self.frame_clicked.emit(frame)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._scrubbing = False

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step is not None or event.key() in (Qt.Key_Home, Qt.Key_End):
            if step is not None:
                frame = self._current + step
            else:
                frame = 0 if event.key() == Qt.Key_Home else self._frame_count - 1
            frame = max(0, min(frame, self._frame_count - 1))
            if frame != self._current:
                self.frame_clicked.emit(frame)
            event.accept()
            return
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self._selected_range is not None:
            lo, hi = self._selected_range
            self.delete_range_requested.emit(lo, hi)
            event.accept()
            return
        super().keyPressEvent(event)


class TrackHeader(QWidget):
    """The fixed name column left of the scrolling tracks: the playhead's
    time in the ruler row, then one rig name per track row."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedWidth(HEADER_W)
        self._time = _clock(0)
        self._tracks: list[Track] = [Track("Scene")]

    def set_state(self, time_text: str, tracks: list[Track]) -> None:
        self._time = time_text
        self._tracks = list(tracks) or [Track("Scene")]
        self.setFixedHeight(int(RULER_H + TRACK_H * len(self._tracks)))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        w = self.width()
        p.fillRect(QRectF(0, 0, w, RULER_H), RAISED)
        font = p.font()
        font.setBold(True)
        p.setFont(font)
        p.setPen(QPen(PLASMA))
        p.drawText(QRectF(8, 0, w - 12, RULER_H), Qt.AlignLeft | Qt.AlignVCenter, self._time)
        for row, track in enumerate(self._tracks):
            top = RULER_H + row * TRACK_H
            p.fillRect(QRectF(0, top, w, TRACK_H - 1), RAISED if track.active else PANEL)
            if track.active:
                p.fillRect(QRectF(0, top, 3, TRACK_H - 1), PLASMA)
            font.setBold(track.active)
            p.setFont(font)
            p.setPen(QPen(TEXT if track.active else TEXT_MUTED))
            name = p.fontMetrics().elidedText(track.name, Qt.ElideRight, w - 16)
            p.drawText(QRectF(10, top, w - 14, TRACK_H - 1), Qt.AlignLeft | Qt.AlignVCenter, name)
        p.end()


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
    onion_mode_changed = Signal(str)
    ease_mode_toggled = Signal(str)  # "global" or "scoped"
    ease_markers_changed = Signal(object)  # dict[int, float] — see EaseCurveBar.markers_changed

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._playing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        self.bar = TimelineBar()
        self.bar.zoom_requested.connect(self._zoom_by)
        self.bar.frame_clicked.connect(self._on_bar_click)
        self.bar.frame_right_clicked.connect(self.frame_right_clicked.emit)
        self.bar.range_selected.connect(self._on_range_selected)
        self.bar.delete_range_requested.connect(self._on_delete_range_requested)
        self.bar_scroll = QScrollArea()
        self.bar_scroll.setWidget(self.bar)
        self.bar_scroll.setWidgetResizable(False)
        self.bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bar_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.header = TrackHeader()
        tracks_row = QHBoxLayout()
        tracks_row.setSpacing(0)
        tracks_row.addWidget(self.header, 0, Qt.AlignTop)
        tracks_row.addWidget(self.bar_scroll, 1, Qt.AlignTop)
        self._tracks_row = tracks_row  # added below the transport row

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
        # Advanced (Tracks): per-rig rows plus the pacing curve. Off by
        # default so a simple animation is just one timeline bar.
        self.advanced_box = QWidget()
        advanced = QVBoxLayout(self.advanced_box)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.setSpacing(4)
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
        advanced.addLayout(ease_row)
        ease_strip = QHBoxLayout()
        ease_strip.setSpacing(0)
        ease_label = QLabel("Pacing")
        ease_label.setFixedWidth(HEADER_W)
        ease_label.setIndent(10)
        ease_strip.addWidget(ease_label)

        self.ease_bar = EaseCurveBar()
        self.ease_bar.markers_changed.connect(self.ease_markers_changed.emit)
        self.ease_scroll = QScrollArea()
        self.ease_scroll.setWidget(self.ease_bar)
        self.ease_scroll.setWidgetResizable(False)
        self.ease_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.ease_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ease_scroll.setFixedHeight(54)
        self.ease_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        ease_strip.addWidget(self.ease_scroll, 1)
        advanced.addLayout(ease_strip)
        root.addWidget(self.advanced_box)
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
        self.frame_label = QLabel("0:00.00 / 0:02.00")
        # Playhead time. Snaps to the nearest whole frame; keyboard tracking
        # is off so typing "1.5" doesn't seek to 1s on the way.
        self.time_spin = TimeSpin()
        self.time_spin.setToolTip("Playhead time. Snaps to the nearest frame.")
        self.time_spin.valueChanged.connect(self._spin_changed)
        self.length_spin = TimeSpin("len ")
        self.length_spin.setToolTip(
            "Timeline length in seconds, rounded to whole frames. Applies when "
            "you finish typing (Enter/Tab/click away), not on every keystroke — "
            "typing \"5\" over a shorter length used to briefly commit a partial "
            "value first and delete everything past it."
        )
        self.length_spin.editingFinished.connect(self._count_changed)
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
            "Show faint ghosts of other keyframes — magenta behind, teal ahead — "
            "to preview motion while posing. Pick which ones with the box beside it."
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
        self.onion_spin.setToolTip("How many ghost frames to show (on each side, for Keys).")
        self.onion_spin.valueChanged.connect(self.onion_range_changed.emit)
        self.onion_mode_box = QComboBox()
        self.onion_mode_box.addItem("Keys", "keys")
        self.onion_mode_box.addItem("Last solved", "solved")
        self.onion_mode_box.setToolTip(
            "Keys: ghost the previous and next keyframes you posed yourself.\n"
            "Last solved: ghost the last frame(s) a Solve generated before this one."
        )
        self.onion_mode_box.currentIndexChanged.connect(
            lambda _i: self.onion_mode_changed.emit(self.onion_mode_box.currentData()))
        self.tracks_btn = QPushButton("Tracks ▸")
        self.tracks_btn.setCheckable(True)
        self.tracks_btn.setToolTip("Advanced: a row per rig, plus the pacing (ease) curve Solve uses.")
        self.tracks_btn.toggled.connect(self._set_advanced)

        # Only controls that mutate frame *data* lock during a pending Solve.
        # Scrubbing (prev/next/spin/bar/play) stays available per MVP spec.
        self._lockable = (
            self.length_spin,
            self.mark_btn,
            self.clear_btn,
            self.copy_btn,
            self.paste_btn,
        )
        row.addWidget(self.zoom_out_btn)
        row.addWidget(self.zoom_in_btn)
        row.addWidget(self.prev_btn)
        row.addWidget(self.time_spin)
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
        row.addWidget(self.onion_mode_box)
        row.addWidget(self.tracks_btn)
        row.addStretch()
        # Transport/controls on top, then the ruler + tracks — the way video
        # and motion editors stack them.
        root.insertLayout(0, row)
        root.insertLayout(1, self._tracks_row)
        root.addStretch(1)

        self._current = 0
        self._frame_count = 24
        self._fps = 12.0
        self._set_frames: set[int] = set()
        self._pending: set[int] = set()
        self._ease_mode = "global"
        self._block = False

        self._tracks: list[Track] = []
        self._advanced = get_timeline_advanced()
        self.tracks_btn.setChecked(self._advanced)
        self._set_advanced(self._advanced)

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
        tracks: list[Track] | None = None,
    ) -> None:
        """`set_frames` is every frame Set on any visible rig; `tracks` breaks
        that down per rig for display (defaults to a single "Scene" row)."""
        self._block = True
        self.fps_spin.setValue(round(fps))
        self.blend_btn.setChecked(blend_gaps)
        self._fps = fps
        self._frame_count = max(1, frame_count)
        self._current = max(0, min(current, self._frame_count - 1))
        self._set_frames = set(set_frames)
        self._pending = set(pending or ())
        step = frame_to_seconds(1, fps)
        self.time_spin.setRange(0.0, frame_to_seconds(self._frame_count - 1, fps))
        self.time_spin.setSingleStep(step)
        self.time_spin.setValue(frame_to_seconds(self._current, fps))
        self.length_spin.setRange(frame_to_seconds(2, fps), frame_to_seconds(600, fps))
        self.length_spin.setSingleStep(step)
        self.length_spin.setValue(frame_to_seconds(self._frame_count, fps))
        self._tracks = tracks or []
        if self._advanced and self._tracks:
            tracks = self._tracks
        else:
            tracks = [Track("Timeline", set(self._set_frames), True)]
        self.bar.set_state(self._frame_count, self._current, tracks, self._pending, fps, blend_gaps)
        self.header.set_state(format_time(self._current, fps), tracks)
        # Height follows the number of tracks; the horizontal scrollbar sits under them.
        self.bar_scroll.setFixedHeight(self.bar.content_height()
                                       + self.bar_scroll.horizontalScrollBar().sizeHint().height())
        if self._current in self._pending:
            tag = "  (Posed — pending Solve)"
        elif self._current in self._set_frames:
            tag = "  (Set)"
        else:
            tag = "  (Unset)"
        self.frame_label.setText(
            f"{format_time(self._current, fps)} / {format_time(self._frame_count, fps)}{tag}"
        )

        self._ease_mode = ease_mode
        self.ease_bar.set_frame_count(self._frame_count)
        self.ease_bar.set_markers(ease_markers or {})
        self.ease_bar.set_scoped(ease_mode == "scoped")
        self.ease_global_btn.setChecked(ease_mode == "global")
        self.ease_scoped_btn.setChecked(ease_mode == "scoped")
        self.ease_scoped_btn.setEnabled(scoped_available)

        self._scroll_to_current()
        self._block = False

    def _set_advanced(self, on: bool) -> None:
        self._advanced = on
        set_timeline_advanced(on)
        self.tracks_btn.setText("Tracks ▾" if on else "Tracks ▸")
        self.advanced_box.setVisible(on)
        if not self._block:
            self.set_state(self._frame_count, self._current, self._set_frames, self._pending,
                           dict(self.ease_bar._markers), self._ease_mode, self.ease_scoped_btn.isEnabled(),
                           self._fps, self.blend_btn.isChecked(), self._tracks)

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

    def _spin_changed(self, seconds: float) -> None:
        if self._block:
            return
        frame = max(0, min(seconds_to_frame(seconds, self._fps), self._frame_count - 1))
        if frame != self._current:
            self.frame_changed.emit(frame)
        else:
            # Snapped back onto the current frame: show its exact time again.
            self._block = True
            self.time_spin.setValue(frame_to_seconds(frame, self._fps))
            self._block = False

    def _count_changed(self) -> None:
        if self._block:
            return
        self.frame_count_changed.emit(seconds_to_frame(self.length_spin.value(), self._fps))

    def _play_toggled(self, on: bool) -> None:
        self._playing = on
        self.play_btn.setText("Stop" if on else "Play")
        self.play_toggled.emit(on)

    def _on_range_selected(self, lo: int, hi: int) -> None:
        set_count = sum(1 for f in range(lo, hi + 1) if f in self._set_frames)
        unset_count = (hi - lo + 1) - set_count
        self.range_label.setText(
            f"{format_span(lo, hi, self._fps)} selected · {set_count} Set / {unset_count} Unset "
            "— press Delete to clear or remove"
        )
        self.range_label.setVisible(True)

    def _on_delete_range_requested(self, lo: int, hi: int) -> None:
        set_count = sum(1 for f in range(lo, hi + 1) if f in self._set_frames)
        box = QMessageBox(self)
        box.setWindowTitle("Delete range")
        box.setText(
            f"{format_span(lo, hi, self._fps)} ({format_time(hi - lo + 1, self._fps)}, {set_count} Set).\n\n"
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
