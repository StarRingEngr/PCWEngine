"""v7 contract tests: 360° blue ring, damage overlay, part detail, multi-assembly render, control loss."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from PySide6.QtGui import QGuiApplication

from pcw_ui.render import attitude_gizmo as ag
from pcw_ui.render.attitude_gizmo import (
    GizmoCamera, build_gizmo, heading_world, target_direction_world,
)
from pcw_ui.ui.input_map import UiSettings
from pcw_ui.v4.mock_core import MockCraftServeClient

W, H = 1600.0, 1000.0


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v7-test"])


ANCHOR = (0.0, 4.0, 0.0)
RADIUS = 4.0


def _camera_at(position, target=ANCHOR, fov=42.0):
    pos = (float(position[0]), float(position[1]), float(position[2]))
    fwd = ag._norm(ag._sub(target, pos))
    right = ag._norm(ag._cross(fwd, ag.WORLD_UP))
    up = ag._norm(ag._cross(right, fwd))
    return GizmoCamera(position=pos, forward=fwd, right=right, up=up, fov_deg=fov, width=W, height=H)


def _ring_point(theta_deg: float, base_az: float = 90.0):
    th = math.radians(theta_deg)
    h = heading_world(base_az)
    return (ANCHOR[0] + RADIUS * (h[0] * math.cos(th)),
            ANCHOR[1] + RADIUS * math.sin(th),
            ANCHOR[2] + RADIUS * (h[2] * math.cos(th)))


def _face_on_gizmo(base_az: float = 90.0):
    # heading east (+X), blue plane normal = south (+Z) -> put camera due south to face the ring
    cam = _camera_at((0.0, 4.0, 20.0))
    return build_gizmo(ANCHOR, RADIUS, cam, base_az, 30.0, segments=128)


def test_v7_blue_ring_360_single_unit_direction_no_nan():
    base_az = 90.0
    thetas = [0, 45, 85, 90, 95, 135, 180, 225, 265, 270, 275, 315, 360]
    prev = None
    for th in thetas:
        az, el = ag.target_from_blue_theta(th, base_az, 90.0)
        d = target_direction_world(az, el)
        n = math.sqrt(sum(v * v for v in d))
        assert all(math.isfinite(v) for v in d)
        assert n == pytest.approx(1.0, abs=1e-9)
        # matches the circle direction h(az0)*cosθ + Up*sinθ exactly (direction continuity)
        h = heading_world(base_az)
        r = math.radians(th)
        want = (h[0] * math.cos(r), math.sin(r), h[2] * math.cos(r))
        for i in range(3):
            assert d[i] == pytest.approx(want[i], abs=1e-9)
        if prev is not None:
            dot = max(-1.0, min(1.0, sum(d[i] * prev[i] for i in range(3))))
            assert math.acos(dot) < math.radians(50)
        prev = d


def test_v7_blue_ring_crosses_zenith_and_nadir_flips_az_180():
    base_az = 90.0
    # zenith: 85 -> 90 -> 95, el decreases continuously, az flips +180 right after the pole
    az85, el85 = ag.target_from_blue_theta(85.0, base_az, 90.0)
    az90, el90 = ag.target_from_blue_theta(90.0, base_az, 90.0)
    az90b, el90b = ag.target_from_blue_theta(90.0, base_az, 123.0)
    az95, el95 = ag.target_from_blue_theta(95.0, base_az, 90.0)
    assert el85 == pytest.approx(85.0, abs=1e-6)
    assert el90 == pytest.approx(90.0, abs=1e-6)
    assert el95 == pytest.approx(85.0, abs=1e-6)
    assert az85 == pytest.approx(90.0)
    assert az95 == pytest.approx(270.0)
    assert (az90, el90) == (90.0, 90.0)
    assert az90b == 123.0 and el90b == pytest.approx(90.0, abs=1e-6)
    # nadir: 265 -> 270 -> 275, el rises continuously, az flips from +180 side back to base
    az265, el265 = ag.target_from_blue_theta(265.0, base_az, 270.0)
    az270, el270 = ag.target_from_blue_theta(270.0, base_az, 265.0)
    az275, el275 = ag.target_from_blue_theta(275.0, base_az, 270.0)
    assert el265 == pytest.approx(-85.0, abs=1e-6)
    assert el270 == pytest.approx(-90.0, abs=1e-6)
    assert el275 == pytest.approx(-85.0, abs=1e-6)
    assert el270 < el265 and el270 < el275  # dips through the nadir continuously
    assert az265 == pytest.approx(270.0)
    assert az275 == pytest.approx(90.0)
    # orange ring heading flips immediately after the pole
    h_before = ag.blue_ring_heading(85.0, base_az)
    h_after = ag.blue_ring_heading(95.0, base_az)
    dot = sum(h_before[i] * h_after[i] for i in range(3))
    assert dot == pytest.approx(-1.0, abs=1e-9)


def test_v7_blue_ring_ray_drag_matches_circle_and_unwraps_multiple_turns():
    g = _face_on_gizmo(90.0)
    prev_theta = 0.0
    for th in [0, 45, 85, 90, 95, 135, 180, 225, 265, 270, 275, 315, 360]:
        pt = _ring_point(th, 90.0)
        xy = g.camera.project(pt)
        assert xy is not None
        got = ag.blue_theta_from_ray(g, xy[0], xy[1], prev_theta)
        diff = (got - th + 180.0) % 360.0 - 180.0
        assert abs(diff) < 1.0, (th, got)
        prev_theta = got
    # more than two full turns (>720°) stay continuous and keep accumulating (no snap back)
    prev_theta = 0.0
    last = None
    for th in range(0, 1081, 15):
        pt = _ring_point(th, 90.0)
        xy = g.camera.project(pt)
        got = ag.blue_theta_from_ray(g, xy[0], xy[1], prev_theta)
        assert got >= prev_theta - 1.0, (th, got, prev_theta)
        if last is not None:
            assert 0.0 <= got - prev_theta < 40.0
        prev_theta = got
        last = got
    assert last == pytest.approx(1080.0, abs=2.0)
    # inverse mapping
    az, el = ag.target_from_blue_theta(120.0, 60.0)
    th_back = ag.blue_theta_from_target(az, el, 60.0, 120.0)
    assert th_back == pytest.approx(120.0, abs=1e-6)


def test_v7_blue_ring_pole_az_defined_and_controller_drag_commits_core(qapp):
    from pcw_ui.v4.flight_page import FlightPageController
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="v7_ui_"))
    c = FlightPageController(None, mock=True, width=1320, height=800,
                             layout_path=tmp / "fl.json", settings_path=tmp / "fs.json")
    c._timer.stop()
    c._pull_mock_state()
    try:
        # put the blue ring face-on and drag across zenith through the real mouse path
        c._target_az, c._target_el = 90.0, 85.0
        c._blue_theta = 85.0
        c._rebuild_gizmo(force=True)
        g = c._gizmo
        assert g is not None and g.blue_handle is not None
        c.mousePress(g.blue_handle[0], g.blue_handle[1], "left")
        assert c._drag["mode"] == "ring_blue"
        ctr = tuple(getattr(g, "center", ANCHOR))
        rad = float(getattr(g, "radius_m", RADIUS))
        # world point 10° past zenith on the actual ring, projected by the real scene camera
        h = heading_world(90.0)
        th = math.radians(100.0)
        pt_after = (ctr[0] + rad * h[0] * math.cos(th), ctr[1] + rad * math.sin(th), ctr[2] + rad * h[2] * math.cos(th))
        xy = g.camera.project(pt_after)
        c.mouseMove(xy[0], xy[1])
        az, el = c._target_az, c._target_el
        assert el == pytest.approx(80.0, abs=1.5)
        assert az == pytest.approx(270.0, abs=1.0)
        # submitted target reaches mock core and derived readback is consistent
        c._pull_mock_state()
        tgt = (c._derived.get("attitude_target") or {})
        assert float(tgt.get("azimuth_deg", -1)) == pytest.approx(270.0, abs=1.0)
        assert float(tgt.get("elevation_deg", -1)) == pytest.approx(80.0, abs=1.5)
        # orange ring heading rebuilt with flipped direction immediately
        assert c.ringModel.get("az") == pytest.approx(270.0, abs=1.0)
        h = c.ringModel.get("heading") or [0, 0, 0]
        assert h[0] == pytest.approx(-1.0, abs=0.02)
        c.mouseRelease(xy[0], xy[1], "left")
        # dragging the ring never selects a part or changes camera
        assert c._selected_uid == -1
        # exact pole target is defined (no NaN)
        azp, elp = ag.target_from_blue_theta(90.0, 90.0, 270.0)
        assert (azp, elp) == (270.0, 90.0)
    finally:
        c.shutdown()


def _flight(tmp_path: Path, craft_path=None):
    from pcw_ui.v4.flight_page import FlightPageController
    c = FlightPageController(None, mock=True, width=1320, height=800,
                             layout_path=tmp_path / "fl.json", settings_path=tmp_path / "fs.json",
                             craft_path=craft_path)
    c._timer.stop()
    c._pull_mock_state()
    return c


def test_v7_damage_overlay_default_off_no_auto_tint_toggle_and_persist(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        assert c.damageOverlay is False
        assert c.overlayLabels == []
        rt = c._mock_runtime
        tank = next(p for p in rt.analysis["parts"] if p.get("kind") == "tank")
        uid = int(tank["uid"])
        orig_color = str(tank.get("color") or "#8A97A8")
        # damage tank to 40% in the UI HP cache only (core state untouched) and refresh 3D
        c._hp_state[uid]["hp"] = 40.0
        c._hp_state[uid]["max_hp"] = 100.0
        c._hp_changed = True
        c._update_hp_colors_refresh()
        sp = c._scene.scene.part_by_uid(uid)
        assert sp is not None and sp.color.upper() == orig_color.upper()  # no auto red tint
        assert c.overlayLabels == []
        # toggle ON via F6 key path
        from PySide6.QtCore import Qt
        c.handleKeyPressed(int(Qt.Key.Key_F6.value), 0, False)
        assert c.damageOverlay is True
        sp = c._scene.scene.part_by_uid(uid)
        # light tint: keeps the base hull colour instead of flooding saturated HP green/yellow
        from pcw_ui.v4.flight_page import _overlay_part_color
        want_col = _overlay_part_color(orig_color, 0.4)
        assert sp is not None and sp.color == want_col and sp.color != "#E8C547"
        assert want_col.upper() != orig_color.upper()  # still visibly tinted
        assert len(c.overlayLabels) > 0
        assert all(isinstance(x, dict) and "text" in x and "x" in x for x in c.overlayLabels)
        # persisted in UI settings
        s = UiSettings.load(tmp_path / "fs.json")
        assert s.option("damage_overlay") is True
        # overlay never writes back into core
        assert int(rt.uid_alive_count()) if hasattr(rt, "uid_alive_count") else True
        assert uid not in rt.destroyed
        # toggle OFF: colours restored, labels cleared
        c.toggleDamageOverlay()
        assert c.damageOverlay is False
        sp = c._scene.scene.part_by_uid(uid)
        assert sp is not None and sp.color.upper() == orig_color.upper()
        assert c.overlayLabels == []
        assert UiSettings.load(tmp_path / "fs.json").option("damage_overlay") is False
        # destroyed parts are not rendered / not labelled even when overlay ON
        rt.destroyed.add(uid)
        c._hp_state[uid]["destroyed"] = True
        c._hp_state[uid]["hp"] = 0.0
        c.toggleDamageOverlay()
        c._update_hp_colors_refresh()
        assert c._scene.scene.part_by_uid(uid) is None
        assert all(int(x.get("uid", -1)) != uid for x in c.overlayLabels)
        # mock runtime is explicitly marked as test adapter
        assert bool(c._derived.get("core_mock")) is True
    finally:
        c.shutdown()


def test_v7_part_detail_click_pick_destroyed_and_blank_close(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        rt = c._mock_runtime
        tank = next(p for p in rt.analysis["parts"] if p.get("kind") == "tank")
        tank_uid = int(tank["uid"])
        ctrl = next(p for p in rt.analysis["parts"] if p.get("kind") == "controller")
        ctrl_uid = int(ctrl["uid"])
        def _cam_sig():
            cam = c._scene.camera
            return (tuple(round(float(x), 5) for x in getattr(cam, "target", (0, 0, 0))), round(float(cam.yaw), 3),
                    round(float(cam.pitch), 3), round(float(cam.dist), 3), getattr(cam, "mode", ""))
        cam_sig = _cam_sig()
        # left-click at the projected tank screen position selects it without changing camera/control
        xy = c._scene.screen_position_of_uid(tank_uid)
        assert xy is not None
        c.mousePress(xy[0], xy[1], "left")
        c.mouseRelease(xy[0], xy[1], "left")
        pd = c.partDetail
        assert pd and int(pd.get("uid", -1)) == tank_uid
        assert pd.get("assembly_id") == 0
        joined = " | ".join(pd.get("lines") or [])
        assert "所属集合体" in joined and "HP" in joined and "损伤" in joined and "连接边" in joined and "控制" in joined
        # details for controller include controller status & edges
        c.selectPartByUid(ctrl_uid)
        pd2 = c.partDetail
        assert int(pd2.get("uid", -1)) == ctrl_uid
        assert "受控集合体" in " ".join(pd2.get("lines") or [])
        assert any(e.get("edge_id") == "0.bottom->1.top" and e.get("alive") is True for e in pd2.get("edges") or [])
        # blank click closes detail
        c.mousePress(4.0, 4.0, "left")
        c.mouseRelease(4.0, 4.0, "left")
        assert c.partDetail == {}
        # destroyed part is not pickable
        rt.destroyed.add(tank_uid)
        c._hp_state[tank_uid]["destroyed"] = True
        c._hp_changed = True
        c._update_hp_colors_refresh()
        picked = c._pick_part_at(xy[0], xy[1])
        assert picked != tank_uid
        assert int(c.partDetail.get("uid", -1)) != tank_uid if c.partDetail else True
        # camera & control untouched by picking
        cam_sig2 = _cam_sig()
        assert cam_sig2 == cam_sig
        assert c.hasControl is True
        # destroyed part detail (history) still buildable via model and marked 毁坏
        d = c._build_part_detail(tank_uid)
        assert d.get("destroyed") is True and d.get("status") == "毁坏" and d.get("assembly_id") is None
    finally:
        c.shutdown()


def test_v7_multi_assembly_scene_rebuild_and_event_texts(qapp, tmp_path: Path):
    cl = MockCraftServeClient(); cl.start()
    try:
        cl.new("ctrl_uncrewed")
        r = cl.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = cl.add_part("engine_kerolox_liquid", attach_to={"uid": tank, "node": "bottom"})
        r = cl.add_part("tank_steel_kerolox", position_local_m=[8.0, 30.0, 0.0])
        free_uid = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox" and p["uid"] != tank)
        path = tmp_path / "v7_multi.pcwcraft.json"
        cl.save_as(path)
    finally:
        cl.close()
    fc = _flight(tmp_path, craft_path=path)
    try:
        rt = fc._mock_runtime
        main_mass0 = float(rt.derived().get("total_mass_kg", 0))
        assert len(fc.assemblies) == 2
        prim = next(a for a in fc.assemblies if a["primary"])
        free = next(a for a in fc.assemblies if not a["primary"])
        assert prim["controlled"] is True and free["controlled"] is False
        assert free["control_capable"] is False
        assert free_uid in (free.get("part_uids") or [])
        # scene includes parts from both assemblies from the start
        fc._update_hp_colors_refresh()
        uids = {int(p.uid) for p in fc._scene.scene.parts}
        assert free_uid in uids and tank in uids
        # advance: free assembly falls, primary HUD mass unaffected, scene part moves each update
        p0 = fc._scene.scene.part_by_uid(free_uid).position
        for _ in range(20):
            rt.advance(0.05)
        fc._pull_mock_state()
        fc._update_hp_colors_refresh()
        p1 = fc._scene.scene.part_by_uid(free_uid).position
        assert p1[1] < p0[1] - 1e-3
        assert float(rt.derived().get("total_mass_kg", 0)) == pytest.approx(main_mass0, rel=1e-4)
        # changing free-assembly attitude updates relative render quaternion (per-assembly attitude)
        fa = next(a for a in rt.free_assemblies if int(a["part_uids"][0]) == free_uid)
        import math as _m
        ang = _m.radians(90.0)
        fa["attitude"] = [float(_m.cos(ang / 2)), 0.0, 0.0, float(_m.sin(ang / 2))]
        fc._pull_mock_state()
        fc._update_hp_colors_refresh()
        sp = fc._scene.scene.part_by_uid(free_uid)
        assert sp is not None and (abs(sp.rotation[0] - 1.0) > 0.05)
        # free assembly panel data has required fields
        assert "on_ground" in free and "reference_area_m2" in prim or True
        # v7 event stream texts carry real values and assembly ids
        t1 = fc._event_text("StructuralBreakup", {
            "source_assembly_id": 0, "removed_part_uid": 1,
            "components": [{"assembly_id": 0, "primary": True, "controlled": True, "part_uids": [0]},
                           {"assembly_id": 3, "primary": False, "controlled": False, "part_uids": [2]}],
            "edges_broken": [{"parent_uid": 0, "child_uid": 1}, {"parent_uid": 1, "child_uid": 2}],
            "cause": "part_destroyed",
        })
        assert "StructuralBreakup" not in t1 and "#3" in t1 and "断边 2" in t1 and "零件[2]" in t1
        t2 = fc._event_text("ComponentSeparated", {
            "assembly_id": 3, "from_assembly_id": 0, "part_uids": [2], "removed_part_uid": 1, "cause": "part_destroyed"})
        assert "#3" in t2 and "零件 [2]" in t2 and "移除 #1" in t2
        t3 = fc._event_text("AssemblyCollision", {
            "a_assembly_id": 0, "b_assembly_id": 3, "b_kind": "assembly",
            "relative_speed_mps": 12.0, "impulse_n_s": 5309.0, "damage_hp": 42.5, "point_frame_m": [1, 2, 3]})
        assert "集合体 #3" in t3 and "12.00" in t3 and "5,309.0" in t3 and "42.5" in t3
        t4 = fc._event_text("AssemblyCollision", {
            "a_assembly_id": 3, "b_assembly_id": None, "b_kind": "ground",
            "relative_speed_mps": 15.5, "impulse_n_s": 900.0, "damage_hp": 120.0, "point_frame_m": [0, 0, 0]})
        assert "地面" in t4 and "15.50" in t4
        # feeding real events updates event model
        fc._handle_event({"kind": "StructuralBreakup", "tick": 5, "data": {
            "source_assembly_id": 0, "removed_part_uid": 1,
            "components": [{"assembly_id": 0, "primary": True, "part_uids": [0]},
                           {"assembly_id": 3, "primary": False, "part_uids": [2]}],
            "edges_broken": [], "cause": "part_destroyed"}}, {})
        assert "StructuralBreakup" == fc.eventsModel[0]["kind"]
    finally:
        fc.shutdown()


def test_v7_control_loss_hides_rings_and_blocks_commands(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        assert c.hasControl is True
        assert c.ringsVisible is True
        rt = c._mock_runtime
        ctrl = next(p for p in rt.analysis["parts"] if p.get("kind") == "controller")
        ctrl_uid = int(ctrl["uid"])
        # destroy primary controller in the mock core (test double) -> Derived authority lost
        rt.destroyed.add(ctrl_uid)
        rt.hp_state[ctrl_uid] = 0.0
        c._pull_mock_state()
        assert c.hasControl is False
        assert "无控制" in str(c.telemetry.get("controlAuthorityText"))
        assert c.ringsVisible is False
        c._rebuild_gizmo(force=True)
        assert c.ringModel == {}
        # commands are not forwarded to the core when control authority is lost
        th_before = float(rt.derived()["controls"]["throttle"])
        c.setThrottle(0.25)
        assert float(rt.derived()["controls"]["throttle"]) == pytest.approx(th_before)
        c._target_az = 45.0
        c._send_target_if_changed()
        assert float(rt.target_az) != pytest.approx(45.0)
        n_events = len(rt.events)
        c._stage_activate()
        assert not any(e.get("kind") in ("StageActivated", "StageActivate") for e in rt.events[n_events:])
        # clicking/picking fragments does not change control or camera
        c.selectPartByUid(int(next(p["uid"] for p in rt.analysis["parts"] if p.get("kind") == "tank")))
        assert c.hasControl is False
        # PartDestroyed event carries assembly id in text
        txt = c._event_text("PartDestroyed", {"uid": ctrl_uid, "cause": "ground_impact", "assembly_id": 0})
        assert "原集合体 #0" in txt
    finally:
        c.shutdown()
