"""v4.1 (07 fix) acceptance tests: U2 orientation, U3 continuous mesh, U4 full-ring handles/clamp, U5 occupancy locks."""
from __future__ import annotations

import math
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.render import frames as fr
from pcw_ui.v4 import mesh as m
from pcw_ui.v4 import scene_adapter as sa
from pcw_ui.v4.design_page import DesignPageController
from pcw_ui.v4.mock_core import MockCraftServeClient, node_occupancy_map
from pcw_ui.v4.craft_protocol import CraftServeError


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v41-test"])


def _demo_ctrl(tmp_path: Path, *, build: bool = True) -> DesignPageController:
    c = DesignPageController(None, mock=True, width=1280, height=720,
                             layout_path=tmp_path / "layout.json")
    if build:
        c.buildDemoCraft()
    else:
        c.newCraft()
    return c


def _cam_state(cam):
    return (cam.yaw, cam.pitch, cam.dist, cam.tgt_yaw, cam.tgt_pitch, cam.tgt_dist, cam.focus_lift,
            *cam.cur_target, *cam.tgt_local_offset)


def _ring_center3(ctrl: DesignPageController, kind: str):
    r = next(r for r in ctrl._handle_rings if r["kind"] == kind)
    return tuple(float(v) for v in r["center3"])


def _ring_pts(ctrl: DesignPageController, kind: str):
    ring = next(r for r in ctrl.handleRings if r["kind"] == kind)
    return ring, [p for p in ring["points"] if p]


def _dist_to_polyline(pt, pts):
    px, py = pt
    best = 1e18
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy
        t = 0.0 if L2 <= 1e-12 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
        qx, qy = ax + vx * t, ay + vy * t
        best = min(best, math.hypot(px - qx, py - qy))
    return best


# ---------------------------------------------------------------------- U2
def test_u2_core_enu_attitude_to_render_axis_single_conversion():
    # Core pad attitude is craft-local -> ENU R_x(+90deg); render axes need identity (nose +Y up).
    core = [0.7071067811865476, 0.7071067811865476, 0.0, 0.0]
    q_render = fr.attitude_render_from_core({"attitude": core})
    assert q_render == pytest.approx((1.0, 0.0, 0.0, 0.0), abs=1e-9)
    for axis, exp in (((1, 0, 0), (1, 0, 0)), ((0, 1, 0), (0, 1, 0)), ((0, 0, 1), (0, 0, 1))):
        assert fr.quat_rotate(axis, q_render) == pytest.approx(exp, abs=1e-6)
    # arbitrary attitude: nose direction from az/el/roll, converted once to render axes
    for az, el, roll in ((0, 90, 0), (90, 45, 30), (215, 20, -70), (310, -15, 12)):
        q_enu = fr.quat_from_az_el_roll(az, el, roll)
        nose_enu = fr.quat_rotate((0, 1, 0), q_enu)
        ca, sa, ce, se = math.cos(math.radians(az)), math.sin(math.radians(az)), math.cos(math.radians(el)), math.sin(math.radians(el))
        assert nose_enu == pytest.approx((ce * sa, ce * ca, se), abs=1e-6)
        q_r = fr.attitude_render_from_core(q_enu)
        # render frame is ENU rotated -90deg about X: ENU (E,N,U) -> render (E,U,S)
        exp_render = (nose_enu[0], nose_enu[2], -nose_enu[1])
        assert fr.quat_rotate((0, 1, 0), q_r) == pytest.approx(exp_render, abs=1e-6)
        assert fr.quat_render_to_enu(q_r) == pytest.approx(q_enu, abs=1e-6)
    # every yaw keeps a level pad nose straight up in render axes (pad is invariant under yaw at el=90)
    for az in range(0, 360, 45):
        q_r = fr.attitude_render_from_core(fr.quat_from_az_el_roll(az, 90, 0))
        assert fr.quat_rotate((0, 1, 0), q_r) == pytest.approx((0, 1, 0), abs=1e-5)


