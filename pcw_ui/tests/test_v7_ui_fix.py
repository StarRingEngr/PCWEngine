"""v7 UI fix contract tests: floating panels, design preview sync, overlay/event refresh, hover, detail hit-test."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.ui.layout_store import LayoutBridge, LayoutStore
from pcw_ui.v4.design_page import DesignPageController, DESIGN_PANEL_ALIASES
from pcw_ui.v4.flight_page import FlightPageController, FLIGHT_PANEL_ALIASES, flight_v4_panel_defaults


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v7-ui-fix-test"])


def _flight(tmp_path: Path, craft_path=None) -> FlightPageController:
    c = FlightPageController(None, mock=True, width=1400, height=860,
                             layout_path=tmp_path / "fl.json", settings_path=tmp_path / "fs.json",
                             craft_path=craft_path)
    c._timer.stop()
    c._pull_mock_state()
    return c


def _field_value(ctrl: DesignPageController, key: str):
    for g in ctrl.inspectorGroups or []:
        for f in list(g.get("fields") or []) + list(g.get("items") or []):
            if str(f.get("key")) == key:
                return f.get("value")
    return None


def _summary_num(ctrl: DesignPageController, label: str) -> float:
    for r in ctrl.summaryRows or []:
        if str(r.get("label")) == label:
            m = re.search(r"-?\d+(?:\.\d+)?", str(r.get("value", "")).replace(",", ""))
            if m:
                return float(m.group(0))
    raise AssertionError(f"summary row {label!r} missing")


def _summary_part_row(ctrl: DesignPageController, uid: int) -> str:
    for r in ctrl.summaryRows or []:
        if str(r.get("label", "")).startswith(f"#{uid} "):
            return str(r.get("value", ""))
    raise AssertionError(f"part summary row #{uid} missing")


# ------------------------------------------------------------------ 1. floating panel layout aliases
def test_v7_layout_store_aliases_unknown_ids_and_persistence(tmp_path: Path):
    defaults = flight_v4_panel_defaults(1400, 860)
    assert {"telemetry", "data", "hp", "stage", "events", "freeAsm", "planet"} <= set(defaults)
    assert all(v.get("z", 0) >= LayoutStore.MIN_PANEL_Z for v in defaults.values())
    path = tmp_path / "layout.json"
    st = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    # every QML v5_* id resolves to the same canonical panel
    for qml_id, canon in FLIGHT_PANEL_ALIASES.items():
        assert st.state(qml_id) == st.state(canon), qml_id
        assert st.default_state(qml_id) == st.default_state(canon), qml_id
    # bringToFront resolves v5_hp now (used to return 0 and let z drop under viewMouse z=2)
    z_hp = st.bring_to_front("v5_hp")
    assert z_hp >= LayoutStore.MIN_PANEL_Z
    assert st.state("hp")["z"] == z_hp
    assert z_hp == max(v["z"] for v in st.to_dict()["panels"].values())
    # set via v5 id is stored under the canonical key and cannot drop below z=3
    st.set("v5_hp", {"x": 42, "y": 66, "w": 280, "h": 220, "z": 1})
    assert st.state("hp")["x"] == 42 and st.state("v5_hp")["z"] >= 3
    # unknown id never returns 0 and never lowers an existing panel
    before = {k: v["z"] for k, v in st.to_dict()["panels"].items()}
    assert st.bring_to_front("v5_unknown_panel") >= 3
    st.set("v5_unknown_panel", {"x": 1, "z": 999})
    after = {k: v["z"] for k, v in st.to_dict()["panels"].items()}
    assert after == before
    assert st.save() is True
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert "hp" in raw["panels"] and "v5_hp" not in raw["panels"]
    assert raw["panels"]["hp"]["x"] == 42
    # reload accepts a legacy file saved with alias keys
    raw2 = {"version": 1, "app": "flight_v5", "panels": {"v5_hp": {"x": 77, "y": 88, "w": 300, "h": 210, "z": 1}}}
    path.write_text(json.dumps(raw2), encoding="utf-8")
    st2 = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    st2.load()
    s_hp = st2.state("v5_hp")
    assert s_hp["x"] == 77 and s_hp["y"] == 88 and s_hp["z"] >= 3


def test_v7_layout_bridge_cross_panel_focus_and_reload(qapp, tmp_path: Path):
    defaults = flight_v4_panel_defaults(1400, 860)
    path = tmp_path / "layout_cross.json"
    st = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    br = LayoutBridge(st)
    z_a1 = br.bringToFront("v5_stage")
    z_b = br.bringToFront("v5_events")
    z_a2 = br.bringToFront("v5_stage")
    assert z_a1 >= 3 and z_b > z_a1 and z_a2 > z_b
    assert st.state("stage")["z"] == z_a2 and st.state("events")["z"] == z_b
    br.setPanel("v5_stage", {"x": 44, "y": 66, "w": 292, "h": 196, "visible": True, "collapsed": False})
    br.save()
    st2 = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    st2.load()
    assert int(st2.state("stage")["x"]) == 44 and int(st2.state("stage")["z"]) == z_a2
    assert int(st2.state("events")["z"]) == z_b


def test_v7_layout_bridge_repeated_bring_to_front_and_save(qapp, tmp_path: Path):
    defaults = flight_v4_panel_defaults(1400, 860)
    path = tmp_path / "layout_bridge.json"
    st = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    br = LayoutBridge(st)
    emitted = []
    br.stateChanged.connect(lambda pid: emitted.append(pid))
    # three consecutive panel drags: each bringToFront + setPanel persists and stays above z=2
    positions = [(120, 100), (180, 150), (240, 210)]
    for i, (px, py) in enumerate(positions):
        z = br.bringToFront("v5_hp")
        assert z >= 3
        br.setPanel("v5_hp", {"x": px, "y": py, "w": 280, "h": 220, "z": st.state("hp")["z"], "visible": True, "collapsed": False})
        br.save()
        s = st.state("hp")
        assert int(s["x"]) == px and int(s["y"]) == py and int(s["z"]) >= 3
    assert emitted.count("v5_hp") >= 6
    # reload from disk matches the last dragged position & stacking
    st3 = LayoutStore("flight_v5", defaults, path, aliases=FLIGHT_PANEL_ALIASES)
    st3.load()
    s3 = st3.state("v5_hp")
    assert int(s3["x"]) == positions[-1][0] and int(s3["y"]) == positions[-1][1] and int(s3["z"]) >= 3
    # flight controller wires the same aliases
    c = _flight(tmp_path)
    try:
        assert isinstance(c._layout, LayoutBridge)
        assert c._layout.bringToFront("v5_freeAsm") >= 3
        z_ev = c._layout.bringToFront("v5_events")
        assert z_ev >= 3
        assert z_ev > int(c._layout.store.state("freeAsm")["z"])
        assert int(c._layout.store.state("events")["z"]) >= 3
    finally:
        c.shutdown()


# ------------------------------------------------------------------ 2. design preview sync
def test_v7_design_drag_preview_updates_left_and_right_same_frame(qapp, tmp_path: Path):
    ctrl = DesignPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout_design.json")
    try:
        ctrl.buildDemoCraft()
        assert ctrl.serviceReady
        tank = next(p for p in ctrl.partsModel if p.get("def") == "tank_steel_kerolox")
        uid = int(tank["uid"])
        ctrl.selectPart(uid)
        ctrl._refresh_overlays()
        h = next(x for x in ctrl._v5_handles if str(x.get("kind")) == "radius_top")
        assert not h.get("locked")
        p0 = ctrl._selected_part()
        rt0 = float(p0["r_top_m"])
        base_dry = _summary_num(ctrl, "干重")
        base_cap_txt = next(r["value"] for r in ctrl.summaryRows if r["label"] == "推进剂质量/容量")
        ctrl._begin_v5_drag(h, h["x"], h["y"])
        assert ctrl._drag.get("mode") == "handle"
        # move outward along the screen-projected arm direction
        vx, vy = float(h["x"]) - float(h["x0"]), float(h["y"]) - float(h["y0"])
        n = max(1e-6, math.hypot(vx, vy))
        mx, my = float(h["x"]) + vx / n * 28.0, float(h["y"]) + vy / n * 28.0
        ctrl.mouseMove(mx, my)
        prev = ctrl._selected_part()
        rt1 = float(prev["r_top_m"])
        assert rt1 > rt0 + 0.02, (rt0, rt1)
        # left inspector uses preview value, not the stale craft document cache
        assert float(_field_value(ctrl, "r_top_m")) == pytest.approx(rt1, abs=1e-3)
        md = _field_value(ctrl, "mean_diameter_m")
        assert md is not None
        assert float(md) == pytest.approx(float(prev["r_bottom_m"]) + rt1, abs=1e-3)
        # selectedInfo + 3D handle label agree with the preview in the same frame
        assert float(ctrl.selectedInfo.get("r_top_m")) == pytest.approx(rt1, abs=1e-3)
        lh = next(x for x in ctrl._v5_handles if str(x.get("kind")) == "radius_top")
        assert f"{rt1:.2f}" in str(lh.get("label", ""))
        # right analysis summary has live dry mass/capacity changed from baseline
        during_dry = _summary_num(ctrl, "干重")
        during_cap_txt = next(r["value"] for r in ctrl.summaryRows if r["label"] == "推进剂质量/容量")
        assert abs(during_dry - base_dry) > 0.01
        assert during_cap_txt != base_cap_txt
        pv_cap = _field_value(ctrl, "capacity_kg")
        if pv_cap is not None:
            assert float(pv_cap) > 0.0
        # left/right row for the tank carries live wet mass too
        row = _summary_part_row(ctrl, uid)
        assert "干 " in row and "湿 " in row
        # release -> core final values replace preview, no stale state left
        ctrl.mouseRelease(mx, my, "left")
        assert ctrl._preview_parts is None and ctrl._preview_com is None
        final_p = next(p for p in ctrl._analysis_parts() if int(p["uid"]) == uid)
        assert float(_field_value(ctrl, "r_top_m")) == pytest.approx(float(final_p["r_top_m"]), abs=1e-3)
        assert float(ctrl._summary["dry_mass"].replace(",", "")) == pytest.approx(float(ctrl._analysis["dry_mass_kg"]), abs=0.2)
    finally:
        ctrl.shutdown()


def test_v7_design_height_and_property_preview_sync(qapp, tmp_path: Path):
    ctrl = DesignPageController(None, mock=True, width=1280, height=720,
                                layout_path=tmp_path / "layout_design.json")
    try:
        ctrl.buildDemoCraft()
        # controller root has a free top end -> length_top drag changes height & mass
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        h = next((x for x in ctrl._v5_handles if str(x.get("kind")) == "length_top" and not x.get("locked")), None)
        assert h is not None
        h0 = float(ctrl._selected_part()["height_m"])
        base_dry = _summary_num(ctrl, "干重")
        ctrl._begin_v5_drag(h, h["x"], h["y"])
        ctrl.mouseMove(float(h["x"]), float(h["y"]) - 34.0)
        p1 = ctrl._selected_part()
        h1 = float(p1["height_m"])
        assert abs(h1 - h0) > 0.03, (h0, h1)
        assert float(_field_value(ctrl, "height_m")) == pytest.approx(h1, abs=1e-3)
        lh = next(x for x in ctrl._v5_handles if str(x.get("kind")) == "length_top")
        assert f"{h1:.2f}" in str(lh.get("label", ""))
        assert abs(_summary_num(ctrl, "干重") - base_dry) > 0.01
        ctrl.cancelDrag(rebuild=True)
        assert ctrl._preview_parts is None and ctrl._preview_com is None
        assert float(_field_value(ctrl, "height_m")) == pytest.approx(
            float(next(p for p in ctrl._analysis_parts() if int(p["uid"]) == 0)["height_m"]), abs=1e-3)
        # property preview updates left inspector + summary immediately (no core call)
        eng_uid = next(int(p["uid"]) for p in ctrl.partsModel if p.get("def") == "engine_kerolox_liquid")
        ctrl.selectPart(eng_uid)
        base_dry_e = _summary_num(ctrl, "干重")
        base_nozzle = _field_value(ctrl, "nozzle_length_m")
        ctrl.previewProperty(eng_uid, "nozzle_length_m", float(base_nozzle) + 0.25)
        assert float(_field_value(ctrl, "nozzle_length_m")) == pytest.approx(float(base_nozzle) + 0.25, abs=1e-3)
        assert abs(_summary_num(ctrl, "干重") - base_dry_e) > 0.001
        assert ctrl._preview_parts is not None
        # commit through core: final response clears preview and matches the committed value
        ctrl.setProperty(eng_uid, "nozzle_length_m", float(base_nozzle) + 0.25)
        assert ctrl._preview_parts is None and ctrl._preview_com is None
        final_e = next(p for p in ctrl._analysis_parts() if int(p["uid"]) == eng_uid)
        assert float(_field_value(ctrl, "nozzle_length_m")) == pytest.approx(
            float(final_e["properties"]["nozzle_length_m"]), abs=1e-3)
    finally:
        ctrl.shutdown()


def test_v7_design_panel_aliases():
    assert {"v5_parts", "v5_props", "v5_analysis", "v5_assemblies"} <= set(DESIGN_PANEL_ALIASES)


# ------------------------------------------------------------------ 3. events / stage refresh
def test_v7_event_and_stage_refresh_signal(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        seen = []
        c.stateChanged.connect(lambda: seen.append(1))
        tank = next(p for p in c._mock_runtime.analysis["parts"] if p.get("kind") == "tank")
        uid = int(tank["uid"])
        n0 = len(seen)
        c._handle_event({"kind": "PartDamaged", "tick": 10, "data": {
            "uid": uid, "hp": 55.0, "max_hp": 100.0, "damage": 45.0, "cause": "test", "assembly_id": 0}}, c._derived)
        assert len(seen) > n0
        assert c.eventsModel and c.eventsModel[0]["kind"] == "PartDamaged"
        # stage comes from Derived.current_stage and refreshes bindings
        n1 = len(seen)
        d = dict(c._derived)
        d["current_stage"] = 2
        c._consume_derived(d, [])
        assert int(c.stageIndex) == 2
        assert len(seen) > n1
    finally:
        c.shutdown()


# ------------------------------------------------------------------ 4. overlay labels follow camera; hover light
def test_v7_overlay_labels_follow_camera_and_view_switch(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        c.toggleDamageOverlay()
        assert c.damageOverlay is True
        labels0 = [dict(x) for x in c.overlayLabels]
        assert len(labels0) >= 2
        # labels never overlap each other
        for i in range(len(labels0)):
            for j in range(i + 1, len(labels0)):
                a, b = labels0[i], labels0[j]
                overlap = not (a["x"] + a["w"] + 1 <= b["x"] or b["x"] + b["w"] + 1 <= a["x"]
                               or a["y"] + a["h"] + 1 <= b["y"] or b["y"] + b["h"] + 1 <= a["y"])
                assert not overlap, (a, b)
        # orbit changes projections (after camera smoothing frames) -> labels recomputed
        c._drag_orbit(45.0, 12.0)
        for _ in range(30):
            c._scene.tick(0.04)
            c._update_scene_visuals(0.04)
        labels1 = [dict(x) for x in c.overlayLabels]
        assert labels1 != labels0
        # wheel zoom -> labels recomputed
        c.mouseWheel(700.0, 430.0, 1.2)
        for _ in range(30):
            c._scene.tick(0.04)
            c._update_scene_visuals(0.04)
        labels2 = [dict(x) for x in c.overlayLabels]
        assert labels2 != labels1
        # reset camera -> recomputed and different from zoomed/orbited
        c.reset_camera()
        for _ in range(30):
            c._scene.tick(0.04)
            c._update_scene_visuals(0.04)
        labels3 = [dict(x) for x in c.overlayLabels]
        assert labels3 and labels3 != labels2
        # planet view clears ship HP labels; returning to ship restores them
        c.setViewMode("planet")
        assert c.overlayLabels == []
        c.setViewMode("ship")
        assert c.overlayLabels and len(c.overlayLabels) >= 2
    finally:
        c.shutdown()


def test_v7_hover_light_highlight_no_scene_rebuild(qapp, tmp_path: Path):
    c = _flight(tmp_path)
    try:
        tank = next(p for p in c._mock_runtime.analysis["parts"] if p.get("kind") == "tank")
        uid = int(tank["uid"])
        xy = c._scene.screen_position_of_uid(uid)
        assert xy is not None
        ver0 = int(c._scene.bridge.sceneVersion)
        c._hover_uid = -1
        c._hp_changed = False
        c.mouseHover(xy[0], xy[1])
        assert c._hover_uid == uid
        assert int(c._scene.bridge.hoveredUid) == uid
        assert int(c._scene.bridge.sceneVersion) == ver0  # no full scene rebuild
        assert c._hp_changed is False
        assert c._selected_uid == -1
        # moving off clears hover with still no scene rebuild
        c.mouseHover(3.0, 3.0)
        assert c._hover_uid == -1
        assert int(c._scene.bridge.sceneVersion) == ver0
    finally:
        c.shutdown()


# ------------------------------------------------------------------ 5. part detail QML hit shield
def test_v7_part_detail_panel_blocks_pointer_in_qml():
    qml = Path(__file__).resolve().parents[1] / "qml_v5" / "FlightPage.qml"
    txt = qml.read_text(encoding="utf-8")
    idx = txt.find("id: partDetailPanel")
    assert idx >= 0
    tail = txt[idx:idx + 3500]
    assert "MouseArea" in tail
    assert "acceptedButtons: Qt.AllButtons" in tail
    assert "preventStealing: true" in tail
    assert "z: 0" in tail
