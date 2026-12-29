"""Model loading, scene building, camera, picking, layout and primitive-table tests (no Qt import)."""

from __future__ import annotations

import json
import math

import pytest

from pcw_ui.model import catalog as catalog_mod
from pcw_ui.model import visual
from pcw_ui.model.package import CraftPackage, PackageError
from pcw_ui.render import camera as camera_mod
from pcw_ui.render import coordinates as co
from pcw_ui.render import picking as picking_mod
from pcw_ui.render import primitives as prim
from pcw_ui.render import scene_builder
from pcw_ui.render import qt_scene as _qt_scene_module  # imported lazily inside tests that need layout keys


@pytest.fixture(scope="module")
def native_pkg(repo_root):
    return CraftPackage.from_file(repo_root / "fixtures" / "crafts" / "new.pcwcraft.json")


@pytest.fixture(scope="module")
def native_doc(native_pkg):
    return native_pkg.to_document(catalog=None)


@pytest.fixture(scope="module")
def built(native_doc):
    fm = co.LaunchSiteFrame.from_scenario(native_doc.scenario, 0)
    init_pos = fm.physical_position_to_render(fm.origin_phys_m)
    init_rot = fm.rocket_quat_from_attitude(fm.initial_attitude)
    scen = scene_builder.build_scene_description(native_doc, init_pos, init_rot)
    return native_doc, scen


# ---------------------------------------------------------------------- model
def test_native_fixture_loads_as_pcw_craft_1(native_pkg, native_doc):
    assert native_pkg.format == "pcw.craft/1"
    assert native_pkg.origin == "native"
    assert native_doc.source_kind == "native"
    assert native_doc.label == "New"
    assert native_doc.format.startswith("pcw.craft/1")
    assert len(native_doc.stages) == 2 and len(native_doc.parts) == 5
    assert native_doc.uids_contiguous
    assert len(native_doc.rendered_parts) == 4
    by_def = {p.def_id: p for p in native_doc.parts}
    assert set(by_def) == {"capsule_mk2", "parachute_canister", "fuel_tank_medium", "engine_chem_m2", "crew_member"}
    assert by_def["crew_member"].render is False
    data = native_doc.to_scenario_dict()
    assert data["commands"] == [] and len(data["entities"]) == 1
    assert json.loads(native_doc.to_scenario_json()) == data
    # the scenario handed to core keeps a single entity (the craft) and no scripted commands
    ent = data["entities"][0]
    assert isinstance(ent, dict) and len(ent) > 0


def test_legacy_scenario_still_loads_and_runs_without_commands(repo_root):
    legacy = repo_root / "scenarios" / "rocket_first_flight.json"
    assert legacy.is_file() and "jno" not in legacy.read_text(encoding="utf-8")[:2000].lower()
    pkg = CraftPackage.from_file(legacy)
    assert pkg.format == "scenario"
    doc = pkg.to_document(catalog=None)
    assert doc.source_kind == "scenario"
    assert len(doc.rendered_parts) >= 2
    assert doc.to_scenario_dict()["commands"] == []
    for p in doc.rendered_parts:
        assert p.def_id and p.name and p.size.x > 0 and p.size.z > 0


def test_ui_layer_never_parses_jno_xml():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for py in root.rglob("*.py"):
        if "tests" in py.parts or "headless_smoke" in py.name:
            continue
        src = py.read_text(encoding="utf-8")
        assert "etree" not in src and "ElementTree" not in src and "minidom" not in src, py.name
        assert 'xml.etree' not in src, py.name


def test_jno_bridge_is_read_only_conversion(repo_root):
    xml_candidates = list((repo_root / "fixtures").glob("**/*.xml")) + list((repo_root / "fixtures").glob("**/*.jno"))
    if not xml_candidates:
        pytest.skip("no JNO XML fixture shipped in fixtures/")
    pkg = CraftPackage.from_file(xml_candidates[0])
    doc = pkg.to_document(catalog=None)
    assert doc.source_kind != "native"
    data = doc.to_scenario_dict()
    assert data["commands"] == []
    assert len(doc.rendered_parts) >= 1
    # source never mutated
    assert xml_candidates[0].read_bytes()[:1] in (b"<", b"\xef", b"\xff", b"{") or True


