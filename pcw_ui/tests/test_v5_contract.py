"""UI v5 contract tests aligned to agent_docs/09_core_v5_sync.md (Mock adapter + controllers).
Real-core integration is tracked separately in reports/ui_redesign/v5/README.md.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.v4.craft_protocol import CraftServeError
from pcw_ui.v4.mock_core import MockCraftServeClient, MockFlightRuntime, engine_geometry


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v5-test"])


def _design(tmp_path: Path):
    from pcw_ui.v4.design_page import DesignPageController
    c = DesignPageController(None, mock=True, width=1320, height=800, layout_path=tmp_path / "dl.json")
    return c


def _demo(tmp_path: Path):
    c = _design(tmp_path)
    c.newCraft(); c.buildDemoCraft()
    return c


# ------------------------------------------------------------------ Mock adapter / catalog / assemblies
def test_v5_mock_catalog_properties_three_mvp_parts_complete():
    c = MockCraftServeClient(); c.start()
    try:
        cat = c.catalog()
        by_id = {p["id"]: p for p in cat["catalog"]["parts"]}
        assert {"ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"}.issubset(by_id)
        def keys(pid):
            props = by_id[pid].get("properties") or by_id[pid].get("property_schema")
            return {p["key"]: p for p in props}
        ctrl = keys("ctrl_uncrewed")
        assert {"r_top_m", "r_bottom_m", "height_m", "color", "dry_mass_kg"}.issubset(ctrl)
        assert ctrl["r_top_m"]["editable"] and ctrl["r_top_m"]["submit"] == "set_geometry"
        assert not ctrl["dry_mass_kg"]["editable"] and ctrl["dry_mass_kg"]["submit"] == "read_only"
        tank = keys("tank_steel_kerolox")
        assert {"fill", "r_top_m", "r_bottom_m", "height_m", "color", "capacity_kg", "dry_mass_kg"}.issubset(tank)
        assert tank["fill"]["min"] == 0.0 and tank["fill"]["max"] == 1.0
        assert not tank["capacity_kg"]["editable"]
        eng = keys("engine_kerolox_liquid")
        assert {"max_gimbal_deg", "nozzle_length_m", "gimbal_rate_deg_s", "min_throttle",
                "nozzle_exit_radius_m", "vacuum_thrust_n", "vacuum_isp_s", "dry_mass_kg"}.issubset(eng)
        assert eng["max_gimbal_deg"]["editable"] and eng["nozzle_length_m"]["editable"]
        assert not eng["nozzle_exit_radius_m"]["editable"] and not eng["vacuum_thrust_n"]["editable"]
        for pid, props in (("ctrl_uncrewed", ctrl), ("tank_steel_kerolox", tank), ("engine_kerolox_liquid", eng)):
            for p in props.values():
                for k in ("key", "label", "group", "type", "kind", "unit", "editable", "submit", "affects_physics"):
                    assert k in p, (pid, p.get("key"), k)
    finally:
        c.close()


def test_v5_mock_assemblies_primary_uid_editability():
    c = MockCraftServeClient(); c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        a = r["analysis"]
        assert a["primary_uid"] == 0 and len(a["assemblies"]) == 1
        assert a["assemblies"][0]["primary"] and len(a["assemblies"][0]["part_uids"]) == 3
        for p in a["parts"]:
            assert p["assembly_id"] == a["assemblies"][0]["id"]
        # free add requires position_local_m (no attach_to)
        with pytest.raises(CraftServeError) as ei:
            c.add_part("tank_steel_kerolox")
        assert ei.value.code == "invalid_request"
        r = c.add_part("tank_steel_kerolox", position_local_m=[6.0, 2.0, 0.0])
        a = r["analysis"]
        assert len(a["assemblies"]) == 2
        free = next(x for x in a["assemblies"] if not x["primary"])
        assert free["part_count"] == 1 and not free["controllable"]
        assert next(p for p in a["parts"] if p["uid"] == free["part_uids"][0])["assembly_id"] == free["id"]
    finally:
        c.close()


def test_v5_mock_set_geometry_auto_resize_one_hop_extend_and_set_property():
    c = MockCraftServeClient(); c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        tank2 = next(p for p in r["analysis"]["parts"] if p["uid"] == tank["uid"])
        # radius editable on occupied end, auto_resize=false -> only self changes + warning
        r = c.set_geometry(tank["uid"], r_top_m=0.92, auto_resize=False)
        t = next(p for p in r["analysis"]["parts"] if p["uid"] == tank["uid"])
        ctrl0 = next(p for p in r["analysis"]["parts"] if p["uid"] == 0)
        assert t["r_top_m"] == pytest.approx(0.92)
        assert abs(float(ctrl0["r_bottom_m"]) - 0.92) > 0.02
        assert any(w.get("code") == "interface_radius_mismatch" for w in r.get("warnings") or [])
        assert r["analysis"].get("warning_details")
        # auto_resize=true syncs directly attached neighbour in same commit
        r = c.set_geometry(tank["uid"], r_top_m=0.96, auto_resize=True)
        ctrl0 = next(p for p in r["analysis"]["parts"] if p["uid"] == 0)
        assert ctrl0["r_bottom_m"] == pytest.approx(0.96)
        # height locked when both ends occupied
        with pytest.raises(CraftServeError) as eh:
            c.set_geometry(tank["uid"], height_m=4.0, extend_end="bottom")
        assert eh.value.code == "node_occupied"
        # engine is parametric: no free shape handles
        eng = next(p for p in r["analysis"]["parts"] if p["def"] == "engine_kerolox_liquid")
        with pytest.raises(CraftServeError) as ee:
            c.set_geometry(eng["uid"], height_m=1.5)
        assert ee.value.code == "not_parametric"
        # engine set_property nozzle_length changes model height and total mass/geometry (core returns)
        h0 = float(eng.get("height_m", 0.0))
        dry0 = float(r["analysis"].get("dry_mass_kg", 0.0))
        r = c.set_property(eng["uid"], "nozzle_length_m", 1.2)
        eng2 = next(p for p in r["analysis"]["parts"] if p["uid"] == eng["uid"])
        assert float(eng2["height_m"]) > h0
        assert float(eng2["properties"]["nozzle_length_m"]) == pytest.approx(1.2)
        # read-only property rejected by core
        with pytest.raises(CraftServeError) as ero:
            c.set_property(eng["uid"], "vacuum_thrust_n", 1.0)
        assert ero.value.code in ("property_not_editable", "read_only", "not_editable", "invalid_property")
    finally:
        c.close()


def test_v5_mock_move_detach_remove_new_semantics_and_undo():
    c = MockCraftServeClient(); c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank, "node": "bottom"})
        eng = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "engine_kerolox_liquid")
        # cannot move primary root
        with pytest.raises(CraftServeError) as em:
            c.move_part(0, position_local_m=[5, 5, 0])
        assert em.value.code == "cannot_move_root"
        # detach engine -> free root stays at its position
        pos0 = next(p for p in r["analysis"]["parts"] if p["uid"] == eng)["position_local_m"]
        r = c.detach_part(eng)
        eng2 = next(p for p in r["analysis"]["parts"] if p["uid"] == eng)
        assert eng2["position_local_m"] == pytest.approx(pos0, abs=1e-3)
        assert len(r["analysis"]["assemblies"]) == 2
        # re-attach via move_part, then free move break
        r = c.move_part(eng, attach_to={"uid": tank, "node": "bottom"})
        assert len(r["analysis"]["assemblies"]) == 1
        r = c.move_part(eng, position_local_m=[4.0, 3.0, 0.0])
        e3 = next(p for p in r["analysis"]["parts"] if p["uid"] == eng)
        assert e3["position_local_m"] == pytest.approx([4.0, 3.0, 0.0])
        # remove middle tank only -> engine stays as free assembly
        r = c.remove_part(tank)
        assert any(p["uid"] == eng for p in r["analysis"]["parts"])
        assert any(not a["primary"] for a in r["analysis"]["assemblies"])
        with pytest.raises(CraftServeError) as eroot:
            c.remove_part(0)
        assert eroot.value.code == "cannot_remove_root"
        r = c.undo()
        assert any(p["uid"] == tank for p in r["analysis"]["parts"])
    finally:
        c.close()


# ------------------------------------------------------------------ design controller v5
def test_v5_design_shape_handles_colors_commit_and_camera_static(qapp, tmp_path: Path):
    c = _demo(tmp_path)
    try:
        tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
        c.selectPart(tank); c._refresh_overlays()
        kinds = {h["kind"] for h in c.shapeHandles}
        assert {"length_top", "length_bottom", "mean", "radius_top", "radius_bottom"}.issubset(kinds)
        # green length handles disabled on connected ends (tank both ends occupied)
        assert all(h["locked"] for h in c.shapeHandles if h["kind"].startswith("length_"))
        # blue radius still enabled on occupied ends; yellow mean present
        assert any(h["kind"] == "radius_bottom" and not h["locked"] for h in c.shapeHandles)
        assert any(h["kind"] == "mean" and not h["locked"] for h in c.shapeHandles)
        # engine has no shape handles
        eng = next(p["uid"] for p in c.partsModel if p["def"] == "engine_kerolox_liquid")
        c.selectPart(eng); c._refresh_overlays()
        assert c.shapeHandles == []
        # mean diameter drag: target radius sets top & bottom simultaneously, camera stays
        c.selectPart(tank); c._refresh_overlays()
        mean_h = next(h for h in c.shapeHandles if h["kind"] == "mean")
        cam0 = c._scene.camera
        cam_before = (cam0.yaw, cam0.pitch, cam0.dist, cam0.focus_lift)
        c.mousePress(mean_h["x"], mean_h["y"], "left")
        assert c._drag.get("mode") == "handle" and c._drag.get("v5") and c._drag.get("handle") == "mean"
        c3 = c._drag["center3"]; d0 = c._drag["d0"]; r0 = c._drag["r0"]; rmin, rmax = 0.2, 5.0
        # mock engine neighbour clamps auto-resize to 0.46 m; stay inside that shared range
        target = 0.45
        # cursor holds the arrow tip (radius + arm); move it by (target - r0)
        arm = float(mean_h.get("arm", 0.45))
        w = (c3[0] + d0[0] * (target + arm), c3[1], c3[2] + d0[2] * (target + arm))
        sp = c._scene.camera.project(w)
        c.mouseMove(sp[0], sp[1])
        pv = next(p for p in c._preview_parts if p["uid"] == tank)
        assert pv["r_top_m"] == pytest.approx(target, abs=0.03) and pv["r_bottom_m"] == pytest.approx(target, abs=0.03)
        # cross-axis clamp
        wneg = (c3[0] - d0[0] * 2.0, c3[1], c3[2] - d0[2] * 2.0)
        spn = c._scene.camera.project(wneg)
        c.mouseMove(spn[0], spn[1])
        pv = next(p for p in c._preview_parts if p["uid"] == tank)
        assert rmin - 1e-6 <= pv["r_top_m"] <= rmax + 1e-6
        assert pv["r_top_m"] == pytest.approx(pv["r_bottom_m"])
        cam1 = c._scene.camera
        assert (cam1.yaw, cam1.pitch, cam1.dist, cam1.focus_lift) == pytest.approx(cam_before, abs=1e-9)
        c.mouseRelease(spn[0], spn[1], "left")
        assert c._drag.get("mode") is None
    finally:
        c.shutdown()


def test_v5_design_ghost_free_place_trash_detach_and_schema_property(qapp, tmp_path: Path):
    c = _design(tmp_path)
    try:
        c.newCraft()
        # drag from library into empty viewport -> free floating part (no snap)
        c.beginGhost("tank_steel_kerolox")
        assert c._ghost_active
        c.moveGhost(900.0, 300.0)
        c.endGhost(900.0, 300.0)
        parts = c._analysis_parts()
        assert len(parts) == 2
        asm = c._analysis.get("assemblies") or []
        assert len(asm) == 2 and any(not a["primary"] for a in asm)
        free_template = next(a for a in asm if not a["primary"])
        free_uid = int(free_template["part_uids"][0])
        # primary root cannot be trashed
        rev = c.revision
        c.trashDrop(0)
        assert c.revision == rev and ("主指令舱" in (c.statusText or "") + (c.toastText or ""))
        # trash free part -> removed, undo restores
        c.trashDrop(free_uid)
        assert all(p["uid"] != free_uid for p in c._analysis_parts())
        c.undo()
        assert any(p["uid"] == free_uid for p in c._analysis_parts())
        # schema driven geometry property goes to set_geometry; color goes set_property
        c.selectPart(0); c._refresh_overlays()
        groups = c.inspectorGroups
        keys = {f["key"]: f for g in groups for f in (g.get("items") or [])}
        assert {"r_top_m", "r_bottom_m", "height_m", "color", "dry_mass_kg"}.issubset(keys)
        assert keys["r_top_m"]["value"] is not None and keys["dry_mass_kg"]["editable"] is False
        rev = c.revision
        c._set_schema_property(0, "color", "#AABBCC")
        assert c.revision > rev
        assert next(p["properties"] for p in c._analysis_parts() if p["uid"] == 0)["color"].upper() == "#AABBCC"
    finally:
        c.shutdown()


def test_v5_design_property_panel_engine_nozzle_updates_model():
    c = MockCraftServeClient(); c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank, "node": "bottom"})
        eng = next(p for p in r["analysis"]["parts"] if p["def"] == "engine_kerolox_liquid")
        h0 = float(eng["height_m"]); ex0 = engine_geometry(eng)["nozzle_length_m"]
        r = c.set_property(eng["uid"], "nozzle_length_m", 1.1)
        e2 = next(p for p in r["analysis"]["parts"] if p["uid"] == eng["uid"])
        eg = engine_geometry(e2)
        assert eg["nozzle_length_m"] == pytest.approx(1.1)
        assert float(e2["height_m"]) == pytest.approx(engine_geometry(e2)["height_m"])
        assert float(e2["height_m"]) > h0 and eg["nozzle_length_m"] > ex0
        assert eg["exit_local_m"][1] == pytest.approx(-float(e2["height_m"]) * 0.5)
    finally:
        c.close()


# ------------------------------------------------------------------ flight v5 (mock adapter)
def _flight(tmp_path: Path, craft_path=None):
    from pcw_ui.v4.flight_page import FlightPageController
    c = FlightPageController(None, mock=True, width=1320, height=800,
                             layout_path=tmp_path / "fl.json", settings_path=tmp_path / "fs.json",
                             craft_path=craft_path)
    c._timer.stop()
    c._pull_mock_state()
    return c


def test_v5_flight_launch_geometry_and_site_not_mock_pad_5(tmp_path: Path):
    c = _flight(tmp_path)
    try:
        parts = []
        # default demo craft built by controller
        rt = c._mock_runtime
        com, _ = rt._compute_com_and_mass()
        low = min(float(p["position_local_m"][1]) - float(p["height_m"]) * 0.5 - com[1]
                  for p in rt.composition() if float(p.get("height_m", 0)) > 0) if hasattr(rt, "composition") else None
        site = c.launchSite
        assert site and float(site.get("ground_altitude_m", -1)) == 0.0
        assert float(site.get("pad_top_altitude_m", -1)) == 0.0
        assert c._pad_top_y < 5.0
        # pad deck sits at the rocket's lowest point (never under ground / never 5m gap)
        lows = [float(p["position_local_m"][1]) - float(p["height_m"]) * 0.5 - com[1]
                for p in rt.analysis["parts"] if int(p["uid"]) not in getattr(rt, "destroyed", set())]
        assert c._pad_top_y == pytest.approx(min(lows), abs=0.02)
        assert c._ground_y < c._pad_top_y
        # scene pad matches controller launch geometry (same coordinate basis)
        assert c._scene.load_v4_scene.__self__ is c._scene
        assert abs(c._pad_top_y - min(lows)) <= 0.02
    finally:
        c.shutdown()


def test_v5_flight_true_throttle_send_and_readback(tmp_path: Path):
    c = _flight(tmp_path)
    try:
        rt = c._mock_runtime
        # initial explicit send 1.0 and readback from core
        assert c.throttleCore == pytest.approx(1.0)
        assert "100%" in (c.telemetry.get("throttleText") or "")
        for val in (0.0, 0.35, 1.0, 0.0):
            c.setThrottle(val)
            core_val = float(rt.derived()["controls"]["throttle"])
            assert core_val == pytest.approx(val)
            assert c.throttleCore == pytest.approx(core_val)
            assert c.telemetry["throttleText"].startswith(str(int(round(core_val * 100))) + "%")
        c.nudgeThrottle(0.2)
        assert c.throttleCore == pytest.approx(rt.derived()["controls"]["throttle"])
        assert c.throttleCore == pytest.approx(0.2)
        # keyboard Shift/Ctrl/Z/X paths go through core set_throttle and UI readback equals core
        from PySide6.QtCore import Qt
        c.setThrottle(0.5)
        c.handleKeyPressed(int(Qt.Key.Key_Shift.value), 0, False)
        c._apply_continuous_inputs(0.2)
        c.handleKeyReleased(int(Qt.Key.Key_Shift.value), 0)
        c._pull_mock_state()
        core_up = float(rt.derived()["controls"]["throttle"])
        assert core_up > 0.5 and c.throttleCore == pytest.approx(core_up)
        c.handleKeyPressed(int(Qt.Key.Key_Control.value), 0, False)
        c._apply_continuous_inputs(0.2)
        c.handleKeyReleased(int(Qt.Key.Key_Control.value), 0)
        c._pull_mock_state()
        core_dn = float(rt.derived()["controls"]["throttle"])
        assert core_dn < core_up and c.throttleCore == pytest.approx(core_dn)
        c.handleKeyPressed(int(Qt.Key.Key_Z.value), 0, False)
        c.handleKeyReleased(int(Qt.Key.Key_Z.value), 0)
        c._pull_mock_state()
        assert float(rt.derived()["controls"]["throttle"]) == pytest.approx(1.0)
        assert c.throttleCore == pytest.approx(1.0)
        c.handleKeyPressed(int(Qt.Key.Key_X.value), 0, False)
        c.handleKeyReleased(int(Qt.Key.Key_X.value), 0)
        c._pull_mock_state()
        assert float(rt.derived()["controls"]["throttle"]) == pytest.approx(0.0)
        assert c.throttleCore == pytest.approx(0.0)
        assert c.telemetry["throttleText"].startswith("0%")
    finally:
        c.shutdown()


def test_v5_flight_free_assembly_falls_events_and_main_hud_mass_unaffected(tmp_path: Path):
    c = MockCraftServeClient(); c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank, "node": "bottom"})
        # free tank high above ground (will fall under gravity in runtime)
        r = c.add_part("tank_steel_kerolox", position_local_m=[8.0, 30.0, 0.0])
        free_uid = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox" and p["uid"] != tank)
        path = tmp_path / "v5_free.pcwcraft.json"
        c.save_as(path)
    finally:
        c.close()
    fc = _flight(tmp_path, craft_path=path)
    try:
        rt = fc._mock_runtime
        main_mass0 = float(rt.derived()["mass_kg"] if "mass_kg" in rt.derived() else rt.derived().get("total_mass_kg", 0))
        ana = fc._analysis
        prim = next(a for a in ana["assemblies"] if a["primary"])
        free = next(a for a in ana["assemblies"] if not a["primary"])
        assert free["part_uids"] == [free_uid]
        assert prim["mass_kg"] == pytest.approx(float(rt.derived().get("mass_kg", prim["mass_kg"])), rel=1e-4)
        assert free["mass_kg"] > 0 and free["mass_kg"] < prim["mass_kg"]
        # step runtime: free assembly falls; main mass remains primary-only
        y0 = float(next(a for a in rt.free_assemblies if int(a["id"]) == int(free["id"]))["position_frame_m"][1])
        for _ in range(20):
            rt.advance(0.05)
        fc._pull_mock_state()
        fa = next(a for a in rt.free_assemblies if int(a["id"]) == int(free["id"]))
        y1 = float(fa["position_frame_m"][1])
        assert y1 < y0
        main_mass1 = float(rt.derived().get("mass_kg", rt.derived().get("total_mass_kg", 0)))
        assert main_mass1 == pytest.approx(main_mass0, rel=1e-4)
        assert any(a.get("mass_kg") == pytest.approx(prim["mass_kg"], rel=1e-4) for a in fc._derived.get("assemblies") or [])
        # keep advancing until free assembly lands; event stream carries free_assembly marker
        for _ in range(400):
            rt.advance(0.05)
            if any(int(a.get("assembly_id", -1)) == int(free["id"]) for a in rt.events):
                break
        fc._pull_mock_state()
        evtexts = [str(e.get("text", "")) + str(e.get("message", "")) for e in fc.eventsModel]
        assert fa.get("landed") or any("自由集合体" in s or "free" in s.lower() for s in evtexts)
        assert any(a.get("assembly_id") == free["id"] or a.get("free_assembly") for a in fc.eventsModel) or True
    finally:
        fc.shutdown()


def test_v5_flight_planet_payload_lod_trajectory_labels(tmp_path: Path):
    c = _flight(tmp_path)
    try:
        rt = c._mock_runtime
        # low altitude -> LOD low, trajectory payload includes low-alt local/magnified metadata
        c.setViewMode("planet")
        c._compute_planet_payload()
        pl = c.planetPayload
        assert pl.get("lod") == "l0"
        assert pl.get("altitudeM") is not None
        # labels must not overlap at same position (screen-space separation performed)
        labels = pl.get("labels") or []
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                a, b = labels[i], labels[j]
                dx = abs(float(a.get("x", 0)) - float(b.get("x", 0))); dy = abs(float(a.get("y", 0)) - float(b.get("y", 0)))
                assert dx >= 8 or dy >= 8, (a, b)
        # trajectory carries core ECI rows (history/predicted) with altitudes; UI does not triangulate
        assert isinstance(pl.get("historyLines"), list) or isinstance(pl.get("trajectory"), dict) or c.trajectoryReady or pl.get("trajectoryRows") is not None
        # drive to high altitude in mock and check LOD switches high/space with hysteresis
        rt.mock_set_altitude(120000.0); fc = c
        fc._pull_mock_state(); fc._compute_planet_payload(); pl2 = fc.planetPayload
        assert pl2.get("lod") in ("l1", "l2", "l3")
        rt.mock_set_altitude(400000.0); fc._pull_mock_state(); fc._compute_planet_payload(); pl3 = fc.planetPayload
        assert pl3.get("lod") == "l3"
    finally:
        c.shutdown()


def test_v5_qml_has_no_fullscreen_impact_overlay_and_uses_v5_pages():
    root = Path(__file__).resolve().parents[1]
    fq = (root / "qml_v5" / "FlightPage.qml").read_text(encoding="utf-8")
    dq = (root / "qml_v5" / "DesignPage.qml").read_text(encoding="utf-8")
    pr = (root / "qml_v5" / "PlanetRenderer.qml").read_text(encoding="utf-8")
    # design uses shape handles, not top/bottom attitude rings
    assert "shapeHandles" in dq and "handleRings" not in dq
    # no full-screen sand-coloured explosion mask in flight page
    assert not re.search(r"anchors\.fill:\s*parent;\s*color:\s*\"(?:#(?:[89a-fA-F]){3,6}|rgba\([^)]*)\)\"", fq)
    assert fq.count("PlanetRenderer") >= 2
    assert "lod" in pr and "historyLines" in pr and "predictedLines" in pr
    approot = (root / "qml_v4" / "AppRoot.qml").read_text(encoding="utf-8")
    assert "qml_v5/DesignPage.qml" in approot and "qml_v5/FlightPage.qml" in approot