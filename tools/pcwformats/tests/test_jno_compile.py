"""JNO XML -> native ``pcw.craft/1`` compilation tests, rotations and edge cases."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from pcwformats import PcwFormatError, compile_jno_xml, validate_package
from pcwformats.jno import mapping
from pcwformats.jno.compiler import (
    euler_deg_to_quat_jno,
    map_jno_position,
    quat_jno_to_pcw,
    quat_pcw_to_quat_jno,
    rotation_to_quat_pcw,
)
from pcwformats.jno.parser import JnoParseError, parse_xml_text


def _synthetic_xml(parts: str, connections: str = "", bodies: str = "", root_attrs: str = "") -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Craft name="Synthetic" xmlVersion="15" initialBoundsMin="-1,-4,-1" initialBoundsMax="1,1,1" {root_attrs}>
  <Assembly>
    <Parts>
{parts}
    </Parts>
    <Connections>
{connections}
    </Connections>
    <Bodies>
{bodies}
    </Bodies>
    <Collisions height="1" />
  </Assembly>
</Craft>
"""


def test_compile_fixture_is_deterministic_and_matches_checked_in_package(
    fixture_jno_xml: Path, fixture_craft_path: Path
) -> None:
    compiled = compile_jno_xml(fixture_jno_xml)
    checked_in = json.loads(fixture_craft_path.read_text(encoding="utf-8"))
    assert compiled == checked_in
    assert validate_package(compiled) == []
    # A second compile yields the identical fingerprint (no random/time-dependent fields).
    again = compile_jno_xml(fixture_jno_xml)
    assert again["craft"]["source_meta"]["import_fingerprint"] == compiled["craft"]["source_meta"]["import_fingerprint"]


def test_fixture_geometry_stack_contact_radius_and_mass_budget(fixture_jno_xml: Path) -> None:
    pkg = compile_jno_xml(fixture_jno_xml)
    craft = pkg["craft"]
    parts = craft["parts"]
    by_def = {p["def"]: p for p in parts}
    # Body +Z points down: larger z = physically lower. Pod on top, engine at bottom.
    z_pod = by_def["capsule_mk2"]["pos"][2]
    z_tank = by_def["fuel_tank_medium"]["pos"][2]
    z_engine = by_def["engine_chem_m2"]["pos"][2]
    z_chute = by_def["parachute_canister"]["pos"][2]
    assert z_chute < z_pod < z_tank < z_engine
    # Boxes are contiguous along the stack axis and all centred on the axis.
    for a, b in [
        (by_def["capsule_mk2"], by_def["fuel_tank_medium"]),
        (by_def["fuel_tank_medium"], by_def["engine_chem_m2"]),
        (by_def["parachute_canister"], by_def["capsule_mk2"]),
    ]:
        assert a["pos"][2] + a["size"][2] / 2 == pytest.approx(b["pos"][2] - b["size"][2] / 2, abs=1e-6)
    for p in parts:
        assert p["pos"][0] == 0.0 and p["pos"][1] == 0.0
    # contact radius = lowest visual z - COM z
    lowest = max(p["pos"][2] + p["size"][2] / 2 for p in parts if p["render"])
    assert craft["contact_radius_m"] == pytest.approx(lowest - craft["com"][2], abs=1e-6)
    assert craft["bounds_max"][2] == pytest.approx(lowest, abs=1e-6)
    # Y bounds: radius 1.0 boxes.
    assert craft["bounds_min"][0] == pytest.approx(-1.0)
    assert craft["bounds_max"][0] == pytest.approx(1.0)
    # v2: external XML supplies topology / positions / visual boxes / fill only. Native PartDef
    # parameters own mass, thrust, Isp, nozzle and parachute specs; scenario parts carry no overrides.
    sp = pkg["scenario"]["entities"][0]["parts"]
    assert all("overrides" not in x for x in sp)
    assert craft["stage_plan"] == [
        {
            "index": 0,
            "name": "第一级",
            "actions": [
                {"type": "ignite_engines", "parts": [3], "label": "点火 主发动机"},
            ],
        },
        {
            "index": 1,
            "name": "第二级",
            "actions": [
                {"type": "shutdown_engines", "parts": [3], "label": "关机 主发动机"},
                {"type": "deploy_parachute", "parts": [1], "label": "展开降落伞"},
            ],
        },
    ]
    assert pkg["scenario"]["entities"][0]["stage_plan"] == craft["stage_plan"]
    assert [x["fill"] for x in sp] == [1.0, 0.0, 1.0, 0.0, 0.0]
    # Warnings cover every known degradation (v2 set).
    codes = {w.split(":", 1)[0] for w in craft["warnings"]}
    assert {
        "multi_body_merged",
        "crew_member_passive",
        "external_xml_bridge",
        "stage_plan_generated",
    } <= codes
    assert "staging_not_simulated" not in codes
    assert "engine_performance_estimated" not in codes
    meta = craft["source_meta"]
    assert "native PCW PartDef" in meta["parameter_source"]
    assert meta["xml_mass_ignored"] is True
    assert meta["stage_plan_generated"] is True
    # Native dry mass (950+420+560+65+80 = 2075 kg) lives in pcw-core PartCatalog; the bridge keeps
    # geometry/COM self-consistent with native masses (2075 kg dry).
    assert craft["contact_radius_m"] == pytest.approx(4.864469027, abs=1e-6)
    assert craft["com"][2] == pytest.approx(0.855992973, abs=1e-6)


