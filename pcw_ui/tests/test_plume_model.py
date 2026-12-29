"""Pure-Python tests for the pressure-ratio driven plume visual model (no Qt, no physics)."""

from __future__ import annotations

import json
import math
import re

import pytest

from pcw_ui.render import plume_model
from pcw_ui.render.plume_model import (
    RATIO_MAX,
    VACUUM_OPACITY_CAP,
    compute_plume,
    palette_for,
    plume_from_engine,
    step_envelope,
    summarize,
)

# engine_chem_m2 as reported by the core / part catalog
ENGINE = dict(
    propellant_kind="kerolox",
    throttle=1.0,
    exit_pressure_pa=72_000.0,
    exit_radius_m=0.17,
    thrust_n=120_820.0,
    chamber_pressure_pa=3_000_000.0,
    area_ratio=8.0,
    active=True,
    envelope=1.0,
)

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
PRESSURES = (101_325.0, 70_000.0, 45_000.0, 20_000.0, 5_000.0, 1_000.0, 300.0, 10.0, 0.0)


def _at(ambient_pa: float, **overrides):
    kw = dict(ENGINE)
    kw.update(overrides)
    return compute_plume(ambient_pressure_pa=ambient_pa, **kw)


# ---------------------------------------------------------------------- regimes
def test_sea_level_is_overexpanded_with_diamonds_and_smoke():
    pv = _at(101_325.0)
    assert pv.visible and pv.regime == "overexpanded"
    assert pv.pressure_ratio == pytest.approx(72_000.0 / 101_325.0, rel=1e-6)
    assert pv.pressure_ratio < 1.0
    assert len(pv.shock_diamonds) >= 1
    assert pv.smoke > 0.2
    assert pv.half_angle_deg < 8.0
    # overexpanded: pinches below the exit radius inside the plume
    radii = [pv.radius_at(s / 10.0) for s in range(11)]
    assert min(radii[1:8]) < pv.exit_radius_m * 0.995


def test_design_condition_is_nearly_cylindrical():
    pv = _at(72_000.0)
    assert pv.visible and pv.regime == "design"
    assert pv.pressure_ratio == pytest.approx(1.0, abs=1e-9)
    assert len(pv.shock_diamonds) == 0  # diamonds need ratio < 1.05 and significant deficit
    assert pv.radius_at(0.8) <= pv.exit_radius_m * 1.2
    # design-height plume is longer than at sea level
    assert pv.length_m > _at(101_325.0).length_m


def test_mid_altitude_is_underexpanded_and_flares():
    pv = _at(5_000.0)
    assert pv.regime == "underexpanded"
    assert pv.pressure_ratio == pytest.approx(14.4, rel=1e-6)
    assert len(pv.shock_diamonds) == 0
    assert pv.radius_at(1.0) > pv.exit_radius_m * 1.5  # flares wide at the tail
    assert pv.length_m > _at(72_000.0).length_m
    assert pv.half_angle_deg > _at(72_000.0).half_angle_deg


def test_vacuum_is_wide_faint_smokeless_and_finite():
    pv = _at(0.0)
    assert pv.visible and pv.vacuum and pv.regime == "underexpanded"
    assert pv.pressure_ratio == RATIO_MAX
    assert pv.smoke == 0.0
    assert pv.opacity <= VACUUM_OPACITY_CAP + 1e-9
    assert pv.half_angle_deg == pytest.approx(55.0)
    assert pv.finite_ok()
    # high-altitude palette turns cool (outer colour no longer the warm low-altitude hue)
    assert pv.outer_color != _at(101_325.0).outer_color


# ---------------------------------------------------------------------- monotonicity / continuity
def test_metrics_are_monotonic_in_pressure_ratio():
    kws = dict(ENGINE)
    kws.update(ambient_pressure_pa=101_325.0, active=True, envelope=1.0)
    lens, angles, ratios, opacities, cores = [], [], [], [], []
    for p in PRESSURES:
        pv = _at(p)
        ratios.append(pv.pressure_ratio)
        lens.append(pv.length_m)
        angles.append(pv.half_angle_deg)
        opacities.append(pv.opacity)
        cores.append(pv.core_brightness)
        assert pv.visible and pv.finite_ok(), p
    # pressure ratio rises as ambient pressure drops
    assert all(b > a for a, b in zip(ratios, ratios[1:]))
    # length and half-angle grow with pressure ratio, strictly until the clamps saturate
    # (the last two cases, 10 Pa and hard vacuum, both hit the RATIO_MAX clamp)
    assert all(b > a for a, b in zip(lens[:8], lens[1:8])), lens
    assert all(b >= a for a, b in zip(lens, lens[1:])), lens
    assert all(b > a for a, b in zip(angles[:8], angles[1:8])), angles
    assert all(b >= a for a, b in zip(angles, angles[1:])), angles
    # opacity and core brightness fade with pressure ratio (never negative)
    assert all(b <= a + 1e-9 for a, b in zip(opacities, opacities[1:])), opacities
    assert all(b <= a + 1e-9 for a, b in zip(cores, cores[1:])), cores
    assert min(opacities) >= 0.0 and max(opacities) <= 0.95
    # smoke only exists low down
    assert _at(101_325.0).smoke > 0.0 and _at(20_000.0).smoke == pytest.approx(0.0, abs=1e-9)
    assert _at(0.0).smoke == 0.0


