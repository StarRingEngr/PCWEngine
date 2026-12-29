"""Authored-model boundary (v3): optional hand-authored GLB parts under ``assets/models/``.

Asset pipeline rules (task book §8):

* **procedural parts** (tanks, decouplers, simple structures …) are generated parametrically
  from ``part_geometry.py`` so arbitrary manifest sizes keep seamless interfaces.  The
  versioned GLBs under ``assets/cache/`` are *derived caches* — never edit them by hand;
  a changed geometry version or manifest size overwrites them automatically.
* **authored parts** are fixed-appearance showcase parts stored at
  ``pcw_ui/assets/models/<def_id>.glb`` and registered in ``assets/models/manifest.json``
  (file name, declared render-local extents ``[x, y_up, z]`` in metres, tolerance, origin,
  axial convention, anchors such as the nozzle exit plane, author/notes).  The generator and
  the cache never overwrite files in ``models/``.
* Before an authored model is used it must pass :func:`validate_authored`: GLB readable,
  bounding box matches the declared extents within ``tol_mm`` (default 1 mm), origin centred
  on the bounding box, and — when the manifest/anchor declares a nozzle exit radius — the
  cross-section at the exit plane matches that physical radius.  On any failure the caller
  logs a warning and falls back to the procedural geometry (never silently clips).

Authored models only improve the *look*; core dimensions / mass / interface truth always
come from the core catalog and ``part_geometry`` interface tables.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

MODELS_DIR = Path(__file__).resolve().parent / "models"
MANIFEST_PATH = MODELS_DIR / "manifest.json"

_cache: Dict[str, Any] = {"mtime": None, "manifest": None}
_check_cache: Dict[Tuple[str, float], Dict[str, Any]] = {}
warnings: List[str] = []


def _manifest() -> Dict[str, Any]:
    try:
        mt = MANIFEST_PATH.stat().st_mtime if MANIFEST_PATH.is_file() else None
    except OSError:
        mt = None
    if _cache["manifest"] is not None and _cache["mtime"] == mt:
        return _cache["manifest"]
    data: Dict[str, Any] = {"version": 1, "parts": {}}
    if MANIFEST_PATH.is_file():
        try:
            raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("parts"), dict):
                data = raw
        except Exception as exc:
            _warn(f"authored manifest 读取失败：{exc}")
    _cache["mtime"] = mt
    _cache["manifest"] = data
    return data


def _warn(msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


def manifest_entry(def_id: str) -> Optional[Dict[str, Any]]:
    parts = _manifest().get("parts") or {}
    ent = parts.get(str(def_id))
    return ent if isinstance(ent, dict) else None


def authored_files() -> List[str]:
    return [str(e.get("file")) for e in (_manifest().get("parts") or {}).values() if isinstance(e, dict)]


def authored_path(def_id: str) -> Optional[Path]:
    ent = manifest_entry(def_id)
    if not ent:
        return None
    fname = str(ent.get("file") or "")
    if not fname:
        return None
    p = (MODELS_DIR / fname).resolve()
    try:
        p.relative_to(MODELS_DIR.resolve())
    except ValueError:
        _warn(f"authored 路径越界：{fname}")
        return None
    return p if p.is_file() else None


def _mesh_from_glb(path: Path) -> Any:
    import trimesh  # type: ignore

    loaded = trimesh.load(str(path), force="scene")
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if hasattr(g, "vertices")]
        if not geoms:
            raise ValueError("GLB 中没有网格")
        mesh = trimesh.util.concatenate(geoms)
    else:
        mesh = loaded
    return mesh


def validate_authored(def_id: str, size: Optional[Sequence[float]] = None, *, tol_mm: Optional[float] = None) -> Dict[str, Any]:
    """Validate an authored model against its manifest entry (and optional scene size).

    ``size`` is the render-local extents ``(x, y_up, z)`` that the renderer will use for the
    part (same axes as ``part_geometry`` output: +Y axial).  Returns a report dict with
    ``ok`` / ``errors``.
    """
    ent = manifest_entry(def_id)
    if not ent:
        return {"def": def_id, "ok": False, "errors": ["manifest 中没有该零件"], "warnings": []}
    path = authored_path(def_id)
    if path is None:
        return {"def": def_id, "ok": False, "errors": [f"找不到 authored 文件 {ent.get('file')}"], "warnings": []}
    try:
        key = (str(path), float(path.stat().st_mtime))
    except OSError:
        key = (str(path), 0.0)
    cached = _check_cache.get(key)
    if cached is not None:
        # a size-less validation only reuses a passing cached report; a size-specific one must match
        if size is None and cached.get("ok") and cached.get("_size") is None:
            return cached
        if size is not None and cached.get("_size") == [round(float(v), 4) for v in size]:
            return cached
    errors: List[str] = []
    warns: List[str] = []
    tol = float(tol_mm if tol_mm is not None else ent.get("tol_mm", 1.0))
    declared = [float(v) for v in (ent.get("size") or [1.0, 1.0, 1.0])]
    # catalog / scene size compatibility (render-local extents [x, y_up, z] must match the declared model size)
    if size is not None:
        want = [float(size[0]), float(size[1]), float(size[2])]
        if any(abs(want[i] - declared[i]) > max(0.011, declared[i] * 0.04) for i in range(3)):
            errors.append(f"模型尺寸 {declared} 与目录尺寸 {[round(v, 3) for v in want]} 不一致")
    try:
        mesh = _mesh_from_glb(path)
    except Exception as exc:
        return {"def": def_id, "ok": False, "errors": [f"GLB 读取失败：{exc}"], "warnings": [], "file": str(path)}
    if str(ent.get("unit", "m")).lower() not in ("m", "meter", "metre", "meters", "metres"):
        errors.append(f"不支持的 manifest 单位 {ent.get('unit')!r}（要求 m）")
    if str(ent.get("up", "y")).lower() != "y" or str(ent.get("axial", "y")).lower() != "y":
        errors.append("authored 模型约定 +Y 向上且轴向为 Y（render-local）")
    mn = mesh.bounds[0]
    mx = mesh.bounds[1]
    ext = [float(mx[i] - mn[i]) for i in range(3)]
    center = [float((mx[i] + mn[i]) * 0.5) for i in range(3)]
    err_mm = [abs(ext[i] - declared[i]) * 1000.0 for i in range(3)]
    ctr_mm = [abs(center[i]) * 1000.0 for i in range(3)]
    if max(err_mm) > tol:
        errors.append("包围盒误差 %.2f mm 超出容差 %.2f mm（实测 %s，声明 %s）" % (max(err_mm), tol, [round(v, 4) for v in ext], declared))
    if max(ctr_mm) > tol:
        errors.append("原点未居中（中心偏移 %s mm）" % [round(v, 2) for v in ctr_mm])
    # axial interface planes: mesh must reach both ends (no floating gap)
    if abs(float(mn[1]) + declared[1] * 0.5) * 1000.0 > tol or abs(float(mx[1]) - declared[1] * 0.5) * 1000.0 > tol:
        errors.append("轴向接口平面未贴合声明边界")
    # nozzle exit radius (engines): bottom cross-section at the exit plane must equal the physical radius
    exit_r = ent.get("nozzle_exit_radius_m")
    if exit_r is not None:
        try:
            r_exit = float(exit_r)
            band = mesh.vertices[mesh.vertices[:, 1] <= float(mn[1]) + max(0.004, declared[1] * 0.03)]
            if band.shape[0] < 3:
                errors.append("喷口出口平面附近没有可测截面的顶点")
            else:
                # base ring of a bell nozzle is a thin shell; compare radial extents at the exit band
                r_meas = float(max(abs(band[:, 0]).max(), abs(band[:, 2]).max()))
                if abs(r_meas - r_exit) > max(0.006, tol * 0.002):
                    errors.append("喷口出口半径实测 %.4f m ≠ 物理 nozzle_exit_radius_m %.4f m" % (r_meas, r_exit))
        except Exception as exc:
            errors.append(f"喷口半径校验失败：{exc}")
    anchors = ent.get("anchors") or {}
    if isinstance(anchors, dict):
        for name, a in anchors.items():
            if not isinstance(a, dict):
                continue
            p = a.get("position_m")
            if isinstance(p, (list, tuple)) and len(p) == 3:
                tol_a = float(a.get("tol_mm", 2.0)) / 1000.0
                if any(abs(float(p[i]) - declared[i] * 0.5) > tol_a + 1e-6 for i in (0, 1, 2)) and bool(a.get("on_boundary", False)):
                    warns.append(f"锚点 {name} 不在边界上：{p}")
    out = {
        "def": def_id,
        "ok": not errors,
        "errors": errors,
        "warnings": warns,
        "file": str(path),
        "bbox_min": [round(float(v), 5) for v in mn],
        "bbox_max": [round(float(v), 5) for v in mx],
        "extents": [round(v, 5) for v in ext],
        "declared": declared,
        "error_mm": {"x": round(err_mm[0], 4), "y": round(err_mm[1], 4), "z": round(err_mm[2], 4), "max": round(max(err_mm), 4)},
        "center_offset_mm": [round(v, 4) for v in ctr_mm],
        "triangles": int(len(getattr(mesh, "faces", []))),
        "anchors": anchors if isinstance(anchors, dict) else {},
        "author": ent.get("author", ""),
        "notes": ent.get("notes", ""),
        "_size": [round(float(v), 4) for v in size] if size is not None else None,
    }
    _check_cache[key] = out
    if not out["ok"]:
        _warn(f"authored {def_id} 校验失败，已回退程序化几何：" + "；".join(errors))
    return out


def resolve(def_id: str, size: Optional[Sequence[float]] = None) -> Optional[Path]:
    """Authored GLB for *def_id* if declared, present and valid; otherwise ``None`` (procedural)."""
    if manifest_entry(def_id) is None:
        return None
    rep = validate_authored(def_id, size)
    if rep.get("ok"):
        return Path(rep["file"])
    return None


def check_all() -> Dict[str, Any]:
    """Validate every authored entry against its declared manifest size."""
    out: Dict[str, Any] = {}
    for did in (_manifest().get("parts") or {}):
        out[did] = validate_authored(str(did), None)
    return out