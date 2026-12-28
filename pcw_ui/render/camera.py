"""Juno-style orbit camera math (pure Python, no Qt).

Controls: right-drag orbit, middle-drag pan, wheel zoom toward the cursor, double-click / F
focus, follow mode tracking rocket altitude while keeping ground reference, smooth damping,
view reset.  The class only holds camera state; the Qt view applies its pose.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from .coordinates import (
    Mat3,
    Quat,
    mat_from_quat,
    quat_from_mat,
    vec_add,
    vec_cross,
    vec_dot,
    vec_normalize,
    vec_scale,
    vec_sub,
)

Vec3f = Tuple[float, float, float]

DEFAULT_YAW_DEG = 38.0
DEFAULT_PITCH_DEG = 12.0
DEFAULT_DISTANCE_M = 16.0
DEFAULT_TARGET_OFFSET: Vec3f = (0.0, 0.15, 0.0)
MIN_DISTANCE_M = 2.0
MAX_DISTANCE_M = 2000.0
MIN_PITCH_DEG = -10.0
MAX_PITCH_DEG = 85.0


@dataclass
class CameraPose:
    position: Vec3f
    quaternion: Quat  # (w, x, y, z) camera local axes in render world
    target: Vec3f
    distance: float
    yaw_deg: float
    pitch_deg: float
    fov_deg: float

    def basis(self) -> Tuple[Vec3f, Vec3f, Vec3f]:
        """Return (right, up, forward) unit vectors in render world."""
        m = mat_from_quat(self.quaternion)
        return ((m[0][0], m[1][0], m[2][0]), (m[0][1], m[1][1], m[2][1]), (-m[0][2], -m[1][2], -m[2][2]))


class OrbitCamera:
    def __init__(self, fov_deg: float = 50.0):
        self.fov_deg = float(fov_deg)
        self.follow = True
        # Desired (input) state
        self.yaw_deg = DEFAULT_YAW_DEG
        self.pitch_deg = DEFAULT_PITCH_DEG
        self.distance = DEFAULT_DISTANCE_M
        self.offset: Vec3f = DEFAULT_TARGET_OFFSET
        # Smoothed (rendered) state
        self.cur_yaw_deg = self.yaw_deg
        self.cur_pitch_deg = self.pitch_deg
        self.cur_distance = self.distance
        self.cur_offset: Vec3f = self.offset

    # ------------------------------------------------------------------ input
    def orbit(self, dx: float, dy: float, sensitivity: float = 0.25) -> None:
        self.yaw_deg -= dx * sensitivity
        self.pitch_deg = max(MIN_PITCH_DEG, min(MAX_PITCH_DEG, self.pitch_deg + dy * sensitivity))

    def pan(self, dx: float, dy: float, viewport_height: float, rocket_pos: Vec3f) -> None:
        pose = self.pose(rocket_pos)
        _, up, _ = pose.basis()
        _, _, _, right = self._axes(pose.yaw_deg, pose.pitch_deg)
        scale = 2.0 * pose.distance * math.tan(math.radians(self.fov_deg) * 0.5) / max(1.0, viewport_height)
        # Drag content with the mouse: move the camera target opposite to the pointer.
        delta = vec_add(vec_scale(right, -dx * scale), vec_scale(up, dy * scale))
        self.offset = vec_add(self.offset, delta)

    def zoom(self, wheel_steps: float, cursor_ray: Optional[Tuple[Vec3f, Vec3f]] = None, rocket_pos: Vec3f = (0.0, 0.0, 0.0)) -> None:
        old = self.distance
        exponent = max(-50.0, min(50.0, -float(wheel_steps) * 0.12))
        new = max(MIN_DISTANCE_M, min(MAX_DISTANCE_M, old * math.exp(exponent)))
        if abs(new - old) < 1e-9:
            return
        if cursor_ray is not None:
            origin, direction = cursor_ray
            target = self._desired_target(rocket_pos)
            t = vec_dot(vec_sub(target, origin), direction)
            if t > 0.0:
                focus = vec_add(origin, vec_scale(direction, t))
                factor = 1.0 - new / old
                shift = vec_scale(vec_sub(focus, target), factor * 0.75)
                self.offset = vec_add(self.offset, shift)
        self.distance = new

    def focus(self, rocket_pos: Vec3f, reset_angles: bool = False) -> None:
        self.follow = True
        self.offset = DEFAULT_TARGET_OFFSET
        if reset_angles:
            self.yaw_deg = DEFAULT_YAW_DEG
            self.pitch_deg = DEFAULT_PITCH_DEG
            self.distance = DEFAULT_DISTANCE_M

    def reset(self, rocket_pos: Vec3f = (0.0, 0.0, 0.0)) -> None:
        self.follow = True
        self.offset = DEFAULT_TARGET_OFFSET
        self.yaw_deg = DEFAULT_YAW_DEG
        self.pitch_deg = DEFAULT_PITCH_DEG
        self.distance = DEFAULT_DISTANCE_M

    def set_follow(self, enabled: bool, rocket_pos: Vec3f) -> None:
        if enabled == self.follow:
            return
        current_world_target = self._desired_target(rocket_pos)
        self.follow = enabled
        self.offset = current_world_target if not enabled else vec_sub(current_world_target, rocket_pos)

    def toggle_follow(self, rocket_pos: Vec3f) -> bool:
        self.set_follow(not self.follow, rocket_pos)
        return self.follow

    # ------------------------------------------------------------------ simulation of damping
    def snap(self) -> None:
        self.cur_yaw_deg = self.yaw_deg
        self.cur_pitch_deg = self.pitch_deg
        self.cur_distance = self.distance
        self.cur_offset = self.offset

    def update(self, dt: float) -> None:
        dt = max(0.0, min(0.1, float(dt)))
        alpha = 1.0 - math.exp(-dt * 12.0)
        self.cur_yaw_deg += (self.yaw_deg - self.cur_yaw_deg) * alpha
        self.cur_pitch_deg += (self.pitch_deg - self.cur_pitch_deg) * alpha
        self.cur_distance += (self.distance - self.cur_distance) * alpha
        self.cur_offset = vec_add(self.cur_offset, vec_scale(vec_sub(self.offset, self.cur_offset), alpha))

    # ------------------------------------------------------------------ pose / rays
    def _desired_target(self, rocket_pos: Vec3f) -> Vec3f:
        return vec_add(rocket_pos, self.offset) if self.follow else self.offset

    def _smoothed_target(self, rocket_pos: Vec3f) -> Vec3f:
        return vec_add(rocket_pos, self.cur_offset) if self.follow else self.cur_offset

    def _axes(self, yaw_deg: float, pitch_deg: float) -> Tuple[Vec3f, Vec3f, Vec3f, Vec3f]:
        """Return (camera_offset, forward, up, right) for yaw/pitch around target."""
        yaw = math.radians(yaw_deg)
        pitch = math.radians(pitch_deg)
        cp = math.cos(pitch)
        offset = (cp * math.sin(yaw), math.sin(pitch), cp * math.cos(yaw))
        forward = vec_scale(offset, -1.0)
        world_up = (0.0, 1.0, 0.0)
        right = vec_normalize(vec_cross(forward, world_up))
        if vec_dot(right, right) < 1e-12:
            right = (1.0, 0.0, 0.0)
        up = vec_normalize(vec_cross(right, forward))
        return offset, forward, up, right

    def pose(self, rocket_pos: Vec3f = (0.0, 0.0, 0.0)) -> CameraPose:
        target = self._smoothed_target(rocket_pos)
        off_dir, forward, up, right = self._axes(self.cur_yaw_deg, self.cur_pitch_deg)
        position = vec_add(target, vec_scale(off_dir, self.cur_distance))
        # Camera local axes: +X right, +Y up, -Z forward.
        m: Mat3 = (
            (right[0], up[0], -forward[0]),
            (right[1], up[1], -forward[1]),
            (right[2], up[2], -forward[2]),
        )
        q = quat_from_mat(m)
        return CameraPose(position, q, target, self.cur_distance, self.cur_yaw_deg, self.cur_pitch_deg, self.fov_deg)

    def ray_from_screen(self, px: float, py: float, width: float, height: float, rocket_pos: Vec3f = (0.0, 0.0, 0.0)) -> Tuple[Vec3f, Vec3f]:
        pose = self.pose(rocket_pos)
        _, up, forward = pose.basis()
        m = mat_from_quat(pose.quaternion)
        right = (m[0][0], m[1][0], m[2][0])
        w = max(1.0, float(width))
        h = max(1.0, float(height))
        ndc_x = 2.0 * float(px) / w - 1.0
        ndc_y = 1.0 - 2.0 * float(py) / h
        tan_half = math.tan(math.radians(self.fov_deg) * 0.5)
        aspect = w / h
        direction = vec_normalize(
            vec_add(
                vec_add(forward, vec_scale(right, ndc_x * aspect * tan_half)),
                vec_scale(up, ndc_y * tan_half),
            )
        )
        return pose.position, direction