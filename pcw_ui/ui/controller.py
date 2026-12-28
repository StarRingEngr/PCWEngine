"""UiController — the QML-facing view-model for PCWEngine's HUD.

This is the only place where the engine clock (``EngineDriver``), the package model
(``CraftPackage`` / ``CraftDocument``), the procedural render scene (``QtSceneView``) and
pointer/keyboard input meet.  QML never talks to the engine or parses files directly: it
binds to the read-only properties below and calls the ``@Slot`` actions.

Identity rule: every selectable thing is a part instance addressed by ``uid``.
"""

from __future__ import annotations

import copy
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Qt, QUrl, Signal, Slot

from ..engine.driver import EngineDriver
from ..engine.types import EngineFrame
from ..model import visual
from ..model.catalog import PartCatalog
from ..model.package import CraftDocument, CraftPackage, PackageError, default_package_path, pcwformats_status
from ..render import coordinates as co
from ..render.qt_scene import QtSceneView, layout_metrics
from ..render.scene import RenderFrame, SceneDescription
from ..render.scene_builder import build_scene_description

SOURCE_NAME = "human:pcw_ui"
G0 = 9.80665
TIME_SCALE_OPTIONS = [
    {"label": "0.5×", "value": 0.5},
    {"label": "1×", "value": 1.0},
    {"label": "2×", "value": 2.0},
]

EVENT_ZH: Dict[str, str] = {
    "EngineIgnition": "发动机点火",
    "EngineCutoff": "发动机关机",
    "PropellantDepleted": "推进剂耗尽",
    "Liftoff": "火箭离台，开始上升",
    "Landed": "着陆（稳定接触地面）",
    "GroundContact": "接触发射台 / 地面",
    "GroundImpact": "落地冲击",
    "PropulsionNotDefined": "推进模型未定义",
    "FrameSwitch": "参考系切换",
    "LocalRebase": "局部坐标原点重置",
    "SpeedClamped": "速度触及相对论上限",
    "StructuralFailure": "结构失效 / 解体",
    "JointBroken": "连接结构断裂",
    "Overheat": "热过载",
}

EVENT_STYLE: Dict[str, Tuple[str, str]] = {
    # kind -> (color token name, icon name)
    "EngineIgnition": ("prop", "flame"),
    "EngineCutoff": ("warning", "power"),
    "PropellantDepleted": ("danger", "drop"),
    "Liftoff": ("accent", "bolt"),
    "Landed": ("success", "check"),
    "GroundContact": ("accent", "bolt"),
    "GroundImpact": ("danger", "warning"),
    "StructuralFailure": ("danger", "warning"),
    "JointBroken": ("danger", "warning"),
    "Overheat": ("warning", "warning"),
    "PropulsionNotDefined": ("warning", "info"),
    "FrameSwitch": ("textSecondary", "orbit"),
    "LocalRebase": ("textSecondary", "orbit"),
    "SpeedClamped": ("warning", "speed"),
}
TOKEN_COLORS: Dict[str, str] = {
    "prop": "#FF9A3D",
    "warning": "#FFB547",
    "danger": "#FF6B5E",
    "accent": "#7CC0FF",
    "success": "#41D19A",
    "textSecondary": "#9FB3CC",
    "textTertiary": "#6F86A3",
}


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
    raise FileNotFoundError(
        "未找到 pcw-headless，请先执行：cargo build --release -p pcw-headless（或使用 scripts/run_ui.ps1）"
    )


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
        except (TypeError, ValueError):
            return None
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return (float(value[0]), float(value[1]), float(value[2]))
        except (TypeError, ValueError):
            return None
    return None


def _state_entity(state: Any) -> Dict[str, Any]:
    if not isinstance(state, dict):
        return {}
    ents = state.get("entities")
    if isinstance(ents, list) and ents and isinstance(ents[0], dict):
        return ents[0]
    return state


def _assembly_parts(state: Any) -> List[Dict[str, Any]]:
    ent = _state_entity(state)
    asm = ent.get("assembly")
    if not isinstance(asm, dict):
        return []
    parts = asm.get("parts")
    if isinstance(parts, list):
        return [p for p in parts if isinstance(p, dict)]
    return []


def _prop_summary(source: Any) -> Tuple[Optional[float], Optional[float]]:
    """Return (amount, capacity) of propellant from a resources dict."""
    if not isinstance(source, dict):
        return (None, None)
    res = source.get("resources") if "resources" in source else source
    if not isinstance(res, dict):
        return (None, None)
    prop = res.get("propellant")
    if not isinstance(prop, dict):
        return (None, None)
    amount = _num(prop.get("amount"))
    cap = _num(prop.get("capacity"))
    if amount is None:
        fill = _num(prop.get("fill"))
        if cap is not None and fill is not None:
            amount = cap * fill
    return (amount, cap)


class _ScenarioSource:
    """Adapter handed to EngineDriver: serializes a package scenario with commands cleared."""

    def __init__(self, scenario: Dict[str, Any], dt_core: float) -> None:
        self._scenario = scenario
        self.dt_core = float(dt_core)

    def to_scenario_json(self) -> str:
        out = copy.deepcopy(self._scenario)
        out["commands"] = []
        return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def _scenario_dt_core(scenario: Dict[str, Any]) -> float:
    for key in ("dt_core",):
        v = _num(scenario.get(key))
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


