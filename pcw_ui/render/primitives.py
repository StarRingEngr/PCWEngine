"""Parametric presentation shapes for the Qt Quick 3D view (pure Python, no Qt).

The runtime Qt Quick 3D view composes Qt's built-in primitives (#Cube / #Cylinder /
#Cone / #Sphere / #Rectangle) into a compact "shape list" payload.  Part shapes are
**derived from the same interface-first primitive list** that ``assets/part_geometry.py``
validates (single source of truth for what the user sees and what geometry_check tests).

Every shape is a plain dict with short keys to keep the JSON payload small:

``k``  primitive kind: ``box`` | ``cyl`` | ``cone`` | ``sphere`` | ``rect``
``p``  position inside the parent node (rocket-local / render metres)
``r``  euler rotation (degrees, XYZ)
``s``  full extents in metres (built-in primitives are 100 units → QML scales by s/100)
``c``  base colour (``#RRGGBB``)
``m``  metalness 0..1, ``ro`` roughness 0..1, ``e`` emissive strength
``a``  opacity 0..1 (default 1), ``u`` 1 = unlit volumetric glow, ``nc`` 1 = double sided,
``ns`` 1 = no shadow, ``sm`` 1 = smoke (opacity scaled by ground-smoke intensity)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..assets import part_geometry as pg
from ..model import visual
from .scene import SceneDescription, ScenePart


def _shape(
    k: str,
    p: Sequence[float],
    s: Sequence[float],
    c: str,
    *,
    r: Sequence[float] = (0.0, 0.0, 0.0),
    m: float = 0.2,
    ro: float = 0.45,
    e: float = 0.0,
    a: float = 1.0,
    u: int = 0,
    nc: int = 0,
    ns: int = 0,
    sm: int = 0,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "k": k,
        "p": [round(float(v), 4) for v in p],
        "r": [round(float(v), 2) for v in r],
        "s": [round(float(v), 4) for v in s],
        "c": c,
        "m": round(float(m), 3),
        "ro": round(float(ro), 3),
        "e": round(float(e), 3),
    }
    if a < 0.999:
        out["a"] = round(max(0.0, min(1.0, float(a))), 3)
    if u:
        out["u"] = 1
    if nc:
        out["nc"] = 1
    if ns:
        out["ns"] = 1
    if sm:
        out["sm"] = 1
    return out


# ---------------------------------------------------------------------- body → rocket-local shapes
def body_prims_to_shapes(prims: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert body-frame lathe/box primitives (Z down) into rocket-local Y-up shapes.

    Rocket-local frame: +Y rocket up (= body -Z), +X = body +X, +Z = body +Y.
    """
    out: List[Dict[str, Any]] = []
    for p in prims:
        k = p["k"]
        if k in ("cyl", "cone"):
            z0, z1 = float(p["z0"]), float(p["z1"])
            h = max(1e-4, z1 - z0)
            yc = -(z0 + z1) * 0.5
            px, pz = float(p.get("x", 0.0)), float(p.get("y", 0.0))
            rt, rb = float(p["r_top"]), float(p["r_bot"])
            mat = dict(m=p.get("m", 0.2), ro=p.get("ro", 0.45), e=p.get("e", 0.0))
            if abs(rt - rb) < 1e-9:
                out.append(_shape("cyl", (px, yc, pz), (2.0 * rt, h, 2.0 * rb), p["c"], **mat))
            elif rt <= 1e-9:
                # apex at the top, base at the bottom → Qt #Cone default orientation
                out.append(_shape("cone", (px, yc, pz), (2.0 * rb, h, 2.0 * rb), p["c"], **mat))
            elif rb <= 1e-9:
                # apex at the bottom → flip the default cone
                out.append(_shape("cone", (px, yc, pz), (2.0 * rt, h, 2.0 * rt), p["c"], r=(180.0, 0.0, 0.0), **mat))
            else:
                # truncated cone: approximate with two stacked rings (not used by the v2 builders)
                rm1 = rt + (rb - rt) * 0.25
                rm2 = rt + (rb - rt) * 0.75
                out.append(_shape("cyl", (px, -(z0 + h * 0.25), pz), (2.0 * rm1, h * 0.5, 2.0 * rm1), p["c"], **mat))
                out.append(_shape("cyl", (px, -(z0 + h * 0.75), pz), (2.0 * rm2, h * 0.5, 2.0 * rm2), p["c"], **mat))
        elif k == "box":
            out.append(
                _shape(
                    "box",
                    (p["x"], -p["z"], p["y"]),
                    (p["sx"], p["sz"], p["sy"]),
                    p["c"],
                    m=p.get("m", 0.4),
                    ro=p.get("ro", 0.45),
                    e=p.get("e", 0.0),
                )
            )
        elif k == "sphere":
            out.append(
                _shape(
                    "sphere",
                    (p["x"], -p["z"], p["y"]),
                    (p["sx"], p["sz"], p["sy"]),
                    p["c"],
                    m=p.get("m", 0.2),
                    ro=p.get("ro", 0.4),
                    e=p.get("e", 0.0),
                )
            )
    return out