def test_coordinate_map_is_proper_rotation_without_mirror() -> None:
    assert map_jno_position((1.0, 2.0, 3.0)) == (1.0, 3.0, -2.0)
    # Images of the JNO basis vectors under the map.
    ex = map_jno_position((1.0, 0.0, 0.0))
    ey = map_jno_position((0.0, 1.0, 0.0))
    ez = map_jno_position((0.0, 0.0, 1.0))
    # Right-handed: ex x ey == ez (a mirror would flip the sign).
    cross = (
        ex[1] * ey[2] - ex[2] * ey[1],
        ex[2] * ey[0] - ex[0] * ey[2],
        ex[0] * ey[1] - ex[1] * ey[0],
    )
    assert cross == ez
    assert ex == (1.0, 0.0, 0.0)
    assert ey == (0.0, 0.0, -1.0)
    assert ez == (0.0, 1.0, 0.0)


def test_euler_to_quaternion_mapping_nonzero_rotations() -> None:
    # Zero rotation is identity.
    assert rotation_to_quat_pcw((0.0, 0.0, 0.0)) == [1.0, 0.0, 0.0, 0.0]
    # Rotations about the X axis commute with the -90 deg basis change (X maps to X), so a
    # JNO +90 deg rotation about X stays +90 deg about X in PCW axes.
    assert rotation_to_quat_pcw((90.0, 0.0, 0.0)) == pytest.approx(
        [math.sqrt(0.5), math.sqrt(0.5), 0.0, 0.0], abs=1e-9
    )
    # JNO +90 deg about Y maps to -Z in PCW axes: q = [cos45, 0, 0, -sin45].
    q = rotation_to_quat_pcw((0.0, 90.0, 0.0))
    assert q == pytest.approx([math.sqrt(0.5), 0.0, 0.0, -math.sqrt(0.5)], abs=1e-9)
    # 360-degree multiples count as identity for warning purposes.
    from pcwformats.jno.compiler import is_identity_rotation

    assert is_identity_rotation((360.0, 0.0, -720.0))
    assert not is_identity_rotation((10.0, 0.0, 0.0))
    # Round-trip JNO <-> PCW quaternions preserves orientation (up to sign).
    for euler in [(30.0, -45.0, 60.0), (0.0, 120.0, 15.0), (-170.0, 5.0, 90.0)]:
        qj = euler_deg_to_quat_jno(euler)
        qp = quat_jno_to_pcw(qj)
        assert abs(sum(c * c for c in qp) - 1.0) < 1e-9
        back = quat_pcw_to_quat_jno(qp)
        dot = abs(sum(a * b for a, b in zip(qj, back)))
        assert dot == pytest.approx(1.0, abs=1e-6)


