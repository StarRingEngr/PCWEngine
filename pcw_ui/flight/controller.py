"""FlightController v3 — view-model for the flight application (``py -m pcw_ui.flight``).

Separation of concerns (task book v3 §0/§1):

* The flight app only runs a vehicle: it spawns :class:`EngineDriver`, consumes frames, drives
  the render clock / pose timeline, effects (pressure-ratio plume, canopy, deterministic pad
  smoke), the craft-fixed camera and the 3D attitude rings.
* It holds **no editing state, no parts library, no inspector and no Stage editor**; those
  live in :mod:`pcw_ui.design`.
* The world is rendered in a **craft-fixed frame**: the rocket node stays at the render anchor
  (0, 0, 0) and the environment is translated by ``-craft_pos`` every frame; the camera target
  is that anchor and only user orbit/zoom changes it (no pan, no focus lift, no follow filter,
  no shake).  See :mod:`pcw_ui.render.camera`.
* Keyboard / mouse rules (§9): Space only fires ``activate_next_stage``; QML never relies on
  focused buttons; key events are captured in a window event filter, auto-repeat is ignored,
  the key state is cleared on deactivate / settings / dialogs; R resets the flight only on a
  second press within 2 s.
"""

from __future__ import annotations

import copy
import json
import math
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Qt, QUrl, Signal, Slot

from ..engine.driver import EngineDriver
from ..engine.types import EngineFrame
from ..model import visual
from ..model.catalog import PartCatalog
from ..model.package import CraftDocument, CraftPackage, PackageError, default_package_path, pcwformats_status
from ..render import attitude_gizmo as gizmo
from ..render import coordinates as co
from ..render import gimbal
from ..render import plume_model, primitives
from ..render import qt_scene as qts
from ..render import scene_builder as scene_b
from ..render.scene import RenderFrame
from ..render.timeline import PoseSample, PoseTimeline, RenderClock, quat_rotate_vec
from ..ui.input_map import InputMap, InputState, TIME_SCALE_OPTIONS, UiSettings, token_from_qt_key
from ..ui.layout_store import LayoutBridge, LayoutStore

SOURCE_NAME = "human:pcw_ui"

EVENT_ZH: Dict[str, str] = {
    "EngineIgnition": "发动机点火",
    "EngineCutoff": "发动机关机",
    "PropellantDepleted": "推进剂耗尽",
    "Liftoff": "火箭离台，开始上升",
    "Landed": "着陆（稳定接触）",
    "GroundContact": "接触地面",
    "GroundImpact": "落地冲击",
    "PropulsionNotDefined": "推进模型未定义",
    "FrameSwitch": "参考系切换",
    "LocalRebase": "局部坐标原点重置",
    "SpeedClamped": "速度触及上限",
    "StructuralFailure": "结构失效 / 解体",
    "StructuralBreakup": "结构解体 / 断裂",
    "JointBroken": "连接结构断裂",
    "ComponentSeparated": "部件分离",
    "Overheat": "热过载",
    "StageActivated": "分级激活",
    "StagePlanCompleted": "分级计划完成",
    "ParachuteDeployed": "降落伞展开",
    "StageActionSkipped": "分级动作已跳过",
}

EVENT_TONE: Dict[str, str] = {
    "EngineIgnition": "prop",
    "EngineCutoff": "warning",
    "PropellantDepleted": "danger",
    "Liftoff": "accent",
    "Landed": "success",
    "GroundContact": "muted",
    "GroundImpact": "danger",
    "StructuralFailure": "danger",
    "StructuralBreakup": "danger",
    "JointBroken": "danger",
    "ComponentSeparated": "danger",
    "Overheat": "warning",
    "StageActivated": "accent",
    "StagePlanCompleted": "success",
    "ParachuteDeployed": "parachute",
    "StageActionSkipped": "warning",
}

GRAVITY = 9.80665
RESET_CONFIRM_WINDOW_S = 2.0


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def locate_engine_exe(override: Optional[str | Path] = None, root: Optional[Path] = None) -> Path:
    root = Path(root) if root is not None else repo_root()
    if override:
        path = Path(override)
        if not path.exists():
            raise FileNotFoundError(f"指定的 pcw-headless 不存在：{path}")
        return path
    suffix = ".exe" if sys.platform.startswith("win") else ""
    for rel in (("target", "release"), ("target", "debug")):
        c = root.joinpath(*rel) / f"pcw-headless{suffix}"
        if c.exists():
            return c
    raise FileNotFoundError("未找到 pcw-headless，请先执行：cargo build --release -p pcw-headless")


# ---------------------------------------------------------------------- formatting helpers
def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    return None


def _fmt_num(v: Any, decimals: int = 1, dash: str = "—") -> str:
    f = _num(v)
    if f is None:
        return dash
    return f"{f:,.{decimals}f}"


def _fmt_sig(v: Any, decimals: int = 2) -> str:
    f = _num(v)
    if f is None:
        return "—"
    a = abs(f)
    if a >= 1000:
        return f"{f:,.0f}"
    if a >= 100:
        return f"{f:,.1f}"
    if a >= 1:
        return f"{f:,.{decimals}f}"
    if a == 0:
        return "0"
    return f"{f:.3g}"


def _fmt_kg(v: Any) -> str:
    f = _num(v)
    if f is None:
        return "—"
    a = abs(f)
    if a >= 1000.0:
        return f"{f:,.0f}"
    return f"{f:,.1f}" if a < 100.0 else f"{f:,.0f}"


def _fmt_force(v: Any) -> str:
    f = _num(v)
    if f is None:
        return "—"
    if abs(f) >= 1000.0:
        return f"{f / 1000.0:,.1f} kN" if abs(f) >= 100000.0 else f"{f / 1000.0:,.2f} kN"
    return f"{f:,.0f} N"


