"""OrbitCamera v3 — dual-mode render camera (pure Python, no Qt).

Two well-separated modes:

``locked`` (flight app)
    The craft is the *fixed render frame*: the rocket node sits at ``anchor`` (the render
    origin) and the whole environment is shifted by ``-craft_pos`` every frame.  The camera
    target is the constant ``locked_target = anchor``; the camera orbit vector only changes
    through explicit user input (right/left drag = orbit, wheel = zoom).  There is **no pan,
    no focus lift, no follow filter, no dynamic pitch floor, no ground push-off, no shake**.
    Because the target is fixed in render space, the projected craft centre is exactly the
    camera look-at point for every frame (0 px drift by construction).

``free`` (design app)
    Studio camera orbiting a static vehicle: orbit / pan / zoom / focus, optional focus lift
    for framing, pitch clamped to [-5, 84] deg and camera kept above the studio floor.

Conventions: +Y up, +X east, -Z north, metre units, yaw about +Y (0 = looking from +Z),
pitch = elevation of the camera above the target.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]

HERO_YAW_DEG = 32.0
HERO_PITCH_DEG = 10.5
DEFAULT_FOV_DEG = 42.0

PITCH_MIN = -5.0
PITCH_MAX = 84.0
DIST_MIN = 1.9
DIST_MAX = 900.0
GROUND_MARGIN_M = 0.45

# locked (flight) limits: fixed safe floor at horizon level, generous headroom
LOCKED_PITCH_MIN = 0.0
LOCKED_PITCH_MAX = 85.0

ORBIT_EASE_RATE = 12.0
FOCUS_LIFT_RATE = 5.0
FOCUS_LIFT_MAX_M = 8.0
ZOOM_STEP = 0.12
PAN_SCALE = 1.0

NEAR_DEPTH_EPS = 0.05


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _norm(v: Sequence[float]) -> Vec3:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        return (0.0, 0.0, 0.0)
    return (x / n, y / n, z / n)


def _cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def _add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Sequence[float], k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


@dataclass
class CameraPose:
    position: Vec3
    forward: Vec3
    right: Vec3
    up: Vec3
    fov_deg: float
    near: float = 0.1
    far: float = 2000.0


@dataclass
class OrbitCamera:
    width: int = 1600
    height: int = 1000
    fov_deg: float = DEFAULT_FOV_DEG
    mode: str = "free"  # "free" | "locked"

    # --- scene metrics (render frame of the initial layout)
    bounds_min: Vec3 = (-1.5, -5.4, -1.5)
    bounds_max: Vec3 = (1.5, 5.4, 1.5)
    center_y: float = 0.0
    ground_y: float = -5.4
    scene_radius: float = 6.0
    margins: Dict[str, float] = field(default_factory=dict)

    # --- user-controlled orbit state (current / target)
    yaw: float = HERO_YAW_DEG
    pitch: float = HERO_PITCH_DEG
    dist: float = 22.0
    tgt_yaw: float = HERO_YAW_DEG
    tgt_pitch: float = HERO_PITCH_DEG
    tgt_dist: float = 22.0

    # --- target state
    follow: bool = True
    cur_target: Vec3 = (0.0, 0.0, 0.0)
    locked_target: Vec3 = (0.0, 0.0, 0.0)
    tgt_local_offset: Vec3 = (0.0, 0.0, 0.0)
    tgt_pan_world: Vec3 = (0.0, 0.0, 0.0)
    focus_lift: float = 0.0
    tgt_focus_lift: float = 0.0
    world_frozen_target: Vec3 = (0.0, 0.0, 0.0)

    # --- misc
    shake_enabled: bool = False
    _shake_t: float = 0.0

    # ------------------------------------------------------------------ setup
    def configure(
        self,
        scene: Any,
        width: int,
        height: int,
        margins: Optional[Dict[str, float]] = None,
        *,
        mode: str = "free",
        anchor: Optional[Sequence[float]] = None,
    ) -> None:
        """Fit the camera to ``scene`` (a SceneDescription) in the given mode."""
        self.width = int(width)
        self.height = int(height)
        self.mode = "locked" if str(mode) == "locked" else "free"
        self.margins = dict(margins or {})
        bmin = getattr(scene, "bounds_min", (-1.5, -5.4, -1.5))
        bmax = getattr(scene, "bounds_max", (1.5, 5.4, 1.5))
        self.bounds_min = (float(bmin[0]), float(bmin[1]), float(bmin[2]))
        self.bounds_max = (float(bmax[0]), float(bmax[1]), float(bmax[2]))
        self.center_y = float(getattr(scene, "center_y", 0.5 * (self.bounds_min[1] + self.bounds_max[1])))
        self.ground_y = float(getattr(scene, "ground_y", self.bounds_min[1]))
        cx = 0.5 * (self.bounds_min[0] + self.bounds_max[0])
        cy = self.center_y
        cz = 0.5 * (self.bounds_min[2] + self.bounds_max[2])
        rx = 0.5 * (self.bounds_max[0] - self.bounds_min[0])
        ry = 0.5 * (self.bounds_max[1] - self.bounds_min[1])
        rz = 0.5 * (self.bounds_max[2] - self.bounds_min[2])
        self.scene_radius = max(0.5, math.sqrt(rx * rx + ry * ry + rz * rz))

        if self.mode == "locked":
            a = anchor if anchor is not None else (0.0, 0.0, 0.0)
            self.locked_target = (float(a[0]), float(a[1]), float(a[2]))
            self.tgt_local_offset = self.locked_target
            self.tgt_pan_world = (0.0, 0.0, 0.0)
            self.focus_lift = 0.0
            self.tgt_focus_lift = 0.0
            self.cur_target = self.locked_target
        else:
            self.tgt_local_offset = (cx, cy, cz)
            self.tgt_pan_world = (0.0, 0.0, 0.0)
            self.cur_target = self.tgt_local_offset
            self.world_frozen_target = self.cur_target
        self.reset(snap=True)

    def set_mode(self, mode: str, anchor: Optional[Sequence[float]] = None) -> None:
        self.mode = "locked" if str(mode) == "locked" else "free"
        if anchor is not None:
            self.locked_target = (float(anchor[0]), float(anchor[1]), float(anchor[2]))
        if self.mode == "locked":
            self.locked_target = self.locked_target
            self.cur_target = self.locked_target
            self.focus_lift = 0.0
            self.tgt_focus_lift = 0.0
            self.tgt_pan_world = (0.0, 0.0, 0.0)
        self.reset(snap=True)

    # ------------------------------------------------------------------ hero framing
    def _insets(self) -> Tuple[float, float, float, float]:
        return (
            float(self.margins.get("insetLeft", 0.0)),
            float(self.margins.get("insetRight", 0.0)),
            float(self.margins.get("insetTop", 0.0)),
            float(self.margins.get("insetBottom", 0.0)),
        )

    def hero_target(self) -> Vec3:
        if self.mode == "locked":
            return self.locked_target
        return (self.tgt_local_offset[0], self.tgt_local_offset[1], self.tgt_local_offset[2])

    def _hero_distance(self) -> float:
        """Distance that frames the vertical vehicle with comfortable padding.

        In ``locked`` (flight) mode the free area is the region between the HUD panels; the
        vehicle is framed to fit inside it and the camera simply looks at the render origin,
        so the craft always sits in the middle of the viewport.  In ``free`` (design) mode
        the full window minus the floating panel columns is used.
        """
        l, r, t, b = self._insets()
        usable_w = max(120.0, self.width - l - r)
        usable_h = max(120.0, self.height - t - b)
        ext_y = self.bounds_max[1] - self.bounds_min[1]
        ext_x = max(self.bounds_max[0] - self.bounds_min[0], self.bounds_max[2] - self.bounds_min[2])
        tan_half = math.tan(math.radians(self.fov_deg) * 0.5)
        aspect = self.width / max(1.0, float(self.height))
        if self.mode == "locked":
            # keep the whole vehicle inside the HUD-free centre: 1.55x padding
            pad = 1.55
            d_h = (0.5 * ext_y * pad) / (tan_half * (usable_h / self.height))
            d_w = (0.5 * ext_x * pad) / (tan_half * aspect * (usable_w / self.width))
        else:
            pad = 1.30
            d_h = (0.5 * ext_y * pad) / (tan_half * (usable_h / self.height))
            d_w = (0.5 * ext_x * pad) / (tan_half * aspect * (usable_w / self.width))
        return _clamp(max(6.0, d_h, d_w), 6.0, 160.0)

    def focus_rocket(self) -> None:
        self.follow = True
        self.tgt_pan_world = (0.0, 0.0, 0.0)

    # ------------------------------------------------------------------ state transitions
    def reset(self, snap: bool = False) -> None:
        """Restore the hero view (yaw 32, pitch 10.5, hero distance, no pan / focus lift)."""
        self.tgt_yaw = HERO_YAW_DEG
        self.tgt_pitch = HERO_PITCH_DEG
        self.tgt_dist = self._hero_distance()
        self.follow = True
        self.tgt_pan_world = (0.0, 0.0, 0.0)
        self.tgt_focus_lift = 0.0
        if snap:
            self.yaw = self.tgt_yaw
            self.pitch = self.tgt_pitch
            self.dist = self.tgt_dist
            self.focus_lift = 0.0
            if self.mode == "locked":
                self.cur_target = self.locked_target
            else:
                self.cur_target = self.hero_target()
                self.world_frozen_target = self.cur_target

    def snap(self) -> None:
        """Copy eased values to their targets (used right after load / mode switch)."""
        self.yaw = self.tgt_yaw
        self.pitch = self.tgt_pitch
        self.dist = self.tgt_dist
        self.focus_lift = self.tgt_focus_lift
        if self.mode == "locked":
            self.cur_target = self.locked_target

    # ------------------------------------------------------------------ user input
    def orbit(self, dx_px: float, dy_px: float) -> None:
        self.tgt_yaw -= float(dx_px) * 0.32
        lo, hi = (LOCKED_PITCH_MIN, LOCKED_PITCH_MAX) if self.mode == "locked" else (PITCH_MIN, PITCH_MAX)
        self.tgt_pitch = _clamp(self.tgt_pitch + float(dy_px) * 0.26, lo, hi)

    def pan(self, dx_px: float, dy_px: float) -> None:
        """Pan the orbit target in the view plane (design mode only; no-op when flight-locked)."""
        if self.mode == "locked":
            return
        self.follow = False
        pose = self.pose()
        m_per_px = 2.0 * self.dist * math.tan(math.radians(self.fov_deg) * 0.5) / max(1.0, float(self.height)) * PAN_SCALE
        d = _add(_mul(pose.right, -float(dx_px) * m_per_px), _mul(pose.up, float(dy_px) * m_per_px))
        self.tgt_pan_world = _add(self.tgt_pan_world, d)
        base = self.cur_target
        self.world_frozen_target = (base[0] + d[0], base[1] + d[1], base[2] + d[2])
        self.cur_target = self.world_frozen_target

    def zoom(self, steps: float) -> None:
        self.tgt_dist = _clamp(self.tgt_dist * math.exp(-ZOOM_STEP * float(steps)), DIST_MIN, DIST_MAX)

    def set_follow(self, follow: bool) -> None:
        if self.mode == "locked":
            self.follow = True
            return
        if follow and not self.follow:
            # recompute the local offset against the last target so following resumes seamlessly
            self.tgt_pan_world = (self.cur_target[0] - self.tgt_local_offset[0], self.cur_target[1] - self.tgt_local_offset[1], self.cur_target[2] - self.tgt_local_offset[2])
        elif not follow and self.follow:
            self.world_frozen_target = self.cur_target
        self.follow = bool(follow)

    def set_focus_lift(self, lift: float) -> None:
        if self.mode == "locked":
            return
        self.tgt_focus_lift = _clamp(float(lift), 0.0, FOCUS_LIFT_MAX_M)

    def set_shake_enabled(self, enabled: bool) -> None:
        # flight camera is locked: shake is not part of the v3 render contract
        self.shake_enabled = False if self.mode == "locked" else bool(enabled)

    # ------------------------------------------------------------------ per-frame update
    def _desired_target(self, rocket_pos: Optional[Sequence[float]]) -> Vec3:
        if self.mode == "locked":
            return self.locked_target
        rp = rocket_pos if rocket_pos is not None else (0.0, 0.0, 0.0)
        if self.follow:
            base = _add(_add(self.tgt_local_offset, rp), self.tgt_pan_world)
        else:
            base = self.world_frozen_target
        return (base[0], base[1], base[2] + self.focus_lift)

    def update(self, dt: float, rocket_pos: Optional[Sequence[float]] = None, rocket_quat: Any = None, immediate: bool = False) -> bool:
        """Advance the eased user orbit state; returns True if anything visible changed."""
        dt = max(0.0, min(0.25, float(dt)))
        if immediate:
            k = 1.0
            kf = 1.0
        else:
            k = 1.0 - math.exp(-ORBIT_EASE_RATE * dt) if dt > 0.0 else 0.0
            kf = 1.0 - math.exp(-FOCUS_LIFT_RATE * dt) if dt > 0.0 else 0.0
        y0, p0, d0, l0, t0 = self.yaw, self.pitch, self.dist, self.focus_lift, self.cur_target
        self.yaw += (self.tgt_yaw - self.yaw) * k
        self.pitch += (self.tgt_pitch - self.pitch) * k
        self.dist += (self.tgt_dist - self.dist) * k
        if self.mode != "locked":
            self.focus_lift += (self.tgt_focus_lift - self.focus_lift) * kf
        # --- rigid target: no temporal filter at all
        self.cur_target = self._desired_target(rocket_pos)
        if dt > 0.0:
            self._shake_t += dt
        changed = (
            abs(self.yaw - y0) > 1e-7
            or abs(self.pitch - p0) > 1e-7
            or abs(self.dist - d0) > 1e-7
            or abs(self.focus_lift - l0) > 1e-7
            or any(abs(self.cur_target[i] - t0[i]) > 1e-6 for i in range(3))
        )
        return bool(changed)

    # ------------------------------------------------------------------ derived pose
    def _basis(self, yaw_deg: float, pitch_deg: float) -> Tuple[Vec3, Vec3, Vec3, Vec3]:
        y = math.radians(yaw_deg)
        p = math.radians(pitch_deg)
        cp = math.cos(p)
        back = (math.sin(y) * cp, math.sin(p), math.cos(y) * cp)
        forward = _mul(back, -1.0)
        right = _norm(_cross(forward, (0.0, 1.0, 0.0)))
        if _dot(right, right) < 1e-9:
            right = (1.0, 0.0, 0.0)
        up = _norm(_cross(right, forward))
        return back, forward, right, up

    def pose(self, with_shake: bool = False) -> CameraPose:
        yaw, pitch, dist = self.yaw, self.pitch, self.dist
        if with_shake and self.shake_enabled and self.mode == "free":
            t = self._shake_t
            pitch += 0.22 * math.sin(t * 9.1)
            yaw += 0.16 * math.sin(t * 7.3 + 1.1)
            dist += 0.035 * math.sin(t * 6.1 + 0.4)
        back, forward, right, up = self._basis(yaw, pitch)
        # `back` points from the target toward the camera (target + back * dist)
        pos = _add(self.cur_target, _mul(back, dist))
        if self.mode == "free":
            # studio floor guard (design mode only)
            min_y = self.ground_y + GROUND_MARGIN_M
            if pos[1] < min_y:
                pos = (pos[0], min_y, pos[2])
        return CameraPose(pos, forward, right, up, self.fov_deg, self.clip_near(), self.clip_far())

    def clip_near(self) -> float:
        return _clamp(self.dist * 0.01, 0.05, 0.6)

    def clip_far(self) -> float:
        return _clamp(self.dist * 40.0, 400.0, 6000.0)

    def project(self, world: Sequence[float]) -> Optional[Tuple[float, float]]:
        pose = self.pose()
        rel = _sub(world, pose.position)
        depth = _dot(rel, pose.forward)
        if depth <= NEAR_DEPTH_EPS:
            return None
        x = _dot(rel, pose.right)
        y = _dot(rel, pose.up)
        focal = 0.5 * self.height / math.tan(math.radians(pose.fov_deg) * 0.5)
        return (0.5 * self.width + focal * x / depth, 0.5 * self.height - focal * y / depth)

    def project_with_depth(self, world: Sequence[float]) -> Optional[Tuple[float, float, float]]:
        pose = self.pose()
        rel = _sub(world, pose.position)
        depth = _dot(rel, pose.forward)
        if depth <= NEAR_DEPTH_EPS:
            return None
        x = _dot(rel, pose.right)
        y = _dot(rel, pose.up)
        focal = 0.5 * self.height / math.tan(math.radians(pose.fov_deg) * 0.5)
        return (0.5 * self.width + focal * x / depth, 0.5 * self.height - focal * y / depth, depth)

    def ray_from_screen(self, x: float, y: float) -> Tuple[Vec3, Vec3]:
        pose = self.pose()
        focal = 0.5 * self.height / math.tan(math.radians(pose.fov_deg) * 0.5)
        nx = (float(x) - 0.5 * self.width) / focal
        ny = (0.5 * self.height - float(y)) / focal
        d = _norm(_add(_add(pose.forward, _mul(pose.right, nx)), _mul(pose.up, ny)))
        return pose.position, d

    def focal_px(self) -> float:
        return 0.5 * self.height / math.tan(math.radians(self.fov_deg) * 0.5)

    def info(self) -> Dict[str, Any]:
        pose = self.pose()
        return {
            "mode": self.mode,
            "yaw_deg": round(self.yaw, 4),
            "pitch_deg": round(self.pitch, 4),
            "distance_m": round(self.dist, 4),
            "target": [round(v, 4) for v in self.cur_target],
            "locked_target": [round(v, 4) for v in self.locked_target],
            "follow": bool(self.follow),
            "fov_deg": self.fov_deg,
            "width": self.width,
            "height": self.height,
            "margins": dict(self.margins),
            "shake_enabled": bool(self.shake_enabled),
            "position": [round(v, 4) for v in pose.position],
            "near": round(pose.near, 4),
            "far": round(pose.far, 2),
            "focus_lift": round(self.focus_lift, 4),
        }