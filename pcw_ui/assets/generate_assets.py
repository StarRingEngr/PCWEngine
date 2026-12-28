"""Regenerate all procedural assets (meshes, textures, HDR sky, manifest).

Usage:
    py -m pcw_ui.assets.generate_assets                 # canonical sizes
    py -m pcw_ui.assets.generate_assets --catalog c.json  # use real part_catalog sizes
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

if __package__ in (None, ""):  # allow `python pcw_ui/assets/generate_assets.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "pcw_ui.assets"

from . import builders, textures as tex
from .factory import ASSET_DIR, CANONICAL, CACHE_DIR, MESH_DIR, TEX_DIR
from .meshkit import Geom, write_glb
from .site import build_hills, build_pad, build_terrain, build_tower


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _write_bytes(path: Path, data: bytes) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"bytes": len(data), "sha256": _sha(data)}


def _write_mesh(name: str, b, mats, folder: Path = MESH_DIR) -> Dict[str, Any]:
    path = folder / f"{name}.glb"
    write_glb(path, b, mats, name=name)
    data = path.read_bytes()
    return {"file": str(path.relative_to(ASSET_DIR)).replace("\\", "/"), "bytes": len(data), "sha256": _sha(data), "triangles": b.triangle_count(), "materials": sorted(b.buckets.keys())}


def generate_textures(force: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    png_jobs = {
        "concrete.png": lambda: tex.png_bytes(tex.concrete_rgb(512)),
        "grass.png": lambda: tex.png_bytes(tex.grass_rgb(512)),
        "hazard.png": lambda: tex.png_bytes(tex.hazard_rgb(256)),
        "smoke_puff.png": lambda: tex.png_bytes(tex.smoke_rgba(128), "RGBA"),
        "glow.png": lambda: tex.png_bytes(tex.glow_rgba(64), "RGBA"),
        "flame.png": lambda: tex.png_bytes(tex.flame_rgba(128, 256), "RGBA"),
        "ring.png": lambda: tex.png_bytes(tex.ring_rgba(256), "RGBA"),
    }
    for name, maker in png_jobs.items():
        path = TEX_DIR / name
        if path.is_file() and not force:
            data = path.read_bytes()
            out[name] = {"file": f"textures/{name}", "bytes": len(data), "sha256": _sha(data)}
        else:
            data = maker()
            info = _write_bytes(path, data)
            info["file"] = f"textures/{name}"
            out[name] = info
    sky = TEX_DIR / "day_sky.hdr"
    if not sky.is_file() or force:
        tex.write_day_sky_hdr(sky, 1024, 512)
    data = sky.read_bytes()
    out["day_sky.hdr"] = {"file": "textures/day_sky.hdr", "bytes": len(data), "sha256": _sha(data)}
    return out


def generate_meshes(force: bool = False, canonical: Optional[Dict[str, Tuple[float, float, float]]] = None, extra: bool = True) -> Dict[str, Any]:
    canonical = canonical or CANONICAL
    out: Dict[str, Any] = {}
    MESH_DIR.mkdir(parents=True, exist_ok=True)
    for kind, (wx, wz, h) in canonical.items():
        b, mats = builders.build_part(kind, wx, wz, h)
        out[kind] = _write_mesh(kind, b, mats)
        out[kind]["size"] = [wx, wz, h]
    if extra:
        # generic fallbacks (canonical 1m cube; runtime regenerates to real sizes)
        for kind, accent in (("generic_tank", "#41D19A"), ("generic_engine", "#FF9A3D"), ("generic_capsule", "#4DA3FF"), ("generic_structure", "#9FB3CC"), ("generic_box", "#7B8BA0")):
            b, mats = builders.build_part(kind, 1.0, 1.0, 1.0, accent)
            out[kind] = _write_mesh(kind, b, mats)
            out[kind]["size"] = [1.0, 1.0, 1.0]
        b, mats = builders.build_adapter_ring(1.0, 1.0, 0.5)
        out["adapter_ring"] = _write_mesh("adapter_ring", b, mats)
        site_jobs = {"launch_pad": build_pad, "launch_tower": build_tower, "terrain": build_terrain, "horizon_hills": build_hills}
        for name, fn in site_jobs.items():
            b, mats = fn()
            out[name] = _write_mesh(name, b, mats)
        for fname, fkind in (("flame_core", "core"), ("flame_outer", "outer")):
            b, mats = builders.build_flame(fkind)
            out[fname] = _write_mesh(fname, b, mats)
    return out


def generate_all(force: bool = False, canonical: Optional[Dict[str, Tuple[float, float, float]]] = None, include_site: bool = True) -> Dict[str, Any]:
    t0 = time.perf_counter()
    tex_info = generate_textures(force=force)
    mesh_info = generate_meshes(force=force, canonical=canonical, extra=include_site)
    manifest = {
        "generator": "pcw_ui.assets.generate_assets",
        "format": 1,
        "canonical": {k: list(v) for k, v in (canonical or CANONICAL).items()},
        "textures": tex_info,
        "meshes": mesh_info,
        "generation_seconds": round(time.perf_counter() - t0, 2),
    }
    path = ASSET_DIR / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _sizes_from_catalog(catalog: Dict[str, Any]) -> Dict[str, Tuple[float, float, float]]:
    canonical = dict(CANONICAL)
    for p in catalog.get("parts", []) if isinstance(catalog, dict) else []:
        pid = str(p.get("id") or "")
        if pid in canonical:
            size = p.get("size") or {}
            try:
                if isinstance(size, dict):
                    wx, wz, h = float(size.get("x", 1.0)), float(size.get("y", 1.0)), float(size.get("z", 1.0))
                else:
                    wx, wz, h = float(size[0]), float(size[1]), float(size[2])
                if wx > 0 and wz > 0 and h > 0:
                    canonical[pid] = (round(wx, 3), round(wz, 3), round(h, 3))
            except Exception:
                pass
    return canonical


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Regenerate PCWEngine procedural assets")
    ap.add_argument("--catalog", default=None, help="part_catalog JSON (query result) to size native meshes")
    ap.add_argument("--force-textures", action="store_true")
    ap.add_argument("--no-site", action="store_true", help="skip site/extra meshes (parts only)")
    args = ap.parse_args(argv)
    canonical = None
    if args.catalog:
        data = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
        canonical = _sizes_from_catalog(data)
    manifest = generate_all(force=args.force_textures, canonical=canonical, include_site=not args.no_site)
    print(json.dumps({
        "ok": True,
        "generation_seconds": manifest["generation_seconds"],
        "canonical": manifest["canonical"],
        "meshes": {k: {"bytes": v["bytes"], "triangles": v.get("triangles")} for k, v in manifest["meshes"].items()},
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())