def test_synthetic_non_benchmark_craft_preserves_rotation_and_position() -> None:
    xml = _synthetic_xml(
        parts="""      <Part id="0" partType="CommandPod1" position="1,2,3" rotation="0,90,0" rootPart="true">
        <ScalablePod mass="5" />
      </Part>
      <Part id="1" partType="Fuselage1" position="1,0,3" rotation="0,0,0">
        <Fuselage topScale="0.5,0.5" bottomScale="0.5,0.5" offset="0,1,0" version="3" />
        <FuelTank capacity="1000" fuel="500" fuelType="LOX/LH2" />
      </Part>
      <Part id="2" partType="AlienGizmo" position="2,0,3" rotation="0,0,0" />""",
        connections="""      <Connection partA="1" partB="0" attachPointsA="0" attachPointsB="1" />
      <Connection partA="2" partB="1" attachPointsA="0" attachPointsB="1" />""",
        bodies="""      <Body id="1" partIds="0,1,2" mass="20" position="0,0,0" />""",
    )
    pkg = compile_jno_xml_text(xml, path="synthetic.xml")
    assert validate_package(pkg) == []
    craft = pkg["craft"]
    assert [p["def"] for p in craft["parts"]] == ["capsule_mk2", "fuel_tank_medium", "truss"]
    assert [p["parent"] for p in craft["parts"]] == [None, 0, 1]
    # Non-benchmark layout keeps mapped positions: (x, y, z) -> (x, z, -y).
    assert craft["parts"][0]["pos"] == pytest.approx([1.0, 3.0, -2.0])
    assert craft["parts"][1]["pos"] == pytest.approx([1.0, 3.0, 0.0])
    # Rotation 0,90,0 becomes PCW -Z 90-degree quaternion.
    assert craft["parts"][0]["rot"] == pytest.approx([math.sqrt(0.5), 0.0, 0.0, -math.sqrt(0.5)], abs=1e-9)
    assert craft["parts"][0]["source_ref"] == {"part_id": "0", "part_type": "CommandPod1"}
    # Unknown part becomes a passive placeholder with an explicit warning.
    assert craft["parts"][2]["role"] == "unknown"
    assert any(w.startswith("unsupported_part_type: AlienGizmo") for w in craft["warnings"])
    assert any(w.startswith("part_rotation_not_simulated:") for w in craft["warnings"])
    # Native defs own mass/capacity/engine parameters; XML bridge emits no per-part overrides.
    sp = pkg["scenario"]["entities"][0]["parts"]
    assert all("overrides" not in x for x in sp)
    assert sp[1]["fill"] == pytest.approx(0.5, abs=1e-9)
    assert craft["parts"][1]["fill"] == pytest.approx(0.5, abs=1e-9)
    # Non-engine craft has no engine overrides and no generated stage plan.
    assert "engine" not in sp[1]
    assert "stage_plan" not in craft or craft.get("stage_plan") is None


def test_synthetic_capsule_without_fuel_tank_gets_native_zero_capacity() -> None:
    xml = _synthetic_xml(
        parts="""      <Part id="0" partType="CommandPod4" position="0,0,0" rootPart="true" />""",
        bodies="""      <Body id="1" partIds="0" mass="10" />""",
    )
    pkg = compile_jno_xml_text(xml, path="pod_only.xml")
    part = pkg["scenario"]["entities"][0]["parts"][0]
    # External XML mass and capacity are ignored: native capsule has power only, no propellant.
    assert "overrides" not in part
    assert part["fill"] == 0.0
    assert pkg["craft"]["source_meta"]["xml_mass_ignored"] is True


def test_empty_craft_name_falls_back_to_file_stem() -> None:
    xml = _synthetic_xml(
        parts="""      <Part id="0" partType="CommandPod4" position="0,0,0" rootPart="true" />""",
        bodies="""      <Body id="1" partIds="0" mass="10" />""",
    )
    xml = xml.replace('<Craft name="Synthetic"', '<Craft name=""', 1)
    pkg = compile_jno_xml_text(xml, path="empty_name.xml")
    assert validate_package(pkg) == []
    assert pkg["craft"]["name"] == "empty_name"
    assert pkg["craft"]["label"] == "empty_name"


def test_topology_warnings_cycles_disconnected_missing_root_and_bad_refs() -> None:
    xml = _synthetic_xml(
        parts="""      <Part id="2" partType="CommandPod4" position="0,0,0" rootPart="true" />
      <Part id="1" partType="Fuselage1" position="0,1,0">
        <FuelTank capacity="100" fuel="100" />
      </Part>
      <Part id="9" partType="Fuselage1" position="5,0,0">
        <FuelTank capacity="100" fuel="100" />
      </Part>""",
        connections="""      <Connection partA="2" partB="1" attachPointsA="0" attachPointsB="0" />
      <Connection partA="1" partB="2" attachPointsA="0" attachPointsB="0" />
      <Connection partA="2" partB="99" attachPointsA="0" attachPointsB="0" />""",
        bodies="""      <Body id="1" partIds="2,1,99" mass="50" />
      <Body id="2" partIds="9" mass="10" />""",
    )
    pkg = compile_jno_xml_text(xml, path="topology.xml")
    assert validate_package(pkg) == []
    warnings = "\n".join(pkg["craft"]["warnings"])
    assert "connection_cycle_or_redundant_edge" in warnings
    assert "invalid_connection" in warnings
    assert "disconnected_component" in warnings
    assert "body_references_missing_part" in warnings
    assert "multi_body_merged" in warnings
    # Root 2 is uid 0, child 1, then disconnected 9 as own root.
    parts = pkg["craft"]["parts"]
    assert [p["uid"] for p in parts] == [0, 1, 2]
    assert [p["parent"] for p in parts] == [None, 0, None]
    assert len(pkg["craft"]["stages"]) >= 0


