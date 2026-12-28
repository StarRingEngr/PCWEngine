"""Tiny procedural mesh toolkit + self-contained GLB writer (numpy only, no Qt).

Used by :mod:`pcw_ui.assets.generate_assets` at build time and by the runtime fallback
factory for unknown defs.  Geometry is generated in metres, Y-up, +Z toward the viewer.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

F32 = np.float32
U32 = np.uint32


# ---------------------------------------------------------------------- geometry container
@dataclass
class Geom:
    pos: np.ndarray  # (N, 3) float32
    nrm: np.ndarray  # (N, 3) float32
    uv: np.ndarray  # (N, 2) float32
    idx: np.ndarray  # (T,) uint32 flattened

    def transformed(self, matrix: Optional[np.ndarray] = None, offset: Sequence[float] = (0, 0, 0)) -> "Geom":
        pos = self.pos.astype(np.float64)
        nrm = self.nrm.astype(np.float64)
        if matrix is not None:
            m = np.asarray(matrix, dtype=np.float64)
            pos = pos @ m.T
            nrm = nrm @ m.T
        pos = pos + np.asarray(offset, dtype=np.float64)
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        ln[ln < 1e-12] = 1.0
        return Geom(pos.astype(F32), (nrm / ln).astype(F32), self.uv.astype(F32), self.idx.astype(U32))


def merge(geoms: Sequence[Geom]) -> Geom:
    pos, nrm, uv, idx = [], [], [], []
    base = 0
    for g in geoms:
        pos.append(g.pos)
        nrm.append(g.nrm)
        uv.append(g.uv)
        idx.append(g.idx + base)
        base += len(g.pos)
    return Geom(np.concatenate(pos), np.concatenate(nrm), np.concatenate(uv), np.concatenate(idx))


# ---------------------------------------------------------------------- rotations
def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def _norm2(dr: float, dy: float) -> Tuple[float, float]:
    n = math.hypot(dr, dy)
    if n < 1e-12:
        return (1.0, 0.0)
    return (dr / n, dy / n)


# ---------------------------------------------------------------------- lathe (surface of revolution)
def lathe(
    profile: Sequence[Sequence[float]],
    segments: int = 48,
    sharp: Optional[Iterable[int]] = None,
    u_repeat: float = 1.0,
    v_scale: float = 1.0,
) -> Geom:
    """Revolve a (radius, y) profile around +Y.

    Profile order defines normals: go from the bottom pole outward/upward to the top pole
    (outward normal in the r/y plane is ``(dy, -dr)`` of the tangent).
    """
    pts = [(float(p[0]), float(p[1])) for p in profile]
    if len(pts) < 2:
        raise ValueError("lathe profile needs >= 2 points")
    sharp_set = set(sharp or ())
    # segment normals
    seg_n = []
    for i in range(len(pts) - 1):
        r0, y0 = pts[i]
        r1, y1 = pts[i + 1]
        dr, dy = r1 - r0, y1 - y0
        ln = math.hypot(dr, dy)
        if ln < 1e-12:
            seg_n.append((1.0, 0.0))
        else:
            seg_n.append((dy / ln, -dr / ln))
    # arc length along profile for V
    arc = [0.0]
    for i in range(len(pts) - 1):
        arc.append(arc[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))

    def vertex_normal(i: int, side: int) -> Tuple[float, float]:
        if i in sharp_set:
            return seg_n[side]
        ns = []
        if i > 0:
            ns.append(seg_n[i - 1])
        if i < len(seg_n):
            ns.append(seg_n[i])
        ax = sum(n[0] for n in ns)
        ay = sum(n[1] for n in ns)
        ln = math.hypot(ax, ay)
        if ln < 1e-9:
            return seg_n[side]
        return (ax / ln, ay / ln)

    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    sin_t, cos_t = np.sin(angles), np.cos(angles)
    all_pos: List[np.ndarray] = []
    all_nrm: List[np.ndarray] = []
    all_uv: List[np.ndarray] = []
    all_idx: List[np.ndarray] = []
    base = 0

    def ring(r: float, y: float, nr: float, ny: float, v: float):
        nonlocal base
        if r < 1e-7:
            p = np.array([[0.0, y, 0.0]], dtype=np.float64)
            n = np.array([[0.0, 1.0 if ny >= 0 else -1.0, 0.0]], dtype=np.float64)
            if abs(ny) < 0.5 and abs(nr) > 0.5:
                n = np.array([[0.0, 0.0, 1.0]])
            t = np.array([[0.5 * u_repeat, v]])
            start = base
            all_pos.append(p); all_nrm.append(n); all_uv.append(t)
            base += 1
            return start, 1
        p = np.stack([r * sin_t, np.full(segments, y), r * cos_t], axis=1)
        n = np.stack([nr * sin_t, np.full(segments, ny), nr * cos_t], axis=1)
        u = np.linspace(0.0, u_repeat, segments + 1)[:-1]
        t = np.stack([u, np.full(segments, v)], axis=1)
        start = base
        all_pos.append(p); all_nrm.append(n); all_uv.append(t)
        base += segments
        return start, segments

    for i in range(len(pts) - 1):
        (r0, y0), (r1, y1) = pts[i], pts[i + 1]
        n0 = vertex_normal(i, i)
        n1 = vertex_normal(i + 1, i)
        a0, c0 = ring(r0, y0, n0[0], n0[1], arc[i] * v_scale)
        a1, c1 = ring(r1, y1, n1[0], n1[1], arc[i + 1] * v_scale)
        # build indices
        tris: List[List[int]] = []
        if c0 == 1 and c1 == 1:
            continue
        if c0 == 1:  # bottom pole fan
            for s in range(segments):
                s2 = (s + 1) % segments
                tris.append([a0, a1 + s2, a1 + s])
        elif c1 == 1:  # top pole fan
            for s in range(segments):
                s2 = (s + 1) % segments
                tris.append([a0 + s, a0 + s2, a1])
        else:
            for s in range(segments):
                s2 = (s + 1) % segments
                tris.append([a0 + s, a0 + s2, a1 + s])
                tris.append([a0 + s2, a1 + s2, a1 + s])
        all_idx.append(np.asarray(tris, dtype=np.int64).reshape(-1))

    return Geom(
        np.concatenate(all_pos).astype(F32),
        np.concatenate(all_nrm).astype(F32),
        np.concatenate(all_uv).astype(F32),
        np.concatenate(all_idx).astype(U32),
    )


def disc(radius: float, y: float, up: bool = True, segments: int = 48, inner: float = 0.0) -> Geom:
    """Flat annulus/disc facing +Y (up) or -Y."""
    sgn = 1.0 if up else -1.0
    angles = np.linspace(0.0, 2.0 * math.pi, segments + 1)
    sin_t, cos_t = np.sin(angles), np.cos(angles)
    if inner <= 1e-9:
        pos = np.concatenate([[[0.0, y, 0.0]], np.stack([radius * sin_t[:-1], np.full(segments, y), radius * cos_t[:-1]], axis=1)])
        nrm = np.tile([0.0, sgn, 0.0], (segments + 1, 1))
        uv = np.concatenate([[[0.5, 0.5]], np.stack([0.5 + 0.5 * sin_t[:-1], 0.5 + 0.5 * cos_t[:-1]], axis=1)])
        tris = []
        for s in range(segments):
            a, b = 1 + s, 1 + (s + 1) % segments
            tris.append([0, b, a] if up else [0, a, b])
        return Geom(pos.astype(F32), nrm.astype(F32), uv.astype(F32), np.asarray(tris, dtype=U32).reshape(-1))
    pos, nrm, uv, tris = [], [], [], []
    for k in range(segments):
        a = angles[k]
        pos.append([inner * math.sin(a), y, inner * math.cos(a)])
        pos.append([radius * math.sin(a), y, radius * math.cos(a)])
        nrm += [[0.0, sgn, 0.0], [0.0, sgn, 0.0]]
        uv += [[0.5 + 0.5 * inner / radius * math.sin(a), 0.5 + 0.5 * inner / radius * math.cos(a)], [0.5 + 0.5 * math.sin(a), 0.5 + 0.5 * math.cos(a)]]
    for k in range(segments):
        a, b = 2 * k, 2 * ((k + 1) % segments)
        if up:
            tris += [[a, a + 1, b + 1], [a, b + 1, b]]
        else:
            tris += [[a, b + 1, a + 1], [a, b, b + 1]]
    return Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(tris, dtype=U32).reshape(-1))


def torus(R: float, r: float, y: float = 0.0, seg: int = 48, tube_seg: int = 12) -> Geom:
    u = np.linspace(0, 2 * math.pi, seg + 1)
    v = np.linspace(0, 2 * math.pi, tube_seg + 1)
    U, V = np.meshgrid(u, v, indexing="ij")
    x = (R + r * np.cos(V)) * np.sin(U)
    z = (R + r * np.cos(V)) * np.cos(U)
    yy = r * np.sin(V) + y
    nx, ny, nz = np.cos(V) * np.sin(U), np.sin(V), np.cos(V) * np.cos(U)
    pos = np.stack([x, yy, z], axis=-1).reshape(-1, 3)
    nrm = np.stack([nx, ny, nz], axis=-1).reshape(-1, 3)
    uv = np.stack([U / (2 * math.pi), V / (2 * math.pi)], axis=-1).reshape(-1, 2)
    tris = []
    W = tube_seg + 1
    for i in range(seg):
        for j in range(tube_seg):
            a = i * W + j
            b = (i + 1) * W + j
            tris.append([a, b, a + 1])
            tris.append([b, b + 1, a + 1])
    return Geom(pos.astype(F32), nrm.astype(F32), uv.astype(F32), np.asarray(tris, dtype=U32).reshape(-1))


def sphere(rx: float, ry: Optional[float] = None, rz: Optional[float] = None, center=(0.0, 0.0, 0.0), seg: int = 32, rings: int = 16) -> Geom:
    ry = rx if ry is None else ry
    rz = rx if rz is None else rz
    profile = []
    for i in range(rings + 1):
        a = -math.pi / 2 + math.pi * i / rings
        profile.append((max(0.0, math.cos(a)) * rx, math.sin(a) * ry))
    # lathe uses equal radius for x/z: build unit sphere then scale for rz
    g = lathe(profile, segments=seg, v_scale=1.0)
    pos = g.pos.astype(np.float64)
    nrm = g.nrm.astype(np.float64)
    pos[:, 2] *= rz / max(rx, 1e-9)
    nrm[:, 2] *= rx / max(rz, 1e-9)
    ln = np.linalg.norm(nrm, axis=1, keepdims=True); ln[ln < 1e-12] = 1.0
    g2 = Geom((pos + np.asarray(center)).astype(F32), (nrm / ln).astype(F32), g.uv, g.idx)
    return g2


def box(center=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0), matrix: Optional[np.ndarray] = None) -> Geom:
    sx, sy, sz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    faces = [
        ((1, 0, 0), [(sx, -sy, -sz), (sx, sy, -sz), (sx, sy, sz), (sx, -sy, sz)]),
        ((-1, 0, 0), [(-sx, -sy, sz), (-sx, sy, sz), (-sx, sy, -sz), (-sx, -sy, -sz)]),
        ((0, 1, 0), [(-sx, sy, -sz), (-sx, sy, sz), (sx, sy, sz), (sx, sy, -sz)]),
        ((0, -1, 0), [(-sx, -sy, sz), (sx, -sy, sz), (sx, -sy, -sz), (-sx, -sy, -sz)]),
        ((0, 0, 1), [(-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz)]),
        ((0, 0, -1), [(sx, -sy, -sz), (-sx, -sy, -sz), (-sx, sy, -sz), (sx, sy, -sz)]),
    ]
    pos, nrm, uv, idx = [], [], [], []
    for k, (n, quad) in enumerate(faces):
        base = len(pos)
        pos += quad
        nrm += [n] * 4
        uv += [(0, 0), (0, 1), (1, 1), (1, 0)]
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    g = Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32))
    return g.transformed(matrix, center)


def cylinder(radius: float, height: float, center=(0.0, 0.0, 0.0), segments: int = 32, bevel: float = 0.0, matrix: Optional[np.ndarray] = None, cap_top: bool = True, cap_bottom: bool = True) -> Geom:
    """Y-axis cylinder centred at ``center`` (optionally chamfered ends)."""
    y0, y1 = -height * 0.5, height * 0.5
    b = min(bevel, height * 0.45, radius * 0.45)
    parts: List[Geom] = []
    if b > 1e-6:
        prof = [(0.0, y0), (radius - b, y0), (radius, y0 + b), (radius, y1 - b), (radius - b, y1), (0.0, y1)]
        g = lathe(prof, segments=segments, sharp={1, 2, 3, 4})
    else:
        prof = [(0.0, y0), (radius, y0), (radius, y1), (0.0, y1)]
        g = lathe(prof, segments=segments, sharp={1, 2})
    return g.transformed(matrix, center)


def pipe(points: Sequence[Sequence[float]], radius: float, seg: int = 10, caps: bool = True) -> Geom:
    """Sweep a circle along a 3D polyline (parallel-transport frames)."""
    P = np.asarray(points, dtype=np.float64)
    n = len(P)
    if n < 2:
        raise ValueError("pipe needs >= 2 points")
    tang = np.zeros_like(P)
    tang[0] = P[1] - P[0]
    tang[-1] = P[-1] - P[-2]
    for i in range(1, n - 1):
        tang[i] = P[i + 1] - P[i - 1]
    ln = np.linalg.norm(tang, axis=1, keepdims=True); ln[ln < 1e-12] = 1.0
    tang /= ln
    # initial normal
    ref = np.array([0.0, 1.0, 0.0]) if abs(tang[0][1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    n0 = np.cross(tang[0], ref); n0 /= max(np.linalg.norm(n0), 1e-12)
    normals = [n0]
    for i in range(1, n):
        v = normals[-1] - tang[i] * np.dot(normals[-1], tang[i])
        l = np.linalg.norm(v)
        if l < 1e-9:
            v = np.cross(tang[i], np.array([1.0, 0.0, 0.0]))
            l = max(np.linalg.norm(v), 1e-12)
        normals.append(v / l)
    angles = np.linspace(0, 2 * math.pi, seg + 1)
    pos, nrm, uv, idx = [], [], [], []
    for i in range(n):
        b = np.cross(tang[i], normals[i])
        for k, a in enumerate(angles):
            rad = normals[i] * math.cos(a) + b * math.sin(a)
            pos.append(P[i] + radius * rad)
            nrm.append(rad)
            uv.append([k / seg, i / max(1, n - 1)])
    W = seg + 1
    for i in range(n - 1):
        for k in range(seg):
            a = i * W + k
            b = (i + 1) * W + k
            idx += [a, b, a + 1, b, b + 1, a + 1]
    geoms = [Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32))]
    if caps:
        for i, sgn in ((0, -1.0), (n - 1, 1.0)):
            c = P[i]
            t = tang[i] * sgn
            base_pos = [c]
            base_nrm = [t]
            base_uv = [[0.5, 0.5]]
            for k in range(seg):
                a = angles[k]
                b = np.cross(tang[i], normals[i])
                rad = normals[i] * math.cos(a) + b * math.sin(a)
                base_pos.append(c + radius * rad)
                base_nrm.append(t)
                base_uv.append([0.5 + 0.5 * math.cos(a), 0.5 + 0.5 * math.sin(a)])
            ci = []
            for k in range(seg):
                k2 = 1 + k
                k3 = 1 + (k + 1) % seg
                ci += [0, k2, k3] if sgn > 0 else [0, k3, k2]
            geoms.append(Geom(np.asarray(base_pos, dtype=F32), np.asarray(base_nrm, dtype=F32), np.asarray(base_uv, dtype=F32), np.asarray(ci, dtype=U32)))
    return merge(geoms)


def cyl_patch(radius: float, y_top: float, y_bottom: float, az_center: float, az_width: float, seg: int = 10) -> Geom:
    """Curved rectangular patch on a cylinder surface facing outward; UV (0,0) at top-left."""
    az = np.linspace(az_center - az_width * 0.5, az_center + az_width * 0.5, seg + 1)
    pos, nrm, uv, idx = [], [], [], []
    for k, a in enumerate(az):
        s, c = math.sin(a), math.cos(a)
        pos += [[radius * s, y_top, radius * c], [radius * s, y_bottom, radius * c]]
        nrm += [[s, 0.0, c], [s, 0.0, c]]
        uv += [[k / seg, 0.0], [k / seg, 1.0]]
    for k in range(seg):
        a = 2 * k
        idx += [a, a + 1, a + 2, a + 2, a + 1, a + 3]
    return Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32))


def loft_conical_patch(r_top: float, y_top: float, r_bot: float, y_bot: float, az_center: float, az_width: float, seg: int = 8) -> Geom:
    """Patch on a cone/frustum surface (used for windows/hatches on capsule)."""
    az = np.linspace(az_center - az_width * 0.5, az_center + az_width * 0.5, seg + 1)
    slope = (r_top - r_bot) / max(y_top - y_bot, 1e-9)
    nr, ny = 1.0, -slope
    ln = math.hypot(nr, ny); nr /= ln; ny /= ln
    pos, nrm, uv, idx = [], [], [], []
    for k, a in enumerate(az):
        s, c = math.sin(a), math.cos(a)
        pos += [[r_top * s, y_top, r_top * c], [r_bot * s, y_bot, r_bot * c]]
        n = [nr * s, ny, nr * c]
        nrm += [n, n]
        uv += [[k / seg * (az_width * r_bot), 0.0], [k / seg * (az_width * r_bot), y_top - y_bot]]
    for k in range(seg):
        a = 2 * k
        idx += [a, a + 1, a + 2, a + 2, a + 1, a + 3]
    return Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32))


def grid_plane(x0: float, x1: float, z0: float, z1: float, y: float, nx: int = 1, nz: int = 1, uv_scale: float = 1.0) -> Geom:
    xs = np.linspace(x0, x1, nx + 1)
    zs = np.linspace(z0, z1, nz + 1)
    pos, nrm, uv, idx = [], [], [], []
    for j, z in enumerate(zs):
        for i, x in enumerate(xs):
            pos.append([x, y, z])
            nrm.append([0.0, 1.0, 0.0])
            uv.append([(x - x0) / (x1 - x0) * uv_scale, (z - z0) / (z1 - z0) * uv_scale])
    W = nx + 1
    for j in range(nz):
        for i in range(nx):
            a = j * W + i
            idx += [a, a + W, a + 1, a + 1, a + W, a + W + 1]
    return Geom(np.asarray(pos, dtype=F32), np.asarray(nrm, dtype=F32), np.asarray(uv, dtype=F32), np.asarray(idx, dtype=U32))


# ---------------------------------------------------------------------- GLB writer
def srgb_to_linear(c: float) -> float:
    c = max(0.0, min(1.0, float(c)))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgb(h: str) -> Tuple[float, float, float]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


@dataclass
class Material:
    name: str
    color: str = "#C8C8C8"
    metallic: float = 0.0
    roughness: float = 0.6
    emissive: str = "#000000"
    emissive_strength: float = 1.0
    alpha: float = 1.0
    alpha_mode: str = "OPAQUE"  # OPAQUE | BLEND | MASK
    double_sided: bool = False
    texture_png: Optional[bytes] = None
    texture_name: str = "tex"
    uv_transform: Optional[Tuple[float, float]] = None  # (scale_u, scale_v) via KHR_texture_transform


@dataclass
class _Bucket:
    pos: List[np.ndarray] = field(default_factory=list)
    nrm: List[np.ndarray] = field(default_factory=list)
    uv: List[np.ndarray] = field(default_factory=list)
    idx: List[np.ndarray] = field(default_factory=list)
    count: int = 0


class MeshBuilder:
    def __init__(self) -> None:
        self.buckets: Dict[str, _Bucket] = {}

    def add(self, material: str, geom: Geom, matrix: Optional[np.ndarray] = None, offset: Sequence[float] = (0.0, 0.0, 0.0)) -> "MeshBuilder":
        g = geom.transformed(matrix, offset) if (matrix is not None or any(offset)) else geom
        b = self.buckets.setdefault(material, _Bucket())
        b.pos.append(g.pos)
        b.nrm.append(g.nrm)
        b.uv.append(g.uv)
        b.idx.append(g.idx + b.count)
        b.count += len(g.pos)
        return self

    def triangle_count(self) -> int:
        return sum(int(len(np.concatenate(b.idx)) // 3) for b in self.buckets.values() if b.idx)

    def build(self) -> List[Tuple[str, Geom]]:
        out = []
        for mat, b in self.buckets.items():
            if not b.pos:
                continue
            out.append((mat, Geom(np.concatenate(b.pos), np.concatenate(b.nrm), np.concatenate(b.uv), np.concatenate(b.idx))))
        return out


def write_glb(path: str | Path, builder: MeshBuilder | List[Tuple[str, Geom]], materials: Dict[str, Material], name: str = "mesh") -> Path:
    prims = builder.build() if isinstance(builder, MeshBuilder) else builder
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = bytearray()
    views: List[dict] = []
    accessors: List[dict] = []
    images: List[dict] = []
    textures: List[dict] = []

    def push(data: bytes, target: Optional[int] = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(data)
        view = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        views.append(view)
        return len(views) - 1

    mat_names = list(materials.keys())
    mat_index = {n: i for i, n in enumerate(mat_names)}
    tex_index_by_mat: Dict[str, int] = {}
    for i, mn in enumerate(mat_names):
        m = materials[mn]
        if m.texture_png is not None:
            vi = push(m.texture_png)
            images.append({"bufferView": vi, "mimeType": "image/png", "name": m.texture_name})
            textures.append({"source": len(images) - 1, "sampler": 0})
            tex_index_by_mat[mn] = len(textures) - 1

    gl_prims = []
    for mat_name, g in prims:
        if mat_name not in mat_index:
            raise KeyError(f"unknown material {mat_name}")
        pos = np.ascontiguousarray(g.pos.astype(F32))
        nrm = np.ascontiguousarray(g.nrm.astype(F32))
        uv = np.ascontiguousarray(g.uv.astype(F32))
        idx = np.ascontiguousarray(g.idx.astype(U32).reshape(-1))
        v_pos = push(pos.tobytes(), 34962)
        v_nrm = push(nrm.tobytes(), 34962)
        v_uv = push(uv.tobytes(), 34962)
        v_idx = push(idx.tobytes(), 34963)
        accessors.append({"bufferView": v_pos, "componentType": 5126, "count": int(len(pos)), "type": "VEC3", "min": [float(x) for x in pos.min(axis=0)], "max": [float(x) for x in pos.max(axis=0)]})
        a_pos = len(accessors) - 1
        accessors.append({"bufferView": v_nrm, "componentType": 5126, "count": int(len(nrm)), "type": "VEC3"})
        a_nrm = len(accessors) - 1
        accessors.append({"bufferView": v_uv, "componentType": 5126, "count": int(len(uv)), "type": "VEC2"})
        a_uv = len(accessors) - 1
        accessors.append({"bufferView": v_idx, "componentType": 5125, "count": int(len(idx)), "type": "SCALAR"})
        a_idx = len(accessors) - 1
        gl_prims.append({
            "attributes": {"POSITION": a_pos, "NORMAL": a_nrm, "TEXCOORD_0": a_uv},
            "indices": a_idx,
            "material": mat_index[mat_name],
            "mode": 4,
        })

    gl_mats = []
    for mn in mat_names:
        m = materials[mn]
        r, g_, b = hex_rgb(m.color)
        pbr: dict = {
            "baseColorFactor": [srgb_to_linear(r), srgb_to_linear(g_), srgb_to_linear(b), float(m.alpha)],
            "metallicFactor": float(max(0.0, min(1.0, m.metallic))),
            "roughnessFactor": float(max(0.0, min(1.0, m.roughness))),
        }
        mat: dict = {"name": mn, "pbrMetallicRoughness": pbr}
        if m.texture_png is not None:
            pbr["baseColorTexture"] = {"index": tex_index_by_mat[mn]}
        er, eg, eb = hex_rgb(m.emissive)
        if max(er, eg, eb) > 0.0:
            mat["emissiveFactor"] = [srgb_to_linear(er), srgb_to_linear(eg), srgb_to_linear(eb)]
            if m.emissive_strength != 1.0:
                mat["extensions"] = {"KHR_materials_emissive_strength": {"emissiveStrength": float(m.emissive_strength)}}
        if m.alpha_mode != "OPAQUE" or m.alpha < 0.999:
            mat["alphaMode"] = m.alpha_mode if m.alpha_mode != "OPAQUE" else "BLEND"
            if mat["alphaMode"] == "MASK":
                mat["alphaCutoff"] = 0.4
        if m.double_sided:
            mat["doubleSided"] = True
        gl_mats.append(mat)

    while len(blob) % 4:
        blob.append(0)
    doc: dict = {
        "asset": {"version": "2.0", "generator": "PCWEngine procedural mesh factory"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": name}],
        "meshes": [{"name": name, "primitives": gl_prims}],
        "materials": gl_mats,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    exts = sorted({e for m in gl_mats if "extensions" in m for e in m["extensions"].keys()})
    if exts:
        doc["extensionsUsed"] = exts
    if textures:
        doc["textures"] = textures
        doc["images"] = images
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    json_bytes = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "
    total = 12 + 8 + len(json_bytes) + 8 + len(blob)
    with path.open("wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(blob), 0x004E4942))
        f.write(bytes(blob))
    return path