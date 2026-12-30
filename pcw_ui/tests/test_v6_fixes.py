"""v6 interaction-fix regressions: save-as/fixture guard, live auto-resize preview, flight panels & destroyed parts."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from pcw_ui.v4 import design_page as dp
from pcw_ui.v4.design_page import DesignPageController
from pcw_ui.v4.flight_page import FlightPageController

ROOT = Path(__file__).resolve().parents[2]
TRAINER = ROOT / "fixtures" / "crafts" / "trainer_v5.pcwcraft.json"


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication(["pcw-v6-test"])


def test_designer_save_from_fixture_copies_to_visible_default_dir(qapp, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dp, "_default_save_dir", lambda: tmp_path / "Documents" / "PCWEngine" / "designs")
    before = TRAINER.read_bytes()
    c = DesignPageController(None, mock=True, open_path=str(TRAINER), width=1280, height=720,
                             layout_path=tmp_path / "layout.json")
    try:
        # fixtures are read-only examples; opening one must not expose it as a writable target
        assert c.savedPath in ("", None)
        c.save()
        saved = Path(c.savedPath)
        assert saved.exists() and saved.is_file()
        assert saved.parent == tmp_path / "Documents" / "PCWEngine" / "designs"
        assert TRAINER.read_bytes() == before, "save must never overwrite the repository fixture"
        assert "已保存" in (c.statusText or "") and str(saved) in (c.statusText or "")
        # explicit save-as writes to a user chosen path and updates the displayed path
        custom = tmp_path / "my ship.pcwcraft.json"
        c.saveAs(str(custom))
        assert custom.exists() and Path(c.savedPath) == custom.resolve()
        # save-as must refuse repository fixtures
        c.saveAs(str(ROOT / "fixtures" / "crafts" / "should_not_write.pcwcraft.json"))
        assert not (ROOT / "fixtures" / "crafts" / "should_not_write.pcwcraft.json").exists()
        assert Path(c.savedPath) == custom.resolve()
    finally:
        c.shutdown()


def test_designer_auto_resize_neighbor_follows_drag_immediately(qapp, tmp_path: Path):
    c = DesignPageController(None, mock=True, width=1280, height=720,
                             layout_path=tmp_path / "layout.json")
    try:
        c.buildDemoCraft()
        c._auto_resize = True
        parts = {p["def"]: p["uid"] for p in c.partsModel}
        tank, ctrl_uid = parts["tank_steel_kerolox"], parts["ctrl_uncrewed"]
        c.selectPart(tank)
        c._refresh_overlays()
        h = next(q for q in c.shapeHandles if q["kind"] == "radius_top")
        p0 = next(p for p in c._analysis["parts"] if p["uid"] == tank)
        r0 = float(p0["r_top_m"])
        arm = float(h.get("arm", 0.40))
        c.mousePress(h["x"], h["y"], "left")
        c3 = c._drag["center3"]; d0 = c._drag["d0"]
        # move cursor +0.15 m along the arrow (0.05 m grid)
        w = (c3[0] + d0[0] * (r0 + arm + 0.15), c3[1], c3[2] + d0[2] * (r0 + arm + 0.15))
        sp = c._scene.camera.project(w)
        c.mouseMove(sp[0], sp[1])
        pv_tank = next(p for p in c._preview_parts if p["uid"] == tank)
        pv_ctrl = next(p for p in c._preview_parts if p["uid"] == ctrl_uid)
        assert pv_tank["r_top_m"] == pytest.approx(r0 + 0.15, abs=0.03)
        assert pv_ctrl["r_bottom_m"] == pytest.approx(r0 + 0.15, abs=0.03), "neighbor must follow live, not on release"
        hs_now = next(q for q in c.shapeHandles if q["kind"] == "radius_top")
        assert float(hs_now["radius"]) == pytest.approx(r0 + 0.15, abs=0.03), "overlay arrow follows the same frame"
        c.mouseRelease(sp[0], sp[1], "left")
        core_ctrl = next(p for p in c._analysis["parts"] if p["uid"] == ctrl_uid)
        assert float(core_ctrl["r_bottom_m"]) == pytest.approx(r0 + 0.15, abs=0.03)
    finally:
        c.shutdown()


def test_flight_panels_can_reopen_after_master_switch_off_and_planet_view(qapp, tmp_path: Path):
    f = FlightPageController(None, mock=True, craft_path=str(TRAINER), width=1280, height=720,
                             layout_path=tmp_path / "layout.json",
                             settings_path=tmp_path / "settings.json")
    try:
        # master switch off (as after clicking 浮窗 off), then menu/button path must restore it
        f.togglePanels()
        assert f.panelsVisible is False
        f.showPanels()
        assert f.panelsVisible is True
        f.togglePanels()
        assert f.panelsVisible is False
        f.togglePanels()
        assert f.panelsVisible is True
        # QML: only the planet-view panel may depend on isPlanetView; ship panels open in either view
        qml = (ROOT / "pcw_ui" / "qml_v5" / "FlightPage.qml").read_text(encoding="utf-8")
        for ln in qml.splitlines():
            if "forceHidden" in ln and "panelsVisible" in ln:
                assert "|| backend.isPlanetView" not in ln
        # menu's individual 显示 button and 全部显示 call showPanels() before showPanel()
        assert qml.count("backend.showPanels()") >= 2
    finally:
        f.shutdown()


def test_flight_destroyed_part_removed_from_scene_but_kept_in_hp_state(qapp, tmp_path: Path):
    f = FlightPageController(None, mock=True, craft_path=str(TRAINER), width=1280, height=720,
                             layout_path=tmp_path / "layout.json",
                             settings_path=tmp_path / "settings.json")
    try:
        assert f._scene is not None
        # baseline: all parts in scene
        f._update_hp_colors_refresh()
        raw0 = getattr(f._scene.bridge, "_parts_json", "") or "[]"
        parts0 = json.loads(raw0) if raw0.strip().startswith("[") else json.loads(raw0).get("parts", [])
        uids0 = {int(p.get("uid", -1)) for p in parts0}
        assert len(uids0) >= 3
        target_uid = sorted(uids0)[1]
        f._hp_state[target_uid] = {"uid": target_uid, "hp": 0.0, "max_hp": 100.0, "destroyed": True}
        f._hp_changed = True
        f._update_hp_colors_refresh()
        raw1 = getattr(f._scene.bridge, "_parts_json", "") or "[]"
        parts1 = json.loads(raw1) if raw1.strip().startswith("[") else json.loads(raw1).get("parts", [])
        uids1 = {int(p.get("uid", -1)) for p in parts1}
        assert target_uid not in uids1, "destroyed part must vanish from the 3D scene"
        assert target_uid in f._hp_state, "HP panel still records the destroyed part"
        # restore for cleanliness
        f._hp_state.pop(target_uid, None)
        f._hp_changed = True
        f._update_hp_colors_refresh()
    finally:
        f.shutdown()
