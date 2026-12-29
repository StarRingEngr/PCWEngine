"""Engine gimbal / nozzle visual state v3 (pure math, no Qt).

The render layer keeps a strict hierarchy per engine:

    part (fixed mount: thrust frame / powerhead)
      └── gimbal node (position = pivot, rotation = quaternion about the pivot)
            └── nozzle group (combustion chamber + shortened bell) and plume anchor

Everything is expressed in the **rocket-local render frame** (X right, Y up, Z toward viewer;
+Z of the core body -Z ... see :mod:`pcw_ui.render.coordinates`):

    core body-local (x, y, z)  ->  render-local (x, -z, y)

Data priority (from ``Derived.engines[]``):

1. ``exhaust_dir_body`` (+ optional ``nozzle_exit_local_m`` / ``gimbal_pivot_local_m``) — the
   v3 core contract.  The nozzle node rotation is the shortest-arc rotation that maps the
   rest nozzle axis ``(0, -1, 0)`` to the core's exhaust direction; the plume direction is the
   core direction verbatim.  ``source = "core_v3"``.
2. ``thrust_dir_body`` only — the exhaust direction is ``-thrust_dir_body``. ``"core_dir"``.
3. ``gimbal_pitch_deg`` / ``gimbal_yaw_deg`` (per engine, else ``Derived.actuators``) — the
   nozzle is rotated about the pivot by those angles about the local X / Z axes (core body
   X / Y).  ``"core_gimbal"``.
4. nothing — zero gimbal rest pose.  ``"rest"``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]
Quat = Tuple[float, float, float, float]  # w, x, y, z

DOWN_LOCAL: Vec3 = (0.0, -1.0, 0.0)


def _norm(v: Sequence[float]) -> Vec3:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        return (0.0, 0.0, 0.0)
    return (x / n, y / n, z / n)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def _cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def q_identity() -> Quat:
    return (1.0, 0.0, 0.0, 0.0)


def q_normalize(q: Sequence[float]) -> Quat:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-12:
        return q_identity()
    return (w / n, x / n, y / n, z / n)


def q_mul(a: Sequence[float], b: Sequence[float]) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def q_conj(q: Sequence[float]) -> Quat:
    return (float(q[0]), -float(q[1]), -float(q[2]), -float(q[3]))


def q_rotate(q: Sequence[float], v: Sequence[float]) -> Vec3:
    w, x, y, z = q
    vx, vy, vz = float(v[0]), float(v[1]), float(v[2])
    # t = 2 * cross(q.xyz, v)
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def q_axis_angle(axis: Sequence[float], deg: float) -> Quat:
    a = _norm(axis)
    if _dot(a, a) < 0.5:
        return q_identity()
    h = math.radians(float(deg)) * 0.5
    s = math.sin(h)
    return (math.cos(h), a[0] * s, a[1] * s, a[2] * s)


def q_from_to(src: Sequence[float], dst: Sequence[float]) -> Quat:
    """Shortest-arc rotation taking unit ``src`` to unit ``dst`` (render-local)."""
    a = _norm(src)
    b = _norm(dst)
    d = _dot(a, b)
    if d > 1.0 - 1e-9:
        return q_identity()
    if d < -1.0 + 1e-9:
        # 180 deg: pick any perpendicular axis
        axis = _cross(a, (1.0, 0.0, 0.0))
        if _dot(axis, axis) < 1e-6:
            axis = _cross(a, (0.0, 0.0, 1.0))
        axis = _norm(axis)
        return (0.0, axis[0], axis[1], axis[2])
    axis = _cross(a, b)
    q = (1.0 + d, axis[0], axis[1], axis[2])
    return q_normalize(q)


def body_to_render_local(v: Sequence[float]) -> Vec3:
    """Core body-local vector (x, y, z; +Z down) -> render-local (X, Y up, Z)."""
    return (float(v[0]), -float(v[2]), float(v[1]))


def _vec3(v: Any) -> Optional[Vec3]:
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        try:
            return (float(v[0]), float(v[1]), float(v[2]))
        except (TypeError, ValueError):
            return None
    if isinstance(v, dict):
        try:
            return (float(v.get("x", 0.0)), float(v.get("y", 0.0)), float(v.get("z", 0.0)))
        except (TypeError, ValueError):
            return None
    return None


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Sequence[float], k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


@dataclass
class EngineVisual:
    uid: int
    pivot_local: Vec3
    rest_exit_local: Vec3
    exit_local: Vec3
    exhaust_dir_local: Vec3
    thrust_dir_local: Vec3
    quat: Quat
    gimbal_pitch_deg: float = 0.0
    gimbal_yaw_deg: float = 0.0
    source: str = "rest"

    @property
    def gimbal_deg(self) -> Tuple[float, float]:
        return (self.gimbal_pitch_deg, self.gimbal_yaw_deg)

    def nozzle_rotation_deg(self) -> float:
        """Angle between the rest nozzle axis and the current exhaust direction (deg)."""
        d = max(-1.0, min(1.0, _dot(DOWN_LOCAL, self.exhaust_dir_local)))
        return math.degrees(math.acos(d))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uid": self.uid,
            "pivot": [round(v, 5) for v in self.pivot_local],
            "exit": [round(v, 5) for v in self.exit_local],
            "restExit": [round(v, 5) for v in self.rest_exit_local],
            "dir": [round(v, 5) for v in self.exhaust_dir_local],
            "thrustDir": [round(v, 5) for v in self.thrust_dir_local],
            "quat": [round(v, 6) for v in self.quat],
            "gimbal": [round(self.gimbal_pitch_deg, 3), round(self.gimbal_yaw_deg, 3)],
            "gimbalDeg": round(self.nozzle_rotation_deg(), 3),
            "source": self.source,
        }


def resolve_engine_visual(
    uid: int,
    engine_derived: Optional[Dict[str, Any]],
    *,
    part_center_local: Sequence[float],
    part_height: float,
    pivot_from_top_frac: float,
    actuators: Optional[Dict[str, Any]] = None,
) -> EngineVisual:
    """Resolve one engine's gimbal node state from the core's ``Derived.engines[i]`` entry.

    ``part_center_local`` and ``part_height`` describe the engine part in the rocket-local
    render frame (see :mod:`pcw_ui.render.scene_builder`).  The geometry constants
    ``pivot_from_top_frac`` come from :mod:`pcw_ui.assets.part_geometry` so the fallback
    pivot/exit line up exactly with the procedural nozzle group.
    """
    e = engine_derived if isinstance(engine_derived, dict) else {}
    act = actuators if isinstance(actuators, dict) else {}
    center = (float(part_center_local[0]), float(part_center_local[1]), float(part_center_local[2]))
    h = float(part_height)
    # render-local +Y is rocket-up: the top plane is at +h/2, the exit plane at -h/2
    top_y = center[1] + 0.5 * h
    bottom_y = center[1] - 0.5 * h
    pivot_rest: Vec3 = (center[0], top_y - pivot_from_top_frac * h, center[2])
    exit_rest: Vec3 = (center[0], bottom_y, center[2])

    g_pitch = _num(e.get("gimbal_pitch_deg"))
    g_yaw = _num(e.get("gimbal_yaw_deg"))
    if g_pitch is None:
        g_pitch = _num(act.get("gimbal_pitch_deg")) or 0.0
    if g_yaw is None:
        g_yaw = _num(act.get("gimbal_yaw_deg")) or 0.0

    pivot_core = _vec3(e.get("gimbal_pivot_local_m"))
    exit_core = _vec3(e.get("nozzle_exit_local_m"))
    exhaust_core = _vec3(e.get("exhaust_dir_body"))
    thrust_core = _vec3(e.get("thrust_dir_body"))

    pivot_local = body_to_render_local(pivot_core) if pivot_core is not None else pivot_rest
    exit_local_core = body_to_render_local(exit_core) if exit_core is not None else None

    source = "rest"
    exhaust_dir: Optional[Vec3] = None
    if exhaust_core is not None and _dot(exhaust_core, exhaust_core) > 1e-8:
        exhaust_dir = _norm(body_to_render_local(exhaust_core))
        source = "core_v3"
    elif thrust_core is not None and _dot(thrust_core, thrust_core) > 1e-8:
        exhaust_dir = _mul(_norm(body_to_render_local(thrust_core)), -1.0)
        source = "core_dir"
    elif abs(g_pitch) > 1e-9 or abs(g_yaw) > 1e-9:
        # core body X -> render X (pitch), core body Y -> render Z (yaw)
        q = q_mul(q_axis_angle((0.0, 0.0, 1.0), g_yaw), q_axis_angle((1.0, 0.0, 0.0), g_pitch))
        exhaust_dir = _norm(q_rotate(q, DOWN_LOCAL))
        source = "core_gimbal"
    if exhaust_dir is None:
        exhaust_dir = DOWN_LOCAL
        source = "rest"

    quat = q_from_to(DOWN_LOCAL, exhaust_dir)
    rest_rel = _sub(exit_rest, pivot_rest)
    exit_from_pivot = q_rotate(quat, _sub(exit_rest, pivot_local))
    exit_rotated = _add(pivot_local, exit_from_pivot)
    exit_local = exit_local_core if (exit_local_core is not None and source in ("core_v3", "core_dir")) else exit_rotated
    thrust_dir = _mul(exhaust_dir, -1.0)
    return EngineVisual(
        uid=int(uid),
        pivot_local=pivot_local,
        rest_exit_local=exit_rest,
        exit_local=exit_local,
        exhaust_dir_local=exhaust_dir,
        thrust_dir_local=thrust_dir,
        quat=quat,
        gimbal_pitch_deg=float(g_pitch),
        gimbal_yaw_deg=float(g_yaw),
        source=source,
    )


def engine_visuals_from_derived(
    derived: Optional[Dict[str, Any]],
    parts: Dict[int, Dict[str, Any]],
) -> Dict[int, EngineVisual]:
    """Build visuals for every engine entry in ``Derived.engines``.

    ``parts`` maps uid -> {"center": (x,y,z) rocket-local render, "height": float,
    "pivot_from_top_frac": float}.
    """
    out: Dict[int, EngineVisual] = {}
    d = derived if isinstance(derived, dict) else {}
    engines = d.get("engines")
    if not isinstance(engines, list):
        return out
    actuators = d.get("actuators") if isinstance(d.get("actuators"), dict) else None
    for e in engines:
        if not isinstance(e, dict):
            continue
        try:
            uid = int(e.get("uid", -1))
        except (TypeError, ValueError):
            continue
        info = parts.get(uid)
        if info is None:
            continue
        out[uid] = resolve_engine_visual(
            uid,
            e,
            part_center_local=info["center"],
            part_height=float(info["height"]),
            pivot_from_top_frac=float(info.get("pivot_from_top_frac", 0.5)),
            actuators=actuators,
        )
    return out