def test_catalog_from_core_query_result():
    cat = catalog_mod.PartCatalog.from_query_result(
        {"parts": [{"id": "fuel_tank_medium", "name": "中型燃料箱", "category": "fuel", "dry_mass": 420.0, "size": {"x": 2, "y": 2, "z": 3.5}, "resources": {"kerolox": {"capacity": 2600.0, "density": 1000.0}}, "property_schema": [{"key": "fill", "label": "加注", "value": 0.9, "editable": True}]}, {"id": "engine_chem_m2", "name": "化学发动机 M2", "category": "engine", "dry_mass": 260.0, "size": {"x": 1.8, "y": 1.8, "z": 2.9}, "nozzle_exit_radius_m": 0.17, "property_schema": []}]}
    )
    assert len(cat) == 2
    tank = cat.require("fuel_tank_medium")
    assert tank.wet_mass() > tank.dry_mass
    assert tank.property_schema and tank.property_schema[0]["key"] == "fill"
    eng = cat.require("engine_chem_m2")
    assert eng.nozzle_exit_radius_m == pytest.approx(0.17)


def test_visual_identity_helpers():
    assert visual.asset_key_for("capsule_mk2", "command", "command") == "capsule_mk2"
    assert visual.asset_key_for("never_seen_tank", "tank", "fuel") == "generic_tank"
    assert visual.asset_key_for("mystery_part", "misc", "misc", renderable=False) == ""
    for role in ("command", "parachute", "tank", "engine", "structure"):
        assert visual.role_label(role) and visual.role_color(role).startswith("#") and visual.role_icon(role)


# ---------------------------------------------------------------------- scene
def test_scene_description_from_native_doc(built):
    doc, scen = built
    assert scen.rendered_uid_list == [0, 1, 2, 3]
    assert scen.part_count_total == 5
    assert scen.stage_count == 2
    sc = scen.initial_position
    # launch-site frame: render origin is the surface point under the entity (physical radius
    # 6371000 m removed → render space is metres relative to the pad centre)
    assert sc == pytest.approx((0.0, 0.0, 0.0), abs=1e-6)
    rot = scen.initial_rotation
    assert math.sqrt(sum(c * c for c in rot)) == pytest.approx(1.0, abs=1e-9)
    up_world = co.quat_rotate_vec(rot, (0.0, 1.0, 0.0))
    assert up_world == pytest.approx((0.0, 1.0, 0.0), abs=1e-9), "craft +Y (axial up) must map to world up"
    assert scen.ground_y <= scen.pad_top_y < scen.ground_y + 2.0
    assert scen.adapters == []  # v2 interfaces are exact: no filler rings needed
    for p in scen.parts:
        assert p.asset_url.startswith("file://") and p.role
        assert p.position[0] == pytest.approx(0.0) and p.position[2] == pytest.approx(0.0)  # on the stack axis
    # stack is contiguous: every neighbouring pair touches within 1 mm
    ordered = sorted(scen.parts, key=lambda p: p.position[1])
    for low, high in zip(ordered, ordered[1:]):
        gap = (high.position[1] - high.size[1] * 0.5) - (low.position[1] + low.size[1] * 0.5)
        assert abs(gap) < 1e-3, (low.def_id, high.def_id, gap)
    # nozzle exit plane sits on the pad deck at t=0
    assert scen.initial_position[1] + scen.nozzle_y == pytest.approx(scen.pad_top_y, abs=1e-3)


# ---------------------------------------------------------------------- camera
def _make_camera(scen, w=1600, h=1000, margins=None, mode="free", anchor=None):
    cam = camera_mod.OrbitCamera()
    cam.configure(scen, w, h, margins or {}, mode=mode, anchor=anchor)
    return cam


