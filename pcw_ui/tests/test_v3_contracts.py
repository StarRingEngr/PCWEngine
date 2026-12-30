"""v3 structural contracts: app separation, rectilinear UI audit, layout persistence, authored
models, preview sheet, craft-serve adapter and input safety."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from pcw_ui.ui.input_map import InputMap, InputState
from pcw_ui.ui.layout_store import LayoutStore, default_layout_path, _clean_panel


# ---------------------------------------------------------------------- app separation
def test_design_and_flight_are_independent_applications(repo_root: Path):
    root = repo_root / "pcw_ui"
    # each app has its own package, QML root and entry
    for app, qml_dir, qml_root in (("design", "qml_design", "DesignRoot.qml"), ("flight", "qml_flight", "FlightRoot.qml")):
        assert (root / app / "__init__.py").is_file()
        assert (root / app / "controller.py").is_file()
        assert (root / app / "__main__.py").is_file()
        assert (root / qml_dir / qml_root).is_file()
        # every app owns its own controller class; there is no shared mode controller
        src = (root / app / "controller.py").read_text(encoding="utf-8")
        assert ("class DesignController" if app == "design" else "class FlightController") in src
        assert "class UiController" not in src
        assert ("set_mode(" not in src) or app == "flight"  # design never toggles a mode switch
    # flight QML has no editing panels; design QML has no flight HUD-only things
    flight_qml = (root / "qml_flight" / "FlightRoot.qml").read_text(encoding="utf-8")
    for forbidden in ("零件库", "属性与接口", "Stage 草稿", "addPart", "removePart", "setProperty"):
        assert forbidden not in flight_qml, forbidden
    design_qml = (root / "qml_design" / "DesignRoot.qml").read_text(encoding="utf-8")
    for needed in ("零件库", "属性与接口", "分级计划", "分析与校验", "FloatingPanel"):
        assert needed in design_qml, needed
    # both apps use FloatingPanel for auxiliary panels
    assert flight_qml.count("FloatingPanel") >= 4
    assert design_qml.count("FloatingPanel") >= 4
    # no shared legacy single-window controller/qml remains
    assert not (root / "ui" / "controller.py").exists()
    assert not (root / "qml" / "Main.qml").exists()


def test_ui_layer_never_parses_jno_xml_or_reimplements_physics(repo_root: Path):
    root = repo_root / "pcw_ui"
    for py in root.rglob("*.py"):
        if "tests" in py.parts:
            continue
        src = py.read_text(encoding="utf-8")
        assert "xml.etree" not in src and "ElementTree" not in src and "minidom" not in src, py.name
    # the designer edits only through craft-serve (client), never writes craft JSON itself
    design = (root / "design" / "controller.py").read_text(encoding="utf-8")
    assert "CraftServeClient" in design
    assert "write_text" not in design.replace("file dialog", "")  # no direct JSON file writes
    cc = (root / "design" / "craft_client.py").read_text(encoding="utf-8")
    assert "craft-serve" in cc and "run_pcwformats_import" in cc


# ---------------------------------------------------------------------- rectilinear audit
def test_qml_radius_audit_all_zero_except_3d_rings(repo_root: Path):
    root = repo_root / "pcw_ui"
    qml_files = sorted(list((root / "qml").glob("*.qml")) + list((root / "qml_design").glob("*.qml")) + list((root / "qml_flight").glob("*.qml")) + list((root / "qml_launcher").glob("*.qml")))
    assert len(qml_files) >= 12  # 10 shared + DesignRoot.qml + FlightRoot.qml
    non_zero = []
    radius_assign = 0
    for f in qml_files:
        src = f.read_text(encoding="utf-8")
        # strip line comments before scanning
        code = "\n".join(re.sub(r"//.*$", "", ln) for ln in src.splitlines())
        for m in re.finditer(r"\bradius\s*:\s*([^;\n}]+)", code):
            radius_assign += 1
            expr = m.group(1).strip().rstrip("}").strip()
            if expr not in ("0", "Theme.radius"):
                non_zero.append((f.name, expr))
        assert "PillButton" not in code and "GlassPanel" not in code, f.name
    assert non_zero == [], non_zero
    theme = (root / "qml" / "Theme.qml").read_text(encoding="utf-8")
    assert re.search(r"property\s+int\s+radius\s*:\s*0\b", theme)
    # the only circular drawing is the 3D attitude ring overlay (Canvas), never a Rectangle radius
    rings = (root / "qml" / "RingsOverlay.qml").read_text(encoding="utf-8")
    assert "Canvas" in rings and "arc(" in rings
    assert "Canvas.Immediate" not in "\n".join(ln for ln in rings.splitlines() if not ln.strip().startswith("//"))
    # no looping opacity "active pulse" animations
    for f in qml_files:
        raw = f.read_text(encoding="utf-8")
        code = "\n".join(ln.split("//")[0] for ln in raw.splitlines())
        assert "loops: Animation.Infinite" not in code, f.name
        assert "Canvas.Immediate" not in code, f.name


def test_buttons_never_take_keyboard_focus_and_floating_panel_supports_contract(repo_root: Path):
    btn = (repo_root / "pcw_ui" / "qml" / "SquareButton.qml").read_text(encoding="utf-8")
    assert "focusPolicy" not in btn and "activeFocusOnTab" not in btn
    assert "MouseArea" in btn and "radius: 0" in btn
    fp = (repo_root / "pcw_ui" / "qml" / "FloatingPanel.qml").read_text(encoding="utf-8")
    for capability in ("dragArea", "collapsed", "panelVisible", "snapEdge", "_applySnap", "resizable", "minW", "minH", "bringToFront", "defaultState", "loadFromStore", "persist", "showPanel", "hidePanel", "toggleCollapsed", "onResetRequested", "SizeFDiagCursor", "SizeHorCursor", "SizeVerCursor"):
        assert capability in fp, capability
    assert "default property alias" in fp  # children go into the body, not on the title bar


# ---------------------------------------------------------------------- layout persistence
def _defaults():
    return {
        "a": {"x": 10.0, "y": 20.0, "w": 200.0, "h": 150.0, "collapsed": False, "visible": True, "z": 1, "snap": ""},
        "b": {"x": 300.0, "y": 20.0, "w": 240.0, "h": 180.0, "collapsed": False, "visible": True, "z": 2, "snap": "right"},
    }


def test_layout_store_persists_move_collapse_hide_z_and_reset(tmp_path: Path):
    path = tmp_path / "layout_design.json"
    st = LayoutStore("design", _defaults(), path)
    st.set("a", {"x": 55.0, "y": 90.0, "collapsed": True, "snap": "left"})
    st.set("b", {"visible": False})
    # v7 UI fix: both panels are clamped to the minimum z=3 above viewMouse, so raising 'a'
    # above 'b' must allocate 4 instead of returning 0/1/2.
    assert st.bring_to_front("a") == 4
    assert st.save() is True
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["app"] == "design" and raw["version"] == 1
    assert raw["panels"]["a"]["x"] == 55.0 and raw["panels"]["a"]["collapsed"] is True and raw["panels"]["a"]["snap"] == "left"
    assert raw["panels"]["b"]["visible"] is False
    # reload in a fresh store (simulates app restart)
    st2 = LayoutStore("design", _defaults(), path)
    st2.load()
    assert st2.state("a") == st.panels["a"] and st2.state("b")["visible"] is False and st2.state("a")["z"] == 4
    # reset restores defaults and saves
    st2.reset()
    dflt_a = dict(_defaults()["a"]); dflt_a["z"] = 3
    assert st2.state("a") == dflt_a and st2.save() is True
    st3 = LayoutStore("design", _defaults(), path)
    st3.load()
    assert st3.state("a") == dflt_a
    # separate app file → independent state
    flight_path = tmp_path / "layout_flight.json"
    sf = LayoutStore("flight", _defaults(), flight_path)
    sf.set("a", {"collapsed": True})
    sf.save()
    st4 = LayoutStore("design", _defaults(), path)
    st4.load()
    assert st4.state("a")["collapsed"] is False


def test_layout_store_corrupt_or_partial_file_falls_back(tmp_path: Path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    dflt_all = {k: dict(v) for k, v in _defaults().items()}
    for v in dflt_all.values():
        v["z"] = max(3, int(v["z"]))
    st = LayoutStore("flight", _defaults(), bad)
    st.load()
    assert st.state("a") == dflt_all["a"]
    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps({"version": 1, "app": "flight", "panels": {"a": {"x": "oops", "y": 33, "collapsed": "yes", "snap": "diagonal"}, "ghost": {"x": 1}}}), encoding="utf-8")
    st2 = LayoutStore("flight", _defaults(), partial)
    st2.load()
    assert st2.state("a")["x"] == 10.0 and st2.state("a")["y"] == 33.0
    assert st2.state("a")["collapsed"] is True and st2.state("a")["snap"] == ""
    assert "ghost" not in st2.panels and st2.state("b") == dflt_all["b"]
    # snapping sanitises unknown snap targets
    assert _clean_panel({"snap": "bottom"}, _defaults()["a"])["snap"] == ""


def test_default_layout_paths_are_per_app_in_user_config(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    d = default_layout_path("design")
    f = default_layout_path("flight")
    assert d != f and d.name == "layout_design.json" and f.name == "layout_flight.json"
    assert str(d).startswith(str(tmp_path / "appdata"))
    assert "PCWEngine" in d.parts


# ---------------------------------------------------------------------- authored models + preview sheet
def test_authored_models_validate_and_are_preferred_by_factory(repo_root: Path):
    from pcw_ui.assets import authored, factory, geometry_check as gc

    rep = authored.check_all()
    assert set(rep) >= {"probe_core", "capsule_mk1"}
    for did, r in rep.items():
        assert r["ok"] is True, r
    for def_id, ext in (("probe_core", (1.0, 1.0, 1.0)), ("capsule_mk1", (2.5, 3.0, 2.5))):
        p = authored.resolve(def_id, ext)
        assert p is not None and p.is_file() and p.parent == authored.MODELS_DIR
        assert factory.part_asset_path(def_id, ext) == p  # authored wins over cache
        res = authored.validate_authored(def_id, ext, tol_mm=1.0)
        assert res["ok"] is True, res
        bad = authored.validate_authored(def_id, (ext[0] * 2.0, ext[1], ext[2]), tol_mm=1.0)
        assert bad["ok"] is False and bad["errors"]
        assert authored.resolve(def_id, (ext[0] * 2.0, ext[1], ext[2])) is None  # mismatched → fallback
    # authored files are never inside the generated cache dir
    assert "cache" not in str(authored.MODELS_DIR).lower()
    # engine parts are never replaced by authored models (physics exit radius stays procedural)
    assert authored.resolve("engine_chem_m2", (1.8, 2.9, 1.8)) is None
    # geometry check merges authored validation into the overall pass flag
    g = gc.check_document(gc.load_default_document(), None)
    assert g["pass"] is True and g.get("authored_pass") is True
    assert set(g.get("authored") or {}) >= {"probe_core", "capsule_mk1"}
    assert all(r.get("ok") for r in (g.get("authored") or {}).values())


def test_preview_sheet_renders_all_parts_neutral_background(tmp_path: Path):
    from pcw_ui.assets import authored, preview_sheet

    out = tmp_path / "model_sheet.png"
    authored.warnings.clear()  # ignore deliberate bad-size probes from the previous test
    rep = preview_sheet.build_sheet(out, cols=6)
    assert out.is_file() and out.stat().st_size > 30_000
    assert rep["parts"] >= 18 and rep["authored"] >= 2 and rep["warnings"] == []
    head = out.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"


# ---------------------------------------------------------------------- craft-serve adapter
def test_craft_serve_client_catalog_and_friendly_errors(repo_root: Path, engine_exe):
    from pcw_ui.design.craft_client import CraftServeClient, CraftServeError, fetch_catalog

    cat = fetch_catalog(engine_exe, cwd=repo_root)
    parts = cat.get("parts") or []
    assert len(parts) >= 10
    by_id = {p["id"]: p for p in parts}
    assert "fuel_tank_medium" in by_id and "engine_chem_m2" in by_id
    tank = by_id["fuel_tank_medium"]
    assert tank.get("attachment_nodes") and tank.get("property_schema")
    fill = next(p for p in tank["property_schema"] if p["key"] == "fill")
    assert fill["editable"] is True and fill["min"] == 0.0 and fill["max"] == 1.0
    # friendly error mapping
    e = CraftServeError("node_occupied", "busy")
    assert "占用" in e.friendly() and "node_occupied" in str(e)
    assert "核心" in CraftServeError("unknown_op", "x").friendly() or "不支持" in CraftServeError("unknown_op", "x").friendly()
    # opening and querying state through the real service (read-only)
    cli = CraftServeClient(engine_exe, cwd=repo_root)
    try:
        assert cli.start() is True
        resp = cli.open(repo_root / "fixtures" / "crafts" / "new.pcwcraft.json")
        assert resp.get("craft") and len(resp["craft"].get("parts", [])) == 5
        st = cli.get_state()
        assert st.get("craft") and (st.get("analysis") or {}).get("wet_mass_kg", 0) > 0
    finally:
        cli.close()


def test_craft_serve_unavailable_is_detected_without_fake_editing(tmp_path: Path, repo_root: Path):
    from pcw_ui.design.craft_client import CraftServeClient

    cli = CraftServeClient(tmp_path / "does_not_exist.exe", cwd=repo_root)
    assert cli.start() is False
    assert cli.ready is False
    assert cli.reason and "未找到核心程序" in cli.reason  # explicit reason for the status strip


# ---------------------------------------------------------------------- input safety (v3 §9)
def test_space_only_triggers_next_stage_and_no_stuck_keys():
    im = InputMap("flight")
    st = InputState()
    # auto-repeat of Space never produces extra presses
    assert st.key_down("SPACE") is True
    assert im.pressed_actions(st.consume_edges()["pressed"]) == {"next_stage"}
    for _ in range(5):
        assert st.key_down("SPACE") is False
    assert st.consume_edges()["pressed"] == []
    assert st.repeat_ignored == 5
    # multi-key hold: W + SHIFT together, both tracked, stick + throttle combine
    st.key_down("W")
    st.key_down("SHIFT")
    assert im.stick(st)["pitch"] == 1.0 and im.throttle_key_direction(st) == 1.0
    assert im.pressed_actions(["W", "SHIFT"]) == {"pitch_down", "throttle_up"}
    # opening settings / overlay / clicking a window (focus loss) clears everything → no stuck keys
    st.focus_lost()
    assert st.down == set() and st.mouse_down == set()
    assert im.stick(st)["pitch"] == 0.0 and im.throttle_key_direction(st) == 0.0
    # text edit capture temporarily suppresses flight keys
    st.capture_active = True
    assert st.key_down("SPACE") is False and "SPACE" not in st.down
    st.capture_active = False
    assert st.key_down("SPACE") is True
    # stale key-up after focus loss is ignored
    st.focus_lost()
    assert st.key_up("SPACE") is False and st.down == set()
    # rebind conflict keeps original and reports the owner
    ok, msg = __import__("pcw_ui.ui.input_map", fromlist=["UiSettings"]).UiSettings(None).rebind("next_stage", "W")
    assert ok is False and "俯仰" in msg


def test_flight_controller_has_anchor_trace_and_event_mapping():
    from pcw_ui.flight import controller as fc

    src = Path(fc.__file__).read_text(encoding="utf-8")
    for name in ("def start_anchor_trace", "def stop_anchor_trace", "def _record_anchor_trace"):
        assert name in src, name
    for kind in ("GroundContact", "GroundImpact", "Landed", "StructuralBreakup", "ComponentSeparated", "Liftoff", "EngineIgnition", "StageActivated"):
        assert f'"{kind}"' in src, kind
    # standby must not fabricate a T+0 impact
    assert "GroundImpact" in fc.EVENT_ZH and "落地冲击" in fc.EVENT_ZH["GroundImpact"]


def test_flight_controller_uses_real_driver_entry_points():
    """Regression: Space/reset/time-scale must call the real EngineDriver API.

    Earlier revisions called non-existent ``send_command`` / ``reset_mission`` and only
    updated local fields for pause/time-scale, which silently broke stage activation
    after a mission reset and made time-scale buttons ineffective.
    """
    from pcw_ui.engine.driver import EngineDriver
    from pcw_ui.flight import controller as fc

    src = Path(fc.__file__).read_text(encoding="utf-8")
    assert "send_command(" not in src
    assert "reset_mission(" not in src
    for call in ("queue_stage_activate()", "request_reset()", "set_time_scale(v)", "set_paused(bool(self._user_paused))"):
        assert call in src, call
    # new generation must re-apply the displayed throttle to the fresh engine process
    assert "drv.set_throttle(float(self._throttle))" in src
    for name in ("queue_stage_activate", "request_reset", "set_time_scale", "set_paused", "set_throttle", "set_attitude_target"):
        assert hasattr(EngineDriver, name), name