# ---------------------------------------------------------------------- rocket parts
def _hex_to_rgb(c: str) -> Tuple[float, float, float]:
    s = str(c).lstrip("#")
    if len(s) != 6:
        return (0.6, 0.65, 0.7)
    try:
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    except ValueError:
        return (0.6, 0.65, 0.7)


def _rgb_to_hex(rgb: Tuple[float, float, float]) -> str:
    r = max(0, min(255, int(round(rgb[0] * 255.0))))
    g = max(0, min(255, int(round(rgb[1] * 255.0))))
    b = max(0, min(255, int(round(rgb[2] * 255.0))))
    return f"#{r:02X}{g:02X}{b:02X}"


def _highlight(c: str, strength: float = 0.45) -> str:
    """Material-level selection emphasis (no extra shell mesh → no coplanar flicker).

    Mixes the part colour toward the PCW accent (``#4DA3FF``) and lifts it slightly, so a
    selected part glows *through its own material* instead of a translucency overlay.
    """
    r, g, b = _hex_to_rgb(c)
    ar, ag, ab = _hex_to_rgb("#4DA3FF")
    r = r + (ar - r) * strength + 0.10 * strength
    g = g + (ag - g) * strength + 0.10 * strength
    b = b + (ab - b) * strength + 0.10 * strength
    return _rgb_to_hex((min(1.0, r), min(1.0, g), min(1.0, b)))


def _apply_emphasis(shapes: List[Dict[str, Any]], strength: float, emissive: float = 0.28) -> List[Dict[str, Any]]:
    for s in shapes:
        # remember the original material colour so the A/B layer switch can show the
        # emphasis layer being disabled without rebuilding the scene
        if "c0" not in s:
            s["c0"] = s.get("c", "#FFFFFF")
        s["c"] = _highlight(str(s.get("c", "#FFFFFF")), strength)
        s["e"] = round(min(2.0, float(s.get("e", 0.0)) + emissive), 3)
        # transparent parts (plume, canopy) keep their own look
    return shapes


def part_shapes(
    part: ScenePart,
    exit_radius_m: Optional[float] = None,
    *,
    highlighted: bool = False,
    layer: str = "all",
) -> List[Dict[str, Any]]:
    """Interface-first presentation primitives of a renderable part (local to part centre).

    ``layer`` selects part of an engine: ``"all"`` (rest pose, whole engine), ``"fixed"``
    (everything fixed to the craft: thrust plate / frame / powerhead / pump / skirt) or
    ``"gimbal"`` (the swivelling group in **pivot-local** coordinates: gimbal joint, chamber,
    shortened bell ending at the exit plane).
    """
    sx = max(0.05, float(part.size[0]))
    h = max(0.05, float(part.size[1]))  # local Y = axial length = manifest size.z
    sz = max(0.05, float(part.size[2]))
    body_size = (sx, sz, h)
    accent = part.color or visual.role_color(part.role)
    def_id = part.def_id or ""
    if layer in ("fixed", "gimbal") and def_id.startswith("engine"):
        er = pg.DEFAULT_EXIT_RADIUS if exit_radius_m is None or exit_radius_m <= 0 else float(exit_radius_m)
        prims = pg.engine_fixed_prims(body_size, er) if layer == "fixed" else pg.engine_gimbal_prims(body_size, er)
    else:
        prims = pg.part_primitives(def_id, body_size, role=part.role, accent=accent, exit_radius_m=exit_radius_m)
    shapes = body_prims_to_shapes(prims)
    if highlighted:
        strength = 0.62 if layer == "gimbal" else 0.42
        shapes = _apply_emphasis(shapes, strength, 0.30 if layer != "gimbal" else 0.42)
    return shapes


