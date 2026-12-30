"""Procedural v4 low-poly meshes (frustum bodies, bell nozzles) exported to a derived cache.

Only *presentation* geometry lives here: dimensions come verbatim from the core's
``CraftAnalysis`` (r_bottom_m / r_top_m / height_m / engine_geometry).  Cache files are
generated from those dimensions on demand under the user's temp directory; no authored
GLB / manifest is required for v4.  The returned file URLs are consumed by
``qml/ShapeNode.qml``'s ``shape.k == "mesh"`` branch.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

CACHE_DIR = Path(tempfile.gettempdir()) / "pcw_ui_v4_meshes"


def _url(path: Path) -> str:
    return Path(path).resolve().as_uri()


def _vertex_normals(vertices: Sequence[Tuple[float, float, float]], faces: Sequence[Tuple[int, int, int]]) -> List[Tuple[float, float, float]]:
    acc: List[List[float]] = [[0.0, 0.0, 0.0] for _ in vertices]
    for a, b, c in faces:
        ax, ay, az = vertices[a]
        bx, by, bz = vertices[b]
        cx, cy, cz = vertices[c]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        for idx in (a, b, c):
            acc[idx][0] += nx
            acc[idx][1] += ny
            acc[idx][2] += nz
    out: List[Tuple[float, float, float]] = []
    for n in acc:
        ln = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
        if ln < 1e-12:
            out.append((0.0, 1.0, 0.0))
        else:
            out.append((n[0] / ln, n[1] / ln, n[2] / ln))
    return out


def _write_glb(path: Path, vertices: Sequence[Tuple[float, float, float]], faces: Sequence[Tuple[int, int, int]]) -> None:
    """Write a minimal glTF 2.0 binary with POSITION + NORMAL + uint32 indices.

    Qt Quick 3D does not shade/display meshes that lack NORMAL; trimesh's GLB export omits
    them for raw Trimesh objects, so the presentation cache writes its own compact GLB.
    """
    normals = _vertex_normals(vertices, faces)
    idx = [int(i) for face in faces for i in face]
    idx_bytes = struct.pack(f"<{len(idx)}I", *idx)
    pos_bytes = struct.pack(f"<{len(vertices) * 3}f", *[float(c) for v in vertices for c in v])
    nrm_bytes = struct.pack(f"<{len(normals) * 3}f", *[float(c) for n in normals for c in n])
    def pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + fill * (4 - rem)
    idx_p = pad4(idx_bytes)
    pos_p = pad4(pos_bytes)
    nrm_p = pad4(nrm_bytes)
    bin_blob = idx_p + pos_p + nrm_p
    xs = [v[0] for v in vertices]; ys = [v[1] for v in vertices]; zs = [v[2] for v in vertices]
    gltf = {
        "asset": {"version": "2.0", "generator": "pcw_ui.v4.geometry"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "mesh", "mesh": 0}],
        "meshes": [{
            "name": "mesh",
            "primitives": [{
                "attributes": {"POSITION": 1, "NORMAL": 2},
                "indices": 0,
                "mode": 4,
            }],
        }],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.7, 1.0], "metallicFactor": 0.2, "roughnessFactor": 0.55}}],
        "accessors": [
            {"bufferView": 0, "componentType": 5125, "count": len(idx), "type": "SCALAR", "min": [0], "max": [max(0, len(vertices) - 1)]},
            {"bufferView": 1, "componentType": 5126, "count": len(vertices), "type": "VEC3", "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
            {"bufferView": 2, "componentType": 5126, "count": len(vertices), "type": "VEC3"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(idx_bytes), "target": 34963},
            {"buffer": 0, "byteOffset": len(idx_p), "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(idx_p) + len(pos_p), "byteLength": len(nrm_bytes), "target": 34962},
        ],
        "buffers": [{"byteLength": len(bin_blob)}],
    }
    json_blob = pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total = 12 + 8 + len(json_blob) + 8 + len(bin_blob)
    out = bytearray()
    out += struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(json_blob), 0x4E4F534A) + json_blob
    out += struct.pack("<II", len(bin_blob), 0x004E4942) + bin_blob
    path.write_bytes(bytes(out))


def _export(vertices: Sequence[Tuple[float, float, float]], faces: Sequence[Tuple[int, int, int]], key: str) -> Optional[str]:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    out = CACHE_DIR / f"{key[:48].replace(' ', '_').replace('/', '_').replace(':', '_')}__{digest}_n.glb"
    if out.is_file() and out.stat().st_size > 100:
        return _url(out)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _write_glb(out, vertices, faces)
        return _url(out)
    except Exception:
        return None


def build_frustum_vertices(r_bottom: float, r_top: float, height: float, segments: int = 16) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """Low-poly truncated cone centred at origin, axis +Y (bottom at -h/2, top at +h/2)."""
    rb = max(1e-4, float(r_bottom))
    rt = max(1e-4, float(r_top))
    h = max(1e-4, float(height))
    n = max(6, int(segments))
    verts: List[Tuple[float, float, float]] = []
    yb, yt = -0.5 * h, 0.5 * h
    for i in range(n):
        a = 2.0 * math.pi * i / n
        verts.append((rb * math.cos(a), yb, rb * math.sin(a)))
    for i in range(n):
        a = 2.0 * math.pi * i / n
        verts.append((rt * math.cos(a), yt, rt * math.sin(a)))
    cb = len(verts)
    verts.append((0.0, yb, 0.0))
    ct = len(verts)
    verts.append((0.0, yt, 0.0))
    faces: List[Tuple[int, int, int]] = []
    for i in range(n):
        j = (i + 1) % n
        b_i, b_j = i, j
        t_i, t_j = n + i, n + j
        faces.append((b_i, t_i, t_j))
        faces.append((b_i, t_j, b_j))
        faces.append((cb, b_j, b_i))
        faces.append((ct, t_i, t_j))
    return verts, faces


def frustum_url(r_bottom: float, r_top: float, height: float, segments: int = 16) -> str:
    rb, rt, h = round(float(r_bottom), 4), round(float(r_top), 4), round(float(height), 4)
    key = f"frustum_{rb:.4f}_{rt:.4f}_{h:.4f}_{segments}"
    verts, faces = build_frustum_vertices(rb, rt, h, segments)
    return _export(verts, faces, key) or ""


def build_bell_vertices(throat_r: float, exit_r: float, length: float, segments: int = 16, rings: int = 7) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """Low-poly bell nozzle with origin at gimbal pivot, extending down -Y."""
    rt = max(2e-4, float(throat_r))
    re = max(rt, float(exit_r))
    ln = max(2e-4, float(length))
    n = max(8, int(segments))
    m = max(3, int(rings))
    # internal chamber stub above pivot (short cylinder) + bell profile below 0
    profile: List[Tuple[float, float]] = [(rt * 1.7, 0.18 * ln), (rt * 1.7, 0.05 * ln), (rt, 0.0)]
    for k in range(1, m + 1):
        s = k / m
        r = rt + (re - rt) * (s ** 0.72)
        profile.append((r, -ln * s))
    verts: List[Tuple[float, float, float]] = []
    for r, y in profile:
        for i in range(n):
            a = 2.0 * math.pi * i / n
            verts.append((r * math.cos(a), y, r * math.sin(a)))
    faces: List[Tuple[int, int, int]] = []
    for k in range(len(profile) - 1):
        for i in range(n):
            j = (i + 1) % n
            a0, a1 = k * n + i, k * n + j
            b0, b1 = (k + 1) * n + i, (k + 1) * n + j
            faces.append((a0, b0, b1))
            faces.append((a0, b1, a1))
    # exit lip disk (double-sided material makes interior visible)
    lip_c = len(verts)
    verts.append((0.0, -ln, 0.0))
    base = (len(profile) - 1) * n
    for i in range(n):
        j = (i + 1) % n
        faces.append((lip_c, base + j, base + i))
    # top cap
    top_c = len(verts)
    verts.append((0.0, profile[0][1], 0.0))
    for i in range(n):
        j = (i + 1) % n
        faces.append((top_c, i, j))
    return verts, faces


def bell_url(throat_r: float, exit_r: float, length: float, segments: int = 16) -> str:
    key = f"bell_{round(float(throat_r), 4):.4f}_{round(float(exit_r), 4):.4f}_{round(float(length), 4):.4f}_{segments}"
    verts, faces = build_bell_vertices(throat_r, exit_r, length, segments)
    return _export(verts, faces, key) or ""


def ensure_earth_texture() -> Path:
    """Create a compact procedural equirectangular Earth texture if missing (UI asset only)."""
    out_dir = Path(__file__).resolve().parents[1] / "assets" / "v4"
    out = out_dir / "earth_equirect.png"
    if out.is_file():
        return out
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        from PySide6.QtGui import QColor, QImage

        w, h = 1024, 512
        img = QImage(w, h, QImage.Format.Format_RGB32)
        for py in range(h):
            lat = (0.5 - (py + 0.5) / h) * math.pi
            cl = math.cos(lat)
            sl = math.sin(lat)
            for px in range(w):
                lon = ((px + 0.5) / w - 0.5) * 2.0 * math.pi
                x = cl * math.cos(lon)
                y = sl
                z = cl * math.sin(lon)
                # cheap deterministic continents / cloud noise (presentation texture only)
                land = (
                    math.sin(2.2 * x + 0.7) * math.cos(1.9 * y - 0.4)
                    + 0.55 * math.sin(4.1 * x + 1.7 * z)
                    + 0.35 * math.cos(3.3 * y + 2.0 * z)
                    + 0.25 * math.sin(7.0 * x * y + 1.3)
                )
                cloud = math.sin(9.0 * x + 3.0 * z) * math.cos(8.0 * y + 1.0) + 0.35 * math.sin(17.0 * y)
                if land > 0.34:
                    # green/brown land, polar ice
                    ice = abs(sl) > 0.82
                    if ice:
                        r, g, b = 220, 230, 236
                    else:
                        t = max(0.0, min(1.0, (land - 0.34) / 0.8))
                        r = int(72 + 88 * t)
                        g = int(116 + 42 * t)
                        b = int(70 + 30 * t)
                else:
                    depth = max(0.0, min(1.0, (0.34 - land) / 0.9))
                    ice = abs(sl) > 0.86
                    if ice:
                        r, g, b = 224, 234, 240
                    else:
                        r = int(22 + 20 * (1 - depth))
                        g = int(72 + 42 * (1 - depth))
                        b = int(132 + 54 * (1 - depth))
                if cloud > 0.78:
                    a = min(1.0, (cloud - 0.78) / 0.35)
                    r = int(r + (238 - r) * 0.72 * a)
                    g = int(g + (242 - g) * 0.72 * a)
                    b = int(b + (246 - b) * 0.72 * a)
                img.setPixel(px, py, QColor(r, g, b).rgb())
        img.save(str(out))
        return out
    except Exception:
        return out