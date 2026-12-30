"""Keyboard / mouse input state, per-application rebindable action maps and settings (v3).

Pure Python (no Qt).  The flight app and the designer each own an **independent** keymap,
settings file and :class:`InputState`; there is no shared "mode controller".  QML only
forwards raw events; the controller translates Qt key codes / modifiers into canonical
tokens (``"W"``, ``"SPACE"``, ``"SHIFT"``, ``"CTRL+Z"`` …) and feeds :class:`InputState`.

Rules (task book §9):

* ``key_down`` sets the key down and records exactly one ``pressed`` edge; repeated
  ``key_down`` events (auto-repeat) are counted as ``repeat_ignored`` and never create an
  edge or a second action; a held key keeps producing its continuous "down" state;
* ``key_up`` clears it and records a ``released`` edge; unknown key-ups are ignored;
* window deactivation / settings dialogs / text capture call :meth:`InputState.clear`
  so no key can stick;
* simultaneous keys are supported (W+S cancels on the shared axis, SHIFT + W combine);
* chord actions such as ``CTRL+Z`` are stored as ``"CTRL+Z"`` and matched against the
  currently held modifier set.

Flight stick sign conventions (core ``SendInput.pitch/yaw/roll``):

* core ``+pitch``  → nose lowers → ``W`` = 低头 = +1
* core ``+yaw``    → nose moves left → ``A`` = 左偏航 = +1
* core ``+roll``   → top tilts left → ``Q`` = 左滚转 = +1
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

# ---------------------------------------------------------------------- action tables
# (action, label, description, keys, rebindable)
# --- flight (task book §9 defaults)
FLIGHT_ACTION_TABLE: List[Tuple[str, str, str, List[str], bool]] = [
    ("next_stage", "激活下一级", "Space 只发送“激活下一级”（点火 / 关机 / 开伞）", ["SPACE"], True),
    ("throttle_up", "油门增加", "按住 Shift 推油门", ["SHIFT"], True),
    ("throttle_down", "油门减少", "按住 Ctrl 收油门", ["CTRL"], True),
    ("throttle_max", "满油门", "Z 油门推到 100%", ["Z"], True),
    ("throttle_zero", "切断油门", "X 油门收到 0%", ["X"], True),
    ("pitch_down", "俯仰 · 低头", "W 低头（推杆压低目标仰角）", ["W"], True),
    ("pitch_up", "俯仰 · 抬头", "S 抬头（拉杆抬高目标仰角）", ["S"], True),
    ("yaw_left", "偏航 · 左", "A 左偏航", ["A"], True),
    ("yaw_right", "偏航 · 右", "D 右偏航", ["D"], True),
    ("roll_left", "滚转 · 左", "Q 左滚转", ["Q"], True),
    ("roll_right", "滚转 · 右", "E 右滚转", ["E"], True),
    ("camera_reset", "复位视角", "F 或双击视口复位相机环绕角/距离（不是跟随开关）", ["F"], True),
    ("toggle_panels", "显示 / 隐藏全部浮窗", "Tab 切换浮窗显示（干净视口）", ["TAB"], True),
    ("pause", "暂停 / 继续", "P 暂停或继续仿真", ["P"], True),
    ("reset_flight", "重置飞行", "R 连按两次确认重置飞行", ["R"], True),
    ("help", "帮助 / 键位表", "H 或 ? 打开帮助", ["H", "?"], True),
    ("escape", "关闭 / 取消", "Esc 关闭弹层或取消改键", ["ESC"], False),
]

# --- designer
DESIGN_ACTION_TABLE: List[Tuple[str, str, str, List[str], bool]] = [
    ("undo", "撤销", "Ctrl+Z 撤销上一次编辑", ["CTRL+Z"], True),
    ("redo", "重做", "Ctrl+Y 或 Ctrl+Shift+Z 重做", ["CTRL+Y"], True),
    ("redo_alt", "重做（备选）", "Ctrl+Shift+Z", ["CTRL+SHIFT+Z"], True),
    ("save", "保存", "Ctrl+S 保存当前原生包（仓库夹具请另存为）", ["CTRL+S"], True),
    ("test_flight", "试飞", "Ctrl+T 保存后启动飞行器子进程", ["CTRL+T"], True),
    ("focus", "聚焦选中件 / 整箭", "F 聚焦", ["F"], True),
    ("reset_view", "复位视角", "R 复位相机", ["R"], True),
    ("delete_part", "删除选中零件", "Delete 删除选中零件", ["DELETE"], True),
    ("toggle_panels", "显示 / 隐藏浮窗", "Tab 切换全部浮窗", ["TAB"], True),
    ("escape", "取消 / 关闭", "Esc 取消选择或关闭弹层", ["ESC"], False),
]

ACTION_TABLES: Dict[str, List[Tuple[str, str, str, List[str], bool]]] = {
    "flight": FLIGHT_ACTION_TABLE,
    "design": DESIGN_ACTION_TABLE,
}


def default_bindings(app: str) -> Dict[str, List[str]]:
    return {a[0]: list(a[3]) for a in ACTION_TABLES.get(app, FLIGHT_ACTION_TABLE)}


# Backwards-compatible names (flight defaults) used by older snippets/tests.
ACTION_TABLE = FLIGHT_ACTION_TABLE
DEFAULT_BINDINGS: Dict[str, List[str]] = default_bindings("flight")
ACTION_LABELS: Dict[str, str] = {a[0]: a[1] for a in FLIGHT_ACTION_TABLE}
REBINDABLE_ACTIONS: List[str] = [a[0] for a in FLIGHT_ACTION_TABLE if a[4]]

STICK_SIGN: Dict[str, float] = {
    "pitch_down": +1.0,
    "pitch_up": -1.0,
    "yaw_left": +1.0,
    "yaw_right": -1.0,
    "roll_left": +1.0,
    "roll_right": -1.0,
}
STICK_ACTIONS = {
    "pitch": ("pitch_down", "pitch_up"),
    "yaw": ("yaw_left", "yaw_right"),
    "roll": ("roll_left", "roll_right"),
}

TIME_SCALE_OPTIONS = [
    {"label": "1×", "value": 1.0},
    {"label": "2×", "value": 2.0},
    {"label": "5×", "value": 5.0},
    {"label": "10×", "value": 10.0},
]

DEFAULT_OPTIONS: Dict[str, Any] = {
    "rings_visible": True,
    "ring_radius_scale": 1.0,
    "damage_overlay": False,
}

MODIFIER_TOKENS = ("SHIFT", "CTRL", "ALT", "META")


def normalize_token(token: str) -> str:
    return str(token or "").strip().upper()


def split_chord(token: str) -> List[str]:
    return [p for p in normalize_token(token).split("+") if p]


def is_modifier_token(token: str) -> bool:
    return normalize_token(token) in MODIFIER_TOKENS


def _display_key(token: str) -> str:
    t = normalize_token(token)
    if "+" in t:
        return "+".join(_display_key(p) for p in split_chord(t))
    return {
        "SPACE": "Space",
        "SHIFT": "Shift",
        "CTRL": "Ctrl",
        "ALT": "Alt",
        "ESC": "Esc",
        "TAB": "Tab",
        "DELETE": "Delete",
        "DEL": "Delete",
        "RETURN": "Enter",
        "ENTER": "Enter",
        "BACKSPACE": "Backspace",
    }.get(t, t)


# ---------------------------------------------------------------------- live input state
class InputState:
    """Raw device state + one-frame edge lists.  Never driven by QML auto-repeat."""

    def __init__(self) -> None:
        self.down: Set[str] = set()
        self.pressed: List[str] = []
        self.released: List[str] = []
        self.mouse_x: float = 0.0
        self.mouse_y: float = 0.0
        self.mouse_down: Set[str] = set()
        self.mouse_pressed: List[str] = []
        self.mouse_released: List[str] = []
        self.wheel_steps: float = 0.0
        self.double_click: bool = False
        self.focus_lost_count: int = 0
        self.repeat_ignored: int = 0
        self.capture_active: bool = False

    # ---- keyboard
    def key_down(self, token: str) -> bool:
        t = normalize_token(token)
        if not t or self.capture_active:
            return False
        if t in self.down:
            self.repeat_ignored += 1
            return False  # auto-repeat: no new edge, state unchanged
        self.down.add(t)
        self.pressed.append(t)
        return True

    def key_up(self, token: str) -> bool:
        t = normalize_token(token)
        if t not in self.down:
            return False
        self.down.remove(t)
        self.released.append(t)
        return True

    def is_down(self, token: str) -> bool:
        return normalize_token(token) in self.down

    # ---- mouse
    def mouse_move(self, x: float, y: float) -> None:
        self.mouse_x = float(x)
        self.mouse_y = float(y)

    def mouse_press(self, button: str) -> None:
        b = str(button).lower()
        if b in self.mouse_down:
            return
        self.mouse_down.add(b)
        self.mouse_pressed.append(b)

    def mouse_release(self, button: str) -> None:
        b = str(button).lower()
        if b not in self.mouse_down:
            return
        self.mouse_down.remove(b)
        self.mouse_released.append(b)

    def mouse_is_down(self, button: str) -> bool:
        return str(button).lower() in self.mouse_down

    def wheel(self, steps: float) -> None:
        self.wheel_steps += float(steps)

    def double_click(self) -> None:
        self.double_click = True

    # ---- focus / frame edges
    def focus_lost(self) -> None:
        self.clear()
        self.focus_lost_count += 1

    def clear(self) -> None:
        self.down.clear()
        self.mouse_down.clear()
        self.pressed.clear()
        self.released.clear()
        self.mouse_pressed.clear()
        self.mouse_released.clear()
        self.wheel_steps = 0.0
        self.double_click = False

    def consume_edges(self) -> Dict[str, Any]:
        edges = {
            "pressed": list(self.pressed),
            "released": list(self.released),
            "mouse_pressed": list(self.mouse_pressed),
            "mouse_released": list(self.mouse_released),
            "wheel": self.wheel_steps,
            "double_click": self.double_click,
        }
        self.pressed.clear()
        self.released.clear()
        self.mouse_pressed.clear()
        self.mouse_released.clear()
        self.wheel_steps = 0.0
        self.double_click = False
        return edges


# ---------------------------------------------------------------------- bindings
class InputMap:
    """Rebindable action map for one application (``app="flight"|"design"``)."""

    def __init__(self, app: str = "flight", bindings: Optional[Dict[str, Iterable[str]]] = None) -> None:
        self.app = app if app in ACTION_TABLES else "flight"
        self.table = ACTION_TABLES[self.app]
        self.defaults: Dict[str, List[str]] = default_bindings(self.app)
        self.labels: Dict[str, str] = {a[0]: a[1] for a in self.table}
        self.descriptions: Dict[str, str] = {a[0]: a[2] for a in self.table}
        self.rebindable: List[str] = [a[0] for a in self.table if a[4]]
        self.bindings: Dict[str, List[str]] = copy.deepcopy(self.defaults)
        if bindings:
            for action, keys in bindings.items():
                if action in self.bindings:
                    if isinstance(keys, str):
                        keys = [keys]
                    toks = [normalize_token(k) for k in keys if normalize_token(k)]
                    if toks:
                        # keep chord actions consistent: rebuild from defaults if invalid
                        self.bindings[action] = toks

    # ---- queries
    def keys_for(self, action: str) -> List[str]:
        return list(self.bindings.get(action, []))

    def key_text(self, action: str) -> str:
        return " / ".join(_display_key(k) for k in self.bindings.get(action, [])) or "—"

    def action_for_key(self, token: str) -> Optional[str]:
        t = normalize_token(token)
        for action, keys in self.bindings.items():
            if t in keys:
                return action
        return None

    def is_action_down(self, state: InputState, action: str) -> bool:
        for k in self.bindings.get(action, []):
            parts = split_chord(k)
            if parts and all(p in state.down for p in parts):
                return True
        return False

    def pressed_actions(self, tokens: Iterable[str], held: Optional[Set[str]] = None) -> Set[str]:
        """Actions triggered by freshly pressed *tokens*.

        The controller feeds chord tokens produced by :func:`token_from_qt_key` (e.g.
        ``"CTRL+Z"``), so an exact token match is the normal path.  As a fallback, a chord
        binding also matches when its trigger key is pressed while the modifier tokens are
        held separately.
        """
        toks = {normalize_token(t) for t in tokens}
        held_set = {normalize_token(h) for h in (held or set())} | toks
        out: Set[str] = set()
        for action, keys in self.bindings.items():
            for k in keys:
                if k in toks:
                    out.add(action)
                    break
                parts = split_chord(k)
                if len(parts) > 1 and parts[-1] in toks and all((p in held_set) for p in parts[:-1]):
                    out.add(action)
                    break
        return out

    # ---- stick
    def stick(self, state: InputState) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for axis, (pos_action, neg_action) in STICK_ACTIONS.items():
            if axis not in self.bindings and pos_action not in self.bindings:
                continue
            v = 0.0
            if self.is_action_down(state, pos_action):
                v += STICK_SIGN[pos_action]
            if self.is_action_down(state, neg_action):
                v += STICK_SIGN[neg_action]
            out[axis] = max(-1.0, min(1.0, v))
        return out

    def throttle_key_direction(self, state: InputState) -> float:
        v = 0.0
        if "throttle_up" in self.bindings and self.is_action_down(state, "throttle_up"):
            v += 1.0
        if "throttle_down" in self.bindings and self.is_action_down(state, "throttle_down"):
            v -= 1.0
        return v

    # ---- editing
    def set_binding(self, action: str, token: str) -> Tuple[bool, Optional[str]]:
        """Bind *action* to *token*.  Returns (ok, conflicting_action)."""
        if action not in self.bindings:
            return False, None
        t = normalize_token(token)
        if not t:
            return False, None
        for other, keys in self.bindings.items():
            if other == action:
                continue
            if t in keys:
                return False, other
        self.bindings[action] = [t]
        return True, None

    def reset_defaults(self) -> None:
        self.bindings = copy.deepcopy(self.defaults)

    def to_dict(self) -> Dict[str, List[str]]:
        return {k: list(v) for k, v in self.bindings.items()}

    def help_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for action, label, desc, _keys, reb in self.table:
            rows.append({
                "action": action,
                "label": label,
                "description": desc,
                "keys": self.key_text(action),
                "rebindable": bool(reb),
            })
        return rows

    def conflict_text(self, conflict_action: Optional[str]) -> str:
        if not conflict_action:
            return ""
        return f"该按键已被「{self.labels.get(conflict_action, conflict_action)}」占用"


# ---------------------------------------------------------------------- persisted settings
def default_settings_path(app: str = "flight") -> Path:
    """User-level config (never inside the repo or a JNO directory)."""
    name = "ui_settings.json" if app == "flight" else f"ui_settings_{app}.json"
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine" / name
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "pcwengine" / name


class UiSettings:
    """Bindings + visual options for one application, persisted as JSON."""

    def __init__(self, path: Optional[str | Path] = None, app: str = "flight") -> None:
        self.app = app
        self.path: Path = Path(path) if path is not None else default_settings_path(app)
        self.input_map = InputMap(app)
        self.options: Dict[str, Any] = copy.deepcopy(DEFAULT_OPTIONS)
        self.path_note: str = ""

    @classmethod
    def load(cls, path: Optional[str | Path] = None, app: str = "flight") -> "UiSettings":
        s = cls(path, app)
        try:
            if s.path.is_file():
                data = json.loads(s.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    b = data.get("bindings")
                    if isinstance(b, dict):
                        s.input_map = InputMap(app, {k: v for k, v in b.items() if isinstance(v, (list, str))})
                    opts = data.get("options")
                    if isinstance(opts, dict):
                        s.set_option("rings_visible", bool(opts.get("rings_visible", DEFAULT_OPTIONS["rings_visible"])))
                        try:
                            s.set_option("ring_radius_scale", float(opts.get("ring_radius_scale", 1.0)))
                        except (TypeError, ValueError):
                            pass
                        s.set_option("damage_overlay", bool(opts.get("damage_overlay", DEFAULT_OPTIONS["damage_overlay"])))
        except Exception:
            s = cls(path, app)
        return s

    def to_dict(self) -> Dict[str, Any]:
        return {"version": 3, "app": self.app, "bindings": self.input_map.to_dict(), "options": dict(self.options)}

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
            fd, tmp = tempfile.mkstemp(prefix="ui_settings_", suffix=".json", dir=str(self.path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(data + "\n")
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            return True
        except Exception:
            return False

    # ---- options
    def set_option(self, key: str, value: Any) -> Any:
        if key == "rings_visible":
            self.options[key] = bool(value)
        elif key == "damage_overlay":
            self.options[key] = bool(value)
        elif key == "ring_radius_scale":
            try:
                v = float(value)
            except (TypeError, ValueError):
                v = 1.0
            if not (v == v):
                v = 1.0
            self.options[key] = max(0.8, min(2.0, v))
        return self.options.get(key)

    def option(self, key: str) -> Any:
        return self.options.get(key, DEFAULT_OPTIONS.get(key))

    # ---- bindings
    def rebind(self, action: str, token: str) -> Tuple[bool, str]:
        ok, conflict = self.input_map.set_binding(action, token)
        if not ok:
            return False, self.input_map.conflict_text(conflict)
        self.save()
        return True, ""

    def reset_bindings(self) -> None:
        self.input_map.reset_defaults()
        self.save()


# ---------------------------------------------------------------------- Qt key mapping
_QT_KEY_NAMES: Dict[int, str] = {
    0x20: "SPACE",
    0x01000001: "TAB",
    0x01000000: "ESC",
    0x01000003: "BACKSPACE",
    0x01000004: "RETURN",
    0x01000005: "ENTER",
    0x01000006: "INSERT",
    0x01000007: "DELETE",
    0x01000012: "LEFT",
    0x01000013: "UP",
    0x01000014: "RIGHT",
    0x01000015: "DOWN",
    0x01000020: "SHIFT",
    0x01000021: "CTRL",
    0x01000023: "ALT",
    0x01000022: "META",
    0x01000016: "PAGEUP",
    0x01000017: "PAGEDOWN",
    0x01000010: "HOME",
    0x01000011: "END",
}


def token_from_qt_key(key: int, modifiers: int = 0) -> str:
    """Canonical token from a Qt key code + KeyboardModifier flags (pure int, Qt-free)."""
    try:
        k = int(key)
    except (TypeError, ValueError):
        return ""
    mod = 0
    try:
        mod = int(modifiers)
    except Exception:
        mod = int(getattr(modifiers, "value", 0) or 0)
    # Qt modifier flags (Qt6): Shift 0x02000000, Ctrl 0x04000000, Alt 0x08000000, Meta 0x10000000
    prefix: List[str] = []
    if k in (0x01000021, 0x01000020, 0x01000023, 0x01000022):
        # pressing a modifier key itself
        return _QT_KEY_NAMES[k]
    if mod & 0x02000000:
        prefix.append("SHIFT")
    if mod & 0x04000000:
        prefix.append("CTRL")
    if mod & 0x08000000:
        prefix.append("ALT")
    if mod & 0x10000000:
        prefix.append("META")
    if k in _QT_KEY_NAMES:
        base = _QT_KEY_NAMES[k]
    elif 0x30 <= k <= 0x39 or 0x41 <= k <= 0x5A:
        base = chr(k)
    elif 0x01000030 <= k <= 0x01000039:
        base = f"F{k - 0x0100002F}"
    else:
        base = f"KEY{k}"
    order = [p for p in ("CTRL", "SHIFT", "ALT", "META") if p in prefix]
    return "+".join(order + [base])