def adapter_shapes(adapter: ScenePart) -> List[Dict[str, Any]]:
    w = adapter.size[0]
    h = max(0.06, adapter.size[1])
    # single body + one proud accent collar (5% larger radius, never coplanar with the body)
    return [
        _shape("cyl", (0, 0, 0), (w, h, w), pg.C_STEEL_DARK, m=0.45, ro=0.45, ns=1),
        _shape("cyl", (0, 0, 0), (w * 1.05, h * 0.34, w * 1.05), "#4DA3FF", m=0.3, ro=0.35, e=0.35, ns=1),
    ]


# ---------------------------------------------------------------------- flight visuals
def plume_shapes(pv: Dict[str, Any], exit_y: float = 0.0, step: int = 6) -> List[Dict[str, Any]]:
    """Layered volumetric plume from a PlumeVisual dict (rocket-local, pointing -Y).

    ``exit_y`` is the nozzle exit plane in rocket-local metres (negative = below COM).
    Layers: outer translucent halo → mid body (deformed by radius profile) → bright core
    → discrete shock diamonds.  All shapes are unlit emissive volumes.
    """
    if not pv or not pv.get("visible", False):
        return []
    length = max(0.05, float(pv.get("length", 0.0)))
    r_e = max(0.02, float(pv.get("exitRadius", 0.17)))
    opacity = max(0.0, min(1.0, float(pv.get("opacity", 0.5))))
    bright = max(0.0, min(1.2, float(pv.get("coreBrightness", 0.8))))
    outer = str(pv.get("outerColor", "#FF8A3C"))
    mid = str(pv.get("midColor", "#FFC46B"))
    core = str(pv.get("coreColor", "#FFF7E6"))
    profile = pv.get("profile") or []
    if not profile:
        profile = [{"s": i / step, "r": r_e} for i in range(step + 1)]
    out: List[Dict[str, Any]] = []

    def radius_at_s(s: float) -> float:
        # linear interpolation over the sampled profile
        s = max(0.0, min(1.0, s))
        n = len(profile) - 1
        idx = min(n - 1, max(0, int(s * n)))
        f = s * n - idx
        r0 = float(profile[idx]["r"])
        r1 = float(profile[idx + 1]["r"])
        return r0 + (r1 - r0) * f

    # soft glow right below the exit plane (top stays below exit_y so it never bleeds up into
    # the nozzle interior) so the plume visibly attaches to the nozzle
    out.append(
        _shape(
            "sphere",
            (0.0, exit_y - r_e * 0.95, 0.0),
            (2.0 * r_e * 1.85, r_e * 1.6, 2.0 * r_e * 1.85),
            mid,
            m=0.0,
            ro=1.0,
            e=1.4,
            a=min(0.9, 0.62 * opacity * (0.55 + 0.45 * bright)),
            u=1,
            nc=1,
            ns=1,
        )
    )
    # outer translucent veil: one tapered volume from the exit plane to the plume tip so the
    # plume reads as a continuous body instead of stacked blobs
    rmax = max(radius_at_s(i / 16.0) for i in range(17))
    veil_r = max(r_e * 1.25, rmax * 1.55)
    veil_len = max(0.1, length * 0.96)
    out.append(
        _shape(
            "cone",
            (0.0, exit_y - veil_len * 0.5, 0.0),
            (2.0 * veil_r, veil_len, 2.0 * veil_r),
            outer,
            m=0.0,
            ro=1.0,
            e=1.15,
            a=min(0.7, 0.34 * opacity * (0.55 + 0.45 * bright)),
            u=1,
            nc=1,
            ns=1,
        )
    )
    seg_step = 8
    seg_len = length / seg_step
    for layer, (rscale, alpha_k, color, bias) in enumerate(
        (
            (1.14, 0.46, mid, 0.50),     # warm flame body
            (0.50, 0.92, core, 1.00),    # white-hot core
        )
    ):
        for i in range(seg_step):
            s = (i + 0.5) / seg_step
            # fade the tail of the flame body a little
            tail_fade = 1.0 - 0.55 * max(0.0, (s - 0.60) / 0.40)
            r = radius_at_s(s) * rscale * (0.74 + 0.26 * bright if layer == 1 else 1.0)
            if r <= 0.005:
                continue
            y = exit_y - s * length
            a = opacity * alpha_k * tail_fade * (0.62 + 0.38 * bright if layer == 1 else 1.0)
            if a <= 0.015:
                continue
            out.append(
                _shape(
                    "sphere",
                    (0.0, y, 0.0),
                    (2.0 * r, seg_len * 2.35 + 0.45 * r, 2.0 * r),
                    color,
                    m=0.0,
                    ro=1.0,
                    e=1.0 + bias,
                    a=min(0.95, a),
                    u=1,
                    nc=1,
                    ns=1,
                )
            )
    # discrete Mach diamonds along the core
    for d in pv.get("diamonds", []) or []:
        x = float(d.get("x", 0.0))
        r = max(0.01, float(d.get("r", r_e * 0.5)))
        inten = max(0.0, min(1.0, float(d.get("intensity", 0.0))))
        ln = max(0.05, float(d.get("length", r_e)))
        if inten <= 0.02 or x > length:
            continue
        out.append(
            _shape(
                "sphere",
                (0.0, exit_y - x, 0.0),
                (2.0 * r * 0.72, ln, 2.0 * r * 0.72),
                core,
                m=0.0,
                ro=1.0,
                e=2.2,
                a=min(0.95, 0.35 + 0.65 * inten),
                u=1,
                nc=1,
                ns=1,
            )
        )
    return out


