"""Pure-Python tests for the central input map, InputState and UiSettings persistence."""

from __future__ import annotations

import json

import pytest

from pcw_ui.ui.input_map import (
    ACTION_TABLE,
    DEFAULT_BINDINGS,
    DEFAULT_OPTIONS,
    REBINDABLE_ACTIONS,
    STICK_SIGN,
    InputMap,
    InputState,
    UiSettings,
    normalize_token,
)


# ---------------------------------------------------------------------- default key table
def test_default_bindings_match_task_book():
    expected = {
        "pitch_down": ["W"],
        "pitch_up": ["S"],
        "yaw_left": ["A"],
        "yaw_right": ["D"],
        "roll_left": ["Q"],
        "roll_right": ["E"],
        "throttle_up": ["SHIFT"],
        "throttle_down": ["CTRL"],
        "throttle_max": ["Z"],
        "throttle_zero": ["X"],
        "next_stage": ["SPACE"],
        "camera_reset": ["F"],
        "toggle_panels": ["TAB"],
        "pause": ["P"],
        "reset_flight": ["R"],
        "help": ["H", "?"],
        "escape": ["ESC"],
    }
    for action, keys in expected.items():
        assert DEFAULT_BINDINGS[action] == keys, action
    # every default token is unique across actions
    flat = [k for keys in DEFAULT_BINDINGS.values() for k in keys]
    assert len(flat) == len(set(flat))


def test_rebindable_actions_cover_flight_controls():
    for action in ("pitch_down", "pitch_up", "yaw_left", "yaw_right", "roll_left", "roll_right", "throttle_up", "throttle_down", "next_stage", "toggle_panels", "pause", "help", "camera_reset", "reset_flight"):
        assert action in REBINDABLE_ACTIONS, action
    assert "escape" not in REBINDABLE_ACTIONS  # Esc is reserved for closing overlays


def test_stick_sign_table_centralises_core_convention():
    # core: +pitch lowers elevation (低头); +yaw moves nose left; +roll tilts top left
    assert STICK_SIGN["pitch_down"] > 0 and STICK_SIGN["pitch_up"] < 0
    assert STICK_SIGN["yaw_left"] > 0 and STICK_SIGN["yaw_right"] < 0
    assert STICK_SIGN["roll_left"] > 0 and STICK_SIGN["roll_right"] < 0
    assert all(abs(v) == 1.0 for v in STICK_SIGN.values())


# ---------------------------------------------------------------------- InputState edges
def test_input_state_auto_repeat_is_ignored_not_treated_as_new_press():
    st = InputState()
    assert st.key_down("w") is True
    assert st.key_down("W") is False  # auto-repeat while held
    st.key_down("W")
    assert st.repeat_ignored == 2
    assert st.down == {"W"}
    assert st.pressed == ["W"]
    assert st.key_up("W") is True
    assert st.key_up("W") is False
    assert st.released == ["W"]


def test_focus_lost_clears_all_held_keys_and_mouse_buttons():
    st = InputState()
    st.key_down("W")
    st.key_down("SHIFT")
    st.mouse_move(10.0, 20.0)
    st.mouse_press("left")
    st.wheel(2.0)
    st.focus_lost()
    assert st.down == set() and st.mouse_down == set()
    assert st.focus_lost_count == 1
    edges = st.consume_edges()
    assert edges["pressed"] == [] and edges["mouse_pressed"] == [] and edges["wheel"] == 0.0
    im = InputMap()
    assert im.stick(st) == {"pitch": 0.0, "yaw": 0.0, "roll": 0.0}
    assert im.throttle_key_direction(st) == 0.0


def test_consume_edges_returns_and_clears_one_frame_lists():
    st = InputState()
    st.key_down("Space")
    st.key_up("Space")
    st.mouse_press("right")
    st.mouse_release("right")
    st.double_click = True
    e1 = st.consume_edges()
    assert e1["pressed"] == ["SPACE"] and e1["released"] == ["SPACE"]
    assert e1["mouse_pressed"] == ["right"] and e1["mouse_released"] == ["right"]
    assert e1["double_click"] is True
    e2 = st.consume_edges()
    assert e2["pressed"] == [] and e2["double_click"] is False