def test_u2_mock_core_reports_real_enu_attitude_and_flight_renders_upright(qapp, tmp_path: Path):
    c = MockCraftServeClient()
    c.start()
    try:
        r = c.new("ctrl_uncrewed")
        c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in c.analysis["parts"] if p["def"] == "tank_steel_kerolox")
        c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        doc = c.document
    finally:
        c.close()
    from pcw_ui.v4.mock_core import MockFlightRuntime
    rt = MockFlightRuntime(doc)
    att = rt.derived()["attitude"]
    assert att == pytest.approx([0.7071067811865476, 0.7071067811865476, 0.0, 0.0], abs=1e-6)
    assert fr.attitude_render_from_core(rt.derived()) == pytest.approx((1.0, 0.0, 0.0, 0.0), abs=1e-9)

    from pcw_ui.v4.flight_page import FlightPageController
    ctrl = FlightPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "l.json", settings_path=tmp_path / "s.json")
    try:
        ctrl._timer.stop()
        ctrl._pull_mock_state()
        ctrl._update_scene_visuals(0.016)
        assert ctrl._derived["attitude"] == pytest.approx([0.7071067811865476, 0.7071067811865476, 0.0, 0.0], abs=1e-6)
        assert ctrl._quat_att == pytest.approx((1.0, 0.0, 0.0, 0.0), abs=1e-8)
        assert ctrl._scene._rocket_quat == pytest.approx((1.0, 0.0, 0.0, 0.0), abs=1e-8)
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------------- U3
def test_u3_frustum_single_continuous_shared_vertices_analytic_normals():
    m.clear_mesh_specs()
    # unequal frustum: one band between two rings, 64 slices, shared vertices
    gid, mesh, stats = m.get_frustum_mesh(1.2, 0.6, 3.5)
    assert stats["slices"] == 64 and stats["rings"] == 2
    assert stats["shared_ring_vertices"] and stats["analytic_normals"]
    assert stats["overlap_bands"] == 0 and stats["stacked_cylinders"] is False
    assert stats["side_vertices"] == 64 * 2 and stats["vertex_count"] == 64 * 2 + 65 * 2
    assert stats["contains_seam_duplicate_ring"] is False
    # side ring vertices are used by both adjacent bands (single band) with no duplicate seam
    verts, normals, idx = mesh["vertices"], mesh["normals"], mesh["indices"]
    assert len(mesh["indices"]) == 256 * 3  # 2*64 side tris + 2*64 cap tris
    side_ids = set(idx[: 2 * 64 * 3])
    assert side_ids == set(range(128))
    # every side vertex normal is analytic: (1, -dr/dy) radial normalized
    drdy = (0.6 - 1.2) / 3.5
    nr, ny, _ = m._normalize((1.0, -drdy, 0.0))
    for i in range(128):
        r = 1.2 if i < 64 else 0.6
        c, s = math.cos(2 * math.pi * (i % 64) / 64), math.sin(2 * math.pi * (i % 64) / 64)
        assert math.isclose(verts[i][0], r * c, abs_tol=1e-9)
        assert math.isclose(verts[i][1], -1.75 if i < 64 else 1.75, abs_tol=1e-9)
        assert math.isclose(verts[i][2], r * s, abs_tol=1e-9)
        assert normals[i] == pytest.approx((nr * c, ny, nr * s), abs=1e-9)
        assert math.hypot(*normals[i]) == pytest.approx(1.0, abs=1e-9)
    # cap vertices carry independent +-Y normals (not blended into the side)
    for i in range(128, len(normals)):
        assert normals[i][0] == 0.0 and normals[i][2] == 0.0 and abs(normals[i][1]) == 1.0
    # cone-like end (r_top = 0) and equal radii both stay single continuous meshes
    g2, mesh2, st2 = m.get_frustum_mesh(1.0, 0.0, 2.0)
    assert st2["slices"] == 64 and st2["overlap_bands"] == 0 and st2["r_top_m"] == 0.0
    g3, mesh3, st3 = m.get_frustum_mesh(0.8, 0.8, 1.0)
    assert st3["rings"] == 2 and st3["analytic_normals"] and st3["overlap_bands"] == 0
    # bell: 64 slices, >=48 required (we use 64), shared rings, no caps, analytic normals
    bgid, bmesh, bst = m.get_bell_mesh(0.18, -0.6, 0.12, 0.34, 0.198)
    assert bst["slices"] == 64 and bst["rings"] >= 7
    assert bst["shared_ring_vertices"] and bst["analytic_normals"] and bst["overlap_bands"] == 0
    assert bst["cap_vertices"] == 0 and bst["side_vertices"] == bst["rings"] * 64
    assert all(math.isclose(math.sqrt(sum(v * v for v in n)), 1.0, abs_tol=1e-9) for n in bmesh["normals"])


