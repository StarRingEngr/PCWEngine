"""Build the checked-in authored showcase GLBs under ``pcw_ui/assets/models/`` (v3).

Only *fixed-appearance showcase parts* are authored here (``probe_core``, ``capsule_mk1``).
Parametric parts stay procedural (``part_geometry.py``); caches under ``assets/cache`` are
derived and must never be edited by hand.  Re-run this script only when intentionally
re-authoring a model, then run::

    py -m pcw_ui.assets.geometry_check
    py -m pcw_ui.assets.preview_sheet --out reports/ui_redesign/v3/model_sheet.png

Authored convention (render-local, metres): +Y up = axial, +X right, +Z depth, origin at the
bounding-box centre, full extents equal the declared manifest ``size``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np

MODELS_DIR = Path(__file__).resolve().parent / "models"


def _color(rgb: Sequence[int], n: int) -> np.ndarray:
    arr = np.zeros((n, 4), dtype=np.uint8)
    arr[:, 0] = rgb[0]
    arr[:, 1] = rgb[1]
    arr[:, 2] = rgb[2]
    arr[:, 3] = 255
    return arr


def _mesh(trimesh: Any, kind: str, color: Sequence[int], **kw: Any) -> Any:
    if kind == "cyl":
        m = trimesh.creation.cylinder(radius=float(kw["radius"]), height=float(kw["height"]), sections=int(kw.get("sections", 48)))
        # cylinder axis is Z → rotate to +Y
        m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2.0, [1, 0, 0]))
    elif kind == "cone":
        m = trimesh.creation.cone(radius=float(kw["radius"]), height=float(kw["height"]), sections=int(kw.get("sections", 48)))
        m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2.0, [1, 0, 0]))
    elif kind == "box":
        ext = kw["extents"]
        m = trimesh.creation.box(extents=(float(ext[0]), float(ext[1]), float(ext[2])))
    else:
        raise ValueError(kind)
    m.apply_translation(kw.get("at", (0.0, 0.0, 0.0)))
    m.visual.face_colors = _color(color, len(m.faces))
    return m


def _probe_core(trimesh: Any) -> Any:
    dark = (44, 58, 78)
    light = (196, 205, 216)
    accent = (56, 122, 186)
    parts = [
        _mesh(trimesh, "cyl", dark, radius=0.30, height=0.80, at=(0.0, 0.0, 0.0)),
        _mesh(trimesh, "cyl", accent, radius=0.18, height=0.10, at=(0.0, 0.45, 0.0)),
        _mesh(trimesh, "cyl", accent, radius=0.18, height=0.10, at=(0.0, -0.45, 0.0)),
        # two solar wings reaching the full 1.0 m x-extent and 1.0 m z-extent
        _mesh(trimesh, "box", (40, 74, 124), extents=(0.35, 0.02, 1.0), at=(0.325, 0.0, 0.0)),
        _mesh(trimesh, "box", (40, 74, 124), extents=(0.35, 0.02, 1.0), at=(-0.325, 0.0, 0.0)),
        # wing roots connect the core to the panels (no floating decoration)
        _mesh(trimesh, "box", light, extents=(0.16, 0.06, 0.16), at=(0.20, 0.0, 0.0)),
        _mesh(trimesh, "box", light, extents=(0.16, 0.06, 0.16), at=(-0.20, 0.0, 0.0)),
        # small antenna strut on the top cap
        _mesh(trimesh, "cyl", light, radius=0.03, height=0.30, at=(0.0, 0.35, 0.12)),
    ]
    m = trimesh.util.concatenate(parts)
    return m


def _capsule_mk1(trimesh: Any) -> Any:
    """Render-local extents [2.5, 3.0, 2.5] (catalog body 2.5 × 2.5 × 3.0)."""
    skirt = (58, 66, 78)
    hull = (208, 214, 222)
    band = (216, 122, 52)
    parts = [
        _mesh(trimesh, "cyl", skirt, radius=1.25, height=0.75, at=(0.0, -1.125, 0.0)),      # y -1.50 … -0.75
        _mesh(trimesh, "cyl", hull, radius=1.15, height=1.30, at=(0.0, -0.10, 0.0)),        # y -0.75 … +0.55
        _mesh(trimesh, "cyl", band, radius=1.18, height=0.12, at=(0.0, 0.28, 0.0)),          # band proud 3 cm
        # nose cone: trimesh cone spans 0..h (+Y): base r 1.15 at y = +0.55 → apex y = +1.50
        _mesh(trimesh, "cone", hull, radius=1.15, height=0.95, at=(0.0, 0.55, 0.0)),
        # small RCS block flush on the skirt (within bbox)
        _mesh(trimesh, "box", band, extents=(0.14, 0.20, 0.10), at=(1.13, -1.125, 0.0)),
    ]
    return trimesh.util.concatenate(parts)


def build(out_dir: Path = MODELS_DIR) -> Dict[str, Any]:
    import trimesh  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("probe_core", "probe_core.glb", [1.0, 1.0, 1.0], _probe_core, "固定外观展示件：核心舱 + 太阳能翼，全尺寸 1.0 m 立方体内"),
        ("capsule_mk1", "capsule_mk1.glb", [2.5, 3.0, 2.5], _capsule_mk1, "固定外观展示件：指令舱（隔热裙 + 筒段 + 锥形返回体），渲染局部 +Y 轴向高 3.0 m"),
    ]
    manifest_parts: Dict[str, Any] = {}
    report: Dict[str, Any] = {}
    for def_id, fname, size, fn, notes in specs:
        mesh = fn(trimesh)
        path = out_dir / fname
        mesh.export(str(path))
        mn, mx = mesh.bounds
        ext = [round(float(mx[i] - mn[i]), 5) for i in range(3)]
        manifest_parts[def_id] = {
            "file": fname,
            "size": size,
            "unit": "m",
            "up": "y",
            "axial": "y",
            "origin": "center",
            "tol_mm": 1.0,
            "author": "PCWEngine UI (authored showcase)",
            "notes": notes,
            "anchors": {
                "top": {"position_m": [0.0, round(size[1] * 0.5, 4), 0.0], "normal": [0.0, 1.0, 0.0], "on_boundary": True, "note": "核心 body -Z 顶部接口"},
                "bottom": {"position_m": [0.0, round(-size[1] * 0.5, 4), 0.0], "normal": [0.0, -1.0, 0.0], "on_boundary": True, "note": "核心 body +Z 底部接口"},
            },
        }
        report[def_id] = {"file": str(path), "extents": ext, "triangles": int(len(mesh.faces))}
    manifest = {
        "version": 1,
        "convention": {
            "frame": "render-local (rocket-local) metres: +Y up = axial, +X right, +Z depth; origin at bounding-box centre",
            "size": "[x_extent, y_extent(axial), z_extent]",
            "rules": "Authored GLBs are validated by pcw_ui.assets.authored.validate_authored / geometry_check before use; invalid → warning + procedural fallback. Never generated or overwritten by factory/cache.",
        },
        "parts": manifest_parts,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(prog="pcw_ui.assets.author_models", description="Author the showcase GLB models + manifest")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    rep = build(Path(args.out) if args.out else MODELS_DIR)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())