def canopy_shapes(center: Tuple[float, float, float], deploy: float, scale: float = 1.0, color: str = "#F2C45E", accent: str = "#FF9A3D") -> List[Dict[str, Any]]:
    """Parachute canopy (thin dome shell + suspension lines) in rocket-local coordinates.

    ``center`` is the canopy apex anchor; ``deploy`` 0..1 inflates radius and flattens
    the canopy progressively during the 1–1.5 s opening.
    """
    d = max(0.02, min(1.0, float(deploy)))
    R = 3.0 * scale * (0.22 + 0.78 * d)
    h = 1.35 * scale * (0.18 + 0.82 * d)
    cx, cy, cz = center
    out: List[Dict[str, Any]] = []
    # dome: flattened ellipse shell (double-sided, no shadow casting)
    out.append(_shape("sphere", (cx, cy - h * 0.30, cz), (2.0 * R, 2.0 * h, 2.0 * R), color, m=0.0, ro=0.85, a=0.95, nc=1, ns=1))
    # accent gores: 4 narrow bands around the crown for a readable own-style canopy
    for i in range(4):
        a = math.radians(45.0 + 90.0 * i)
        out.append(
            _shape(
                "sphere",
                (cx + math.cos(a) * R * 0.60, cy - h * 0.32, cz + math.sin(a) * R * 0.60),
                (R * 0.34, 2.0 * h * 0.86, R * 0.34),
                accent,
                m=0.0,
                ro=0.9,
                a=0.85,
                nc=1,
                ns=1,
            )
        )
    # suspension lines from rim down to a riser point below the canopy
    n_lines = 8
    rim_y = cy - h * 0.55
    riser_y = cy - max(1.6, 2.4 * scale)
    for i in range(n_lines):
        a = 2.0 * math.pi * i / n_lines
        px = cx + math.cos(a) * R * 0.92
        pz = cz + math.sin(a) * R * 0.92
        dy = rim_y - riser_y
        length = math.hypot(dy, R * 0.92)
        tilt = math.degrees(math.atan2(R * 0.92, dy))
        out.append(
            _shape(
                "cyl",
                (px * 0.5, (rim_y + riser_y) * 0.5, pz * 0.5),
                (0.035, length, 0.035),
                "#D8DEE6",
                r=(math.sin(a) * tilt, 0.0, -math.cos(a) * tilt),
                m=0.1,
                ro=0.6,
                a=0.85,
                nc=1,
                ns=1,
            )
        )
    return out


# ---------------------------------------------------------------------- launch site (flight mode)
def _hill(angle_deg: float, dist: float, width: float, height: float, depth: float, color: str) -> Dict[str, Any]:
    a = math.radians(angle_deg)
    return _shape(
        "sphere",
        (math.cos(a) * dist, -height * 0.18, math.sin(a) * dist),
        (width, height, depth),
        color,
        r=(0, -math.degrees(a) + 90.0, 0),
        m=0.0,
        ro=1.0,
    )


