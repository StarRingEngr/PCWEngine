"""Pure-Python model / coordinate / camera / picking tests (no Qt)."""

import math

import pytest

from pcw_ui.model.assembly import AssemblyDocument
from pcw_ui.model.catalog import EngineSpec, PartCatalog, PartDef, ResourceDef, Vec3
from pcw_ui.model.visual import FALLBACK, category_label, style_for
from pcw_ui.render.camera import DEFAULT_DISTANCE_M, MAX_DISTANCE_M, MIN_DISTANCE_M, OrbitCamera
from pcw_ui.render.coordinates import LaunchSiteFrame, quat_rotate_vec, vec_dot, vec_normalize, vec_sub
from pcw_ui.render.picking import PickPart, pick_part


def test_catalog_parses_and_falls_back():
    raw = {
        "catalog": "builtin",
        "count": 2,
        "parts": [
            {
                "id": "tank",
                "name": "Tank",
                "category": "fuel",
                "dry_mass": 100.0,
                "size": {"x": 1.0, "y": 1.0, "z": 2.0},
                "resources": {"propellant": {"capacity": 10.0, "density": 0.5, "fill": 1.0}},
                "engine": None,
                "break_force": 1000.0,
                "stiffness": 100.0,
                "metadata": {"k": "v"},
            },
            {
                "id": "eng",
                "name": "Engine",
                "category": "engine",
                "dry_mass": 50.0,
                "size": {"x": 0.5, "y": 0.5, "z": 1.0},
                "resources": {},
                "engine": {
                    "kind": "chemical",
                    "name": "E1",
                    "thrust_vac": 1234.0,
                    "isp_vac": 300.0,
                    "propellant": "propellant",
                    "thrust_dir_body": {"x": 0.0, "y": 0.0, "z": -1.0},
                },
            },
        ],
    }
    cat = PartCatalog.from_query_result(raw)
    assert len(cat) == 2
    assert cat.ids() == ["eng", "tank"]
    tank = cat.require("tank")
    assert tank.dry_mass == 100.0
    assert tank.resource_mass(1.0) == pytest.approx(5.0)
    assert tank.wet_mass(1.0) == pytest.approx(105.0)
    assert tank.wet_mass(0.5) == pytest.approx(102.5)
    eng = cat.get("eng")
    assert isinstance(eng.engine, EngineSpec)
    assert eng.engine.thrust_vac == 1234.0
    assert eng.engine.thrust_dir_body == Vec3(0.0, 0.0, -1.0)
    assert style_for("eng", eng).shape == "engine"
    # Unknown def must never crash the renderer/model.
    ghost = cat.get("does_not_exist")
    assert ghost.id == "does_not_exist"
    assert ghost.category == "unknown"
    assert ghost.wet_mass() == 0.0
    assert style_for("does_not_exist", ghost) == FALLBACK
    assert style_for("unknown_def", PartDef(id="x", name="x", category="weird", dry_mass=1.0, size=Vec3(1, 1, 1))).shape == "box"
    assert category_label("fuel") == "燃料"
    assert category_label("weird") == "weird"


