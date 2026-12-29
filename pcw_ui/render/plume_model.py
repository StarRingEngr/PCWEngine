"""Pressure-ratio driven engine plume visual model (pure Python, no Qt, no physics).

The core reports per-engine ``exit_pressure_pa`` / ``ambient_pressure_pa`` (plus
``exit_radius_m``, ``throttle``, ``propellant_kind``, ``thrust_n``).  This module maps
those facts to *visual* parameters only — it never computes thrust, mass flow or
thermodynamics.  The renderer draws layered volumes from :class:`PlumeVisual`:

* **overexpanded** (p_e < p_a, sea level): plume pinches to a waist after the nozzle exit,
  is shorter, has a bright orange/yellow-white core and a few decaying Mach diamonds;
* **design** (p_e ≈ p_a): near-cylindrical, barely expanding, shock diamonds almost gone;
* **underexpanded** (p_e > p_a, altitude / vacuum): plume flares out immediately, gets
  longer and wider, the outer envelope fades and turns transparent blue-white in vacuum
  (volumetric glow, no orange solid cone, no smoke); shock diamonds vanish quickly.

All quantities are continuous and monotonic in the pressure ratio ``r = p_e / p_a`` so
lower ambient pressure never produces a discontinuous jump; ``p_a → 0`` is handled
without division by zero or NaN.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

# ---------------------------------------------------------------------- palettes
PALETTES: Dict[str, Dict[str, str]] = {
    "kerolox": {"core": "#FFF7E6", "mid": "#FFC46B", "outer_low": "#FF8A3C", "outer_high": "#B8D0FF"},
    "methalox": {"core": "#EAF3FF", "mid": "#BFD9FF", "outer_low": "#FFB37A", "outer_high": "#9CC0FF"},
    "hydrolox": {"core": "#F5FAFF", "mid": "#D3E6FF", "outer_low": "#C4DEFF", "outer_high": "#A9CDFF"},
    "other": {"core": "#FFF7E6", "mid": "#FFC46B", "outer_low": "#FF8A3C", "outer_high": "#B8D0FF"},
}
PROPELLANT_ALIASES = {
    "kerolox": "kerolox", "rp1_lox": "kerolox", "kerosene": "kerolox", "kerolox_rp1": "kerolox",
    "methalox": "methalox", "ch4_lox": "methalox", "methane": "methalox", "lch4": "methalox",
    "hydrolox": "hydrolox", "lh2_lox": "hydrolox", "hydrogen": "hydrolox", "lh2": "hydrolox",
}
HYDROLOX_OPACITY_SCALE = 0.78
VACUUM_OPACITY_CAP = 0.22
RATIO_MIN = 0.05
RATIO_MAX = 10000.0


def _rgb(hex_color: str) -> tuple:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _hex(rgb: tuple) -> str:
    return "#%02X%02X%02X" % (max(0, min(255, int(round(rgb[0])))), max(0, min(255, int(round(rgb[1])))), max(0, min(255, int(round(rgb[2])))))


def _mix_hex(a: str, b: str, t: float) -> str:
    ca, cb = _rgb(a), _rgb(b)
    t = max(0.0, min(1.0, float(t)))
    return _hex((ca[0] + (cb[0] - ca[0]) * t, ca[1] + (cb[1] - ca[1]) * t, ca[2] + (cb[2] - ca[2]) * t))


def _smoothstep(e0: float, e1: float, x: float) -> float:
    if e1 <= e0:
        return 1.0 if x >= e1 else 0.0
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def palette_for(kind: str) -> Dict[str, str]:
    key = str(kind or "").strip().lower()
    return PALETTES[PROPELLANT_ALIASES.get(key, "kerolox")]


@dataclass
class PlumeVisual:
    visible: bool = False
    regime: str = "overexpanded"  # overexpanded | design | underexpanded
    propellant: str = "kerolox"
    throttle: float = 0.0
    vacuum: bool = False
    pressure_ratio: float = 1.0
    exit_radius_m: float = 0.17
    length_m: float = 0.0
    half_angle_deg: float = 0.0
    opacity: float = 0.0
    core_brightness: float = 0.0
    outer_color: str = "#FF8A3C"
    core_color: str = "#FFF7E6"
    mid_color: str = "#FFC46B"
    smoke: float = 0.0
    shock_diamonds: List[Dict[str, float]] = field(default_factory=list)
    # internal shape parameters used by radius_at()
    _profile_mode: str = "overexpanded"
    _waist: float = 1.0
    _flare: float = 1.0
    _pinch_s: float = 0.35

    # ------------------------------------------------------------------ shape
    def radius_at(self, s: float) -> float:
        """Plume radius (metres) at normalised axial position ``s`` in [0, 1]."""
        s = max(0.0, min(1.0, float(s)))
        tail = 1.0 - 0.45 * _smoothstep(0.72, 1.0, s)
        if self._profile_mode == "overexpanded":
            base = 1.0 + (self._waist - 1.0) * _smoothstep(0.0, self._pinch_s, s) + 0.06 * s
        elif self._profile_mode == "design":
            base = 1.0 + 0.14 * s
        else:
            base = 1.0 + (self._flare - 1.0) * (s ** 0.85)
        return max(0.0, self.exit_radius_m * base * tail)

    def radius_profile(self, steps: int = 12) -> List[Dict[str, float]]:
        steps = max(2, int(steps))
        out: List[Dict[str, float]] = []
        for i in range(steps + 1):
            s = i / steps
            out.append({"s": round(s, 4), "r": round(self.radius_at(s), 5), "x": round(s * self.length_m, 4)})
        return out

    def finite_ok(self) -> bool:
        vals = [self.pressure_ratio, self.exit_radius_m, self.length_m, self.half_angle_deg,
                self.opacity, self.core_brightness, self.smoke]
        for i in range(1, 20):
            vals.append(self.radius_at(i / 20.0))
        for d in self.shock_diamonds:
            vals.extend([d.get("x", 0.0), d.get("r", 0.0), d.get("intensity", 0.0), d.get("length", 0.0)])
        return all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "visible": self.visible,
            "regime": self.regime,
            "propellant": self.propellant,
            "throttle": round(self.throttle, 4),
            "vacuum": bool(self.vacuum),
            "pressureRatio": round(self.pressure_ratio, 4),
            "exitRadius": round(self.exit_radius_m, 4),
            "length": round(self.length_m, 4),
            "halfAngle": round(self.half_angle_deg, 2),
            "opacity": round(self.opacity, 4),
            "coreBrightness": round(self.core_brightness, 4),
            "outerColor": self.outer_color,
            "midColor": self.mid_color,
            "coreColor": self.core_color,
            "smoke": round(self.smoke, 4),
            "diamonds": [
                {"x": round(d["x"], 4), "r": round(d["r"], 4), "intensity": round(d["intensity"], 4), "length": round(d["length"], 4)}
                for d in self.shock_diamonds
            ],
            "profile": self.radius_profile(12),
        }


def _fallback_exit_pressure(chamber_pressure_pa: float, area_ratio: float) -> float:
    """Visual fallback while a freshly ignited nozzle has no history yet (p_e reported 0)."""
    if chamber_pressure_pa > 1.0 and area_ratio > 1.0:
        # choked nozzle approximation p_e/p_c ≈ (1 + (γ-1)/2 M²)^(-γ/(γ-1)), area ratio ≈ 8 → ~1.7 %
        return max(500.0, chamber_pressure_pa * 0.06 / max(1.0, area_ratio * 0.45))
    return 1000.0


def compute_plume(
    propellant_kind: str = "kerolox",
    throttle: float = 1.0,
    exit_pressure_pa: float = 70000.0,
    ambient_pressure_pa: float = 101325.0,
    exit_radius_m: float = 0.17,
    thrust_n: Optional[float] = None,
    active: bool = True,
    chamber_pressure_pa: Optional[float] = None,
    area_ratio: Optional[float] = None,
    envelope: float = 1.0,
) -> PlumeVisual:
    """Map one engine's reported state to visual parameters (see module docstring)."""
    throttle = float(throttle if throttle is not None and math.isfinite(float(throttle)) else 0.0)
    throttle = _clamp(throttle, 0.0, 1.0)
    r_e = float(exit_radius_m if exit_radius_m is not None and math.isfinite(float(exit_radius_m)) else 0.0)
    r_e = _clamp(r_e, 0.02, 6.0) if r_e > 0.0 else 0.17
    p_a = float(ambient_pressure_pa if ambient_pressure_pa is not None and math.isfinite(float(ambient_pressure_pa)) else 0.0)
    p_a = max(0.0, p_a)
    p_e = float(exit_pressure_pa if exit_pressure_pa is not None and math.isfinite(float(exit_pressure_pa)) else 0.0)
    thrust = float(thrust_n) if (thrust_n is not None and math.isfinite(float(thrust_n))) else None
    env = _clamp(float(envelope if envelope is not None and math.isfinite(float(envelope)) else 1.0), 0.0, 1.0)
    pal_key = PROPELLANT_ALIASES.get(str(propellant_kind or "").strip().lower(), "kerolox")
    pal = PALETTES[pal_key]

    running = bool(active) and throttle > 1e-4 and (thrust is None or thrust > 0.1)
    if not running or env <= 1e-4:
        return PlumeVisual(visible=False, regime="overexpanded", propellant=pal_key, throttle=throttle, exit_radius_m=r_e)

    if p_e <= 1.0:
        p_e = _fallback_exit_pressure(float(chamber_pressure_pa or 0.0), float(area_ratio or 0.0))
    vacuum = p_a < 1.0
    if vacuum:
        ratio = RATIO_MAX
    else:
        ratio = _clamp(p_e / p_a, RATIO_MIN, RATIO_MAX)
    lnr = math.log(ratio)

    if vacuum or ratio > 1.18:
        regime = "underexpanded"
    elif ratio < 0.85:
        regime = "overexpanded"
    else:
        regime = "design"

    # ---- envelope / shape scalars (monotonic in the pressure ratio)
    length_factor = _clamp(24.0 + 10.0 * lnr, 14.0, 96.0)
    throttle_factor = 0.55 + 0.45 * throttle
    length_m = max(0.35, r_e * length_factor * throttle_factor * (0.35 + 0.65 * env))
    half_angle_deg = _clamp(6.0 + 7.0 * lnr, 2.0, 55.0)
    if vacuum:
        half_angle_deg = 55.0
        length_m = max(length_m, r_e * 92.0 * throttle_factor)

    opacity = _clamp(0.92 - 0.14 * lnr, 0.14, 0.95)
    if vacuum:
        opacity = min(opacity, VACUUM_OPACITY_CAP)
    if pal_key == "hydrolox":
        opacity *= HYDROLOX_OPACITY_SCALE
    opacity *= (0.55 + 0.45 * throttle) * env

    core_brightness = _clamp(1.0 - 0.12 * lnr, 0.22, 1.0) * (0.6 + 0.4 * throttle) * env

    # ---- smoke: low-altitude overexpanded only, fades with altitude, zero in vacuum
    altitude_fade = _clamp(p_a / 45000.0, 0.0, 1.0)
    smoke = _clamp((1.0 - ratio) * 1.5, 0.0, 1.0) * altitude_fade * throttle * env if not vacuum else 0.0

    # ---- shock diamonds (overexpanded only; weaker toward design; none when underexpanded)
    diamonds: List[Dict[str, float]] = []
    if not vacuum and ratio < 1.05:
        base = _clamp((0.98 - ratio) / 0.40, 0.0, 1.0)
        if base > 0.06:
            count = int(round(1.0 + 3.0 * base)) if base > 0.18 else (1 if base > 0.06 else 0)
            count = max(1, min(4, count))
            spacing = 2.1 * r_e
            for i in range(count):
                x = spacing * (i + 1) * (0.9 + 0.25 * throttle)
                if x > length_m * 0.8:
                    break
                intensity = base * 0.95 * math.exp(-0.55 * i) * (0.5 + 0.5 * throttle) * env
                if intensity < 0.04:
                    continue
                diamonds.append({
                    "x": x,
                    "r": r_e * (0.62 + 0.07 * i) * (0.85 + 0.25 * (1.0 - base)),
                    "intensity": intensity,
                    "length": r_e * 1.9 * (1.0 - 0.16 * i),
                })

    # ---- colors: warm low-altitude palette blending toward cool translucent high-altitude
    high_t = _smoothstep(0.2, 3.2, lnr)
    outer_color = _mix_hex(pal["outer_low"], pal["outer_high"], high_t)
    mid_color = _mix_hex(pal["mid"], pal["outer_high"], 0.65 * high_t)
    core_color = pal["core"]

    # ---- radius profile parameters
    if regime == "overexpanded":
        mode = "overexpanded"
        waist = _clamp(1.0 - 0.34 * (1.0 - ratio), 0.66, 0.96)
        flare = 1.0
        pinch_s = 0.35
    elif regime == "design":
        mode = "design"
        waist = 1.0
        flare = 1.0
        pinch_s = 0.35
    else:
        mode = "underexpanded"
        waist = 1.0
        tan_h = math.tan(math.radians(half_angle_deg))
        flare = _clamp(1.0 + (length_m * tan_h) / max(r_e, 1e-4), 1.0, 42.0)
        pinch_s = 0.12

    return PlumeVisual(
        visible=True,
        regime=regime,
        propellant=pal_key,
        throttle=throttle,
        vacuum=vacuum,
        pressure_ratio=ratio,
        exit_radius_m=r_e,
        length_m=length_m,
        half_angle_deg=half_angle_deg,
        opacity=opacity,
        core_brightness=core_brightness,
        outer_color=outer_color,
        core_color=core_color,
        mid_color=mid_color,
        smoke=smoke,
        shock_diamonds=diamonds,
        _profile_mode=mode,
        _waist=waist,
        _flare=flare,
        _pinch_s=pinch_s,
    )


