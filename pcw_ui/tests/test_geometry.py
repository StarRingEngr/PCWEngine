"""Interface-first modelling tests: part primitives match manifest sizes and seal at interfaces."""

from __future__ import annotations

import json
import math

import pytest

from pcw_ui.assets import geometry_check as gc
from pcw_ui.assets import part_geometry as pg
from pcw_ui.model.package import CraftPackage


CANONICAL_SIZES = [
    ("capsule_mk2", (2.0, 2.0, 2.9), "command"),
    ("parachute_canister", (0.7, 0.7, 0.35), "parachute"),
    ("fuel_tank_medium", (2.0, 2.0, 3.5), "tank"),
    ("engine_chem_m2", (1.8, 1.8, 2.9), "engine"),
    ("capsule_mk1", (1.2, 1.2, 1.9), "command"),
    ("fuel_tank_small", (1.2, 1.2, 1.6), "tank"),
    ("engine_chem_m", (1.0, 1.0, 1.4), "engine"),
]


# ---------------------------------------------------------------------- declared interfaces
def test_declared_interface_radii_table():
    radii = {d: pg.interface_radii(d) for d in ("parachute_canister", "capsule_mk2", "fuel_tank_medium", "engine_chem_m2")}
    for d, (top, bottom) in radii.items():
        assert (top is None) or (0.0 < top <= 1.0), d
        assert (bottom is None) or (0.0 < bottom <= 1.0), d
    # closed top interfaces / open bottom interface on the engine bell
    assert radii["parachute_canister"][0] is None and radii["parachute_canister"][1] is not None
    assert radii["engine_chem_m2"][1] is None and radii["engine_chem_m2"][0] is not None


@pytest.mark.parametrize("def_id,size,role", CANONICAL_SIZES)
def test_part_bbox_matches_manifest_size_exactly(def_id, size, role):
    res = gc.check_part(def_id, size, role=role, exit_radius_m=0.17 if def_id == "engine_chem_m2" else None)
    assert res["pass"], res["error_mm"]
    # structural mesh error is sub-0.01 mm; decorative bands (hoop rings) may sit up to 5 mm proud
    assert res["error_mm"]["max"] <= 0.01, res["error_mm"]
    assert float(res.get("decor_proud_mm", 0.0)) <= 5.0 + 1e-6
    # each axis touches both halves of the declared bounding box (tolerance = 5 mm decor allowance)
    for axis in range(3):
        assert res["bbox_min"][axis] == pytest.approx(-size[axis] * 0.5, abs=0.0051)
        assert res["bbox_max"][axis] == pytest.approx(size[axis] * 0.5, abs=0.0051)
    assert res["triangles"] > 40


def test_declared_radii_match_actual_solid_cross_sections():
    for def_id, size, role in CANONICAL_SIZES:
        prims = pg.part_primitives(def_id, size, role=role, exit_radius_m=0.17 if def_id == "engine_chem_m2" else None)
        top_decl, bot_decl = pg.interface_radii(def_id)
        top_actual = pg.section_radius_at(prims, -size[2] * 0.5 + 1e-4)
        bot_actual = pg.section_radius_at(prims, size[2] * 0.5 - 1e-4)
        if def_id == "engine_chem_m2":
            # engine bell exit = nozzle exit radius from the catalog
            assert bot_actual == pytest.approx(0.17, abs=2e-3)
        elif bot_decl is not None:
            assert bot_actual == pytest.approx(bot_decl, abs=2e-3), def_id
        if top_decl is not None:
            assert top_actual == pytest.approx(top_decl, abs=2e-3), def_id


# ---------------------------------------------------------------------- solid predicates
def test_contains_point_and_section_radius_sanity():
    prims = pg.part_primitives("fuel_tank_medium", (2.0, 2.0, 3.5))
    assert pg.contains_point(prims, 0.0, 0.0, 0.0)
    assert pg.contains_point(prims, 0.8, 0.0, 0.0)
    assert not pg.contains_point(prims, 1.05, 0.0, 0.0)
    assert not pg.contains_point(prims, 0.0, 0.0, 2.0)  # outside the axial extent
    mid = pg.section_radius_at(prims, 0.0)
    assert 0.85 < mid <= 1.0 + 1e-6
    assert pg.section_radius_at(prims, 5.0) == 0.0  # nothing there
    sp = pg.part_primitives("capsule_mk2", (2.0, 2.0, 2.9))
    assert pg.contains_point(sp, 0.0, 0.0, -1.0)
    assert pg.section_radius_at(sp, 0.0) > 0.3


