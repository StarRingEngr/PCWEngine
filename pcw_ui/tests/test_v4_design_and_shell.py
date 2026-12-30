"""v4 design page (catalog / 3D handles / node snap / engine params) and single-window shell checks."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.ui.layout_store import LayoutStore
from pcw_ui.v4.design_page import DesignPageController, design_v4_panel_defaults


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v4-design-test"])


def test_design_catalog_three_demo_parts_properties_stage_undo(qapp, tmp_path: Path):
    ctrl = DesignPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout_design.json")
    try:
        assert ctrl.serviceReady
        cat = ctrl.catalogModel
        assert sorted(p["id"] for p in cat) == ["ctrl_uncrewed", "engine_kerolox_liquid", "tank_steel_kerolox"]
        ctrl.buildDemoCraft()
        assert ctrl.serviceReady
        parts = ctrl.partsModel
        assert [p.get("def") for p in parts] == ["ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"]
        tank_uid = next(p["uid"] for p in parts if p["def"] == "tank_steel_kerolox")
        eng_uid = next(p["uid"] for p in parts if p["def"] == "engine_kerolox_liquid")
        # stats/HP come from core analysis
        summary = ctrl.summaryRows
        assert summary and any((r.get("label") or "").strip() for r in summary)
        hp_rows = [r for r in summary if "HP" in str(r.get("value", ""))]
        assert len(hp_rows) == 3
        # engine has parameter panel but no free-form 3D handles
        ctrl.selectPart(eng_uid)
        ctrl._refresh_overlays()
        assert ctrl.handlesModel == [] and ctrl.handleRings == []
        info = ctrl.selectedInfo
        assert info.get("kind") == "engine" or info.get("isEngine")
        props = ctrl.inspectorGroups
        labels = json.dumps(props, ensure_ascii=False)
        assert "最大摆角" in labels or "max_gimbal_deg" in labels
        assert "喷管长度" in labels or "nozzle_length_m" in labels
        # property edit routes to core and updates analysis + stats
        twr0 = ctrl._analysis.get("twr")
        rev0 = ctrl.revision
        old_len = next(p for p in ctrl._analysis["parts"] if p["uid"] == eng_uid)["engine_geometry"]["nozzle_length_m"]
        ctrl.setProperty(eng_uid, "nozzle_length_m", old_len + 0.15)
        assert ctrl.revision > rev0
        e2 = next(p for p in ctrl._analysis["parts"] if p["uid"] == eng_uid)
        assert e2["engine_geometry"]["nozzle_length_m"] == pytest.approx(old_len + 0.15, abs=0.02)
        assert ctrl._analysis.get("twr") != pytest.approx(twr0)
        # undo / redo routed to core
        rev1 = ctrl.revision
        ctrl.undo()
        assert ctrl.revision != rev1
        assert next(p for p in ctrl._analysis["parts"] if p["uid"] == eng_uid)["engine_geometry"]["nozzle_length_m"] == pytest.approx(old_len, abs=0.02)
        ctrl.redo()
        assert next(p for p in ctrl._analysis["parts"] if p["uid"] == eng_uid)["engine_geometry"]["nozzle_length_m"] == pytest.approx(old_len + 0.15, abs=0.02)
        # stage editing is draft -> commit via core
        assert ctrl.stagesModel
        s0 = ctrl.stagesModel[0]
        ctrl.stageAddAction(0, 1)  # add shutdown action to stage 1 draft
        assert ctrl.stageDirty
        ctrl.stageCommit()
        assert not ctrl.stageDirty
        assert ctrl.stagesModel
        # save via core and reopen
        out = tmp_path / "design_v4_saved.pcwcraft.json"
        ctrl.saveAs(str(out))
        assert out.is_file()
        doc = json.loads(out.read_text(encoding="utf-8"))
        assert doc["format"] == "pcw.craft/1" and len(doc["craft"]["parts"]) == 3
    finally:
        ctrl.shutdown()


def test_design_handles_drag_commit_bounds_and_rollback(qapp, tmp_path: Path):
    """v5: simplified screen-facing handles; free end length drag + radius drag through core, bounds + rollback."""
    ctrl = DesignPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout.json")
    try:
        ctrl.buildDemoCraft()
        tank_uid = next(p["uid"] for p in ctrl.partsModel if p["def"] == "tank_steel_kerolox")
        ctrl.selectPart(tank_uid)
        ctrl._refresh_overlays()
        # tank has both ends occupied -> length locked, radii still editable; no legacy rings
        info = ctrl.selectedInfo
        assert info.get("geometry_locked") is True and info.get("lock_message")
        assert ctrl.handlesModel == [] and ctrl.handleRings == []
        assert all(h["locked"] for h in ctrl.shapeHandles if h["kind"].startswith("length_"))
        assert any(h["kind"] == "radius_bottom" and not h["locked"] for h in ctrl.shapeHandles)
        rev_locked = ctrl.revision
        ctrl.setGeometry(tank_uid, "1.0", "1.0", "4.2")
        assert ctrl.revision == rev_locked
        # detach engine -> tank bottom becomes free
        eng_uid = next(p["uid"] for p in ctrl.partsModel if p["def"] == "engine_kerolox_liquid")
        ctrl.selectPart(eng_uid)
        ctrl.removeSelected()
        ctrl.selectPart(tank_uid)
        ctrl._refresh_overlays()
        info = ctrl.selectedInfo
        assert info.get("extend_top") is False and info.get("extend_bottom") is True
        assert info.get("height_locked") is False
        hs = ctrl.shapeHandles
        assert next(h for h in hs if h["kind"] == "length_bottom")["locked"] is False
        assert next(h for h in hs if h["kind"] == "length_top")["locked"] is True
        # drag bottom radius arrow outward -> r_bottom increases, commits via core (0.05 m snapping)
        p0 = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        rb0, h0 = float(p0["r_bottom_m"]), float(p0["height_m"])
        rev0 = ctrl.revision
        hrad = next(h for h in ctrl.shapeHandles if h["kind"] == "radius_bottom")
        ctrl.mousePress(hrad["x"], hrad["y"], "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == "radius_bottom"
        c3 = ctrl._drag["center3"]; d0 = ctrl._drag["d0"]; r0 = ctrl._drag["r0"]
        arm = float(hrad.get("arm", 0.40))
        w = (c3[0] + d0[0] * (r0 + arm + 0.30), c3[1], c3[2] + d0[2] * (r0 + arm + 0.30))
        sp = ctrl._scene.camera.project(w)
        ctrl.mouseMove(sp[0], sp[1])
        pv = next(p for p in ctrl._preview_parts if p["uid"] == tank_uid)
        assert pv["r_bottom_m"] == pytest.approx(rb0 + 0.30, abs=0.03)
        ctrl.mouseRelease(sp[0], sp[1], "left")
        p1 = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        assert ctrl.revision > rev0
        assert float(p1["r_bottom_m"]) == pytest.approx(rb0 + 0.30, abs=0.03)
        # drag bottom length arrow downward (top anchored) -> height increases and commits
        rev1 = ctrl.revision
        hlen = next(h for h in ctrl.shapeHandles if h["kind"] == "length_bottom")
        C3 = tuple(hlen["center3"])
        knob_y = C3[1] - h0 * 0.5 - float(hlen.get("arm", 0.55))
        ctrl.mousePress(hlen["x"], hlen["y"], "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == "length_bottom"
        sl = ctrl._scene.camera.project((C3[0], knob_y - 0.6, C3[2]))
        ctrl.mouseMove(sl[0], sl[1])
        ctrl.mouseRelease(sl[0], sl[1], "left")
        p2 = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        assert ctrl.revision > rev1
        assert float(p2["height_m"]) > h0
        # anchored: top plane stays fixed while height grows downward
        assert float(p2["position_local_m"][1]) + float(p2["height_m"]) * 0.5 == pytest.approx(
            float(p0["position_local_m"][1]) + h0 * 0.5, abs=1e-3)
        # absurd drag beyond catalog max is clamped to catalog bounds (r <= r_max) and committed
        ctrl._refresh_overlays()
        hrad = next(h for h in ctrl.shapeHandles if h["kind"] == "radius_bottom")
        c3 = list(hrad["center3"]); d0 = hrad["dir3"]
        arm = float(hrad.get("arm", 0.40))
        ctrl.mousePress(hrad["x"], hrad["y"], "left")
        wmax = (c3[0] + d0[0] * (5.0 + arm + 1.0), c3[1], c3[2] + d0[2] * (5.0 + arm + 1.0))
        smax = ctrl._scene.camera.project(wmax)
        ctrl.mouseMove(smax[0], smax[1])
        ctrl.mouseRelease(smax[0], smax[1], "left")
        after_max = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        assert after_max["r_bottom_m"] <= 5.0 + 1e-6
        # if core rejects a drag commit, UI must roll the preview back to last core geometry
        from pcw_ui.design.craft_client import CraftServeError
        ctrl._refresh_overlays()
        hrad = next(h for h in ctrl.shapeHandles if h["kind"] == "radius_bottom")
        c3 = list(hrad["center3"]); d0 = hrad["dir3"]
        before = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        orig = ctrl.client.set_geometry
        def _reject(*a, **k):
            raise CraftServeError("invalid_geometry", "forced core rejection (test)")
        ctrl.client.set_geometry = _reject
        try:
            ctrl.mousePress(hrad["x"], hrad["y"], "left")
            wneg = (c3[0] + d0[0] * (float(before["r_bottom_m"]) - 0.4), c3[1],
                    c3[2] + d0[2] * (float(before["r_bottom_m"]) - 0.4))
            sr = ctrl._scene.camera.project(wneg)
            ctrl.mouseMove(sr[0], sr[1])
            ctrl.mouseRelease(sr[0], sr[1], "left")
        finally:
            ctrl.client.set_geometry = orig
        after = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank_uid)
        assert after["r_bottom_m"] == pytest.approx(before["r_bottom_m"], abs=1e-4)
        ctrl._refresh_overlays()
        live = next((q for q in ctrl.partsModel if q["uid"] == tank_uid), None)
        assert live is not None and float(live.get("r_bottom_m", before["r_bottom_m"])) == pytest.approx(before["r_bottom_m"], abs=1e-4)
    finally:
        ctrl.shutdown()


def test_design_ghost_node_snap_and_engine_no_handle(qapp, tmp_path: Path):
    ctrl = DesignPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout.json")
    try:
        ctrl.newCraft()
        assert len(ctrl.partsModel) == 1
        # catalog click on tank arms ghost (root exists -> select node); node marker snap completes add
        ctrl.libraryClick("tank_steel_kerolox")
        assert ctrl.ghostActive
        markers = ctrl.markersModel
        assert markers, "expected at least one attachment node marker"
        m = next((q for q in markers if q.get("node") in ("bottom", "top")), markers[0])
        ctrl.endGhost(float(m["x"]), float(m["y"]))
        assert len(ctrl.partsModel) == 2
        tank_uid = next(p["uid"] for p in ctrl.partsModel if p["def"] == "tank_steel_kerolox")
        ctrl.selectPart(tank_uid)
        ctrl._refresh_overlays()
        ctrl.libraryClick("engine_kerolox_liquid")
        assert ctrl.ghostActive
        markers = ctrl.markersModel
        m2 = next(q for q in markers if int(q.get("uid", -1)) == tank_uid) if any(int(q.get("uid", -1)) == tank_uid for q in markers) else markers[0]
        ctrl.endGhost(float(m2["x"]), float(m2["y"]))
        assert len(ctrl.partsModel) == 3
        eng_uid = next(p["uid"] for p in ctrl.partsModel if p["def"] == "engine_kerolox_liquid")
        ctrl.selectPart(eng_uid)
        ctrl._refresh_overlays()
        assert ctrl.handlesModel == []
        # radius mismatch between parts remains allowed (warning only, no hard block)
        assert all(p.get("status") != "error" for p in ctrl.partsModel)
    finally:
        ctrl.shutdown()


def test_v4_qml_static_rectilinear_and_windowless_loading():
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtCore import QUrl
    root = Path(__file__).resolve().parents[1]
    qml_dir = root / "qml_v4"
    files = ["AppRoot.qml", "HomePage.qml", "DesignPage.qml", "FlightPage.qml", "PlanetView.qml"]
    eng = QQmlEngine()
    for fn in files:
        p = qml_dir / fn
        assert p.is_file()
        comp = QQmlComponent(eng, QUrl.fromLocalFile(str(p)))
        assert comp.status() == QQmlComponent.Status.Ready, f"{fn}: {[e.toString() for e in comp.errors()]}"
        text = p.read_text(encoding="utf-8")
        import re
        assert not re.search(r"radius:\s*(?!0(?:\.0+)?\b)[0-9.]+", text), f"{fn} must be rectilinear (radius 0 only)"


def test_floating_panel_layout_persistence_and_design_defaults_fit_min_window(tmp_path: Path):
    defaults = design_v4_panel_defaults(1360, 800)
    # all panels fit inside a 1360x800 window without overlap in each column
    assert max(v["x"] + v["w"] for v in defaults.values()) <= 1360
    assert max(v["y"] + v["h"] for v in defaults.values()) <= 800
    left = sorted([v for v in defaults.values() if v["x"] < 100], key=lambda v: v["y"])
    assert left[0]["y"] + left[0]["h"] < left[1]["y"]
    right = sorted([v for v in defaults.values() if v["x"] >= 100], key=lambda v: v["y"])
    assert right[0]["y"] + right[0]["h"] < right[1]["y"]
    path = tmp_path / "layout_design_v4.json"
    st = LayoutStore("design_v4", defaults, path)
    st.set("parts", {"x": 33.0, "y": 120.0, "collapsed": True, "snap": "left"})
    st.set("inspector", {"visible": False})
    st.save()
    st2 = LayoutStore("design_v4", defaults, path)
    st2.load()
    assert st2.state("parts")["x"] == 33.0 and st2.state("parts")["collapsed"] is True
    assert st2.state("inspector")["visible"] is False
    # separate flight v4 layout is independent
    from pcw_ui.v4.flight_page import flight_v4_panel_defaults
    fd = flight_v4_panel_defaults(1360, 800)
    assert max(v["y"] + v["h"] for v in fd.values()) <= 800
    assert max(v["x"] + v["w"] for v in fd.values()) <= 1360


def test_single_window_smoke_offscreen(tmp_path: Path):
    out = tmp_path / "smoke.json"
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [sys.executable, "-m", "pcw_ui", "--mock", "--smoke", "--smoke-out", str(out), "--size", "1280x720"],
        cwd=str(Path(__file__).resolve().parents[2]), env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    assert out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data.get("ok") is True
    assert data.get("steps") == ["home_loaded", "design_loaded", "flight_loaded", "planet_view", "home_return"]
    windows = data.get("windows") or []
    assert len(windows) == 5
    for w in windows:
        assert w.get("visible_windows") == 1
        assert w.get("visible_top_level_widgets") == 0
    assert data.get("design_parts") == 3
    assert data.get("design_service_ready") is True
    assert data.get("flight_service_ready") is True
    assert data.get("trajectory_ready") is True
    assert data.get("planet_mode") == "planet"
    assert data.get("single_top_level_window") is True
    assert data.get("visible_window_counts") == [1, 1, 1, 1, 1]


def test_real_design_controller_opens_core_fixture_edits_and_saves(qapp, tmp_path: Path):
    """Regression: the real v4 craft-serve adapter is callable from DesignPageController end to end."""
    from pcw_ui.v4.craft_protocol import locate_headless
    root = Path(__file__).resolve().parents[2]
    exe = locate_headless()
    if exe is None:
        pytest.skip("pcw-headless binary not built")
    fixture = root / "fixtures" / "crafts" / "mvp_v4.pcwcraft.json"
    ctrl = DesignPageController(None, mock=False, exe=exe, open_path=str(fixture),
                                width=1280, height=720,
                                layout_path=tmp_path / "real_layout.json")
    try:
        assert ctrl.serviceReady, ctrl.serviceDetail
        assert sorted(p["id"] for p in ctrl.catalogModel) == [
            "ctrl_uncrewed", "engine_kerolox_liquid", "tank_steel_kerolox"]
        assert [p["def"] for p in ctrl.partsModel] == [
            "ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"]
        # Real core aliases: total_thrust_sl_n / isp_sl_s / twr_sea_level / delta_v_vac_m_s / propellant_kg
        assert ctrl.summary["wet_mass"] == "12,741.6"
        assert ctrl.summary["prop_mass"] == "11,081.0"
        assert ctrl.summary["twr"] == "0.73"
        assert ctrl.summary["thrust"] == "91,282"
        assert ctrl.summary["isp"] == "150.61"
        assert ctrl.summary["dv"] == "6,184.6"
        out = tmp_path / "real_saved.pcwcraft.json"
        ctrl.saveAs(str(out))
        assert out.is_file() and not ctrl.dirty
        # New design via catalog -> new -> ghost node -> add_part -> save_as
        ctrl.newCraft()
        assert ctrl.serviceReady and len(ctrl.partsModel) == 1
        ctrl.libraryClick("tank_steel_kerolox")
        assert ctrl._markers
        m = ctrl._markers[0]
        ctrl.endGhost(m["x"], m["y"])
        assert [p["def"] for p in ctrl.partsModel] == ["ctrl_uncrewed", "tank_steel_kerolox"]
        out2 = tmp_path / "real_new.pcwcraft.json"
        ctrl.saveAs(str(out2))
        assert out2.is_file() and not ctrl.dirty
    finally:
        ctrl.shutdown()