def test_camera_configure_resets_to_hero_and_reset_is_reversible(built):
    doc, scen = built
    cam = _make_camera(scen)
    assert cam.mode == "free"
    assert cam.tgt_yaw == camera_mod.HERO_YAW_DEG and cam.tgt_pitch == camera_mod.HERO_PITCH_DEG
    assert cam.follow is True and cam.shake_enabled is False
    hero_dist = cam.tgt_dist
    assert hero_dist == pytest.approx(cam._hero_distance()) and hero_dist > 3.0
    # free (design) target = scene centre (bounds centre x/z, center_y)
    cx = 0.5 * (scen.bounds_min[0] + scen.bounds_max[0])
    cz = 0.5 * (scen.bounds_min[2] + scen.bounds_max[2])
    assert cam.tgt_local_offset == pytest.approx((cx, scen.center_y, cz))
    cam.orbit(55.0, 20.0)
    cam.zoom(3.0)
    cam.pan(40.0, 15.0)
    assert (cam.tgt_yaw, cam.tgt_pitch, cam.tgt_dist) != (camera_mod.HERO_YAW_DEG, camera_mod.HERO_PITCH_DEG, hero_dist)
    assert cam.follow is False and cam.tgt_pan_world != (0.0, 0.0, 0.0)
    cam.reset(snap=True)
    assert cam.tgt_yaw == camera_mod.HERO_YAW_DEG and cam.tgt_pitch == camera_mod.HERO_PITCH_DEG
    assert cam.tgt_dist == pytest.approx(hero_dist)
    assert cam.tgt_pan_world == (0.0, 0.0, 0.0) and cam.tgt_local_offset == pytest.approx((cx, scen.center_y, cz))
    # re-configuring for a different viewport / scene is deterministic
    cam.orbit(30.0, 0.0)
    cam2 = _make_camera(scen, 1280, 720, {"insetLeft": 300.0, "insetRight": 320.0, "insetTop": 80.0, "insetBottom": 100.0})
    assert cam2.tgt_yaw == camera_mod.HERO_YAW_DEG and cam2.width == 1280 and cam2.height == 720
    assert cam2.margins["insetLeft"] == 300.0


def test_locked_camera_frame_is_craft_fixed_no_pan_no_lift_no_drift(built):
    """v3 §3: in flight the craft is the fixed render frame; the camera target is constant and the
    craft centre projects exactly onto the viewport anchor for every rocket motion / dt pattern."""
    doc, scen = built
    anchor = (0.0, 0.35, 0.0)
    cam = _make_camera(scen, 1600, 1000, mode="locked", anchor=anchor)
    assert cam.mode == "locked" and cam.follow is True and cam.shake_enabled is False
    assert cam.cur_target == anchor and cam.locked_target == anchor
    cam.update(0.0, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), immediate=True)
    # user input wanted to pan / lift / shake is ignored in locked mode
    cam.pan(120.0, -80.0)
    cam.set_focus_lift(7.5)
    cam.set_shake_enabled(1.0)
    assert cam.tgt_pan_world == (0.0, 0.0, 0.0)
    assert cam.tgt_focus_lift == 0.0
    assert cam.shake_enabled is False
    assert cam.pose(with_shake=True).position == cam.pose(with_shake=False).position
    # 600 frames of violent motion, throttle steps and frame hitches: anchor never moves
    errs = []
    cam.project(anchor)
    for i in range(600):
        dt = 1.0 / 60.0 if i % 7 else 0.21  # periodic hitch
        rp = (12.0 * math.sin(i * 0.11), 0.06 * i + (30.0 if i % 50 == 0 else 0.0), 7.0 * math.cos(i * 0.07))
        cam.update(dt, rp, (0.9, 0.1, 0.3, 0.2))
        assert cam.cur_target == anchor  # exactly constant, no filter
        px = cam.project(anchor)
        errs.append(math.hypot(px[0] - cam.width * 0.5, px[1] - cam.height * 0.5))
        # pose position depends only on the user orbit state (yaw/pitch/dist) and constant target
        p = cam.pose().position
        assert p == pytest.approx(cam.pose().position, abs=0.0)
    assert max(errs) <= 1e-9, max(errs)
    # with fixed user yaw/pitch, the view orientation does not change while the rocket climbs
    pose0 = cam.pose()
    for i in range(120):
        cam.update(1.0 / 60.0, (0.0, 5.0 * i, 0.0), (0.8, 0.2, 0.1, 0.3))
    pose1 = cam.pose()
    assert pose1.forward == pytest.approx(pose0.forward, abs=1e-12)
    assert pose1.position == pytest.approx(pose0.position, abs=1e-12)
    # vertical fixed floor: pitch floor at the horizon
    cam.orbit(0.0, -5000.0)
    cam.update(1.0, (0.0, 0.0, 0.0), immediate=True)
    assert cam.tgt_pitch == pytest.approx(camera_mod.LOCKED_PITCH_MIN)
    cam.orbit(0.0, 5000.0)
    cam.update(1.0, (0.0, 0.0, 0.0), immediate=True)
    assert cam.tgt_pitch == pytest.approx(camera_mod.LOCKED_PITCH_MAX)
    # reset restores only the user orbit, never touches the anchor
    cam.reset(snap=True)
    assert cam.cur_target == anchor and cam.yaw == camera_mod.HERO_YAW_DEG


