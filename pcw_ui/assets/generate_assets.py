"""Regenerate procedural assets (textures, versioned mesh cache GLBs, manifest) — v2.

Usage: ``py -m pcw_ui.assets.generate_assets [--force-textures]``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

if __name__ == "__main__":  # allow direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from . import part_geometry as pg
from . import textures as tex
from .factory import ASSET_DIR, CANONICAL, CACHE_DIR, MESH_DIR, TEX_DIR, cache_key


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_bytes(path: Path, data: bytes) -> Dict[str, Any]:
    path.write_bytes(data)
    return {"file": path.name, "bytes": len(data), "sha256": _sha(data)}


def generate_textures(force: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    png_jobs = {
        "concrete.png": lambda: tex.png_bytes(tex.concrete_rgb(512)),
        "grass.png": lambda: tex.png_bytes(tex.grass_rgb(512)),
        "smoke_puff.png": lambda: tex.png_bytes(tex.smoke_rgba(128), "RGBA"),
        "glow.png": lambda: tex.png_bytes(tex.glow_rgba(64), "RGBA"),
    }
    for name, maker in png_jobs.items():
        path = TEX_DIR / name
        if path.is_file() and not force:
            data = path.read_bytes()
        else:
            data = maker()
            path.write_bytes(data)
        out[name] = {"file": f"textures/{name}", "bytes": len(data), "sha256": _sha(data)}
    sky = TEX_DIR / "day_sky.hdr"
    if not sky.is_file() or force:
        tex.write_day_sky_hdr(sky, 1024, 512)
    data = sky.read_bytes()
    out["day_sky.hdr"] = {"file": "textures/day_sky.hdr", "bytes": len(data), "sha256": _sha(data)}
    return out


def purge_stale_cache() -> int:
    """Delete cached GLBs that do not carry the current geometry version tag."""
    removed = 0
    tag = f"__{pg.GEOMETRY_VERSION}__"
    for folder in (CACHE_DIR, MESH_DIR):
        if not folder.is_dir():
            continue
        for p in folder.glob("*.glb"):
            if tag not in p.name and not p.name.startswith("adapter_ring__"):
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
            elif tag not in p.name and p.name.startswith("adapter_ring__"):
                if f"adapter_ring__{pg.GEOMETRY_VERSION}__" not in p.name:
                    try:
                        p.unlink()
                        removed += 1
                    except OSError:
                        pass
    return removed


def generate_meshes(force: bool = False, canonical: Optional[Dict[str, Tuple[float, float, float]]] = None) -> Dict[str, Any]:
    canonical = canonical or CANONICAL
    out: Dict[str, Any] = {}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        import trimesh  # type: ignore
    except Exception:
        return out
    exit_r = {"engine_chem_m2": pg.DEFAULT_EXIT_RADIUS, "engine_chem_m": 0.12}
    for kind, size in canonical.items():
        key = cache_key(kind, size, exit_r.get(kind))
        path = CACHE_DIR / f"{key}.glb"
        if force or not path.is_file():
            prims = pg.part_primitives(kind, size, exit_radius_m=exit_r.get(kind))
            verts, faces = pg.tessellate(prims)
            mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
            mesh.export(str(path))
        data = path.read_bytes()
        out[kind] = {
            "file": f"cache/{path.name}",
            "bytes": len(data),
            "sha256": _sha(data),
            "size": list(size),
            "geometry_version": pg.GEOMETRY_VERSION,
            "cache_key": key,
        }
    return out


def generate_all(force: bool = False, canonical: Optional[Dict[str, Tuple[float, float, float]]] = None) -> Dict[str, Any]:
    t0 = time.perf_counter()
    removed = purge_stale_cache()
    tex_info = generate_textures(force=force)
    mesh_info = generate_meshes(force=force, canonical=canonical)
    manifest = {
        "generator": "pcw_ui.assets.generate_assets",
        "format": 2,
        "geometry_version": pg.GEOMETRY_VERSION,
        "renderer": "part_geometry primitives (Qt Quick 3D built-ins)",
        "canonical": {k: list(v) for k, v in (canonical or CANONICAL).items()},
        "textures": tex_info,
        "meshes": mesh_info,
        "purged_stale_glb": removed,
        "generation_seconds": round(time.perf_counter() - t0, 2),
    }
    path = ASSET_DIR / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Generate PCWEngine UI assets (v2)")
    ap.add_argument("--force-textures", action="store_true")
    args = ap.parse_args(argv)
    manifest = generate_all(force=args.force_textures)
    print(f"assets: geometry {manifest['geometry_version']}, {len(manifest['meshes'])} cached GLBs, {len(manifest['textures'])} textures, purged {manifest['purged_stale_glb']} stale")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())