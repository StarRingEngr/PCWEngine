"""Schema, fixture contract and offline summary tests for ``pcw.craft/1``."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from pcwformats import (
    PCW_CRAFT_FORMAT,
    PcwFormatError,
    inspect_package,
    load_craft,
    load_package,
    validate,
    validate_package,
    write_package,
)
from pcwformats.schema import summarize_package


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_fixture_package_is_valid_and_has_contract_shape(fixture_craft_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    assert validate_package(pkg) == []
    assert pkg["format"] == PCW_CRAFT_FORMAT
    craft = pkg["craft"]
    assert craft["source"]["kind"] == "jno-xml"
    assert craft["source"]["adapter"] == "jno-xml@1"
    assert craft["source"]["file"] == "__new__.xml"
    assert craft["source"]["version"] == 14
    assert craft["entity_id"] == 1
    assert craft["axes"] == "pcw_body_z_down"
    assert craft["units"] == "m,kg,s"
    assert len(craft["parts"]) == 5
    assert [p["def"] for p in craft["parts"]] == [
        "capsule_mk2",
        "parachute_canister",
        "fuel_tank_medium",
        "engine_chem_m2",
        "crew_member",
    ]
    assert [p["uid"] for p in craft["parts"]] == [0, 1, 2, 3, 4]
    assert [p["role"] for p in craft["parts"]] == ["command", "parachute", "tank", "engine", "crew"]
    assert [p["parent"] for p in craft["parts"]] == [None, 0, 0, 2, 0]
    assert [p["render"] for p in craft["parts"]] == [True, True, True, True, False]
    assert [p["crew"] for p in craft["parts"]] == [0, 0, 0, 0, 1]
    # Only the crew member is render=false.
    assert [p["def"] for p in craft["parts"] if not p["render"]] == ["crew_member"]
    for part in craft["parts"]:
        assert set(part["source_ref"]) == {"part_id", "part_type"}
        assert isinstance(part["source_ref"]["part_id"], str)
        assert isinstance(part["source_ref"]["part_type"], str)
        assert len(part["rot"]) == 4
        assert abs(sum(c * c for c in part["rot"]) - 1.0) < 1e-6
    # source_meta keeps provenance + raw pass-through, but core never reads it.
    meta = craft["source_meta"]
    assert meta["adapter"] == "jno-xml@1"
    assert meta["source_file"] == "__new__.xml"
    assert len(meta["raw_xml"]) > 1000
    assert len(meta["import_fingerprint"]) == 64
    assert len(meta["bodies"]) == 3
    assert craft["warnings"]


def test_fixture_scenario_alignment(fixture_craft_path: Path, fixture_scenario_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    craft = pkg["craft"]
    scenario = pkg["scenario"]
    exported = _load(fixture_scenario_path)
    assert scenario == exported
    assert scenario["name"] == "new_benchmark"
    assert scenario["dt_core"] == 0.05
    assert scenario["commands"] == []
    earth = [f for f in scenario["frames"] if f["name"] == "Earth"][0]
    assert earth["radius"] == 6371000.0
    assert earth["mu"] == 398600441800000.0
    ent = scenario["entities"][0]
    assert ent["kind"] == "vessel"
    assert ent["frame"] == "Earth"
    assert len(ent["parts"]) == len(craft["parts"])
    assert abs(float(ent["tags"]["contact_radius"]) - craft["contact_radius_m"]) < 1e-6
    # Entity sits on the launch pad surface: R_earth + contact_radius along +X.
    assert ent["pos"]["x"] == pytest.approx(6371000.0 + craft["contact_radius_m"], abs=1e-6)
    assert ent["pos"]["y"] == 0.0 and ent["pos"]["z"] == 0.0
    assert ent["attitude"] == pytest.approx(
        {"w": 0.7071067811865476, "x": 0.0, "y": -0.7071067811865476, "z": 0.0}
    )
    for i, (cp, sp) in enumerate(zip(craft["parts"], ent["parts"])):
        assert sp["def"] == cp["def"]
        assert sp["parent"] == cp["parent"]
        assert sp["fill"] == pytest.approx(cp["fill"])
        assert set(sp["pos"]) == {"x", "y", "z"}
        assert "overrides" not in sp  # v2: native PartDef owns all physical parameters
        assert sp["pos"] == {"x": cp["pos"][0], "y": cp["pos"][1], "z": cp["pos"][2]}
    assert ent["stage_plan"] == craft["stage_plan"]
    assert [a["type"] for a in ent["stage_plan"][0]["actions"]] == ["ignite_engines"]
    assert [a["type"] for a in ent["stage_plan"][1]["actions"]] == [
        "shutdown_engines",
        "deploy_parachute",
    ]
    assert "native PCW PartDef" in craft["source_meta"]["parameter_source"]
    assert craft["source_meta"]["xml_mass_ignored"] is True
    assert earth["rotation_rate"] == 0.0


def test_fixture_mass_and_performance_summary(fixture_craft_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    s = inspect_package(pkg)
    assert s["validation_errors"] == []
    assert s["part_count"] == 5
    assert s["wet_mass_kg"] == pytest.approx(8475.0, abs=1e-6)
    assert s["dry_mass_kg"] == pytest.approx(2075.0, abs=1e-6)
    assert s["propellant_kg"] == pytest.approx(6400.0, abs=1e-6)
    assert s["propellant_capacity_kg"] == pytest.approx(6400.0, abs=1e-6)
    assert s["engine_count"] == 1
    assert s["total_thrust_vac_n"] == pytest.approx(130000.0, abs=1e-6)
    assert s["total_thrust_sl_n"] == pytest.approx(120800.497794, abs=1e-3)
    assert s["isp_vac_s"] == pytest.approx(290.0, abs=1e-6)
    assert s["isp_sl_s"] == pytest.approx(269.4780335, abs=1e-4)
    assert s["twr_sea_level"] == pytest.approx(1.45347759, abs=1e-4)
    assert s["delta_v_vac_m_s"] == pytest.approx(4001.861005, abs=1e-2)
    # v2 acceptance targets: wet ~8.5 t, vac thrust ~130 kN, sea-level TWR in 1.4-1.6.
    assert s["wet_mass_kg"] >= 8400.0
    assert s["total_thrust_vac_n"] >= 120000.0
    assert 1.4 <= s["twr_sea_level"] <= 1.6
    assert s["contact_radius_m"] == pytest.approx(4.864469027, abs=1e-6)
    assert s["stage_plan"][0]["actions"][0]["type"] == "ignite_engines"
    assert s["stage_plan_warnings"] == []


def test_offline_summary_matches_manifest(fixture_craft_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    summary = summarize_package(pkg)
    parts = pkg["craft"]["parts"]
    assert summary["part_count"] == len(parts)
    assert summary["warnings_count"] == len(pkg["craft"]["warnings"])
    assert summary["scenario_name"] == pkg["scenario"]["name"]
    assert [p["def"] for p in summary["parts"]] == [p["def"] for p in parts]


def test_load_craft_auto_detects_xml_and_json(fixture_jno_xml: Path, fixture_craft_path: Path) -> None:
    from_json = load_craft(fixture_craft_path)
    from_xml = load_craft(fixture_jno_xml)
    assert from_json["format"] == PCW_CRAFT_FORMAT
    assert from_xml["format"] == PCW_CRAFT_FORMAT
    assert [p["def"] for p in from_xml["craft"]["parts"]] == [p["def"] for p in from_json["craft"]["parts"]]
    assert from_xml["craft"]["source"]["kind"] == "jno-xml"


def test_write_package_and_validate_errors(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    out = tmp_path / "nested" / "copy.pcwcraft.json"
    write_package(pkg, out)
    assert load_package(out) == pkg

    bad = copy.deepcopy(pkg)
    bad["format"] = "pcw.craft/2"
    bad["craft"]["parts"][1]["uid"] = 0  # duplicate uid (v3 allows non-index uids, not duplicates)
    bad["craft"]["parts"][1]["parent"] = -1
    bad["craft"]["parts"][0]["rot"] = [2.0, 0.0, 0.0, 0.0]
    bad["scenario"]["entities"][0]["tags"]["contact_radius"] = "99"
    errors = validate_package(bad)
    joined = "\n".join(errors)
    assert "format must be" in joined
    assert "duplicate" in joined
    assert "parent must be null or a non-negative part uid" in joined
    assert "quaternion must be normalized" in joined
    assert "contact_radius must match" in joined
    with pytest.raises(PcwFormatError):
        validate(bad)


def test_validate_rejects_bounds_and_fill_mismatch(fixture_craft_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    pkg["craft"]["bounds_max"][0] += 1.0
    pkg["scenario"]["entities"][0]["parts"][0]["fill"] = 0.5
    errors = validate_package(pkg)
    assert any("bounds_max.x" in e for e in errors)
    assert any("fill must match" in e for e in errors)


def test_validate_rejects_missing_or_malformed_package(fixture_craft_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    assert validate_package([]) == ["package must be a JSON object"]
    no_parts = copy.deepcopy(pkg)
    no_parts["craft"]["parts"] = []
    assert any("craft.parts must be a non-empty array" in e for e in validate_package(no_parts))
    no_entity = copy.deepcopy(pkg)
    no_entity["scenario"]["entities"] = []
    assert any("scenario.entities must be a non-empty array" in e for e in validate_package(no_entity))
    pkg["craft"]["contact_radius_m"] = -1.0
    assert any("contact_radius_m" in e for e in validate_package(pkg))

def test_v4_mvp_fixture_schema_and_offline_summary() -> None:
    repo = Path(__file__).resolve().parents[3]
    pkg = load_package(repo / "fixtures" / "crafts" / "mvp_v4.pcwcraft.json")
    assert validate_package(pkg) == []
    craft = pkg["craft"]
    assert craft["coordinate_system"] == "craft_local"
    assert craft["source"]["kind"] == "native"
    assert [p["def"] for p in craft["parts"]] == [
        "ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid",
    ]
    assert [p["kind"] for p in craft["parts"]] == ["controller", "tank", "engine"]
    assert all(p["mvp_visible"] is True for p in craft["parts"])
    assert all("position_local_m" in p for p in craft["parts"])
    assert craft["parts"][1]["position_local_m"] == pytest.approx([0.0, -3.2, 0.0])
    assert craft["parts"][2]["position_local_m"] == pytest.approx([0.0, -5.715, 0.0])
    assert all(c["kind"] == "stack" for c in craft["connections"])
    s = summarize_package(pkg)
    assert s["dry_mass_kg"] == pytest.approx(1660.637999215659, abs=1e-6)
    assert s["propellant_capacity_kg"] == pytest.approx(11080.979168866575, abs=1e-6)
    assert s["wet_mass_kg"] == pytest.approx(12741.617168082234, abs=1e-6)
    assert s["engine_count"] == 1
    assert s["total_thrust_vac_n"] == pytest.approx(187574.138874278, abs=1e-3)
    assert s["isp_vac_s"] == pytest.approx(309.497329142559, abs=1e-3)
    assert s["delta_v_vac_m_s"] == pytest.approx(6184.602586499453, abs=1e-2)
    # Mutating a v4 geometry field invalidates validation when malformed.
    bad = copy.deepcopy(pkg)
    bad["craft"]["parts"][1]["position_local_m"] = [0.0, "x", 0.0]
    assert any("position_local_m" in e for e in validate_package(bad))
