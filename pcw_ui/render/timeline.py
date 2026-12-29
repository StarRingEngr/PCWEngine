"""Render clock and pose timeline (pure Python, no Qt).

The physics core publishes snapshots at ``dt_core`` cadence (20 Hz for ``dt_core=0.05``)
while the renderer runs at display cadence (typically 60 Hz).  Instead of extrapolating a
single "latest frame" once per engine message, every snapshot is appended to a
:class:`PoseTimeline`; the renderer evaluates the entity pose at a continuously advancing
``render_sim_time`` (:class:`RenderClock`).

* positions: cubic Hermite when neighbouring snapshots carry velocity, linear otherwise
* attitudes: shortest-arc quaternion slerp
* gaps longer than one ``dt_core``: hold the last pose and flag ``stale`` (never jump)
* reset / reload / time going backwards: :meth:`PoseTimeline.clear` and re-seed from the
  first snapshot of the new generation

The same evaluated pose drives rocket parts, the 3D attitude rings, engine plume anchors,
ground smoke, camera follow target and picking.  All coordinates here are *render* metres
(X east, Y up, Z south, origin at the launch pad ground point) to keep the module free of
any physical-frame knowledge; the controller converts engine snapshots before pushing.

Floating-origin note (future high-speed / orbital flight): callers may push positions
relative to an arbitrary moving origin as long as they also shift the camera and scene
consistently.  Nothing in this module assumes the origin is the launch pad, so a floating
origin can be added later without touching the interpolation logic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]
Quat = Tuple[float, float, float, float]  # (w, x, y, z)


# ---------------------------------------------------------------------- small vector math
def _v_lerp(a: Vec3, b: Vec3, s: float) -> Vec3:
    return (a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s, a[2] + (b[2] - a[2]) * s)


def _v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _v_finite(v: Sequence[float]) -> bool:
    return len(v) >= 3 and all(isinstance(c, (int, float)) and math.isfinite(float(c)) for c in v[:3])


def _q_norm(q: Sequence[float]) -> Quat:
    if q is None or len(q) < 4:
        return (1.0, 0.0, 0.0, 0.0)
    n = math.sqrt(sum(float(c) * float(c) for c in q[:4]))
    if n <= 1e-15 or not math.isfinite(n):
        return (1.0, 0.0, 0.0, 0.0)
    return (float(q[0]) / n, float(q[1]) / n, float(q[2]) / n, float(q[3]) / n)


def quat_slerp(a: Sequence[float], b: Sequence[float], s: float) -> Quat:
    """Shortest-arc spherical interpolation between unit quaternions."""
    aw, ax, ay, az = _q_norm(a)
    bw, bx, by, bz = _q_norm(b)
    dot = aw * bw + ax * bx + ay * by + az * bz
    if dot < 0.0:
        bw, bx, by, bz = -bw, -bx, -by, -bz
        dot = -dot
    s = max(0.0, min(1.0, float(s)))
    if dot > 0.9995:
        # nearly parallel: normalised linear interpolation is well conditioned
        w = aw + (bw - aw) * s
        x = ax + (bx - ax) * s
        y = ay + (by - ay) * s
        z = az + (bz - az) * s
        return _q_norm((w, x, y, z))
    theta0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta0 * s
    sin0 = math.sin(theta0)
    sin_t = math.sin(theta)
    sin_rem = math.sin(theta0 - theta)
    w = (aw * sin_rem + bw * sin_t) / sin0
    x = (ax * sin_rem + bx * sin_t) / sin0
    y = (ay * sin_rem + by * sin_t) / sin0
    z = (az * sin_rem + bz * sin_t) / sin0
    return _q_norm((w, x, y, z))


def quat_mul(a: Sequence[float], b: Sequence[float]) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def quat_from_rotvec(rv: Sequence[float]) -> Quat:
    """Quaternion for a rotation vector (axis * angle) in radians."""
    angle = math.sqrt(rv[0] * rv[0] + rv[1] * rv[1] + rv[2] * rv[2])
    if angle <= 1e-12:
        return (1.0, 0.0, 0.0, 0.0)
    s = math.sin(angle * 0.5) / angle
    return _q_norm((math.cos(angle * 0.5), rv[0] * s, rv[1] * s, rv[2] * s))


def quat_rotate_vec(q: Sequence[float], v: Sequence[float]) -> Vec3:
    w, x, y, z = _q_norm(q)
    qv = (x, y, z)
    u = (qv[1] * v[2] - qv[2] * v[1], qv[2] * v[0] - qv[0] * v[2], qv[0] * v[1] - qv[1] * v[0])
    uu = (qv[1] * u[2] - qv[2] * u[1], qv[2] * u[0] - qv[0] * u[2], qv[0] * u[1] - qv[1] * u[0])
    return (
        v[0] + 2.0 * (w * u[0] + uu[0]),
        v[1] + 2.0 * (w * u[1] + uu[1]),
        v[2] + 2.0 * (w * u[2] + uu[2]),
    )


# ---------------------------------------------------------------------- snapshots
@dataclass(frozen=True)
class PoseSample:
    sim_time: float
    pos: Vec3
    quat: Quat
    vel: Vec3 = (0.0, 0.0, 0.0)
    ang_vel: Vec3 = (0.0, 0.0, 0.0)
    tick: int = 0

    def valid(self) -> bool:
        return (
            math.isfinite(self.sim_time)
            and _v_finite(self.pos)
            and _v_finite(self.vel)
            and _v_finite(self.ang_vel)
            and all(math.isfinite(float(c)) for c in self.quat)
        )


@dataclass(frozen=True)
class EvaluatedPose:
    sim_time: float
    pos: Vec3
    quat: Quat
    vel: Vec3 = (0.0, 0.0, 0.0)
    stale: bool = False
    extrapolated: bool = False
    tick: int = 0


class PoseTimeline:
    """Ring buffer of recent entity pose snapshots with time-parameterised evaluation."""

    def __init__(self, dt_core: float = 0.05, capacity: int = 8, max_extrapolation: float = 1.0) -> None:
        self.dt_core = float(dt_core) if dt_core and dt_core > 0 else 0.05
        self.capacity = max(4, int(capacity))
        self.max_extrapolation = float(max_extrapolation)  # in units of dt_core
        self._samples: List[PoseSample] = []
        self._generation = 0

    # ------------------------------------------------------------------ state
    def clear(self) -> None:
        self._samples.clear()
        self._generation += 1

    def __len__(self) -> int:
        return len(self._samples)

    @property
    def empty(self) -> bool:
        return not self._samples

    @property
    def latest(self) -> Optional[PoseSample]:
        return self._samples[-1] if self._samples else None

    @property
    def earliest(self) -> Optional[PoseSample]:
        return self._samples[0] if self._samples else None

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def latest_time(self) -> Optional[float]:
        return self._samples[-1].sim_time if self._samples else None

    def samples(self) -> List[PoseSample]:
        return list(self._samples)

    # ------------------------------------------------------------------ ingest
    def push(self, sample: PoseSample) -> None:
        if not sample.valid():
            return
        last = self._samples[-1] if self._samples else None
        if last is not None:
            if sample.sim_time < last.sim_time - 1e-9:
                # time wrapped backwards (reset / reload): restart the timeline cleanly
                self._samples.clear()
                self._generation += 1
            elif abs(sample.sim_time - last.sim_time) <= 1e-9:
                self._samples[-1] = sample
                return
        self._samples.append(sample)
        if len(self._samples) > self.capacity:
            del self._samples[: len(self._samples) - self.capacity]

    # ------------------------------------------------------------------ evaluate
    def evaluate(self, t_sim: float) -> Optional[EvaluatedPose]:
        n = len(self._samples)
        if n == 0:
            return None
        t = float(t_sim)
        if not math.isfinite(t):
            t = self._samples[-1].sim_time
        first = self._samples[0]
        last = self._samples[-1]
        if n == 1 or t <= first.sim_time:
            if t <= first.sim_time and n > 1:
                # before the oldest kept sample: hold the oldest (no extrapolation backwards)
                return EvaluatedPose(first.sim_time, first.pos, first.quat, first.vel, False, False, first.tick)
            if t > last.sim_time:
                return self._extrapolate(last, t)
            return EvaluatedPose(first.sim_time, first.pos, first.quat, first.vel, False, False, first.tick)
        if t <= last.sim_time:
            # locate bracket. samples are small (<= capacity), linear scan is fine.
            for i in range(n - 1):
                a = self._samples[i]
                b = self._samples[i + 1]
                if a.sim_time <= t <= b.sim_time:
                    dt = b.sim_time - a.sim_time
                    s = 0.0 if dt <= 1e-12 else (t - a.sim_time) / dt
                    if dt > 1e-12:
                        # Hermite with velocity when both endpoints carry it, else linear
                        h00 = 2 * s * s * s - 3 * s * s + 1
                        h10 = s * s * s - 2 * s * s + s
                        h01 = -2 * s * s * s + 3 * s * s
                        h11 = s * s * s - s * s
                        pos = (
                            h00 * a.pos[0] + h10 * dt * a.vel[0] + h01 * b.pos[0] + h11 * dt * b.vel[0],
                            h00 * a.pos[1] + h10 * dt * a.vel[1] + h01 * b.pos[1] + h11 * dt * b.vel[1],
                            h00 * a.pos[2] + h10 * dt * a.vel[2] + h01 * b.pos[2] + h11 * dt * b.vel[2],
                        )
                        quat = quat_slerp(a.quat, b.quat, s)
                        vel = _v_lerp(a.vel, b.vel, s)
                    else:
                        pos, quat, vel = a.pos, a.quat, a.vel
                    tick = a.tick if s < 0.5 else b.tick
                    return EvaluatedPose(t, pos, quat, vel, False, False, tick)
            return EvaluatedPose(last.sim_time, last.pos, last.quat, last.vel, False, False, last.tick)
        return self._extrapolate(last, t)

    def _extrapolate(self, last: PoseSample, t: float) -> EvaluatedPose:
        gap = t - last.sim_time
        if gap <= self.max_extrapolation * self.dt_core + 1e-9:
            pos = _v_add(last.pos, _v_scale(last.vel, gap))
            dq = quat_from_rotvec(_v_scale(last.ang_vel, gap))
            quat = _q_norm(quat_mul(dq, last.quat))
            return EvaluatedPose(t, pos, quat, last.vel, False, gap > 1e-9, last.tick)
        # gap too large: hold the last pose (stale) instead of jumping or extrapolating away
        return EvaluatedPose(last.sim_time, last.pos, last.quat, last.vel, True, False, last.tick)


class RenderClock:
    """Advances ``render_sim_time`` at wall-clock * time_scale, independent of frame rate."""

    def __init__(self, dt_core: float = 0.05) -> None:
        self.dt_core = float(dt_core) if dt_core and dt_core > 0 else 0.05
        self.render_time = 0.0
        self.paused = False
        self.time_scale = 1.0
        self._seeded = False

    def seed(self, sim_time: float) -> None:
        self.render_time = float(sim_time)
        self._seeded = True

    def advance(self, wall_dt: float, time_scale: Optional[float] = None, paused: Optional[bool] = None) -> float:
        if time_scale is not None:
            self.time_scale = float(time_scale)
        if paused is not None:
            self.paused = bool(paused)
        if self.paused:
            return self.render_time
        dt = float(wall_dt)
        if not math.isfinite(dt) or dt <= 0.0:
            return self.render_time
        # clamp absurd frame hitches so a stalled tab cannot fast-forward the timeline
        dt = min(dt, 0.25)
        self.render_time += dt * self.time_scale
        return self.render_time

    def clamp_to(self, timeline: PoseTimeline) -> float:
        """Keep render time inside the timeline window (snap on first seed / long gap)."""
        latest = timeline.latest_time
        if latest is None:
            return self.render_time
        earliest = timeline.earliest.sim_time  # type: ignore[union-attr]
        if not self._seeded:
            self.seed(latest)
            return self.render_time
        if self.render_time > latest + self.dt_core * 1.05:
            # stalled consumer: snap to newest snapshot rather than extrapolating forever
            self.render_time = latest
        elif self.render_time < earliest - 1e-9:
            self.render_time = earliest
            self._seeded = True
        return self.render_time