def plume_from_engine(engine: Mapping[str, Any], envelope: float = 1.0) -> PlumeVisual:
    """Convenience adapter from ``Derived.engines[]`` entry to :class:`PlumeVisual`."""
    if not isinstance(engine, Mapping):
        return PlumeVisual(visible=False)
    return compute_plume(
        propellant_kind=str(engine.get("propellant_kind") or "kerolox"),
        throttle=engine.get("throttle", 0.0) or 0.0,
        exit_pressure_pa=engine.get("exit_pressure_pa", 0.0) or 0.0,
        ambient_pressure_pa=engine.get("ambient_pressure_pa", 0.0) or 0.0,
        exit_radius_m=engine.get("exit_radius_m", 0.0) or 0.0,
        thrust_n=engine.get("thrust_n", 0.0) or 0.0,
        active=bool(engine.get("active", False)),
        chamber_pressure_pa=engine.get("chamber_pressure_pa", 0.0) or 0.0,
        area_ratio=engine.get("area_ratio", 0.0) or 0.0,
        envelope=envelope,
    )


def step_envelope(current: float, target: float, dt: float, attack_s: float = 0.25, release_s: float = 0.32) -> float:
    """Smooth ignition/shutdown fade (default 0.25 s attack, 0.32 s release)."""
    cur = float(current)
    tgt = float(target)
    dt = max(0.0, float(dt))
    if dt <= 0.0 or abs(tgt - cur) < 1e-6:
        return tgt if dt > 0 else cur
    rate = (1.0 / max(0.05, attack_s)) if tgt > cur else (1.0 / max(0.05, release_s))
    step = rate * dt
    if tgt > cur:
        return min(tgt, cur + step)
    return max(tgt, cur - step)


def summarize(pv: PlumeVisual) -> str:
    return (
        f"{pv.regime} r={pv.pressure_ratio:.2f} L={pv.length_m:.2f}m "
        f"angle={pv.half_angle_deg:.1f}° opacity={pv.opacity:.2f} diamonds={len(pv.shock_diamonds)} smoke={pv.smoke:.2f}"
    )