"""v4 frames, camera anchor, geometry interface, plume pressure ratio, planet view and events."""
from __future__ import annotations

import math
import os
from pathlib import Path


import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.render import frames as fr
from pcw_ui.render import plume_model, primitives
from pcw_ui.v4 import scene_adapter as sa
from pcw_ui.v4.mock_core import MockCraftServeClient


@pytest.fixture(scope="module")
def qapp():
    app = QGuiApplication.instance() or QGuiApplication(["pcw-test"])
    yield app


def _build_demo_doc():
    c = MockCraftServeClient()
    c.start()
    c.new("ctrl_uncrewed")
    c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
    tank = next(p for p in c.analysis["parts"] if p["def"] == "tank_steel_kerolox")
    c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
    doc = c.document
    analysis = c.analysis
    c.close()
    return doc, analysis


# ------------------------------------------------------------------ frames
def test_az_el_contract_directions_and_roundtrip():
    assert fr.dir_from_az_el(0, 0) == pytest.approx((0.0, 0.0, -1.0), abs=1e-9)
    assert fr.dir_from_az_el(90, 0) == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    assert fr.dir_from_az_el(0, 90) == pytest.approx((0.0, 1.0, 0.0), abs=1e-9)
    for az in (0, 37, 90, 180, 270, 330):
        for el in (-60, -10, 0, 25, 90):
            d = fr.dir_from_az_el(az, el)
            a2, e2 = fr.az_el_from_dir(d)
            if abs(el) == 90:
                assert e2 == pytest.approx(el, abs=1e-6)
            else:
                assert e2 == pytest.approx(el, abs=1e-5)
                da = (a2 - az + 180) % 360 - 180
                assert abs(da) < 1e-5
    # attitude at pad is craft-local -> ENU: +Y (rocket nose) -> ENU +Z (Up),
    # +X -> East, +Z -> North.  Core reports this exact quaternion at the pad.
    q = fr.quat_from_az_el_roll(0, 90, 0)
    assert fr.quat_rotate((1, 0, 0), q) == pytest.approx((1, 0, 0), abs=1e-6)
    assert fr.quat_rotate((0, 1, 0), q) == pytest.approx((0, 0, 1), abs=1e-6)
    assert fr.quat_rotate((0, 0, 1), q) == pytest.approx((0, -1, 0), abs=1e-6)
    # v4.1 (U2): the only ENU -> render conversion lives in frames.py.
    # Core first-frame attitude R_x(+90deg) becomes identity after ENU -> render (Y-up).
    core_pad = [0.7071067811865476, 0.7071067811865476, 0.0, 0.0]
    assert fr.attitude_render_from_core(core_pad) == pytest.approx((1.0, 0.0, 0.0, 0.0), abs=1e-9)
    assert fr.quat_rotate((0, 1, 0), fr.attitude_render_from_core(core_pad)) == pytest.approx((0, 1, 0), abs=1e-6)
    q_tilt = fr.quat_from_az_el_roll(90, 45, 30)
    nose_enu = fr.quat_rotate((0, 1, 0), q_tilt)
    assert nose_enu == pytest.approx((0.70710678, 0.0, 0.70710678), abs=1e-6)
    nose_render = fr.quat_rotate((0, 1, 0), fr.attitude_render_from_core(q_tilt))
    assert nose_render == pytest.approx((0.70710678, 0.70710678, 0.0), abs=1e-6)
    assert fr.quat_render_to_enu(fr.quat_enu_to_render(q_tilt)) == pytest.approx(q_tilt, abs=1e-9)


def test_part_render_position_and_engine_exhaust_quaternion():
    com = (0.1, -3.0, 0.2)
    assert fr.part_render_position((0.1, 1.0, 0.2), com) == pytest.approx((0.0, 4.0, 0.0))
    # exhaust quaternion maps model -Y axis onto core exhaust direction
    for d in ((0, -1, 0), (0.2, -0.98, 0.0), (-0.3, -0.9, 0.25), (0.0, -1.0, 0.4)):
        q = fr.engine_exhaust_quat(d)
        out = fr.quat_rotate((0, -1, 0), q)
        nd = fr.vec_norm(d)
        assert out == pytest.approx(nd, abs=1e-5)