# ---------------------------------------------------------------------- stick mapping
def test_wasd_qe_map_to_core_stick_axes():
    im = InputMap()

    def stick(*tokens):
        st = InputState()
        for t in tokens:
            st.key_down(t)
        return im.stick(st)

    assert stick("W") == {"pitch": 1.0, "yaw": 0.0, "roll": 0.0}  # 低头
    assert stick("S") == {"pitch": -1.0, "yaw": 0.0, "roll": 0.0}  # 抬头
    assert stick("A") == {"pitch": 0.0, "yaw": 1.0, "roll": 0.0}  # 左偏航
    assert stick("D") == {"pitch": 0.0, "yaw": -1.0, "roll": 0.0}  # 右偏航
    assert stick("Q") == {"pitch": 0.0, "yaw": 0.0, "roll": 1.0}  # 左滚转
    assert stick("E") == {"pitch": 0.0, "yaw": 0.0, "roll": -1.0}  # 右滚转
    # opposite keys cancel
    assert stick("W", "S")["pitch"] == 0.0
    # key-up returns the axis to zero (held only while down)
    st = InputState()
    st.key_down("W")
    assert im.stick(st)["pitch"] == 1.0
    st.key_up("W")
    assert im.stick(st)["pitch"] == 0.0


def test_throttle_keys_are_continuous_and_zx_one_shot():
    im = InputMap()
    st = InputState()
    st.key_down("SHIFT")
    assert im.throttle_key_direction(st) == 1.0
    st.key_up("SHIFT")
    st.key_down("CTRL")
    assert im.throttle_key_direction(st) == -1.0
    st.key_down("SHIFT")
    assert im.throttle_key_direction(st) == 0.0
    st.focus_lost()
    assert im.throttle_key_direction(st) == 0.0
    st = InputState()
    st.key_down("Z")
    assert "throttle_max" in im.pressed_actions(st.pressed)
    st = InputState()
    st.key_down("X")
    assert "throttle_zero" in im.pressed_actions(st.pressed)
    st = InputState()
    st.key_down("Space")
    assert im.pressed_actions(st.pressed) == {"next_stage"}


# ---------------------------------------------------------------------- rebinding
def test_set_binding_success_and_conflict_detection():
    im = InputMap()
    ok, conflict = im.set_binding("pitch_up", "T")
    assert ok is True and conflict is None
    assert im.keys_for("pitch_up") == ["T"]
    # W is owned by pitch_down → rejected, original binding untouched
    ok, conflict = im.set_binding("pitch_up", "w")
    assert ok is False and conflict == "pitch_down"
    assert im.keys_for("pitch_up") == ["T"]
    assert "占用" in im.conflict_text(conflict)
    assert im.conflict_text(None) == ""
    # unknown action / empty token
    assert im.set_binding("does_not_exist", "K") == (False, None)
    assert im.set_binding("pitch_up", "  ") == (False, None)
    # re-binding to the same key the action already has is allowed
    ok, conflict = im.set_binding("pitch_up", "T")
    assert ok is True and conflict is None


def test_action_lookup_and_pressed_actions():
    im = InputMap()
    assert im.action_for_key("w") == "pitch_down"
    assert im.action_for_key("?") == "help"
    assert im.action_for_key("F13") is None
    assert im.pressed_actions(["H"]) == {"help"}
    assert im.pressed_actions(["?"]) == {"help"}
    assert im.pressed_actions(["tab", "p"]) == {"toggle_panels", "pause"}
    # v3: Space triggers ONLY next_stage — never a focused button's "click" action or anything else
    assert im.pressed_actions(["SPACE"]) == {"next_stage"}
    # chord bindings on the designer map match held modifier tokens
    dm = InputMap("design")
    assert dm.pressed_actions(["CTRL+Z"]) == {"undo"}
    assert dm.pressed_actions(["Z"], {"CTRL"}) == {"undo"}
    assert dm.pressed_actions(["CTRL+SHIFT+Z"]) >= {"redo_alt"}
    assert dm.pressed_actions(["DELETE"]) == {"delete_part"}


def test_reset_defaults_restores_every_action():
    im = InputMap()
    im.set_binding("pitch_up", "T")
    im.set_binding("next_stage", "J")
    im.reset_defaults()
    assert im.keys_for("pitch_up") == ["S"]
    assert im.keys_for("next_stage") == ["SPACE"]
    assert im.to_dict() == {k: list(v) for k, v in DEFAULT_BINDINGS.items()}


def test_help_rows_are_generated_from_live_bindings():
    im = InputMap()
    rows = im.help_rows()
    assert len(rows) == len(ACTION_TABLE)
    by_action = {r["action"]: r for r in rows}
    assert by_action["pitch_down"]["keys"] == "W"
    assert by_action["next_stage"]["keys"] == "Space"
    assert by_action["help"]["keys"] == "H / ?"
    assert by_action["throttle_up"]["keys"] == "Shift"
    assert by_action["throttle_down"]["keys"] == "Ctrl"
    im.set_binding("pitch_up", "T")
    assert {r["action"]: r for r in im.help_rows()}["pitch_up"]["keys"] == "T"
    # the designer has its own independent table
    dmap = InputMap("design")
    d_actions = {r["action"] for r in dmap.help_rows()}
    assert {"undo", "redo", "focus", "reset_view", "delete_part", "toggle_panels"} <= d_actions
    assert "next_stage" not in d_actions


