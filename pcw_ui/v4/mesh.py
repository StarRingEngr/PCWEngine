"""Continuous revolution meshes for PCWEngine v4.1 (U3).

Pure-Python mesh generation (single continuous side surface, shared ring vertices,
analytic normals, independent cap vertex normals) plus a tiny Qt Quick 3D geometry
provider.  It replaces the old stacked-cylinder frustum workaround; no GLB files and
no runtime file:// mesh loading are needed.
"""

from __future__ import annotations

import math
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_SLICES = 64
BELL_RINGS = 8

# gid -> {"kind": "frustum"|"bell", "mesh": <built mesh>, "stats": <payload summary>}
_SPECS: Dict[str, Dict[str, Any]] = {}
_LIBRARY: Any = None


def _normalize(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-12:
        return (0.0, 1.0, 0.0)
    return (v[0] / n, v[1] / n, v[2] / n)


def build_revolved_mesh(
    profile: Sequence[Tuple[float, float]],
    derivatives: Sequence[float],
    *,
    slices: int = DEFAULT_SLICES,
    cap_top: bool = True,
    cap_bottom: bool = True,
) -> Dict[str, Any]:
    """Revolve an ascending-y profile ``[(y, r), ...]`` around the Y axis.

    * side rings hold exactly ``slices`` vertices each (shared by both adjacent
      triangles around the circumference and by the neighbouring profile band);
    * normals are analytic from the profile slope ``dr/dy``: outward radial/Y
      direction ``(1, -dr/dy)`` normalized;
    * end caps use their own vertices/normals so cap shading never bleeds into the
      side surface.  No overlapping bands or scale hacks are used.
    """
    if len(profile) < 2:
        raise ValueError("profile needs at least two rings")
    if len(derivatives) != len(profile):
        raise ValueError("one derivative per profile ring is required")
    n = max(8, int(slices))
    nring = len(profile)
    verts: List[Tuple[float, float, float]] = []
    normals: List[Tuple[float, float, float]] = []
    uvs: List[Tuple[float, float]] = []
    indices: List[int] = []

    def lat(j: int) -> Tuple[float, float]:
        a = 2.0 * math.pi * float(j) / float(n)
        return math.cos(a), math.sin(a)

    # ---- single continuous side band (shared ring vertices)
    side_base = 0
    for i, (y, r) in enumerate(profile):
        drdy = float(derivatives[i])
        nr, ny, _ = _normalize((1.0, -drdy, 0.0))
        if abs(ny) < 1e-12:
            ny = 0.0  # avoid negative-zero normals on exact cylinders
        for j in range(n):
            c, s = lat(j)
            verts.append((float(r) * c, float(y), float(r) * s))
            normals.append((nr * c, ny, nr * s))
            uvs.append((float(j) / float(n), float(i) / float(max(1, nring - 1))))

    def _tri(a: int, b: int, c: int) -> None:
        pa, pb, pc = verts[a], verts[b], verts[c]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if cx * cx + cy * cy + cz * cz <= 1e-18:
            return
        indices.extend((a, b, c))

    side_triangles = 0
    for i in range(nring - 1):
        r0 = float(profile[i][1])
        r1 = float(profile[i + 1][1])
        for j in range(n):
            a = side_base + i * n + j
            b = side_base + i * n + (j + 1) % n
            c = side_base + (i + 1) * n + j
            d = side_base + (i + 1) * n + (j + 1) % n
            before = len(indices) // 3
            if r0 > 1e-9:
                if r1 > 1e-9:
                    _tri(a, c, b)
                    _tri(b, c, d)
                else:
                    _tri(a, c, b)
            elif r1 > 1e-9:
                _tri(a, c, d)
            side_triangles += len(indices) // 3 - before

    def add_cap(y: float, r: float, normal_y: float, inward_fan: bool = False) -> int:
        if r <= 1e-9:
            return 0
        base = len(verts)
        b = 0.5 if inward_fan else -0.5
        ny = float(normal_y)
        verts.append((0.0, float(y), 0.0))
        normals.append((0.0, ny, 0.0))
        uvs.append((0.5, 0.5))
        for j in range(n):
            c, s = lat(j)
            verts.append((float(r) * c, float(y), float(r) * s))
            normals.append((0.0, ny, 0.0))
            uvs.append((0.5 + 0.5 * c, 0.5 + 0.5 * s))
        before = len(indices) // 3
        for j in range(n):
            a = base
            v1 = base + 1 + j
            v2 = base + 1 + (j + 1) % n
            # Counter-clockwise outward winding: bottom cap faces -Y, top cap +Y.
            if ny >= 0.0:
                _tri(a, v2, v1)
            else:
                _tri(a, v1, v2)
        return len(indices) // 3 - before

    cap_tris = 0
    if cap_bottom:
        cap_tris += add_cap(float(profile[0][0]), float(profile[0][1]), -1.0)
    if cap_top:
        cap_tris += add_cap(float(profile[-1][0]), float(profile[-1][1]), +1.0)

    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    return {
        "vertices": verts,
        "normals": normals,
        "uvs": uvs,
        "indices": indices,
        "vertex_count": len(verts),
        "triangle_count": len(indices) // 3,
        "side_vertex_count": side_base + nring * n,
        "cap_vertex_count": len(verts) - nring * n,
        "side_triangles": side_triangles,
        "cap_triangles": cap_tris,
        "slices": n,
        "rings": nring,
        "bounds": ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))),
        "shared_ring_vertices": True,
        "analytic_normals": True,
        "independent_cap_normals": True,
        "overlap_bands": 0,
    }


