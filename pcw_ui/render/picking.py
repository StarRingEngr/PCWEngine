"""Ray picking against procedural part cylinders in rocket-local coordinates."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .coordinates import (
    Quat,
    mat_from_quat,
    mat_transpose,
    mat_vec,
    quat_conjugate,
    quat_normalize,
    quat_rotate_vec,
    vec_sub,
)

Vec3f = Tuple[float, float, float]


@dataclass(frozen=True)
class PickPart:
    def_id: str
    index: int
    center_local: Vec3f  # rocket local Y-up metres
    radius: float
    half_height: float


@dataclass(frozen=True)
class PickHit:
    index: int
    def_id: str
    distance: float


def _ray_cylinder(
    origin: Vec3f, direction: Vec3f, center: Vec3f, radius: float, half_height: float
) -> Optional[float]:
    ox, oy, oz = origin[0] - center[0], origin[1] - center[1], origin[2] - center[2]
    dx, dy, dz = direction
    best: Optional[float] = None

    # Side surface: x^2 + z^2 = r^2, |y| <= h.
    a = dx * dx + dz * dz
    if a > 1e-12:
        b = 2.0 * (ox * dx + oz * dz)
        c = ox * ox + oz * oz - radius * radius
        disc = b * b - 4.0 * a * c
        if disc >= 0.0:
            root = math.sqrt(disc)
            for t in ((-b - root) / (2.0 * a), (-b + root) / (2.0 * a)):
                if t > 1e-4:
                    y = oy + t * dy
                    if -half_height <= y <= half_height:
                        if best is None or t < best:
                            best = t
    # End caps: y = +/- h, x^2 + z^2 <= r^2.
    if abs(dy) > 1e-12:
        for cap in (-half_height, half_height):
            t = (cap - oy) / dy
            if t > 1e-4:
                x = ox + t * dx
                z = oz + t * dz
                if x * x + z * z <= radius * radius:
                    if best is None or t < best:
                        best = t
    return best


def pick_part(
    ray_origin: Vec3f,
    ray_direction: Vec3f,
    rocket_pos: Vec3f,
    rocket_quat: Quat,
    parts: Sequence[PickPart],
) -> Optional[PickHit]:
    """Return the nearest hit part, or None when the ray misses the rocket."""
    q = quat_normalize(rocket_quat)
    # Transform world ray into rocket-local space.
    rel = vec_sub(ray_origin, rocket_pos)
    local_origin = quat_rotate_vec(quat_conjugate(q), rel)
    local_dir = quat_rotate_vec(quat_conjugate(q), ray_direction)
    best: Optional[PickHit] = None
    for part in parts:
        t = _ray_cylinder(local_origin, local_dir, part.center_local, part.radius, part.half_height)
        if t is not None and (best is None or t < best.distance):
            best = PickHit(part.index, part.def_id, t)
    return best