def _pad_shapes(clean: bool = True) -> List[Dict[str, Any]]:
    """Clean concrete pad + steel deck + low supports (no lattice tower, no hazard paint)."""
    pad: List[Dict[str, Any]] = [
        # concrete hardstand slab
        _shape("cyl", (0, -0.70, 0), (15.4, 1.20, 15.4), "#C9CDD0", m=0.02, ro=0.88),
        # steel launch deck ring
        _shape("cyl", (0, -0.06, 0), (12.6, 0.12, 12.6), "#8D99A8", m=0.55, ro=0.42),
        _shape("cyl", (0, 0.012, 0), (10.6, 0.03, 10.6), "#A7B2BF", m=0.45, ro=0.5),
        # flame opening
        _shape("cyl", (0, 0.03, 0), (4.6, 0.05, 4.6), "#141A21", m=0.3, ro=0.6),
        # mount ring with brand accent
        _shape("cyl", (0, 0.055, 0), (3.6, 0.05, 3.6), "#4DA3FF", m=0.25, ro=0.35, e=0.45),
        _shape("cyl", (0, 0.075, 0), (2.9, 0.05, 2.9), "#2A3543", m=0.6, ro=0.4),
    ]
    # four simple low hold-down posts (clean standard geometry)
    for i in range(4):
        a = math.radians(45.0 + 90.0 * i)
        px, pz = math.cos(a) * 2.25, math.sin(a) * 2.25
        pad.append(_shape("cyl", (px, 0.42, pz), (0.26, 0.84, 0.26), "#56616F", m=0.6, ro=0.4))
        pad.append(_shape("box", (px * 0.90, 0.86, pz * 0.90), (0.44, 0.16, 0.30), "#93A0B0", r=(0, -math.degrees(a), 0), m=0.55, ro=0.38))
    if not clean:
        for i in range(4):
            a = math.radians(45.0 + 90.0 * i)
            px, pz = math.cos(a) * 6.2, math.sin(a) * 6.2
            pad.append(_shape("cyl", (px, 0.28, pz), (0.22, 0.56, 0.22), "#93A0B0", m=0.5, ro=0.42))
    return pad


def site_shapes(ground_y: float, pad_top_y: float) -> Dict[str, List[Dict[str, Any]]]:
    """Static launch-site pieces; each list is local to its own anchor node in Scene3D.qml."""
    ground: List[Dict[str, Any]] = [
        _shape("rect", (0, 0, 0), (4200.0, 4200.0, 1.0), "#C3D0C0", r=(-90, 0, 0), m=0.0, ro=0.96),
        _shape("cyl", (0, 0.05, 0), (30.0, 0.10, 30.0), "#C6CACD", m=0.0, ro=0.9),
        _shape("cyl", (0, 0.085, 0), (26.0, 0.03, 26.0), "#B4BCC3", m=0.0, ro=0.88),
    ]
    hills: List[Tuple[float, float, float, float, float, str]] = [
        (-160, 820, 760, 110, 420, "#7C978F"),
        (-128, 940, 900, 150, 520, "#75918A"),
        (-96, 760, 640, 90, 380, "#809A92"),
        (-60, 1000, 980, 170, 560, "#6E8A84"),
        (-22, 880, 760, 120, 460, "#78938C"),
        (18, 780, 620, 80, 360, "#829C94"),
        (58, 960, 880, 145, 520, "#748F88"),
        (96, 820, 700, 100, 420, "#7C968F"),
        (132, 980, 920, 160, 540, "#6F8B85"),
        (168, 860, 780, 120, 470, "#79948D"),
    ]
    for ang, dist, wdt, hgt, dep, col in hills:
        ground.append(_hill(ang, dist, wdt, hgt, dep, col))

    pad = _pad_shapes(clean=True)

    # clean support gantry: a single slim steel pylon with one service arm (no lattice)
    gantry: List[Dict[str, Any]] = [
        _shape("cyl", (0.0, 3.3, 0.0), (0.42, 6.6, 0.42), "#7E8B9B", m=0.55, ro=0.42),
        _shape("cyl", (0.0, 0.18, 0.0), (0.90, 0.36, 0.90), "#56616F", m=0.5, ro=0.45),
        _shape("box", (0.0, 5.55, 1.35), (0.26, 0.22, 2.7), "#93A0B0", m=0.5, ro=0.4),
        _shape("box", (0.0, 5.55, 2.62), (0.42, 0.34, 0.20), "#4DA3FF", m=0.3, ro=0.35, e=0.3),
    ]
    return {"ground": ground, "pad": pad, "tower": gantry}