def test_key_text_display_names():
    im = InputMap()
    assert im.key_text("escape") == "Esc"
    assert im.key_text("next_stage") == "Space"
    assert im.key_text("throttle_up") == "Shift"
    assert im.key_text("toggle_panels") == "Tab"
    assert im.key_text("help") == "H / ?"
    assert im.key_text("pitch_down") == "W"
    assert normalize_token(" space ") == "SPACE"
    assert im.key_text("camera_reset") == "F"
    dmap = InputMap("design")
    assert dmap.key_text("undo") == "Ctrl+Z" and dmap.key_text("redo") == "Ctrl+Y"


# ---------------------------------------------------------------------- persisted settings
def test_settings_rebind_persists_and_reloads(tmp_path):
    path = tmp_path / "ui_settings.json"
    s = UiSettings(path)
    assert s.option("rings_visible") is True
    assert s.option("ring_radius_scale") == 1.0
    ok, msg = s.rebind("pitch_up", "T")
    assert ok is True and msg == ""
    ok, msg = s.rebind("pitch_up", "W")  # conflict with pitch_down
    assert ok is False and "占用" in msg
    assert s.input_map.keys_for("pitch_up") == ["T"]
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 3

    reloaded = UiSettings.load(path)
    assert reloaded.input_map.keys_for("pitch_up") == ["T"]
    assert reloaded.option("rings_visible") is True

    reloaded.reset_bindings()
    again = UiSettings.load(path)
    assert again.input_map.keys_for("pitch_up") == ["S"]


def test_settings_options_are_clamped_and_persisted(tmp_path):
    path = tmp_path / "ui_settings.json"
    s = UiSettings(path)
    assert s.set_option("ring_radius_scale", 9.9) == 2.0
    assert s.set_option("ring_radius_scale", 0.1) == 0.8
    assert s.set_option("ring_radius_scale", float("nan")) == 1.0
    assert s.set_option("ring_radius_scale", "bad") == 1.0
    s.set_option("rings_visible", False)
    s.set_option("ring_radius_scale", 1.4)
    assert s.save() is True
    loaded = UiSettings.load(path)
    assert loaded.options == {"rings_visible": False, "ring_radius_scale": 1.4, "damage_overlay": False}
    assert loaded.to_dict()["options"] == loaded.options


def test_corrupt_or_partial_settings_file_falls_back_gracefully(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    s = UiSettings.load(bad)
    assert s.input_map.keys_for("pitch_up") == ["S"]
    assert s.options == DEFAULT_OPTIONS
    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps({"bindings": {"pitch_up": "T", "unknown_action": ["K"]}, "options": {"ring_radius_scale": "oops"}}), encoding="utf-8")
    s2 = UiSettings.load(partial)
    assert s2.input_map.keys_for("pitch_up") == ["T"]
    assert "unknown_action" not in s2.input_map.bindings
    assert s2.option("ring_radius_scale") == 1.0
    assert s2.option("rings_visible") is True
    # per-app independence: a flight settings file never leaks design bindings (and vice versa)
    s3 = UiSettings(tmp_path / "design.json", app="design")
    assert s3.input_map.keys_for("undo") == ["CTRL+Z"]
    assert json.loads((tmp_path / "design.json").read_text(encoding="utf-8") if s3.save() else "{}")["app"] == "design"
    assert "PCWEngine" in str(mod_default := __import__("pcw_ui.ui.input_map", fromlist=["default_settings_path"]).default_settings_path("design"))
    assert mod_default.name != "ui_settings.json"


def test_default_settings_path_lives_in_user_config_not_repo(monkeypatch, tmp_path):
    from pcw_ui.ui import input_map as mod

    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    p = mod.default_settings_path()
    assert str(p).startswith(str(tmp_path / "appdata"))
    assert p.name == "ui_settings.json" and "PCWEngine" in p.parts


def test_pure_logic_modules_do_not_import_qt(repo_root):
    for rel in ("pcw_ui/render/timeline.py", "pcw_ui/render/attitude_gizmo.py", "pcw_ui/render/plume_model.py", "pcw_ui/ui/input_map.py", "pcw_ui/assets/part_geometry.py", "pcw_ui/assets/geometry_check.py"):
        src = (repo_root / rel).read_text(encoding="utf-8")
        assert "PySide6" not in src and "QtCore" not in src and "QtQuick" not in src, rel