def test_u3_scene_adapter_uses_single_mesh_no_yellow_handle_shapes(qapp, tmp_path: Path):
    c = MockCraftServeClient()
    c.start()
    try:
        c.new("ctrl_uncrewed")
        c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in c.analysis["parts"] if p["def"] == "tank_steel_kerolox")
        c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        ana = c.analysis
    finally:
        c.close()
    tank_row = next(p for p in ana["parts"] if p["def"] == "tank_steel_kerolox")
    rp = sa.build_part_render(tank_row, ana["com_local_m"])
    assert len(rp.v4_shapes) == 1 and rp.v4_shapes[0]["k"] == "mesh"
    assert rp.v4_shapes[0]["mesh"]["slices"] == 64
    eng = next(p for p in ana["parts"] if p["def"] == "engine_kerolox_liquid")
    rep = sa.build_part_render(eng, ana["com_local_m"])
    assert len(rep.v4_gimbal_shapes) == 1 and rep.v4_gimbal_shapes[0]["k"] == "mesh"
    assert all(s["k"] not in ("cone",) for s in rep.v4_shapes + rep.v4_gimbal_shapes)
    # design selection emits NO yellow handle shapes (all handles live in the screen-space overlay)
    ctrl = _demo_ctrl(tmp_path)
    try:
        for uid in [p["uid"] for p in ctrl.partsModel]:
            ctrl.selectPart(uid)
            ctrl._refresh_overlays()
            sc = ctrl._scene
            payload = getattr(sc.bridge, "_parts_json", "")
            assert "FFD166" not in payload
            assert "handle" not in payload.lower()
            assert len(ctrl._handles) <= 1  # at most the single height handle
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------------- U4
def test_u4_all_360_ring_points_hit_by_polyline_distance(qapp, tmp_path: Path):
    ctrl = _demo_ctrl(tmp_path, build=False)  # single controller: both ends free
    try:
        ctrl._show_handles = False  # legacy 360° ring regression: isolate from v5 square-handle knobs
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        for kind in ("top", "bottom"):
            ring, pts = _ring_pts(ctrl, kind)
            assert ring["available"] is True and len(pts) == 97
            assert _dist_to_polyline(pts[0], pts) == pytest.approx(0.0, abs=1e-6)
            # 8 azimuths around the full circle all hit the correct ring
            for ang in range(0, 360, 45):
                i = int(ang / 360.0 * 96)
                p = pts[i]
                ctrl.mousePress(p[0], p[1], "left")
                assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") in (kind, "radius_" + kind), (kind, ang)
                ctrl.cancelDrag(rebuild=False)
                ctrl._refresh_overlays()
                # a point 8 px outside the nearest projected ring point still hits (polyline proximity, not single dot)
                ring2, pts2 = _ring_pts(ctrl, kind)
                cxy = ctrl._scene.camera.project(_ring_center3(ctrl, kind))
                px, py = pts2[i]
                dx, dy = px - cxy[0], py - cxy[1]
                L = math.hypot(dx, dy) or 1.0
                ox, oy = px + 8.0 * dx / L, py + 8.0 * dy / L
                assert _dist_to_polyline((ox, oy), pts2) <= 12.0
                ctrl.mousePress(ox, oy, "left")
                assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") in (kind, "radius_" + kind)
                ctrl.cancelDrag(rebuild=False)
                ctrl._refresh_overlays()
            # 20 px outside the projected ring is NOT a handle grab
            ring3, pts3 = _ring_pts(ctrl, kind)
            cxy = ctrl._scene.camera.project(_ring_center3(ctrl, kind))
            px, py = pts3[0]
            dx, dy = px - cxy[0], py - cxy[1]
            L = math.hypot(dx, dy) or 1.0
            ctrl._show_handles = False  # isolate legacy ring hit test from v5 square-handle knobs
            ctrl._refresh_overlays()
            ctrl.mousePress(px + 20.0 * dx / L, py + 20.0 * dy / L, "left")
            assert not ctrl._drag.get("handle")
            ctrl.mouseRelease(px + 20.0 * dx / L, py + 20.0 * dy / L, "left")
            ctrl._show_handles = False
            ctrl.selectPart(0)
            ctrl._refresh_overlays()
    finally:
        ctrl.shutdown()