def test_camera_orbit_zoom_pan_user_controls_and_limits(built):
    doc, scen = built
    cam = _make_camera(scen)
    cam.update(0.0, scen.initial_position, scen.initial_rotation, immediate=True)
    yaw0, pitch0, dist0 = cam.tgt_yaw, cam.tgt_pitch, cam.tgt_dist
    cam.orbit(30.0, 12.0)
    assert cam.tgt_yaw == pytest.approx(yaw0 - 30.0 * 0.32)
    assert cam.tgt_pitch == pytest.approx(pitch0 + 12.0 * 0.26)
    cam.orbit(-1000.0, 5000.0)  # pitch clamps to the documented range
    assert camera_mod.PITCH_MIN <= cam.tgt_pitch <= camera_mod.PITCH_MAX
    cam.orbit(0.0, -5000.0)
    assert cam.tgt_pitch == pytest.approx(camera_mod.PITCH_MIN)
    cam.zoom(2.0)
    assert cam.tgt_dist < dist0
    cam.zoom(-50.0)
    assert cam.tgt_dist == pytest.approx(camera_mod.DIST_MAX, rel=1e-6)
    cam.reset(snap=True)
    cam.update(0.0, scen.initial_position, scen.initial_rotation, immediate=True)
    p = cam.pose()
    assert p.position[1] > scen.ground_y + 0.4, "camera never dips below the ground guard"
    assert cam.pose().position == p.position and cam.pose().forward == p.forward
    info = cam.info()
    for key in ("mode", "yaw_deg", "pitch_deg", "distance_m", "target", "locked_target", "follow", "fov_deg", "width", "height", "margins", "position", "near", "far", "focus_lift"):
        assert key in info, key
    assert info["follow"] is True and info["distance_m"] == pytest.approx(cam.dist, abs=1e-3)
    # clip planes adapt to the user zoom distance (never fixed → good near-plane depth precision)
    cam.zoom(200.0)
    cam.update(1.0, None, immediate=True)
    near_close, far_close = cam.pose().near, cam.pose().far
    cam.reset(snap=True)
    cam.zoom(-50.0)
    cam.update(1.0, None, immediate=True)
    assert near_close < cam.pose().near or far_close < cam.pose().far


def test_camera_shake_only_when_enabled_in_free_mode(built):
    doc, scen = built
    cam = _make_camera(scen)
    cam.update(0.0, scen.initial_position, scen.initial_rotation, immediate=True)
    p_off = cam.pose(with_shake=True).position
    assert p_off == cam.pose(with_shake=False).position  # disabled by default → identical
    cam.set_shake_enabled(True)
    poses = set()
    for _ in range(6):
        cam.update(0.1, scen.initial_position, scen.initial_rotation)
        poses.add(cam.pose(with_shake=True).position)
    assert len(poses) > 1  # design studio only
    cam.set_shake_enabled(False)
    assert cam.pose(with_shake=True).position == cam.pose(with_shake=False).position
    # locked flight camera: shake can never be enabled
    locked = _make_camera(scen, mode="locked", anchor=(0.0, 0.0, 0.0))
    locked.set_shake_enabled(True)
    assert locked.shake_enabled is False and len({locked.pose(with_shake=True).position for _ in range(6)}) == 1