def test_missing_root_warning_and_empty_or_malformed_inputs() -> None:
    xml = _synthetic_xml(
        parts="""      <Part id="5" partType="CommandPod4" position="0,0,0" />
      <Part id="3" partType="Fuselage1" position="0,1,0" />""",
        connections="""      <Connection partA="5" partB="3" attachPointsA="0" attachPointsB="0" />""",
        bodies="""      <Body id="1" partIds="5,3" mass="10" />""",
    )
    pkg = compile_jno_xml_text(xml, path="noroot.xml")
    assert any("missing_root_part" in w for w in pkg["craft"]["warnings"])
    # Root picks smallest id (3) => uid 0.
    assert pkg["craft"]["parts"][0]["source_ref"]["part_id"] == "3"

    with pytest.raises(PcwFormatError):
        compile_jno_xml_text(
            """<Craft name="Empty" xmlVersion="15"><Assembly><Parts /></Assembly></Craft>""",
            path="empty.xml",
        )
    with pytest.raises(JnoParseError):
        compile_jno_xml_text("<not-xml", path="bad.xml")
    with pytest.raises(JnoParseError):
        compile_jno_xml_text("<NotCraft />", path="wrong_root.xml")
    with pytest.raises(JnoParseError):
        compile_jno_xml_text("<Craft name='x'></Craft>", path="no_assembly.xml")


def test_unit_and_fuel_density_mapping() -> None:
    assert mapping.fuel_density(None) == 0.70
    assert mapping.fuel_density("LOX/RP1") == 0.70
    assert mapping.fuel_density("LOX/LH2") == 0.35
    assert mapping.fuel_density("LOX/CH4") == 0.52
    assert mapping.fuel_density("Solid") == 1.10
    assert mapping.fuel_density("Battery") == 0.0
    assert mapping.isp_for_fuel("Solid") == 290.0
    assert mapping.isp_for_fuel("LOX/LH2") == 290.0
    assert mapping.isp_for_fuel(None) == 290.0
    assert mapping.JNO_MASS_UNIT_KG == 100.0
    # Part mapping table for all supported families.
    for ptype, expected in [
        ("CommandPod1", "capsule_mk2"),
        ("CommandDisc1", "capsule_mk2"),
        ("Cockpit1", "capsule_mk2"),
        ("Fuselage1", "fuel_tank_medium"),
        ("RocketEngine1", "engine_chem_m2"),
        ("Engine1", "engine_chem_m2"),
        ("Parachute1", "parachute_canister"),
        ("Eva", "crew_member"),
        ("Eva-Tourist", "crew_member"),
    ]:
        m = mapping.map_part(ptype)
        assert m.native_def == expected
        assert m.supported is True
    unknown = mapping.map_part("Strut1")
    assert unknown.native_def == "truss"
    assert unknown.supported is False
    assert unknown.reason


def compile_jno_xml_text(xml: str, path: str = "<memory>") -> dict:
    """Compile in-memory XML through the public compiler entry point."""
    from pcwformats.jno.compiler import compile_document

    doc = parse_xml_text(xml, path)
    return compile_document(doc)


def test_stage_plan_schema_validation_and_jettison_warning(fixture_jno_xml: Path) -> None:
    import copy

    from pcwformats.schema import stage_plan_warnings

    pkg = compile_jno_xml(fixture_jno_xml)
    assert stage_plan_warnings(pkg) == []
    # A jettison action is schema-valid but runtime-unsupported: emits a non-fatal warning.
    with_jet = copy.deepcopy(pkg)
    with_jet["craft"]["stage_plan"][1]["actions"].append(
        {"type": "jettison", "parts": [3], "label": "抛离 发动机"}
    )
    with_jet["scenario"]["entities"][0]["stage_plan"] = with_jet["craft"]["stage_plan"]
    assert validate_package(with_jet) == []
    warns = stage_plan_warnings(with_jet)
    assert any(w.startswith("jettison_not_simulated:") for w in warns)
    # Igniting a non-engine part and non-contiguous stage indices are rejected.
    bad = copy.deepcopy(pkg)
    bad["craft"]["stage_plan"][0]["actions"][0]["parts"] = [0]
    bad["craft"]["stage_plan"][1]["index"] = 3
    bad["scenario"]["entities"][0]["stage_plan"] = bad["craft"]["stage_plan"]
    errors = validate_package(bad)
    assert any("not an engine part" in e for e in errors)
    assert any("index must equal" in e for e in errors)
    # Scenario stage_plan must stay aligned with craft.stage_plan.
    mismatch = copy.deepcopy(pkg)
    mismatch["scenario"]["entities"][0]["stage_plan"][0]["name"] = "X"
    assert any("stage_plan" in e for e in validate_package(mismatch))