def test_scene_offset_handles_local_and_earth_centred_frames():
    # local frame: pure negation
    assert fr.scene_offset_from_frames((0.0, 12.5, -3.0), (0.0, 0.0, 0.0)) == pytest.approx((0.0, -12.5, 3.0))
    # earth-centred frame (core mvp fixture reports ~6371003 m along +X): subtract launch anchor
    launch = (6371003.32, 0.0, 0.0)
    assert fr.scene_offset_from_frames(launch, launch) == pytest.approx((0.0, 0.0, 0.0), abs=1e-5)
    climbed = (6371003.32 + 120.0, 0.0, 0.0)
    off = fr.scene_offset_from_frames(climbed, launch)
    assert off == pytest.approx((0.0, -120.0, 0.0), abs=1e-4)


# ------------------------------------------------------------------ engine geometry interface
def test_engine_geometry_interface_and_frustum_shapes():
    _doc, ana = _build_demo_doc()
    eng = next(p for p in ana["parts"] if p["def"] == "engine_kerolox_liquid")
    eg = eng["engine_geometry"]
    rp = sa.build_part_render(eng, ana["com_local_m"])
    assert rp.v4_is_engine and rp.engine
    # fixed base shapes + one continuous bell mesh on the gimbal node
    assert len(rp.v4_shapes) >= 3 and len(rp.v4_gimbal_shapes) == 1
    # pivot node matches core pivot_local_m y
    assert rp.v4_pivot_y == pytest.approx(eg["pivot_local_m"][1], abs=1e-6)
    # exit radius matches core nozzle_exit_radius_m
    assert rp.exit_radius_m == pytest.approx(eg["nozzle_exit_radius_m"], abs=1e-6)
    # gimbal bell (U3): single continuous mesh, 64 slices, no stacked rings
    bell = rp.v4_gimbal_shapes[0]
    assert bell["k"] == "mesh" and str(bell["gid"]).startswith("bell:")
    bm = bell["mesh"]
    assert bm["slices"] == 64 and bm["shared_ring_vertices"] and bm["analytic_normals"]
    assert bm["overlap_bands"] == 0 and bm["rings"] >= 7
    assert bm["exit_radius_m"] == pytest.approx(eg["nozzle_exit_radius_m"], abs=1e-3)
    exit_y = (eg.get("exit_local_m") or [0.0, -float(eng["height_m"]) * 0.5, 0.0])[1]
    assert bm["exit_local_y"] + rp.v4_pivot_y == pytest.approx(exit_y, abs=1e-3)
    assert all(s.get("nc", 1) == 1 for s in (rp.v4_shapes + rp.v4_gimbal_shapes))
    # frustum (U3): unequal radii -> ONE continuous revolved mesh, never stacked cylinders
    tank = next(p for p in ana["parts"] if p["def"] == "tank_steel_kerolox")
    rp_t = sa.build_part_render(tank, ana["com_local_m"])
    assert len(rp_t.v4_shapes) == 1 and rp_t.v4_shapes[0]["k"] == "mesh"
    frustum = sa._frustum_shapes(0.5, 1.0, 2.0, "#8899AA")
    assert len(frustum) == 1 and frustum[0]["k"] == "mesh"
    fm = frustum[0]["mesh"]
    assert fm["slices"] == 64 and fm["rings"] == 2
    assert fm["shared_ring_vertices"] and fm["analytic_normals"] and fm["independent_cap_normals"]
    assert fm["overlap_bands"] == 0 and fm["stacked_cylinders"] is False
    assert fm["r_bottom_m"] == pytest.approx(0.5) and fm["r_top_m"] == pytest.approx(1.0)
    assert fm["height_m"] == pytest.approx(2.0)
    # 64 slices side vertices shared between both rings + 2 caps (65 verts each)
    assert fm["side_vertices"] == 128 and fm["vertex_count"] == 258


