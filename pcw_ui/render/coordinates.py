"""Single point of conversion between physical coordinates and render coordinates.

Physical frame (Earth-centred inertial, right-handed):
  +X radial at the launch site, +Y east, +Z north.
Render frame (right-handed, Y up, metres, origin at the launch pad ground point):
  +X east, +Y up (radial), +Z south.

The physical position is ~R_Earth = 6.371e6 m.  All subtraction and rotation happen in
Python doubles *before* values are handed to the GPU (float32) as local pad-relative
metres, avoiding float jitter near the planet surface.

Body axis convention (same as Rust pcw-core):
  body +Z points along the rocket's long axis from nose to engine (downward on the pad);
  main-engine thrust is along body -Z.  Larger body +Z placement values are lower on the
  rocket: capsule (0) -> tank (2.6) -> engine (3.8).

Rocket-local render frame used by part nodes:
  +Y = rocket up (= body -Z), +X = body +X, +Z = body +Y.
A part orientation given in body coordinates (``rot = [w, x, y, z]``) is mapped into this
frame as ``R_local = C * R_body * C^T`` (see :func:`craft_part_quat_local`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from ..model.catalog import Vec3

Mat3 = Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]
Quat = Tuple[float, float, float, float]  # (w, x, y, z)

# local rocket frame (Y up) <- body frame (Z down)
C_LOCAL_FROM_BODY: Mat3 = (
    (1.0, 0.0, 0.0),
    (0.0, 0.0, -1.0),
    (0.0, 1.0, 0.0),
)
IDENTITY_MAT: Mat3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
IDENTITY_QUAT: Quat = (1.0, 0.0, 0.0, 0.0)


def vec_add(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vec_sub(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_scale(a: Sequence[float], s: float) -> Tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def vec_dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_norm(a: Sequence[float]) -> float:
    return math.sqrt(vec_dot(a, a))


def vec_normalize(a: Sequence[float]) -> Tuple[float, float, float]:
    n = vec_norm(a)
    if n <= 1e-15:
        return (0.0, 0.0, 0.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def mat_mul(a: Mat3, b: Mat3) -> Mat3:
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))  # type: ignore[misc]
        for i in range(3)
    )  # type: ignore[return-value]


def mat_vec(m: Mat3, v: Sequence[float]) -> Tuple[float, float, float]:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def mat_transpose(m: Mat3) -> Mat3:
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))  # type: ignore[return-value]


def quat_normalize(q: Sequence[float]) -> Quat:
    if q is None or len(q) < 4:
        return IDENTITY_QUAT
    n = math.sqrt(sum(float(c) * float(c) for c in q))
    if n <= 1e-15 or not math.isfinite(n):
        return IDENTITY_QUAT
    return (float(q[0]) / n, float(q[1]) / n, float(q[2]) / n, float(q[3]) / n)


def quat_conjugate(q: Sequence[float]) -> Quat:
    return (q[0], -q[1], -q[2], -q[3])


def quat_mul(a: Sequence[float], b: Sequence[float]) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def quat_rotate_vec(q: Sequence[float], v: Sequence[float]) -> Tuple[float, float, float]:
    w, x, y, z = quat_normalize(q)
    qv = (x, y, z)
    uv = vec_cross(qv, v)
    uuv = vec_cross(qv, uv)
    return (
        v[0] + 2.0 * (w * uv[0] + uuv[0]),
        v[1] + 2.0 * (w * uv[1] + uuv[1]),
        v[2] + 2.0 * (w * uv[2] + uuv[2]),
    )


def mat_from_quat(q: Sequence[float]) -> Mat3:
    w, x, y, z = quat_normalize(q)
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def quat_from_mat(m: Mat3) -> Quat:
    """Convert a proper rotation matrix to a unit quaternion (w, x, y, z)."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (m[2][1] - m[1][2]) / s
        y = (m[0][2] - m[2][0]) / s
        z = (m[1][0] - m[0][1]) / s
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
        w = (m[2][1] - m[1][2]) / s
        x = 0.25 * s
        y = (m[0][1] + m[1][0]) / s
        z = (m[0][2] + m[2][0]) / s
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
        w = (m[0][2] - m[2][0]) / s
        x = (m[0][1] + m[1][0]) / s
        y = 0.25 * s
        z = (m[1][2] + m[2][1]) / s
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
        w = (m[1][0] - m[0][1]) / s
        x = (m[0][2] + m[2][0]) / s
        y = (m[1][2] + m[2][1]) / s
        z = 0.25 * s
    return quat_normalize((w, x, y, z))


def quat_from_axis_angle(axis: Sequence[float], angle_rad: float) -> Quat:
    ax = vec_normalize(axis)
    half = 0.5 * angle_rad
    s = math.sin(half)
    return (math.cos(half), ax[0] * s, ax[1] * s, ax[2] * s)


