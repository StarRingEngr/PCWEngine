"""Procedural launch-site builders: concrete pad, lattice tower, terrain, horizon hills."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np

from .builders import base_materials, oriented_cylinder, used_materials
from .meshkit import (
    F32,
    U32,
    Geom,
    Material,
    MeshBuilder,
    box,
    cylinder,
    disc,
    lathe,
    pipe,
    rot_x,
    rot_y,
    rot_z,
    sphere,
    torus,
)

PAD_RADIUS = 7.4
PAD_THICKNESS = 1.4
GROUND_DROP = 1.4  # terrain sits this far below the pad deck
TOWER_HEIGHT = 12.4


# ---------------------------------------------------------------------- launch pad
def _oct_matrix() -> np.ndarray:
    return rot_y(math.pi / 8.0)


def build_pad() -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    b = MeshBuilder()
    M = _oct_matrix()
    R = PAD_RADIUS
    T = PAD_THICKNESS

    # concrete body (sides + bottom chamfer)
    body = lathe([(0.0, -T), (R + 0.14, -T), (R, -0.02), (R, 0.0)], segments=8, sharp={1, 2}, u_repeat=9.0, v_scale=0.55)
    b.add("pad_concrete", body, M)
    # deck top annulus with central flame-trench opening
    deck = lathe([(R, 0.0), (1.46, 0.0)], segments=8, sharp={0, 1}, u_repeat=8.0, v_scale=0.5)
    b.add("pad_concrete", deck, M)
    # hazard border band
    hz = lathe([(R - 0.03, 0.016), (R - 0.50, 0.016)], segments=8, sharp={0, 1}, u_repeat=48.0, v_scale=2.1)
    b.add("hazard", hz, M)
    # painted rings
    b.add("paint_white", lathe([(2.72, 0.010), (2.58, 0.010)], segments=64, sharp={0, 1}), M)
    b.add("paint_white", lathe([(2.48, 0.010), (2.44, 0.010)], segments=64, sharp={0, 1}), M)
    b.add("pad_steel", lathe([(2.05, 0.014), (1.62, 0.014)], segments=8, sharp={0, 1}, u_repeat=8.0), M)

    # flame trench walls + floor + deflector baffles
    walls = lathe([(1.46, 0.0), (1.46, -0.50), (1.24, -0.92), (1.24, -1.34)], segments=8, sharp={0, 1, 2, 3}, u_repeat=8.0, v_scale=1.0)
    b.add("trench_dark", walls, M)
    b.add("trench_dark", disc(1.24, -1.33, up=True, segments=8), M)
    for k in range(-2, 3):
        b.add("pad_steel", box((k * 0.42, -0.62, 0.0), (0.08, 0.9, 1.9)), M)
        b.add("trench_dark", box((k * 0.42 - 0.21, -0.30, 0.0), (0.05, 0.25, 1.9)), M)

    # exhaust channels leading away from the trench (crisp dark lanes + steel rails)
    for sgn in (-1.0, 1.0):
        b.add("trench_dark", box((0.0, 0.006, sgn * 3.85), (1.35, 0.012, 4.62)), M)
        for sx in (-0.70, 0.70):
            b.add("pad_steel", box((sx, 0.022, sgn * 3.85), (0.09, 0.044, 4.70)), M)
        for k in range(5):
            b.add("pad_steel", box((0.0, 0.02, sgn * (1.85 + k * 0.92)), (1.26, 0.03, 0.07)), M)

    # 4 hold-down clamps on the diagonals
    for az_deg in (45.0, 135.0, 225.0, 315.0):
        az = math.radians(az_deg)
        Rm = rot_y(az)

        def put(mat: str, g, offset=(0.0, 0.0, 0.0)) -> None:
            b.add(mat, g, Rm, offset)

        put("pad_steel", box((0.0, 0.0, 0.0), (0.50, 0.22, 0.62)), (0.0, 0.11, 2.02))
        put("steel_dark", box((0.0, 0.0, 0.0), (0.56, 0.05, 0.68)), (0.0, 0.025, 2.02))
        put("clamp_amber", box((0.0, 0.0, 0.0), (0.17, 0.66, 0.20)), (0.0, 0.47, 2.10))
        put("steel_dark", box((0.0, 0.0, 0.0), (0.20, 0.08, 0.24)), (0.0, 0.82, 2.10))
        # hold-down jaw (tilted inward)
        put("clamp_amber", box((0.0, 0.0, 0.0), (0.24, 0.14, 0.58), matrix=rot_x(-0.34)), (0.0, 0.70, 1.80))
        put("steel_dark", box((0.0, 0.0, 0.0), (0.26, 0.05, 0.16), matrix=rot_x(-0.34)), (0.0, 0.66, 1.53))
        # hydraulic actuator + pins
        put("steel_mid", oriented_cylinder((0.0, 0.20, 2.26), (0.0, 0.56, 1.90), 0.062, seg=12, bevel=0.012), (0.0, 0.0, 0.0))
        put("steel_dark", oriented_cylinder((0.0, 0.54, 1.92), (0.0, 0.64, 1.80), 0.036, seg=10, bevel=0.006), (0.0, 0.0, 0.0))
        for sx in (-0.17, 0.17):
            put("steel_bright", cylinder(0.035, 0.05, center=(sx, 0.24, 2.02), segments=12, bevel=0.008))

    # 4 deck utility pods with amber beacons
    for az_deg in (0.0, 90.0, 180.0, 270.0):
        az = math.radians(az_deg + 22.5)
        c = (5.45 * math.sin(az), 0.0, 5.45 * math.cos(az))
        Rm = rot_y(az)
        b.add("pad_steel", box((0, 0.16, 0), (0.62, 0.32, 0.86)), Rm, c)
        b.add("steel_dark", box((0, 0.34, 0), (0.50, 0.05, 0.72)), Rm, c)
        b.add("steel_mid", box((0, 0.36, 0.20), (0.34, 0.06, 0.22)), Rm, c)
        b.add("beacon", cylinder(0.075, 0.12, center=(0.0, 0.43, -0.26), segments=16, bevel=0.02), Rm, c)
        b.add("steel_dark", cylinder(0.10, 0.05, center=(0.0, 0.35, -0.26), segments=16), Rm, c)

    # perimeter deck lights (low emissive studs)
    for k in range(8):
        az = math.radians(k * 45.0 + 22.5)
        c = (6.55 * math.sin(az), 0.0, 6.55 * math.cos(az))
        b.add("steel_dark", cylinder(0.13, 0.05, center=c, segments=14), None, (0.0, 0.03, 0.0))
        b.add("beacon", cylinder(0.085, 0.05, center=c, segments=14), None, (0.0, 0.075, 0.0))

    return b, used_materials(b, pal)


# ---------------------------------------------------------------------- lattice tower
def build_tower() -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    b = MeshBuilder()
    H = TOWER_HEIGHT
    half = 0.85
    bay = H / 12.0

    # concrete footing
    b.add("pad_concrete", box((0.0, -0.18, 0.0), (2.9, 0.36, 2.9)))
    b.add("tower_dark", box((0.0, 0.03, 0.0), (2.45, 0.10, 2.45)))
    # main columns
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.add("tower_steel", box((sx * half, H * 0.5 + 0.06, sz * half), (0.17, H, 0.17)))
            b.add("tower_dark", box((sx * half, 0.42, sz * half), (0.30, 0.08, 0.30)))
    # bays: horizontals + alternating diagonals
    for k in range(12):
        y0 = k * bay
        y1 = y0 + bay
        ym = (y0 + y1) * 0.5
        for sz in (-1, 1):
            b.add("tower_steel", box((0.0, y1, sz * half), (2 * half, 0.075, 0.075)))
        for sx in (-1, 1):
            b.add("tower_steel", box((sx * half, y1, 0.0), (0.075, 0.075, 2 * half)))
        sgn = 1.0 if k % 2 == 0 else -1.0
        for sz in (-1, 1):
            b.add("tower_steel", oriented_cylinder((-half * sgn, y0, sz * half), (half * sgn, y1, sz * half), 0.040, seg=6, bevel=0.005))
        for sx in (-1, 1):
            b.add("tower_steel", oriented_cylinder((sx * half, y0, -half * sgn), (sx * half, y1, half * sgn), 0.040, seg=6, bevel=0.005))

    # platforms with railings
    for py in (4.25, 7.65, 10.95):
        b.add("deck", box((0.0, py, 0.0), (2.35, 0.08, 2.35)))
        b.add("tower_dark", box((0.0, py - 0.09, 0.0), (2.25, 0.10, 2.25)))
        rail_h = 1.02
        for sx, sz in ((-1, -1), (-1, 0), (-1, 1), (1, -1), (1, 1), (0, -1), (0, 1), (1, 0)):
            b.add("safety_yellow", cylinder(0.026, rail_h, center=(sx * 1.14, py + 0.04 + rail_h * 0.5, sz * 1.14), segments=8))
        for dy in (rail_h, rail_h * 0.55):
            t = 0.045 if dy == rail_h else 0.030
            for sz in (-1, 1):
                b.add("safety_yellow", box((0.0, py + 0.04 + dy, sz * 1.14), (2.32, t, t)))
            for sx in (-1, 1):
                b.add("safety_yellow", box((sx * 1.14, py + 0.04 + dy, 0.0), (t, t, 2.32)))

    # top machinery deck + boom + lightning mast
    b.add("tower_dark", box((0.0, H + 0.08, 0.0), (2.30, 0.14, 2.30)))
    b.add("tower_steel", box((0.10, H + 0.46, 0.0), (0.85, 0.62, 0.72)))
    b.add("steel_dark", cylinder(0.20, 0.70, center=(-0.38, H + 0.48, 0.0), segments=18, matrix=rot_z(math.pi / 2)))
    b.add("tower_steel", oriented_cylinder((0.85, H + 0.35, 0.0), (2.70, H + 0.95, 0.0), 0.065, seg=8))
    b.add("trench_dark", oriented_cylinder((2.66, H + 0.92, 0.0), (2.66, H - 4.2, 0.0), 0.022, seg=6))
    b.add("tower_steel", oriented_cylinder((-half, H + 0.10, -half), (-half, H + 1.95, -half), 0.036, seg=8))
    b.add("beacon", sphere(0.10, center=(-half, H + 1.98, -half), seg=12, rings=8))
    b.add("beacon", sphere(0.085, center=(2.70, H + 0.98, 0.0), seg=12, rings=8))

    # service arms toward +X (upper: capsule access, lower: umbilical)
    for arm_y, reach, tag in ((7.50, 3.55, "upper"), (4.45, 3.25, "lower")):
        x0, x1 = 0.86, reach
        L = x1 - x0
        xm = (x0 + x1) * 0.5
        for dy in (-0.17, 0.17):
            for dz in (-0.24, 0.24):
                b.add("tower_steel", box((xm, arm_y + dy, dz), (L, 0.07, 0.07)))
        n_bay = 5
        bl = L / n_bay
        for j in range(n_bay):
            xa = x0 + j * bl
            xb = xa + bl
            sgn = 1.0 if j % 2 == 0 else -1.0
            for dz in (-0.24, 0.24):
                b.add("tower_steel", oriented_cylinder((xa, arm_y - 0.17 * sgn, dz), (xb, arm_y + 0.17 * sgn, dz), 0.032, seg=6, bevel=0.004))
            b.add("tower_steel", box((xa, arm_y, 0.0), (0.06, 0.07, 0.48)))
        b.add("tower_dark", box((xm, arm_y - 0.02, 0.0), (L * 0.92, 0.05, 0.34)))
        b.add("orange_alarm", box((x1 + 0.06, arm_y, 0.0), (0.16, 0.52, 0.56)))
        b.add("safety_yellow", box((x1 + 0.13, arm_y, 0.0), (0.06, 0.36, 0.40)))
        b.add("trench_dark", pipe([(x1 + 0.05, arm_y - 0.15, 0.20), (x1 - 0.05, arm_y - 0.35, 0.30), (x1 - 0.30 if tag == "upper" else x1 - 0.10, arm_y - 0.90, 0.36), (x1 - 0.55, arm_y - 1.25, 0.36)], 0.052, seg=8))

    # cable bundles running down the tower flank
    b.add("trench_dark", pipe([(1.05, 11.4, 0.55), (1.12, 9.0, 0.62), (1.02, 6.4, 0.55), (1.12, 3.2, 0.60), (1.05, 0.55, 0.55)], 0.045, seg=8))
    b.add("steel_dark", pipe([(0.98, 11.4, 0.50), (1.02, 8.2, 0.52), (0.96, 5.2, 0.50), (1.02, 0.55, 0.48)], 0.030, seg=8))
    for yy in (2.2, 5.6, 9.4):
        b.add("steel_dark", box((1.05, yy, 0.55), (0.22, 0.07, 0.20)))

    return b, used_materials(b, pal)


# ---------------------------------------------------------------------- terrain & horizon
def build_terrain(radius: float = 1800.0) -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    b = MeshBuilder()
    rings, segs = 12, 96
    pos, nrm, uv, idx = [], [], [], []
    rs = [0.0] + [radius * (k / rings) ** 1.9 for k in range(1, rings + 1)]
    for ri, r in enumerate(rs):
        for s in range(segs if ri > 0 else 1):
            a = 2 * math.pi * s / segs
            x, z = r * math.sin(a), r * math.cos(a)
            pos.append([x, 0.0, z])
            nrm.append([0.0, 1.0, 0.0])
            uv.append([x / 16.0, z / 16.0])
    def vid(ri: int, s: int) -> int:
        if ri == 0:
            return 0
        return 1 + (ri - 1) * segs + (s % segs)
    for s in range(segs):
        idx += [0, vid(1, s), vid(1, s + 1)]
    for ri in range(1, rings):
        for s in range(segs):
            a, b_, c, d = vid(ri, s), vid(ri + 1, s), vid(ri, s + 1), vid(ri + 1, s + 1)
            idx += [a, b_, c, c, b_, d]
    b.add("terrain", Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32)))
    return b, used_materials(b, pal)


def build_hills() -> Tuple[MeshBuilder, Dict[str, Material]]:
    pal = base_materials()
    b = MeshBuilder()
    segs = 160
    r_foot, r_ridge, r_back = 980.0, 1320.0, 1520.0
    ang = np.linspace(0, 2 * math.pi, segs, endpoint=False)
    h = (22.0 + 34.0 * (0.5 + 0.5 * np.sin(3 * ang + 1.1)) + 22.0 * (0.5 + 0.5 * np.sin(7 * ang + 0.4)) + 9.0 * np.sin(13 * ang + 0.7) + 5.0 * np.sin(23 * ang))
    h = np.maximum(h, 8.0)
    bands = [
        ([r_foot, r_ridge, r_back], [0.0, 1.0, 0.0], "hills_near"),
    ]
    pos, nrm, uv, idx = [], [], [], []
    for s in range(segs):
        a = ang[s]
        sa, ca = math.sin(a), math.cos(a)
        a2 = ang[(s + 1) % segs]
        sa2, ca2 = math.sin(a2), math.cos(a2)
        # inner slope quad (foot -> ridge)
        p0 = np.array([r_foot * sa, -2.0, r_foot * ca])
        p1 = np.array([r_foot * sa2, -2.0, r_foot * ca2])
        p2 = np.array([r_ridge * sa2, h[(s + 1) % segs], r_ridge * ca2])
        p3 = np.array([r_ridge * sa, h[s], r_ridge * ca])
        n = np.cross(p1 - p0, p3 - p0)
        n = n / max(np.linalg.norm(n), 1e-9)
        # make normal point inward (toward origin)
        if np.dot(n, (p0[0], 0.0, p0[2])) > 0:
            n = -n
        base = len(pos)
        for p in (p0, p1, p2, p3):
            pos.append(p)
            nrm.append(n)
            uv.append([s / segs * 60.0, 0.0])
        b.add("hills_near", Geom(np.asarray(pos[base:], dtype=F32), np.asarray(nrm[base:], dtype=F32), np.asarray(uv[base:], dtype=F32), np.asarray([0, 1, 2, 0, 2, 3], dtype=U32)))
        # outer back slope (ridge -> back)
        q0 = p3
        q1 = p2
        q2 = np.array([r_back * sa2, -2.0, r_back * ca2])
        q3 = np.array([r_back * sa, -2.0, r_back * ca])
        n2 = np.cross(q1 - q0, q2 - q0)
        n2 = n2 / max(np.linalg.norm(n2), 1e-9)
        if np.dot(n2, (-q0[0], 0.0, -q0[2])) > 0:
            n2 = -n2
        base = len(pos)
        for p in (q0, q1, q2, q3):
            pos.append(p)
            nrm.append(n2)
            uv.append([s / segs * 60.0, 60.0])
        b.add("hills", Geom(np.asarray(pos[base:], dtype=F32), np.asarray(nrm[base:], dtype=F32), np.asarray(uv[base:], dtype=F32), np.asarray([0, 1, 2, 0, 2, 3], dtype=U32)))
    return b, used_materials(b, pal)