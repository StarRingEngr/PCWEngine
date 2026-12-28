"""Orbit camera with damped hero framing, cursor-anchored zoom, part focus and launch shake.

Pure Python (no Qt).  World is render metres (Y up).  The camera always looks at
``target`` from ``target + distance * dir(yaw, pitch)`` where yaw is measured from +Z toward
+X and pitch is elevation above the horizontal plane.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

from . import coordinates as co
from .scene import SceneDescription

Vec3 = Tuple[float, float, float]
Quat = Tuple[float, float, float, float]

HERO_YAW_DEG = 32.0
HERO_PITCH_DEG = 10.5
PITCH_MIN_DEG = -5.0
PITCH_MAX_DEG = 84.0
DIST_MIN = 1.9
DIST_MAX = 900.0
DEFAULT_FOV_DEG = 42.0


@dataclass
class CameraPose:
    position: Vec3
    quat: Quat
    fov: float
    forward: Vec3
    right: Vec3
    up: Vec3
    target: Vec3


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp3(a: Vec3, b: Vec3, t: float) -> Vec3:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


class OrbitCamera:
    def __init__(self, fov_deg: float = DEFAULT_FOV_DEG) -> None:
        self.fov = float(fov_deg)
        self.width = 1600
        self.height = 1000
        self.margins = (324.0, 324.0, 92.0, 110.0)  # left, right, top, bottom px
        self.scene: Optional[SceneDescription] = None

        self.tgt_yaw = HERO_YAW_DEG
        self.tgt_pitch = HERO_PITCH_DEG
        self.tgt_dist = 20.0
        self.cur_yaw = HERO_YAW_DEG
        self.cur_pitch = HERO_PITCH_DEG
        self.cur_dist = 20.0
        self.tgt_local_offset: Vec3 = (0.0, 0.0, 0.0)
        self.tgt_pan_world: Vec3 = (0.0, 0.0, 0.0)
        self.cur_target: Vec3 = (0.0, 0.0, 0.0)
        self.follow = True
        self.anchor: Vec3 = (0.0, 0.0, 0.0)  # smoothed rocket position used as follow anchor
        self.last_rocket_pos: Vec3 = (0.0, 0.0, 0.0)
        self.world_frozen_target: Optional[Vec3] = None
        self.shake_level = 0.0
        self.shake_enabled = True
        self._seed = 3.17
        self._dirty = True

    # ------------------------------------------------------------------ configuration
    def configure(self, scene: SceneDescription, width: int, height: int, margins: Sequence[float]) -> None:
        self.scene = scene
        self.width = int(width)
        self.height = int(height)
        self.margins = tuple(float(m) for m in margins)  # type: ignore[assignment]
        self.last_rocket_pos = scene.initial_position
        self.anchor = scene.initial_position
        self.reset(snap=True)

    def set_viewport(self, width: int, height: int, margins: Optional[Sequence[float]] = None) -> None:
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        if margins is not None:
            self.margins = tuple(float(m) for m in margins)  # type: ignore[assignment]
        if self.scene is not None:
            self.tgt_dist = self._clamp_dist(self._hero_distance())
            self._clamp_pitch()
            self._dirty = True

    @property
    def aspect(self) -> float:
        return self.width / max(1.0, float(self.height))

    def free_size(self) -> Tuple[float, float]:
        left, right, top, bottom = self.margins
        return (max(120.0, self.width - left - right), max(120.0, self.height - top - bottom))

    def _hero_distance(self) -> float:
        scene = self.scene
        if scene is None:
            return 20.0
        free_w, free_h = self.free_size()
        tan_half = math.tan(math.radians(self.fov) * 0.5)
        frac = min(0.58, 0.92 * free_h / max(1.0, float(self.height)))
        frac = max(0.30, frac)
        d_h = scene.height / frac / (2.0 * tan_half)
        # keep the vehicle (plus a little breathing room) inside the free horizontal lane
        vis_w_needed = (2.7 * scene.radius) / max(0.25, 0.62 * free_w / max(1.0, float(self.width)))
        d_w = vis_w_needed / (2.0 * tan_half * self.aspect)
        return max(d_h, d_w)

    def hero_target(self) -> Vec3:
        scene = self.scene
        if scene is None:
            return (0.0, 2.0, 0.0)
        return (0.0, scene.center_y, 0.0)

    # ------------------------------------------------------------------ clamps
    def _clamp_dist(self, d: float) -> float:
        return max(DIST_MIN, min(DIST_MAX, float(d)))

    def _min_camera_y(self) -> float:
        if self.scene is None:
            return 0.45
        return self.scene.ground_y + 0.45

    def _clamp_pitch(self) -> Tuple[float, float, float]:
        """Clamp target pitch so the camera stays above the ground; returns (pitch_deg, yaw, dist)."""
        pitch = max(PITCH_MIN_DEG, min(PITCH_MAX_DEG, self.tgt_pitch))
        dist = self.tgt_dist
        # estimate target y (anchor + local offset) to keep the camera above ground
        scene = self.scene
        if scene is not None:
            base_y = self.last_rocket_pos[1] if self.follow else (self.anchor[1] if self.world_frozen_target is None else self.anchor[1])
            ty = base_y + self.tgt_local_offset[1]
            min_y = self._min_camera_y()
            need = (min_y - ty) / max(dist, 1e-6)
            if need > -0.999:
                min_pitch = math.degrees(math.asin(max(-1.0, min(1.0, need))))
                if pitch < min_pitch:
                    pitch = min_pitch
            if pitch < PITCH_MIN_DEG:
                pitch = PITCH_MIN_DEG
            if pitch > PITCH_MAX_DEG:
                pitch = PITCH_MAX_DEG
        self.tgt_pitch = pitch
        return (pitch, self.tgt_yaw, dist)

    # ------------------------------------------------------------------ user interactions
    def orbit(self, dyaw_deg: float, dpitch_deg: float) -> None:
        self.tgt_yaw = (self.tgt_yaw + float(dyaw_deg)) % 360.0
        self.tgt_pitch = max(PITCH_MIN_DEG, min(PITCH_MAX_DEG, self.tgt_pitch + float(dpitch_deg)))
        self._clamp_pitch()
        self._dirty = True

    def _basis_from_angles(self, yaw_deg: float, pitch_deg: float):
        yaw = math.radians(yaw_deg)
        pitch = math.radians(pitch_deg)
        cp = math.cos(pitch)
        back = (cp * math.sin(yaw), math.sin(pitch), cp * math.cos(yaw))
        right = co.vec_normalize(co.vec_cross((0.0, 1.0, 0.0), back))
        up = co.vec_cross(back, right)
        return back, right, up

    def pan(self, dx_px: float, dy_px: float) -> None:
        _, right, up = self._basis_from_angles(self.cur_yaw, self.cur_pitch)
        per_px = 2.0 * self.cur_dist * math.tan(math.radians(self.fov) * 0.5) / max(1.0, float(self.height))
        delta = co.vec_add(co.vec_scale(right, -dx_px * per_px), co.vec_scale(up, dy_px * per_px))
        self.tgt_pan_world = co.vec_add(self.tgt_pan_world, delta)
        self._dirty = True

    def zoom(self, steps: float, cursor_x: Optional[float] = None, cursor_y: Optional[float] = None) -> None:
        old = self.tgt_dist
        new = self._clamp_dist(old * (0.86 ** float(steps)))
        if cursor_x is not None and cursor_y is not None and abs(new - old) > 1e-9:
            cx, cy = self.width * 0.5, self.height * 0.5
            ox = float(cursor_x) - cx
            oy = cy - float(cursor_y)
            _, right, up = self._basis_from_angles(self.tgt_yaw, self.tgt_pitch)
            per_px = 2.0 * old * math.tan(math.radians(self.fov) * 0.5) / max(1.0, float(self.height))
            k = 1.0 - new / old
            delta = co.vec_add(co.vec_scale(right, ox * per_px * k), co.vec_scale(up, oy * per_px * k))
            self.tgt_pan_world = co.vec_add(self.tgt_pan_world, delta)
        self.tgt_dist = new
        self._clamp_pitch()
        self._dirty = True

    def focus(self, local_point: Vec3, extent: float) -> None:
        self.tgt_local_offset = (float(local_point[0]), float(local_point[1]), float(local_point[2]))
        self.tgt_pan_world = (0.0, 0.0, 0.0)
        self.tgt_dist = self._clamp_dist(max(3.6, float(extent) * 3.1))
        if not self.follow:
            self.world_frozen_target = co.vec_add(self.last_rocket_pos, self.tgt_local_offset)
        self._clamp_pitch()
        self._dirty = True

    def focus_rocket(self) -> None:
        scene = self.scene
        if scene is None:
            return
        self.tgt_local_offset = self.hero_target()
        self.tgt_pan_world = (0.0, 0.0, 0.0)
        self.tgt_dist = self._clamp_dist(self._hero_distance())
        if not self.follow:
            self.world_frozen_target = co.vec_add(self.last_rocket_pos, self.tgt_local_offset)
        self._clamp_pitch()
        self._dirty = True

    def set_follow(self, follow: bool) -> None:
        follow = bool(follow)
        if follow == self.follow:
            return
        if not follow:
            # freeze the target where it currently is in the world
            self.world_frozen_target = co.vec_add(self.anchor, co.vec_add(self.tgt_local_offset, self.tgt_pan_world))
            self.tgt_pan_world = (0.0, 0.0, 0.0)
        else:
            # re-anchor on the rocket, preserving the offset from the rocket's current position
            if self.world_frozen_target is not None:
                self.tgt_local_offset = co.vec_sub(co.vec_sub(self.world_frozen_target, self.last_rocket_pos), self.tgt_pan_world)
            self.world_frozen_target = None
            self.anchor = self.last_rocket_pos
        self.follow = follow
        self._dirty = True

    def toggle_follow(self) -> bool:
        self.set_follow(not self.follow)
        return self.follow

    def reset(self, snap: bool = False) -> None:
        self.tgt_yaw = HERO_YAW_DEG
        self.tgt_pitch = HERO_PITCH_DEG
        self.tgt_dist = self._clamp_dist(self._hero_distance())
        self.tgt_local_offset = self.hero_target()
        self.tgt_pan_world = (0.0, 0.0, 0.0)
        self.world_frozen_target = None
        self.follow = True
        if self.scene is not None:
            self.anchor = self.last_rocket_pos
        self._clamp_pitch()
        if snap:
            self.snap()
        self._dirty = True

    def snap(self) -> None:
        self.cur_yaw = self.tgt_yaw
        self.cur_pitch = self.tgt_pitch
        self.cur_dist = self.tgt_dist
        self.anchor = self.last_rocket_pos
        self.cur_target = self._desired_target()
        self._dirty = True

    def _desired_target(self) -> Vec3:
        if self.follow or self.world_frozen_target is None:
            base = self.anchor
            return co.vec_add(co.vec_add(base, self.tgt_local_offset), self.tgt_pan_world)
        return co.vec_add(self.world_frozen_target, self.tgt_pan_world)

    def update(self, dt: float, rocket_pos: Vec3, rocket_quat: Quat, immediate: bool = False) -> bool:
        """Advance smoothing.  Returns True when the camera moved."""
        dt = max(0.0, min(0.1, float(dt)))
        self.last_rocket_pos = (float(rocket_pos[0]), float(rocket_pos[1]), float(rocket_pos[2]))
        moved = False
        if immediate:
            self.anchor = self.last_rocket_pos
            self.snap()
            return True
        if self.follow:
            k = 1.0 - math.exp(-16.0 * dt) if dt > 0 else 1.0
            new_anchor = _lerp3(self.anchor, self.last_rocket_pos, k)
            if abs(new_anchor[0] - self.anchor[0]) + abs(new_anchor[1] - self.anchor[1]) + abs(new_anchor[2] - self.anchor[2]) > 1e-6:
                self.anchor = new_anchor
                moved = True
            elif self.cur_target[1] != new_anchor[1]:
                self.anchor = new_anchor
        self._clamp_pitch()
        k = 1.0 - math.exp(-11.0 * dt) if dt > 0 else 1.0
        target = self._desired_target()
        for name, cur, tgt, rate in (
            ("yaw", self.cur_yaw, self.tgt_yaw, k),
            ("pitch", self.cur_pitch, self.tgt_pitch, k),
            ("dist", self.cur_dist, self.tgt_dist, k),
        ):
            diff = tgt - cur
            if abs(diff) > 1e-5:
                if name == "dist":
                    nv = cur * (1.0 / rate) ** 0.9 if rate < 1.0 else tgt  # multiplicative (log) smoothing for distance
                    nv = cur + diff * max(rate, 0.0)
                else:
                    nv = cur + diff * rate
                if name == "yaw":
                    self.cur_yaw = nv
                elif name == "pitch":
                    self.cur_pitch = nv
                else:
                    self.cur_dist = nv
                moved = True
        if abs(target[0] - self.cur_target[0]) + abs(target[1] - self.cur_target[1]) + abs(target[2] - self.cur_target[2]) > 1e-5:
            self.cur_target = _lerp3(self.cur_target, target, max(k, 0.0))
            moved = True
        if self._dirty:
            moved = True
        self._dirty = moved
        return moved

    # ------------------------------------------------------------------ pose & math
    def pose(self, with_shake: bool = True) -> CameraPose:
        yaw = self.cur_yaw
        pitch = self.cur_pitch
        dist = self.cur_dist
        target = self.cur_target
        if with_shake and self.shake_enabled and self.shake_level > 0.001:
            t = time.perf_counter() * 1.0
            s = self.shake_level
            pitch += math.radians(0.22) * s * (math.sin(t * 61.0 + self._seed) + 0.5 * math.sin(t * 97.0 + 1.3))
            yaw += math.radians(0.16) * s * (math.sin(t * 53.0 + 0.7) + 0.5 * math.sin(t * 89.0 + 2.1))
            dist += 0.035 * s * math.sin(t * 47.0 + 0.4)
        back, right, up = self._basis_from_angles(yaw, pitch)
        pos = co.vec_add(target, co.vec_scale(back, dist))
        min_y = self._min_camera_y()
        if pos[1] < min_y:
            pos = (pos[0], min_y, pos[2])
            # recompute basis towards target
            back = co.vec_normalize(co.vec_sub(pos, target))
            right = co.vec_normalize(co.vec_cross((0.0, 1.0, 0.0), back))
            up = co.vec_cross(back, right)
        m = (
            (right[0], up[0], back[0]),
            (right[1], up[1], back[1]),
            (right[2], up[2], back[2]),
        )
        q = co.quat_from_mat(m)
        forward = (-back[0], -back[1], -back[2])
        return CameraPose(position=(pos[0], pos[1], pos[2]), quat=q, fov=self.fov, forward=forward, right=right, up=up, target=target)

    def project(self, world_point: Vec3, pose: Optional[CameraPose] = None) -> Optional[Tuple[float, float]]:
        pose = pose or self.pose(with_shake=False)
        rel = co.vec_sub(world_point, pose.position)
        depth = co.vec_dot(rel, pose.forward)
        if depth <= 0.05:
            return None
        tan_half = math.tan(math.radians(self.fov) * 0.5)
        xc = co.vec_dot(rel, pose.right)
        yc = co.vec_dot(rel, pose.up)
        ndc_x = xc / (depth * tan_half * self.aspect)
        ndc_y = yc / (depth * tan_half)
        return ((ndc_x * 0.5 + 0.5) * self.width, (1.0 - (ndc_y * 0.5 + 0.5)) * self.height)

    def ray_from_screen(self, x: float, y: float, pose: Optional[CameraPose] = None) -> Tuple[Vec3, Vec3]:
        pose = pose or self.pose(with_shake=False)
        tan_half = math.tan(math.radians(self.fov) * 0.5)
        ndc_x = (float(x) / max(1.0, float(self.width))) * 2.0 - 1.0
        ndc_y = 1.0 - (float(y) / max(1.0, float(self.height))) * 2.0
        d = co.vec_add(
            co.vec_add(co.vec_scale(pose.right, ndc_x * self.aspect * tan_half), co.vec_scale(pose.up, ndc_y * tan_half)),
            pose.forward,
        )
        return pose.position, co.vec_normalize(d)

    def set_shake(self, level: float) -> None:
        self.shake_level = max(0.0, min(1.0, float(level)))

    def info(self) -> Dict[str, Any]:
        return {
            "yaw_deg": round(self.cur_yaw, 3),
            "pitch_deg": round(self.cur_pitch, 3),
            "distance_m": round(self.cur_dist, 3),
            "target": [round(v, 3) for v in self.cur_target],
            "follow": self.follow,
            "fov_deg": self.fov,
            "width": self.width,
            "height": self.height,
            "margins": list(self.margins),
            "shake_enabled": self.shake_enabled,
        }