def test_no_nan_across_sweep_of_pressures_throttles_and_propellants():
    for ambient in PRESSURES + (-5.0,):
        for throttle in (0.0, 0.01, 0.3, 0.7, 1.0):
            for kind in ("kerolox", "methalox", "hydrolox", "solid", "nonsense"):
                for env in (0.0, 0.25, 1.0):
                    for active in (True, False):
                        pv = compute_plume(
                            propellant_kind=kind,
                            throttle=throttle,
                            exit_pressure_pa=72_000.0,
                            ambient_pressure_pa=ambient,
                            exit_radius_m=0.17,
                            thrust_n=120_820.0,
                            active=active,
                            chamber_pressure_pa=3_000_000.0,
                            area_ratio=8.0,
                            envelope=env,
                        )
                        assert pv.finite_ok()
                        d = pv.to_dict()
                        json.loads(json.dumps(d))  # no NaN / inf leaking into JSON
                        assert 0.0 <= pv.opacity <= 1.0
                        assert 0.0 <= pv.core_brightness <= 1.0
                        assert pv.length_m >= 0.0 and pv.exit_radius_m > 0.0


def test_small_ambient_change_never_jumps():
    # walk the pressure ratio r = p_e / p_a from 0.72 (just below design) to 9.0 in uniform
    # log steps (≈5 % ambient change per step): every visual parameter must move smoothly
    prev = _at(72_000.0 / 0.72)
    for i in range(1, 51):
        ratio = 0.72 * (9.0 / 0.72) ** (i / 50.0)
        cur = _at(72_000.0 / ratio)
        assert abs(cur.length_m - prev.length_m) < 0.25, (ratio, cur.length_m, prev.length_m)
        assert abs(cur.half_angle_deg - prev.half_angle_deg) < 1.0, ratio
        assert abs(cur.opacity - prev.opacity) < 0.05, ratio
        prev = cur


# ---------------------------------------------------------------------- off / throttle / envelope
def test_engine_off_or_zero_throttle_is_invisible():
    assert not _at(101_325.0, active=False).visible
    assert not _at(101_325.0, throttle=0.0).visible
    assert not _at(101_325.0, thrust_n=0.0).visible
    assert not _at(101_325.0, envelope=0.0).visible
    assert not _at(101_325.0, throttle=0.0).visible


def test_throttle_scales_length_opacity_brightness():
    full = _at(101_325.0, throttle=1.0)
    half = _at(101_325.0, throttle=0.5)
    assert half.visible and half.regime == full.regime
    assert half.pressure_ratio == pytest.approx(full.pressure_ratio)
    assert half.length_m < full.length_m and half.length_m > 0.5 * full.length_m
    assert half.opacity < full.opacity
    assert half.core_brightness < full.core_brightness
    assert half.smoke <= full.smoke


def test_envelope_scales_visuals_without_changing_ratio():
    full = _at(101_325.0, envelope=1.0)
    quarter = _at(101_325.0, envelope=0.25)
    assert quarter.visible and quarter.pressure_ratio == pytest.approx(full.pressure_ratio)
    assert quarter.opacity < full.opacity and quarter.core_brightness < full.core_brightness
    assert quarter.length_m < full.length_m


def test_exit_pressure_fallback_when_core_reports_zero():
    # freshly ignited engines may report exit_pressure_pa = 0: fall back to chamber/area-ratio
    pv = _at(101_325.0, exit_pressure_pa=0.0, chamber_pressure_pa=3_000_000.0, area_ratio=8.0)
    assert pv.visible and pv.finite_ok()
    assert pv.pressure_ratio > 0.0 and pv.regime in ("overexpanded", "design", "underexpanded")
    # no chamber data at all still yields a sane finite plume (documented 1000 Pa fallback)
    pv2 = _at(101_325.0, exit_pressure_pa=0.0, chamber_pressure_pa=0.0, area_ratio=0.0)
    assert pv2.visible and pv2.finite_ok() and pv2.regime == "overexpanded"