def _frustum_stats(mesh: Dict[str, Any], rb: float, rt: float, h: float, slices: int) -> Dict[str, Any]:
    return {
        "kind": "frustum",
        "slices": int(mesh["slices"]),
        "rings": int(mesh["rings"]),
        "side_vertices": int(mesh["side_vertex_count"]),
        "cap_vertices": int(mesh["cap_vertex_count"]),
        "vertex_count": int(mesh["vertex_count"]),
        "triangle_count": int(mesh["triangle_count"]),
        "bounds": [[round(v, 5) for v in mesh["bounds"][0]], [round(v, 5) for v in mesh["bounds"][1]]],
        "r_bottom_m": round(float(rb), 5),
        "r_top_m": round(float(rt), 5),
        "height_m": round(float(h), 5),
        "shared_ring_vertices": True,
        "analytic_normals": True,
        "independent_cap_normals": True,
        "overlap_bands": 0,
        "stacked_cylinders": False,
        "contains_seam_duplicate_ring": False,
    }


def get_frustum_mesh(r_bottom: float, r_top: float, height_m: float, slices: int = DEFAULT_SLICES) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    rb = max(0.0, float(r_bottom))
    rt = max(0.0, float(r_top))
    h = max(1e-4, float(height_m))
    n = max(48, int(slices))
    gid = f"frustum:{rb:.5f}:{rt:.5f}:{h:.5f}:{n}"
    if gid not in _SPECS:
        profile = [(-0.5 * h, rb), (0.5 * h, rt)]
        drdy = (rt - rb) / h
        mesh = build_revolved_mesh(profile, [drdy, drdy], slices=n, cap_top=True, cap_bottom=True)
        stats = _frustum_stats(mesh, rb, rt, h, n)
        _SPECS[gid] = {"kind": "frustum", "mesh": mesh, "stats": stats}
    spec = _SPECS[gid]
    return gid, spec["mesh"], spec["stats"]


def _bell_ring_table(y_top: float, y_bottom: float, r_throat: float, r_exit: float, r_chamber: float) -> List[Tuple[float, float, float]]:
    """Top->bottom bell profile entries ``(y, r, dr/dy)`` with analytic slopes."""
    L = max(1e-4, float(y_top) - float(y_bottom))
    rt = max(1e-4, float(r_throat))
    re = max(rt, float(r_exit))
    rc = max(rt, float(r_chamber))
    # combustion/chamber contraction then a smooth bell (half-cosine expansion,
    # analytic derivative); rings are shared by both adjacent bands.
    out: List[Tuple[float, float, float]] = []
    for t in (0.0, 0.06, 0.12):
        rr = rc + (rt - rc) * (t / 0.12)
        drdt = (rt - rc) / 0.12
        out.append((y_top - t * L, rr, drdt / (-L)))
    t0 = 0.20
    out.append((y_top - t0 * L, rt, 0.0))
    span = 1.0 - t0
    for k in range(1, 6):
        u = float(k) / 5.0
        t = t0 + span * u
        rr = rt + (re - rt) * 0.5 * (1.0 - math.cos(math.pi * u))
        drdt = (re - rt) * 0.5 * math.pi * math.sin(math.pi * u) / span
        out.append((y_top - t * L, rr, drdt / (-L)))
    return out


def _bell_stats(mesh: Dict[str, Any], pivot_y: float, exit_y: float, r_throat: float, r_exit: float, slices: int) -> Dict[str, Any]:
    return {
        "kind": "bell",
        "slices": int(mesh["slices"]),
        "rings": int(mesh["rings"]),
        "side_vertices": int(mesh["side_vertex_count"]),
        "cap_vertices": int(mesh["cap_vertex_count"]),
        "vertex_count": int(mesh["vertex_count"]),
        "triangle_count": int(mesh["triangle_count"]),
        "bounds": [[round(v, 5) for v in mesh["bounds"][0]], [round(v, 5) for v in mesh["bounds"][1]]],
        "pivot_local_y": round(float(pivot_y), 5),
        "exit_local_y": round(float(exit_y), 5),
        "throat_radius_m": round(float(r_throat), 5),
        "exit_radius_m": round(float(r_exit), 5),
        "shared_ring_vertices": True,
        "analytic_normals": True,
        "overlap_bands": 0,
        "profile": "chamber+throat+smooth_bell",
    }