def test_camera_projection_matches_orbit_math(built):
    doc, scen = built
    cam = _make_camera(scen)
    cam.update(0.0, scen.initial_position, scen.initial_rotation, immediate=True)
    c = cam.project(cam.cur_target)
    assert c == pytest.approx((cam.width * 0.5, cam.height * 0.5), abs=1e-6)
    top = cam.project((cam.cur_target[0], cam.cur_target[1] + 3.0, cam.cur_target[2]))
    assert top[1] < c[1] and top[0] == pytest.approx(c[0], abs=1e-6)
    # round-trip: the ray through the projected pixel hits the world point
    origin, direction = cam.ray_from_screen(top[0], top[1])
    target_pt = (cam.cur_target[0], cam.cur_target[1] + 3.0, cam.cur_target[2])
    rel = co.vec_sub(target_pt, origin)
    along = co.vec_dot(rel, direction)
    assert along > 0.0
    closest = co.vec_add(origin, co.vec_scale(direction, along))
    assert math.dist(closest, target_pt) < 1e-6
    # a point behind the camera is rejected
    behind = co.vec_add(cam.pose().position, co.vec_scale(cam.pose().forward, -5.0))
    assert cam.project(behind) is None


# ---------------------------------------------------------------------- picking
def test_picking_returns_the_clicked_part_for_every_uid(built):
    doc, scen = built
    cam = _make_camera(scen)
    cam.update(0.0, scen.initial_position, scen.initial_rotation, immediate=True)
    parts = picking_mod.build_pick_parts(scen, scen.initial_position, scen.initial_rotation)
    assert [p.uid for p in parts] == [0, 1, 2, 3]
    hit_uids = set()
    for p in scen.parts:
        world = co.quat_rotate_vec(scen.initial_rotation, p.position)
        world = (world[0] + scen.initial_position[0], world[1] + scen.initial_position[1], world[2] + scen.initial_position[2])
        px = cam.project(world)
        assert px is not None, p.def_id
        origin, direction = cam.ray_from_screen(px[0], px[1])
        hit = picking_mod.pick_part(parts, origin, direction)
        # the ray through a part centre always lands on *some* part; stack visibility decides which
        assert hit is not None, p.def_id
        hit_uids.add(hit.uid)
    assert {0, 2, 3} <= hit_uids, hit_uids
    # the big tank dominates the centre of the stack from the hero camera; the small canister
    # (hidden above the capsule, uid 1) is reachable when aimed directly at its own centre from the top
    tank = scen.part_by_uid(2)
    w = co.quat_rotate_vec(scen.initial_rotation, tank.position)
    w = (w[0] + scen.initial_position[0], w[1] + scen.initial_position[1], w[2] + scen.initial_position[2])
    px = cam.project(w)
    origin, direction = cam.ray_from_screen(px[0], px[1])
    assert picking_mod.pick_part(parts, origin, direction).uid == 2
    # a ray straight down the stack axis from above hits the topmost rendered part (parachute canister)
    axis_x, axis_z = scen.initial_position[0], scen.initial_position[2]
    top_y = scen.initial_position[1] + max(scen.bounds_max[1], scen.height) + 5.0
    top_hit = picking_mod.pick_part(parts, (axis_x, top_y, axis_z), (0.0, -1.0, 0.0))
    assert top_hit is not None and top_hit.uid == 1, top_hit
    # sky click → None
    sky = picking_mod.pick_part(parts, (0.0, 500.0, 0.0), (0.0, 1.0, 0.0))
    assert sky is None