def quat_from_yaw_pitch_roll(yaw_rad: float, pitch_rad: float, roll_rad: float = 0.0) -> Quat:
    """Camera-style orientation: yaw about +Y, pitch about local X, roll about local Z."""
    qy = quat_from_axis_angle((0.0, 1.0, 0.0), yaw_rad)
    qx = quat_from_axis_angle((1.0, 0.0, 0.0), pitch_rad)
    qz = quat_from_axis_angle((0.0, 0.0, 1.0), roll_rad)
    return quat_normalize(quat_mul(quat_mul(qy, qx), qz))


# ---------------------------------------------------------------------- craft part mapping
def craft_part_center_local(pos_body: Sequence[float], com_body: Sequence[float]) -> Tuple[float, float, float]:
    """Part visual centre (absolute body coords) -> rocket-local Y-up offset from COM."""
    rel = (pos_body[0] - com_body[0], pos_body[1] - com_body[1], pos_body[2] - com_body[2])
    return mat_vec(C_LOCAL_FROM_BODY, rel)


def craft_part_quat_local(rot_wxyz: Sequence[float]) -> Quat:
    """Body-frame part orientation -> rocket-local orientation."""
    r_body = mat_from_quat(rot_wxyz)
    return quat_from_mat(mat_mul(mat_mul(C_LOCAL_FROM_BODY, r_body), mat_transpose(C_LOCAL_FROM_BODY)))


def craft_part_extents_local(size_body: Vec3) -> Tuple[float, float, float]:
    """Visual extents in rocket-local axes: (width X, axial height Y, depth Z)."""
    return (float(size_body.x), float(size_body.z), float(size_body.y))


@dataclass(frozen=True)
class LaunchSiteFrame:
    """Local tangent frame at the launch pad plus physical->render conversion."""

    central_radius_m: float
    origin_phys_m: Tuple[float, float, float]
    east: Tuple[float, float, float]
    up: Tuple[float, float, float]
    north: Tuple[float, float, float]
    r_world_to_render: Mat3
    initial_attitude: Quat

    @classmethod
    def from_scenario(cls, scenario: Mapping[str, Any], entity_index: int = 0) -> "LaunchSiteFrame":
        frames = {f["name"]: f for f in (scenario.get("frames") or [])}
        entity = scenario["entities"][entity_index]
        frame_def = frames.get(entity.get("frame", "Earth"))
        radius = float((frame_def or {}).get("radius", 6_371_000.0) or 6_371_000.0)
        pos_raw = entity.get("pos") or {}
        p = (float(pos_raw.get("x", 0.0)), float(pos_raw.get("y", 0.0)), float(pos_raw.get("z", 0.0)))
        up = vec_normalize(p)
        if vec_norm(up) == 0.0:
            up = (1.0, 0.0, 0.0)
        # Local origin = the vehicle's spawn position (v2 scenarios place the entity at
# R_body + pad elevation, e.g. 6371004.86 m, while the frame radius is 6371000 m).
        # Legacy scenarios with pos=(0,0,0) fall back to radius * up.
        origin = p if vec_norm(p) > 1.0 else vec_scale(up, radius)
        ref = (0.0, 0.0, 1.0)
        if abs(vec_dot(up, ref)) > 0.95:
            ref = (1.0, 0.0, 0.0)
        east = vec_normalize(vec_cross(ref, up))
        north = vec_normalize(vec_cross(up, east))
        south = vec_scale(north, -1.0)
        # rows are local axes in physical coordinates: render = (dot(east,d), dot(up,d), dot(south,d))
        rmap: Mat3 = (east, up, south)
        att_raw = entity.get("attitude") or {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0}
        att = quat_normalize(
            (
                float(att_raw.get("w", 1.0)),
                float(att_raw.get("x", 0.0)),
                float(att_raw.get("y", 0.0)),
                float(att_raw.get("z", 0.0)),
            )
        )
        return cls(radius, origin, east, up, north, rmap, att)

    def world_vec_to_render(self, v: Sequence[float]) -> Tuple[float, float, float]:
        return mat_vec(self.r_world_to_render, v)

    def physical_position_to_render(self, pos_frame_m: Sequence[float]) -> Tuple[float, float, float]:
        rel = vec_sub(pos_frame_m, self.origin_phys_m)
        return mat_vec(self.r_world_to_render, rel)

    def physical_velocity_to_render(self, vel_frame_m_s: Sequence[float]) -> Tuple[float, float, float]:
        return mat_vec(self.r_world_to_render, vel_frame_m_s)

    def body_local_to_rocket_local(self, vec_body: Sequence[float]) -> Tuple[float, float, float]:
        return mat_vec(C_LOCAL_FROM_BODY, vec_body)

    def rocket_quat_from_attitude(self, attitude_wxyz: Sequence[float]) -> Quat:
        """Render orientation of the rocket root node (rocket-local Y-up -> render world)."""
        r_att = mat_from_quat(attitude_wxyz)
        m = mat_mul(mat_mul(self.r_world_to_render, r_att), mat_transpose(C_LOCAL_FROM_BODY))
        return quat_from_mat(m)