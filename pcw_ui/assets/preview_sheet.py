"""Part preview contact sheet (v3): neutral-background multi-angle render of every part.

    py -m pcw_ui.assets.preview_sheet --out reports/ui_redesign/v3/model_sheet.png

Every part in the core part catalog is rendered in three deterministic views (3/4 iso, side,
top) with a small pure-Pillow software rasteriser (painter's algorithm + flat directional
shading, 2× supersampling).  Authored showcase parts come from ``assets/models/*.glb``
(validated via :mod:`pcw_ui.assets.authored`); all other parts come from the procedural
geometry in ``part_geometry.py`` (the same single source of truth the renderer uses).  The
sheet is a review artifact — it never touches ``assets/cache``.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..model import visual
from . import authored, part_geometry as pg

BG = (18, 22, 28)
CELL_BG = (26, 31, 39)
GRID = (40, 47, 57)
TEXT = (216, 224, 234)
TEXT_DIM = (132, 146, 164)
ACCENT = (77, 163, 255)
AUTHORED_TAG = (255, 170, 70)


def _hex(c: str) -> Tuple[int, int, int]:
    s = str(c or "#8A97A8").lstrip("#")
    if len(s) != 6:
        return (138, 151, 168)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (138, 151, 168)


def _catalog(repo_root: Path) -> List[Dict[str, Any]]:
    """Part catalog from the core (read-only static query); fallback to factory canonical sizes."""
    try:
        from ..design.craft_client import fetch_catalog, locate_headless

        exe = locate_headless(None, repo_root)
        if exe is not None:
            res = fetch_catalog(exe, cwd=repo_root)
            parts = []
            for p in res.get("parts", []) or []:
                if not isinstance(p, dict) or not p.get("id"):
                    continue
                sz = p.get("size") or {"x": 1.0, "y": 1.0, "z": 1.0}
                parts.append({
                    "id": str(p["id"]),
                    "name": str(p.get("name") or p["id"]),
                    "category": str(p.get("category") or ""),
                    "size": (float(sz.get("x", 1.0)), float(sz.get("y", 1.0)), float(sz.get("z", 1.0))),
                    "exit_r": float(p.get("nozzle_exit_radius_m") or (p.get("engine") or {}).get("nozzle_exit_radius_m") or 0.0),
                })
            if parts:
                return parts
    except Exception:
        pass
    from . import factory

    out = []
    for did, (sx, sy, sz) in factory.CANONICAL.items():
        out.append({"id": did, "name": did, "category": "", "size": (sx, sy, sz), "exit_r": 0.0})
    return out


def _collect_triangles(def_id: str, size_body: Tuple[float, float, float], category: str, exit_r: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray, bool]:
    """Return (vertices Nx3, faces Mx3, face_colors Mx3 uint8, is_authored) in render-local axes."""
    sx, sy, sz = size_body
    ext = (sx, sz, sy)  # render-local: X width, Y axial height (body z), Z depth (body y)
    role = visual.role_of(def_id, category) if hasattr(visual, "role_of") else None
    if role is None:
        try:
            from ..model.package import derive_role

            role = derive_role(def_id, category)
        except Exception:
            role = ""
    ap = authored.resolve(def_id, ext) if role != "engine" else None
    if ap is not None:
        import trimesh  # type: ignore

        mesh = trimesh.load(str(ap), force="scene")
        if isinstance(mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate([g for g in mesh.geometry.values()])
        verts = np.asarray(mesh.vertices, dtype=float)
        faces = np.asarray(mesh.faces, dtype=int)
        try:
            cols = np.asarray(mesh.visual.face_colors, dtype=np.uint8)[:, :3]
        except Exception:
            cols = np.tile(np.array(_hex(visual.role_color(role)), dtype=np.uint8), (len(faces), 1))
        if len(cols) != len(faces):
            cols = np.tile(np.array(_hex(visual.role_color(role)), dtype=np.uint8), (len(faces), 1))
        return verts, faces, cols, True
    key = visual.asset_key_for(def_id, role, category, renderable=True) or def_id
    accent = visual.role_color(role)
    try:
        prims = pg.part_primitives(key, ext, role=role, accent=accent, exit_radius_m=(exit_r if role == "engine" and exit_r > 0 else None))
    except Exception:
        prims = pg.part_primitives(key, ext, role=role, accent=accent)
    all_v: List[np.ndarray] = []
    all_f: List[np.ndarray] = []
    all_c: List[np.ndarray] = []
    off = 0
    for p in prims:
        try:
            v, f = pg.tessellate([p])
        except Exception:
            continue
        v = np.asarray(v, dtype=float)
        f = np.asarray(f, dtype=int)
        if v.size == 0 or f.size == 0:
            continue
        all_v.append(v)
        all_f.append(f + off)
        off += v.shape[0]
        all_c.append(np.tile(np.array(_hex(p.get("c", accent)), dtype=np.uint8), (f.shape[0], 1)))
    if not all_v:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=int), np.zeros((0, 3), dtype=np.uint8), False
    return np.vstack(all_v), np.vstack(all_f), np.vstack(all_c), False


def _rot(yaw_deg: float, pitch_deg: float) -> np.ndarray:
    y = math.radians(yaw_deg)
    p = math.radians(pitch_deg)
    ry = np.array([[math.cos(y), 0.0, math.sin(y)], [0.0, 1.0, 0.0], [-math.sin(y), 0.0, math.cos(y)]])
    rx = np.array([[1.0, 0.0, 0.0], [0.0, math.cos(p), -math.sin(p)], [0.0, math.sin(p), math.cos(p)]])
    return rx @ ry


def _render_view(verts: np.ndarray, faces: np.ndarray, colors: np.ndarray, yaw: float, pitch: float, w: int, h: int, ss: int = 2) -> Any:
    from PIL import Image, ImageDraw

    W, H = w * ss, h * ss
    img = Image.new("RGB", (W, H), CELL_BG)
    dr = ImageDraw.Draw(img)
    if len(verts) == 0 or len(faces) == 0:
        return img.resize((w, h), Image.Resampling.LANCZOS)
    R = _rot(yaw, pitch)
    pv = verts @ R.T  # camera space: x right, y up, z toward viewer
    # fit bounds
    minx, maxx = float(pv[:, 0].min()), float(pv[:, 0].max())
    miny, maxy = float(pv[:, 1].min()), float(pv[:, 1].max())
    span = max(maxx - minx, maxy - miny, 1e-3)
    scale = min(W, H) * 0.80 / span
    cx = (minx + maxx) * 0.5
    cy = (miny + maxy) * 0.5

    def to_px(p: np.ndarray) -> Tuple[float, float]:
        return ((p[0] - cx) * scale + W * 0.5, -(p[1] - cy) * scale + H * 0.5)

    tris = pv[faces]  # M×3×3
    depth = tris[:, :, 2].mean(axis=1)
    order = np.argsort(depth)
    # flat shading: face normal in world space vs fixed light
    light = np.array([0.45, 0.80, 0.55])
    light = light / np.linalg.norm(light)
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = n / np.maximum(ln, 1e-9)
    lam = np.abs(n @ light)
    shade = 0.32 + 0.68 * lam
    for idx in order:
        c = colors[idx].astype(float) * shade[idx]
        col = (int(min(255, c[0])), int(min(255, c[1])), int(min(255, c[2])))
        t = tris[idx]
        pts = [to_px(t[0]), to_px(t[1]), to_px(t[2])]
        dr.polygon(pts, fill=col)
    return img.resize((w, h), Image.Resampling.LANCZOS)


def build_sheet(out: Path, *, only: Optional[Sequence[str]] = None, cols: int = 5, cell: Tuple[int, int] = (330, 132)) -> Dict[str, Any]:
    from PIL import Image, ImageDraw, ImageFont

    root = Path(__file__).resolve().parents[2]
    parts = _catalog(root)
    if only:
        want = {s.strip() for s in only if s.strip()}
        parts = [p for p in parts if p["id"] in want]
    views = [("3/4", 38.0, 18.0), ("侧视", 90.0, 0.0), ("顶视", 0.0, 78.0)]
    vw = cell[0] // 3
    rows = max(1, (len(parts) + cols - 1) // cols)
    title_h = 54
    foot_h = 26
    pad = 14
    card_h = cell[1] + 34
    W = pad + cols * (cell[0] + pad)
    H = title_h + rows * (card_h + pad) + foot_h
    img = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(img)

    _FONT_CACHE: Dict[int, Any] = {}

    def font(size: int) -> Any:
        if size in _FONT_CACHE:
            return _FONT_CACHE[size]
        f = None
        for cand in (
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            try:
                if Path(cand).is_file():
                    f = ImageFont.truetype(cand, size)
                    break
            except Exception:
                continue
        if f is None:
            try:
                f = ImageFont.load_default(size=size)
            except Exception:
                f = ImageFont.load_default()
        _FONT_CACHE[size] = f
        return f

    f_title = font(20)
    f_name = font(13)
    f_small = font(10)
    dr.rectangle([0, 0, W, 4], fill=ACCENT)
    dr.text((pad, 14), "PCWEngine v3 · 零件预览图册 (Model Preview Sheet)", fill=TEXT, font=f_title)
    n_auth = 0
    meta_items: List[Dict[str, Any]] = []
    for i, p in enumerate(parts):
        r, c = divmod(i, cols)
        x0 = pad + c * (cell[0] + pad)
        y0 = title_h + r * (card_h + pad)
        verts, faces, cols_, is_auth = _collect_triangles(p["id"], p["size"], p["category"], p["exit_r"])
        n_auth += 1 if is_auth else 0
        dr.rectangle([x0, y0, x0 + cell[0], y0 + card_h], fill=CELL_BG, outline=GRID)
        dr.rectangle([x0, y0, x0 + 3, y0 + card_h], fill=AUTHORED_TAG if is_auth else ACCENT)
        dr.text((x0 + 10, y0 + 4), p["name"][:34], fill=TEXT, font=f_name)
        tag = "authored GLB" if is_auth else "procedural"
        dr.text((x0 + cell[0] - 78, y0 + 5), tag, fill=AUTHORED_TAG if is_auth else TEXT_DIM, font=f_small)
        for vi, (vn, yaw, pitch) in enumerate(views):
            im = _render_view(verts, faces, cols_, yaw, pitch, vw, cell[1])
            img.paste(im, (x0 + vi * vw, y0 + 22))
            dr.rectangle([x0 + vi * vw, y0 + 22, x0 + (vi + 1) * vw - 1, y0 + 22 + cell[1] - 1], outline=GRID)
            dr.text((x0 + vi * vw + 5, y0 + 24), vn, fill=TEXT_DIM, font=f_small)
        dr.text((x0 + 8, y0 + cell[1] + 24), f"{p['id']} · {p['size'][0]:.1f}×{p['size'][2]:.1f}×{p['size'][1]:.1f} m · {len(faces)} tri", fill=TEXT_DIM, font=f_small)
        meta_items.append({"id": p["id"], "authored": is_auth, "triangles": int(len(faces)), "size": list(p["size"])})
    dr.rectangle([0, H - foot_h, W, H], fill=(14, 17, 22))
    dr.text((pad, H - foot_h + 6), f"parts={len(parts)} · authored={n_auth} · procedural={len(parts) - n_auth} · neutral background · flat directional shading · files: pcw_ui/assets/models/manifest.json", fill=TEXT_DIM, font=f_small)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {"out": str(out), "size": [W, H], "parts": len(parts), "authored": n_auth, "items": meta_items, "warnings": list(authored.warnings)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="pcw_ui.assets.preview_sheet", description="Render the v3 part preview contact sheet")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "reports" / "ui_redesign" / "v3" / "model_sheet.png"))
    ap.add_argument("--only", default="")
    ap.add_argument("--cols", type=int, default=5)
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    rep = build_sheet(Path(args.out), only=[s for s in args.only.split(",")] if args.only else None, cols=int(args.cols))
    if args.json:
        Path(args.json).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out": rep["out"], "size": rep["size"], "parts": rep["parts"], "authored": rep["authored"], "warnings": rep["warnings"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())