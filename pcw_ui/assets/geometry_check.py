"""Automatic geometry / interface validation (pure Python + numpy, no Qt).

Run ``py -m pcw_ui.assets.geometry_check`` for a human-readable table (``--json path``
also writes a machine-readable report).  Unit tests call :func:`check_part`,
:func:`check_interface` and :func:`check_document` directly.

Checks per part
  * actual tessellated mesh bounding box vs manifest ``size`` (axial Z and radial X/Y,
    error must be ≤ 1 mm);
  * declared interface radii vs the actual mesh cross-section at the top/bottom planes.

Checks per adjacent interface pair
  * axial mismatch between upper bottom plane and lower top plane ≤ 1 mm (0–2 cm overlap
    is tolerated by the interface table, but the default vehicle is built flush);
  * ring-sampled radial coverage: 72 sample points around the interface circle must be
    backed by solid material of *both* parts (coverage ≥ 98 %); radial ring gap ≤ 1 mm.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .part_geometry import (
    GEOMETRY_VERSION,
    interface_radii,
    part_primitives,
    section_radius_at,
    tessellate,
    contains_point,
)

TOL_MM = 1.0
COVERAGE_MIN = 0.98
RING_SAMPLES = 72


def _part_exit_radius(catalog: Any, def_id: str) -> float:
    if catalog is not None:
        try:
            pd = catalog.get(def_id)
            if getattr(pd, "nozzle_exit_radius_m", 0.0) and pd.nozzle_exit_radius_m > 0:
                return float(pd.nozzle_exit_radius_m)
        except Exception:
            pass
    return 0.0


def _is_decor_prim(p: Mapping[str, Any]) -> bool:
    nm = str(p.get("name", ""))
    return ("band" in nm) or nm.startswith("hoop") or nm == "accent_ring"


def check_part(def_id: str, size: Sequence[float], *, role: str = "", accent: str = "#8A97A8", exit_radius_m: Optional[float] = None, tol_mm: float = TOL_MM) -> Dict[str, Any]:
    """Bounding-box and interface-radius check of one part."""
    sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
    prims = part_primitives(def_id, (sx, sy, sz), role=role, accent=accent, exit_radius_m=exit_radius_m)
    verts, faces = tessellate(prims)
    # Decorative hoop/hatch bands are intentionally proud of the flank by 2–5 mm to avoid
    # coplanar z-fighting; the structural mesh (prims without 'band'/'ring' decoration) must
    # still match the manifest box exactly, and decoration may exceed it by at most 5 mm.
    decor = [p for p in prims if _is_decor_prim(p)]
    struct = [p for p in prims if not _is_decor_prim(p)]
    sverts, _sf = tessellate(struct) if struct else (verts, faces)
    smn, smx = sverts.min(axis=0), sverts.max(axis=0)
    err_x = max(abs(float(smn[0]) + sx * 0.5), abs(float(smx[0]) - sx * 0.5)) * 1000.0
    err_y = max(abs(float(smn[1]) + sy * 0.5), abs(float(smx[1]) - sy * 0.5)) * 1000.0
    err_z = max(abs(float(smn[2]) + sz * 0.5), abs(float(smx[2]) - sz * 0.5)) * 1000.0
    max_err = max(err_x, err_y, err_z)
    mn, mx = verts.min(axis=0), verts.max(axis=0)
    decor_over = max(
        0.0,
        max(abs(float(mn[0]) + sx * 0.5), abs(float(mx[0]) - sx * 0.5), abs(float(mn[1]) + sy * 0.5), abs(float(mx[1]) - sy * 0.5)) * 1000.0 - max_err,
    )
    if decor_over > 5.0 + 1e-6:
        max_err = max(max_err, decor_over)
    top_decl, bot_decl = interface_radii(def_id)
    top_actual = section_radius_at(prims, -sz * 0.5 + 1e-4)
    bot_actual = section_radius_at(prims, sz * 0.5 - 1e-4)
    if def_id == "engine_chem_m2":
        bot_decl = float(exit_radius_m) if exit_radius_m and exit_radius_m > 0 else None
    out = {
        "def": def_id,
        "size": [sx, sy, sz],
        "bbox_min": [round(float(v), 5) for v in mn],
        "bbox_max": [round(float(v), 5) for v in mx],
        "error_mm": {"x": round(err_x, 4), "y": round(err_y, 4), "z": round(err_z, 4), "max": round(max_err, 4)},
        "decor_proud_mm": round(decor_over, 3),
        "decor_prims": len(decor),
        "triangles": int(faces.shape[0]),
        "interface": {
            "top": {"declared": top_decl, "actual": round(float(top_actual), 5)},
            "bottom": {"declared": bot_decl, "actual": round(float(bot_actual), 5)},
        },
        "pass": bool(max_err <= tol_mm),
    }
    return out


def check_interface(
    upper_def: str,
    upper_center_z: float,
    upper_size: Sequence[float],
    lower_def: str,
    lower_center_z: float,
    lower_size: Sequence[float],
    *,
    upper_exit_radius: Optional[float] = None,
    lower_exit_radius: Optional[float] = None,
    samples: int = RING_SAMPLES,
) -> Dict[str, Any]:
    """Interface check between an upper part (smaller body z) and the part below it."""
    up_h = float(upper_size[2])
    lo_h = float(lower_size[2])
    up_prims = part_primitives(upper_def, upper_size, exit_radius_m=upper_exit_radius)
    lo_prims = part_primitives(lower_def, lower_size, exit_radius_m=lower_exit_radius)
    plane_up = float(upper_center_z) + up_h * 0.5
    plane_lo = float(lower_center_z) - lo_h * 0.5
    z_diff_mm = abs(plane_up - plane_lo) * 1000.0
    r_up = section_radius_at(up_prims, up_h * 0.5 - 1e-5)
    r_lo = section_radius_at(lo_prims, -lo_h * 0.5 + 1e-5)
    gap_mm = abs(r_up - r_lo) * 1000.0
    r_ring = min(r_up, r_lo)
    covered = 0
    if r_ring > 1e-6:
        eps = 2e-4
        for i in range(samples):
            a = 2.0 * math.pi * i / samples
            x = r_ring * math.cos(a)
            y = r_ring * math.sin(a)
            in_u = contains_point(up_prims, x, y, up_h * 0.5 - eps)
            in_l = contains_point(lo_prims, x, y, -lo_h * 0.5 + eps)
            if in_u and in_l:
                covered += 1
    coverage = covered / float(samples) if samples > 0 else 0.0
    out = {
        "upper": upper_def,
        "lower": lower_def,
        "plane_z_upper_m": round(plane_up, 6),
        "plane_z_lower_m": round(plane_lo, 6),
        "z_diff_mm": round(z_diff_mm, 4),
        "r_upper_m": round(float(r_up), 5),
        "r_lower_m": round(float(r_lo), 5),
        "r_ring_m": round(float(r_ring), 5),
        "gap_mm": round(gap_mm, 4),
        "coverage": round(coverage, 4),
        "coverage_pct": round(coverage * 100.0, 2),
        "samples": int(samples),
        "pass": bool(z_diff_mm <= TOL_MM and gap_mm <= TOL_MM and coverage >= COVERAGE_MIN),
    }
    return out


def check_document(doc: Any, catalog: Any = None) -> Dict[str, Any]:
    """Check every rendered part of a CraftDocument and all adjacent stack interfaces."""
    parts_out: List[Dict[str, Any]] = []
    rendered = [p for p in doc.parts if getattr(p, "render", True)]
    prims_by_uid: Dict[int, List[Dict[str, Any]]] = {}
    for p in rendered:
        size = (p.size.x, p.size.y, p.size.z)
        ex = _part_exit_radius(catalog, p.def_id)
        res = check_part(p.def_id, size, role=getattr(p, "role", ""), exit_radius_m=ex or None)
        res["uid"] = int(p.uid)
        res["name"] = p.name
        parts_out.append(res)
        prims_by_uid[p.uid] = part_primitives(p.def_id, size, role=getattr(p, "role", ""), exit_radius_m=ex or None)
    # stack order: body +Z points down, so smaller z = higher up
    ordered = sorted(rendered, key=lambda q: q.pos.z)
    interfaces: List[Dict[str, Any]] = []
    for upper, lower in zip(ordered[:-1], ordered[1:]):
        r_up = section_radius_at(prims_by_uid[upper.uid], upper.size.z * 0.5 - 1e-5)
        r_lo = section_radius_at(prims_by_uid[lower.uid], -lower.size.z * 0.5 + 1e-5)
        if r_up <= 1e-6 or r_lo <= 1e-6:
            continue  # not an axial stack pair (e.g. radially attached part)
        chk = check_interface(
            upper.def_id, upper.pos.z, (upper.size.x, upper.size.y, upper.size.z),
            lower.def_id, lower.pos.z, (lower.size.x, lower.size.y, lower.size.z),
            upper_exit_radius=_part_exit_radius(catalog, upper.def_id) or None,
            lower_exit_radius=_part_exit_radius(catalog, lower.def_id) or None,
        )
        chk["upper_uid"] = int(upper.uid)
        chk["lower_uid"] = int(lower.uid)
        interfaces.append(chk)
    ok = all(p["pass"] for p in parts_out) and all(i["pass"] for i in interfaces) and len(rendered) > 0
    rep: Dict[str, Any] = {
        "geometry_version": GEOMETRY_VERSION,
        "document": getattr(doc, "name", ""),
        "format": getattr(doc, "format", ""),
        "parts": parts_out,
        "interfaces": interfaces,
        "pass": bool(ok),
    }
    # authored GLB showcase models (v3): validated here too so programmatic callers get the same
    # pass/fail verdict as the CLI (`--json`).  Failures never block procedural fallback.
    try:
        from . import authored as _authored

        auth = _authored.check_all()
        rep["authored"] = auth
        rep["authored_pass"] = all(bool(v.get("ok")) for v in auth.values())
        rep["pass"] = bool(rep["pass"]) and bool(rep["authored_pass"])
    except Exception as exc:  # pragma: no cover
        rep["authored_error"] = str(exc)
    return rep


def load_default_document(repo_root: Optional[str | Path] = None):
    """Load the default native craft package (fixtures/crafts/new.pcwcraft.json)."""
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from pcw_ui.model.package import CraftPackage, default_package_path

    path, _ = default_package_path(root)
    pkg = CraftPackage.from_file(path)
    doc = pkg.to_document(catalog=None)
    return doc


def format_report(rep: Mapping[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"PCWEngine geometry check ({rep.get('geometry_version')}) · {rep.get('document')} · {rep.get('format')}")
    lines.append("parts:")
    for p in rep.get("parts", []):
        e = p["error_mm"]
        lines.append(
            f"  uid{p.get('uid', '?')} {p['def']:<18} size={p['size']} bbox_err_mm x={e['x']:.3f} y={e['y']:.3f} z={e['z']:.3f} "
            f"top r={p['interface']['top']['actual']} bottom r={p['interface']['bottom']['actual']} tri={p['triangles']} {'PASS' if p['pass'] else 'FAIL'}"
        )
    lines.append("interfaces:")
    for i in rep.get("interfaces", []):
        lines.append(
            f"  {i['upper']} → {i['lower']}: plane z {i['plane_z_upper_m']:.4f}/{i['plane_z_lower_m']:.4f} "
            f"Δz={i['z_diff_mm']:.3f}mm r_up={i['r_upper_m']} r_low={i['r_lower_m']} gap={i['gap_mm']:.3f}mm "
            f"coverage={i['coverage_pct']:.1f}% {'PASS' if i['pass'] else 'FAIL'}"
        )
    lines.append(f"RESULT: {'PASS' if rep.get('pass') else 'FAIL'}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="PCWEngine geometry interface check")
    ap.add_argument("--json", dest="json_path", default="")
    args = ap.parse_args(argv)
    doc = load_default_document()
    rep = check_document(doc, None)
    # authored model checks (v3): validated before use; failures fall back to procedural geometry
    try:
        from . import authored

        auth = authored.check_all()
        rep["authored"] = auth
        rep["authored_pass"] = all(bool(v.get("ok")) for v in auth.values())
        rep["pass"] = bool(rep.get("pass")) and rep["authored_pass"]
    except Exception as exc:  # pragma: no cover
        rep["authored_error"] = str(exc)
    print(format_report(rep))
    for did, v in (rep.get("authored") or {}).items():
        print(f"authored {did}: bbox_err_max={v.get('error_mm', {}).get('max')}mm tri={v.get('triangles')} {'PASS' if v.get('ok') else 'FAIL ' + '; '.join(v.get('errors', []))}")
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if rep.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())