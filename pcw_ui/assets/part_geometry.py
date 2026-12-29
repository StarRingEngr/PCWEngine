"""Interface-first, clean part geometry specs (pure Python + numpy, no Qt).

Body frame: +X right, +Y up-in-plane, +Z along the stack from nose to tail (down on the
pad).  Every part is centred on its own bounding box: axial extent ``z ∈ [-h/2, +h/2]``
with ``h = manifest size.z``; radial extent is ``R = min(size.x, size.y)/2``.

A part is described once as a list of simple lathe/box/sphere primitives in body
coordinates.  The *same* primitive list feeds:

* the Qt Quick 3D primitive renderer (``render/primitives.py`` converts to Y-up local),
* the triangle mesh generator used by ``assets/geometry_check.py``, unit tests and the
  optional GLB cache.

Interface table (top = toward nose, z = -h/2; bottom = toward tail, z = +h/2):

======================  ==============================  ===============================
part                    top interface                   bottom interface
======================  ==============================  ===============================
parachute_canister      closed cap                      flat disc r = 0.35 m
capsule_mk2             flat mount r = 0.35 m           full ring r = 1.00 m on bottom plane
fuel_tank_medium        flat top r = 1.00 m             flat disc r = 0.90 m (short skirt)
engine_chem_m2          thrust plate r = 0.90 m         bell exit r = exit_radius_m at plane
crew_member             — (not rendered)                —
======================  ==============================  ===============================

Allowed overlap of neighbouring interfaces is 0–2 cm along Z (never a radial gap > 1 mm).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

# ---------------------------------------------------------------------- palette (own product look)
C_SHELL = "#E7EAEE"       # ceramic white hull
C_SHELL_WARM = "#E4DDCB"  # fibre-glass / parachute canister
C_ACCENT = "#4DA3FF"      # PCW blue accent
C_BAND = "#AEB9C6"        # hoop / ring band
C_STEEL = "#93A0B0"       # machined metal
C_STEEL_DARK = "#4C5866"  # frames / plates
C_GRAPHITE = "#2C343E"    # heat shield / throat
C_BELL = "#6B5F52"        # nozzle bell (heat-tinted alloy)
C_COPPER = "#B9733F"      # feed line / throat ring
C_GLASS = "#1B3B57"       # window strip
C_BOX = "#8A97A8"

PARACHUTE_WALL = 0.35
CAPSULE_TOP_MOUNT_R = 0.35
CAPSULE_BOTTOM_R = 1.00
TANK_TOP_R = 1.00
TANK_BOTTOM_R = 0.90
ENGINE_TOP_R = 0.90
DEFAULT_EXIT_RADIUS = 0.17
# v3 engine visual layout: the visible bell is shortened to ~0.78 m (was ~1.86 m).  The gimbal
# joint sits at the engine part centre (exactly the core's ``gimbal_pivot_local_m``), so the
# bell exit at rest lands on the bottom plane (the core's ``nozzle_exit_local_m``) and the
# swivel arm stays 1.45 m for the 2.9 m engine.  The upper half is the fixed mount (thrust
# plate / frame / powerhead / pump / thermal skirt); the lower half is the gimbal group
# (joint / feed neck / combustion chamber / shortened 0.78 m bell / exit lip).
ENGINE_BELL_LENGTH_M = 0.78
ENGINE_BELL_MAX_FRAC = 0.36
ENGINE_CHAMBER_MAX_RATIO = 0.16
ENGINE_PIVOT_DEFAULT_FRAC = 0.5  # gimbal pivot at part centre (matches core pivot)
GEOMETRY_VERSION = "v3"


# ---------------------------------------------------------------------- primitive helpers (body frame)
def _cyl(r: float, z0: float, z1: float, color: str, *, m: float = 0.25, ro: float = 0.45, e: float = 0.0, name: str = "cyl", x: float = 0.0, y: float = 0.0) -> Dict[str, Any]:
    if z1 < z0:
        z0, z1 = z1, z0
    return {"k": "cyl", "x": x, "y": y, "z0": z0, "z1": z1, "r_top": r, "r_bot": r, "c": color, "m": m, "ro": ro, "e": e, "name": name}


def _cone(r_top: float, r_bot: float, z0: float, z1: float, color: str, *, m: float = 0.35, ro: float = 0.4, e: float = 0.0, name: str = "cone", x: float = 0.0, y: float = 0.0) -> Dict[str, Any]:
    """Frustum/cone between z0 (top) and z1 (bottom); one of r_top/r_bot may be 0."""
    if z1 < z0:
        z0, z1, r_top, r_bot = z1, z0, r_bot, r_top
    return {"k": "cone", "x": x, "y": y, "z0": z0, "z1": z1, "r_top": r_top, "r_bot": r_bot, "c": color, "m": m, "ro": ro, "e": e, "name": name}


def _box(cx: float, cy: float, cz: float, sx: float, sy: float, sz: float, color: str, *, m: float = 0.4, ro: float = 0.45, e: float = 0.0, name: str = "box") -> Dict[str, Any]:
    return {"k": "box", "x": cx, "y": cy, "z": cz, "sx": sx, "sy": sy, "sz": sz, "c": color, "m": m, "ro": ro, "e": e, "name": name}


def _sphere(cx: float, cy: float, cz: float, dx: float, dy: float, dz: float, color: str, *, m: float = 0.2, ro: float = 0.4, e: float = 0.0, name: str = "sphere") -> Dict[str, Any]:
    return {"k": "sphere", "x": cx, "y": cy, "z": cz, "sx": dx, "sy": dy, "sz": dz, "c": color, "m": m, "ro": ro, "e": e, "name": name}


def _stepped_skirt(r_top: float, r_bot: float, z0: float, z1: float, color: str, steps: int = 4) -> List[Dict[str, Any]]:
    """Short converging skirt approximated by clean stacked cylinders (no protrusions)."""
    out: List[Dict[str, Any]] = []
    dz = (z1 - z0) / steps
    for i in range(steps):
        t0 = i / steps
        t1 = (i + 1) / steps
        r = r_top + (r_bot - r_top) * (0.5 * (t0 + t1))
        out.append(_cyl(r, z0 + i * dz, z0 + (i + 1) * dz, color, m=0.3, ro=0.42, name="skirt"))
    # exact interface disc at the bottom plane
    out[-1] = _cyl(r_bot, z1 - dz, z1, color, m=0.3, ro=0.42, name="skirt")
    return out


# ---------------------------------------------------------------------- part builders
def _parachute(size: Tuple[float, float, float]) -> List[Dict[str, Any]]:
    sx, sy, h = size
    R = min(sx, sy) * 0.5
    z0, z1 = -h * 0.5, h * 0.5
    cap_h = min(0.06, h * 0.18)
    return [
        _cyl(R, z0 + cap_h, z1, C_SHELL_WARM, m=0.12, ro=0.52, name="canister"),
        _cyl(R, z0, z0 + cap_h, C_STEEL, m=0.55, ro=0.35, name="top_ring"),
    ]


def _capsule(size: Tuple[float, float, float], top_r: float = CAPSULE_TOP_MOUNT_R) -> List[Dict[str, Any]]:
    sx, sy, h = size
    R = min(sx, sy) * 0.5
    z0, z1 = -h * 0.5, h * 0.5
    shield_h = min(0.16, h * 0.075)
    top_r = min(top_r, R * 0.98)
    z_shield_top = z1 - shield_h
    cone_h = z_shield_top - z0
    # cone flank: apex at the top plane, base radius R at the heat-shield seam
    z_cut = z0 + cone_h * (top_r / R)
    flank = _cone(0.0, R, z0, z_shield_top, C_SHELL, m=0.18, ro=0.32, name="flank")
    mount = _cyl(top_r, z0, z_cut + 0.004, C_SHELL, m=0.2, ro=0.34, name="top_mount")
    shield = _cyl(R, z_shield_top, z1, C_GRAPHITE, m=0.35, ro=0.55, name="heat_shield")
    # thin accent/window strip flush with the flank radius at its z
    prims: List[Dict[str, Any]] = [shield, flank, mount]
    def flank_r(z: float) -> float:
        return R * max(0.0, min(1.0, (z - z0) / cone_h))
    for zc, hgt, col, nm in ((z0 + cone_h * 0.30, min(0.10, cone_h * 0.06), C_ACCENT, "accent_band"),
                             (z0 + cone_h * 0.56, min(0.12, cone_h * 0.07), C_GLASS, "window_band"),
                             (z0 + cone_h * 0.74, min(0.05, cone_h * 0.035), C_BAND, "hatch_band")):
        # 4 mm proud of the flank surface at the band's mid height (no coplanar overlap)
        rr = flank_r(zc) + 0.004
        if rr < R - 0.001:
            prims.append(_cyl(rr, zc - hgt * 0.5, zc + hgt * 0.5, col, m=0.3 if col != C_GLASS else 0.25, ro=0.25 if col == C_GLASS else 0.4, e=0.25 if col == C_GLASS else 0.0, name=nm))
    return prims


def _tank(size: Tuple[float, float, float]) -> List[Dict[str, Any]]:
    sx, sy, h = size
    R = min(sx, sy) * 0.5
    z0, z1 = -h * 0.5, h * 0.5
    r_bot = min(TANK_BOTTOM_R, R) if R > 0.3 else R
    skirt_h = min(0.36, h * 0.12) if r_bot < R - 1e-6 else 0.0
    prims: List[Dict[str, Any]] = []
    if skirt_h > 0.0:
        prims.append(_cyl(R, z0, z1 - skirt_h, C_SHELL, m=0.2, ro=0.36, name="barrel"))
        prims.extend(_stepped_skirt(R, r_bot, z1 - skirt_h, z1, C_STEEL, steps=4))
    else:
        prims.append(_cyl(R, z0, z1, C_SHELL, m=0.2, ro=0.36, name="barrel"))
    # 1–2 proud hoop bands: 4 mm off the barrel surface (never coplanar → no z-fighting)
    for zc, nm in ((z0 + h * 0.30, "hoop_a"), (z0 + h * 0.70, "hoop_b")):
        if skirt_h > 0 and zc > z1 - skirt_h - 0.05:
            continue
        prims.append(_cyl(R + 0.004, zc - 0.025, zc + 0.025, C_BAND, m=0.3, ro=0.4, name=nm))
    return prims


def engine_layout(size: Tuple[float, float, float], exit_radius_m: float = DEFAULT_EXIT_RADIUS) -> Dict[str, Any]:
    """v3 engine layout in part-local body coordinates (z from top ``-h/2`` to bottom ``+h/2``).

    Hierarchy: fixed mount (thrust plate / thrust frame / powerhead / turbopump / thermal skirt)
    in the upper half → gimbal joint at ``pivot_z`` (= part centre, the core's gimbal pivot)
    → gimbal group (gimbal ball, feed neck, combustion chamber, short bell of ``bell_len``
    ≈ 0.78 m ending exactly on the bottom exit plane with radius ``exit_radius``).
    """
    sx, sy, h = float(size[0]), float(size[1]), float(size[2])
    R = min(sx, sy) * 0.5
    z0, z1 = -h * 0.5, h * 0.5
    r_exit = max(0.03, min(float(exit_radius_m), R * 0.9))
    bell_len = min(ENGINE_BELL_LENGTH_M, h * ENGINE_BELL_MAX_FRAC)
    chamber_len = min(0.40, h * ENGINE_CHAMBER_MAX_RATIO)
    # pivot = gimbal joint centre at the part centre → matches core gimbal_pivot_local_m;
    # the bell ends exactly on the bottom exit plane (pivot_z + bell_len + bell_offset == z1)
    pivot_z = 0.0
    bell_top = z1 - bell_len  # upper plane of the visible bell (below the chamber)
    return {
        "R": R,
        "z0": z0,
        "z1": z1,
        "height": h,
        "exit_radius": r_exit,
        "bell_len": bell_len,
        "bell_top": bell_top,
        "chamber_len": chamber_len,
        "pivot_z": pivot_z,
        "pivot_from_top_frac": (pivot_z - z0) / h,
    }


def engine_fixed_prims(size: Tuple[float, float, float], exit_radius_m: float = DEFAULT_EXIT_RADIUS) -> List[Dict[str, Any]]:
    """Fixed mount above the gimbal pivot (thrust plate / frame / powerhead / pump / skirt)."""
    sx, sy, h = size
    lay = engine_layout(size, exit_radius_m)
    R = lay["R"]
    z0, z1, pivot_z = lay["z0"], lay["z1"], lay["pivot_z"]
    plate_h = min(0.07, h * 0.03)
    z_frame_bot = z0 + 0.28 * h
    z_pump = z0 + 0.36 * h
    pump_sz = min(0.30, h * 0.09)
    pump_r = R * 0.40
    z_skirt_top = min(-0.06 * h, z_frame_bot + 0.04 * h)
    skirt_bot = pivot_z - 0.035
    # powerhead ends above the thermal skirt; skirt wraps the lower fixed mount down to the pivot
    z_head_bot = max(z_frame_bot + 0.02, z_skirt_top - 0.02)
    prims: List[Dict[str, Any]] = [
        _cyl(R, z0, z0 + plate_h, C_STEEL_DARK, m=0.55, ro=0.42, name="thrust_plate"),
        _cyl(R * 0.68, z0 + plate_h, z_frame_bot, C_STEEL_DARK, m=0.5, ro=0.42, name="thrust_frame"),
        _cyl(R * 0.46, z_frame_bot, z_head_bot, C_STEEL, m=0.6, ro=0.38, name="powerhead"),
        _box(R * 0.58, 0.0, min(z_pump, z_frame_bot - pump_sz * 0.5 - 0.01), pump_r, pump_r, pump_sz, C_STEEL_DARK, m=0.5, ro=0.42, name="turbopump"),
        _cyl(R * 0.62, z_skirt_top, skirt_bot, C_GRAPHITE, m=0.35, ro=0.5, name="thermal_skirt"),
        _cyl(R * 0.50, skirt_bot, pivot_z - 0.012, C_STEEL, m=0.55, ro=0.4, name="gimbal_mount"),
    ]
    return prims


def engine_gimbal_prims(size: Tuple[float, float, float], exit_radius_m: float = DEFAULT_EXIT_RADIUS) -> List[Dict[str, Any]]:
    """Gimbal group in **pivot-local** coordinates (origin at the pivot; +z toward the exit)."""
    lay = engine_layout(size, exit_radius_m)
    R = lay["R"]
    r_exit = lay["exit_radius"]
    bell_len = lay["bell_len"]
    bell_top = float(lay["bell_top"])
    chamber_len = lay["chamber_len"]
    ball_r = R * 0.24
    neck_top = min(bell_top * 0.45, 0.26)
    chamber_top = max(0.02, bell_top - chamber_len)
    neck_top = chamber_top + 0.02
    prims: List[Dict[str, Any]] = [
        _sphere(0.0, 0.0, 0.0, ball_r * 2.0, ball_r * 2.0, ball_r * 1.9, C_STEEL, m=0.65, ro=0.32, name="gimbal_joint"),
        _cyl(R * 0.28, -0.005, 0.04, C_STEEL, m=0.6, ro=0.4, name="gimbal_collar"),
        _cyl(R * 0.20, 0.015, neck_top, C_COPPER, m=0.7, ro=0.35, name="feed_neck"),
        _cyl(R * 0.31, chamber_top, bell_top - 0.008, C_COPPER, m=0.7, ro=0.35, name="chamber"),
        _cyl(R * 0.34, chamber_top, chamber_top + 0.055, C_STEEL, m=0.6, ro=0.38, name="chamber_cap"),
        _cone(R * 0.30, r_exit, bell_top, lay["z1"], C_BELL, m=0.72, ro=0.36, name="bell"),
        _cyl(r_exit, lay["z1"] - 0.03, lay["z1"], C_STEEL_DARK, m=0.6, ro=0.4, name="exit_lip"),
    ]
    return prims


def _engine(size: Tuple[float, float, float], exit_radius_m: float = DEFAULT_EXIT_RADIUS) -> List[Dict[str, Any]]:
    """Whole engine at rest pose (fixed mount + gimbal group placed at its pivot)."""
    lay = engine_layout(size, exit_radius_m)
    pivot_z = lay["pivot_z"]
    prims = engine_fixed_prims(size, exit_radius_m)
    for p in engine_gimbal_prims(size, exit_radius_m):
        q = dict(p)
        if "z0" in q:
            q["z0"] = q["z0"] + pivot_z
        if "z1" in q:
            q["z1"] = q["z1"] + pivot_z
        if "z" in q:
            q["z"] = q.get("z", 0.0) + pivot_z
        prims.append(q)
    return prims


def engine_gimbal_group(def_id: str, size: Sequence[float], exit_radius_m: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Split representation for the render layer: fixed mount prims + gimbal group + pivot."""
    if not str(def_id).startswith("engine"):
        return None
    dims = (float(size[0]), float(size[1]), float(size[2]))
    er = DEFAULT_EXIT_RADIUS if exit_radius_m is None or exit_radius_m <= 0 else float(exit_radius_m)
    lay = engine_layout(dims, er)
    return {
        "pivot_z": lay["pivot_z"],
        "pivot_from_top_frac": lay["pivot_from_top_frac"],
        "exit_radius": lay["exit_radius"],
        "bell_len": lay["bell_len"],
        "fixed": engine_fixed_prims(dims, er),
        "gimbal": engine_gimbal_prims(dims, er),
    }


def _generic_prims(def_id: str, role: str, size: Tuple[float, float, float], accent: str) -> List[Dict[str, Any]]:
    sx, sy, h = size
    R = min(sx, sy) * 0.5
    z0, z1 = -h * 0.5, h * 0.5
    role = role or "unknown"
    if role == "tank":
        return _tank((sx, sy, h))
    if role == "engine":
        return _engine((sx, sy, h), max(0.05, min(R * 0.35, 0.17)))
    if role == "command":
        return _capsule((sx, sy, h), R * 0.34)
    if role == "parachute":
        return _parachute((sx, sy, h))
    # structure / unknown: simple clean block with an accent edge
    return [
        _box(0.0, 0.0, 0.0, sx * 0.94, sy * 0.94, h * 0.94, C_BOX, m=0.35, ro=0.5, name="body"),
        _cyl(min(sx, sy) * 0.48, z0, z0 + min(0.05, h * 0.1), accent, m=0.3, ro=0.4, name="accent_ring"),
    ]


def part_primitives(
    def_id: str,
    size: Sequence[float],
    *,
    role: str = "",
    accent: str = "#8A97A8",
    exit_radius_m: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Primitive list (body frame) for a part of manifest ``size = (sx, sy, size_z)``."""
    sx, sy, h = float(size[0]), float(size[1]), float(size[2])
    sx = max(0.05, sx)
    sy = max(0.05, sy)
    h = max(0.05, h)
    dims = (sx, sy, h)
    if def_id == "parachute_canister":
        return _parachute(dims)
    if def_id in ("capsule_mk2",):
        return _capsule(dims)
    if def_id in ("capsule_mk1",):
        return _capsule(dims, min(CAPSULE_TOP_MOUNT_R, min(sx, sy) * 0.5 * 0.33))
    if def_id == "fuel_tank_medium":
        return _tank(dims)
    if def_id in ("fuel_tank_small", "fuel_tank_large"):
        return _tank(dims) if def_id == "fuel_tank_large" else [_cyl(min(sx, sy) * 0.5, -h * 0.5, h * 0.5, C_SHELL, m=0.2, ro=0.36, name="barrel")]
    if def_id == "engine_chem_m2":
        r_exit = DEFAULT_EXIT_RADIUS if exit_radius_m is None or exit_radius_m <= 0 else float(exit_radius_m)
        return _engine(dims, r_exit)
    if def_id == "engine_chem_m":
        return _engine(dims, 0.12)
    if def_id.startswith("engine"):
        return _engine(dims, max(0.05, min(min(sx, sy) * 0.5 * 0.35, 0.17)))
    return _generic_prims(def_id, role, dims, accent)


# ---------------------------------------------------------------------- declared interfaces
def interface_radii(def_id: str) -> Tuple[Optional[float], Optional[float]]:
    """(top_radius, bottom_radius) in metres; ``None`` = closed / not an interface."""
    return {
        "parachute_canister": (None, PARACHUTE_WALL),
        "capsule_mk2": (CAPSULE_TOP_MOUNT_R, CAPSULE_BOTTOM_R),
        "fuel_tank_medium": (TANK_TOP_R, TANK_BOTTOM_R),
        "engine_chem_m2": (ENGINE_TOP_R, None),
    }.get(def_id, (None, None))


# ---------------------------------------------------------------------- cross sections / solids
def _lathe_radius_at(p: Mapping[str, Any], z: float) -> Optional[float]:
    z0, z1 = p["z0"], p["z1"]
    if z < z0 - 1e-9 or z > z1 + 1e-9:
        return None
    t = 0.0 if abs(z1 - z0) < 1e-12 else (z - z0) / (z1 - z0)
    t = max(0.0, min(1.0, t))
    return p["r_top"] + (p["r_bot"] - p["r_top"]) * t


def section_radius_at(prims: Sequence[Mapping[str, Any]], z_local: float) -> float:
    """Outer radius of the solid cross-section at local plane ``z_local`` (0 if empty)."""
    best = 0.0
    for p in prims:
        if p["k"] in ("cyl", "cone"):
            r = _lathe_radius_at(p, z_local)
            if r is not None:
                cx, cy = p.get("x", 0.0), p.get("y", 0.0)
                best = max(best, r + math.hypot(cx, cy))
        elif p["k"] == "box":
            if abs(z_local - p["z"]) <= p["sz"] * 0.5 + 1e-9:
                best = max(best, math.hypot(p.get("x", 0.0), p.get("y", 0.0)) + 0.5 * min(p["sx"], p["sy"]))
        elif p["k"] == "sphere":
            dz = (z_local - p["z"]) / max(1e-9, p["sz"] * 0.5)
            if abs(dz) <= 1.0:
                k = math.sqrt(max(0.0, 1.0 - dz * dz))
                best = max(best, math.hypot(p.get("x", 0.0), p.get("y", 0.0)) + 0.5 * min(p["sx"], p["sy"]) * k)
    return best


def contains_point(prims: Sequence[Mapping[str, Any]], x: float, y: float, z: float, tol: float = 1e-6) -> bool:
    """Solid membership for a point in part-local body coordinates."""
    for p in prims:
        if p["k"] in ("cyl", "cone"):
            r = _lathe_radius_at(p, z)
            if r is None:
                continue
            if math.hypot(x - p.get("x", 0.0), y - p.get("y", 0.0)) <= r + tol:
                return True
        elif p["k"] == "box":
            if (abs(x - p["x"]) <= p["sx"] * 0.5 + tol and abs(y - p["y"]) <= p["sy"] * 0.5 + tol and abs(z - p["z"]) <= p["sz"] * 0.5 + tol):
                return True
        elif p["k"] == "sphere":
            ex, ey, ez = p["sx"] * 0.5, p["sy"] * 0.5, p["sz"] * 0.5
            if ex > 1e-9 and ey > 1e-9 and ez > 1e-9:
                d = ((x - p["x"]) / ex) ** 2 + ((y - p["y"]) / ey) ** 2 + ((z - p["z"]) / ez) ** 2
                if d <= 1.0 + tol:
                    return True
    return False


# ---------------------------------------------------------------------- tessellation (numpy)
def tessellate(prims: Sequence[Mapping[str, Any]], segments: int = 48):
    """Triangle mesh (verts Nx3 float64, faces Mx3 int32) in body coordinates."""
    import numpy as np

    verts: List[List[float]] = []
    faces: List[List[int]] = []

    def add_ring(cx: float, cy: float, r: float, z: float, n: int) -> int:
        base = len(verts)
        if r <= 1e-9:
            verts.append([cx, cy, z])
            return base
        for i in range(n):
            a = 2.0 * math.pi * i / n
            verts.append([cx + r * math.cos(a), cy + r * math.sin(a), z])
        return base

    def stitch_rings(a: int, ra: float, b: int, rb: float, n: int) -> None:
        if ra <= 1e-9 and rb <= 1e-9:
            return
        if ra <= 1e-9:
            for i in range(n):
                faces.append([a, b + (i + 1) % n, b + i])
        elif rb <= 1e-9:
            for i in range(n):
                faces.append([a + i, a + (i + 1) % n, b])
        else:
            for i in range(n):
                j = (i + 1) % n
                faces.append([a + i, a + j, b + j])
                faces.append([a + i, b + j, b + i])

    def add_disc(cx: float, cy: float, r: float, z: float, n: int, up: bool) -> None:
        if r <= 1e-9:
            return
        c = len(verts)
        verts.append([cx, cy, z])
        base = len(verts)
        for i in range(n):
            a = 2.0 * math.pi * i / n
            verts.append([cx + r * math.cos(a), cy + r * math.sin(a), z])
        for i in range(n):
            j = (i + 1) % n
            if up:
                faces.append([c, base + i, base + j])
            else:
                faces.append([c, base + j, base + i])

    for p in prims:
        k = p["k"]
        if k in ("cyl", "cone"):
            cx, cy = p.get("x", 0.0), p.get("y", 0.0)
            z0, z1 = p["z0"], p["z1"]
            rt, rb = p["r_top"], p["r_bot"]
            top = add_ring(cx, cy, rt, z0, segments)
            bot = add_ring(cx, cy, rb, z1, segments)
            stitch_rings(top, rt, bot, rb, segments)
            add_disc(cx, cy, rt, z0, segments, up=False)
            add_disc(cx, cy, rb, z1, segments, up=True)
        elif k == "box":
            cx, cy, cz = p["x"], p["y"], p["z"]
            hx, hy, hz = p["sx"] * 0.5, p["sy"] * 0.5, p["sz"] * 0.5
            base = len(verts)
            for dz in (-hz, hz):
                for dy in (-hy, hy):
                    for dx in (-hx, hx):
                        verts.append([cx + dx, cy + dy, cz + dz])
            for f in ((0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
                      (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)):
                faces.append([base + f[0], base + f[1], base + f[2]])
        elif k == "sphere":
            cx, cy, cz = p["x"], p["y"], p["z"]
            rx, ry, rz = p["sx"] * 0.5, p["sy"] * 0.5, p["sz"] * 0.5
            lat = max(6, segments // 3)
            base = len(verts)
            for i in range(lat + 1):
                th = math.pi * i / lat
                for j in range(segments):
                    ph = 2.0 * math.pi * j / segments
                    verts.append([cx + rx * math.sin(th) * math.cos(ph), cy + ry * math.sin(th) * math.sin(ph), cz + rz * math.cos(th)])
            for i in range(lat):
                for j in range(segments):
                    a = base + i * segments + j
                    b = base + i * segments + (j + 1) % segments
                    c = base + (i + 1) * segments + (j + 1) % segments
                    d2 = base + (i + 1) * segments + j
                    faces.append([a, b, c])
                    faces.append([a, c, d2])
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int32)


def mesh_bounds(prims: Sequence[Mapping[str, Any]], segments: int = 48) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    v, _ = tessellate(prims, segments=segments)
    return (tuple(float(x) for x in v.min(axis=0)), tuple(float(x) for x in v.max(axis=0)))  # type: ignore[return-value]