def test_u4_radial_drag_signed_projection_cross_axis_clamps_no_flip_no_camera_move(qapp, tmp_path: Path):
    ctrl = _demo_ctrl(tmp_path, build=False)
    try:
        tank_uid = 0
        ctrl.selectPart(tank_uid)
        ctrl._refresh_overlays()
        ring, pts = _ring_pts(ctrl, "bottom")
        center3 = _ring_center3(ctrl, "bottom")
        ring_cxy0 = ctrl._scene.camera.project(center3)
        before_px = max(math.hypot(p[0] - ring_cxy0[0], p[1] - ring_cxy0[1]) for p in pts)
        start = max(pts, key=lambda q: q[0])
        ctrl.mousePress(start[0], start[1], "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") in ("bottom", "radius_bottom")
        C3 = tuple(ctrl._drag["center3"])
        d0 = tuple(ctrl._drag["d0"])
        r0 = float(ctrl._drag["r0"])
        cam = ctrl._scene.camera
        cam0 = _cam_state(cam)
        axis0 = ctrl._scene.camera.project(C3)
        r_min, r_max = 0.15, 5.0
        raw_samples = [r0, 0.8, 0.5, 0.3, 0.1, 0.0, -0.2, -0.5]
        trace = []
        side_dir = (start[0] - axis0[0], start[1] - axis0[1])
        for k, raw in enumerate(raw_samples):
            w = (C3[0] + d0[0] * raw, C3[1] + d0[1] * raw, C3[2] + d0[2] * raw)
            sp = ctrl._scene.camera.project(w)
            ctrl.mouseMove(sp[0], sp[1])
            pv = next(p for p in ctrl._preview_parts if int(p["uid"]) == tank_uid) if ctrl._preview_parts else None
            assert pv is not None
            mk = ctrl.dragHandlePoint
            axis_now = ctrl._scene.camera.project(C3)
            signed_side = (mk[0] - axis_now[0]) * side_dir[0] + (mk[1] - axis_now[1]) * side_dir[1]
            trace.append({"raw": raw, "r": float(pv["r_bottom_m"]), "marker": [round(mk[0], 3), round(mk[1], 3)],
                          "axis": [round(axis_now[0], 3), round(axis_now[1], 3)], "signed_side": round(signed_side, 4)})
            assert axis_now == pytest.approx(axis0, abs=1e-6)
            assert signed_side >= -0.5, "handle must not flip to the opposite side of the axis"
            assert r_min - 1e-4 <= float(pv["r_bottom_m"]) <= r_max + 1e-4
            assert _cam_state(cam) == pytest.approx(cam0, abs=1e-9)
        rs = [t["r"] for t in trace]
        # monotonically decreasing until clamped at r_min, then constant
        assert all(rs[i + 1] <= rs[i] + 1e-4 for i in range(len(rs) - 1))
        assert rs[0] == pytest.approx(r0, abs=1e-3)
        # monotonic clamp: all later samples equal r_min while raw is negative
        neg_vals = [t["r"] for t in trace if t["raw"] <= 0.1]
        assert all(v == pytest.approx(r_min, abs=1e-4) for v in neg_vals)
        # marker screen position matches projected clamped radial world point C + d0*r_min
        last = trace[-1]
        exp_mk = ctrl._scene.camera.project((C3[0] + d0[0] * r_min, C3[1] + d0[1] * r_min, C3[2] + d0[2] * r_min))
        assert last["marker"] == pytest.approx([exp_mk[0], exp_mk[1]], abs=0.05)
        # release commits once to core; preview/core/overlay marker agree
        ctrl.mouseRelease(sp[0], sp[1], "left")
        core_part = next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == tank_uid)
        assert core_part["r_bottom_m"] == pytest.approx(r_min, abs=1e-4)
        assert ctrl._preview_parts is None
        ctrl._refresh_overlays()
        ring_after, pts_after = _ring_pts(ctrl, "bottom")
        # every new projected ring point is at the clamped radius (distance from axis consistent with r_min)
        cxy = ctrl._scene.camera.project(_ring_center3(ctrl, "bottom"))
        max_px = max(math.hypot(p[0] - cxy[0], p[1] - cxy[1]) for p in pts_after)
        assert max_px < before_px * 0.6, "overlay ring must visually shrink to the clamped radius"
        # dragged beyond catalog max is clamped to r_max
        ctrl._refresh_overlays()
        ring2, pts2 = _ring_pts(ctrl, "bottom")
        s2 = max(pts2, key=lambda q: q[0])
        ctrl.mousePress(s2[0], s2[1], "left")
        ctrl.mouseMove(s2[0] + 5000.0, s2[1])
        pv = next(p for p in ctrl._preview_parts if int(p["uid"]) == tank_uid)
        assert pv["r_bottom_m"] == pytest.approx(r_max, abs=1e-3)
        ctrl.mouseRelease(s2[0] + 5000.0, s2[1], "left")
        assert next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == tank_uid)["r_bottom_m"] == pytest.approx(r_max, abs=1e-3)
    finally:
        ctrl.shutdown()