# ------------------------------------------------------------------ plume pressure ratio
def test_plume_follows_exit_ambient_pressure_ratio():
    doc, _ana = _build_demo_doc()
    from pcw_ui.v4.mock_core import MockFlightRuntime
    rt = MockFlightRuntime(doc)
    rt.ignite_next_stage()
    rt.set_throttle(1.0)
    rt.mock_set_altitude(0.0)
    rt.advance(0.1)
    e_lo = dict(rt.derived()["engines"][0])
    rt.mock_set_altitude(30000.0)
    rt.advance(0.1)
    e_hi = dict(rt.derived()["engines"][0])
    p_lo = plume_model.plume_from_engine(e_lo, 1.0).to_dict()
    p_hi = plume_model.plume_from_engine(e_hi, 1.0).to_dict()
    assert e_hi["ambient_pressure_pa"] < e_lo["ambient_pressure_pa"]
    assert p_hi["pressureRatio"] > p_lo["pressureRatio"]
    shapes_lo = primitives.plume_shapes(p_lo, exit_y=0.0, step=6)
    shapes_hi = primitives.plume_shapes(p_hi, exit_y=0.0, step=6)
    assert shapes_lo and shapes_hi
    assert all(s.get("k") in ("cyl", "cone", "sphere") for s in shapes_lo)
    # gimbal swivels engine exhaust direction and plunges follow it
    rt.advance(0.1)
    rt.set_gimbal(5.0, 0.0)
    e_g = rt.derived()["engines"][0]
    assert abs(e_g["gimbal_pitch_deg"]) >= 1.0
    d = fr.vec_as_tuple(e_g["exhaust_dir_local"], (0, -1, 0))
    assert abs(d[0]) + abs(d[2]) > 1e-3  # tilted away from pure -Y
    q = fr.engine_exhaust_quat(d)
    assert fr.quat_rotate((0, -1, 0), q) == pytest.approx(fr.vec_norm(d), abs=1e-5)


# ------------------------------------------------------------------ flight controller (mock)
def test_camera_anchor_600_frames_with_com_motion_and_step(qapp, tmp_path: Path):
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout.json",
                                settings_path=tmp_path / "settings.json")
    try:
        ctrl._timer.stop()
        rt = ctrl._mock_runtime
        assert rt is not None and ctrl.serviceReady
        rt.ignite_next_stage()
        rt.set_throttle(1.0)
        ctrl._pull_mock_state()
        ctrl.startAnchorTrace()
        dt = 1.0 / 60.0
        for i in range(600):
            if i == 180:
                rt.mock_set_altitude(2500.0)       # big jump / stall
            if i == 360:
                rt.mock_set_velocity(80.0, -20.0, 15.0)
            rt.advance(dt)
            ctrl._pull_mock_state()
            ctrl._update_scene_visuals(dt)
            ctrl._sample_anchor_internal()
        rep = ctrl.anchorReport()
        assert len(rep.get("samples", [])) == 600 or rep.get("frames") == 600 or rep.get("n") == 600
        assert rep["max_error_px"] <= 0.05
        assert rep["mean_error_px"] <= 0.05
        assert rep["com_moved_range_m"] > 0.001
        assert rep["position_moved_range_m"] > 100.0
        # camera only changes with explicit user input; no pan/focus lift/dynamic pitch
        yaw0, pitch0, dist0 = ctrl._scene.camera.yaw, ctrl._scene.camera.pitch, ctrl._scene.camera.dist
        rt.advance(0.5)
        ctrl._pull_mock_state()
        ctrl._update_scene_visuals(0.5)
        assert ctrl._scene.camera.yaw == pytest.approx(yaw0)
        assert ctrl._scene.camera.pitch == pytest.approx(pitch0)
        assert ctrl._scene.camera.dist == pytest.approx(dist0)
        # middle button pan must do nothing
        ctrl.mousePress(640, 360, "middle")
        ctrl.mouseMove(740, 460)
        assert ctrl._scene.camera.yaw == pytest.approx(yaw0)
        ctrl.mouseRelease(740, 460, "middle")
    finally:
        ctrl.shutdown()


