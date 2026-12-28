"""Parametric presentation shapes for the Qt Quick 3D view (pure Python, no Qt).

The runtime Qt Quick 3D view draws the launch site, rocket parts and flame from Qt's
built-in primitives (#Cube / #Cylinder / #Cone / #Sphere / #Plane) composed into a
compact "shape list" payload.  This module owns that composition so the QML side stays
purely declarative and data-driven:

* no runtime mesh-file parsing is required (works on every Qt build / GPU),
* new part defs automatically get a role-driven procedural look,
* the look is original to PCWEngine (clean industrial white / graphite / role accents),
* picking, camera framing and identity remain driven by :class:`ScenePart` (uid).

Every shape is a plain dict with short keys to keep the JSON payload small:

``k``  primitive kind: ``box`` | ``cyl`` | ``cone`` | ``sphere`` | ``plane``
``p``  position inside the parent node (metres)
``r``  euler rotation (degrees, XYZ)
``s``  full extents in metres (built-in primitives are 100 units → QML scales by s/100)
``c``  base colour (``#RRGGBB``)
``m``  metalness 0..1, ``ro`` roughness 0..1, ``e`` emissive strength
``t``  texture file name inside assets/textures ("" = none)
``ts`` texture tiling ``[u, v]``
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

from ..model import visual
from .scene import SceneDescription, ScenePart

# ---------------------------------------------------------------------- palette
PEARL = "#E9EEF5"
PEARL_WARM = "#F1EEE6"
STEEL = "#AEBACB"
STEEL_DARK = "#566579"
GRAPHITE = "#222C3A"
GUNMETAL = "#39465A"
COPPER = "#C07A45"
BELL = "#6E5A4B"
GLASS_DARK = "#102A40"
HAZARD_YELLOW = "#FFB020"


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
    t: str = "",
    ts: Sequence[float] | None = None,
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
        "t": t,
    }
    if ts is not None:
        out["ts"] = [round(float(ts[0]), 2), round(float(ts[1]), 2)]
    return out


# ---------------------------------------------------------------------- rocket parts
def _capsule(w: float, h: float, accent: str) -> List[Dict[str, Any]]:
    return [
        # heat shield + base skirt
        _shape("cyl", (0, -h * 0.455, 0), (w * 1.00, h * 0.08, w * 1.00), GRAPHITE, m=0.35, ro=0.55),
        _shape("cyl", (0, -h * 0.31, 0), (w * 0.94, h * 0.20, w * 0.94), STEEL_DARK, m=0.45, ro=0.42),
        # pressure hull
        _shape("cyl", (0, h * 0.02, 0), (w * 0.90, h * 0.48, w * 0.90), PEARL, m=0.18, ro=0.30),
        # accent belt
        _shape("cyl", (0, -h * 0.085, 0), (w * 0.915, h * 0.045, w * 0.915), accent, m=0.3, ro=0.35, e=0.25),
        # dome
        _shape("sphere", (0, h * 0.245, 0), (w * 0.90, h * 0.43, w * 0.90), PEARL, m=0.18, ro=0.28),
        # docking collar on top
        _shape("cyl", (0, h * 0.452, 0), (w * 0.30, h * 0.035, w * 0.30), STEEL, m=0.6, ro=0.35),
        # observation windows flush on the hull (facing the hero camera side, +Z/+X)
        _shape("box", (math.sin(math.radians(24)) * w * 0.895, h * 0.11, math.cos(math.radians(24)) * w * 0.895), (w * 0.30, h * 0.11, w * 0.035), GLASS_DARK, r=(0, 24, 0), m=0.2, ro=0.12, e=0.55),
        _shape("box", (math.sin(math.radians(-48)) * w * 0.895, h * 0.11, math.cos(math.radians(-48)) * w * 0.895), (w * 0.24, h * 0.10, w * 0.035), GLASS_DARK, r=(0, -48, 0), m=0.2, ro=0.12, e=0.55),
        # RCS pods
        _shape("box", (w * 0.47, h * 0.22, 0), (w * 0.09, h * 0.075, w * 0.18), STEEL_DARK, m=0.5, ro=0.4),
        _shape("box", (-w * 0.47, h * 0.22, 0), (w * 0.09, h * 0.075, w * 0.18), STEEL_DARK, m=0.5, ro=0.4),
        _shape("box", (0, h * 0.22, w * 0.47), (w * 0.18, h * 0.075, w * 0.09), STEEL_DARK, m=0.5, ro=0.4),
    ]


def _tank(w: float, h: float, accent: str) -> List[Dict[str, Any]]:
    return [
        _shape("sphere", (0, h * 0.42, 0), (w * 0.915, h * 0.10, w * 0.915), PEARL, m=0.2, ro=0.32),
        _shape("sphere", (0, -h * 0.42, 0), (w * 0.915, h * 0.10, w * 0.915), PEARL, m=0.2, ro=0.32),
        _shape("cyl", (0, 0, 0), (w * 0.925, h * 0.85, w * 0.925), PEARL, m=0.2, ro=0.32),
        _shape("cyl", (0, h * 0.30, 0), (w * 0.94, h * 0.055, w * 0.94), "#FFFFFF", m=0.15, ro=0.5, t="hazard.png", ts=(6, 1)),
        _shape("cyl", (0, -h * 0.30, 0), (w * 0.94, h * 0.055, w * 0.94), "#FFFFFF", m=0.15, ro=0.5, t="hazard.png", ts=(6, 1)),
        _shape("cyl", (0, h * 0.15, 0), (w * 0.94, h * 0.024, w * 0.94), accent, m=0.3, ro=0.35, e=0.30),
        _shape("cyl", (0, -h * 0.15, 0), (w * 0.94, h * 0.024, w * 0.94), accent, m=0.3, ro=0.35, e=0.30),
        # interstage collars so stacked parts read as one engineered vehicle
        _shape("cyl", (0, h * 0.462, 0), (w * 0.80, h * 0.045, w * 0.80), GRAPHITE, m=0.45, ro=0.42),
        # raceway conduit + inspection plate
        _shape("box", (w * 0.47, 0, w * 0.09), (w * 0.055, h * 0.66, w * 0.08), STEEL_DARK, m=0.5, ro=0.4),
        _shape("box", (w * 0.22, h * 0.055, w * 0.455), (w * 0.26, h * 0.10, w * 0.03), GRAPHITE, r=(0, 25, 0), m=0.4, ro=0.45),
        _shape("box", (w * 0.20, -h * 0.08, w * 0.46), (w * 0.16, h * 0.022, w * 0.03), accent, r=(0, 24, 0), e=0.4, m=0.2, ro=0.4),
    ]


def _engine(w: float, h: float, accent: str) -> List[Dict[str, Any]]:
    return [
        # thrust frame + interstage collar ring (brand accent)
        _shape("cyl", (0, h * 0.438, 0), (w * 0.84, h * 0.045, w * 0.84), accent, m=0.35, ro=0.35, e=0.35),
        _shape("cyl", (0, h * 0.415, 0), (w * 0.88, h * 0.10, w * 0.88), GRAPHITE, m=0.4, ro=0.45),
        # powerhead
        _shape("cyl", (0, h * 0.235, 0), (w * 0.74, h * 0.26, w * 0.74), STEEL, m=0.55, ro=0.32),
        _shape("cyl", (0, h * 0.33, 0), (w * 0.77, h * 0.035, w * 0.77), accent, m=0.3, ro=0.35, e=0.30),
        # turbopumps
        _shape("box", (w * 0.36, h * 0.235, 0), (w * 0.16, h * 0.17, w * 0.17), STEEL_DARK, m=0.55, ro=0.38),
        _shape("box", (-w * 0.36, h * 0.235, 0), (w * 0.16, h * 0.17, w * 0.17), STEEL_DARK, m=0.55, ro=0.38),
        # feed lines (copper)
        _shape("cyl", (w * 0.33, h * 0.07, w * 0.17), (w * 0.065, h * 0.30, w * 0.065), COPPER, r=(12, 0, -16), m=0.8, ro=0.3),
        _shape("cyl", (-w * 0.33, h * 0.07, w * 0.17), (w * 0.065, h * 0.30, w * 0.065), COPPER, r=(12, 0, 16), m=0.8, ro=0.3),
        _shape("cyl", (w * 0.33, h * 0.07, -w * 0.17), (w * 0.065, h * 0.30, w * 0.065), COPPER, r=(-12, 0, -16), m=0.8, ro=0.3),
        # gimbal
        _shape("sphere", (0, h * 0.085, 0), (w * 0.42, h * 0.12, w * 0.42), GRAPHITE, m=0.5, ro=0.4),
        # regeneration-cooled bell (wide at the bottom) + dark throat interior
        _shape("cone", (0, -h * 0.14, 0), (w * 0.78, h * 0.60, w * 0.78), BELL, m=0.72, ro=0.34),
        _shape("cone", (0, -h * 0.18, 0), (w * 0.60, h * 0.42, w * 0.60), "#2B211D", m=0.3, ro=0.55),
        # copper throat collar where the chamber meets the bell (no protruding exit disc)
        _shape("cyl", (0, h * 0.125, 0), (w * 0.50, h * 0.04, w * 0.50), COPPER, m=0.8, ro=0.3),
    ]


def _parachute(w: float, h: float, accent: str) -> List[Dict[str, Any]]:
    return [
        _shape("cyl", (0, 0, 0), (w * 0.95, h * 0.68, w * 0.95), "#F2C45E", m=0.15, ro=0.45),
        _shape("sphere", (0, h * 0.30, 0), (w * 0.95, h * 0.44, w * 0.95), "#F2C45E", m=0.15, ro=0.42),
        _shape("cyl", (0, -h * 0.10, 0), (w * 1.0, h * 0.16, w * 1.0), GRAPHITE, m=0.3, ro=0.5),
        _shape("box", (w * 0.42, 0, w * 0.30), (w * 0.20, h * 0.22, w * 0.20), STEEL_DARK, r=(0, 38, 0), m=0.4, ro=0.4),
        _shape("box", (-w * 0.42, 0, w * 0.30), (w * 0.20, h * 0.22, w * 0.20), STEEL_DARK, r=(0, -38, 0), m=0.4, ro=0.4),
    ]


def _generic(part: ScenePart, w: float, h: float) -> List[Dict[str, Any]]:
    accent = visual.role_color(part.role)
    role = part.role
    if role == "structure" or part.pick_shape == "box":
        return [
            _shape("box", (0, 0, 0), (w * 0.92, h * 0.9, w * 0.92), STEEL, m=0.5, ro=0.4),
            _shape("box", (0, h * 0.30, 0), (w * 0.96, h * 0.06, w * 0.96), accent, m=0.3, ro=0.4, e=0.15),
            _shape("box", (0, -h * 0.30, 0), (w * 0.96, h * 0.06, w * 0.96), accent, m=0.3, ro=0.4, e=0.15),
        ]
    if role == "tank":
        return _tank(w, h, accent)
    if role == "engine":
        return _engine(w, h, accent)
    if role == "command":
        return _capsule(w, h, accent)
    if role == "parachute":
        return _parachute(w, h, accent)
    return [_shape("cyl", (0, 0, 0), (w * 0.9, h * 0.9, w * 0.9), PEARL, m=0.2, ro=0.4)]


def part_shapes(part: ScenePart) -> List[Dict[str, Any]]:
    """Compose the presentation primitives of a renderable part (local to part centre)."""
    w = max(0.05, min(part.size[0], part.size[2]))
    h = max(0.05, part.size[1])
    accent = part.color or visual.role_color(part.role)
    d = part.def_id or ""
    if d.startswith("capsule"):
        return _capsule(w, h, accent)
    if d.startswith("fuel_tank") or d.startswith("tank"):
        return _tank(w, h, accent)
    if d.startswith("engine"):
        return _engine(w, h, accent)
    if d.startswith("parachute"):
        return _parachute(w, h, accent)
    return _generic(part, w, h)


def adapter_shapes(adapter: ScenePart) -> List[Dict[str, Any]]:
    w = adapter.size[0]
    h = max(0.06, adapter.size[1])
    return [
        _shape("cyl", (0, 0, 0), (w, h, w), GRAPHITE, m=0.45, ro=0.45),
        _shape("cyl", (0, 0, 0), (w * 1.04, h * 0.34, w * 1.04), "#4DA3FF", m=0.3, ro=0.35, e=0.35),
        _shape("cyl", (0, h * 0.34, 0), (w * 0.9, h * 0.22, w * 0.9), STEEL_DARK, m=0.5, ro=0.4),
    ]


# ---------------------------------------------------------------------- launch site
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


def site_shapes(ground_y: float, pad_top_y: float) -> Dict[str, List[Dict[str, Any]]]:
    """Static site pieces; each list is local to its own anchor node in Scene3D.qml."""
    # -------- ground (anchor: world y = ground_y)
    ground: List[Dict[str, Any]] = [
        _shape("rect", (0, 0, 0), (4200.0, 4200.0, 1.0), "#C6D2C2", r=(-90, 0, 0), m=0.0, ro=0.96, t="grass.png", ts=(96, 96)),
        # concrete hardstand apron around the pad
        _shape("cyl", (0, 0.06, 0), (44.0, 0.12, 44.0), "#CDD1D4", m=0.0, ro=0.9, t="concrete.png", ts=(10, 10)),
        _shape("cyl", (0, 0.035, 0), (40.0, 0.07, 40.0), "#B9C0C6", m=0.0, ro=0.88, t="concrete.png", ts=(8, 8)),
    ]
    hills: List[Tuple[float, float, float, float, float, str]] = [
        (-160, 820, 760, 130, 420, "#6C8A82"),
        (-128, 940, 900, 185, 520, "#64827C"),
        (-96, 760, 640, 105, 380, "#708E86"),
        (-60, 1000, 980, 210, 560, "#5E7C77"),
        (-22, 880, 760, 145, 460, "#68867F"),
        (18, 780, 620, 95, 360, "#728F87"),
        (58, 960, 880, 180, 520, "#648079"),
        (96, 820, 700, 120, 420, "#6C8981"),
        (132, 980, 920, 200, 540, "#5F7D76"),
        (168, 860, 780, 150, 470, "#68857E"),
    ]
    for ang, dist, wdt, hgt, dep, col in hills:
        ground.append(_hill(ang, dist, wdt, hgt, dep, col))
    # (hardstand inlay ring handled by the apron slab itself; no extra glowing disk)

    # -------- launch pad (anchor: world y = pad_top_y, local y=0 is deck top)
    pad: List[Dict[str, Any]] = [
        # deck slab + structural rim (hazard band)
        _shape("cyl", (0, -0.75, 0), (15.6, 1.30, 15.6), "#FFFFFF", m=0.05, ro=0.85, t="concrete.png", ts=(6, 6)),
        _shape("cyl", (0, -0.17, 0), (15.95, 0.30, 15.95), "#FFFFFF", m=0.2, ro=0.5, t="hazard.png", ts=(24, 1)),
        _shape("cyl", (0, -0.03, 0), (14.6, 0.06, 14.6), "#FFFFFF", m=0.05, ro=0.85, t="concrete.png", ts=(5, 5)),
        # flame trench slot across the deck
        _shape("box", (0, 0.012, 0), (2.3, 0.035, 12.2), "#05080D", m=0.1, ro=0.7),
        _shape("box", (1.34, 0.04, 0), (0.16, 0.08, 12.2), HAZARD_YELLOW, m=0.25, ro=0.45, e=0.12),
        _shape("box", (-1.34, 0.04, 0), (0.16, 0.08, 12.2), HAZARD_YELLOW, m=0.25, ro=0.45, e=0.12),
        # mount ring (brand blue accent) + dark deflector well
        _shape("cyl", (0, 0.02, 0), (6.0, 0.05, 6.0), "#4DA3FF", m=0.2, ro=0.35, e=0.55),
        _shape("cyl", (0, 0.035, 0), (5.5, 0.05, 5.5), "#1A232F", m=0.5, ro=0.5),
        _shape("cyl", (0, 0.08, 0), (3.2, 0.10, 3.2), "#2A3543", m=0.6, ro=0.4),
    ]
    # hold-down clamps at the four quadrants
    for i in range(4):
        a = math.radians(45.0 + 90.0 * i)
        cx, cz = math.cos(a) * 1.62, math.sin(a) * 1.62
        pad.append(_shape("box", (cx * 1.28, 0.10, cz * 1.28), (0.62, 0.18, 0.44), STEEL_DARK, r=(0, -math.degrees(a), 0), m=0.6, ro=0.4))
        pad.append(_shape("box", (cx, 0.34, cz), (0.34, 0.46, 0.34), HAZARD_YELLOW, r=(0, -math.degrees(a), 0), m=0.5, ro=0.38, e=0.18))
    # service light masts + perimeter beacons on the deck rim
    for i in range(4):
        a = math.radians(45.0 + 90.0 * i)
        r = 7.05
        px, pz = math.cos(a) * r, math.sin(a) * r
        pad.append(_shape("cyl", (px, 1.45, pz), (0.15, 2.9, 0.15), STEEL_DARK, m=0.6, ro=0.4))
        pad.append(_shape("sphere", (px, 3.02, pz), (0.28, 0.28, 0.28), "#7CC0FF", m=0.1, ro=0.25, e=2.4))
        pad.append(_shape("box", (px * 0.94, 2.83, pz * 0.94), (0.40, 0.22, 0.28), "#FFF4DA", r=(0, -math.degrees(a), 0), m=0.1, ro=0.3, e=1.5))
    # trench deflectors on the rim toward the camera
    pad.append(_shape("box", (0, -0.18, 7.82), (3.4, 0.72, 0.32), "#2B3646", m=0.5, ro=0.45))
    pad.append(_shape("box", (0, -0.18, -7.82), (3.4, 0.72, 0.32), "#2B3646", m=0.5, ro=0.45))

    # -------- service tower (anchor: tower base ground point; local +Z faces the rocket)
    tower: List[Dict[str, Any]] = []
    leg_h = 11.2
    for sx in (-0.78, 0.78):
        for sz in (-0.78, 0.78):
            tower.append(_shape("box", (sx, leg_h * 0.5, sz), (0.20, leg_h, 0.20), "#9DAEC4", m=0.55, ro=0.38))
    # lattice beams + X-braces
    for lvl in range(1, 6):
        y = lvl * 1.86
        tower.append(_shape("box", (0, y, 0.78), (1.76, 0.10, 0.10), "#73859D", m=0.55, ro=0.4))
        tower.append(_shape("box", (0, y, -0.78), (1.76, 0.10, 0.10), "#73859D", m=0.55, ro=0.4))
        tower.append(_shape("box", (0.78, y, 0), (0.10, 0.10, 1.76), "#73859D", m=0.55, ro=0.4))
        tower.append(_shape("box", (-0.78, y, 0), (0.10, 0.10, 1.76), "#73859D", m=0.55, ro=0.4))
        tower.append(_shape("box", (0, y - 0.93, 0.80), (0.075, 1.98, 0.075), "#697B93", r=(0, 0, 34), m=0.5, ro=0.42))
        tower.append(_shape("box", (0, y - 0.93, 0.80), (0.075, 1.98, 0.075), "#697B93", r=(0, 0, -34), m=0.5, ro=0.42))
    # top cap frame ties the legs together
    tower.append(_shape("box", (0, leg_h, 0), (2.1, 0.16, 2.1), "#3C4B61", m=0.5, ro=0.45))
    # elevator core
    tower.append(_shape("cyl", (0, 5.5, 0), (0.62, 11.0, 0.62), "#4E5E75", m=0.3, ro=0.45))
    # platforms
    for y in (3.7, 6.5, 9.3):
        tower.append(_shape("box", (0, y, 0), (2.35, 0.13, 2.35), "#2F3B4E", m=0.5, ro=0.45))
    # crew access arm reaching the capsule (reaches rocket axis side) + umbilical arm to the tank
    tower.append(_shape("box", (0.0, 9.2, 2.55), (0.44, 0.32, 3.7), "#FF9A3D", m=0.35, ro=0.38, e=0.12))
    tower.append(_shape("box", (0.0, 9.39, 2.55), (0.08, 0.08, 3.7), "#DCE5F0", m=0.4, ro=0.4))
    tower.append(_shape("box", (0.0, 6.15, 2.50), (0.34, 0.24, 3.6), "#B9C6D8", m=0.4, ro=0.4))
    tower.append(_shape("cyl", (0.0, 7.55, 0.86), (0.08, 2.2, 0.08), "#2C3646", m=0.3, ro=0.5))
    # floodlights + red obstruction beacon + lightning rod
    tower.append(_shape("box", (0.86, 8.0, 0.9), (0.28, 0.42, 0.28), "#FFF4DA", m=0.1, ro=0.3, e=2.2))
    tower.append(_shape("box", (-0.86, 8.0, 0.9), (0.28, 0.42, 0.28), "#FFF4DA", m=0.1, ro=0.3, e=2.2))
    tower.append(_shape("sphere", (0.0, leg_h + 0.42, 0.0), (0.30, 0.30, 0.30), "#FF6B5E", m=0.1, ro=0.3, e=2.6))
    tower.append(_shape("cyl", (-0.78, leg_h + 0.95, -0.78), (0.06, 1.9, 0.06), STEEL_DARK, m=0.6, ro=0.4))
    return {"ground": ground, "pad": pad, "tower": tower}


def site_payload(scene: SceneDescription) -> Dict[str, Any]:
    return site_shapes(scene.ground_y, scene.pad_top_y)