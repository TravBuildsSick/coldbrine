"""A small Kdenlive-style keyframed value curve, used to reshape Solve's
pacing instead of always stepping linearly from A to B.

Deliberately named EaseCurve rather than EasingCurve — Qt has its own
QEasingCurve (used elsewhere for UI animation easing) and the two aren't
related; a near-identical name would just invite confusion between them.

A curve is nothing more than a handful of (frame, value) markers, value in
0..100, with the value ramping linearly between consecutive markers and
holding flat before the first / after the last. That's the whole model —
there's no per-marker easing shape (bezier handles, ease-in/out per segment,
etc.); the user places markers wherever the ramp needs to bend, same as
dragging a keyframe on Kdenlive's effect timeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EaseCurve:
    # frame -> value (0..100). A plain dict is fine; sorting happens on read.
    markers: dict[int, float] = field(default_factory=dict)

    def add_marker(self, frame: int, value: float) -> None:
        self.markers[int(frame)] = max(0.0, min(100.0, float(value)))

    def move_marker(self, old_frame: int, new_frame: int, value: float | None = None) -> None:
        if old_frame not in self.markers:
            return
        v = self.markers.pop(old_frame) if value is None else max(0.0, min(100.0, float(value)))
        self.markers[int(new_frame)] = v

    def remove_marker(self, frame: int) -> None:
        self.markers.pop(frame, None)

    def clear(self) -> None:
        self.markers.clear()

    def value_at(self, frame: int) -> float | None:
        """Linear-interpolated value at `frame`, clamped flat past either
        end. None if there are no markers at all — nothing to sample."""
        if not self.markers:
            return None
        frames = sorted(self.markers)
        if frame <= frames[0]:
            return self.markers[frames[0]]
        if frame >= frames[-1]:
            return self.markers[frames[-1]]
        for f1, f2 in zip(frames, frames[1:]):
            if f1 <= frame <= f2:
                if f2 == f1:
                    return self.markers[f1]
                v1, v2 = self.markers[f1], self.markers[f2]
                t = (frame - f1) / (f2 - f1)
                return v1 + (v2 - v1) * t
        return self.markers[frames[-1]]  # unreachable, kept for safety

    def progress_at(self, frame_a: int, frame_b: int, frame: int) -> float:
        """Eased 0..1 progress for `frame` within [frame_a, frame_b], derived
        by sampling this curve's own values at those three points and
        remapping. Falls back to plain linear progress whenever there isn't
        enough curve to derive one — no markers, or a flat curve across this
        span — so callers never need to check marker count themselves."""
        n_steps = frame_b - frame_a
        linear = (frame - frame_a) / n_steps if n_steps else 0.0
        va, vb, vf = self.value_at(frame_a), self.value_at(frame_b), self.value_at(frame)
        if va is None or vb is None or vf is None or va == vb:
            return linear
        t = (vf - va) / (vb - va)
        return max(0.0, min(1.0, t))

    def to_dict(self) -> dict:
        return {"markers": {str(f): v for f, v in self.markers.items()}}

    @classmethod
    def from_dict(cls, data: dict | None) -> "EaseCurve":
        curve = cls()
        for key, value in (data or {}).get("markers", {}).items():
            try:
                curve.markers[int(key)] = float(value)
            except (TypeError, ValueError):
                continue
        return curve