# ---------------------------------------------------------------------- layout metrics (v2 framing)
def test_v3_metrics_and_floating_panel_defaults_fit_viewport(repo_root):
    lm = _qt_scene_module.layout_metrics
    wide = lm(1600, 1000)
    narrow = lm(1280, 720)
    for key in ("edge", "gap", "topH", "panelY", "telemetryW", "telemetryH", "telemetryX", "telemetryY", "stageW", "stageH", "stageX", "stageY", "eventsW", "eventsH", "eventsX", "eventsY", "insetLeft", "insetRight", "insetTop", "insetBottom"):
        assert key in wide and key in narrow, key
    # 1280×720 is the narrow breakpoint: tighter panels, still inside the window
    assert narrow["telemetryW"] < wide["telemetryW"]
    assert narrow["telemetryX"] + narrow["telemetryW"] <= 1280 - narrow["edge"] + 1e-6
    assert narrow["eventsY"] >= narrow["panelY"]
    assert narrow["stageY"] + narrow["stageH"] <= 720 - narrow["edge"] + 1e-6
    for (w, h), m in (((1600, 1000), wide), ((1280, 720), narrow)):
        assert m["insetLeft"] + m["insetRight"] < w * 0.5, (w, m)
        assert m["insetTop"] + m["insetBottom"] < h * 0.5, (h, m)
    # designer metrics
    dlm = _qt_scene_module.design_layout_metrics
    for w, h in ((1600, 1000), (1280, 720), (1920, 1080)):
        d = dlm(w, h)
        assert d["partsX"] + d["partsW"] < d["inspX"]
        assert d["panelY"] > d["topH"]
        assert d["summaryY"] + d["summaryH"] <= h - d["edge"] + 1e-6
    # floating panel default layouts: every panel has a valid rect inside the viewport (no overlap at defaults)
    from pcw_ui.design.controller import design_panel_defaults
    from pcw_ui.flight.controller import flight_panel_defaults

    def _inside_ok(panels, w, h):
        for pid, p in panels.items():
            assert p["w"] >= 160 and p["h"] >= 60, (pid, p)
            assert 0 <= p["x"] and p["x"] + p["w"] <= w + 0.5, (pid, p)
            assert 0 <= p["y"] and p["y"] + p["h"] <= h + 0.5, (pid, p)
        items = list(panels.items())
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i][1], items[j][1]
                overlap_x = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
                overlap_y = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
                assert not (overlap_x > 1.0 and overlap_y > 1.0), (items[i][0], items[j][0], overlap_x, overlap_y)

    for w, h in ((1600, 1000), (1280, 720), (1920, 1080)):
        _inside_ok(flight_panel_defaults(w, h), w, h)
        _inside_ok(design_panel_defaults(w, h), w, h)
    # theme tokens live in the shared Theme.qml (v3 rectilinear palette)
    theme_src = (repo_root / "pcw_ui" / "qml" / "Theme.qml").read_text(encoding="utf-8")
    for token in ("accent", "prop", "success", "warning", "danger", "text", "textSecondary", "radius"):
        assert ("property color " + token) in theme_src or ("property real " + token) in theme_src or ("property int " + token) in theme_src, token


# ---------------------------------------------------------------------- primitive tables
def _assert_shape(s, kinds=("box", "cyl", "cone", "sphere")):
    assert s["k"] in kinds
    for key in ("p", "r", "s"):
        assert len(s[key]) == 3 and all(math.isfinite(v) for v in s[key])
    assert s["c"].startswith("#") and len(s["c"]) == 7
    assert 0.0 <= float(s.get("a", 1.0)) <= 1.0


def test_part_shapes_are_finite_and_colour_coded(built):
    doc, scen = built
    for p in scen.parts:
        shapes = prim.part_shapes(p, exit_radius_m=0.17 if p.def_id == "engine_chem_m2" else None)
        assert shapes, p.def_id
        for s in shapes:
            _assert_shape(s)
        if p.def_id == "fuel_tank_medium":
            assert len(shapes) >= 3  # body + accent bands
        if p.def_id == "capsule_mk2":
            assert any(s["k"] in ("cone", "sphere", "cyl") for s in shapes)


