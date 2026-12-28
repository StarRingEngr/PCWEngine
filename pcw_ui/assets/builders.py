"""Procedural high-detail part / launch-site mesh builders for PCWEngine.

Every builder is parametric in the manifest visual bounding box ``(wx, wz, h)``
(metres: X width, Z depth, Y axial length, centred at the origin) so the generated GLB
always fits the craft manifest exactly.  Material names refer to :func:`base_materials`.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import textures as tex
from .meshkit import (
    Geom,
    Material,
    MeshBuilder,
    box,
    cyl_patch,
    cylinder,
    disc,
    grid_plane,
    lathe,
    loft_conical_patch,
    pipe,
    rot_x,
    rot_y,
    rot_z,
    sphere,
    torus,
    write_glb,
)


# ---------------------------------------------------------------------- materials
def _hex(h: str) -> Tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def base_materials() -> Dict[str, Material]:
    tex_cache: Dict[str, bytes] = {}

    def png(key: str, maker) -> bytes:
        if key not in tex_cache:
            tex_cache[key] = maker()
        return tex_cache[key]

    m: Dict[str, Material] = {
        # vehicle
        "hull_silver": Material("hull_silver", "#D9E1EA", 0.78, 0.30),
        "hull_white": Material("hull_white", "#ECEFF3", 0.22, 0.34),
        "hull_band": Material("hull_band", "#EF7429", 0.28, 0.40),
        "hull_band_cyan": Material("hull_band_cyan", "#22A9CF", 0.35, 0.34),
        "steel_bright": Material("steel_bright", "#C6CFD9", 0.92, 0.22),
        "steel_mid": Material("steel_mid", "#8A95A3", 0.86, 0.36),
        "steel_dark": Material("steel_dark", "#4A5462", 0.80, 0.46),
        "frame_dark": Material("frame_dark", "#333B45", 0.74, 0.52),
        "ablator": Material("ablator", "#2B2E34", 0.18, 0.86),
        "ablator_rib": Material("ablator_rib", "#3D424B", 0.35, 0.72),
        "glass_blue": Material("glass_blue", "#12283F", 0.90, 0.06),
        "nozzle_outer": Material("nozzle_outer", "#3D434D", 0.90, 0.36),
        "nozzle_inner": Material("nozzle_inner", "#5A4438", 0.55, 0.50, emissive="#33180A", emissive_strength=0.9, double_sided=True),
        "nozzle_rib": Material("nozzle_rib", "#586170", 0.90, 0.34),
        "copper": Material("copper", "#B06A3E", 0.90, 0.30),
        "ceramic_white": Material("ceramic_white", "#E3E6EA", 0.08, 0.48),
        "orange_alarm": Material("orange_alarm", "#E8502A", 0.20, 0.42),
        "paint_white": Material("paint_white", "#F2F4F6", 0.05, 0.55),
        # pad / site
        "pad_concrete": Material("pad_concrete", "#FFFFFF", 0.0, 0.92, texture_png=png("concrete", lambda: tex.png_bytes(tex.concrete_rgb(512))), texture_name="concrete"),
        "hazard": Material("hazard", "#FFFFFF", 0.08, 0.62, texture_png=png("hazard", lambda: tex.png_bytes(tex.hazard_rgb(256))), texture_name="hazard"),
        "terrain": Material("terrain", "#FFFFFF", 0.0, 0.96, texture_png=png("grass", lambda: tex.png_bytes(tex.grass_rgb(512))), texture_name="grass"),
        "trench_dark": Material("trench_dark", "#22262C", 0.35, 0.82),
        "pad_steel": Material("pad_steel", "#6F7A86", 0.80, 0.44),
        "clamp_amber": Material("clamp_amber", "#EFA826", 0.45, 0.40),
        "beacon": Material("beacon", "#FF9A3D", 0.2, 0.4, emissive="#FF7A1A", emissive_strength=2.0),
        "tower_steel": Material("tower_steel", "#98A4B1", 0.80, 0.40),
        "tower_dark": Material("tower_dark", "#4C5866", 0.75, 0.50),
        "safety_yellow": Material("safety_yellow", "#F0B138", 0.30, 0.48),
        "deck": Material("deck", "#59636E", 0.60, 0.58),
        "hills": Material("hills", "#7E98B0", 0.0, 1.0),
        "hills_near": Material("hills_near", "#6E8B7E", 0.0, 1.0),
        # decals
        "decal_tank_medium": Material("decal_tank_medium", "#FFFFFF", 0.0, 0.42, alpha_mode="BLEND", texture_png=tex.text_decal_png("PCWM-01", "FUEL TANK · MEDIUM"), texture_name="decal_medium"),
        "decal_tank_small": Material("decal_tank_small", "#FFFFFF", 0.0, 0.42, alpha_mode="BLEND", texture_png=tex.text_decal_png("PCWS-01", "FUEL TANK · SMALL", size=(640, 192)), texture_name="decal_small"),
        "decal_capsule": Material("decal_capsule", "#FFFFFF", 0.0, 0.42, alpha_mode="BLEND", texture_png=tex.text_decal_png("MK·II", "PCWENGINE", fg=(38, 48, 62), bar=(239, 116, 41), size=(512, 192)), texture_name="decal_capsule"),
    }
    return m


def used_materials(b: MeshBuilder, pal: Dict[str, Material]) -> Dict[str, Material]:
    return {name: pal[name] for name in b.buckets.keys() if name in pal}


# ---------------------------------------------------------------------- frame helpers
def _normalize(v: Sequence[float]) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(a)
    return a / n if n > 1e-12 else a


def frame_z(n: Sequence[float], up: Sequence[float] = (0.0, 1.0, 0.0)) -> np.ndarray:
    """Rotation matrix whose local +Z maps to ``n`` (local +Y stays as close to ``up`` as possible)."""
    z = _normalize(n)
    upv = np.asarray(up, dtype=np.float64)
    x = np.cross(upv, z)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross(np.array([1.0, 0.0, 0.0]), z)
    x = _normalize(x)
    y = np.cross(z, x)
    return np.stack([x, y, z], axis=1)


def frame_y(axis: Sequence[float], hint: Sequence[float] = (1.0, 0.0, 0.0)) -> np.ndarray:
    """Rotation matrix whose local +Y maps to ``axis``."""
    y = _normalize(axis)
    h = np.asarray(hint, dtype=np.float64)
    x = np.cross(h, y)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross(np.array([0.0, 0.0, 1.0]), y)
    x = _normalize(x)
    z = np.cross(x, y)
    return np.stack([x, y, z], axis=1)


def oriented_cylinder(p0: Sequence[float], p1: Sequence[float], radius: float, seg: int = 12, bevel: float = 0.01) -> Geom:
    p0 = np.asarray(p0, dtype=np.float64)
    p1 = np.asarray(p1, dtype=np.float64)
    d = p1 - p0
    L = float(np.linalg.norm(d))
    g = cylinder(radius, L, segments=seg, bevel=bevel)
    return g.transformed(frame_y(d), (p0 + p1) * 0.5)


def _dome(r: float, y: float, h: float, steps: int = 10, sign: float = 1.0) -> List[Tuple[float, float]]:
    """Quarter-ellipse profile from pole (r=0) to rim (r=R); sign=+1 dome rises, -1 falls."""
    pts = []
    for k in range(steps + 1):
        t = (math.pi / 2) * k / steps
        pts.append((r * math.sin(t), y + sign * h * (1.0 - math.cos(t))))
    return pts


def _arc_oriented(az: float, r: float, y: float) -> Tuple[float, float, float]:
    return (r * math.sin(az), y, r * math.cos(az))


# ---------------------------------------------------------------------- fuel tanks
def build_fuel_tank(b: MeshBuilder, wx: float, wz: float, h: float, style: str = "medium") -> None:
    R = min(wx, wz) * 0.5
    s = R / 1.0
    y0, y1 = -h * 0.5, h * 0.5
    dh = min(0.42 * R, 0.15 * h)
    yb, yt = y0 + dh, y1 - dh
    body_h = yt - yb

    dome_mat = "hull_silver" if style == "medium" else "steel_bright"
    paint_mat = "hull_white" if style == "medium" else "hull_silver"

    # domes (metal) + painted barrel
    b.add(dome_mat, lathe(_dome(R, y0, dh, 12, +1.0), segments=56, v_scale=1.0))
    b.add(paint_mat, lathe([(R, yb), (R, yt)], segments=56, sharp={0, 1}, v_scale=1.0))
    b.add(dome_mat, lathe([(R * math.sin(math.pi / 2 * (1 - k / 12)), yt + dh * (1.0 - math.cos(math.pi / 2 * (1 - k / 12)))) for k in range(13)], segments=56, v_scale=1.0))

    # seam beads at dome joints + reinforcement hoops
    for yy in (yb, yt):
        b.add("steel_mid", torus(R + 0.012 * s, 0.030 * s, yy, seg=56, tube_seg=10))
    hoop_ys = [yb + body_h * 0.24, yb + body_h * 0.76]
    if style != "small":
        hoop_ys.insert(1, yb + body_h * 0.50)
    for i, yy in enumerate(hoop_ys):
        b.add("steel_mid", torus(R + 0.016 * s, 0.030 * s, yy, seg=56, tube_seg=10))
        b.add("steel_dark", torus(R + 0.006 * s, 0.012 * s, yy + 0.055 * s, seg=56, tube_seg=8))

    # identification bands (orange wide + cyan thin) near the top of the barrel
    band_top = yt - 0.10 * body_h
    band_h = min(0.36 * s, 0.14 * body_h)
    band_bot = band_top - band_h
    rb = R + 0.010 * s
    b.add("hull_band", lathe([(R + 0.004 * s, band_bot - 0.03 * s), (rb, band_bot), (rb, band_top), (R + 0.004 * s, band_top + 0.03 * s)], segments=56, sharp={0, 1, 2, 3}))
    cy0 = band_bot - 0.085 * s
    b.add("hull_band_cyan", lathe([(rb - 0.002 * s, cy0 - 0.018 * s), (rb - 0.002 * s, cy0 + 0.018 * s)], segments=56, sharp={0, 1}))

    # cable raceway on the +X flank
    race_h = 0.62 * body_h
    b.add("steel_mid", box((R + 0.035 * s, 0.0, 0.0), (0.085 * s, race_h, 0.14 * s)))
    for k in (-0.22, 0.0, 0.22):
        b.add("steel_dark", box((R + 0.06 * s, k * body_h, 0.0), (0.07 * s, 0.06 * s, 0.20 * s)))

    # external propellant lines (two flanks, back side)
    for az_deg, rad, mat, off in ((152.0, 0.036 * s, "copper", 0.055 * s), (176.0, 0.030 * s, "steel_bright", 0.050 * s)):
        az = math.radians(az_deg)
        ys = np.linspace(y0 + 0.06 * s, y1 - 0.06 * s, 10)
        pts = []
        for i, yy in enumerate(ys):
            rr = R * math.sqrt(max(0.05, 1.0 - ((max(yb - yy, 0.0) if yy < yb else (yy - yt if yy > yt else 0.0)) / dh) ** 2)) + off
            pts.append(_arc_oriented(az, rr, float(yy)))
        b.add(mat, pipe(pts, rad, seg=8, caps=False))
    if style != "small":
        for k in (-0.3, -0.1, 0.1, 0.3):
            b.add("steel_dark", box((R * math.sin(math.radians(164)) + 0.03, k * body_h, R * math.cos(math.radians(164)) + 0.03), (0.24 * s, 0.04 * s, 0.16 * s), matrix=rot_y(math.radians(164))))

    # service ladder (medium only)
    if style == "medium":
        az = math.radians(-108.0)
        for da in (-0.085, 0.085):
            a = az + da
            b.add("safety_yellow", pipe([_arc_oriented(a, R + 0.045 * s, yy) for yy in np.linspace(yb + 0.10 * s, yt - 0.15 * s, 6)], 0.017 * s, seg=6, caps=False))
        for k in range(8):
            yy = yb + 0.14 * s + k * (body_h - 0.34 * s) / 7.0
            m = rot_y(az + math.pi / 2) @ rot_x(math.pi / 2)
            b.add("safety_yellow", cylinder(0.013 * s, 0.18 * s, center=_arc_oriented(az, R + 0.055 * s, float(yy)), segments=6, matrix=m))

    # collars top (capsule seat) / bottom (engine mount)
    b.add("steel_dark", cylinder(R * 0.36, 0.10 * s, center=(0.0, y1 - 0.035 * s, 0.0), segments=40, bevel=0.02 * s))
    b.add("steel_mid", torus(R * 0.36, 0.026 * s, y1 - 0.085 * s, seg=36, tube_seg=8))
    b.add("steel_dark", cylinder(R * 0.45, 0.11 * s, center=(0.0, y0 + 0.04 * s, 0.0), segments=40, bevel=0.02 * s))
    b.add("steel_mid", torus(R * 0.45, 0.026 * s, y0 + 0.095 * s, seg=36, tube_seg=8))

    # decal marking (front flank facing the hero camera)
    if style in ("medium", "small"):
        decal_mat = "decal_tank_medium" if style == "medium" else "decal_tank_small"
        y_hi = band_bot - 0.20 * s
        y_lo = y_hi - (0.78 * s if style == "medium" else 0.50 * s)
        az_c = math.radians(24.0)
        width_world = 0.90 * s if style == "medium" else 0.56 * s
        az_w = width_world / (R + 0.002 * s)
        b.add(decal_mat, cyl_patch(R + 0.004 * s, y_hi, y_lo, az_c, az_w, seg=16))


def build_generic_tank(b: MeshBuilder, wx: float, wz: float, h: float, accent: str) -> None:
    R = min(wx, wz) * 0.5
    s = R / 1.0
    y0, y1 = -h * 0.5, h * 0.5
    dh = min(0.35 * R, 0.16 * h)
    yb, yt = y0 + dh, y1 - dh
    b.add("steel_bright", lathe(_dome(R, y0, dh, 10, +1.0), segments=44))
    b.add("hull_white", lathe([(R, yb), (R, yt)], segments=44, sharp={0, 1}))
    b.add("steel_bright", lathe([(R * math.cos(math.pi / 2 * k / 10), yt + dh * math.sin(math.pi / 2 * k / 10)) for k in range(11)], segments=44))
    b.add("g_accent", lathe([(R + 0.012 * s, yt - 0.30 * s), (R + 0.012 * s, yt - 0.12 * s)], segments=44, sharp={0, 1}))
    for yy in (yb, yt):
        b.add("steel_mid", torus(R + 0.01 * s, 0.028 * s, yy, seg=44, tube_seg=8))
    b.add("steel_dark", cylinder(R * 0.4, 0.10 * s, center=(0.0, y1 - 0.03 * s, 0.0), segments=32))


# ---------------------------------------------------------------------- capsules
def _add_window(b: MeshBuilder, az: float, y: float, r: float, rx: float, ry: float, tilt: float = 0.0) -> None:
    """A framed glass window pod mounted on a conical flank."""
    n = _normalize((math.sin(az) * math.cos(tilt), math.sin(tilt), math.cos(az) * math.cos(tilt)))
    M = frame_z(n)
    c = np.asarray(_arc_oriented(az, r, y))
    # dark frame slab
    b.add("frame_dark", sphere(rx * 1.26, ry * 1.20, 0.045, center=(0.0, 0.0, 0.0), seg=24, rings=12).transformed(M, c + n * 0.004))
    # glass lens
    b.add("glass_blue", sphere(rx, ry, 0.075, center=(0.0, 0.0, 0.0), seg=24, rings=12).transformed(M, c + n * 0.022))
    # inner bright reflection highlight
    b.add("steel_bright", sphere(rx * 0.34, ry * 0.30, 0.028, center=(0.0, 0.0, 0.0), seg=14, rings=8).transformed(M, c + n * 0.070 + np.asarray([-rx * 0.28, ry * 0.30, 0.0])))


def build_capsule(b: MeshBuilder, wx: float, wz: float, h: float, variant: str = "mk2") -> None:
    R = min(wx, wz) * 0.5
    s = R / 1.0
    y0, y1 = -h * 0.5, h * 0.5
    hs = 0.085 * h  # heat-shield dome rise

    # heat shield (bottom ablator dome with ablation ribs)
    shield = _dome(R, y0, hs, 14, +1.0)
    b.add("ablator", lathe(shield, segments=56, v_scale=1.0))
    for frac in (0.30, 0.55, 0.78):
        rr = R * frac
        t = math.asin(min(0.999, frac))
        yy = y0 + hs * (1.0 - math.cos(t)) + 0.004
        b.add("ablator_rib", torus(rr, 0.022 * s, yy, seg=56, tube_seg=8))
    ys0 = y0 + hs
    ys1 = ys0 + 0.065 * h
    b.add("steel_mid", lathe([(R, ys0), (R, ys1)], segments=56, sharp={0, 1}))
    b.add("steel_dark", torus(R + 0.012 * s, 0.034 * s, ys0 + 0.012 * s, seg=56, tube_seg=10))
    b.add("hull_band_cyan", lathe([(R + 0.008 * s, ys1 - 0.115 * s), (R + 0.008 * s, ys1 - 0.07 * s)], segments=56, sharp={0, 1}))

    # conical / ogive pressure hull
    if variant == "mk2":
        r_nose = 0.50 * R
        y_shoulder = y1 - 0.145 * h
        hull_top = "hull_silver"
    else:
        r_nose = 0.26 * R
        y_shoulder = y1 - 0.20 * h
        hull_top = "hull_silver"
    cone_pts = []
    steps = 26
    for k in range(steps + 1):
        u = k / steps
        yy = ys1 + (y_shoulder - ys1) * u
        rr = R + (r_nose - R) * (u ** 0.88)
        cone_pts.append((rr, yy))
    b.add(hull_top, lathe(cone_pts, segments=56, v_scale=1.0))
    b.add("steel_mid", torus(R + 0.006 * s, 0.024 * s, ys1, seg=56, tube_seg=8))

    # shoulder dome + nose / docking interface
    if variant == "mk2":
        r_neck = 0.36 * R
        y_neck = y1 - 0.075 * h
        dome_pts = []
        for k in range(1, 11):
            a = (math.pi / 2) * k / 10
            dome_pts.append((r_neck + (r_nose - r_neck) * math.cos(a) ** 0.85, y_shoulder + (y_neck - y_shoulder) * math.sin(a)))
        b.add("hull_silver", lathe([(r_nose, y_shoulder)] + dome_pts, segments=56))
        b.add("steel_bright", lathe([(r_neck, y_neck), (r_neck, y1 - 0.035 * s)], segments=56, sharp={0, 1}))
        b.add("steel_bright", torus(r_neck, 0.045 * s, y1 - 0.035 * s, seg=48, tube_seg=12))
        b.add("steel_dark", disc(r_neck - 0.02 * s, y1 - 0.062 * s, up=True, segments=40))
        b.add("steel_dark", torus(r_neck * 0.52, 0.03 * s, y1 - 0.052 * s, seg=32, tube_seg=8))
    else:
        r_nose_cap = r_nose * 0.92
        y_cap = y_shoulder + 0.055 * h
        dome_pts = [(r_nose + (r_nose_cap - r_nose) * k / 8, y_shoulder + (y_cap - y_shoulder) * k / 8) for k in range(1, 9)]
        top_pts = _dome(r_nose_cap, y_cap, y1 - y_cap, 10, +1.0)
        b.add("hull_silver", lathe([(r_nose, y_shoulder)] + dome_pts + top_pts[1:], segments=56))
        b.add("steel_bright", torus(r_nose_cap + 0.005, 0.03 * s, y_cap, seg=44, tube_seg=8))

    # windows on the camera-facing cone flank
    slope_tilt = math.atan2(R - r_nose, y_shoulder - ys1)
    y_w = ys1 + 0.52 * (y_shoulder - ys1)
    r_w = R + (r_nose - R) * (0.52 ** 0.88)
    for az_deg in ((-24.0, 24.0) if variant == "mk2" else (-26.0, 26.0)):
        _add_window(b, math.radians(az_deg), y_w, r_w, 0.165 * s, 0.20 * s, slope_tilt)
    # hatch outline on the rear flank
    _add_window(b, math.radians(168.0), ys1 + 0.42 * (y_shoulder - ys1), R + (r_nose - R) * (0.42 ** 0.88) + 0.004, 0.24 * s, 0.34 * s, slope_tilt)

    # RCS thruster pods (4 azimuths)
    y_rcs = ys1 + 0.08 * (y_shoulder - ys1)
    r_rcs = R + (r_nose - R) * (0.08 ** 0.88)
    for az_deg in (45.0, 135.0, 225.0, 315.0):
        az = math.radians(az_deg)
        n = _normalize((math.sin(az), 0.0, math.cos(az)))
        M = frame_z(n)
        c = np.asarray(_arc_oriented(az, r_rcs + 0.035 * s, y_rcs))
        b.add("steel_dark", box((0.0, 0.0, 0.0), (0.22 * s, 0.26 * s, 0.13 * s)).transformed(M, c))
        for dy in (-0.17, 0.17):
            c2 = c + np.asarray([0.0, dy * s, 0.0]) + n * 0.07 * s
            b.add("steel_mid", cylinder(0.055 * s, 0.09 * s, segments=14, bevel=0.012).transformed(M @ rot_x(math.pi / 2), c2))

    # longitudinal stringers / panel seams along the cone
    for k in range(12):
        az = math.radians(k * 30.0 + 15.0)
        pts = []
        for j in range(9):
            u = 0.04 + 0.90 * j / 8
            rr = R + (r_nose - R) * (u ** 0.88) + 0.012 * s
            pts.append(_arc_oriented(az, rr, ys1 + (y_shoulder - ys1) * u))
        b.add("steel_mid", pipe(pts, 0.015 * s, seg=6, caps=False))

    # capsule marking decal (front flank, above windows)
    if variant == "mk2":
        y_hi = y_shoulder + 0.045 * h
        y_lo = y_hi - 0.19 * s
        r_hi = R + (r_nose - R) * (((y_hi - ys1) / (y_shoulder - ys1)) ** 0.88) + 0.012
        r_lo = R + (r_nose - R) * (((y_lo - ys1) / (y_shoulder - ys1)) ** 0.88) + 0.012
        # decal on the neck-side shoulder ring: use a short cylinder patch on a thin collar
        b.add("steel_dark", lathe([(r_nose + 0.004 * s, y_shoulder - 0.005 * h), (r_nose + 0.004 * s, y_shoulder + 0.075 * h)], segments=56, sharp={0, 1}))
    # lower equipment ring bolts
    for k in range(20):
        az = 2 * math.pi * k / 20
        b.add("steel_dark", cylinder(0.022 * s, 0.03 * s, center=_arc_oriented(az, R + 0.016 * s, ys0 + 0.02 * h), segments=8))


def build_generic_capsule(b: MeshBuilder, wx: float, wz: float, h: float, accent: str) -> None:
    R = min(wx, wz) * 0.5
    y0, y1 = -h * 0.5, h * 0.5
    hs = 0.10 * h
    b.add("ablator", lathe(_dome(R, y0, hs, 10, +1.0), segments=40))
    prof = []
    for k in range(17):
        a = math.pi * k / 16
        prof.append((R * math.sin(a) ** 0.9, y0 + hs + (h - hs) * (0.5 - 0.5 * math.cos(a))))
    b.add("g_hull", lathe(prof, segments=40))
    b.add("g_accent", torus(R * 0.82, 0.03, y0 + 0.24 * h, seg=40, tube_seg=8))
    b.add("steel_dark", disc(R * 0.30, y1 - 0.01, up=True, segments=24))


# ---------------------------------------------------------------------- engines
def build_engine(b: MeshBuilder, wx: float, wz: float, h: float, variant: str = "m2") -> None:
    R = min(wx, wz) * 0.5
    y0, y1 = -h * 0.5, h * 0.5
    big = variant == "m2"
    Re = R * 0.955
    Rt = R * (0.215 if big else 0.24)
    Hn = h * (0.60 if big else 0.56)  # nozzle length from exit plane to throat
    y_th = y0 + Hn
    shrink = R / 0.90 if big else R / 0.5

    def bell_r(u: float) -> float:
        # u = 0 throat .. 1 exit
        return Rt + (Re - Rt) * (u ** 0.66)

    # nozzle outer wall (exit -> throat)
    prof_out = [(bell_r(1.0 - k / 22), y0 + Hn * k / 22) for k in range(23)]
    b.add("nozzle_outer", lathe(prof_out, segments=64, v_scale=1.0))
    # nozzle inner wall (throat -> exit, normals facing the axis so the glowing cavity shows)
    prof_in = [(bell_r(1.0 - k / 22) * 0.93, y0 + Hn * k / 22 + 0.004) for k in range(22, -1, -1)]
    b.add("nozzle_inner", lathe(prof_in, segments=64, v_scale=1.0))
    # exit lip + stiffening hoops
    b.add("steel_bright", torus(Re, 0.030 * shrink, y0 + 0.030 * shrink, seg=64, tube_seg=10))
    for u in (0.22, 0.48):
        yy = y0 + Hn * u
        b.add("steel_dark", torus(bell_r(u) + 0.012 * shrink, 0.020 * shrink, yy, seg=64, tube_seg=8))
    # regenerative cooling ribs along the bell
    nribs = 20 if big else 12
    for k in range(nribs):
        az = 2 * math.pi * k / nribs + 0.08
        pts = []
        for j in range(10):
            u = 0.06 + 0.90 * j / 9
            yy = y0 + Hn * u
            rr = bell_r(u) + 0.014 * shrink
            pts.append(_arc_oriented(az, rr, yy))
        b.add("nozzle_rib", pipe(pts, 0.011 * shrink, seg=5, caps=False))

    # combustion chamber + injector dome
    r_ch = 0.30 * R if big else 0.32 * R
    y_ch0 = y_th - 0.055 * h
    y_ch1 = y_th + 0.14 * h
    b.add("steel_dark", cylinder(r_ch, y_ch1 - y_ch0, center=(0.0, (y_ch0 + y_ch1) * 0.5, 0.0), segments=48, bevel=0.03 * shrink))
    # main propellant manifold torus around the throat
    b.add("steel_bright", torus(r_ch * 1.22, 0.075 * shrink, y_th - 0.015 * h, seg=56, tube_seg=14))
    b.add("copper", torus(r_ch * 1.22, 0.028 * shrink, y_th + 0.010 * h, seg=56, tube_seg=8))
    # injector bolts ring
    for k in range(14):
        az = 2 * math.pi * k / 14
        b.add("steel_mid", cylinder(0.024 * shrink, 0.055 * shrink, center=_arc_oriented(az, r_ch * 0.92, y_ch1 + 0.012 * h), segments=8))

    # turbopump assembly (big engines only)
    y_pump = y_ch1 + 0.10 * h
    if big:
        p_az = math.radians(72.0)
        p_r = R * 0.44
        pc = _arc_oriented(p_az, p_r, y_pump)
        pr = 0.115 * shrink + 0.02
        b.add("steel_bright", cylinder(pr, 0.24 * h * 0.95, center=pc, segments=32, bevel=0.035 * shrink))
        b.add("steel_dark", cylinder(pr * 1.12, 0.075 * shrink, center=(pc[0], pc[1] - 0.24 * h * 0.47, pc[2]), segments=32, bevel=0.02))
        b.add("copper", torus(pr * 1.04, 0.028 * shrink, pc[1] + 0.02 * h, seg=32, tube_seg=8))
        b.add("steel_mid", torus(pr * 1.02, 0.020 * shrink, pc[1] - 0.05 * h, seg=32, tube_seg=8))
        # turbine exhaust duct into the nozzle
        duct = [pc, (pc[0], pc[1] - 0.13 * h, pc[2]), _arc_oriented(math.radians(52), R * 0.62, y_th + 0.045 * h), _arc_oriented(math.radians(40), bell_r(0.34) + 0.03, y0 + Hn * 0.34)]
        b.add("steel_mid", pipe(duct, 0.045 * shrink, seg=10))
        # second small pump / valve block
        qc = _arc_oriented(math.radians(118.0), R * 0.40, y_ch1 + 0.065 * h)
        b.add("steel_dark", box(qc, (0.17 * shrink, 0.22 * shrink, 0.15 * shrink)))
        b.add("copper", cylinder(0.045 * shrink, 0.10 * shrink, center=(qc[0], qc[1] + 0.12 * shrink, qc[2]), segments=18, bevel=0.012))
        # propellant feed lines from the top frame down to the manifold / pump
        for az_deg, rad, mat in ((205.0, 0.036 * shrink, "steel_bright"), (238.0, 0.030 * shrink, "copper")):
            az = math.radians(az_deg)
            pts = [
                _arc_oriented(az, R * 0.52, y1 - 0.055 * h),
                _arc_oriented(az, R * 0.66, y1 - 0.10 * h),
                _arc_oriented(az, R * 0.74, y_ch1 + 0.06 * h),
                _arc_oriented(az, r_ch * 1.30, y_th + 0.015 * h),
            ]
            b.add(mat, pipe(pts, rad, seg=10))
            b.add("steel_dark", torus(rad + 0.012, 0.02 * shrink, y_ch1 + 0.02 * h, seg=16, tube_seg=6).transformed(None, _arc_oriented(az, R * 0.72, 0.0)))
    else:
        p_az = math.radians(80.0)
        pc = _arc_oriented(p_az, R * 0.50, y_ch1 + 0.07 * h)
        b.add("steel_bright", cylinder(0.075, 0.20 * h, center=pc, segments=24, bevel=0.02))
        b.add("copper", torus(0.08, 0.02, pc[1] + 0.02 * h, seg=24, tube_seg=8))
        az = math.radians(210.0)
        pts = [_arc_oriented(az, R * 0.52, y1 - 0.06 * h), _arc_oriented(az, R * 0.72, y_ch1 + 0.05 * h), _arc_oriented(az, r_ch * 1.3, y_th + 0.02 * h)]
        b.add("steel_bright", pipe(pts, 0.028, seg=8))

    # thrust frame / gimbal mount (top section)
    y_fr0 = y_ch1 + 0.035 * h
    y_fr1 = y1
    r_top = R * 0.86
    r_bot = r_ch * 1.15
    b.add("frame_dark", lathe([(r_bot, y_fr0), (r_top - 0.05 * shrink, y_fr0 + 0.42 * (y_fr1 - y_fr0)), (r_top, y_fr1 - 0.03 * shrink), (r_top, y_fr1)], segments=48, sharp={0, 1, 2, 3}))
    b.add("steel_mid", disc(r_top, y_fr1, up=True, segments=48, inner=r_top * 0.52))
    b.add("steel_mid", torus(r_top - 0.012, 0.028 * shrink, y_fr1 - 0.012, seg=48, tube_seg=8))
    # gusset struts from manifold to the frame rim
    for k in range(8):
        az = 2 * math.pi * k / 8 + math.pi / 8
        p0 = _arc_oriented(az, r_bot + 0.03, y_fr0 + 0.015 * h)
        p1 = _arc_oriented(az, r_top - 0.05, y_fr1 - 0.03 * shrink)
        b.add("steel_mid", oriented_cylinder(p0, p1, 0.032 * shrink, seg=8, bevel=0.008))
    # gimbal block + actuator struts
    b.add("steel_dark", box((0.0, y_ch1 + 0.015 * h, 0.0), (0.36 * R, 0.09 * h * 0.5, 0.36 * R)))
    for az_deg in (30.0, 150.0, 270.0):
        az = math.radians(az_deg)
        p0 = _arc_oriented(az, R * 0.46, y_ch1 + 0.09 * h)
        p1 = _arc_oriented(az, r_top * 0.72, y1 - 0.05 * shrink)
        b.add("copper", oriented_cylinder(p0, p1, 0.028 * shrink, seg=10, bevel=0.01))


def build_generic_engine(b: MeshBuilder, wx: float, wz: float, h: float, accent: str) -> None:
    R = min(wx, wz) * 0.5
    y0, y1 = -h * 0.5, h * 0.5
    Hn = 0.58 * h
    prof = [(R * (0.92 - 0.62 * (k / 16) ** 1.6), y0 + Hn * k / 16) for k in range(17)]
    b.add("nozzle_outer", lathe(prof, segments=40))
    b.add("steel_bright", torus(R * 0.92, 0.035, y0 + 0.035, seg=40, tube_seg=8))
    b.add("steel_dark", cylinder(R * 0.34, 0.22 * h, center=(0.0, y0 + Hn + 0.09 * h, 0.0), segments=28, bevel=0.03))
    b.add("g_accent", torus(R * 0.5, 0.05, y0 + Hn + 0.03 * h, seg=32, tube_seg=8))
    b.add("frame_dark", lathe([(R * 0.42, y0 + Hn + 0.17 * h), (R * 0.84, y1), (R * 0.6, y1)], segments=32, sharp={0, 1}))
    b.add("steel_mid", disc(R * 0.84, y1, up=True, segments=32, inner=R * 0.3))


# ---------------------------------------------------------------------- parachute canister
def build_parachute(b: MeshBuilder, wx: float, wz: float, h: float) -> None:
    R = min(wx, wz) * 0.5
    y0, y1 = -h * 0.5, h * 0.5
    b.add("ceramic_white", cylinder(R * 0.90, 0.70 * h, center=(0.0, y0 + 0.37 * h, 0.0), segments=40, bevel=0.03 * h))
    b.add("steel_bright", cylinder(R * 0.99, 0.24 * h, center=(0.0, y1 - 0.13 * h, 0.0), segments=40, bevel=0.04 * h))
    b.add("steel_dark", torus(R * 0.93, 0.045 * h, y0 + 0.06 * h, seg=40, tube_seg=8))
    b.add("orange_alarm", lathe([(R * 0.915, y0 + 0.17 * h), (R * 0.915, y0 + 0.25 * h)], segments=40, sharp={0, 1}))
    b.add("steel_mid", torus(R * 0.955, 0.05 * h, y1 - 0.05 * h, seg=40, tube_seg=8))
    b.add("steel_dark", torus(R * 0.30, 0.05 * h, y1 - 0.02 * h, seg=24, tube_seg=8))


# ---------------------------------------------------------------------- generic fallbacks
def build_generic_structure(b: MeshBuilder, wx: float, wz: float, h: float, accent: str) -> None:
    w, d = wx * 0.86, wz * 0.86
    b.add("steel_mid", box((0, 0, 0), (w, h * 0.92, d)))
    b.add("g_accent", box((0, h * 0.30, 0), (w + 0.03, h * 0.10, d + 0.03)))
    b.add("g_accent", box((0, -h * 0.30, 0), (w + 0.03, h * 0.10, d + 0.03)))
    b.add("steel_dark", box((0, 0, 0), (w + 0.02, h * 0.06, d + 0.02)))
    # corner rails
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.add("steel_dark", box((sx * w * 0.44, 0, sz * d * 0.44), (w * 0.10, h * 0.94, d * 0.10)))


def build_generic_box(b: MeshBuilder, wx: float, wz: float, h: float, accent: str) -> None:
    b.add("steel_mid", box((0, 0, 0), (wx * 0.90, h * 0.90, wz * 0.90)))
    b.add("g_accent", box((0, h * 0.32, 0), (wx * 0.93, h * 0.10, wz * 0.93)))
    b.add("frame_dark", box((0, 0, 0), (wx * 0.94, h * 0.06, wz * 0.94)))
    for sx, sz in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        b.add("steel_dark", cylinder(min(wx, wz) * 0.05, h * 0.82, center=(sx * wx * 0.40, 0, sz * wz * 0.40), segments=10, bevel=0.01))


# ---------------------------------------------------------------------- part dispatcher
def build_part(kind: str, wx: float, wz: float, h: float, accent: str = "#7B8BA0") -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    if kind not in pal and kind.startswith("generic_"):
        # role accent material injected for fallbacks
        acc = accent.lstrip("#")
        pal = dict(pal)
        pal["g_accent"] = Material("g_accent", "#" + acc, 0.35, 0.42)
        pal["g_hull"] = Material("g_hull", "#DCE3EC", 0.45, 0.36)
        pal["g_band"] = Material("g_band", "#" + acc, 0.30, 0.42)
    elif kind.startswith("generic_"):
        pal = dict(pal)
        pal["g_accent"] = pal.get("g_accent", Material("g_accent", accent, 0.35, 0.42))
    b = MeshBuilder()
    if kind == "capsule_mk2":
        build_capsule(b, wx, wz, h, "mk2")
    elif kind == "capsule_mk1":
        build_capsule(b, wx, wz, h, "mk1")
    elif kind.startswith("fuel_tank"):
        build_fuel_tank(b, wx, wz, h, "medium" if kind == "fuel_tank_medium" else "small")
    elif kind == "engine_chem_m2":
        build_engine(b, wx, wz, h, "m2")
    elif kind.startswith("engine_chem"):
        build_engine(b, wx, wz, h, "m")
    elif kind == "parachute_canister":
        build_parachute(b, wx, wz, h)
    elif kind == "generic_tank":
        build_generic_tank(b, wx, wz, h, accent)
    elif kind == "generic_engine":
        build_generic_engine(b, wx, wz, h, accent)
    elif kind == "generic_capsule":
        build_generic_capsule(b, wx, wz, h, accent)
    elif kind == "generic_structure":
        build_generic_structure(b, wx, wz, h, accent)
    else:
        build_generic_box(b, wx, wz, h, accent)
    # generic builders reference g_hull/g_accent; give them to non-generic palettes too
    if "g_accent" not in pal:
        pal = dict(pal)
        pal["g_accent"] = Material("g_accent", accent, 0.35, 0.42)
        pal["g_hull"] = Material("g_hull", "#DCE3EC", 0.45, 0.36)
    return b, used_materials(b, pal)


def build_flame(kind: str) -> Tuple[MeshBuilder, Dict[str, Material]]:
    """Exhaust plume shells (tip at y=-1, nozzle plane at y=0); UV v=0 at the nozzle."""
    pal = {"flame": Material("flame", "#FFFFFF", 0.0, 1.0, alpha=1.0, alpha_mode="BLEND", double_sided=True)}
    b = MeshBuilder()
    if kind == "core":
        prof = [(0.0, -1.0), (0.07, -0.86), (0.13, -0.66), (0.175, -0.42), (0.20, -0.20), (0.205, -0.05), (0.19, 0.0)]
    else:
        prof = [(0.0, -1.35), (0.09, -1.12), (0.19, -0.85), (0.28, -0.55), (0.345, -0.28), (0.375, -0.10), (0.36, 0.0)]
    g = lathe(prof, segments=28)
    uv = g.uv.copy()
    uv[:, 1] = 1.0 - uv[:, 1]
    b.add("flame", Geom(g.pos, g.nrm, uv, g.idx))
    return b, used_materials(b, pal)


def build_adapter_ring(wx: float, wz: float, h: float) -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    b = MeshBuilder()
    R = min(wx, wz) * 0.5
    y0, y1 = -h * 0.5, h * 0.5
    b.add("steel_dark", lathe([(0.0, y0), (R, y0), (R, y1), (0.0, y1)], segments=40, sharp={1, 2}))
    b.add("steel_mid", torus(R + 0.004, min(R * 0.10, 0.05), y0 + h * 0.22, seg=40, tube_seg=8))
    b.add("steel_mid", torus(R + 0.004, min(R * 0.10, 0.05), y1 - h * 0.22, seg=40, tube_seg=8))
    return b, used_materials(b, pal)