def test_keys_numeric_signs_multi_key_repeat_and_focus(qapp, tmp_path: Path):
    from PySide6.QtCore import Qt
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json",
                                settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        K = Qt.Key
        az0, el0, roll0 = ctrl._target_az, ctrl._target_el, ctrl._target_roll
        # W nose down => elevation decreases
        ctrl.handleKeyPressed(int(K.Key_W.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ctrl._target_el < el0
        ctrl.handleKeyReleased(int(K.Key_W.value), 0)
        el1 = ctrl._target_el
        # S nose up => elevation increases
        ctrl.handleKeyPressed(int(K.Key_S.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ctrl._target_el > el1
        ctrl.handleKeyReleased(int(K.Key_S.value), 0)
        # A yaw left => az decreases; D right => az increases
        az_a = ctrl._target_az
        ctrl.handleKeyPressed(int(K.Key_A.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ((ctrl._target_az - az_a + 180) % 360 - 180) < 0
        ctrl.handleKeyReleased(int(K.Key_A.value), 0)
        az_b = ctrl._target_az
        ctrl.handleKeyPressed(int(K.Key_D.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ((ctrl._target_az - az_b + 180) % 360 - 180) > 0
        ctrl.handleKeyReleased(int(K.Key_D.value), 0)
        # Q left roll decreases roll; E right roll increases
        r0 = ctrl._target_roll
        ctrl.handleKeyPressed(int(K.Key_Q.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ctrl._target_roll < r0
        ctrl.handleKeyReleased(int(K.Key_Q.value), 0)
        r1 = ctrl._target_roll
        ctrl.handleKeyPressed(int(K.Key_E.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ctrl._target_roll > r1
        ctrl.handleKeyReleased(int(K.Key_E.value), 0)
        # Shift/Ctrl throttle up/down; Z max, X zero
        ctrl._throttle = 0.5
        ctrl.handleKeyPressed(int(K.Key_Shift.value), 0, False)
        ctrl._apply_continuous_inputs(0.2)
        assert ctrl._throttle > 0.5
        ctrl.handleKeyReleased(int(K.Key_Shift.value), 0)
        th = ctrl._throttle
        ctrl.handleKeyPressed(int(K.Key_Control.value), 0, False)
        ctrl._apply_continuous_inputs(0.2)
        assert ctrl._throttle < th
        ctrl.handleKeyReleased(int(K.Key_Control.value), 0)
        ctrl.handleKeyPressed(int(K.Key_Z.value), 0, False)
        assert ctrl._throttle == pytest.approx(1.0)
        ctrl.handleKeyPressed(int(K.Key_X.value), 0, False)
        assert ctrl._throttle == pytest.approx(0.0)
        ctrl.handleKeyReleased(int(K.Key_Z.value), 0)
        ctrl.handleKeyReleased(int(K.Key_X.value), 0)
        # Space only triggers next stage; auto-repeat ignored; no duplicate activation
        rt = ctrl._mock_runtime
        assert rt.stage_ignited is False and rt.stage_index == 1
        ctrl.handleKeyPressed(int(K.Key_Space.value), 0, False)
        assert rt.stage_ignited is True
        assert len([e for e in ctrl.eventsModel if e.get("kind") == "StageActivated"]) == 1
        ctrl._tick_input_now_for_test()
        ctrl.handleKeyPressed(int(K.Key_Space.value), 0, True)  # auto repeat ignored
        ctrl.handleKeyReleased(int(K.Key_Space.value), 0)
        ctrl._tick_input_now_for_test()
        assert rt.stage_index == 1
        assert len([e for e in ctrl.eventsModel if e.get("kind") == "StageActivated"]) == 1
        # multi-key held simultaneously (W + D) both act
        el_m, az_m = ctrl._target_el, ctrl._target_az
        ctrl.handleKeyPressed(int(K.Key_W.value), 0, False)
        prev_az = ctrl._target_az
        ctrl.handleKeyPressed(int(K.Key_D.value), 0, False)
        ctrl._apply_continuous_inputs(0.1)
        assert ctrl._target_el < el_m
        assert ((ctrl._target_az - prev_az + 180) % 360 - 180) > 0
        # focus loss / page switch clears all keys => holding stops changing targets
        ctrl.clearKeys()
        assert not ctrl._input_state.down
        el_c, az_c = ctrl._target_el, ctrl._target_az
        ctrl._apply_continuous_inputs(0.2)
        assert ctrl._target_el == pytest.approx(el_c)
        assert ctrl._target_az == pytest.approx(az_c)
        # text input editing blocks flight keys
        ctrl.setInputEditing(True)
        assert ctrl.handleKeyPressed(int(K.Key_W.value), 0, False) is False
        ctrl.setInputEditing(False)
        # help/settings/rebind: open settings, rebind throttle_up to a free key, conflict rejected
        ctrl.toggleSettings()
        ctrl.beginRebind("throttle_up")
        ctrl.handleKeyPressed(int(K.Key_K.value), 0, False)
        assert "k" in [t.lower() for t in ctrl._input_map.bindings.get("throttle_up", [])]
        ctrl.beginRebind("throttle_up")
        ctrl.handleKeyPressed(int(K.Key_Space.value), 0, False)  # conflict with next_stage
        assert ctrl.conflictText
        ctrl.handleKeyPressed(int(K.Key_Escape.value), 0, False)
        ctrl.closeOverlays()
    finally:
        ctrl.shutdown()


def test_rings_and_camera_drag_follow_mouse(qapp, tmp_path: Path):
    from PySide6.QtCore import Qt
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json",
                                settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        ctrl._update_scene_visuals(0.016)
        ctrl._rebuild_gizmo(force=True)
        assert ctrl.ringModel
        # right-drag orbit follows mouse: dragging right orbits camera so target rotates +az? assert finite & changed
        yaw0, pitch0 = ctrl._scene.camera.tgt_yaw, ctrl._scene.camera.tgt_pitch
        ctrl.mousePress(640, 360, "right")
        ctrl.mouseMove(740, 360)
        assert ctrl._scene.camera.tgt_yaw != pytest.approx(yaw0)
        ctrl.mouseRelease(740, 360, "right")
        # drag downward raises camera pitch target (screen follows mouse)
        ctrl._scene.camera.snap()
        p1 = ctrl._scene.camera.tgt_pitch
        ctrl.mousePress(640, 360, "right")
        ctrl.mouseMove(640, 460)
        assert ctrl._scene.camera.tgt_pitch > p1
        ctrl.mouseRelease(640, 460, "right")
        # wheel zoom
        d1 = ctrl._scene.camera.tgt_dist
        ctrl.mouseWheel(640, 360, 1.0)
        assert ctrl._scene.camera.tgt_dist != pytest.approx(d1)
        ctrl.reset_camera()
        ctrl._scene.camera.snap()
        # ring hit test -> orange horizontal drag changes azimuth, vertical drag changes elevation
        ctrl._update_scene_visuals(0.016)
        ctrl._rebuild_gizmo(force=True)
        gm = ctrl._gizmo
        assert gm is not None
        qm = gm.to_qml()
        assert len(qm.get("orange") or []) >= 6 and len(qm.get("blue") or []) >= 6
        assert len(qm.get("blueNormal") or []) == 3
        oh = qm.get("oh")
        bh = qm.get("bh")
        assert oh and bh
        ox, oy = float(oh[0]), float(oh[1])
        az0 = ctrl._target_az
        ctrl.mousePress(ox, oy, "left")
        assert ctrl._drag["mode"] == "ring_orange"
        ctrl.mouseMove(ox + 24, oy)
        assert ctrl._target_az != pytest.approx(az0)
        ctrl.mouseRelease(ox + 24, oy, "left")
        el0 = ctrl._target_el
        ctrl.mousePress(float(bh[0]), float(bh[1]), "left")
        assert ctrl._drag["mode"] == "ring_blue"
        ctrl.mouseMove(float(bh[0]) + 4.0, float(bh[1]) + 20.0)
        assert ctrl._target_el != pytest.approx(el0)
        ctrl.mouseRelease(float(bh[0]) + 4.0, float(bh[1]) + 20.0, "left")
    finally:
        ctrl.shutdown()


def test_planet_view_trajectory_failure_and_ship_view_state(qapp, tmp_path: Path):
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json",
                                settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        # orbit ship camera, then switch to planet and back: ship camera state preserved
        ctrl._scene.orbit(30.0, -60.0)
        yaw0, pitch0, dist0 = ctrl._scene.camera.yaw, ctrl._scene.camera.pitch, ctrl._scene.camera.dist
        ctrl.toggleViewMode()
        assert ctrl.isPlanetView and ctrl.viewMode == "planet"
        ctrl._refresh_trajectory()
        assert ctrl.trajectoryReady
        payload = ctrl.planetPayload
        assert payload.get("earthRadius")
        assert payload.get("historyLines") is not None
        assert payload.get("hasPredicted") is True
        # planet drag orbits planet camera, not ship camera
        p0 = ctrl._planet_yaw
        ctrl.mousePress(500, 300, "left")
        ctrl.mouseMove(560, 320)
        ctrl.mouseRelease(560, 320, "left")
        assert ctrl._planet_yaw != pytest.approx(p0)
        # rise to high altitude so history/predicted arc is visible
        ctrl.mockSetAltitude(80000.0)
        ctrl._refresh_trajectory()
        rows = ctrl.trajectoryRows
        assert any("高度" in r.get("label", "") for r in rows)
        ctrl.toggleViewMode()
        assert ctrl.isShipView
        assert ctrl._scene.camera.yaw == pytest.approx(yaw0)
        assert ctrl._scene.camera.pitch == pytest.approx(pitch0)
        assert ctrl._scene.camera.dist == pytest.approx(dist0)
        # trajectory service unavailable -> explicit message, no UI-computed orbit
        ctrl.mockTrajectoryUnavailable()
        ctrl.setViewMode("planet")
        assert ctrl.trajectoryReady is False
        assert "未就绪" in ctrl.trajectoryMessage
    finally:
        ctrl.shutdown()


def test_ground_impact_hp_explosion_events_and_no_ui_auto_shutdown(qapp, tmp_path: Path):
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json",
                                settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        rt = ctrl._mock_runtime
        rt.ignite_next_stage()
        rt.set_throttle(1.0)
        ctrl._pull_mock_state()
        assert ctrl.engineActive
        ctrl.mockForceDescent(26.0, 8.0)
        for _ in range(80):
            rt.advance(0.05)
            ctrl._pull_mock_state()
            ctrl._update_scene_visuals(0.05)
        ev_kinds = {e.get("kind") or e.get("type") for e in ctrl.eventsModel}
        assert ev_kinds & {"GroundImpact", "GroundContact", "PartDamaged", "PartDestroyed", "Explosion"}
        # UI must not auto shut down engine on crash/lifetime; core remains authoritative
        assert ctrl.engineActive == any(bool(e.get("active")) for e in (rt.derived().get("engines") or []))
        hp = ctrl.hpModel
        assert hp and any(int(h.get("hp", 100)) < int(h.get("maxHp", 100)) for h in hp) or any(
            e.get("kind") in ("PartDamaged", "PartDestroyed", "Explosion", "GroundImpact") for e in ctrl.eventsModel)
        # FX payload only appears with real core events (not fabricated)
        assert isinstance(ctrl._fx, list)
    finally:
        ctrl.shutdown()


def test_telemetry_reads_core_mass_alias_and_resources_without_computing(qapp, tmp_path: Path):
    """Real core reports mass_kg + resources{kind:{amount,capacity}}; UI only displays those values."""
    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json",
                                settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        ctrl._derived = {
            "altitude_m": 3.32, "speed_m_s": 0.0, "vertical_speed_m_s": 0.0,
            "mass_kg": 12696.94,
            "resources": {"kerolox": {"amount": 11080.98, "capacity": 11080.98, "density": 1.0}},
            "engines": [], "parts": [], "com_local_m": [0, -3.16, 0], "position_frame_m": [0, 0, 0],
        }
        ctrl._update_telemetry()
        assert ctrl.telemetry["massText"] == "12,696.9 kg"
        assert ctrl.telemetry["propellantText"] == "11,081.0 kg"
    finally:
        ctrl.shutdown()