# ---------------------------------------------------------------------- shock diamonds
def test_diamonds_only_in_overexpanded_plume_and_inside_plume_length():
    over = _at(101_325.0)
    assert len(over.shock_diamonds) >= 1
    prev_x = 0.0
    for d in over.shock_diamonds:
        assert d["x"] > prev_x
        assert d["x"] <= over.length_m * 0.8 + 1e-9
        assert 0.0 < d["intensity"] <= 1.0
        assert d["r"] > 0.0 and d["length"] > 0.0
        prev_x = d["x"]
    # intensities decay downstream
    ints = [d["intensity"] for d in over.shock_diamonds]
    assert all(b < a for a, b in zip(ints, ints[1:]))
    assert len(_at(72_000.0).shock_diamonds) == 0
    assert len(_at(5_000.0).shock_diamonds) == 0
    assert len(_at(0.0).shock_diamonds) == 0
    # vacuum/high altitude palette has fewer or equal diamonds than sea level
    assert len(_at(300.0).shock_diamonds) == 0


# ---------------------------------------------------------------------- palettes / propellants
def test_palettes_distinguish_propellants_and_fall_back_to_kerolox():
    seen = set()
    for kind in ("kerolox", "methalox", "hydrolox"):
        pv = _at(101_325.0, propellant_kind=kind)
        for attr in ("core_color", "mid_color", "outer_color"):
            assert HEX.match(getattr(pv, attr)), (kind, attr)
        seen.add((pv.core_color, pv.mid_color, pv.outer_color))
    assert len(seen) == 3
    assert _at(101_325.0, propellant_kind="lH2").propellant == "hydrolox"
    assert _at(101_325.0, propellant_kind="rp1_lox").propellant == "kerolox"
    assert _at(101_325.0, propellant_kind="unknown-prop").propellant == "kerolox"
    # hydrolox is deliberately more transparent than kerolox at the same condition
    assert _at(101_325.0, propellant_kind="hydrolox").opacity < _at(101_325.0, propellant_kind="kerolox").opacity
    assert palette_for("LH2") == palette_for("hydrolox")


def test_radius_profile_and_to_dict_are_self_consistent():
    pv = _at(5_000.0)
    d = pv.to_dict()
    assert set(d) >= {"visible", "regime", "pressureRatio", "length", "halfAngle", "opacity", "diamonds", "profile", "smoke", "outerColor", "midColor", "coreColor"}
    prof = d["profile"]
    assert len(prof) == 13
    assert prof[0]["s"] == 0.0 and prof[-1]["s"] == pytest.approx(1.0)
    assert prof[0]["r"] == pytest.approx(pv.exit_radius_m, rel=1e-3)
    for row in prof:
        assert math.isfinite(row["r"]) and row["r"] >= 0.0 and math.isfinite(row["x"])
    # underexpanded profile radius grows toward the tail then tapers only at the very end
    assert max(r["r"] for r in prof) > pv.exit_radius_m * 1.5
    assert "overexpanded" in summarize(_at(101_325.0))
    assert "underexpanded" in summarize(pv)


def test_plume_from_engine_adapter_matches_core_engine_entry():
    engine = {
        "uid": 3,
        "active": True,
        "throttle": 1.0,
        "thrust_n": 120_820.0,
        "exit_pressure_pa": 72_000.0,
        "ambient_pressure_pa": 101_325.0,
        "exit_radius_m": 0.17,
        "propellant_kind": "kerolox",
        "chamber_pressure_pa": 3_000_000.0,
        "area_ratio": 8.0,
    }
    pv = plume_from_engine(engine, envelope=1.0)
    direct = compute_plume(
        propellant_kind="kerolox",
        throttle=1.0,
        exit_pressure_pa=72_000.0,
        ambient_pressure_pa=101_325.0,
        exit_radius_m=0.17,
        thrust_n=120_820.0,
        active=True,
        chamber_pressure_pa=3_000_000.0,
        area_ratio=8.0,
        envelope=1.0,
    )
    assert pv.to_dict() == direct.to_dict()
    # inactive engine entry → invisible
    off = dict(engine, active=False)
    assert not plume_from_engine(off).visible
    assert not plume_from_engine({}).visible  # type: ignore[arg-type]  # non-mapping handled below
    assert not plume_from_engine("not a mapping").visible  # type: ignore[arg-type]


def test_step_envelope_attack_and_release():
    env = 0.0
    for _ in range(30):
        env = step_envelope(env, 1.0, 1 / 60.0, attack_s=0.25, release_s=0.32)
    assert 0.9 < env <= 1.0
    assert step_envelope(1.0, 1.0, 1 / 60.0) == 1.0
    assert step_envelope(0.5, 1.0, 0.0) == 0.5  # zero dt: unchanged
    trace = []
    env = 1.0
    for _ in range(40):
        env = step_envelope(env, 0.0, 1 / 60.0, release_s=0.32)
        trace.append(env)
    assert all(b <= a for a, b in zip(trace, trace[1:]))
    assert trace[-1] == pytest.approx(0.0, abs=1e-6)
    assert 0.0 <= trace[0] < 1.0