def get_bell_mesh(pivot_y: float, exit_y: float, r_throat: float, r_exit: float, r_chamber: Optional[float] = None, slices: int = DEFAULT_SLICES) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    pv = float(pivot_y)
    ex = min(float(exit_y), pv - 1e-3)
    rt = max(1e-3, float(r_throat))
    re = max(rt, float(r_exit))
    rc = max(rt, float(r_chamber) if r_chamber is not None else rt * 1.65)
    n = max(48, int(slices))
    gid = f"bell:{pv:.5f}:{ex:.5f}:{rt:.5f}:{re:.5f}:{rc:.5f}:{n}"
    if gid not in _SPECS:
        top_down = _bell_ring_table(0.0, ex - pv, rt, re, rc)
        profile = [(y, r) for (y, r, _d) in reversed(top_down)]
        derivatives = [d for (_y, _r, d) in reversed(top_down)]
        mesh = build_revolved_mesh(profile, derivatives, slices=n, cap_top=False, cap_bottom=False)
        stats = _bell_stats(mesh, pv, ex, rt, re, n)
        _SPECS[gid] = {"kind": "bell", "mesh": mesh, "stats": stats}
    spec = _SPECS[gid]
    return gid, spec["mesh"], spec["stats"]


def mesh_spec(gid: str) -> Optional[Dict[str, Any]]:
    return _SPECS.get(gid)


def clear_mesh_specs() -> None:
    _SPECS.clear()


# ---------------------------------------------------------------------- Qt runtime
def _make_geometry(mesh: Dict[str, Any]) -> Any:
    """Create a native QQuick3DGeometry from a built continuous mesh."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QVector3D
    from PySide6.QtQuick3D import QQuick3DGeometry as Q3G

    g = Q3G()
    stride = 32
    vbuf = bytearray()
    verts = mesh["vertices"]
    normals = mesh["normals"]
    uvs = mesh["uvs"]
    for i in range(len(verts)):
        p = verts[i]
        nrm = normals[i]
        uv = uvs[i]
        vbuf.extend(struct.pack("<8f", float(p[0]), float(p[1]), float(p[2]),
                                float(nrm[0]), float(nrm[1]), float(nrm[2]),
                                float(uv[0]), float(uv[1])))
    ibuf = struct.pack("<%dI" % len(mesh["indices"]), *[int(v) for v in mesh["indices"]])
    g.setStride(stride)
    g.setPrimitiveType(Q3G.PrimitiveType.Triangles)
    A = Q3G.Attribute
    g.addAttribute(A.Semantic.PositionSemantic, 0, A.ComponentType.F32Type)
    g.addAttribute(A.Semantic.NormalSemantic, 12, A.ComponentType.F32Type)
    g.addAttribute(A.Semantic.TexCoordSemantic, 24, A.ComponentType.F32Type)
    # Qt 6.12 requires an explicit U32 index attribute when setIndexData() is used.
    g.addAttribute(A.Semantic.IndexSemantic, 0, A.ComponentType.U32Type)
    g.setVertexData(QByteArray(bytes(vbuf)))
    g.setIndexData(QByteArray(ibuf))
    lo, hi = mesh["bounds"]
    g.setBounds(QVector3D(lo[0], lo[1], lo[2]), QVector3D(hi[0], hi[1], hi[2]))
    g.update()
    return g


class MeshLibrary:
    """QML-facing provider: ``meshLab.geometry(gid)`` -> QQuick3DGeometry.

    QML must reference ``meshLab`` via a guarded ``typeof meshLab !== "undefined"`` check;
    see ShapeNode.qml.  Geometries are cached by gid for the app lifetime.
    """

    def __new__(cls):
        # Lazy import QObject so pure mesh unit tests do not need a live Qt app.
        from PySide6.QtCore import QObject, Slot

        if not hasattr(cls, "_qobject_cls"):
            class _MeshLibraryQObject(QObject):
                def __init__(self) -> None:
                    super().__init__()
                    self._geoms: Dict[str, Any] = {}

                @Slot(str, result="QVariant")
                def geometry(self, gid: str) -> Any:
                    gid = str(gid or "")
                    spec = _SPECS.get(gid)
                    if spec is None:
                        return None
                    # Always hand QML a fresh native geometry object.  Reusing one
                    # QQuick3DGeometry across destroyed Models / bindings proved
                    # unreliable on Qt 6.12 (a stale binding could stay invisible).
                    g = _make_geometry(spec["mesh"])
                    g.setParent(self)
                    self._geoms[gid] = g
                    return g

                @Slot(str, result="QVariantMap")
                def stats(self, gid: str) -> Dict[str, Any]:
                    spec = _SPECS.get(str(gid or ""))
                    return dict(spec["stats"]) if spec else {}

                @Slot()
                def disposeGeometries(self) -> None:
                    """Delete cached QQuick3DGeometry objects while a Quick3D window still exists."""
                    try:
                        from shiboken6 import delete
                    except Exception:
                        delete = None
                    geoms = list(self._geoms.values())
                    self._geoms.clear()
                    for g in geoms:
                        try:
                            if delete is not None:
                                delete(g)
                            else:
                                g.setParent(None)
                                g.deleteLater()
                        except Exception:
                            pass

            cls._qobject_cls = _MeshLibraryQObject
        return cls._qobject_cls()


def get_mesh_library() -> Any:
    global _LIBRARY
    if _LIBRARY is None:
        _LIBRARY = MeshLibrary()
    return _LIBRARY