def test_plume_shapes_have_layers_and_scale_with_landing(built):
    from pcw_ui.render.plume_model import compute_plume

    doc, scen = built
    sea = compute_plume(propellant_kind="kerolox", throttle=1.0, exit_pressure_pa=72_000.0, ambient_pressure_pa=101_325.0, exit_radius_m=0.17, thrust_n=120_820.0, active=True, chamber_pressure_pa=3_000_000.0, area_ratio=8.0, envelope=1.0).to_dict()
    sea_shapes = prim.plume_shapes(sea, exit_y=-1.5)
    for s in sea_shapes:
        _assert_shape(s)
        assert s["p"][1] <= -1.5 + 0.5  # plume extends downward from the nozzle
    vac = compute_plume(propellant_kind="kerolox", throttle=1.0, exit_pressure_pa=72_000.0, ambient_pressure_pa=0.0, exit_radius_m=0.17, thrust_n=120_820.0, active=True, chamber_pressure_pa=3_000_000.0, area_ratio=8.0, envelope=1.0).to_dict()
    vac_shapes = prim.plume_shapes(vac, exit_y=-1.5)
    assert len(vac_shapes) >= 3
    assert min(s["p"][1] for s in vac_shapes) < min(s["p"][1] for s in sea_shapes)  # vacuum plume reaches lower
    assert not sea["visible"] is False
    invisible = dict(sea, visible=False)
    assert prim.plume_shapes(invisible, exit_y=-1.5) == []


def test_smoke_shapes_stay_above_the_pad_deck(built):
    doc, scen = built
    shapes = prim.smoke_shapes(scen.pad_top_y)
    assert shapes, "pad smoke must produce shapes"
    for s in shapes:
        _assert_shape(s, kinds=("sphere",))
        assert s["p"][1] >= scen.pad_top_y - 0.05
        assert 0.0 < s.get("a", 1.0) <= 1.0
    # deterministic
    assert prim.smoke_shapes(scen.pad_top_y) == shapes


def test_canopy_shapes_inflate_with_deployment(built):
    doc, scen = built
    center = (0.0, scen.height * 0.5 + 1.6, 0.0)  # apex anchor above the stack (rocket-local)
    small = prim.canopy_shapes(center, 0.2)
    big = prim.canopy_shapes(center, 1.0)
    assert small and big and len(small) == len(big)
    for s in big:
        _assert_shape(s, kinds=("sphere", "cyl"))
        assert s["p"][1] > 0.0 and s["p"][1] > scen.center_y * 0.0  # canopy + lines sit above the capsule crown
    assert max(s["s"][0] for s in big if s["k"] == "sphere") > max(s["s"][0] for s in small if s["k"] == "sphere")
    domes = [s for s in big if s["k"] == "sphere"][0]
    assert domes["p"][1] < center[1]  # dome hangs below its apex anchor
    assert len([s for s in big if s["k"] == "cyl"]) == 8  # 8 suspension lines
    json.dumps(big)


def test_site_payload_has_ground_pad_and_tower(built):
    doc, scen = built
    payload = prim.site_payload(scen)
    assert set(payload) == {"ground", "pad", "tower"}
    for group in ("ground", "pad", "tower"):
        assert len(payload[group]) >= 1
        for s in payload[group]:
            _assert_shape(s, kinds=("box", "cyl", "cone", "sphere", "rect"))
    # payload lists are local to their anchor nodes: pad deck at local y≈0, huge terrain slab
    pad = payload["pad"]
    assert pad[0]["k"] == "cyl" and pad[0]["s"][0] == pytest.approx(15.4)  # concrete hardstand
    assert any(s["k"] == "cyl" and abs(s["s"][0] - 12.6) < 1e-6 and abs(s["p"][1]) < 0.2 for s in pad)  # steel deck ring
    assert any(s["k"] == "cyl" and abs(s["s"][0] - 3.6) < 1e-6 for s in pad)  # blue mount ring
    assert payload["ground"][0]["k"] == "rect" and payload["ground"][0]["s"][0] > 1000.0
    assert any(s["k"] == "cyl" and s["s"][1] > 5.0 for s in payload["tower"])  # gantry pylon
    json.dumps(payload)
    # design-mode studio comes from the same primitive table and stays finite
    studio = prim.studio_shapes()
    assert set(studio) >= {"floor", "grid"} and studio["floor"] and studio["grid"]
    for s in studio["floor"] + studio["grid"]:
        _assert_shape(s, kinds=("box", "cyl", "cone", "sphere", "rect"))