def test_u4_height_handle_signed_clamp_anchor_and_no_camera_move(qapp, tmp_path: Path):
    ctrl = _demo_ctrl(tmp_path, build=False)
    try:
        ctrl._show_handles = False  # exercise legacy U4 height-handle regression path without v5 arrow interception
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        p0 = next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == 0)
        h0 = float(p0["height_m"])
        c0 = tuple(float(v) for v in p0["position_local_m"])
        bottom_plane = c0[1] - h0 * 0.5
        hs = ctrl.handlesModel
        assert len(hs) == 1 and hs[0]["kind"] == "height"
        assert hs[0]["movable"] == "top" and hs[0]["anchor"] == "bottom"
        hx, hy = float(hs[0]["x"]), float(hs[0]["y"])
        C3 = tuple(hs[0]["center3"])
        knob_y = C3[1] + h0 * 0.5 + 0.42
        cam = ctrl._scene.camera
        cam0 = _cam_state(cam)
        ctrl.mousePress(hx, hy, "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == "height"
        h_min, h_max = 0.3, 12.0
        deltas = [1.0, 0.4, -0.8, -6.0, 0.0, 12.0]
        trace = []
        for d in deltas:
            w = (C3[0], knob_y + d, C3[2])
            sp = ctrl._scene.camera.project(w)
            ctrl.mouseMove(sp[0], sp[1])
            pv = next(p for p in ctrl._preview_parts if int(p["uid"]) == 0) if ctrl._preview_parts else None
            assert pv is not None
            h = float(pv["height_m"])
            cy = float(pv["position_local_m"][1])
            assert cy - h * 0.5 == pytest.approx(bottom_plane, abs=1e-3), "anchored bottom plane must remain fixed"
            assert h_min - 1e-3 <= h <= h_max + 1e-3
            assert _cam_state(cam) == pytest.approx(cam0, abs=1e-9)
            trace.append((d, round(h, 4), round(cy, 4)))
        # delta +1.0 -> h0+1, +0.4 -> h0+0.4, -0.8 -> h0-0.8, -6 -> clamp h_min, 0 -> h0, +12 -> clamp h_max
        assert trace[0][1] == pytest.approx(min(h_max, h0 + 1.0), abs=1e-3)
        assert trace[1][1] == pytest.approx(min(h_max, h0 + 0.4), abs=1e-3)
        assert trace[2][1] == pytest.approx(max(h_min, h0 - 0.8), abs=1e-3)
        assert trace[3][1] == pytest.approx(h_min, abs=1e-3)
        assert trace[4][1] == pytest.approx(h0, abs=1e-3)
        assert trace[5][1] == pytest.approx(h_max, abs=1e-3)
        # marker stays on the projected axis column (no horizontal drift)
        mk_axis = ctrl._scene.camera.project(C3)
        assert ctrl.dragHandlePoint[0] == pytest.approx(mk_axis[0], abs=0.5)
        # release commits once; core matches final preview and bottom anchor
        last_sp = ctrl._scene.camera.project((C3[0], knob_y + deltas[-1], C3[2]))
        ctrl.mouseRelease(last_sp[0], last_sp[1], "left")
        pc = next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == 0)
        assert pc["height_m"] == pytest.approx(h_max, abs=1e-3)
        assert float(pc["position_local_m"][1]) - float(pc["height_m"]) * 0.5 == pytest.approx(bottom_plane, abs=1e-3)
        assert ctrl._preview_parts is None
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------------- U5
def test_u5_connected_end_locked_core_fields_compat_and_detach_unlock(qapp, tmp_path: Path):
    """v5: node occupancy locks length/extend only; radii remain editable on occupied ends."""
    ctrl = _demo_ctrl(tmp_path)
    try:
        parts = {p["def"]: p["uid"] for p in ctrl.partsModel}
        tank, eng, ctrl_uid = parts["tank_steel_kerolox"], parts["engine_kerolox_liquid"], parts["ctrl_uncrewed"]
        ana_tank = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        assert ana_tank["node_occupancy"] == {"top": "occupied", "bottom": "occupied"}
        assert ana_tank["geometry_locks"] == {"top": True, "bottom": True, "height": True}
        assert ana_tank["geometry_editability"]["r_top"] and ana_tank["geometry_editability"]["r_bottom"]
        assert not ana_tank["geometry_editability"]["extend_top"] and not ana_tank["geometry_editability"]["extend_bottom"]
        assert node_occupancy_map(ctrl._craft)[tank] == {"top": True, "bottom": True}
        ctrl.selectPart(tank)
        ctrl._refresh_overlays()
        info = ctrl.selectedInfo
        assert not info["r_top_locked"] and not info["r_bottom_locked"]
        assert info["height_locked"] and info["geometry_locked"]
        assert info["top_occupied"] and info["bottom_occupied"]
        assert info["extend_top"] is False and info["extend_bottom"] is False
        assert "拆下" in info["lock_message"]
        # locked length arrows cannot start a drag (no revision change)
        rev0 = ctrl.revision
        lh = next(h for h in ctrl.shapeHandles if h["kind"] == "length_top")
        assert lh["locked"] is True
        ctrl.mousePress(lh["x"], lh["y"], "left")
        assert ctrl._drag.get("mode") != "handle"
        ctrl.mouseRelease(lh["x"], lh["y"], "left")
        assert ctrl.revision == rev0
        # radius remains editable even when both ends occupied (v5); auto_resize off -> warning, commit succeeds
        ctrl._auto_resize = False
        ctrl.setGeometry(tank, "1.2", "1.0", str(ana_tank["height_m"]))
        assert ctrl.revision > rev0
        ctrl._auto_resize = True
        # controller: bottom occupied, top free -> extend_top true, extend_bottom false
        ctrl.selectPart(ctrl_uid)
        ctrl._refresh_overlays()
        info = ctrl.selectedInfo
        assert info["extend_top"] is True and info["extend_bottom"] is False and info["height_locked"] is False
        assert info["occupancy_source"] in ("core", "connections")
        # tank after deleting engine (v5 remove_part default only removes itself): bottom free, top locked
        ctrl.selectPart(eng)
        ctrl.removeSelected()
        ctrl.selectPart(tank)
        ctrl._refresh_overlays()
        info = ctrl.selectedInfo
        assert info["extend_top"] is False and info["extend_bottom"] is True and info["height_locked"] is False
        hh = ctrl.handlesModel
        assert len(hh) == 1 and hh[0]["movable"] == "bottom" and hh[0]["anchor"] == "top"
        # UI precheck blocks extending into the still-occupied top end without bumping revision
        rev1 = ctrl.revision
        p_now = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        ctrl._submit_geometry(tank, p_now["r_bottom_m"], p_now["r_top_m"], float(p_now["height_m"]) + 0.5, extend_end="top")
        assert ctrl.revision == rev1
        assert "连接" in (ctrl.toastText or "") or "锁定" in (ctrl.toastText or "")
        # core-provided fields override connections-derived occupancy
        row = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        row["node_occupancy"] = {"top": "free", "bottom": "occupied"}
        row["geometry_locks"] = {"top": False, "bottom": True, "height": False}
        row["geometry_editability"] = {"r_top": True, "r_bottom": True, "mean_diameter": True,
                                       "extend_top": True, "extend_bottom": False, "height": True}
        ctrl._refresh_overlays()
        info = ctrl.selectedInfo
        assert info["occupancy_source"] == "core"
        assert info["r_top_locked"] is False and info["r_bottom_locked"] is False
        assert info["extend_top"] is True and info["extend_bottom"] is False
        hh = ctrl.handlesModel
        assert len(hh) == 1 and hh[0]["movable"] == "top" and hh[0]["anchor"] == "bottom"
    finally:
        ctrl.shutdown()