def _fmt_time(seconds: Any) -> str:
    s = _num(seconds)
    if s is None or s < 0.0:
        s = 0.0
    m = int(s // 60.0)
    sec = s - m * 60.0
    return f"T+{m:02d}:{sec:04.1f}"


def _vec3_from(value: Any) -> Optional[Tuple[float, float, float]]:
    if isinstance(value, dict):
        try:
            return (float(value.get("x", 0.0)), float(value.get("y", 0.0)), float(value.get("z", 0.0)))
        except (TypeError, ValueError, AttributeError):
            return None
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return (float(value[0]), float(value[1]), float(value[2]))
        except (TypeError, ValueError):
            return None
    return None


def _quat_from(value: Any) -> Tuple[float, float, float, float]:
    if isinstance(value, dict):
        return (
            float(value.get("w", 1.0) or 1.0),
            float(value.get("x", 0.0) or 0.0),
            float(value.get("y", 0.0) or 0.0),
            float(value.get("z", 0.0) or 0.0),
        )
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
    return (1.0, 0.0, 0.0, 0.0)


def _state_entity(state: Any) -> Dict[str, Any]:
    if not isinstance(state, dict):
        return {}
    ents = state.get("entities")
    if isinstance(ents, list) and ents and isinstance(ents[0], dict):
        return ents[0]
    return state


def _prop_summary(source: Any) -> Tuple[Optional[float], Optional[float]]:
    if not isinstance(source, dict):
        return (None, None)
    res = source.get("resources") if "resources" in source else source
    if not isinstance(res, dict):
        return (None, None)
    candidates: List[Tuple[str, Dict[str, Any]]] = []
    for key, val in res.items():
        if not isinstance(val, dict):
            continue
        k = str(key).lower()
        kind = str(val.get("kind") or "").lower()
        if k in ("power", "electric", "electricity", "battery") or kind in ("power", "electric", "electricity", "battery"):
            continue
        if "amount" not in val and "fill" not in val and "capacity" not in val:
            continue
        candidates.append((k, val))
    if not candidates:
        return (None, None)
    candidates.sort(key=lambda kv: (0 if kv[0] in ("propellant", "fuel", "kerolox", "rp1", "methalox", "hydrolox") else 1, -(_num(kv[1].get("capacity")) or 0.0)))
    _, prop = candidates[0]
    amount = _num(prop.get("amount"))
    cap = _num(prop.get("capacity"))
    if amount is None:
        fill = _num(prop.get("fill"))
        if cap is not None and fill is not None:
            amount = cap * fill
    return (amount, cap)


def _mod_bits(modifiers: Any) -> int:
    if modifiers is None:
        return 0
    try:
        return int(modifiers)
    except Exception:
        pass
    val = getattr(modifiers, "value", None)
    try:
        return int(val) if val is not None else 0
    except Exception:
        return 0


class _ScenarioSource:
    def __init__(self, scenario: Dict[str, Any], dt_core: float) -> None:
        self._scenario = scenario
        self.dt_core = float(dt_core)

    def to_scenario_json(self) -> str:
        out = copy.deepcopy(self._scenario)
        out["commands"] = []
        return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def _scenario_dt_core(scenario: Dict[str, Any]) -> float:
    v = _num(scenario.get("dt_core"))
    if v is not None and v > 0:
        return v
    sim = scenario.get("sim")
    if isinstance(sim, dict):
        for key in ("dt_core", "dt", "timestep"):
            v = _num(sim.get(key))
            if v is not None and v > 0:
                return v
    v = _num(scenario.get("dt"))
    return v if (v is not None and v > 0) else 0.05


def flight_panel_defaults(width: float, height: float) -> Dict[str, Dict[str, Any]]:
    m = qts.layout_metrics(width, height)
    data_y = m["telemetryY"] + m["telemetryH"] + 10.0
    data_h = max(150.0, height - data_y - m["edge"])
    return {
        "telemetry": {"x": m["telemetryX"], "y": m["telemetryY"], "w": m["telemetryW"], "h": m["telemetryH"], "collapsed": False, "visible": True, "z": 3, "snap": "right"},
        "data": {"x": m["telemetryX"], "y": data_y, "w": m["telemetryW"], "h": data_h, "collapsed": False, "visible": True, "z": 2, "snap": "right"},
        "stage": {"x": m["stageX"], "y": m["stageY"], "w": m["stageW"], "h": m["stageH"], "collapsed": False, "visible": True, "z": 2, "snap": ""},
        "events": {"x": m["eventsX"], "y": m["eventsY"] - 22.0, "w": m["eventsW"], "h": m["eventsH"] + 22.0, "collapsed": False, "visible": True, "z": 2, "snap": ""},
    }


FLIGHT_PANELS: List[Tuple[str, str]] = [("telemetry", "遥测"), ("data", "飞行数据"), ("stage", "分级"), ("events", "事件流")]


# ====================================================================== controller
class FlightController(QObject):
    docChanged = Signal()
    stateChanged = Signal()
    summaryChanged = Signal()
    telemetryChanged = Signal()
    eventsChanged = Signal()
    viewChanged = Signal()
    stageChanged = Signal()
    flightDataChanged = Signal()
    settingsChanged = Signal()
    ringChanged = Signal()
    toastPosted = Signal(str, str)

    _frameArrived = Signal(object)
    _errorArrived = Signal(str)

    def __init__(
        self,
        package_path: Optional[str | Path] = None,
        exe_path: Optional[str | Path] = None,
        width: int = 1600,
        height: int = 1000,
        auto_start: bool = True,
        title: str = "PCWEngine Flight",
        settings_path: Optional[str | Path] = None,
        layout_path: Optional[str | Path] = None,
        show: bool = False,
    ) -> None:
        super().__init__()
        self.repo_root = repo_root()
        self._width = int(width)
        self._height = int(height)
        self._exe_override = exe_path
        self.settings = UiSettings.load(settings_path, app="flight")
        self.input_map: InputMap = self.settings.input_map
        self.input_state = InputState()
        self.layout_store = LayoutStore("flight", flight_panel_defaults(width, height), layout_path)
        try:
            self._fresh_layout = not self.layout_store.path.is_file()
        except Exception:
            self._fresh_layout = True
        self._fitted_window = False
        self.layout = LayoutBridge(self.layout_store, self)

        # ---- cached QML properties
        self._doc_label = "PCWEngine"
        self._doc_name = ""
        self._doc_source_chip = "载具"
        self._doc_spec_line = "等待载具包…"
        self._phase_kind = "standby"
        self._phase_label = "待发 / 待命"
        self._clock_text = "待发"
        self._raw_clock_text = "待发"
        self._paused = False
        self._time_scale = 1.0
        self._in_flight = False
        self._throttle = 0.0
        self._stick_pitch = 0.0
        self._stick_yaw = 0.0
        self._stick_roll = 0.0
        self._summary: Dict[str, Any] = {"massText": "—", "propText": "—", "twrText": "—", "thrustText": "—", "factsLine": "等待核心数据…"}
        self._telemetry: Dict[str, Any] = {}
        self._flight_data: List[Dict[str, Any]] = []
        self._stage_state: Dict[str, Any] = {"available": False, "buttonText": "等待核心", "canActivate": False}
        self._stages_info: List[Dict[str, Any]] = []
        self._events_list: List[Dict[str, Any]] = []
        self._warnings: List[str] = []
        self._warnings_expanded = False
        self._help_open = False
        self._settings_open = False
        self._rebind_action = ""
        self._rebind_msg = ""
        self._drag_active = False
        self._busy = False
        self._busy_text = ""
        self._load_error = ""
        self._fps_text = "FPS —"
        self._fps_value = 0.0
        self._external_available = bool(pcwformats_status().get("available", False))
        self._flight_groups_open: Dict[str, bool] = {"fuel": True, "speed": True, "performance": True, "attitude": True, "aero": False, "ground": True}
        self._ring_hover = ""
        self._ring_drag = ""
        self._ring_info: Dict[str, Any] = {"visible": False, "hover": "", "drag": "", "note": "", "az": 0.0, "el": 90.0}
        self._panels_visible = True
        self._saved_panel_visibility: List[bool] = []
        self._reset_armed_until = 0.0
        self._reset_armed = False
        self._show_requested = bool(show)

        # ---- engine / document / scene state
        self.startup_error: Optional[str] = None
        self._driver: Optional[EngineDriver] = None
        self._document: Optional[CraftDocument] = None
        self._catalog: Optional[PartCatalog] = None
        self._analysis: Optional[Dict[str, Any]] = None
        self._analysis_parts_by_uid: Dict[int, Dict[str, Any]] = {}
        self._stage_plan: Optional[Dict[str, Any]] = None
        self._stage_plan_core = False
        self._current_stage: Optional[int] = None
        self._next_stage: Optional[int] = None
        self._stage_completed = False
        self._stage_pending = False
        self._stage_pending_until = 0.0
        self._frame_math: Optional[co.LaunchSiteFrame] = None
        self._scene: Optional[qts.QtSceneView] = None
        self._latest_frame: Optional[EngineFrame] = None
        self._derived: Dict[str, Any] = {}
        self._frame_generation: Optional[int] = None
        self._current_path: Optional[Path] = None
        self._engine_online = False
        self._engine_on = False
        self._ignited = False
        self._max_clearance_seen = 0.0
        self._warned_errors: set[str] = set()
        self._pending_driver: Any = None
        self._needs_requery = False
        self._grounded = False
        self._wrecked = False
        self._selected_uid = -1
        self._hover_uid = -1
        self._parts_for_ui: List[Dict[str, Any]] = []
        self._engine_parts: Dict[int, Dict[str, Any]] = {}

        # ---- timeline / render clock / effects
        self._timeline = PoseTimeline(dt_core=0.05, capacity=8)
        self._clock = RenderClock(dt_core=0.05)
        self._render_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._render_quat: Tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
        self._plume_env: Dict[int, float] = {}
        self._canopy_deploy: Dict[int, float] = {}
        self._plume_last: Dict[str, Any] = {}
        self._smoke_level = 0.0
        self._gizmo: gizmo.GizmoGeometry = gizmo.GizmoGeometry()
        self._last_plume_dicts: List[Dict[str, Any]] = []
        self._last_engine_dicts: List[Dict[str, Any]] = []
        self._last_engine_visuals: Dict[int, gimbal.EngineVisual] = {}
        self._prev_sample_vel: Optional[Tuple[float, Tuple[float, float, float], int]] = None
        self._accel_m_s2: Optional[float] = None
        self._user_paused = False
        self._ui_last_refresh = 0.0
        self._ui_dirty = True
        self._last_fps_update = 0.0
        self._last_tick_mono = time.monotonic()
        self._last_dt = 1.0 / 60.0
        self._last_pending_att: Optional[Dict[str, float]] = None
        self._drag: Dict[str, Any] = {"mode": None, "button": "", "lx": 0.0, "ly": 0.0, "sx": 0.0, "sy": 0.0, "moved": False, "travel": 0.0, "last_cmd": 0.0, "az": 0.0, "el": 90.0}
        self._down_map: Dict[int, str] = {}
        self._last_frame_sig: Optional[str] = None
        # diagnostics for the 600-frame anchor test
        self._anchor_trace: List[Dict[str, Any]] = []
        self._trace_enabled = False

        self._frameArrived.connect(self._on_frame_ui, Qt.ConnectionType.QueuedConnection)
        self._errorArrived.connect(self._on_error_ui, Qt.ConnectionType.QueuedConnection)

        # ---- view (QML root = qml_flight/FlightRoot.qml)
        self._scene = qts.QtSceneView(self, app=qts.FLIGHT_APP, width=self._width, height=self._height, title=title, layout=self.layout)
        self._scene.view.installEventFilter(self)
        if self._show_requested:
            self._scene.show()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_render_tick)
        self._timer.start()

        if auto_start:
            if package_path is None:
                default_path, _ = default_package_path(self.repo_root)
                package_path = default_path
            self.load_package_path(Path(package_path), initial=True)

    # ================================================================== Qt properties
    def _get_doc_label(self) -> str: return self._doc_label
    def _get_doc_name(self) -> str: return self._doc_name
    def _get_doc_source_chip(self) -> str: return self._doc_source_chip
    def _get_doc_spec_line(self) -> str: return self._doc_spec_line
    docLabel = Property(str, _get_doc_label, notify=docChanged)
    docName = Property(str, _get_doc_name, notify=docChanged)
    docSourceChip = Property(str, _get_doc_source_chip, notify=docChanged)
    docSpecLine = Property(str, _get_doc_spec_line, notify=docChanged)

    def _get_phase_kind(self) -> str: return self._phase_kind
    def _get_phase_label(self) -> str: return self._phase_label
    def _get_clock_text(self) -> str: return self._clock_text
    def _get_paused(self) -> bool: return bool(self._paused or self._user_paused)
    def _get_time_scale(self) -> float: return self._time_scale
    def _get_time_scale_options(self) -> List[Dict[str, Any]]: return [dict(o) for o in TIME_SCALE_OPTIONS]
    def _get_in_flight(self) -> bool: return self._in_flight
    def _get_throttle(self) -> float: return self._throttle
    def _get_throttle_enabled(self) -> bool: return self._driver is not None and not bool(self._load_error)
    def _get_stick(self) -> Dict[str, float]: return {"pitch": self._stick_pitch, "yaw": self._stick_yaw, "roll": self._stick_roll}
    phaseKind = Property(str, _get_phase_kind, notify=stateChanged)
    phaseLabel = Property(str, _get_phase_label, notify=stateChanged)
    clockText = Property(str, _get_clock_text, notify=stateChanged)
    paused = Property(bool, _get_paused, notify=stateChanged)
    timeScale = Property(float, _get_time_scale, notify=stateChanged)
    timeScaleOptions = Property("QVariantList", _get_time_scale_options, notify=stateChanged)
    inFlight = Property(bool, _get_in_flight, notify=stateChanged)
    throttle = Property(float, _get_throttle, notify=stateChanged)
    throttleEnabled = Property(bool, _get_throttle_enabled, notify=stateChanged)
    stick = Property("QVariantMap", _get_stick, notify=stateChanged)

    def _get_summary(self) -> Dict[str, Any]: return self._summary
    summary = Property("QVariantMap", _get_summary, notify=summaryChanged)

    def _get_telemetry(self) -> Dict[str, Any]: return self._telemetry
    telemetry = Property("QVariantMap", _get_telemetry, notify=telemetryChanged)

    def _get_flight_data(self) -> List[Dict[str, Any]]: return self._flight_data
    flightData = Property("QVariantList", _get_flight_data, notify=flightDataChanged)

    def _get_stage_state(self) -> Dict[str, Any]: return self._stage_state
    stageState = Property("QVariantMap", _get_stage_state, notify=stageChanged)

    def _get_stages_info(self) -> List[Dict[str, Any]]: return self._stages_info
    stagesInfo = Property("QVariantList", _get_stages_info, notify=docChanged)

    def _get_events_list(self) -> List[Dict[str, Any]]: return self._events_list
    def _get_warnings(self) -> List[str]: return self._warnings
    def _get_warnings_expanded(self) -> bool: return self._warnings_expanded
    eventsList = Property("QVariantList", _get_events_list, notify=eventsChanged)
    warnings = Property("QVariantList", _get_warnings, notify=eventsChanged)
    warningsExpanded = Property(bool, _get_warnings_expanded, notify=eventsChanged)

    def _get_help_open(self) -> bool: return self._help_open
    def _get_settings_open(self) -> bool: return self._settings_open
    def _get_rebind_action(self) -> str: return self._rebind_action
    def _get_rebind_msg(self) -> str: return self._rebind_msg
    def _get_help_rows(self) -> List[Dict[str, Any]]: return self.input_map.help_rows()
    def _get_bindings_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for action, label, desc, _keys, reb in self.input_map.table:
            if not reb:
                continue
            rows.append({"action": action, "label": label, "key": self.input_map.key_text(action)})
        return rows
    def _get_settings_path_text(self) -> str: return str(self.settings.path)
    def _get_help_sections_note(self) -> str:
        return "鼠标：右键拖动空白 = 环绕相机（锁定相机只改 yaw/pitch，不可平移）；滚轮 = 缩放；左键拖动橙环调整目标方位、拖动蓝环调整仰角；左键单击零件 = 查看部件；双击视口 = 复位视角。"
    helpOpen = Property(bool, _get_help_open, notify=viewChanged)
    settingsOpen = Property(bool, _get_settings_open, notify=viewChanged)
    rebindAction = Property(str, _get_rebind_action, notify=settingsChanged)
    rebindMessage = Property(str, _get_rebind_msg, notify=settingsChanged)
    helpRows = Property("QVariantList", _get_help_rows, notify=settingsChanged)
    bindingsRows = Property("QVariantList", _get_bindings_rows, notify=settingsChanged)
    settingsPathText = Property(str, _get_settings_path_text, notify=settingsChanged)
    mouseHelpNote = Property(str, _get_help_sections_note, notify=settingsChanged)

    def _get_busy(self) -> bool: return self._busy
    def _get_busy_text(self) -> str: return self._busy_text
    def _get_load_error(self) -> str: return self._load_error
    def _get_drag_active(self) -> bool: return self._drag_active
    def _get_fps_text(self) -> str: return self._fps_text
    def _get_fps_value(self) -> float: return self._fps_value
    busy = Property(bool, _get_busy, notify=viewChanged)
    busyText = Property(str, _get_busy_text, notify=viewChanged)
    loadError = Property(str, _get_load_error, notify=viewChanged)
    dragActive = Property(bool, _get_drag_active, notify=viewChanged)
    fpsText = Property(str, _get_fps_text, notify=viewChanged)
    fpsValue = Property(float, _get_fps_value, notify=viewChanged)

    def _get_rings_visible(self) -> bool: return bool(self.settings.option("rings_visible"))
    def _get_ring_radius_scale(self) -> float: return float(self.settings.option("ring_radius_scale"))
    def _get_ring_info(self) -> Dict[str, Any]: return self._ring_info
    ringsVisible = Property(bool, _get_rings_visible, notify=settingsChanged)
    ringRadiusScale = Property(float, _get_ring_radius_scale, notify=settingsChanged)
    ringInfo = Property("QVariantMap", _get_ring_info, notify=ringChanged)

    def _get_reset_armed(self) -> bool: return bool(self._reset_armed)
    def _get_panels_visible(self) -> bool: return bool(self._panels_visible)
    def _get_panel_items(self) -> List[Dict[str, Any]]:
        out = []
        for pid, title in FLIGHT_PANELS:
            st = self.layout_store.state(pid)
            out.append({"id": pid, "title": title, "visible": bool(st.get("visible", True)), "collapsed": bool(st.get("collapsed", False))})
        return out
    resetArmed = Property(bool, _get_reset_armed, notify=stateChanged)
    panelsVisible = Property(bool, _get_panels_visible, notify=viewChanged)
    panelItems = Property("QVariantList", _get_panel_items, notify=viewChanged)

    # ================================================================== read-only accessors
    @property
    def scene(self) -> Optional[qts.QtSceneView]:
        return self._scene

    @property
    def document(self) -> Optional[CraftDocument]:
        return self._document

    @property
    def latest_frame(self) -> Optional[EngineFrame]:
        return self._latest_frame

    @property
    def engine_online(self) -> bool:
        return self._engine_online

    @property
    def timeline(self) -> PoseTimeline:
        return self._timeline

    @property
    def render_clock(self) -> RenderClock:
        return self._clock

    @property
    def gizmo_geometry(self) -> gizmo.GizmoGeometry:
        return self._gizmo

    @property
    def derived(self) -> Dict[str, Any]:
        return self._derived

    def show(self) -> None:
        if self._scene is not None:
            self._scene.show()

    def shutdown(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._driver is not None:
            try:
                self._driver.stop()
            except Exception:
                pass
            self._driver = None
        if self._scene is not None:
            try:
                self._scene.close()
            except Exception:
                pass
            self._scene = None

    # ================================================================== package loading
    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = bool(busy)
        self._busy_text = text
        self.viewChanged.emit()
        app = QCoreApplication.instance()
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass

    def _fail_load(self, path: Path, message: str, *, toast: bool = True) -> None:
        self._load_error = message
        self._last_failed_path = Path(path)
        if toast:
            self.toastPosted.emit("error", message)
        self.viewChanged.emit()

    @Slot()
    def retryLoad(self) -> None:
        if getattr(self, "_last_failed_path", None) is not None:
            self.load_package_path(self._last_failed_path)
        else:
            self.openDefault()

    def openDefault(self) -> bool:
        p, _ = default_package_path(self.repo_root)
        return self.load_package_path(p)

    def load_package_path(self, path: str | Path, *, initial: bool = False, announce: bool = True) -> bool:
        p = Path(path)
        if not p.is_absolute():
            p = (self.repo_root / p).resolve()
        try:
            pkg = CraftPackage.from_file(p)
        except PackageError as exc:
            self._fail_load(p, str(exc), toast=not initial)
            return False
        except Exception as exc:
            self._fail_load(p, f"无法读取载具包：{exc}", toast=not initial)
            return False
        self._set_busy(True, p.name)
        try:
            exe = locate_engine_exe(self._exe_override, self.repo_root)
            dt_core = _scenario_dt_core(pkg.scenario)
            source = _ScenarioSource(pkg.scenario, dt_core)
            drv_box: List[Any] = []
            new_driver = EngineDriver(
                exe,
                document=source,
                entity_id=1,
                source=SOURCE_NAME,
                on_frame=lambda fr: self._on_driver_frame(fr, drv_box[0] if drv_box else None),
                on_error=lambda msg: self._on_driver_error(msg, drv_box[0] if drv_box else None),
                dt_core=dt_core,
            )
            drv_box.append(new_driver)
            self._pending_driver = new_driver
            try:
                new_driver.start()
            except Exception as exc:
                try:
                    new_driver.stop()
                except Exception:
                    pass
                self._set_busy(False)
                self._fail_load(p, f"无法启动仿真核心：{exc}", toast=not initial)
                return False
            if not new_driver.wait_first_frame(15.0):
                err = new_driver.last_error or "仿真核心未在 15 秒内返回首帧"
                try:
                    new_driver.stop()
                except Exception:
                    pass
                self._set_busy(False)
                self._fail_load(p, f"仿真核心启动超时：{err}", toast=not initial)
                return False

            old_driver = self._driver
            self._driver = new_driver
            self._pending_driver = None
            if old_driver is not None:
                try:
                    old_driver.stop()
                except Exception:
                    pass
            self._current_path = p
            self._load_error = ""
            self._last_failed_path = None
            self._catalog = PartCatalog.from_query_result(new_driver.catalog_result)
            self._document = pkg.to_document(self._catalog, entity_id=1)
            self._frame_math = co.LaunchSiteFrame.from_scenario(self._document.scenario, 0)
            self._timeline = PoseTimeline(dt_core=dt_core, capacity=8)
            self._clock = RenderClock(dt_core=dt_core)
            self._reset_runtime_state()
            self._refresh_core_queries(force=True)
            self._refresh_stage_ui()
            self._build_document_payload()
            self._refresh_summary()
            self._refresh_doc_header()
            self._build_scene()
            self._apply_idle_pose()
            self._throttle = 1.0
            if self._driver is not None:
                self._driver.set_throttle(1.0)
                self._driver.set_stick(0.0, 0.0, 0.0)
            self._refresh_flight_ui(force=True)
            self.viewChanged.emit()
            self.summaryChanged.emit()
            self.docChanged.emit()
            self.eventsChanged.emit()
            self.stateChanged.emit()
            self.settingsChanged.emit()
            self._set_busy(False)
            if announce:
                if self._document.source_kind == "native":
                    self.toastPosted.emit("success", f"已载入原生载具包「{self._doc_label}」")
                elif "jno" in self._document.source_kind.lower():
                    self.toastPosted.emit("info", "外部导入 · 只读载入")
                else:
                    self.toastPosted.emit("info", f"已载入兼容场景「{self._doc_label}」")
            return True
        finally:
            if self._busy:
                self._set_busy(False)

    def _reset_runtime_state(self) -> None:
        self._latest_frame = None
        self._frame_generation = None
        self._engine_online = False
        self._engine_on = False
        self._ignited = False
        self._max_clearance_seen = 0.0
        self._paused = False
        self._user_paused = False
        self._time_scale = 1.0
        self._throttle = 0.0
        self._selected_uid = -1
        self._hover_uid = -1
        self._warnings_expanded = False
        self._events_list = []
        self._phase_kind = "standby"
        self._phase_label = "待发 / 待命"
        self._clock_text = "待发"
        self._raw_clock_text = "待发"
        self._in_flight = False
        self._derived = {}
        self._plume_env = {}
        self._canopy_deploy = {}
        self._smoke_level = 0.0
        self._prev_sample_vel = None
        self._accel_m_s2 = None
        self._current_stage = None
        self._next_stage = None
        self._stage_completed = False
        self._stage_pending = False
        self._stage_pending_until = 0.0
        self._last_pending_att = None
        self._analysis = None
        self._analysis_parts_by_uid = {}
        self._stage_plan = None
        self._stage_plan_core = False
        self._warnings = []
        self._grounded = False
        self._wrecked = False
        self._drag = {"mode": None, "button": "", "lx": 0.0, "ly": 0.0, "sx": 0.0, "sy": 0.0, "moved": False, "travel": 0.0, "last_cmd": 0.0, "az": 0.0, "el": 90.0}
        self._ring_drag = ""
        self._ring_hover = ""
        self._ui_dirty = True
        self._telemetry = {}
        self._stage_state = {"available": False, "buttonText": "等待核心", "canActivate": False}
        self._flight_data = []
        self._stages_info = []
        self._down_map.clear()
        self.input_state.clear()
        self.telemetryChanged.emit()
        self.stageChanged.emit()
        self.flightDataChanged.emit()

    def _refresh_core_queries(self, force: bool = False) -> None:
        drv = self._driver
        if drv is None:
            return
        ana = drv.query_sync({"query": "craft_analysis", "entity": 1})
        if isinstance(ana, dict) and _num(ana.get("wet_mass_kg")) is not None:
            self._analysis = ana
            by_uid: Dict[int, Dict[str, Any]] = {}
            for row in ana.get("parts") or []:
                if isinstance(row, dict) and row.get("uid") is not None:
                    by_uid[int(row["uid"])] = row
            self._analysis_parts_by_uid = by_uid
        else:
            self._analysis = None
            self._analysis_parts_by_uid = {}
            self._add_warning("核心未提供 craft_analysis：质量与分级分析降级显示")
        plan = drv.query_sync({"query": "stage_plan", "entity": 1})
        doc = self._document
        static_plan = None
        if doc is not None and isinstance(doc.scenario, dict):
            ent = _state_entity(doc.scenario)
            if isinstance(ent.get("stage_plan"), dict):
                static_plan = ent.get("stage_plan")
        if isinstance(plan, dict) and isinstance(plan.get("stages"), list):
            self._stage_plan = plan
            self._stage_plan_core = True
            self._stage_completed = bool(plan.get("completed", False))
            cs = plan.get("current_stage")
            ns = plan.get("next_stage")
            if cs is not None:
                self._current_stage = int(cs)
            if ns is not None:
                self._next_stage = int(ns)
            elif bool(plan.get("completed", False)):
                self._next_stage = None
            self._remove_warning("核心未提供 stage_plan：分级面板仅显示静态计划（等待核心分级状态）")
        else:
            self._stage_plan = static_plan
            self._stage_plan_core = False
            self._add_warning("核心未提供 stage_plan：分级面板仅显示静态计划（等待核心分级状态）")

    def _add_warning(self, text: str) -> None:
        if text and text not in self._warnings:
            self._warnings.append(text)
            self.eventsChanged.emit()

    def _remove_warning(self, text: str) -> None:
        if text in self._warnings:
            self._warnings.remove(text)
            self.eventsChanged.emit()

    # ------------------------------------------------------------------ document payloads
    def _part_mass(self, uid: int) -> Optional[Dict[str, Any]]:
        return self._analysis_parts_by_uid.get(int(uid))

    def _build_document_payload(self) -> List[Dict[str, Any]]:
        doc = self._document
        if doc is None:
            return []
        items: List[Dict[str, Any]] = []
        for idx, part in enumerate(doc.parts):
            m = self._part_mass(part.uid)
            items.append({
                "uid": int(part.uid), "index": idx,
                "title": visual.def_display_name(part.def_id, part.name),
                "defId": part.def_id, "role": part.role,
                "roleLabel": visual.role_label(part.role),
                "color": visual.role_color(part.role),
                "wetText": f"{_fmt_kg(m.get('wet_mass_kg'))} kg" if m and _num(m.get("wet_mass_kg")) is not None else "—",
                "dryText": f"{_fmt_kg(m.get('dry_mass_kg'))} kg" if m and _num(m.get("dry_mass_kg")) is not None else "—",
                "propText": f"{_fmt_kg(m.get('propellant_mass_kg'))} kg" if m and _num(m.get("propellant_mass_kg")) and _num(m.get("propellant_mass_kg")) > 0 else "",
                "stage": max(0, int(part.stage)),
                "rendered": bool(part.render),
            })
        self._parts_for_ui = items
        return items

    def _part_meta(self, uid: int) -> Dict[str, Any]:
        for it in self._parts_for_ui:
            if it["uid"] == int(uid):
                return it
        return {"title": f"部件 #{uid}", "roleLabel": "", "wetText": "—", "stage": 0}

    def _refresh_doc_header(self) -> None:
        doc = self._document
        if doc is None:
            return
        self._doc_label = doc.label or doc.name or "PCWEngine"
        self._doc_name = doc.name
        self._doc_source_chip = doc.source_label or doc.format
        kind_txt = "原生包" if doc.source_kind == "native" else ("外部导入" if "jno" in doc.source_kind.lower() else "兼容场景")
        n_stage = len(self._stage_plan.get("stages", [])) if isinstance(self._stage_plan, dict) else len(doc.stages)
        mass_txt = "—"
        mass_label = "湿重"
        if self._analysis is not None:
            prop = _num(self._analysis.get("propellant_kg"))
            if prop is None or prop <= 1e-6:
                # no propellant stage: never display a misleading "wet mass"
                mass_txt = f"{_fmt_kg(self._analysis.get('dry_mass_kg'))} kg"
                mass_label = "干重 · 无推进剂"
            else:
                mass_txt = f"{_fmt_kg(self._analysis.get('wet_mass_kg'))} kg"
        self._doc_spec_line = f"{doc.format} · {kind_txt} · {len(doc.parts)} 件 / {n_stage} 级 · {mass_label} {mass_txt}"

    def _refresh_summary(self) -> None:
        ana = self._analysis or {}
        prop = _num(ana.get("propellant_kg"))
        mass_text = _fmt_kg(ana.get("wet_mass_kg"))
        if ana and (prop is None or prop <= 1e-6):
            mass_text = _fmt_kg(ana.get("dry_mass_kg"))
        self._summary = {
            "massText": mass_text,
            "dryText": _fmt_kg(ana.get("dry_mass_kg")),
            "propText": _fmt_kg(ana.get("propellant_kg")),
            "twrText": _fmt_num(ana.get("twr_sea_level"), 2),
            "thrustText": _fmt_force(ana.get("total_thrust_vac_n")),
            "dvText": _fmt_num(ana.get("delta_v_vac_m_s"), 0),
            "factsLine": "核心 craft_analysis" if self._analysis is not None else "等待核心 craft_analysis（不估算显示）",
        }
        self.summaryChanged.emit()

    # ------------------------------------------------------------------ scene
    def _definitions(self) -> Dict[str, Dict[str, Any]]:
        cat = self._catalog
        out: Dict[str, Dict[str, Any]] = {}
        if cat is not None:
            try:
                for d in getattr(cat, "definitions", []) or []:
                    did = getattr(d, "def_id", None) or (d.get("def_id") if isinstance(d, dict) else None)
                    if did:
                        out[str(did)] = {"nozzle_exit_radius_m": float(getattr(d, "nozzle_exit_radius_m", 0.0) or 0.0)}
            except Exception:
                pass
        return out

    def _build_scene(self) -> None:
        doc = self._document
        if doc is None or self._frame_math is None or self._scene is None:
            return
        fm = self._frame_math
        init_pos = fm.physical_position_to_render(fm.origin_phys_m)
        init_rot = fm.rocket_quat_from_attitude(fm.initial_attitude)
        desc = scene_b.build_scene_description(doc, init_pos, init_rot, definitions=self._definitions())
        self._scene.load_scene(desc, mode="flight", anchor=(0.0, 0.0, 0.0), definitions=self._definitions())
        self._scene.set_part_labels(self._scene_labels())
        self._scene.set_shake_enabled(False)
        self._engine_parts = {}
        for p in desc.parts:
            if p.engine:
                self._engine_parts[int(p.uid)] = {"center": p.position, "height": float(p.size[1]), "pivot_from_top_frac": float(p.pivot_from_top_frac)}
        self._refresh_scene_labels()
        self._apply_idle_pose()

    def _scene_labels(self) -> Dict[int, Tuple[str, str, str]]:
        labels: Dict[int, Tuple[str, str, str]] = {}
        doc = self._document
        if doc is not None:
            for p in doc.parts:
                meta = self._part_meta(p.uid)
                labels[int(p.uid)] = (meta["title"], f"{meta['roleLabel']} · {p.def_id}", visual.role_color(p.role))
        return labels

    def _refresh_scene_labels(self) -> None:
        if self._scene is not None:
            self._scene.set_part_labels(self._scene_labels())

    def _apply_idle_pose(self) -> None:
        doc = self._document
        fm = self._frame_math
        if doc is None or fm is None:
            return
        init_pos = fm.physical_position_to_render(fm.origin_phys_m)
        init_rot = fm.rocket_quat_from_attitude(fm.initial_attitude)
        self._render_pos = init_pos
        self._render_quat = init_rot
        self._timeline.clear()
        self._timeline.push(PoseSample(0.0, init_pos, init_rot, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0))
        self._clock.seed(0.0)
        self._push_render_frame()

    def _push_render_frame(self, dt: Optional[float] = None) -> None:
        sc = self._scene
        if sc is None:
            return
        step = self._last_dt if dt is None else max(0.0, min(0.1, float(dt)))
        self._compute_engine_visuals()
        self._compute_effects(step)
        anchor = (0.0, 0.0, 0.0)
        world_offset = (-self._render_pos[0], -self._render_pos[1], -self._render_pos[2])
        flame = float(max(self._plume_last.values(), key=lambda d: d.get("opacity", 0.0)).get("opacity", 0.0)) if self._plume_last else 0.0
        sc.apply_frame(
            RenderFrame(
                rocket_pos=anchor,
                rocket_quat=self._render_quat,
                craft_pos=self._render_pos,
                world_offset=world_offset,
                selected_uid=self._selected_uid,
                hovered_uid=self._hover_uid,
                flame_level=flame,
                engine_on=bool(self._plume_last),
                throttle=self._throttle,
                nozzle_y=sc.scene.nozzle_y if sc.scene is not None else -1.0,
                engines=self._last_engine_dicts,
                plumes=self._last_plume_dicts,
                canopy=self._compute_canopy(step),
                smoke=self._smoke_level,
            )
        )

    # ================================================================== worker -> UI
    def _on_driver_frame(self, frame: EngineFrame, drv: Any = None) -> None:
        if drv is not None and drv is not self._driver and drv is not self._pending_driver:
            return
        try:
            self._frameArrived.emit((drv, frame))
        except RuntimeError:
            pass

    def _on_driver_error(self, message: str, drv: Any = None) -> None:
        if drv is not None and drv is not self._driver:
            return
        try:
            self._errorArrived.emit(str(message))
        except RuntimeError:
            pass

    @Slot(str)
    def _on_error_ui(self, message: str) -> None:
        self._engine_online = False
        if message not in self._warned_errors:
            self._warned_errors.add(message)
            if len(self._warned_errors) > 24:
                self._warned_errors.clear()
            self.toastPosted.emit("error", f"引擎通信异常：{message}")
        self.viewChanged.emit()

    @Slot(object)
    def _on_frame_ui(self, payload: Any) -> None:
        drv, frame = payload if isinstance(payload, tuple) else (None, payload)
        if drv is not None and drv is not self._driver:
            return
        is_new_gen = frame.generation != self._frame_generation
        if is_new_gen:
            self._frame_generation = frame.generation
            self._events_list = []
            self._ignited = False
            self._max_clearance_seen = 0.0
            self._grounded = False
            self._wrecked = False
            self._timeline.clear()
            self._plume_env = {}
            self._canopy_deploy = {}
            self._smoke_level = 0.0
            self._prev_sample_vel = None
            self._accel_m_s2 = None
            self._clock = RenderClock(dt_core=frame.dt_core or 0.05)
            self._stage_pending = False
            self._stage_completed = False
            self._last_pending_att = None
            self._needs_requery = True
            self._ui_dirty = True
            self.eventsChanged.emit()
            # fresh engine process: re-apply the currently displayed throttle so the
            # UI throttle indicator and the core agree after a mission reset (the driver
            # clears its desired throttle on reset).
            if drv is not None:
                try:
                    drv.set_throttle(float(self._throttle))
                except Exception:
                    pass
        self._latest_frame = frame
        self._engine_online = True
        self._paused = bool(frame.paused)
        self._time_scale = float(frame.time_scale)
        self._raw_clock_text = _fmt_time(frame.coord_time_s)
        self._derived = frame.derived or {}
        ent = _state_entity(frame.state)
        body = ent.get("body") if isinstance(ent.get("body"), dict) else {}

        fm = self._frame_math
        if fm is not None:
            d = self._derived
            pos_raw = _vec3_from(d.get("position_frame_m")) or _vec3_from(body.get("pos")) or fm.origin_phys_m
            vel_raw = _vec3_from(d.get("velocity_frame_m_s")) or _vec3_from(body.get("vel")) or (0.0, 0.0, 0.0)
            render_pos = fm.physical_position_to_render(pos_raw)
            vel_r = fm.physical_velocity_to_render(vel_raw)
            att = body.get("attitude") if body.get("attitude") is not None else ent.get("attitude")
            rocket_quat = fm.rocket_quat_from_attitude(_quat_from(att))
            ang_raw = _vec3_from(body.get("ang_vel")) or (0.0, 0.0, 0.0)
            ang_r = fm.world_vec_to_render(ang_raw)
            sim_time = float(frame.tick) * float(frame.dt_core or 0.05)
            sample = PoseSample(sim_time, render_pos, rocket_quat, vel_r, ang_r, int(frame.tick))
            self._timeline.push(sample)
            if self._prev_sample_vel is not None and frame.tick > self._prev_sample_vel[2]:
                dt = (frame.tick - self._prev_sample_vel[2]) * float(frame.dt_core or 0.05)
                if dt > 1e-6:
                    dvx = vel_r[0] - self._prev_sample_vel[1][0]
                    dvy = vel_r[1] - self._prev_sample_vel[1][1]
                    dvz = vel_r[2] - self._prev_sample_vel[1][2]
                    a = math.sqrt(dvx * dvx + dvy * dvy + dvz * dvz) / dt
                    self._accel_m_s2 = a if self._accel_m_s2 is None else (self._accel_m_s2 * 0.7 + a * 0.3)
            self._prev_sample_vel = (sim_time, vel_r, int(frame.tick))

        for ev in frame.events:
            self._append_event(ev, float(frame.dt_core or 0.05))
        if frame.events:
            self.eventsChanged.emit()

        d = self._derived
        rt = frame.state.get("stage_runtime") if isinstance(frame.state, dict) else None
        cs = d.get("current_stage")
        ns = d.get("next_stage")
        if cs is None and isinstance(rt, dict):
            cs = rt.get("current_stage")
        if ns is None and isinstance(rt, dict):
            ns = rt.get("next_stage")
            if rt.get("completed") and ns is None:
                self._stage_completed = True
        if cs is not None or ns is not None or (isinstance(rt, dict) and rt.get("completed")):
            new_cs = None if cs is None else int(cs)
            new_ns = None if ns is None else int(ns)
            if new_cs != self._current_stage or new_ns != self._next_stage:
                self._current_stage = new_cs
                self._next_stage = new_ns
                self._stage_pending = False
                self._ui_dirty = True
                self._refresh_stage_plan_async()
        if self._stage_pending and time.monotonic() > self._stage_pending_until:
            self._stage_pending = False
            self._ui_dirty = True
        self._ui_dirty = True

    def _refresh_stage_plan_async(self) -> None:
        drv = self._driver
        if drv is None or not self._stage_plan_core:
            return
        plan = drv.query_sync({"query": "stage_plan", "entity": 1}, timeout=1.0)
        if isinstance(plan, dict) and isinstance(plan.get("stages"), list):
            self._stage_plan = plan
            self._stage_completed = bool(plan.get("completed", False))
            cs, ns = plan.get("current_stage"), plan.get("next_stage")
            if cs is not None:
                self._current_stage = int(cs)
            if ns is not None or self._stage_completed:
                self._next_stage = None if ns is None else int(ns)
            self._ui_dirty = True

    # ------------------------------------------------------------------ events (v3 §10)
    def _append_event(self, ev: Dict[str, Any], dt_core: float) -> None:
        """Consume core events only.  The UI never fabricates GroundImpact / Landed."""
        kind = str(ev.get("kind", ""))
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        text = EVENT_ZH.get(kind, "") or str(ev.get("message") or kind or "事件")
        tone = EVENT_TONE.get(kind, "muted")
        detail = ""
        if kind in ("EngineIgnition", "Ignition", "EngineStart"):
            self._ignited = True
        if kind == "Liftoff":
            self._grounded = False
        if kind == "StageActivated":
            name = data.get("name") or ""
            idx = data.get("stage")
            detail = f" · 第 {int(idx) + 1 if isinstance(idx, (int, float)) else '?'} 级 {name}".rstrip()
            self._stage_pending = False
            self._refresh_stage_plan_async()
        elif kind == "StagePlanCompleted":
            self._stage_completed = True
            self._stage_pending = False
            self._refresh_stage_plan_async()
        elif kind == "ParachuteDeployed":
            detail = f" · 部件 #{data.get('uid', '?')}"
        elif kind == "StageActionSkipped":
            reason = data.get("reason") or data.get("label") or data.get("action") or ""
            detail = f" · {reason}" if reason else ""
            self._add_warning(f"分级动作被跳过：{reason or kind}")
            self._refresh_stage_plan_async()
        elif kind == "GroundContact":
            # light contact / sliding: neutral or low priority, never red
            spd = _num(data.get("normal_impact_speed_m_s"))
            if spd is None:
                spd = _num(data.get("impact_speed_m_s"))
            pts = data.get("points") if isinstance(data.get("points"), list) else None
            bits = []
            if spd is not None:
                bits.append(f"法向速度 {spd:.2f} m/s")
            if pts is not None:
                bits.append(f"接触点 {len(pts)}")
            detail = (" · " + " · ".join(bits)) if bits else ""
            tone = "muted"
            self._grounded = True
        elif kind == "GroundImpact":
            normal = _num(data.get("normal_impact_speed_m_s"))
            legacy_speed = _num(data.get("impact_speed_m_s"))
            crashed = bool(data.get("crashed", False))
            pts = data.get("points") if isinstance(data.get("points"), list) else None
            if normal is None and legacy_speed is not None and legacy_speed < 2.0 and not crashed:
                # pre-v3 core emits GroundImpact at rest on the pad: degrade to a neutral note
                text = "接触地面（旧核心 GroundImpact · 降级为中性接触提示）"
                tone = "muted"
                detail = ""
            else:
                spd = normal if normal is not None else legacy_speed
                bits = []
                if spd is not None:
                    bits.append(f"法向撞击 {spd:.1f} m/s")
                if pts is not None:
                    bits.append(f"接触点 {len(pts)}")
                if crashed:
                    bits.append("crashed")
                detail = (" · " + " · ".join(bits)) if bits else ""
                tone = "danger" if (crashed or (spd is not None and spd >= 12.0)) else "warning"
                self._wrecked = self._wrecked or crashed
            self._grounded = True
        elif kind == "Landed":
            spd = _num(data.get("impact_speed_m_s"))
            if spd is None:
                spd = _num(data.get("normal_impact_speed_m_s"))
            tilt = _num(data.get("tilt_deg"))
            bits = []
            if spd is not None:
                bits.append(f"速度 {spd:.2f} m/s")
            if tilt is not None:
                bits.append(f"倾角 {tilt:.1f}°")
                if tilt >= 45.0:
                    bits.append("侧躺着陆")
            detail = (" · " + " · ".join(bits)) if bits else ""
            self._grounded = True
        elif kind in ("StructuralBreakup", "ComponentSeparated", "StructuralFailure", "JointBroken"):
            tone = "danger"
            part = data.get("part") or data.get("uid")
            if part is not None:
                detail = f" · 部件 {part}"
            if kind == "StructuralBreakup":
                self._wrecked = True
        elif kind in ("EngineIgnition", "EngineCutoff"):
            eng = data.get("engine") or data.get("part")
            detail = f" · {eng}" if eng else ""
        elif data:
            eng = data.get("engine") or data.get("part")
            if eng:
                detail = f" · {eng}"
        tick = _num(ev.get("tick"))
        t = (tick * dt_core) if tick is not None else (_num(ev.get("time")) or 0.0)
        self._events_list.append({
            "timeText": _fmt_time(t),
            "message": f"{text}{detail}",
            "tone": tone,
            "kind": kind,
            "severity": tone,
        })
        if len(self._events_list) > 160:
            del self._events_list[:-160]
        if kind == "StageActionSkipped":
            self.toastPosted.emit("warning", f"{text}{detail}")
        elif kind == "ParachuteDeployed":
            self.toastPosted.emit("info", f"降落伞展开{detail}")
        elif kind == "StagePlanCompleted":
            self.toastPosted.emit("success", "分级计划完成")
        elif kind in ("StructuralBreakup", "ComponentSeparated", "GroundImpact") and tone == "danger":
            self.toastPosted.emit("error", f"{text}{detail}")
        elif kind == "Landed":
            self.toastPosted.emit("success", f"{text}{detail}")
        self._ui_dirty = True

    # ================================================================== render tick (60 Hz)
    def _on_render_tick(self) -> None:
        now = time.monotonic()
        wall_dt = max(0.0, min(0.1, now - self._last_tick_mono))
        self._last_tick_mono = now
        self._last_dt = wall_dt

        # fresh layout file: fit the default floating-panel layout to the real (screen-clamped) window
        if self._fresh_layout and not self._fitted_window and self._scene is not None:
            try:
                w, h = self._scene.screen_size()
            except Exception:
                w, h = self._width, self._height
            if w > 100 and h > 100 and (abs(w - self._width) > 24 or abs(h - self._height) > 24):
                self._fitted_window = True
                import copy as _copy
                new_defaults = flight_panel_defaults(w, h)
                self.layout_store.defaults = _copy.deepcopy(new_defaults)
                self.layout_store.panels = _copy.deepcopy(new_defaults)
                self.layout.resetRequested.emit()
                self.viewChanged.emit()

        if self._needs_requery and self._latest_frame is not None and self._frame_generation is not None:
            self._needs_requery = False
            self._refresh_core_queries()
            self._refresh_stage_ui()
            self._build_document_payload()
            self._refresh_summary()
            self._refresh_doc_header()
            self._refresh_scene_labels()
            self.docChanged.emit()
            self.summaryChanged.emit()

        self._process_held_inputs(wall_dt)

        if not self._timeline.empty:
            paused_now = bool(self._user_paused)
            self._clock.advance(wall_dt, time_scale=self._time_scale, paused=paused_now)
            self._clock.clamp_to(self._timeline)
            pose = self._timeline.evaluate(self._clock.render_time)
            if pose is not None:
                self._render_pos = pose.pos
                self._render_quat = pose.quat

        self._push_render_frame(wall_dt)
        if self._scene is not None:
            self._scene.tick(wall_dt)
            self._update_gizmo(now)
            if self._trace_enabled:
                self._record_anchor_trace()

        if self._reset_armed and now > self._reset_armed_until:
            self._reset_armed = False
            self.stateChanged.emit()

        if self._ui_dirty or now - self._ui_last_refresh >= 0.1:
            self._ui_last_refresh = now
            self._ui_dirty = False
            self._refresh_flight_ui()
        if now - self._last_fps_update >= 0.25:
            self._last_fps_update = now
            fps = 0.0
            if self._scene is not None:
                try:
                    fps = float(self._scene.fps_current(1.0))
                except Exception:
                    fps = 0.0
            if fps > 0.0 and abs(fps - self._fps_value) > 0.5:
                self._fps_value = fps
                self._fps_text = f"FPS {fps:.0f}"
                self.viewChanged.emit()

    def _record_anchor_trace(self) -> None:
        sc = self._scene
        if sc is None:
            return
        anchor_xy = sc.camera.project(sc._anchor)
        px, py = anchor_xy if anchor_xy is not None else (float("nan"), float("nan"))
        center = (0.5 * sc.camera.width, 0.5 * sc.camera.height)
        self._anchor_trace.append({
            "frame": len(self._anchor_trace),
            "craft_pos": [round(v, 4) for v in self._render_pos],
            "anchor_px": [round(px, 4), round(py, 4)],
            "center": [center[0], center[1]],
            "err_px": round(math.hypot(px - center[0], py - center[1]), 6),
            "cam_target": list(sc.camera.cur_target),
            "yaw": round(sc.camera.yaw, 4),
            "pitch": round(sc.camera.pitch, 4),
            "dist": round(sc.camera.dist, 4),
        })

    def start_anchor_trace(self) -> None:
        self._anchor_trace = []
        self._trace_enabled = True

    def stop_anchor_trace(self) -> List[Dict[str, Any]]:
        self._trace_enabled = False
        return list(self._anchor_trace)

    def _process_held_inputs(self, wall_dt: float) -> None:
        drv = self._driver
        if drv is None or self._settings_open or self._help_open:
            return
        stick = self.input_map.stick(self.input_state)
        tdir = self.input_map.throttle_key_direction(self.input_state)
        if tdir != 0.0 and self._get_throttle_enabled():
            new_t = max(0.0, min(1.0, self._throttle + tdir * wall_dt * 0.5))
            if abs(new_t - self._throttle) > 1e-6:
                self._throttle = new_t
                drv.set_throttle(new_t)
                self.stateChanged.emit()
        if abs(stick.get("pitch", 0.0) - self._stick_pitch) > 1e-9 or abs(stick.get("yaw", 0.0) - self._stick_yaw) > 1e-9 or abs(stick.get("roll", 0.0) - self._stick_roll) > 1e-9:
            self._stick_pitch = stick.get("pitch", 0.0)
            self._stick_yaw = stick.get("yaw", 0.0)
            self._stick_roll = stick.get("roll", 0.0)
            drv.set_stick(pitch=self._stick_pitch, yaw=self._stick_yaw, roll=self._stick_roll)
            self.stateChanged.emit()

    # ================================================================== effects: engines / plume / canopy
    def _exit_radius_default(self) -> float:
        cat = self._catalog
        if cat is not None:
            try:
                pd = cat.get("engine_chem_m2")
                if pd.nozzle_exit_radius_m > 0:
                    return float(pd.nozzle_exit_radius_m)
            except Exception:
                pass
        return 0.17

    def _compute_engine_visuals(self) -> None:
        """Per-engine gimbal node state from Derived.engines[] (with legacy fallbacks)."""
        d = self._derived or {}
        engines = d.get("engines")
        actuators = d.get("actuators") if isinstance(d.get("actuators"), dict) else None
        visuals: Dict[int, gimbal.EngineVisual] = {}
        if isinstance(engines, list) and engines:
            for e in engines:
                if not isinstance(e, dict):
                    continue
                try:
                    uid = int(e.get("uid", -1))
                except (TypeError, ValueError):
                    continue
                info = self._engine_parts.get(uid)
                if info is None:
                    continue
                visuals[uid] = gimbal.resolve_engine_visual(
                    uid, e,
                    part_center_local=info["center"],
                    part_height=float(info["height"]),
                    pivot_from_top_frac=float(info["pivot_from_top_frac"]),
                    actuators=actuators,
                )
        else:
            # legacy core (no Derived.engines): build rest visuals for every engine part,
            # applying the global actuator gimbal angles if the core reports them.
            for uid, info in self._engine_parts.items():
                synth = {}
                if isinstance(actuators, dict):
                    synth["gimbal_pitch_deg"] = actuators.get("gimbal_pitch_deg")
                    synth["gimbal_yaw_deg"] = actuators.get("gimbal_yaw_deg")
                visuals[uid] = gimbal.resolve_engine_visual(
                    uid, synth,
                    part_center_local=info["center"],
                    part_height=float(info["height"]),
                    pivot_from_top_frac=float(info["pivot_from_top_frac"]),
                )
        self._last_engine_visuals = visuals
        self._last_engine_dicts = [v.to_dict() for v in visuals.values()]

    def _compute_effects(self, dt: Optional[float] = None) -> None:
        step = self._last_dt if dt is None else dt
        if self._user_paused:
            step = 0.0
        dt = max(0.0, min(0.1, float(step)))
        sc = self._scene
        scene_desc = sc.scene if sc is not None else None
        d = self._derived or {}
        ambient = _num(d.get("ambient_pressure_pa"))
        engines = d.get("engines")
        visuals = self._last_engine_visuals
        plumes_out: List[Dict[str, Any]] = []
        smoke = 0.0
        self._plume_last = {}

        def add_plume(uid: int, pv: Any, env: float, vis: Optional[gimbal.EngineVisual], exit_radius: float) -> None:
            nonlocal smoke
            if not pv.visible or not pv.finite_ok():
                return
            pv_dict = pv.to_dict()
            shapes = primitives.plume_shapes(pv_dict, exit_y=0.0)
            if not shapes:
                return
            if vis is not None:
                pos = vis.exit_local
                ex_local = vis.exhaust_dir_local
            else:
                part = scene_desc.part_by_uid(uid) if scene_desc is not None else None
                if part is not None:
                    pos = (part.position[0], part.position[1] - part.size[1] * 0.5, part.position[2])
                else:
                    pos = (0.0, scene_desc.nozzle_y if scene_desc is not None else -1.0, 0.0)
                ex_local = gimbal.DOWN_LOCAL
            q = gimbal.q_from_to(gimbal.DOWN_LOCAL, ex_local)
            plumes_out.append({
                "uid": int(uid),
                "pos": [round(float(v), 5) for v in pos],
                "rot": [round(float(v), 6) for v in q],
                "exitY": round(float(pos[1]), 4),
                "exitRadius": round(float(exit_radius), 4),
                "shapes": shapes,
                "lightColor": pv.outer_color,
                "lightPower": round(0.25 + 0.75 * min(1.0, pv.core_brightness) * env, 3),
            })
            smoke = max(smoke, pv.smoke * env)
            self._plume_last[str(uid)] = pv_dict

        if isinstance(engines, list) and engines:
            for e in engines:
                if not isinstance(e, dict):
                    continue
                uid = int(e.get("uid", -1))
                active = bool(e.get("active", False))
                thr = _num(e.get("throttle")) or 0.0
                thrust = _num(e.get("thrust_n")) or 0.0
                target = 1.0 if (active and thr > 1e-4 and thrust > 0.1) else 0.0
                env = plume_model.step_envelope(self._plume_env.get(uid, 0.0), target, dt)
                self._plume_env[uid] = env
                if env <= 0.001:
                    continue
                pa = _num(e.get("ambient_pressure_pa"))
                if pa is None:
                    pa = ambient if ambient is not None else 101325.0
                exit_r = _num(e.get("exit_radius_m")) or self._exit_radius_default()
                pv = plume_model.compute_plume(
                    propellant_kind=str(e.get("propellant_kind") or "kerolox"),
                    throttle=thr,
                    exit_pressure_pa=_num(e.get("exit_pressure_pa")) or 0.0,
                    ambient_pressure_pa=pa,
                    exit_radius_m=exit_r,
                    thrust_n=thrust,
                    active=active or env > 0.01,
                    chamber_pressure_pa=_num(e.get("chamber_pressure_pa")) or 0.0,
                    area_ratio=_num(e.get("area_ratio")) or 0.0,
                    envelope=env,
                )
                add_plume(uid, pv, env, visuals.get(uid), exit_r)
        else:
            thrust = _num(d.get("thrust_n")) or 0.0
            active = bool(d.get("engine_active", False))
            target = 1.0 if (active and thrust > 0.1) else 0.0
            env = plume_model.step_envelope(self._plume_env.get(-1, 0.0), target, dt)
            self._plume_env[-1] = env
            if env > 0.001 and scene_desc is not None and scene_desc.parts:
                lowest = min(scene_desc.parts, key=lambda p: p.position[1] - p.size[1] * 0.5)
                exit_r = lowest.exit_radius_m if lowest.exit_radius_m > 0 else self._exit_radius_default()
                pv = plume_model.compute_plume(
                    propellant_kind="kerolox",
                    throttle=1.0 if active else 0.0,
                    exit_pressure_pa=0.0,
                    ambient_pressure_pa=ambient if ambient is not None else 101325.0,
                    exit_radius_m=exit_r,
                    thrust_n=thrust,
                    active=active,
                    envelope=env,
                )
                add_plume(lowest.uid, pv, env, visuals.get(int(lowest.uid)), exit_r)
        clearance = _num(d.get("clearance_m"))
        if clearance is None:
            clearance = _num(d.get("altitude_m")) or 0.0
        smoke *= max(0.0, min(1.0, 1.0 - max(0.0, clearance) / 28.0))
        self._smoke_level = smoke
        self._last_plume_dicts = plumes_out

    def _compute_canopy(self, dt: Optional[float] = None) -> List[Dict[str, Any]]:
        sc = self._scene
        scene_desc = sc.scene if sc is not None else None
        if scene_desc is None:
            return []
        step = self._last_dt if dt is None else dt
        if self._user_paused:
            step = 0.0
        dt = max(0.0, min(0.1, float(step)))
        out: List[Dict[str, Any]] = []
        paras = self._derived.get("parachutes") if isinstance(self._derived, dict) else None
        d0 = self._derived if isinstance(self._derived, dict) else {}
        landed = bool(d0.get("landed", False)) or self._grounded
        if not isinstance(paras, list):
            for uid in list(self._canopy_deploy.keys()):
                self._canopy_deploy[uid] = max(0.0, self._canopy_deploy[uid] - dt / 0.4)
            return out
        for p in paras:
            if not isinstance(p, dict):
                continue
            uid = int(p.get("uid", -1))
            # v3: core reports ``loaded = deployed && !grounded``; obey it directly when present
            # (canopy deflates/reels in on touchdown / Landed / low speed), else fall back to
            # deployed && !landed for older cores.
            if "loaded" in p:
                deployed = bool(p.get("loaded", False)) and not landed
            else:
                deployed = bool(p.get("deployed", False)) and not landed
            cur = self._canopy_deploy.get(uid, 0.0)
            d = plume_model.step_envelope(cur, 1.0 if deployed else 0.0, dt, attack_s=1.2, release_s=0.4)
            self._canopy_deploy[uid] = d
            if d <= 0.01:
                continue
            part = scene_desc.part_by_uid(uid)
            if part is None:
                continue
            area = _num(p.get("canopy_area_m2")) or 60.0
            scale = max(0.5, min(2.2, math.sqrt(max(1.0, area) / 60.0)))
            top_y = part.position[1] + part.size[1] * 0.5
            cy = top_y + 0.35 + max(1.6, 2.4 * scale) * (0.25 + 0.75 * d)
            out.extend(primitives.canopy_shapes((0.0, cy, 0.0), d, scale))
        return out

    # ================================================================== gizmo (3D rings)
    def _target_az_el(self) -> Optional[Tuple[float, float]]:
        d = self._derived or {}
        tgt = d.get("attitude_target")
        if isinstance(tgt, dict):
            az = _num(tgt.get("azimuth_deg"))
            el = _num(tgt.get("elevation_deg"))
            if az is not None and el is not None:
                return (az % 360.0, max(-90.0, min(90.0, el)))
        if self._last_pending_att is not None:
            return (self._last_pending_att["az"] % 360.0, self._last_pending_att["el"])
        return None

    def _update_gizmo(self, now: float) -> None:
        sc = self._scene
        if sc is None:
            return
        visible_opt = self._get_rings_visible()
        azel = self._target_az_el()
        note = ""
        if azel is None:
            note = "飞控未启用 / 等待核心 attitude_target"
        nose_dir = quat_rotate_vec(self._render_quat, (0.0, 1.0, 0.0))
        cam = sc.gizmo_camera()
        radius = gizmo.ring_radius_for(sc.bounds_corner_radius(), self._get_ring_radius_scale())
        az, el = azel if azel is not None else (0.0, 90.0)
        anchor = sc._anchor
        if visible_opt and azel is not None:
            geom = gizmo.build_gizmo(anchor, radius, cam, az, el, nose_dir)
        else:
            geom = gizmo.GizmoGeometry(anchor=anchor, radius_m=radius, az_deg=az, el_deg=el, camera=cam)
        self._gizmo = geom
        payload = geom.to_qml()
        payload["hover"] = self._ring_hover
        payload["drag"] = self._ring_drag
        payload["note"] = note if not visible_opt else ("" if azel is not None else note)
        sc.set_rings_json(json.dumps(payload, ensure_ascii=False))
        info = {
            "visible": bool(geom.visible),
            "alpha": round(geom.alpha, 3),
            "hover": self._ring_hover,
            "drag": self._ring_drag,
            "note": ("" if (azel is not None or not visible_opt) else note),
            "az": round(geom.az_deg, 1),
            "el": round(geom.el_deg, 1),
            "r_px": round(geom.r_px, 1),
            "radius_m": round(geom.radius_m, 2),
        }
        if info != self._ring_info:
            self._ring_info = info
            self.ringChanged.emit()

    def _send_attitude(self, az: float, el: float, throttle: bool, now: float) -> None:
        drv = self._driver
        if drv is None:
            return
        if throttle and now - self._drag.get("last_cmd", 0.0) < 0.04:
            return
        self._drag["last_cmd"] = now
        self._last_pending_att = {"az": float(az), "el": float(el)}
        drv.set_attitude_target(float(az), float(el), None)

    # ================================================================== input: keyboard
    def eventFilter(self, obj: Any, event: Any) -> bool:
        try:
            et = event.type()
            if et == event.Type.KeyPress:
                return self.handleKeyPressed(int(event.key()), int(event.modifiers().value), bool(event.isAutoRepeat()))
            if et == event.Type.KeyRelease:
                return self.handleKeyReleased(int(event.key()), int(event.modifiers().value))
            if et == event.Type.WindowDeactivate or et == event.Type.FocusOut:
                self.input_state.focus_lost()
                self._down_map.clear()
                self._end_drag(cancel=True)
        except Exception:
            pass
        return False

    def qt_key_token(self, key: int, modifiers: Any = 0) -> str:
        return token_from_qt_key(int(key), _mod_bits(modifiers))

    def _apply_rebind(self, token: str) -> None:
        action = self._rebind_action
        self._rebind_action = ""
        if token == "ESC":
            self._rebind_msg = "已取消改键"
            self.settingsChanged.emit()
            return
        ok, msg = self.settings.rebind(action, token)
        if ok:
            self._rebind_msg = f"已绑定「{self.input_map.labels.get(action, action)}」→ {self.input_map.key_text(action)}"
            self.toastPosted.emit("success", self._rebind_msg)
        else:
            self._rebind_msg = msg
            self.toastPosted.emit("warning", msg)
        self.settingsChanged.emit()
        self.stateChanged.emit()

    def handleKeyPressed(self, key: int, modifiers: Any = 0, auto_repeat: bool = False) -> bool:
        token = self.qt_key_token(key, modifiers)
        if auto_repeat:
            self.input_state.repeat_ignored += 1
            return True
        if self._settings_open:
            if self._rebind_action and token:
                self._apply_rebind(token)
                return True
            if token == "ESC":
                self.closeSettings()
                return True
            if token == "H":
                self.toggleHelp()
            return True
        if self._help_open:
            if token in ("ESC", "H", "?"):
                self.closeHelp()
            return True
        if not token:
            return False
        if token == "H" or token == "?":
            # help is still rebindable through the map first
            actions = self.input_map.pressed_actions([token], held=self.input_state.down)
            if "help" in actions:
                self.toggleHelp()
                return True
            if token == "?":
                self.toggleHelp()
                return True
        if not self.input_state.key_down(token):
            return True
        self._down_map[int(key)] = token
        actions = self.input_map.pressed_actions([token], held=self.input_state.down)
        for action in actions:
            self._handle_discrete_action(action)
        return True

    def handleKeyReleased(self, key: int, modifiers: Any = 0) -> bool:
        token = self._down_map.pop(int(key), None)
        if token is None:
            token = self.qt_key_token(key, modifiers)
            if token in ("SHIFT", "CTRL", "ALT", "META"):
                pass
        if token:
            self.input_state.key_up(token)
        return True

    def _handle_discrete_action(self, action: str) -> None:
        if action == "next_stage":
            self.triggerStageAction()
        elif action == "toggle_panels":
            self.togglePanels()
        elif action == "pause":
            self.togglePause()
        elif action == "reset_flight":
            self.requestResetFlight()
        elif action == "camera_reset":
            self.resetView()
        elif action == "help":
            self.toggleHelp()
        elif action == "escape":
            self.handleEscape()
        elif action == "throttle_max":
            self.setThrottle(1.0)
        elif action == "throttle_zero":
            self.setThrottle(0.0)

    # ================================================================== input: mouse
    def _hud_hit(self, x: float, y: float) -> bool:
        if self._scene is None:
            return False
        w, h = self._scene.screen_size()
        m = qts.layout_metrics(w, h)
        rects = [(0.0, 0.0, float(w), float(m["topH"]))]
        for pid, _title in FLIGHT_PANELS:
            st = self.layout_store.state(pid)
            if not st.get("visible", True):
                continue
            hh = 28.0 if st.get("collapsed", False) else float(st.get("h", 100))
            rects.append((float(st.get("x", 0)), float(st.get("y", 0)), float(st.get("w", 100)), hh))
        for rx, ry, rw, rh in rects:
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return True
        return False

    def _set_cursor(self, kind: str) -> None:
        sc = self._scene
        if sc is None:
            return
        try:
            shape = {
                "hand": Qt.CursorShape.OpenHandCursor,
                "closed": Qt.CursorShape.ClosedHandCursor,
                "move": Qt.CursorShape.SizeAllCursor,
                "v": Qt.CursorShape.SizeVerCursor,
            }.get(kind, Qt.CursorShape.ArrowCursor)
            if sc.view.cursor().shape() != shape:
                sc.view.setCursor(shape)
        except Exception:
            pass

    @Slot(float, float, str)
    def mousePress(self, x: float, y: float, button: str = "left") -> None:
        x, y = float(x), float(y)
        btn = str(button).lower()
        self.input_state.mouse_move(x, y)
        self.input_state.mouse_press(btn)
        if btn == "left":
            # locked flight camera: left button only drives the 3D rings (never orbits/pan)
            if self._get_rings_visible():
                ring = gizmo.hit_test(self._gizmo, x, y)
                if ring is not None:
                    self._start_ring_drag(ring, x, y)
            return
        if btn != "right":
            return  # flight camera is locked: middle button / pan is disabled
        # orbit is right-drag only (task book v3 §3/§9)
        self._drag.update({"mode": "orbit", "button": btn, "sx": x, "sy": y, "lx": x, "ly": y, "moved": False, "travel": 0.0})
        self._set_cursor("move")

    def _start_ring_drag(self, ring: str, x: float, y: float) -> None:
        azel = self._target_az_el() or (0.0, 90.0)
        self._drag.update({"mode": "ring_" + ring, "button": "left", "sx": x, "sy": y, "lx": x, "ly": y, "moved": True, "az": azel[0], "el": azel[1], "last_cmd": 0.0})
        self._ring_drag = ring
        self._set_cursor("v" if ring == "blue" else "closed")
        self._apply_ring_drag(x, y, throttle=False)

    @Slot(float, float)
    def mouseMove(self, x: float, y: float) -> None:
        x, y = float(x), float(y)
        self.input_state.mouse_move(x, y)
        mode = self._drag.get("mode")
        if mode is None:
            self._update_hover(x, y)
            return
        lx, ly = self._drag["lx"], self._drag["ly"]
        dx, dy = x - lx, y - ly
        if mode.startswith("ring_"):
            self._apply_ring_drag(x, y, throttle=True)
        elif mode == "orbit":
            self._drag["travel"] = self._drag.get("travel", 0.0) + math.hypot(dx, dy)
            if self._drag.get("travel", 0.0) > 4.0:
                self._drag["moved"] = True
            if self._scene is not None:
                self._scene.orbit(-dx * 0.25, dy * 0.18)
        self._drag["lx"], self._drag["ly"] = x, y

    def _apply_ring_drag(self, x: float, y: float, throttle: bool) -> None:
        mode = self._drag.get("mode", "")
        geom = self._gizmo
        now = time.monotonic()
        if mode == "ring_orange":
            az = gizmo.drag_orange(geom, x, y, self._drag.get("az", 0.0)) % 360.0
            el = float(self._drag.get("el", 90.0))
            self._drag["az"] = az
        elif mode == "ring_blue":
            az = float(self._drag.get("az", 0.0))
            el = gizmo.drag_blue(geom, x, y, az, self._drag.get("el", 0.0))
            self._drag["el"] = el
        else:
            return
        # optimistic display of the requested target; corrected on the next core frame
        self._send_attitude(az, el, throttle=throttle, now=now)

    @Slot(float, float)
    def setAttitudeTarget(self, az: float, el: float) -> None:
        """Programmatic attitude target (same core command as dragging the 3-D rings)."""
        self._send_attitude(float(az), float(el), False, time.monotonic())

    def _update_hover(self, x: float, y: float) -> None:
        hover = ""
        if self._get_rings_visible() and not self._hud_hit(x, y):
            hover = gizmo.hit_test(self._gizmo, x, y) or ""
        if hover != self._ring_hover:
            self._ring_hover = hover
            self._set_cursor("hand" if hover else "arrow")
            self.ringChanged.emit()

    @Slot(float, float, str)
    def mouseRelease(self, x: float, y: float, button: str = "left") -> None:
        x, y = float(x), float(y)
        btn = str(button).lower()
        self.input_state.mouse_release(btn)
        mode = self._drag.get("mode")
        if mode and str(mode).startswith("ring_"):
            self._apply_ring_drag(x, y, throttle=False)
            self._ring_drag = ""
            self._set_cursor("hand" if self._ring_hover else "arrow")
            self._drag["mode"] = None
            self.ringChanged.emit()
            self.stateChanged.emit()
            return
        if mode == "orbit":
            if not self._drag.get("moved", False) and btn == "left":
                self._drag["mode"] = None
                self._set_cursor("arrow")
                return
        elif mode is None and btn == "left":
            # plain left click: view-only part selection (no editing state in the flight app)
            if not self._hud_hit(x, y) and self._scene is not None:
                uid = self._scene.pick(x, y)
                self.selectPart(-1 if uid is None else int(uid))
        self._drag["mode"] = None
        self._set_cursor("arrow")

    @Slot(float, float, float)
    def mouseWheel(self, x: float, y: float, steps: float = 0.0) -> None:
        if self._scene is not None and not self._hud_hit(float(x), float(y)):
            self._scene.zoom(float(steps), float(x), float(y))

    @Slot(float, float)
    def mouseDoubleClick(self, x: float, y: float) -> None:
        if self._scene is None or self._scene.scene is None:
            return
        if self._get_rings_visible() and gizmo.hit_test(self._gizmo, float(x), float(y)) is not None:
            return
        if self._hud_hit(float(x), float(y)):
            return
        self.resetView()

    def _end_drag(self, cancel: bool = False) -> None:
        mode = self._drag.get("mode")
        if mode and str(mode).startswith("ring_"):
            self._ring_drag = ""
        self._drag["mode"] = None
        self._set_cursor("arrow")

    # ================================================================== selection (read-only in flight)
    @Slot(int)
    def selectPart(self, uid: int) -> None:
        uid = int(uid)
        doc = self._document
        if uid < 0 or doc is None or doc.part_by_uid(uid) is None:
            self.clearSelection()
            return
        self._selected_uid = uid
        if self._scene is not None:
            self._scene.set_highlight(uid, -1)
        self.partsChanged_emit()

    def partsChanged_emit(self) -> None:
        self.docChanged.emit()

    @Slot()
    def clearSelection(self) -> None:
        if self._selected_uid == -1:
            return
        self._selected_uid = -1
        if self._scene is not None:
            self._scene.set_highlight(-1, -1)
        self.docChanged.emit()

    # ================================================================== stage UI
    def _refresh_stage_ui(self) -> None:
        plan = self._stage_plan if isinstance(self._stage_plan, dict) else {}
        stages = [s for s in (plan.get("stages") or []) if isinstance(s, dict)]
        n = len(stages)
        core_ok = self._stage_plan_core
        cur = self._current_stage
        nxt = self._next_stage
        if not core_ok:
            cur = None
            nxt = 0 if n else None
        completed = bool(self._stage_completed or (core_ok and nxt is None and cur is not None and cur >= n - 1 and n > 0))
        pending = self._stage_pending and time.monotonic() <= self._stage_pending_until

        def _stage_text(i: Optional[int]) -> Tuple[str, str]:
            if i is None or i < 0 or i >= n:
                return ("—", "")
            s = stages[i]
            acts = s.get("actions") if isinstance(s.get("actions"), list) else []
            summary = " / ".join(str(a.get("label") or a.get("type") or "") for a in acts if isinstance(a, dict))
            return (str(s.get("name") or f"第 {i + 1} 级"), summary)

        cur_name, cur_sum = _stage_text(cur)
        nxt_name, nxt_sum = _stage_text(nxt)
        note = ""
        if not core_ok:
            note = "等待核心分级状态（仅显示静态计划）"
        if not stages:
            note = "该载具没有分级计划"
        if completed:
            button_text, can = "分级完成", False
        elif not core_ok:
            button_text, can = "等待核心分级状态", False
        elif pending:
            button_text, can = "已发送 · 等待核心确认", False
        elif nxt is None or nxt < 0 or nxt >= n or not self._engine_online:
            button_text, can = "等待核心状态", False
        else:
            button_text, can = f"激活下一级 · {nxt_name}", True
        self._stage_state = {
            "available": bool(stages),
            "coreAvailable": bool(core_ok),
            "completed": bool(completed),
            "pending": bool(pending),
            "currentIndex": -1 if cur is None else int(cur),
            "currentLabel": f"第 {cur + 1} 级" if cur is not None and cur >= 0 else "—",
            "currentName": cur_name,
            "currentSummary": cur_sum or "—",
            "nextIndex": -1 if nxt is None else int(nxt),
            "nextLabel": f"第 {nxt + 1} 级" if nxt is not None and nxt >= 0 else ("—" if not completed else "全部完成"),
            "nextName": nxt_name if nxt is not None and nxt >= 0 else ("—" if not completed else "全部完成"),
            "nextSummary": nxt_sum or ("—" if not completed else "分级计划已完成"),
            "buttonText": button_text,
            "canActivate": bool(can),
            "keyHint": self.input_map.key_text("next_stage"),
            "note": note,
            "totalStages": n,
        }
        self.stageChanged.emit()

    # ================================================================== flight UI data
    def _refresh_flight_ui(self, force: bool = False) -> None:
        d = self._derived if isinstance(self._derived, dict) else {}
        frame = self._latest_frame
        if frame is None:
            return
        ent = _state_entity(frame.state)
        body = ent.get("body") if isinstance(ent.get("body"), dict) else {}
        control = d.get("control") or ent.get("control") or {}
        resources = d.get("resources") or ent.get("resources") or {}
        prop_amount, prop_cap = _prop_summary(resources if isinstance(resources, dict) else {})
        clearance = _num(d.get("clearance_m"))
        altitude = _num(d.get("altitude_m"))
        alt_val, alt_note = (clearance, "离地高度") if clearance is not None else ((altitude, "高度") if altitude is not None else (None, ""))
        vs = _num(d.get("vertical_speed_m_s"))
        speed = _num(d.get("speed_m_s"))
        mass = _num(d.get("mass_kg"))
        if mass is None and isinstance(body, dict):
            mass = _num(body.get("mass"))
        thrust = _num(d.get("thrust_n"))
        twr = _num(d.get("thrust_to_weight"))
        flow = _num(d.get("mass_flow_kg_s"))
        engine_active = bool(d.get("engine_active", False))
        engine_on = engine_active and (thrust is None or thrust > 0.0)
        landed = bool(d.get("landed", ent.get("landed", False))) or self._grounded
        if bool(d.get("crashed", False)) or bool(d.get("structure_failed", False)):
            self._wrecked = True
        dyn_p = _num(d.get("dynamic_pressure_pa"))
        ambient = _num(d.get("ambient_pressure_pa"))

        if engine_on:
            eng_kind, eng_text = "on", "工作中"
        elif self._throttle > 0.01 and prop_amount is not None and prop_amount <= 1e-6:
            eng_kind, eng_text = "empty", "推进剂耗尽"
        else:
            eng_kind, eng_text = "off", "关机"

        height_above = alt_val if alt_val is not None else 0.0
        self._max_clearance_seen = max(self._max_clearance_seen, max(0.0, height_above))
        if engine_on:
            self._ignited = True
        if self._wrecked:
            kind, label = "wreck", "结构解体 / 坠毁"
        elif engine_on:
            if landed:
                kind, label = "landed", "已着陆"
            elif self._max_clearance_seen > 0.25:
                kind, label = "ascent", "上升"
            else:
                kind, label = "ignition", "点火"
        elif not self._ignited:
            kind, label = "standby", "待发 / 待命"
        elif landed and self._max_clearance_seen > 0.5:
            kind, label = "landed", "已着陆"
        else:
            kind, label = "cutoff", "关机滑行"
        self._engine_on = engine_on
        phase_changed = (kind != self._phase_kind) or (label != self._phase_label)
        self._phase_kind = kind
        self._phase_label = label
        self._in_flight = kind not in ("standby",)
        self._clock_text = "待发" if kind == "standby" else getattr(self, "_raw_clock_text", "T+00:00.0")

        landed_text = "已着陆" if landed else ("在台待命" if not self._ignited and not engine_on else "飞行中")
        prop_frac = 0.0
        if prop_amount is not None and prop_cap is not None and prop_cap > 0.0:
            prop_frac = max(0.0, min(1.0, prop_amount / prop_cap))
        alt_display = None if alt_val is None else (0.0 if abs(alt_val) < 0.05 else alt_val)
        telemetry = {
            "altLabel": alt_note or "高度",
            "altValue": _fmt_num(alt_display, 1),
            "vsText": ("%+.1f" % vs) if vs is not None else "—",
            "vsPositive": bool(vs is not None and vs > 0.05),
            "landed": landed,
            "landedText": landed_text,
            "speedText": _fmt_num(speed, 1),
            "massText": _fmt_num(mass, 1),
            "propText": _fmt_kg(prop_amount) if prop_amount is not None else "—",
            "propCapText": _fmt_kg(prop_cap) if prop_cap is not None else "—",
            "propFrac": prop_frac,
            "thrustText": _fmt_force(thrust) if thrust is not None else "—",
            "twrText": _fmt_num(twr, 2),
            "flowText": _fmt_num(flow, 2),
            "engineOn": engine_on,
            "engineStateKind": eng_kind,
            "engineStateText": eng_text,
            "clockText": self._clock_text,
            "phaseLabel": label,
            "phaseKind": kind,
            "throttlePct": int(round(self._throttle * 100)),
            "throttle": round(self._throttle, 3),
            "stick": {"pitch": self._stick_pitch, "yaw": self._stick_yaw, "roll": self._stick_roll},
            "wrecked": bool(self._wrecked),
        }
        tele_changed = telemetry != self._telemetry
        if tele_changed:
            self._telemetry = telemetry
            self.telemetryChanged.emit()

        stages = self._stages_info
        cur_i = self._current_stage
        nxt_i = self._next_stage
        cur_stage = stages[cur_i] if cur_i is not None and 0 <= cur_i < len(stages) else None
        nxt_stage = stages[nxt_i] if nxt_i is not None and 0 <= nxt_i < len(stages) else None
        accel_txt = f"{self._accel_m_s2:,.2f} m/s²" if self._accel_m_s2 is not None else "—"
        att_tgt = d.get("attitude_target") if isinstance(d.get("attitude_target"), dict) else None
        att_err = _num(d.get("attitude_error_deg"))
        act = d.get("actuators") if isinstance(d.get("actuators"), dict) else {}
        g_pitch = _num(act.get("gimbal_pitch_deg"))
        g_yaw = _num(act.get("gimbal_yaw_deg"))
        sat_g = bool(act.get("gimbal_saturated", False))
        sat_r = bool(act.get("rcs_saturated", False))
        tgt_az = _num(att_tgt.get("azimuth_deg")) if att_tgt else None
        tgt_el = _num(att_tgt.get("elevation_deg")) if att_tgt else None
        tgt_roll = _num(att_tgt.get("roll_deg")) if att_tgt else None
        att_rows: List[Dict[str, Any]] = []
        att_note = ""
        if att_tgt is None:
            att_note = "飞控未启用 / 等待核心 attitude_target"
            att_rows = [
                {"label": "目标方位 / 仰角", "value": "—"},
                {"label": "姿态误差", "value": "—"},
                {"label": "摆管偏角", "value": "—"},
            ]
        else:
            engine_vis = list(self._last_engine_visuals.values())
            gdeg = max((v.nozzle_rotation_deg() for v in engine_vis), default=None)
            gsrc = engine_vis[0].source if engine_vis else "—"
            att_rows = [
                {"label": "目标方位 Az", "value": f"{_fmt_num(tgt_az, 1)}°"},
                {"label": "目标仰角 El", "value": f"{_fmt_num(tgt_el, 1)}°"},
                {"label": "目标滚转", "value": (f"{_fmt_num(tgt_roll, 1)}°" if tgt_roll is not None else "保持（Q/E 滚转）")},
                {"label": "姿态误差", "value": (f"{_fmt_num(att_err, 2)}°" if att_err is not None else "—"), "warn": bool(att_err is not None and att_err > 8.0)},
                {"label": "摆管 pitch / yaw", "value": (f"{_fmt_num(g_pitch, 2)}° / {_fmt_num(g_yaw, 2)}°" if (g_pitch is not None or g_yaw is not None) else "—"), "warn": bool(sat_g)},
                {"label": "喷管偏转", "value": (f"{gdeg:.2f}° · {gsrc}" if gdeg is not None else "—"), "warn": bool(sat_g)},
                {"label": "执行机构", "value": ("摆管饱和" if sat_g else "正常") + (" · RCS 饱和" if sat_r else ""), "warn": bool(sat_g or sat_r)},
            ]
            if att_err is not None and att_err > 8.0:
                att_note = "姿态误差偏大，飞控正在修正目标"
            if sat_g or sat_r:
                att_note = (att_note + " · " if att_note else "") + "执行机构饱和，控制权限受限"
            if not self._stage_plan_core:
                att_note = (att_note + " · " if att_note else "") + "核心未提供分级字段（旧核心/旧场景）"
        # ground state facts (only from core fields / events)
        tilt = _num(d.get("tilt_deg"))
        if tilt is None:
            tilt = _num(d.get("ground_tilt_deg"))
        gc = d.get("ground_contact")
        if isinstance(gc, dict):
            gc = gc.get("contact", True)
        contact_n = d.get("ground_contact_count")
        if not isinstance(contact_n, int):
            contact_n = None
        authority = d.get("control_authority")
        if authority is None and isinstance(control, dict):
            authority = control.get("control_authority")
        wreck_state = bool(self._wrecked or bool(d.get("crashed")) or bool(d.get("structure_failed")))
        ground_rows = [
            {"label": "接地状态", "value": ("已接地" if (landed or gc is True) else "空中 / 待发")},
            {"label": "接触点", "value": (str(contact_n) if contact_n is not None else "—")},
            {"label": "倾角", "value": (f"{tilt:.1f}°" + ("（侧躺）" if tilt >= 45.0 else "") if tilt is not None else "—")},
            {"label": "残骸 / 失能", "value": ("是" if wreck_state else "否"), "warn": wreck_state},
            {"label": "控制权限", "value": ("无控制权限（残骸）" if (authority is False or wreck_state) else ("有" if authority is True else "—")), "warn": bool(authority is False or wreck_state)},
        ]
        groups = [
            {
                "id": "fuel", "title": "燃料", "open": bool(self._flight_groups_open.get("fuel", True)),
                "rows": [
                    {"label": "推进剂余量", "value": (f"{_fmt_kg(prop_amount)} kg" if prop_amount is not None else "—"), "bar": prop_frac},
                    {"label": "装载容量", "value": (f"{_fmt_kg(prop_cap)} kg" if prop_cap is not None else "—")},
                    {"label": "质量流率", "value": (f"{_fmt_num(flow, 2)} kg/s" if flow is not None else "—")},
                    {"label": "整备质量", "value": (f"{_fmt_num(mass, 1)} kg" if mass is not None else "—")},
                ],
            },
            {
                "id": "speed", "title": "速度", "open": bool(self._flight_groups_open.get("speed", True)),
                "rows": [
                    {"label": "速度", "value": (f"{_fmt_num(speed, 1)} m/s" if speed is not None else "—")},
                    {"label": "垂向速度", "value": (f"{vs:+.2f} m/s" if vs is not None else "—")},
                    {"label": "加速度", "value": accel_txt},
                    {"label": "高度", "value": (f"{_fmt_num(alt_val, 1)} m（{alt_note}）" if alt_val is not None else "—")},
                ],
            },
            {
                "id": "performance", "title": "推进性能", "open": bool(self._flight_groups_open.get("performance", True)),
                "rows": [
                    {"label": "推力", "value": (_fmt_force(thrust) if thrust is not None else "—")},
                    {"label": "推重比", "value": _fmt_num(twr, 2)},
                    {"label": "节流阀", "value": f"{int(round(self._throttle * 100))}%"},
                    {"label": "发动机", "value": eng_text},
                ],
            },
            {"id": "attitude", "title": "姿态与飞控", "open": bool(self._flight_groups_open.get("attitude", True)), "rows": att_rows, "note": att_note},
            {
                "id": "aero", "title": "气动 / 环境", "open": bool(self._flight_groups_open.get("aero", False)),
                "rows": [
                    {"label": "动压", "value": (f"{_fmt_num(dyn_p, 0)} Pa" if dyn_p is not None else "—")},
                    {"label": "环境压强", "value": (f"{_fmt_num(ambient, 0)} Pa" if ambient is not None else "—")},
                ],
            },
            {"id": "ground", "title": "地面 / 着陆", "open": bool(self._flight_groups_open.get("ground", True)), "rows": ground_rows},
        ]
        # stage info (dry weight display when a stage has no propellant)
        def _stage_mass_line(a: Dict[str, Any], key: str) -> str:
            if not a:
                return "—"
            prop = _num(a.get("propellant_kg"))
            if key == "mass":
                if prop is None or prop <= 1e-6:
                    dry = _num(a.get("dry_mass_kg"))
                    return f"{_fmt_kg(dry)} kg（干重 · 无推进剂）" if dry is not None else "无推进剂"
                return f"{_fmt_kg(a.get('wet_mass_kg'))} kg 湿重"
            return ""

        flight_data = [
            {"id": "stage", "title": "当前 / 下一级", "rows": [
                {"label": "当前级", "value": (f"{cur_stage['name']} · {_stage_mass_line(cur_stage, 'mass')}" if cur_stage else "—")},
                {"label": "下一级", "value": (f"{nxt_stage['name']} · {_stage_mass_line(nxt_stage, 'mass')}" if nxt_stage else ("全部完成" if self._stage_completed else "—"))},
                {"label": "湿重 / 干重", "value": (f"{self._summary.get('massText', '—')} / {self._summary.get('dryText', '—')} kg")},
            ]},
        ] + groups

        if force or flight_data != self._flight_data:
            self._flight_data = flight_data
            self.flightDataChanged.emit()
        if phase_changed or force:
            self._refresh_stage_ui()
            self.stateChanged.emit()

    @Slot()
    def toggleWarnings(self) -> None:
        self._warnings_expanded = not self._warnings_expanded
        self.eventsChanged.emit()

    @Slot(str)
    def toggleGroup(self, group_id: str) -> None:
        self._flight_groups_open[group_id] = not bool(self._flight_groups_open.get(group_id, False))
        self._flight_data = []
        self._refresh_flight_ui(force=True)

    # ================================================================== actions
    @Slot()
    def triggerStageAction(self) -> None:
        drv = self._driver
        if drv is None or not self._stage_state.get("canActivate", False):
            if self._stage_state.get("completed"):
                self.toastPosted.emit("info", "分级计划已完成")
            elif not self._engine_online:
                self.toastPosted.emit("warning", "核心尚未就绪")
            return
        drv.queue_stage_activate()
        self._stage_pending = True
        self._stage_pending_until = time.monotonic() + 2.5
        self._refresh_stage_ui()

    @Slot(float)
    def setThrottle(self, value: float) -> None:
        drv = self._driver
        if drv is None or not self._get_throttle_enabled():
            return
        v = max(0.0, min(1.0, float(value)))
        if abs(v - self._throttle) > 1e-6:
            self._throttle = v
            drv.set_throttle(v)
            self.stateChanged.emit()

    @Slot()
    def togglePause(self) -> None:
        self._user_paused = not self._user_paused
        drv = self._driver
        if drv is not None:
            try:
                drv.set_paused(bool(self._user_paused))
            except Exception:
                pass
        self._ui_dirty = True
        self.stateChanged.emit()

    @Slot(float)
    def setTimeScale(self, value: float) -> None:
        v = float(value)
        if v <= 0.0:
            return
        if abs(v - self._time_scale) > 1e-9:
            self._time_scale = v
            drv = self._driver
            if drv is not None:
                try:
                    drv.set_time_scale(v)
                except Exception:
                    pass
            self.stateChanged.emit()

    @Slot()
    def resetView(self) -> None:
        if self._scene is not None:
            self._scene.reset_view(snap=False)
        self.stateChanged.emit()

    @Slot()
    def requestResetFlight(self) -> None:
        now = time.monotonic()
        if self._reset_armed and now <= self._reset_armed_until:
            self._reset_armed = False
            self.doResetFlight()
            return
        self._reset_armed = True
        self._reset_armed_until = now + RESET_CONFIRM_WINDOW_S
        self.toastPosted.emit("warning", "再按一次 R 确认重置飞行（2 秒内有效）")
        self.stateChanged.emit()

    @Slot()
    def doResetFlight(self) -> bool:
        drv = self._driver
        if drv is None:
            return False
        try:
            drv.request_reset()
        except Exception as exc:
            self.toastPosted.emit("error", f"重置失败：{exc}")
            return False
        self._reset_armed = False
        self._user_paused = False
        self.toastPosted.emit("info", "已请求核心重置飞行")
        self.stateChanged.emit()
        return True

    @Slot()
    def openSettings(self) -> None:
        self._settings_open = True
        self._rebind_action = ""
        self._rebind_msg = ""
        self.input_state.clear()
        self._down_map.clear()
        self.settingsChanged.emit()
        self.viewChanged.emit()

    @Slot()
    def closeSettings(self) -> None:
        self._settings_open = False
        self._rebind_action = ""
        self.input_state.clear()
        self._down_map.clear()
        self.settingsChanged.emit()
        self.viewChanged.emit()

    @Slot(str)
    def beginRebind(self, action: str) -> None:
        if action not in self.input_map.rebindable:
            return
        self._rebind_action = action
        self._rebind_msg = f"正在为「{self.input_map.labels.get(action, action)}」捕获按键…"
        self.settingsChanged.emit()

    @Slot()
    def cancelRebind(self) -> None:
        self._rebind_action = ""
        self._rebind_msg = "已取消改键"
        self.settingsChanged.emit()

    @Slot()
    def resetBindings(self) -> None:
        self.settings.reset_bindings()
        self._rebind_action = ""
        self._rebind_msg = "已恢复默认键位"
        self.settingsChanged.emit()
        self.toastPosted.emit("info", "已恢复默认键位")

    @Slot()
    def toggleRings(self) -> None:
        self.settings.set_option("rings_visible", not bool(self.settings.option("rings_visible")))
        self.settings.save()
        self.settingsChanged.emit()
        self.stateChanged.emit()

    @Slot()
    def toggleHelp(self) -> None:
        self._help_open = not self._help_open
        if self._help_open:
            self.input_state.clear()
            self._down_map.clear()
        self.viewChanged.emit()

    @Slot()
    def closeHelp(self) -> None:
        if self._help_open:
            self._help_open = False
            self.viewChanged.emit()

    @Slot()
    def handleEscape(self) -> None:
        if self._settings_open:
            self.closeSettings()
        elif self._help_open:
            self.closeHelp()
        elif self._selected_uid >= 0:
            self.clearSelection()

    @Slot()
    def togglePanels(self) -> None:
        if self._panels_visible:
            self._saved_panel_visibility = [bool(self.layout_store.state(pid).get("visible", True)) for pid, _ in FLIGHT_PANELS]
            for pid, _ in FLIGHT_PANELS:
                self.layout_store.set(pid, {"visible": False})
            self._panels_visible = False
        else:
            for i, (pid, _) in enumerate(FLIGHT_PANELS):
                vis = self._saved_panel_visibility[i] if i < len(self._saved_panel_visibility) else True
                self.layout_store.set(pid, {"visible": vis})
            self._panels_visible = True
        self.layout_store.save()
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    @Slot(str)
    def togglePanel(self, pid: str) -> None:
        if pid not in [p for p, _ in FLIGHT_PANELS]:
            return
        cur = bool(self.layout_store.state(pid).get("visible", True))
        self.layout_store.set(pid, {"visible": not cur})
        self.layout_store.save()
        self._panels_visible = any(bool(self.layout_store.state(p).get("visible", True)) for p, _ in FLIGHT_PANELS)
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    @Slot()
    def showAllPanels(self) -> None:
        for pid, _ in FLIGHT_PANELS:
            self.layout_store.set(pid, {"visible": True})
        self.layout_store.save()
        self._panels_visible = True
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    @Slot()
    def resetPanelsLayout(self) -> None:
        self.layout_store.reset()
        self.layout_store.save()
        self._panels_visible = True
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    # ================================================================== introspection (tests / evidence)
    def diagnostics(self) -> Dict[str, Any]:
        cam = self._scene.camera_info() if self._scene is not None else {}
        return {
            "app": "flight",
            "doc": self._doc_label,
            "phase": self._phase_label,
            "clock": self._clock_text,
            "camera": cam,
            "gizmo": {
                "az": self._gizmo.az_deg,
                "el": self._gizmo.el_deg,
                "heading": list(self._gizmo.heading),
                "blue_normal": list(self._gizmo.blue_normal),
                "visible": self._gizmo.visible,
            },
            "engines": [v.to_dict() for v in self._last_engine_visuals.values()],
            "plumes": [
                {"uid": p.get("uid"), "pos": p.get("pos"), "rot": p.get("rot"), "shapes": len(p.get("shapes", []))}
                for p in self._last_plume_dicts
            ],
            "events": list(self._events_list[-12:]),
            "panels": {pid: self.layout_store.state(pid) for pid, _ in FLIGHT_PANELS},
            "frames": self._scene.frame_count if self._scene is not None else 0,
            "fps": round(self._scene.fps_current(1.0), 2) if self._scene is not None else 0.0,
        }