def test_first_flight_scenario_document(repo_root, scenario_path, live_catalog):
    doc = AssemblyDocument.from_scenario_file(scenario_path)
    assert doc.scenario_name == "rocket_first_flight"
    assert [(p.def_id, p.parent) for p in doc.placements] == [
        ("capsule_mk1", None),
        ("fuel_tank_small", 0),
        ("engine_chem_m", 1),
    ]
    assert doc.placements[0].pos == Vec3(0.0, 0.0, 0.0)
    assert doc.placements[1].pos == Vec3(0.0, 0.0, 2.6)
    assert doc.placements[2].pos == Vec3(0.0, 0.0, 3.8)
    out = doc.to_scenario_dict()
    assert out.get("commands") == []
    assert any(f.get("name") == "Earth" for f in out.get("frames", []))
    assert out["entities"][doc.entity_index]["frame"] == "Earth"

    cat = PartCatalog.from_query_result(live_catalog["catalog"])
    assert len(cat) == 13
    for pid in ("capsule_mk1", "fuel_tank_small", "engine_chem_m"):
        assert pid in cat
    resolved = doc.resolve(cat)
    assert [p.placement.def_id for p in resolved] == ["capsule_mk1", "fuel_tank_small", "engine_chem_m"]
    assert sum(p.wet_mass for p in resolved) == pytest.approx(3060.0)
    assert resolved[0].wet_mass == pytest.approx(1740.0)
    assert resolved[1].wet_mass == pytest.approx(1020.0)
    assert resolved[2].wet_mass == pytest.approx(300.0)
    com = doc.com_local(cat)
    assert com.z == pytest.approx(1.239215686, abs=1e-6)
    # Body +Z points down: larger body z placement => smaller rocket-local Y.
    frame = LaunchSiteFrame.from_scenario(doc.template, doc.entity_index)
    offs = [frame.part_offset_render_local(p) for p in resolved]
    assert offs[0][1] == pytest.approx(1.239215686, abs=1e-6)
    assert offs[1][1] == pytest.approx(-1.360784314, abs=1e-6)
    assert offs[2][1] == pytest.approx(-2.560784314, abs=1e-6)
    assert offs[0][1] > offs[1][1] > offs[2][1]
    assert frame.part_size_render_local(resolved[0]) == pytest.approx((2.5, 3.0, 2.5))
    assert frame.part_size_render_local(resolved[1]) == pytest.approx((1.2, 1.6, 1.2))
    assert frame.part_size_render_local(resolved[2]) == pytest.approx((1.0, 1.4, 1.0))


def test_coordinates_mapping_and_initial_orientation(repo_root, scenario_path):
    doc = AssemblyDocument.from_scenario_file(scenario_path)
    frame = LaunchSiteFrame.from_scenario(doc.template, doc.entity_index)
    # ~6.371e6 m physical position becomes pad-local ~(0, 2, 0) in doubles.
    r = frame.physical_position_to_render((6371002.0, 0.0, 0.0))
    assert r[0] == pytest.approx(0.0, abs=1e-6)
    assert r[1] == pytest.approx(2.0, abs=1e-6)
    assert r[2] == pytest.approx(0.0, abs=1e-6)
    # Initial quaternion makes rocket-local +Y point to render/world up.
    att = (0.7071067811865476, 0.0, -0.7071067811865476, 0.0)
    q = frame.rocket_quat_from_attitude(att)
    up = quat_rotate_vec(q, (0.0, 1.0, 0.0))
    assert up[1] == pytest.approx(1.0, abs=1e-9)
    # A small physical altitude change maps to the same change in render metres.
    r2 = frame.physical_position_to_render((6371012.0, 0.0, 0.0))
    assert r2[1] == pytest.approx(12.0, abs=1e-6)
    # East / north vectors stay orthogonal and north maps to south render -Z.
    assert frame.north[2] == pytest.approx(1.0, abs=1e-9)
    assert frame.east[1] == pytest.approx(1.0, abs=1e-9)