def site_payload(scene: SceneDescription) -> Dict[str, Any]:
    return site_shapes(scene.ground_y, scene.pad_top_y)


def studio_shapes() -> Dict[str, List[Dict[str, Any]]]:
    """Neutral dark design studio: floor disc + concentric calibration rings + radial ticks.

    Local to the world origin (y = 0 is the studio floor, the vehicle is lifted so its
    lowest point rests just above the floor).
    """
    floor: List[Dict[str, Any]] = [
        _shape("cyl", (0, -0.06, 0), (16.0, 0.10, 16.0), "#20252C", m=0.15, ro=0.85),
        _shape("cyl", (0, 0.005, 0), (15.3, 0.02, 15.3), "#272D36", m=0.12, ro=0.88),
    ]
    lines: List[Dict[str, Any]] = []
    # thin accent rim ring (segments, not a filled emissive disc → no bright floor wash)
    for i in range(72):
        a = 2.0 * math.pi * (i + 0.5) / 72
        lines.append(_shape("box", (math.cos(a) * 15.05, 0.012, math.sin(a) * 15.05), (1.18, 0.010, 0.075), "#2F7FCC", r=(0, -math.degrees(a) + 90, 0), m=0.1, ro=0.6, e=0.35))
    for r in (3.2, 6.0, 9.0, 12.0):
        for i in range(48):
            a = 2.0 * math.pi * i / 48
            lines.append(_shape("box", (math.cos(a) * r, 0.018, math.sin(a) * r), (0.72, 0.012, 0.035), "#5C6674", r=(0, -math.degrees(a) + 90, 0), m=0.1, ro=0.7))
    for i in range(12):
        a = 2.0 * math.pi * i / 12
        length = 14.6
        lines.append(_shape("box", (math.cos(a) * length * 0.5, 0.016, math.sin(a) * length * 0.5), (length, 0.010, 0.03), "#414B58", r=(0, -math.degrees(a), 0), m=0.1, ro=0.7))
    return {"floor": floor, "grid": lines}


def smoke_shapes(pad_y: float) -> List[Dict[str, Any]]:
    """Ground dust/smoke puffs around the pad (opacity gated by bridge.smokeOpacity)."""
    out: List[Dict[str, Any]] = []
    specs = [
        (-3.4, 0.9, 1.6, 2.8, 2.0), (3.6, 0.8, -1.2, 2.2, 2.4), (-1.8, 1.2, 3.0, 2.6, 2.2),
        (2.0, 1.1, -3.2, 2.4, 2.0), (4.6, 1.4, 1.8, 3.0, 2.6), (-4.8, 1.3, -1.6, 2.8, 2.4),
        (0.6, 2.0, 4.2, 3.4, 2.8), (-0.8, 1.9, -4.4, 3.2, 2.6), (5.6, 2.6, -0.6, 3.8, 3.0),
        (-5.8, 2.5, 0.8, 3.6, 2.8), (1.6, 3.2, 5.4, 4.0, 3.2), (-2.0, 3.0, -5.2, 3.8, 3.0),
        (6.8, 3.8, 3.4, 4.6, 3.4), (-7.0, 3.6, -3.0, 4.4, 3.2), (0.2, 4.4, 0.4, 4.8, 3.6),
    ]
    for i, (x, y, z, d, hgt) in enumerate(specs):
        # compact, soft puffs that hug the pad deck instead of large translucent bubbles
        d *= 0.56
        hgt *= 0.55
        x *= 0.82
        z *= 0.82
        out.append(
            _shape(
                "sphere",
                (x, pad_y + y * 0.62, z),
                (d, hgt, d),
                "#CFC9BC" if i % 3 else "#BDB8AC",
                m=0.0,
                ro=1.0,
                a=0.42 if i > 4 else 0.56,
                sm=1,
                ns=1,
            )
        )
    return out