# ====================================================================== controller
class UiController(QObject):
    docChanged = Signal()
    stateChanged = Signal()
    partsChanged = Signal()
    summaryChanged = Signal()
    telemetryChanged = Signal()
    eventsChanged = Signal()
    viewChanged = Signal()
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
        title: str = "PCWEngine — 载具工作台",
    ) -> None:
        super().__init__()
        self.repo_root = repo_root()
        self._width = int(width)
        self._height = int(height)
        self._exe_override = exe_path

        # ---------------- cached QML properties (must exist before QML loads) -------------
        self._doc_label = "PCWEngine"
        self._doc_source_chip = "载具"
        self._doc_spec_line = "等待载具包…"
        self._phase_kind = "standby"
        self._phase_label = "待机待发"
        self._clock_text = "T+00:00.0"
        self._paused = False
        self._time_scale = 1.0
        self._in_flight = False
        self._throttle = 0.0
        self._primary_action: Dict[str, Any] = {"text": "点火发射", "icon": "flame", "kind": "prop", "keyHint": "Space", "enabled": False}
        self._dock_hint_visible = False
        self._parts_list: List[Dict[str, Any]] = []
        self._selected_uid = -1
        self._hover_uid = -1
        self._hover_title = ""
        self._selected_detail: Dict[str, Any] = {"valid": False}
        self._summary: Dict[str, Any] = {
            "massText": "—", "massUnit": "kg", "propText": "—", "propUnit": "kg", "twrText": "—",
            "thrustText": "—", "engineText": "—", "factsLine": "等待核心数据…",
        }
        self._telemetry: Dict[str, Any] = {
            "altValue": "—", "altSourceNote": "", "vsText": "—", "vsPositive": False,
            "landed": False, "landedText": "待命", "speedText": "—", "massText": "—",
            "propText": "—", "propNote": "", "propFrac": 0.0, "thrustText": "—", "twrText": "—",
            "flowText": "—", "engineOn": False, "engineStateKind": "off", "engineStateText": "关机",
        }
        self._events_list: List[Dict[str, Any]] = []
        self._inspector_tab = 0
        self._warnings: List[str] = []
        self._warnings_expanded = False
        self._help_open = False
        self._drag_active = False
        self._busy = False
        self._busy_text = ""
        self._load_error = ""
        self._last_failed_path: Optional[Path] = None
        self._fps_text = "FPS —"
        self._fps_value = 0.0
        self._external_available = bool(pcwformats_status().get("available", False))

        # ---------------- engine / document / scene state ---------------------------------
        self.startup_error: Optional[str] = None
        self._driver: Optional[EngineDriver] = None
        self._document: Optional[CraftDocument] = None
        self._catalog: Optional[PartCatalog] = None
        self._analysis: Optional[Dict[str, Any]] = None
        self._frame_math: Optional[co.LaunchSiteFrame] = None
        self._scene: Optional[QtSceneView] = None
        self._latest_frame: Optional[EngineFrame] = None
        self._frame_generation: Optional[int] = None
        self._current_path: Optional[Path] = None
        self._engine_online = False
        self._engine_max_thrust = 60000.0
        self._engine_on = False
        self._ignited = False
        self._max_clearance_seen = 0.0
        self._pose: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float, float], float, bool, float]] = None
        self._follow_enabled = True
        self._shake_enabled = True
        self._warned_errors: set[str] = set()
        self._awaiting_reset_gen: Optional[int] = None
        self._pending_driver: Any = None
        self._fps_last_mono = 0.0
        self._timer_last_mono = time.monotonic()
        self._last_telemetry_sig: Optional[str] = None
        self._last_state_sig: Optional[str] = None

        self._frameArrived.connect(self._on_frame_ui, Qt.ConnectionType.QueuedConnection)
        self._errorArrived.connect(self._on_error_ui, Qt.ConnectionType.QueuedConnection)

        # ---------------- view (QML) -----------------------------------------------------
        self._scene = QtSceneView(self, width=self._width, height=self._height, title=title)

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
    def _get_doc_source_chip(self) -> str: return self._doc_source_chip
    def _get_doc_spec_line(self) -> str: return self._doc_spec_line
    docLabel = Property(str, _get_doc_label, notify=docChanged)
    docSourceChip = Property(str, _get_doc_source_chip, notify=docChanged)
    docSpecLine = Property(str, _get_doc_spec_line, notify=docChanged)

    def _get_phase_kind(self) -> str: return self._phase_kind
    def _get_phase_label(self) -> str: return self._phase_label
    def _get_clock_text(self) -> str: return self._clock_text
    def _get_paused(self) -> bool: return self._paused
    def _get_time_scale(self) -> float: return self._time_scale
    def _get_time_scale_options(self) -> List[Dict[str, Any]]: return [dict(o) for o in TIME_SCALE_OPTIONS]
    def _get_in_flight(self) -> bool: return self._in_flight
    def _get_throttle(self) -> float: return self._throttle
    def _get_throttle_enabled(self) -> bool:
        return self._driver is not None and not bool(self._load_error)
    def _get_primary_action(self) -> Dict[str, Any]: return dict(self._primary_action)
    def _get_dock_hint_visible(self) -> bool: return self._dock_hint_visible
    phaseKind = Property(str, _get_phase_kind, notify=stateChanged)
    phaseLabel = Property(str, _get_phase_label, notify=stateChanged)
    clockText = Property(str, _get_clock_text, notify=stateChanged)
    paused = Property(bool, _get_paused, notify=stateChanged)
    timeScale = Property(float, _get_time_scale, notify=stateChanged)
    timeScaleOptions = Property("QVariantList", _get_time_scale_options, notify=stateChanged)
    inFlight = Property(bool, _get_in_flight, notify=stateChanged)
    throttle = Property(float, _get_throttle, notify=stateChanged)
    throttleEnabled = Property(bool, _get_throttle_enabled, notify=stateChanged)
    primaryAction = Property("QVariantMap", _get_primary_action, notify=stateChanged)
    dockHintVisible = Property(bool, _get_dock_hint_visible, notify=stateChanged)

    def _get_parts_list(self) -> List[Dict[str, Any]]: return self._parts_list
    def _get_selected_uid(self) -> int: return self._selected_uid
    def _get_selected_detail(self) -> Dict[str, Any]: return self._selected_detail
    def _get_hover_title(self) -> str: return self._hover_title
    partsList = Property("QVariantList", _get_parts_list, notify=partsChanged)
    selectedUid = Property(int, _get_selected_uid, notify=partsChanged)
    selectedDetail = Property("QVariantMap", _get_selected_detail, notify=partsChanged)
    hoverTitle = Property(str, _get_hover_title, notify=partsChanged)

    def _get_summary(self) -> Dict[str, Any]: return self._summary
    summary = Property("QVariantMap", _get_summary, notify=summaryChanged)

    def _get_telemetry(self) -> Dict[str, Any]: return self._telemetry
    telemetry = Property("QVariantMap", _get_telemetry, notify=telemetryChanged)

    def _get_events_list(self) -> List[Dict[str, Any]]: return self._events_list
    def _get_inspector_tab(self) -> int: return self._inspector_tab
    def _get_warnings(self) -> List[str]: return self._warnings
    def _get_warnings_expanded(self) -> bool: return self._warnings_expanded
    eventsList = Property("QVariantList", _get_events_list, notify=eventsChanged)
    inspectorTab = Property(int, _get_inspector_tab, notify=eventsChanged)
    warnings = Property("QVariantList", _get_warnings, notify=eventsChanged)
    warningsExpanded = Property(bool, _get_warnings_expanded, notify=eventsChanged)

    def _get_help_open(self) -> bool: return self._help_open
    def _get_external_available(self) -> bool: return self._external_available
    def _get_busy(self) -> bool: return self._busy
    def _get_busy_text(self) -> str: return self._busy_text
    def _get_load_error(self) -> str: return self._load_error
    def _get_drag_active(self) -> bool: return self._drag_active
    def _get_follow_enabled(self) -> bool: return self._follow_enabled
    def _get_shake_enabled(self) -> bool: return self._shake_enabled
    def _get_fps_text(self) -> str: return self._fps_text
    def _get_fps_value(self) -> float: return self._fps_value
    helpOpen = Property(bool, _get_help_open, notify=viewChanged)
    externalAvailable = Property(bool, _get_external_available, notify=viewChanged)
    busy = Property(bool, _get_busy, notify=viewChanged)
    busyText = Property(str, _get_busy_text, notify=viewChanged)
    loadError = Property(str, _get_load_error, notify=viewChanged)
    dragActive = Property(bool, _get_drag_active, notify=viewChanged)
    followEnabled = Property(bool, _get_follow_enabled, notify=viewChanged)
    shakeEnabled = Property(bool, _get_shake_enabled, notify=viewChanged)
    fpsText = Property(str, _get_fps_text, notify=viewChanged)
    fpsValue = Property(float, _get_fps_value, notify=viewChanged)

    # ================================================================== read-only accessors
    @property
    def scene(self) -> Optional[QtSceneView]:
        return self._scene

    @property
    def document(self) -> Optional[CraftDocument]:
        return self._document

    @property
    def catalog(self) -> Optional[PartCatalog]:
        return self._catalog

    @property
    def latest_frame(self) -> Optional[EngineFrame]:
        return self._latest_frame

    @property
    def engine_online(self) -> bool:
        return self._engine_online

    @property
    def selected_uid(self) -> int:
        return self._selected_uid

    @property
    def current_path(self) -> Optional[Path]:
        return self._current_path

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

    def hud_snapshot(self) -> Dict[str, Any]:
        """Everything the HUD currently shows (used by smoke / evidence / reports)."""
        return {
            "docLabel": self._doc_label,
            "docSourceChip": self._doc_source_chip,
            "docSpecLine": self._doc_spec_line,
            "phaseKind": self._phase_kind,
            "phaseLabel": self._phase_label,
            "clockText": self._clock_text,
            "paused": self._paused,
            "timeScale": self._time_scale,
            "inFlight": self._in_flight,
            "throttle": self._throttle,
            "primaryAction": dict(self._primary_action),
            "partsTotal": len(self._parts_list),
            "selectedUid": self._selected_uid,
            "selectedTitle": self._selected_detail.get("title", ""),
            "summary": dict(self._summary),
            "telemetry": dict(self._telemetry),
            "events": [e.get("message", "") for e in self._events_list[-12:]],
            "fpsText": self._fps_text,
            "warnings": list(self._warnings),
            "loadError": self._load_error,
        }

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
        if self._last_failed_path is not None:
            self.load_package_path(self._last_failed_path)
        else:
            self.openDefault()

    def load_package_path(self, path: str | Path, *, initial: bool = False, announce: bool = True) -> bool:
        """Validate *package* first, spawn a fresh engine, then swap atomically."""
        p = Path(path)
        if not p.is_absolute():
            p = (self.repo_root / p).resolve()
        try:
            pkg = CraftPackage.from_file(p)
        except PackageError as exc:
            self._fail_load(p, str(exc), toast=not initial)
            return False
        except Exception as exc:  # defensive: never crash the HUD on a bad file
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

            # -------- success: swap driver and rebuild document-derived state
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
            self._generation_seen = None
            self._awaiting_reset_gen = None
            self._reset_runtime_state()
            self._analysis = self._query_craft_analysis()
            self._engine_max_thrust = self._compute_max_thrust()
            self._build_document_payload()
            self._refresh_summary()
            self._refresh_doc_header()
            self._build_scene()
            self._apply_idle_pose()
            self.viewChanged.emit()
            self.summaryChanged.emit()
            self.partsChanged.emit()
            self.docChanged.emit()
            self.eventsChanged.emit()
            self.stateChanged.emit()
            self._set_busy(False)
            if announce:
                if self._document.source_kind != "native" and "jno" in self._document.source_kind.lower():
                    self.toastPosted.emit("info", "外部导入 · 临时桥接：只读载入，不会回写原文件")
                elif self._document.source_kind == "native":
                    self.toastPosted.emit("success", f"已载入原生载具包「{self._doc_label}」")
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
        self._time_scale = 1.0
        self._throttle = 0.0
        self._selected_uid = -1
        self._hover_uid = -1
        self._hover_title = ""
        self._inspector_tab = 0
        self._warnings_expanded = False
        self._events_list = []
        self._phase_kind = "standby"
        self._phase_label = "待机待发"
        self._clock_text = "T+00:00.0"
        self._in_flight = False
        self._primary_action = {"text": "点火发射", "icon": "flame", "kind": "prop", "keyHint": "Space", "enabled": False}
        self._dock_hint_visible = False
        self._selected_detail = {"valid": False}
        self._pose = None
        self._last_telemetry_sig = None
        self._last_state_sig = None
        self._telemetry = dict(self._telemetry)
        self._telemetry.update({
            "altValue": "—", "altSourceNote": "", "vsText": "—", "vsPositive": False,
            "landed": False, "landedText": "待命", "speedText": "—", "massText": "—",
            "propText": "—", "propNote": "", "propFrac": 0.0, "thrustText": "—", "twrText": "—",
            "flowText": "—", "engineOn": False, "engineStateKind": "off", "engineStateText": "关机",
        })
        self.telemetryChanged.emit()

    def _query_craft_analysis(self) -> Optional[Dict[str, Any]]:
        drv = self._driver
        conn = getattr(drv, "_conn", None) if drv is not None else None
        if conn is None:
            return None
        try:
            items = conn.batch(
                [{"op": "query", "query": {"query": "craft_analysis", "entity": 1}}],
                source=SOURCE_NAME,
            )
        except Exception:
            return None
        if not isinstance(items, list) or not items:
            return None
        item = items[0]
        if not isinstance(item, dict) or not item.get("ok"):
            return None
        res = item.get("result")
        if isinstance(res, dict) and _num(res.get("wet_mass_kg")) is not None:
            return res
        return None

    def _compute_max_thrust(self) -> float:
        doc = self._document
        cat = self._catalog
        if doc is None or cat is None:
            return 60000.0
        total = 0.0
        for p in doc.parts:
            pd = cat.get(p.def_id)
            if pd.engine is not None and pd.engine.thrust_vac > 0.0:
                total += float(pd.engine.thrust_vac)
        if total <= 0.0 and self._analysis is not None:
            v = _num(self._analysis.get("total_thrust_vac_n"))
            if v is not None and v > 0.0:
                total = v
        return total if total > 0.0 else 60000.0

    # ------------------------------------------------------------------ document payloads
    def _build_document_payload(self) -> None:
        doc = self._document
        cat = self._catalog
        assert doc is not None and cat is not None
        items: List[Dict[str, Any]] = []
        labels: Dict[int, Tuple[str, str, str]] = {}
        for part in sorted(doc.parts, key=lambda p: p.uid):
            pd = cat.get(part.def_id)
            title = visual.def_display_name(part.def_id, part.name)
            role_zh = visual.role_label(part.role)
            dry = _num(pd.dry_mass)
            mass_text = f"{dry:,.0f} kg" if dry is not None and dry > 0 else "—"
            sub_parts = [f"#{part.uid}", role_zh]
            if not part.render:
                sub_parts.append("不渲染")
            items.append({
                "uid": int(part.uid),
                "title": title,
                "sub": " · ".join(sub_parts),
                "massText": mass_text,
                "role": part.role,
                "icon": visual.role_icon(part.role),
                "color": visual.role_color(part.role),
                "crew": part.role == "crew",
            })
            label_sub = f"{mass_text}" if mass_text != "—" else role_zh
            labels[int(part.uid)] = (title, label_sub, visual.role_color(part.role))
        self._parts_list = items
        self._warnings = list(doc.warnings)
        self._warnings_expanded = False
        if self._scene is not None:
            self._scene.set_part_labels(labels)
        self._refresh_selected_detail()

    def _refresh_summary(self) -> None:
        doc = self._document
        cat = self._catalog
        if doc is None or cat is None:
            return
        a = self._analysis
        source_note = ""
        if a is not None:
            wet = _num(a.get("wet_mass_kg"))
            dry = _num(a.get("dry_mass_kg"))
            prop = _num(a.get("propellant_kg"))
            thrust = _num(a.get("total_thrust_vac_n"))
            twr = _num(a.get("twr_sea_level"))
            dv = _num(a.get("delta_v_vac_m_s"))
            engines = _num(a.get("engine_count"))
            isp = _num(a.get("isp_vac_s"))
            prop_cap = _num(a.get("propellant_capacity_kg"))
            source_note = "核心 craft_analysis"
        else:
            # Graceful fallback for cores that do not implement craft_analysis yet.
            wet = dry = prop = 0.0
            thrust = 0.0
            engines = 0
            prop_cap = 0.0
            isp = None
            for part in doc.parts:
                pd = cat.get(part.def_id)
                wet += pd.wet_mass(part.fill)
                dry += float(pd.dry_mass)
                amt, cap = _prop_summary({"propellant": pd.resources.get("propellant")}) if "propellant" in pd.resources else (None, None)
                if pd.resources.get("propellant") is not None:
                    prop += float(pd.resources["propellant"].capacity) * part.fill * float(pd.resources["propellant"].density)
                    prop_cap += float(pd.resources["propellant"].capacity) * float(pd.resources["propellant"].density)
                if pd.engine is not None:
                    engines += 1
                    thrust += float(pd.engine.thrust_vac)
            twr = (thrust / (wet * G0)) if wet > 0.0 else None
            dv = None
            source_note = "本地估算（核心未提供 craft_analysis）"
        self._summary = {
            "massText": _fmt_kg(wet),
            "massUnit": "kg",
            "propText": _fmt_kg(prop),
            "propUnit": "kg",
            "twrText": _fmt_num(twr, 2),
            "thrustText": _fmt_force(thrust),
            "engineText": f"{int(engines)} 台" if engines is not None else "—",
            "factsLine": f"Δv 真空 {_fmt_num(dv, 0)} m/s · 干重 {_fmt_kg(dry)} kg",
            "sourceNote": source_note,
            "wetMass": wet, "dryMass": dry, "propellant": prop, "propCapacity": prop_cap,
            "twr": twr, "thrust": thrust, "isp": isp, "deltaV": dv,
        }
        self._refresh_selected_detail()
        self.summaryChanged.emit()

    def _refresh_doc_header(self) -> None:
        doc = self._document
        if doc is None:
            return
        self._doc_label = doc.label or doc.name or "未命名载具"
        self._doc_source_chip = doc.source_label or "载具"
        s = self._summary
        stage_txt = f" · {len(doc.stages)} 级" if doc.stages else ""
        self._doc_spec_line = f"{doc.format} · {len(doc.parts)} 件{stage_txt} · 湿重 {s.get('massText', '—')} kg"
        if self._scene is not None:
            self._scene.view.setTitle(f"PCWEngine — {self._doc_label}")

    def _refresh_selected_detail(self) -> None:
        doc = self._document
        cat = self._catalog
        uid = self._selected_uid
        part = doc.part_by_uid(uid) if (doc is not None and uid >= 0) else None
        if doc is None or cat is None or part is None:
            self._selected_detail = {"valid": False}
            self._hover_title = ""
            return
        pd = cat.get(part.def_id)
        title = visual.def_display_name(part.def_id, part.name)
        color = visual.role_color(part.role)
        rows: List[Dict[str, Any]] = []
        rows.append({"label": "实例编号", "value": f"#{part.uid}", "numeric": False})
        rows.append({"label": "类别", "value": f"{visual.category_label(part.category)}（{part.category or 'unknown'}）", "numeric": False})
        dry = _num(pd.dry_mass)
        rows.append({"label": "干质量", "value": _fmt_kg(dry) if dry is not None else "—", "unit": "kg"})
        wet = pd.wet_mass(part.fill)
        rows.append({"label": "装载质量（fill %d%%）" % int(round(part.fill * 100.0)), "value": _fmt_kg(wet), "unit": "kg", "highlight": True, "highlightColor": "#7CC0FF"})

        # live propellant for tank / capsule resources
        live_parts = _assembly_parts(self._latest_frame.state) if self._latest_frame is not None else []
        live_res: Dict[str, Any] = {}
        if 0 <= part.uid < len(live_parts):
            lr = live_parts[part.uid].get("resources")
            if isinstance(lr, dict):
                live_res = lr
        prop_cap = float(pd.resources["propellant"].capacity) if "propellant" in pd.resources else 0.0
        if prop_cap > 0.0 or "propellant" in live_res:
            amount = None
            cap = prop_cap * part.fill if prop_cap > 0.0 else 0.0
            lr = live_res.get("propellant")
            if isinstance(lr, dict):
                amount = _num(lr.get("amount"))
                c = _num(lr.get("capacity"))
                if c is not None and c > 0.0:
                    cap = c
            if amount is None:
                amount = cap
            frac = (amount / cap) if cap > 0.0 else 0.0
            rows.append({"label": "推进剂余量", "value": _fmt_kg(amount), "unit": "/ " + _fmt_kg(cap) + " kg", "bar": frac, "barColor": "#4DA3FF", "highlight": True, "highlightColor": "#7CC0FF"})
            rows.append({"label": "推进剂容量", "value": _fmt_kg(cap), "unit": "kg"})
        if pd.engine is not None:
            eng = pd.engine
            rows.append({"label": "真空推力", "value": _fmt_num(eng.thrust_vac / 1000.0, 1), "unit": "kN"})
            rows.append({"label": "比冲 Isp", "value": _fmt_num(eng.isp_vac, 1), "unit": "s"})
            rows.append({"label": "推进剂类型", "value": eng.propellant or "—", "numeric": False})
        if part.role == "crew" or part.crew:
            rows.append({"label": "乘员数量", "value": str(max(1, int(part.crew))), "unit": "人"})
        rows.append({"label": "装配阶段", "value": str(part.stage), "numeric": False})
        if part.parent is not None:
            rows.append({"label": "父级部件", "value": f"#{part.parent}", "numeric": False})

        note = ""
        if part.role == "crew" or not part.render:
            note = "该部件不参与 3D 渲染（render=false），但仍参与质量 / 逻辑计算，可通过列表与 3D 拾取以外的入口选中查看。"
        elif part.role == "tank":
            note = "推进剂余量随飞行实时更新（来自核心状态快照）。"
        elif pd.engine is not None:
            note = "推力与比冲为真空额定值；实际推力随节流阀与推进剂余量变化。"
        elif part.role == "command":
            note = "指令舱通常位于堆叠顶部，负责控制与乘员搭载。"

        self._selected_detail = {
            "valid": True,
            "uid": part.uid,
            "title": title,
            "defId": part.def_id,
            "roleLabel": visual.role_label(part.role),
            "color": color,
            "icon": visual.role_icon(part.role),
            "rows": rows,
            "note": note,
            "sourceText": (doc.source_line + (" · 只读桥接" if doc.source_kind == "jno-xml" else "")) if doc.source_line else "",
        }

    # ------------------------------------------------------------------ scene
    def _build_scene(self) -> None:
        doc = self._document
        if doc is None or self._frame_math is None or self._scene is None:
            return
        fm = self._frame_math
        init_pos = fm.physical_position_to_render(fm.origin_phys_m)
        init_rot = fm.rocket_quat_from_attitude(fm.initial_attitude)
        desc: SceneDescription = build_scene_description(doc, init_pos, init_rot)
        self._scene.load_scene(desc)
        self._scene.reset_view(snap=True)
        self._follow_enabled = self._scene.bridge.followEnabled
        self._shake_enabled = self._scene.bridge.shakeEnabled
        self._apply_pose(init_pos, init_rot, 0.0, False, 0.0)

    def _apply_idle_pose(self) -> None:
        doc = self._document
        fm = self._frame_math
        if doc is None or fm is None:
            return
        init_pos = fm.physical_position_to_render(fm.origin_phys_m)
        init_rot = fm.rocket_quat_from_attitude(fm.initial_attitude)
        self._apply_pose(init_pos, init_rot, 0.0, False, 0.0)

    def _apply_pose(self, pos: Tuple[float, float, float], quat: Tuple[float, float, float, float], flame: float, engine_on: bool, throttle: float) -> None:
        self._pose = (pos, quat, flame, engine_on, throttle)
        self._push_render_frame()

    def _push_render_frame(self) -> None:
        if self._scene is None or self._pose is None:
            return
        pos, quat, flame, engine_on, throttle = self._pose
        self._scene.apply_frame(
            RenderFrame(
                rocket_pos=pos,
                rocket_quat=quat,
                selected_uid=self._selected_uid,
                hovered_uid=self._hover_uid,
                flame_level=flame,
                engine_on=engine_on,
                throttle=throttle,
                nozzle_y=self._scene.scene.nozzle_y if self._scene.scene is not None else -1.0,
            )
        )

    # ================================================================== worker -> UI
    def _on_driver_frame(self, frame: EngineFrame, drv: Any = None) -> None:
        # worker thread → queued signal (never touch QML off the GUI thread)
        if drv is not None and drv is not self._driver and drv is not self._pending_driver:
            return  # stale frame from a replaced / failed driver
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

    @Slot(object)
    def _on_frame_ui(self, payload: Any) -> None:
        drv, frame = payload if isinstance(payload, tuple) else (None, payload)
        if drv is not None and drv is not self._driver:
            return
        if self._awaiting_reset_gen is not None:
            if frame.generation <= self._awaiting_reset_gen:
                return  # old generation still in flight while the engine respawns
            self._awaiting_reset_gen = None
        if frame.generation != self._frame_generation:
            self._frame_generation = frame.generation
            self._events_list = []
            self._ignited = False
            self._max_clearance_seen = 0.0
            self.eventsChanged.emit()
        self._latest_frame = frame
        self._engine_online = True
        self._paused = bool(frame.paused)
        self._time_scale = float(frame.time_scale)
        self._clock_text = _fmt_time(frame.coord_time_s)
        for ev in frame.events:
            self._append_event(ev, frame.dt_core)
        if frame.events:
            self.eventsChanged.emit()
        self._update_frame_derived(frame)

    @Slot(str)
    def _on_error_ui(self, message: str) -> None:
        self._engine_online = False
        if message not in self._warned_errors:
            self._warned_errors.add(message)
            if len(self._warned_errors) > 24:
                self._warned_errors.clear()
            self.toastPosted.emit("error", f"引擎通信异常：{message}")
        self.viewChanged.emit()

    def _append_event(self, ev: Dict[str, Any], dt_core: float) -> None:
        kind = str(ev.get("kind", ""))
        if kind in ("EngineIgnition", "Ignition", "EngineStart"):
            self._ignited = True
        text = EVENT_ZH.get(kind, "")
        if not text:
            text = str(ev.get("message") or kind or "事件")
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        detail = ""
        if data:
            eng = data.get("engine") or data.get("part")
            if eng:
                detail = f" · {eng}"
            else:
                for k in ("reason", "detail"):
                    if data.get(k):
                        detail = f" · {data[k]}"
                        break
        tick = _num(ev.get("tick"))
        t = (tick * dt_core) if tick is not None else None
        if t is None:
            t = _num(ev.get("time")) or 0.0
        color_key, icon = EVENT_STYLE.get(kind, ("textSecondary", "info"))
        self._events_list.append({
            "timeText": _fmt_time(t),
            "message": f"{text}{detail}",
            "color": TOKEN_COLORS.get(color_key, TOKEN_COLORS["textSecondary"]),
            "icon": icon,
            "kind": kind,
        })
        if len(self._events_list) > 160:
            del self._events_list[:-160]

    # ------------------------------------------------------------------ per-frame derivation
    def _update_frame_derived(self, frame: EngineFrame) -> None:
        d = frame.derived or {}
        ent = _state_entity(frame.state)
        control = d.get("control") or ent.get("control") or {}
        resources = d.get("resources") or ent.get("resources") or {}
        prop_amount, prop_cap = _prop_summary(resources if isinstance(resources, dict) else {})
        throttle_telem = _num(control.get("throttle")) if isinstance(control, dict) else None
        if throttle_telem is None:
            throttle_telem = 0.0

        clearance = _num(d.get("clearance_m"))
        altitude = _num(d.get("altitude_m"))
        if clearance is not None:
            alt_val = clearance
            alt_note = "clearance_m"
        elif altitude is not None:
            alt_val = altitude
            alt_note = "altitude_m"
        else:
            alt_val = None
            alt_note = ""
        vs = _num(d.get("vertical_speed_m_s"))
        speed = _num(d.get("speed_m_s"))
        mass = _num(d.get("mass_kg"))
        thrust = _num(d.get("thrust_n"))
        twr = _num(d.get("thrust_to_weight"))
        flow = _num(d.get("mass_flow_kg_s"))
        engine_active = bool(d.get("engine_active", False))
        engine_on = engine_active and (thrust is None or thrust > 0.0)
        landed = bool(d.get("landed", ent.get("landed", False)))

        # ---- engine state / phase machine
        if engine_on:
            eng_kind, eng_text = "on", "工作中"
        elif throttle_telem > 0.01 and prop_amount is not None and prop_amount <= 1e-6:
            eng_kind, eng_text = "empty", "推进剂耗尽"
        else:
            eng_kind, eng_text = "off", "关机"

        height_above = alt_val if alt_val is not None else 0.0
        self._max_clearance_seen = max(self._max_clearance_seen, max(0.0, height_above))
        if engine_on:
            self._ignited = True
        tick = int(frame.tick or 0)
        # Note: the core keeps ticking while parked on the pad, so tick>0 does NOT imply flight.
        # The phase machine is driven by ignition / engine state / actual clearance instead.
        if engine_on:
            if landed:
                kind, label = "landed", "已着陆"
            elif self._max_clearance_seen > 0.25:
                kind, label = "ascent", "上升"
            else:
                kind, label = "ignition", "点火"
        elif not self._ignited:
            kind, label = "standby", "待机待发"
        elif landed and self._max_clearance_seen > 0.5:
            kind, label = "landed", "已着陆"
        else:
            kind, label = "cutoff", "关机滑行"

        self._engine_on = engine_on
        self._phase_kind = kind
        self._phase_label = label
        self._in_flight = kind != "standby"

        # ---- primary action
        depleted = prop_amount is not None and prop_amount <= 1e-6
        if kind == "standby":
            action = {"text": "点火发射", "icon": "flame", "kind": "prop", "keyHint": "Space", "enabled": True}
        elif engine_on:
            action = {"text": "强制关机", "icon": "power", "kind": "cutoff", "keyHint": "Space", "enabled": True}
        elif depleted:
            action = {"text": "推进剂耗尽", "icon": "power", "kind": "disabled", "keyHint": "", "enabled": False}
        else:
            action = {"text": "再点火", "icon": "flame", "kind": "relight", "keyHint": "Space", "enabled": True}
        self._primary_action = action
        self._dock_hint_visible = (kind == "standby") and not self._help_open

        # ---- telemetry card
        if landed:
            landed_text = "已着陆"
        elif not self._ignited and not engine_on:
            landed_text = "在台待命"
        else:
            landed_text = "飞行中"
        prop_frac = 0.0
        prop_note = ""
        if prop_amount is not None and prop_cap is not None and prop_cap > 0.0:
            prop_frac = max(0.0, min(1.0, prop_amount / prop_cap))
            prop_note = f"/ {prop_cap:,.0f} kg · {prop_frac * 100.0:.0f}%"
        elif prop_cap is not None and prop_cap > 0.0:
            prop_note = f"/ {prop_cap:,.0f} kg"
        alt_display = None if alt_val is None else (0.0 if abs(alt_val) < 0.05 else alt_val)
        telemetry = {
            "altValue": _fmt_num(alt_display, 1),
            "altSourceNote": alt_note,
            "vsText": ("%+.1f" % vs) if vs is not None else "—",
            "vsPositive": bool(vs is not None and vs > 0.05),
            "landed": landed,
            "landedText": landed_text,
            "speedText": _fmt_num(speed, 1),
            "massText": _fmt_num(mass, 1),
            "propText": _fmt_kg(prop_amount) if prop_amount is not None else "—",
            "propNote": prop_note,
            "propFrac": prop_frac,
            "thrustText": (_fmt_force(thrust) if thrust is not None else "—"),
            "twrText": _fmt_num(twr, 2),
            "flowText": _fmt_num(flow, 2),
            "engineOn": engine_on,
            "engineStateKind": eng_kind,
            "engineStateText": eng_text,
        }
        sig = json.dumps(telemetry, sort_keys=True, ensure_ascii=False)
        if sig != self._last_telemetry_sig:
            self._last_telemetry_sig = sig
            self._telemetry = telemetry
            self.telemetryChanged.emit()

        state_sig = json.dumps(
            [self._phase_kind, self._phase_label, self._clock_text, self._paused, self._time_scale, self._in_flight, action, self._dock_hint_visible],
            sort_keys=True, ensure_ascii=False,
        )
        if state_sig != self._last_state_sig:
            self._last_state_sig = state_sig
            self.stateChanged.emit()

        # ---- render pose (physical -> launch-site render frame, with velocity extrapolation)
        fm = self._frame_math
        if fm is not None:
            pos_raw = _vec3_from(d.get("position_frame_m"))
            if pos_raw is None:
                body = ent.get("body") if isinstance(ent.get("body"), dict) else {}
                pos_raw = _vec3_from(body.get("pos")) or fm.origin_phys_m
            render_pos = fm.physical_position_to_render(pos_raw)
            vel_raw = _vec3_from(d.get("velocity_frame_m_s"))
            if vel_raw is not None and not frame.paused:
                extra = max(0.0, min(1.0, float(frame.interp_fraction))) * float(frame.dt_core)
                vel_r = fm.physical_velocity_to_render(vel_raw)
                render_pos = (
                    render_pos[0] + vel_r[0] * extra,
                    render_pos[1] + vel_r[1] * extra,
                    render_pos[2] + vel_r[2] * extra,
                )
            body = ent.get("body") if isinstance(ent.get("body"), dict) else {}
            att_raw = body.get("attitude") or ent.get("attitude") or {}
            if isinstance(att_raw, dict):
                att = (
                    float(att_raw.get("w", 1.0) or 1.0),
                    float(att_raw.get("x", 0.0) or 0.0),
                    float(att_raw.get("y", 0.0) or 0.0),
                    float(att_raw.get("z", 0.0) or 0.0),
                )
            else:
                att = (1.0, 0.0, 0.0, 0.0)
            rocket_quat = fm.rocket_quat_from_attitude(att)
            flame = 0.0
            if engine_on and self._engine_max_thrust > 0.0:
                flame = max(0.0, min(1.0, (thrust or 0.0) / self._engine_max_thrust))
            self._pose = (render_pos, rocket_quat, flame, engine_on, float(throttle_telem))

        # live part detail (tank remaining etc.) when a part is selected
        if self._selected_uid >= 0 and (frame.events or frame.ticks_advanced > 0):
            before = self._selected_detail
            self._refresh_selected_detail()
            if self._selected_detail.get("rows") != before.get("rows"):
                self.partsChanged.emit()

    # ================================================================== render tick
    def _on_render_tick(self) -> None:
        if self._scene is None:
            return
        now = time.monotonic()
        dt = now - self._timer_last_mono
        self._timer_last_mono = now
        if self._latest_frame is not None or self._pose is not None:
            self._push_render_frame()
            self._scene.tick(dt)
        if now - self._fps_last_mono >= 0.25:
            self._fps_last_mono = now
            try:
                fps = float(self._scene.fps_current(1.0))
            except Exception:
                fps = 0.0
            if fps > 0.0:
                self._fps_value = fps
                self._fps_text = f"FPS {fps:.0f}"
                self.viewChanged.emit()

    # ================================================================== pointer / camera slots
    def _hud_hit(self, x: float, y: float) -> bool:
        if self._scene is None:
            return False
        w, h = self._scene.screen_size()
        m = layout_metrics(w, h)
        left_h = h - m["panelY"] - (m["dockBottom"] + m["dockH"] + 10.0)
        rects = [
            (m["edge"], m["edge"], w - 2 * m["edge"], m["topbarH"]),                      # top bar
            (m["edge"], m["panelY"], m["panelW"], left_h),                                 # left panel
            (w - m["edge"] - m["panelW"], m["panelY"], m["panelW"], left_h),               # right panel
            ((w - m["dockW"]) * 0.5, h - m["dockBottom"] - m["dockH"] - 64.0, m["dockW"], m["dockH"] + 64.0),  # dock + hint
        ]
        for rx, ry, rw, rh in rects:
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return True
        return False

    @Slot(int, int)
    def clickAt(self, x: int, y: int) -> None:
        if self._scene is None or self._scene.scene is None:
            return
        if self._hud_hit(float(x), float(y)):
            return
        uid = self._scene.pick(float(x), float(y))
        if uid is None:
            self.clearSelection()
        else:
            self.selectPart(int(uid))

    @Slot(int, int)
    def hoverAt(self, x: int, y: int) -> None:
        if self._scene is None or self._scene.scene is None:
            return
        uid: Optional[int] = None
        if x >= 0 and y >= 0 and not self._hud_hit(float(x), float(y)):
            uid = self._scene.pick(float(x), float(y))
        new_uid = -1 if uid is None else int(uid)
        if new_uid != self._hover_uid:
            self._hover_uid = new_uid
            self._hover_title = ""
            if new_uid >= 0:
                for item in self._parts_list:
                    if int(item.get("uid", -1)) == new_uid:
                        self._hover_title = str(item.get("title", ""))
                        break
            self._push_render_frame()
            self.partsChanged.emit()

    @Slot(int)
    def selectPart(self, uid: int) -> None:
        doc = self._document
        if doc is None:
            return
        uid = int(uid)
        if doc.part_by_uid(uid) is None:
            return
        changed = uid != self._selected_uid
        self._selected_uid = uid
        self._hover_uid = -1
        self._hover_title = ""
        if self._inspector_tab != 0:
            self._inspector_tab = 0
            self.eventsChanged.emit()
        self._refresh_selected_detail()
        if changed and self._scene is not None:
            self._scene.set_part_labels({int(p["uid"]): (p["title"], p["massText"] if p["massText"] != "—" else visual.role_label(p["role"]), p["color"]) for p in self._parts_list})
        self._push_render_frame()
        self.partsChanged.emit()

    def selectPartByDef(self, def_id: str) -> None:
        """Helper for tests / evidence: select the first uid whose def matches."""
        doc = self._document
        if doc is None:
            return
        for p in doc.parts:
            if p.def_id == def_id:
                self.selectPart(p.uid)
                return

    @Slot()
    def clearSelection(self) -> None:
        if self._selected_uid == -1 and not self._hover_uid >= 0:
            return
        self._selected_uid = -1
        self._hover_uid = -1
        self._hover_title = ""
        self._refresh_selected_detail()
        self._push_render_frame()
        self.partsChanged.emit()

    @Slot(float, float)
    def cameraOrbit(self, dyaw_deg: float, dpitch_deg: float) -> None:
        if self._scene is not None:
            self._scene.orbit(float(dyaw_deg), float(dpitch_deg))

    @Slot(float, float)
    def cameraPan(self, dx_px: float, dy_px: float) -> None:
        if self._scene is not None:
            self._scene.pan(float(dx_px), float(dy_px))

    @Slot(float, float, float)
    def cameraZoom(self, steps: float, cursor_x: float, cursor_y: float) -> None:
        if self._scene is not None:
            self._scene.zoom(float(steps), float(cursor_x), float(cursor_y))

    @Slot()
    def resetView(self) -> None:
        if self._scene is not None:
            self._scene.reset_view(snap=False)
            self._follow_enabled = bool(self._scene.bridge.followEnabled)
            self._shake_enabled = bool(self._scene.bridge.shakeEnabled)
            self.viewChanged.emit()

    @Slot()
    def focusSelected(self) -> None:
        if self._scene is None or self._scene.scene is None:
            return
        if self._selected_uid >= 0:
            self._scene.focus_part(self._selected_uid)
        else:
            self._scene.focus_rocket()

    @Slot(bool)
    def setFollowEnabled(self, enabled: bool) -> None:
        if self._scene is None:
            return
        self._scene.set_follow(bool(enabled))
        self._follow_enabled = bool(self._scene.bridge.followEnabled)
        self.viewChanged.emit()
        self.toastPosted.emit("info", "镜头跟随已开启" if self._follow_enabled else "镜头跟随已关闭（自由机位）")

    @Slot(bool)
    def setShakeEnabled(self, enabled: bool) -> None:
        if self._scene is None:
            return
        self._scene.set_shake_enabled(bool(enabled))
        self._shake_enabled = bool(self._scene.bridge.shakeEnabled)
        self.viewChanged.emit()
        self.toastPosted.emit("info", "发射震动已开启" if self._shake_enabled else "发射震动已关闭")

    # ================================================================== flight controls
    @Slot()
    def triggerPrimaryAction(self) -> None:
        drv = self._driver
        if drv is None or self._document is None:
            return
        if self._phase_kind == "standby" or not self._engine_on:
            if not bool(self._primary_action.get("enabled", True)):
                return
            target = self._throttle if self._throttle > 0.01 else 1.0
            self._throttle = target
            drv.set_throttle(target)
            self.stateChanged.emit()
            if self._phase_kind == "standby":
                self.toastPosted.emit("prop", "点火程序启动 · 节流阀 " + f"{target * 100:.0f}%")
            else:
                self.toastPosted.emit("prop", f"再点火 · 节流阀 {target * 100:.0f}%")
        else:
            self._throttle = 0.0
            drv.set_throttle(0.0)
            self.stateChanged.emit()
            self.toastPosted.emit("warning", "已发送关机指令 · 节流阀归零")

    @Slot(float)
    def setThrottle(self, value: float) -> None:
        try:
            v = float(value)
        except (TypeError, ValueError):
            return
        if not math.isfinite(v):
            return
        v = max(0.0, min(1.0, round(v, 4)))
        if abs(v - self._throttle) < 1e-6:
            return
        self._throttle = v
        if self._driver is not None:
            self._driver.set_throttle(v)
        self.stateChanged.emit()

    @Slot(float)
    def nudgeThrottle(self, delta: float) -> None:
        self.setThrottle(self._throttle + float(delta))

    @Slot()
    def togglePause(self) -> None:
        drv = self._driver
        if drv is None:
            return
        self._paused = bool(drv.toggle_pause())
        self.stateChanged.emit()

    @Slot(float)
    def setTimeScale(self, scale: float) -> None:
        try:
            s = float(scale)
        except (TypeError, ValueError):
            return
        allowed = [float(o["value"]) for o in TIME_SCALE_OPTIONS]
        if not any(abs(s - a) < 1e-6 for a in allowed):
            return
        if abs(s - self._time_scale) < 1e-6:
            return
        self._time_scale = s
        if self._driver is not None:
            self._driver.set_time_scale(s)
        self.stateChanged.emit()

    @Slot()
    def resetMission(self) -> None:
        drv = self._driver
        if drv is None:
            return
        self._awaiting_reset_gen = drv.generation
        # optimistic UI reset; authoritative state arrives with the new generation's frames
        self._throttle = 0.0
        self._paused = False
        self._time_scale = 1.0
        self._selected_uid = -1
        self._hover_uid = -1
        self._hover_title = ""
        self._inspector_tab = 0
        self._events_list = []
        self._ignited = False
        self._max_clearance_seen = 0.0
        self._phase_kind = "standby"
        self._phase_label = "待机待发"
        self._clock_text = "T+00:00.0"
        self._in_flight = False
        self._engine_on = False
        self._latest_frame = None
        self._frame_generation = None
        self._primary_action = {"text": "点火发射", "icon": "flame", "kind": "prop", "keyHint": "Space", "enabled": True}
        self._dock_hint_visible = not self._help_open
        self._refresh_selected_detail()
        self._apply_idle_pose()
        if self._scene is not None:
            self._scene.reset_view(snap=False)
            self._scene.snap_camera()
        self._last_state_sig = None
        self._last_telemetry_sig = None
        self._telemetry = dict(self._telemetry)
        self._telemetry.update({"altValue": "—", "vsText": "—", "landed": False, "landedText": "待命", "propFrac": 0.0})
        self.telemetryChanged.emit()
        self.eventsChanged.emit()
        self.partsChanged.emit()
        self.stateChanged.emit()
        drv.request_reset()
        self.toastPosted.emit("info", "任务已重置 · 载具回到发射台")

    # ================================================================== help / overlays / view flags
    @Slot()
    def toggleHelp(self) -> None:
        self._help_open = not self._help_open
        self._dock_hint_visible = (self._phase_kind == "standby") and not self._help_open
        self.viewChanged.emit()
        self.stateChanged.emit()

    @Slot()
    def handleEscape(self) -> None:
        if self._help_open:
            self.toggleHelp()
        elif self._selected_uid >= 0:
            self.clearSelection()

    @Slot(int)
    def setInspectorTab(self, index: int) -> None:
        idx = 0 if int(index) <= 0 else 1
        if idx != self._inspector_tab:
            self._inspector_tab = idx
            self.eventsChanged.emit()

    @Slot()
    def toggleWarnings(self) -> None:
        self._warnings_expanded = not self._warnings_expanded
        self.eventsChanged.emit()

    @Slot(bool)
    def setDragActive(self, active: bool) -> None:
        a = bool(active)
        if a != self._drag_active:
            self._drag_active = a
            self.viewChanged.emit()

    # ================================================================== files
    def _pick_file(self, title: str, file_filter: str) -> Optional[Path]:
        app = QCoreApplication.instance()
        try:
            from PySide6.QtWidgets import QApplication, QFileDialog
        except Exception:
            QApplication = None  # type: ignore
            QFileDialog = None  # type: ignore
        if QFileDialog is None or QApplication is None or not isinstance(app, QApplication):
            self.toastPosted.emit("warning", "当前环境不支持文件对话框，请直接把载具文件拖入窗口")
            return None
        start_dir = self.repo_root / ("fixtures/crafts" if (self.repo_root / "fixtures/crafts").is_dir() else "scenarios")
        path, _ = QFileDialog.getOpenFileName(None, title, str(start_dir), file_filter)
        if not path:
            return None
        return Path(path)

    @Slot()
    def openVehicleDialog(self) -> None:
        p = self._pick_file("打开载具 · 选择 pcw.craft/1 载具包", "载具包 (*.pcwcraft.json *.json);;外部存档 (*.xml);;所有文件 (*)")
        if p is not None:
            self.load_package_path(p)

    @Slot()
    def importExternalDialog(self) -> None:
        if not self._external_available:
            self.toastPosted.emit("warning", "外部桥接模块尚未就绪（tools/pcwformats 不可用）")
            return
        p = self._pick_file("导入外部存档 · 只读临时桥接", "外部存档 (*.xml);;所有文件 (*)")
        if p is not None:
            self.load_package_path(p)

    @Slot()
    def reloadCurrent(self) -> None:
        if self._current_path is not None:
            self.load_package_path(self._current_path)
        else:
            self.openDefault()

    @Slot()
    def openDefault(self) -> None:
        default_path, _ = default_package_path(self.repo_root)
        if Path(default_path).resolve() == (self._current_path.resolve() if self._current_path else None) and not self._load_error:
            # same file: still reload from disk and reset mission so the action is meaningful
            self.load_package_path(default_path)
        else:
            self.load_package_path(default_path)

    @Slot(list)
    def dropUrls(self, urls: list) -> None:
        self.setDragActive(False)
        if not urls:
            return
        first = urls[0]
        local = ""
        if isinstance(first, QUrl):
            local = first.toLocalFile()
        else:
            s = str(first)
            if s.startswith("file:"):
                local = QUrl(s).toLocalFile()
            else:
                local = s
        if not local:
            self.toastPosted.emit("warning", "仅支持拖入本地载具文件（.pcwcraft.json / .json / .xml）")
            return
        self.load_package_path(Path(local))

    # ================================================================== diagnostics (evidence / tests)
    def diagnostics(self) -> Dict[str, Any]:
        """Machine-readable snapshot used by smoke tests and evidence capture."""
        doc = self._document
        scen = self._scene
        parts_payload: List[Dict[str, Any]] = []
        qml_parts_nodes = 0
        qml_error = ""
        if scen is not None:
            try:
                parts_payload = json.loads(scen.bridge.partsJson) if scen.bridge.partsJson else []
            except Exception:
                parts_payload = []
            try:
                root = scen.view.rootObject()
                if root is not None:
                    v = root.property("qmlPartNodeCount")
                    qml_parts_nodes = int(v) if v is not None else len(parts_payload)
                    qml_error = str(root.property("qmlLoadError") or "")
            except Exception as exc:
                qml_error = str(exc)
        return {
            "engine_online": self._engine_online,
            "driver_generation": self._driver.generation if self._driver is not None else None,
            "scenario_name": self._driver.scenario_name if self._driver is not None else None,
            "package_path": str(self._current_path) if self._current_path is not None else None,
            "doc_format": doc.format if doc is not None else None,
            "doc_source_kind": doc.source_kind if doc is not None else None,
            "doc_source_chip": self._doc_source_chip,
            "doc_label": self._doc_label,
            "parts_total": len(doc.parts) if doc is not None else 0,
            "parts_rendered": len(doc.rendered_parts) if doc is not None else 0,
            "uids": [p.uid for p in sorted(doc.parts, key=lambda q: q.uid)] if doc is not None else [],
            "uids_contiguous": bool(doc.uids_contiguous) if doc is not None else False,
            "scene_parts": len(parts_payload),
            "scene_uids": [int(p.get("uid", -1)) for p in parts_payload],
            "qml_part_nodes": qml_parts_nodes,
            "scene_adapters": len(scen.scene.adapters) if (scen is not None and scen.scene is not None) else 0,
            "catalog_count": len(self._catalog) if self._catalog is not None else 0,
            "analysis_from_core": self._analysis is not None,
            "summary": dict(self._summary),
            "warnings": list(self._warnings),
            "selected_uid": self._selected_uid,
            "selected_title": self._selected_detail.get("title", ""),
            "hover_title": self._hover_title,
            "phase_kind": self._phase_kind,
            "phase_label": self._phase_label,
            "primary_action": dict(self._primary_action),
            "hud": self.hud_snapshot(),
            "fps": scen.fps_summary() if scen is not None else {},
            "camera": scen.camera_info() if scen is not None else {},
            "load_error": self._load_error,
            "qml_error": qml_error,
        }

    def frame_metrics(self) -> Dict[str, Any]:
        """Raw core facts for the current frame (measurement tables)."""
        frame = self._latest_frame
        if frame is None:
            return {}
        d = frame.derived or {}
        ent = _state_entity(frame.state)
        resources = d.get("resources") or ent.get("resources") or {}
        prop_amount, prop_cap = _prop_summary(resources if isinstance(resources, dict) else {})
        control = d.get("control") or ent.get("control") or {}
        out: Dict[str, Any] = {
            "generation": frame.generation,
            "tick": frame.tick,
            "coordinate_time_s": frame.coord_time_s,
            "time_scale": frame.time_scale,
            "paused": frame.paused,
            "altitude_m": d.get("altitude_m"),
            "clearance_m": d.get("clearance_m"),
            "vertical_speed_m_s": d.get("vertical_speed_m_s"),
            "speed_m_s": d.get("speed_m_s"),
            "mass_kg": d.get("mass_kg"),
            "throttle": control.get("throttle") if isinstance(control, dict) else None,
            "thrust_n": d.get("thrust_n"),
            "mass_flow_kg_s": d.get("mass_flow_kg_s"),
            "thrust_to_weight": d.get("thrust_to_weight"),
            "engine_active": d.get("engine_active"),
            "landed": d.get("landed"),
            "propellant_kg": prop_amount,
            "propellant_capacity_kg": prop_cap,
            "events": [e.get("kind") for e in frame.events],
            "hud": self.hud_snapshot(),
        }
        return out