def test_orbit_camera_controls_and_damping():
    cam = OrbitCamera(fov_deg=50.0)
    assert cam.distance == DEFAULT_DISTANCE_M
    assert cam.follow is True
    pose0 = cam.pose((0.0, 2.0, 0.0))
    dist = math.dist(pose0.position, pose0.target)
    assert dist == pytest.approx(DEFAULT_DISTANCE_M, abs=1e-9)
    assert pose0.target == pytest.approx((0.0, 2.15, 0.0))

    yaw0 = cam.yaw_deg
    cam.orbit(40.0, 15.0)
    assert cam.yaw_deg != yaw0
    cam.orbit(0.0, 100000.0)
    assert cam.pitch_deg <= 85.0
    cam.orbit(0.0, -100000.0)
    assert cam.pitch_deg >= -10.0

    d0 = cam.distance
    ray = cam.ray_from_screen(720.0, 450.0, 1440.0, 900.0, (0.0, 2.0, 0.0))
    cam.zoom(2.0, ray, (0.0, 2.0, 0.0))
    assert cam.distance < d0
    cam.zoom(1000.0, None, (0.0, 2.0, 0.0))
    assert cam.distance == pytest.approx(MIN_DISTANCE_M)
    cam.zoom(-10000.0, None, (0.0, 2.0, 0.0))
    assert cam.distance == pytest.approx(MAX_DISTANCE_M)

    # Follow toggles off with a world-space target and back on relative to rocket.
    assert cam.toggle_follow((0.0, 2.0, 0.0)) is False
    target_off = cam._desired_target((0.0, 2.0, 0.0))
    assert cam.toggle_follow((0.0, 2.0, 0.0)) is True
    assert cam._desired_target((0.0, 100.0, 0.0))[1] == pytest.approx(100.15)
    assert target_off is not None

    # Damping converges smoothly toward desired state.
    cam.reset((0.0, 2.0, 0.0))
    cam.orbit(45.0, 10.0)
    before = cam.cur_yaw_deg
    cam.update(0.016)
    assert cam.cur_yaw_deg != cam.yaw_deg
    assert cam.cur_yaw_deg != before
    for _ in range(300):
        cam.update(0.016)
    assert cam.cur_yaw_deg == pytest.approx(cam.yaw_deg, abs=1e-3)
    assert cam.cur_pitch_deg == pytest.approx(cam.pitch_deg, abs=1e-3)

    # Screen centre ray from the camera points at the target.
    pose = cam.pose((0.0, 2.0, 0.0))
    origin, direction = cam.ray_from_screen(720.0, 450.0, 1440.0, 900.0, (0.0, 2.0, 0.0))
    assert origin == pytest.approx(pose.position)
    want = vec_normalize(vec_sub(pose.target, pose.position))
    assert vec_dot(vec_normalize(direction), want) > 0.999999


def test_picking_hits_parts_and_blank(scenario_path, live_catalog):
    doc = AssemblyDocument.from_scenario_file(scenario_path)
    cat = PartCatalog.from_query_result(live_catalog["catalog"])
    resolved = doc.resolve(cat)
    frame = LaunchSiteFrame.from_scenario(doc.template, doc.entity_index)
    picks = []
    for pl in resolved:
        center = frame.part_offset_render_local(pl)
        size = frame.part_size_render_local(pl)
        picks.append(
            PickPart(
                def_id=pl.placement.def_id,
                index=pl.index,
                center_local=center,
                radius=max(size[0], size[2]) * 0.5,
                half_height=size[1] * 0.5,
            )
        )
    att = (0.7071067811865476, 0.0, -0.7071067811865476, 0.0)
    q = frame.rocket_quat_from_attitude(att)
    rocket_pos = (0.0, 2.0, 0.0)

    hit_top = pick_part((0.0, 20.0, 0.0), (0.0, -1.0, 0.0), rocket_pos, q, picks)
    assert hit_top is not None and hit_top.def_id == "capsule_mk1"
    # Side ray at tank altitude (tank local y=-1.36 -> world y~0.64) hits the tank.
    tank_world_y = rocket_pos[1] + picks[1].center_local[1]
    hit_tank = pick_part((10.0, tank_world_y, 0.0), (-1.0, 0.0, 0.0), rocket_pos, q, picks)
    assert hit_tank is not None and hit_tank.def_id == "fuel_tank_small"
    # Ray passing far above the rocket misses everything -> blank click deselects.
    miss = pick_part((10.0, 30.0, 0.0), (0.0, 1.0, 0.0), rocket_pos, q, picks)
    assert miss is None
    # A ray through the screen centre from the default camera hits the rocket.
    cam = OrbitCamera()
    origin, direction = cam.ray_from_screen(720.0, 450.0, 1440.0, 900.0, rocket_pos)
    center_hit = pick_part(origin, direction, rocket_pos, q, picks)
    assert center_hit is not None
    assert center_hit.def_id in {"capsule_mk1", "fuel_tank_small", "engine_chem_m"}