def test_u5_mock_set_geometry_enforces_occupied_ends_and_anchors(qapp, tmp_path: Path):
    c = MockCraftServeClient()
    c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        rev = c.revision
        # v5: radius on occupied end is allowed with auto_resize=false and emits warnings (no neighbour mutation)
        r = c.set_geometry(tank["uid"], r_top_m=1.5, auto_resize=False)
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert tank["r_top_m"] == pytest.approx(1.5)
        assert r.get("warnings")
        # length extending into occupied top end is rejected; bottom end remains extendable
        rev = c.revision
        with pytest.raises(CraftServeError) as e1:
            c.set_geometry(tank["uid"], height_m=4.0, extend_end="top")
        assert e1.value.code == "node_occupied"
        assert c.revision == rev
        # add engine at tank bottom -> both ends occupied -> height rejected, radii allowed
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        tank2 = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        rev2 = c.revision
        with pytest.raises(CraftServeError) as e2:
            c.set_geometry(tank2["uid"], height_m=4.0, extend_end="bottom")
        assert e2.value.code == "node_occupied"
        assert c.revision == rev2
        r = c.set_geometry(tank2["uid"], r_bottom_m=0.42, auto_resize=True)
        # auto_resize=true syncs the directly attached engine flange radius in the same commit
        eng_synced = next(p for p in r["analysis"]["parts"] if p["def"] == "engine_kerolox_liquid")
        assert eng_synced["r_top_m"] == pytest.approx(0.42, abs=1e-4)
        # out-of-range neighbour aborts the whole transaction (no partial radius change)
        rev3 = c.revision
        with pytest.raises(CraftServeError) as e3:
            c.set_geometry(tank2["uid"], r_bottom_m=1.2, auto_resize=True)
        assert e3.value.code == "auto_resize_out_of_range"
        assert c.revision == rev3
        # remove engine -> bottom free; height drag anchored at top (top plane fixed)
        eng = next(p for p in r["analysis"]["parts"] if p["def"] == "engine_kerolox_liquid")
        r = c.remove_part(eng["uid"])
        t = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        top0 = float(t["position_local_m"][1]) + float(t["height_m"]) * 0.5
        r = c.set_geometry(t["uid"], height_m=4.5, extend_end="bottom")
        t2 = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert t2["height_m"] == pytest.approx(4.5)
        assert float(t2["position_local_m"][1]) + 4.5 * 0.5 == pytest.approx(top0, abs=1e-4)
        r = c.set_geometry(t2["uid"], r_bottom_m=1.3)
        t3 = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert t3["r_bottom_m"] == pytest.approx(1.3)
    finally:
        c.close()


def test_u1_teardown_cancel_drag_and_frame_callback_flag(qapp, tmp_path: Path):
    ctrl = _demo_ctrl(tmp_path, build=False)
    try:
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        ring, pts = _ring_pts(ctrl, "bottom")
        start = max(pts, key=lambda q: q[0])
        ctrl.mousePress(start[0], start[1], "left")
        ctrl.mouseMove(start[0] + 30.0, start[1])
        assert ctrl._preview_parts is not None
        rev = ctrl.revision
        ctrl.cancelDrag(rebuild=True)
        assert ctrl._preview_parts is None and ctrl.revision == rev
        assert ctrl._drag.get("mode") is None
        assert "取消" in (ctrl.statusText or "")
    finally:
        ctrl.shutdown()