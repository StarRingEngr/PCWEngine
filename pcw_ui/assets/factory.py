"""PCWEngine procedural asset factory: generated meshes / textures and their manifest."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

ASSET_DIR = Path(__file__).resolve().parent
MESH_DIR = ASSET_DIR / "meshes"
CACHE_DIR = ASSET_DIR / "cache"
TEX_DIR = ASSET_DIR / "textures"

# Canonical (wx, wz, h) sizes used for the committed meshes.  At runtime the real manifest
# size is compared against these; a mismatching size is generated on demand into cache/.
CANONICAL: Dict[str, Tuple[float, float, float]] = {
    "capsule_mk2": (2.0, 2.0, 2.9),
    "fuel_tank_medium": (2.0, 2.0, 3.4),
    "engine_chem_m2": (1.8, 1.8, 3.4),
    "parachute_canister": (0.7, 0.7, 0.36),
    "capsule_mk1": (2.5, 2.5, 3.0),
    "fuel_tank_small": (1.2, 1.2, 1.6),
    "engine_chem_m": (1.0, 1.0, 1.4),
}

SITE_ASSETS = ("launch_pad", "launch_tower", "terrain", "horizon_hills", "flame_core", "flame_outer")


def file_url(path: Path) -> str:
    return Path(path).resolve().as_uri()


def _close(a: float, b: float, tol: float = 0.031) -> bool:
    return abs(float(a) - float(b)) <= tol


def canonical_mesh_path(kind: str, wx: float, wz: float, h: float) -> Optional[Path]:
    canon = CANONICAL.get(kind)
    if canon is None:
        return None
    if _close(canon[0], wx) and _close(canon[1], wz) and _close(canon[2], h):
        p = MESH_DIR / f"{kind}.glb"
        if p.is_file():
            return p
    return None


def _safe_key(text: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in "_-.") else "_" for ch in text)


def part_asset_path(kind: str, wx: float, wz: float, h: float, accent: str = "#7B8BA0") -> Optional[Path]:
    """Return a GLB path matching the requested bounding box, generating it if needed."""
    if not kind:
        return None
    p = canonical_mesh_path(kind, wx, wz, h)
    if p is not None:
        return p
    key = _safe_key(f"{kind}__{wx:.2f}x{wz:.2f}x{h:.2f}" + (f"__{accent.lstrip('#')}" if kind.startswith("generic_") else ""))
    for folder in (CACHE_DIR, MESH_DIR):
        cand = folder / f"{key}.glb"
        if cand.is_file():
            return cand
    # generate on demand
    from . import builders
    from .meshkit import write_glb

    b, mats = builders.build_part(kind, wx, wz, h, accent)
    for folder in (CACHE_DIR, Path(tempfile.gettempdir()) / "pcw_ui_mesh_cache"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = write_glb(folder / f"{key}.glb", b, mats, name=key)
            if folder == CACHE_DIR or True:
                return out
        except OSError:
            continue
    # last resort: canonical asset (slightly wrong size but never blank)
    canon = MESH_DIR / f"{kind}.glb"
    if kind.startswith("generic_"):
        canon = MESH_DIR / "generic_box.glb"
    return canon if canon.is_file() else None


def adapter_asset_path(wx: float, wz: float, h: float) -> Optional[Path]:
    return part_asset_path("adapter_ring", wx, wz, h)


def site_asset_path(name: str) -> Path:
    return MESH_DIR / f"{name}.glb"


def texture_path(name: str) -> Path:
    return TEX_DIR / name


def assets_ready() -> bool:
    if not (TEX_DIR / "day_sky.hdr").is_file():
        return False
    for n in SITE_ASSETS:
        if not site_asset_path(n).is_file():
            return False
    for kind in CANONICAL:
        if not (MESH_DIR / f"{kind}.glb").is_file():
            return False
    return True


def ensure_assets() -> Dict[str, Any]:
    """Generate missing assets (first run / fresh checkout).  Returns the manifest."""
    if assets_ready():
        manifest_path = ASSET_DIR / "manifest.json"
        if manifest_path.is_file():
            try:
                return json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                pass
    from .generate_assets import generate_all

    return generate_all(force=False)