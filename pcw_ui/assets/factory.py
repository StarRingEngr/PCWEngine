"""PCWEngine procedural asset factory (v2): versioned mesh cache + textures.

Runtime rendering no longer loads GLB files (the Qt Quick 3D runtime only reads its built-in
primitives for us), but versioned GLB snapshots are still produced from the *same*
interface-first primitive specs (``part_geometry.py``) for external tooling and for
geometry review.  Cache keys embed :data:`part_geometry.GEOMETRY_VERSION` plus the exact
manifest bounding size, so a geometry revision or a changed manifest sizing automatically
invalidates stale cached meshes.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import part_geometry as pg

ASSET_DIR = Path(__file__).resolve().parent
MESH_DIR = ASSET_DIR / "meshes"
CACHE_DIR = ASSET_DIR / "cache"
TEX_DIR = ASSET_DIR / "textures"

# Canonical manifest sizes (sx, sy, size_z) for the default fixture set.
CANONICAL: Dict[str, Tuple[float, float, float]] = {
    "capsule_mk2": (2.0, 2.0, 2.9),
    "fuel_tank_medium": (2.0, 2.0, 3.5),
    "engine_chem_m2": (1.8, 1.8, 2.9),
    "parachute_canister": (0.7, 0.7, 0.35),
    "capsule_mk1": (1.2, 1.2, 1.9),
    "fuel_tank_small": (1.2, 1.2, 1.6),
    "engine_chem_m": (1.0, 1.0, 1.4),
}
SITE_ASSETS: Tuple[str, ...] = ()
REQUIRED_TEXTURES = ("day_sky.hdr", "grass.png", "concrete.png", "glow.png", "smoke_puff.png")


def file_url(path: Path) -> str:
    return Path(path).resolve().as_uri()


def cache_key(kind: str, size: Tuple[float, float, float], exit_radius_m: Optional[float] = None, role: str = "") -> str:
    sx, sy, sz = (float(size[0]), float(size[1]), float(size[2]))
    key = f"{kind}__{pg.GEOMETRY_VERSION}__{sx:.3f}x{sy:.3f}x{sz:.3f}"
    if kind.startswith("engine") and exit_radius_m:
        key += f"__re{float(exit_radius_m):.3f}"
    if kind.startswith("generic") and role:
        key += f"__{role}"
    return "".join(ch if (ch.isalnum() or ch in "_-.") else "_" for ch in key)


def part_asset_path(kind: str, size: Tuple[float, float, float], exit_radius_m: Optional[float] = None, role: str = "", accent: str = "#8A97A8") -> Optional[Path]:
    """GLB for the part: authored model when declared & valid, else the versioned procedural cache.

    Authored models live in ``assets/models`` with a manifest and are validated on every
    resolve (bbox / origin / axial planes / nozzle exit radius); an invalid authored model is
    warned about once and the call falls back to the procedural geometry.  ``assets/cache`` is
    derived and always regenerated from ``part_geometry`` when the geometry version or size
    changes — never edit cache GLBs by hand.
    """
    if not kind:
        return None
    try:
        from . import authored  # local import: optional trimesh dependency

        ap = authored.resolve(kind, size)
        if ap is not None:
            return ap
    except Exception:
        pass
    key = cache_key(kind, size, exit_radius_m, role)
    for folder in (CACHE_DIR, Path(tempfile.gettempdir()) / "pcw_ui_mesh_cache"):
        cand = folder / f"{key}.glb"
        if cand.is_file():
            return cand
    prims = pg.part_primitives(kind, size, role=role, accent=accent, exit_radius_m=exit_radius_m)
    verts, faces = pg.tessellate(prims)
    try:
        import trimesh  # type: ignore

        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        for folder in (CACHE_DIR, Path(tempfile.gettempdir()) / "pcw_ui_mesh_cache"):
            try:
                folder.mkdir(parents=True, exist_ok=True)
                out = folder / f"{key}.glb"
                mesh.export(str(out))
                return out
            except OSError:
                continue
    except Exception:
        pass
    return None


def adapter_asset_path(width: float, depth: float, height: float) -> Optional[Path]:
    """Decorative filler mesh for legacy documents whose stacked parts leave a visible gap.

    v2 native craft interfaces are exact (zero gap), so this path is only reachable for
    legacy/imported documents; ``width/depth/height`` are the ring's outer extents in metres.
    """
    return part_asset_path("adapter_ring", (width, depth, height), role="structure")


def site_asset_path(name: str) -> Path:
    return MESH_DIR / f"{name}.glb"


def texture_path(name: str) -> Path:
    return TEX_DIR / name


def assets_ready() -> bool:
    return all((TEX_DIR / n).is_file() for n in REQUIRED_TEXTURES)


def ensure_assets() -> Dict[str, Any]:
    """Make sure procedural textures exist; returns the manifest dict."""
    manifest_path = ASSET_DIR / "manifest.json"
    if not assets_ready():
        from .generate_assets import generate_all

        return generate_all(force=False)
    if manifest_path.is_file():
        try:
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            if int(m.get("geometry_version", 0)) == 2 or str(m.get("geometry_version")) == pg.GEOMETRY_VERSION:
                return m
        except Exception:
            pass
    from .generate_assets import generate_all

    return generate_all(force=False)