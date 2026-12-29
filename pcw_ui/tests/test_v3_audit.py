"""v3 audit additions: launcher home, designer default shortcuts, FloatingPanel settings/help,
gimbal pivot alignment and designer mouse contract."""

from __future__ import annotations

from pathlib import Path

from pcw_ui.ui.input_map import DESIGN_ACTION_TABLE, FLIGHT_ACTION_TABLE, InputMap, InputState


def _keys(table, action: str):
    for a, _l, _d, keys, rebindable in table:
        if a == action:
            return list(keys), bool(rebindable)
    return None, False


def test_designer_default_shortcuts_are_rebindable_table_entries():
    keys_save, reb_save = _keys(DESIGN_ACTION_TABLE, "save")
    keys_test, reb_test = _keys(DESIGN_ACTION_TABLE, "test_flight")
    assert keys_save == ["CTRL+S"] and reb_save
    assert keys_test == ["CTRL+T"] and reb_test
    # flight keeps Space as the only next-stage key (no auto-repeat)
    keys_stage, _ = _keys(FLIGHT_ACTION_TABLE, "next_stage")
    assert keys_stage == ["SPACE"]
    im = InputMap(app="design")
    assert im.key_text("save").upper().replace(" ", "") in ("CTRL+S", "CTRL + S")
    assert im.key_text("test_flight").upper().replace(" ", "") in ("CTRL+T", "CTRL + T")
    # help rows list the designer shortcuts
    rows = {r["action"]: r for r in im.help_rows()}
    assert "save" in rows and "test_flight" in rows


def test_launcher_is_an_independent_home_without_mode_controller(repo_root: Path):
    src = (repo_root / "pcw_ui" / "launcher.py").read_text(encoding="utf-8")
    assert "DesignController" not in src and "FlightController" not in src
    assert "EngineDriver" not in src and "UiController" not in src
    for entry in ("newDesign", "openInDesigner", "openInFlight", "importJno", "launch_app"):
        assert f"def {entry}" in src, entry
    qml = (repo_root / "pcw_ui" / "qml_launcher" / "LauncherRoot.qml").read_text(encoding="utf-8")
    for needed in ("新建设计", "打开原生载具", "设计器", "飞行器", "导入 JNO"):
        assert needed in qml, needed
    # main module opens the launcher on no args and still forwards design/flight
    main = (repo_root / "pcw_ui" / "__main__.py").read_text(encoding="utf-8")
    assert "run_launcher" in main and "design" in main and "flight" in main
    from pcw_ui.launcher import blank_craft_dict
    doc = blank_craft_dict(scenario={"name": "tpl"})
    assert doc["format"] == "pcw.craft/1"
    assert len(doc["craft"]["parts"]) == 1 and doc["craft"]["parts"][0]["def"] == "capsule_mk1"
    assert doc["scenario"] == {"name": "tpl"}


def test_settings_and_help_are_floating_panels(repo_root: Path):
    qml = repo_root / "pcw_ui" / "qml"
    for name in ("SettingsOverlay.qml", "HelpOverlay.qml"):
        src = (qml / name).read_text(encoding="utf-8")
        assert "FloatingPanel" in src, name
        assert "panelId:" in src, name
        assert "onClosed:" in src, name
        # no full-screen modal dim rectangle / swallowing MouseArea
        assert "anchors.fill: parent; color: Qt.rgba(0, 0, 0" not in src
    flight = (repo_root / "pcw_ui" / "qml_flight" / "FlightRoot.qml").read_text(encoding="utf-8")
    assert "SettingsOverlay" in flight and "HelpOverlay" in flight
    design = (repo_root / "pcw_ui" / "qml_design" / "DesignRoot.qml").read_text(encoding="utf-8")
    assert "SettingsOverlay" in design and "HelpOverlay" in design


def test_engine_gimbal_pivot_is_part_centre_and_bell_is_shortened():
    """UI gimbal pivot = core gimbal_pivot_local_m (part centre); visible bell stays ~0.78 m."""
    from pcw_ui.assets import part_geometry as pg
    lay = pg.engine_layout((1.8, 1.8, 2.9), 0.17)
    assert abs(lay["pivot_z"]) < 1e-9
    assert abs(lay["pivot_from_top_frac"] - 0.5) < 1e-9
    assert 0.7 <= lay["bell_len"] <= 0.9  # shortened visible bell
    assert abs((lay["bell_top"] + lay["bell_len"]) - lay["z1"]) < 1e-9  # ends on exit plane
    fixed = pg.engine_fixed_prims((1.8, 1.8, 2.9), 0.17)
    gimbal = pg.engine_gimbal_prims((1.8, 1.8, 2.9), 0.17)

    def z_range(p):
        if "z0" in p:
            return (float(p["z0"]), float(p["z1"]))
        z = float(p.get("z", 0.0))
        hz = float(p.get("sz", p.get("s", [0, 0, 0])[2]))  # box uses sx, sy, sz; sphere uses s
        return (z - hz * 0.5, z + hz * 0.5)

    # fixed mount stays above the pivot; gimbal stays below it (body +z toward exit)
    assert all(z_range(p)[1] <= 1e-6 for p in fixed)
    assert all(p.get("name") == "gimbal_joint" or z_range(p)[0] >= -0.01 for p in gimbal)
    # bell exit lip ends exactly on the part bottom (core nozzle_exit plane)
    lip = next(p for p in gimbal if p.get("name") == "exit_lip")
    assert abs(z_range(lip)[1] - 1.45) < 1e-9


def test_flight_ring_and_designer_mouse_contracts_in_source(repo_root: Path):
    root = repo_root / "pcw_ui"
    fc = (root / "flight" / "controller.py").read_text(encoding="utf-8")
    # locked flight camera: left button never starts orbit; only right-drag orbits
    seg = fc[fc.index("def mousePress"): fc.index("def mouseMove")]
    assert 'if btn == "left":' in seg
    assert 'if btn != "right":' in seg
    dc = (root / "design" / "controller.py").read_text(encoding="utf-8")
    seg2 = dc[dc.index("def mousePress"): dc.index("def mouseMove")]
    assert '"mode": "pick"' in seg2 and '"mode": "orbit"' in seg2
    # canopy honours core `loaded`
    assert '"loaded" in p' in fc