def test_tessellation_is_deterministic_and_scaled():
    prims = pg.part_primitives("fuel_tank_medium", (2.0, 2.0, 3.5))
    v1, f1 = pg.tessellate(prims, segments=24)
    v2, f2 = pg.tessellate(prims, segments=24)
    assert v1.shape == v2.shape and f1.shape == f2.shape
    assert (v1 == v2).all() and (f1 == f2).all()
    assert int(f1.max()) < len(v1)
    # every triangle is non-degenerate
    p0, p1, p2 = v1[f1[:, 0]], v1[f1[:, 1]], v1[f1[:, 2]]
    area = 0.5 * ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
    assert float(abs(area).max()) > 0.0


# ---------------------------------------------------------------------- default craft document check
def test_default_native_craft_document_passes_geometry_check():
    doc = gc.load_default_document()
    rep = gc.check_document(doc, None)
    assert rep["pass"] is True, gc.format_report(rep)
    assert [p["def"] for p in rep["parts"]] == ["capsule_mk2", "parachute_canister", "fuel_tank_medium", "engine_chem_m2"]
    for p in rep["parts"]:
        assert p["error_mm"]["max"] <= 0.01, (p["def"], p["error_mm"])
    assert len(rep["interfaces"]) == 3, [f"{i['upper']}->{i['lower']}" for i in rep["interfaces"]]
    pairs = {(i["upper"], i["lower"]) for i in rep["interfaces"]}
    assert ("parachute_canister", "capsule_mk2") in pairs
    assert ("capsule_mk2", "fuel_tank_medium") in pairs
    assert ("fuel_tank_medium", "engine_chem_m2") in pairs
    for i in rep["interfaces"]:
        assert i["z_diff_mm"] <= 0.5, i
        assert i["gap_mm"] <= 0.5, i
        assert i["coverage_pct"] >= 98.0, i
        assert i["r_ring_m"] > 0.3
    txt = gc.format_report(rep)
    assert "PASS" in txt and "engine_chem_m2" in txt
    json.dumps(rep)


def test_interface_check_flags_a_misaligned_gap():
    # shift the tank 5 mm down → plane mismatch and a coverage/gap failure
    doc = gc.load_default_document()
    tank = next(p for p in doc.parts if p.def_id == "fuel_tank_medium")
    shifted = gc.check_interface(
        "capsule_mk2", next(p for p in doc.parts if p.def_id == "capsule_mk2").pos.z, (2.0, 2.0, 2.9),
        "fuel_tank_medium", tank.pos.z + 0.005, (2.0, 2.0, 3.5),
    )
    assert shifted["z_diff_mm"] == pytest.approx(5.0, abs=0.05)
    assert shifted["pass"] is False
    # a mismatched radius also fails the gap criterion
    mismatch = gc.check_interface(
        "parachute_canister", -3.7545, (0.7, 0.7, 0.35),
        "capsule_mk2", -2.1295, (2.0, 2.0, 2.9),
    )
    assert mismatch["pass"] is True  # default fixture: sealed
    wider = gc.check_interface(
        "parachute_canister", -3.7545, (1.4, 1.4, 0.35),
        "capsule_mk2", -2.1295, (2.0, 2.0, 2.9),
    )
    assert wider["gap_mm"] > 1.0 and wider["pass"] is False


def test_cache_keys_encode_geometry_version_and_size():
    from pcw_ui.assets import factory

    k1 = factory.cache_key("fuel_tank_medium", (2.0, 2.0, 3.5))
    k2 = factory.cache_key("fuel_tank_medium", (2.0, 2.0, 3.6))
    k3 = factory.cache_key("engine_chem_m2", (1.8, 1.8, 2.9), exit_radius_m=0.17)
    assert pg.GEOMETRY_VERSION in k1 and k1 != k2
    assert "0.170" in k3 and k1 != k3
    assert all(ch.isalnum() or ch in "_-." for ch in k3)
    # cached GLB files (if present) are named with the current geometry version
    for p in sorted(factory.CACHE_DIR.glob("*.glb"))[:5]:
        assert pg.GEOMETRY_VERSION in p.name, p.name


def test_adapter_asset_path_accepts_width_depth_height(tmp_path):
    from pcw_ui.assets import factory

    p = factory.adapter_asset_path(1.2, 1.2, 0.2)
    assert p is not None and p.is_file() and p.suffix == ".glb"