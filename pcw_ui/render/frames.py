"""PCWEngine v4 single coordinate / frame module (pure Python).

This is the **only** place in the UI that converts between the shared v4 craft-local
contract and the render / screen frames:

* craft-local right-handed frame: ``+X = right/East``, ``+Y = up (nose)``,
  ``+Z = back/South``.  The Qt Quick 3D render frame uses exactly the same axes, so
  craft-local vectors are never axis-swapped or sign-flipped by the UI.
* azimuth ``az`` is clockwise from North; ``az=0 -> (0,0,-1)``,
  ``az=90 -> (1,0,0)``; elevation ``el`` is positive up:
  ``dir = (cos(el) sin(az), sin(el), -cos(el) cos(az))``.
* flight render origin is the instantaneous centre of mass:
  ``Derived.position_frame_m`` is the COM world coordinate (environment is shifted by
  ``-COM_world``), ``Derived.com_local_m`` is the COM in craft-local coordinates and every
  part is drawn at ``position_local_m - com_local_m``.  There is no second camera/body
  mapping here.
* legacy v3 body-frame helpers live in :mod:`pcw_ui.render.coordinates` only for old
  fixture tests; all v4 modules import this file.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]
Quat = Tuple[float, float, float, float]

AXIS_EAST: Vec3 = (1.0, 0.0, 0.0)
AXIS_UP: Vec3 = (0.0, 1.0, 0.0)
AXIS_SOUTH: Vec3 = (0.0, 0.0, 1.0)
NORTH: Vec3 = (0.0, 0.0, -1.0)
EAST: Vec3 = (1.0, 0.0, 0.0)
UP: Vec3 = (0.0, 1.0, 0.0)
SOUTH: Vec3 = (0.0, 0.0, 1.0)
IDENTITY_QUAT: Quat = (1.0, 0.0, 0.0, 0.0)


# ---------------------------------------------------------------------- vectors
def vec_add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (float(a[0]) + float(b[0]), float(a[1]) + float(b[1]), float(a[2]) + float(b[2]))


def vec_sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2]))


def vec_scale(a: Sequence[float], k: float) -> Vec3:
    return (float(a[0]) * float(k), float(a[1]) * float(k), float(a[2]) * float(k))


def vec_dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def vec_cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    ax, ay, az = float(a[0]), float(a[1]), float(a[2])
    bx, by, bz = float(b[0]), float(b[1]), float(b[2])
    return (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)


def vec_len(a: Sequence[float]) -> float:
    return math.sqrt(vec_dot(a, a))


def vec_norm(a: Sequence[float]) -> Vec3:
    n = vec_len(a)
    if n < 1e-12:
        return (0.0, 0.0, 0.0)
    return (float(a[0]) / n, float(a[1]) / n, float(a[2]) / n)


def vec_as_tuple(v: object, default: Vec3 = (0.0, 0.0, 0.0)) -> Vec3:
    if isinstance(v, dict):
        try:
            return (float(v.get("x", 0.0)), float(v.get("y", 0.0)), float(v.get("z", 0.0)))
        except (TypeError, ValueError):
            return default
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        try:
            return (float(v[0]), float(v[1]), float(v[2]))
        except (TypeError, ValueError):
            return default
    return default


# ---------------------------------------------------------------------- attitude angles
def dir_from_az_el(az_deg: float, el_deg: float) -> Vec3:
    """Unit direction for azimuth (clockwise from north) and elevation (up positive)."""
    a = math.radians(float(az_deg))
    e = math.radians(float(el_deg))
    ce = math.cos(e)
    return (ce * math.sin(a), math.sin(e), -ce * math.cos(a))


def az_el_from_dir(direction: Sequence[float]) -> Tuple[float, float]:
    d = vec_norm(direction)
    el = math.degrees(math.asin(max(-1.0, min(1.0, d[1]))))
    horiz = math.hypot(d[0], d[2])
    if horiz < 1e-9:
        return (0.0, el)
    az = math.degrees(math.atan2(d[0], -d[2])) % 360.0
    return (az, el)


def heading_from_az(az_deg: float) -> Vec3:
    a = math.radians(float(az_deg))
    return (math.sin(a), 0.0, -math.cos(a))


# ---------------------------------------------------------------------- quaternions (w,x,y,z)
def quat_norm(q: Sequence[float]) -> Quat:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-12:
        return IDENTITY_QUAT
    return (w / n, x / n, y / n, z / n)


def quat_mul(a: Sequence[float], b: Sequence[float]) -> Quat:
    aw, ax, ay, az = (float(a[0]), float(a[1]), float(a[2]), float(a[3]))
    bw, bx, by, bz = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def quat_conjugate(q: Sequence[float]) -> Quat:
    return (float(q[0]), -float(q[1]), -float(q[2]), -float(q[3]))


def quat_rotate(v: Sequence[float], q: Sequence[float]) -> Vec3:
    w, x, y, z = (float(q[0]), float(q[1]), float(q[2]), float(q[3]))
    vx, vy, vz = (float(v[0]), float(v[1]), float(v[2]))
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def quat_from_axis_angle(axis: Sequence[float], angle_rad: float) -> Quat:
    a = vec_norm(axis)
    half = 0.5 * float(angle_rad)
    s = math.sin(half)
    return (math.cos(half), a[0] * s, a[1] * s, a[2] * s)


def quat_from_mat(m: Sequence[Sequence[float]]) -> Quat:
    """3x3 rotation matrix (columns = local axes in world) -> quaternion."""
    m00, m01, m02 = float(m[0][0]), float(m[0][1]), float(m[0][2])
    m10, m11, m12 = float(m[1][0]), float(m[1][1]), float(m[1][2])
    m20, m21, m22 = float(m[2][0]), float(m[2][1]), float(m[2][2])
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    return quat_norm((w, x, y, z))


def quat_to_mat(q: Sequence[float]) -> Tuple[Tuple[float, float, float], ...]:
    w, x, y, z = quat_norm(q)
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)),
        (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)),
        (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)),
    )


def quat_from_to(a: Sequence[float], b: Sequence[float]) -> Quat:
    """Shortest rotation taking direction ``a`` to direction ``b``."""
    u = vec_norm(a)
    v = vec_norm(b)
    d = max(-1.0, min(1.0, vec_dot(u, v)))
    if d > 0.999999:
        return IDENTITY_QUAT
    if d < -0.999999:
        ref = AXIS_UP if abs(u[1]) < 0.9 else AXIS_EAST
        axis = vec_norm(vec_cross(u, ref))
        return quat_from_axis_angle(axis, math.pi)
    axis = vec_cross(u, v)
    return quat_from_axis_angle(axis, math.acos(d))


def quat_slerp(a: Sequence[float], b: Sequence[float], t: float) -> Quat:
    qa = quat_norm(a)
    qb = quat_norm(b)
    k = max(0.0, min(1.0, float(t)))
    dot = qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3]
    if dot < 0.0:
        qb = (-qb[0], -qb[1], -qb[2], -qb[3])
        dot = -dot
    if dot > 0.9995:
        return quat_norm(tuple(qa[i] + (qb[i] - qa[i]) * k for i in range(4)))
    theta0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta0 * k
    sin0 = math.sin(theta0)
    s0 = math.sin(theta0 - theta) / sin0
    s1 = math.sin(theta) / sin0
    return quat_norm(tuple(qa[i] * s0 + qb[i] * s1 for i in range(4)))


def quat_from_az_el_roll(az_deg: float, el_deg: float, roll_deg: float = 0.0) -> Quat:
    """Craft-local -> local ENU attitude for a nose direction (az, el) and roll.

    ENU axes: X=East, Y=North, Z=Up.  Azimuth is clockwise from North; elevation is
    positive up.  At the pad (el=90, az=0, roll=0) the craft +Y is ENU +Z (Up),
    craft +X is ENU +X (East) and craft +Z is ENU -Y (South), i.e. R_x(+90deg):
    the core's real pad attitude.  Roll rotates around the craft-local +Y nose axis
    (right-multiplied).
    """
    a = math.radians(float(az_deg))
    e = math.radians(float(el_deg))
    ca, sa = math.cos(a), math.sin(a)
    ce, se = math.cos(e), math.sin(e)
    y = (ce * sa, ce * ca, se)          # craft +Y (nose) in ENU
    x = (ca, -sa, 0.0)                  # craft +X (right) in ENU at any elevation
    z = vec_norm(vec_cross(x, y))       # craft +Z completes the right-handed basis
    x = vec_norm(x)
    # columns are the craft basis axes expressed in ENU
    qbase = quat_from_mat((
        (x[0], y[0], z[0]),
        (x[1], y[1], z[1]),
        (x[2], y[2], z[2]),
    ))
    qroll = quat_from_axis_angle((0.0, 1.0, 0.0), math.radians(float(roll_deg)))
    return quat_norm(quat_mul(qbase, qroll))


# ENU (X=East, Y=North, Z=Up) -> render axes (X=East, Y=Up, Z=South): R_x(-90deg).
QUAT_ENU_TO_RENDER: Quat = quat_from_axis_angle((1.0, 0.0, 0.0), -0.5 * math.pi)


def quat_enu_to_render(q_enu: Sequence[float]) -> Quat:
    """Convert a core craft-local -> ENU attitude to craft-local -> render axes."""
    return quat_norm(quat_mul(QUAT_ENU_TO_RENDER, quat_norm(q_enu)))


def quat_render_to_enu(q_render: Sequence[float]) -> Quat:
    """Inverse of :func:`quat_enu_to_render` (render -> ENU)."""
    return quat_norm(quat_mul(quat_conjugate(QUAT_ENU_TO_RENDER), quat_norm(q_render)))


def _quat_values(att: object) -> Quat:
    if isinstance(att, dict):
        return (
            float(att.get("w", 1.0)),
            float(att.get("x", 0.0)),
            float(att.get("y", 0.0)),
            float(att.get("z", 0.0)),
        )
    if isinstance(att, (list, tuple)) and len(att) >= 4:
        return (float(att[0]), float(att[1]), float(att[2]), float(att[3]))
    return IDENTITY_QUAT


def attitude_render_from_core(derived_or_quat: object) -> Quat:
    """Render-frame attitude from a core ``Derived`` dict / quaternion payload.

    Accepts either a Derived dict (``{"attitude": [w,x,y,z]}``) or a raw quaternion.
    This is the single conversion point used by the flight controller/scene; the
    scene adapter never converts again.
    """
    if isinstance(derived_or_quat, dict) and "attitude" in derived_or_quat:
        q = _quat_values(derived_or_quat.get("attitude"))
    else:
        q = _quat_values(derived_or_quat)
    return quat_enu_to_render(q)


# ---------------------------------------------------------------------- v4 frame helpers
def craft_to_render(local: Sequence[float]) -> Vec3:
    """Craft-local and v4 render axes are identical (no swap / no sign flip)."""
    return (float(local[0]), float(local[1]), float(local[2]))


def part_render_position(position_local_m: Sequence[float], com_local_m: Sequence[float]) -> Vec3:
    """Part geometric centre relative to the instantaneous COM render origin."""
    return vec_sub(position_local_m, com_local_m)


def com_world_to_world_offset(position_frame_m: Sequence[float]) -> Vec3:
    """Environment translation: keep the instantaneous COM at render origin (0,0,0)."""
    p = vec_as_tuple(position_frame_m)
    return (-p[0], -p[1], -p[2])


def scene_offset_from_frames(position_frame_m: Sequence[float], launch_position_m: Optional[Sequence[float]] = None) -> Vec3:
    """Environment translation keeping the instantaneous COM at the render origin.

    If the core reports an Earth-centred world frame (``position_frame_m`` magnitude is
    planet-scale) the translation is expressed in the launch local ENU basis after
    subtracting the launch reference position; this is a pure display translation, not
    physics/orbit computation.  For a local scene frame the offset is simply ``-p``.
    """
    p = vec_as_tuple(position_frame_m)
    if launch_position_m is None:
        return com_world_to_world_offset(p)
    l = vec_as_tuple(launch_position_m)
    if vec_len(l) < 1e5 or vec_len(p) < 1e5:
        return com_world_to_world_offset(p)
    up = vec_norm(l)
    ref = (0.0, 0.0, 1.0) if abs(up[2]) < 0.9 else (1.0, 0.0, 0.0)
    east = vec_norm(vec_cross(ref, up))
    north = vec_norm(vec_cross(up, east))
    d = vec_sub(p, l)
    disp = (vec_dot(d, east), vec_dot(d, up), -vec_dot(d, north))
    return (-disp[0], -disp[1], -disp[2])


def engine_exhaust_quat(exhaust_dir_local: Sequence[float]) -> Quat:
    """Rotation mapping the plume/nozzle model axis -Y to core ``exhaust_dir_local``."""
    d = vec_as_tuple(exhaust_dir_local, (0.0, -1.0, 0.0))
    return quat_from_to((0.0, -1.0, 0.0), d)


def engine_gimbal_quat(pitch_deg: float, yaw_deg: float) -> Quat:
    """Fallback display rotation from gimbal pitch (about +X) and yaw (about +Z).

    The preferred path uses the core's explicit ``exhaust_dir_local``; this helper is
    only used when that vector is missing in an old payload.
    """
    qp = quat_from_axis_angle(AXIS_EAST, math.radians(float(pitch_deg)))
    qy = quat_from_axis_angle(AXIS_SOUTH, math.radians(float(yaw_deg)))
    return quat_norm(quat_mul(qp, qy))


def normalize_eci(vec: Sequence[float], radius: float, scale: float = 1.0) -> Vec3:
    """Map a core ECI position vector to a planet display position (no orbit math)."""
    u = vec_norm(vec)
    r = float(radius) * float(scale)
    return (u[0] * r, u[1] * r, u[2] * r)