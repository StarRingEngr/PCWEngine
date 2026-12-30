"""v4 Flight page controller: craft-fixed camera, core-driven flight, planet view, events."""

from __future__ import annotations

import copy
import json
import math
import os
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Qt, Signal, Slot

from ..engine.driver import EngineDriver
from ..render import attitude_gizmo as gizmo
from ..render import frames as fr
from ..render import plume_model as plume_model
from ..render import primitives
from ..render import qt_scene as qts
from ..ui import input_map as imap
from ..ui.layout_store import LayoutBridge, LayoutStore
from . import geometry as v4geo
from . import mock_core as mc
from . import scene_adapter as sa

REPO_ROOT = Path(__file__).resolve().parents[2]


def cp_locate_exe() -> Optional[Path]:
    try:
        from .craft_protocol import locate_headless
        return locate_headless(None, REPO_ROOT)
    except Exception:
        return None


def _user_config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else (Path.home() / ".config")) / "pcwengine"


def flight_v4_panel_defaults(width: float = 1400.0, height: float = 860.0) -> Dict[str, Dict[str, Any]]:
    """Default floating panel layout for the v4 flight page (fits 1360x800 windows).

    Left: HP (58..316), stage/engine (326..522), events (532..790).
    Right: telemetry (58..342), flight data (352..790).
    """
    top = 58.0
    right_w = 324.0
    right_x = max(14.0, float(width) - right_w - 14.0)
    return {
        "telemetry": {"x": right_x, "y": top, "w": right_w, "h": 284.0, "collapsed": False, "visible": True, "z": 4, "snap": "right"},
        "data": {"x": right_x, "y": top + 294.0, "w": right_w, "h": 438.0, "collapsed": False, "visible": True, "z": 3, "snap": "right"},
        "hp": {"x": 14.0, "y": top, "w": 292.0, "h": 258.0, "collapsed": False, "visible": True, "z": 4, "snap": "left"},
        "stage": {"x": 14.0, "y": top + 268.0, "w": 292.0, "h": 196.0, "collapsed": False, "visible": True, "z": 3, "snap": "left"},
        "events": {"x": 14.0, "y": top + 474.0, "w": 292.0, "h": 258.0, "collapsed": False, "visible": True, "z": 3, "snap": "left"},
    }


def _num(v: Any, default: float = 0.0) -> float:
    if isinstance(v, bool) or v is None:
        return default
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _fmt(v: Any, decimals: int = 1) -> str:
    if isinstance(v, bool) or v is None:
        return "—"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(f):
        return "—"
    return f"{f:,.{decimals}f}"


def _vec(v: Any, default=(0.0, 0.0, 0.0)) -> Tuple[float, float, float]:
    return fr.vec_as_tuple(v, default)


def _quat(v: Any) -> Tuple[float, float, float, float]:
    if isinstance(v, (list, tuple)) and len(v) >= 4:
        try:
            q = tuple(float(x) for x in v[:4])
            n = math.sqrt(sum(x * x for x in q))
            if n > 1e-9:
                return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)
        except (TypeError, ValueError):
            pass
    return (1.0, 0.0, 0.0, 0.0)


def _quat_mul(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float, float, float]:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    )


def _quat_from_axis_angle(axis: Sequence[float], deg: float) -> Tuple[float, float, float, float]:
    n = math.sqrt(sum(a * a for a in axis))
    if n < 1e-9 or abs(deg) < 1e-9:
        return (1.0, 0.0, 0.0, 0.0)
    a = (axis[0] / n, axis[1] / n, axis[2] / n)
    h = math.radians(deg) * 0.5
    s = math.sin(h)
    return (math.cos(h), a[0] * s, a[1] * s, a[2] * s)


def _quat_rotate(q: Sequence[float], v: Sequence[float]) -> Tuple[float, float, float]:
    w, x, y, z = q
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def _quat_to_mat4(q: Sequence[float]) -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]:
    w, x, y, z = q
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return (
        (1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)),
        (2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)),
        (2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)),
    )


def _quat_from_mat(m: Sequence[Sequence[float]]) -> Tuple[float, float, float, float]:
    r00, r01, r02 = m[0]
    r10, r11, r12 = m[1]
    r20, r21, r22 = m[2]
    tr = r00 + r11 + r22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (r21 - r12) / s
        y = (r02 - r20) / s
        z = (r10 - r01) / s
    elif r00 > r11 and r00 > r22:
        s = math.sqrt(1.0 + r00 - r11 - r22) * 2.0
        w = (r21 - r12) / s
        x = 0.25 * s
        y = (r01 + r10) / s
        z = (r02 + r20) / s
    elif r11 > r22:
        s = math.sqrt(1.0 + r11 - r00 - r22) * 2.0
        w = (r02 - r20) / s
        x = (r01 + r10) / s
        y = 0.25 * s
        z = (r12 + r21) / s
    else:
        s = math.sqrt(1.0 + r22 - r00 - r11) * 2.0
        w = (r10 - r01) / s
        x = (r02 + r20) / s
        y = (r12 + r21) / s
        z = 0.25 * s
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-9:
        return (1.0, 0.0, 0.0, 0.0)
    return (w / n, x / n, y / n, z / n)


class _ScenarioSource:
    def __init__(self, scenario: Dict[str, Any], dt_core: float) -> None:
        self._scenario = copy.deepcopy(scenario)
        self.dt_core = float(dt_core)

    def to_scenario_json(self) -> str:
        out = copy.deepcopy(self._scenario)
        out["commands"] = []
        return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def _scenario_dt_core(scenario: Dict[str, Any]) -> float:
    for k in ("dt_core", "dt"):
        v = _num(scenario.get(k), 0.0)
        if v > 0:
            return v
    sim = scenario.get("sim")
    if isinstance(sim, dict):
        for k in ("dt_core", "dt", "timestep"):
            v = _num(sim.get(k), 0.0)
            if v > 0:
                return v
    return 0.05


EVENT_LABELS = {
    "StageActivated": ("分级", "#38B6FF"),
    "StageActivate": ("分级", "#38B6FF"),
    "EngineIgnited": ("点火", "#FF9A3D"),
    "EngineShutdown": ("关机", "#8A97A8"),
    "PartDamaged": ("部件受损", "#FFB347"),
    "PartDestroyed": ("部件损毁", "#FF5D5D"),
    "Explosion": ("爆炸", "#FF5D5D"),
    "GroundContact": ("触地", "#FFD166"),
    "GroundImpact": ("地面撞击", "#FF8C42"),
    "Landed": ("落稳", "#7CFFF2"),
    "Liftoff": ("离台", "#7CFFF2"),
    "StructuralBreakup": ("结构断裂", "#FF5D5D"),
    "ComponentSeparated": ("部件分离", "#FFB347"),
    "CommandRejected": ("命令被拒绝", "#FFB347"),
}


class FlightPageController(QObject):
    stateChanged = Signal()
    hudChanged = Signal()
    planetChanged = Signal()
    toastPosted = Signal(str, str)
    driverFrame = Signal(object)
    driverError = Signal(str)

    def __init__(self, shell: Any, *, view: Any = None, mock: bool = False, craft_path: Optional[str | Path] = None, from_design: bool = False, exe: Optional[str | Path] = None, width: int = 1400, height: int = 860, layout_path: Optional[str | Path] = None, settings_path: Optional[str | Path] = None) -> None:
        super().__init__()
        self.shell = shell
        self.mock = bool(mock)
        self.craft_path = str(craft_path) if craft_path else ""
        self.from_design = bool(from_design)
        self._width = int(width)
        self._height = int(height)
        self._mock_runtime: Optional[mc.MockFlightRuntime] = None
        self._driver: Optional[EngineDriver] = None
        self._analysis: Dict[str, Any] = {}
        self._craft: Dict[str, Any] = {}
        self._derived: Dict[str, Any] = {}
        self._quat_att = (1.0, 0.0, 0.0, 0.0)
        self._com_cur = [0.0, 0.0, 0.0]
        self._com_prev = [0.0, 0.0, 0.0]
        self._com_render = [0.0, 0.0, 0.0]
        self._com_alpha = 1.0
        self._last_scene_com = [999.0, 999.0, 999.0]
        self._position_frame = [0.0, 0.0, 0.0]
        self._launch_position: Optional[List[float]] = None
        self._world_offset = [0.0, 0.0, 0.0]
        self._last_pose_sig = None
        self._last_plume_sig = ""
        self._last_fx_sig = ""
        self._fx: List[Dict[str, Any]] = []
        self._fx_active = False
        self._dl: Dict[str, Dict[str, Any]] = {}
        self._hp_state: Dict[int, Dict[str, Any]] = {}
        self._hp_changed = False
        self._hp_model: List[Dict[str, Any]] = []
        self._events_model: List[Dict[str, Any]] = []
        self._event_id = 0
        self._sim_time = 0.0
        self._paused = False
        self._time_scale = 1.0
        self._throttle = 1.0
        self._throttle_sent: Optional[float] = None
        self._throttle_core: Optional[float] = None
        self._launch_site: Dict[str, Any] = {}
        self._pad_top_y: float = -1.5
        self._ground_y: float = -2.0
        self._hud_expanded = False
        self._free_assemblies: List[Dict[str, Any]] = []
        self._free_parts_static: List[Dict[str, Any]] = []
        self._free_scene_sig = ""
        self._include_debug_info = False
        self._target_az = 0.0
        self._target_el = 90.0
        self._target_roll = 0.0
        self._last_sent_target: Optional[Tuple[float, float, float]] = None
        self._stage_index = 1
        self._stage_armed_ignited = False
        self._engine_active = False
        self._core_com_contract = False
        self._service_ready = False
        self._service_status = "正在准备飞行页…"
        self._service_detail = ""
        self._status = "等待飞行核心"
        self._status_tone = "info"
        self._title = "飞行"
        self._toast_text = ""
        self._toast_tone = "info"
        self._toast_serial = 0
        self._view_mode = "ship"
        self._help_open = False
        self._settings_open = False
        self._confirm_open = False
        self._confirm_title = ""
        self._confirm_text = ""
        self._confirm_action: Optional[Any] = None
        self._input_editing = False
        self._rebind_action = ""
        self._conflict_text = ""
        self._panels_visible = True
        self._last_camera_moved = False
        self._drag: Dict[str, Any] = {"mode": None, "lx": 0.0, "ly": 0.0, "dx": 0.0, "dy": 0.0, "az": 0.0, "el": 90.0, "button": ""}
        self._gizmo = None
        self._ring_sig = None
        self._ring_visible = True
        self._telemetry: Dict[str, Any] = {}
        self._telemetry_rows: List[Dict[str, str]] = []
        self._engines_model: List[Dict[str, Any]] = []
        self._ring_model: Dict[str, Any] = {}
        self._trajectory_raw: Dict[str, Any] = {}
        self._trajectory_ready = False
        self._trajectory_message = "轨迹服务未就绪"
        self._trajectory_rows: List[Dict[str, str]] = []
        self._planet_payload: Dict[str, Any] = {}
        self._planet_yaw = 35.0
        self._planet_pitch = 24.0
        self._planet_dist = 4.8
        self._planet_fov = 40.0
        self._planet_cam_pos = [0.0, 0.0, 4.8]
        self._planet_cam_quat = [1.0, 0.0, 0.0, 0.0]
        self._planet_earth_radius = 6371000.0
        self._earth_url = ""
        self._trajectory_last_poll = -999.0
        self._fps = 0.0
        self._frame_count = 0
        self._fps_window_start = time.monotonic()
        self._last_dt = 0.016
        self._last_t = time.monotonic()
        self._driver_error_text = ""
        self._v4_missing_fields = False
        self._vanchor_active = False
        self._vanchor_samples: List[Dict[str, Any]] = []
        self._vanchor_baseline: Optional[Tuple[float, float]] = None
        self._vanchor_max = 0.0
        self._vanchor_com_range = 0.0
        self._vanchor_pos_range = 0.0
        self._vanchor_com0: Optional[List[float]] = None
        self._vanchor_pos0: Optional[List[float]] = None
        self._vanchor_stall_px = 0.0
        self._timer: Optional[QTimer] = None

        # settings + layout
        self._settings = imap.UiSettings.load(settings_path, app="flight")
        self._input_map = self._settings.input_map
        self._input_state = imap.InputState()
        self._ring_visible = bool(self._settings.option("rings_visible"))
        panels = flight_v4_panel_defaults(width, height)
        self._layout_store = LayoutStore("flight_v5", panels, layout_path)
        self._layout = LayoutBridge(self._layout_store, self)

        self._scene = sa.V4SceneView(self, app=qts.FLIGHT_APP, external_view=view, width=width, height=height, layout=self._layout)
        self.driverFrame.connect(self._on_driver_frame, Qt.ConnectionType.QueuedConnection)
        self.driverError.connect(self._on_driver_error, Qt.ConnectionType.QueuedConnection)
        self._init_flight()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    # ------------------------------------------------------------------ lifecycle
    def shutdown(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        try:
            self.driverFrame.disconnect(self._on_driver_frame)
        except Exception:
            pass
        try:
            self.driverError.disconnect(self._on_driver_error)
        except Exception:
            pass
        try:
            if self._driver is not None:
                self._driver.stop()
        except Exception:
            pass
        self._driver = None
        self._mock_runtime = None
        if self._scene is not None:
            try:
                self._scene.close()
            except Exception:
                pass
            self._scene = None

    def _mock_doc(self) -> Dict[str, Any]:
        if self.craft_path and Path(self.craft_path).is_file():
            try:
                data = json.loads(Path(self.craft_path).read_text(encoding="utf-8"))
                if isinstance(data, dict) and (isinstance(data.get("craft"), dict) or isinstance(data.get("parts"), list)):
                    return data
            except Exception:
                pass
        c = mc.MockCraftServeClient(cwd=REPO_ROOT)
        c.start()
        c.new("ctrl_uncrewed")
        c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank_uid = next((int(p.get("uid")) for p in c.analysis.get("parts", []) if p.get("kind") == "tank"), None)
        if tank_uid is not None:
            c.add_part("engine_kerolox_liquid", attach_to={"uid": tank_uid, "node": "bottom"})
        doc = copy.deepcopy(c.document or {})
        c.close()
        return doc

    def _init_flight(self) -> None:
        if self.mock:
            try:
                doc = self._mock_doc()
                rt = mc.MockFlightRuntime(doc)
                self._mock_runtime = rt
                self._craft = copy.deepcopy(rt.craft)
                self._analysis = copy.deepcopy(rt.analysis)
                self._service_ready = True
                self._service_status = "Mock 飞行核心（非物理，仅测试/演示）"
                self._service_detail = f"路径：{self.craft_path or '默认三件套（mock craft-serve 生成）'}"
                self._title = str(self._craft.get("name") or (Path(self.craft_path).stem if self.craft_path else "MVP 演示载具"))
                self._stage_index = 1
                rt.set_throttle(1.0)
                self._throttle = 1.0
                self._throttle_sent = 1.0
                self._build_scene_initial()
                self._pull_mock_state(first=True)
                self._throttle_core = float(rt.throttle)
                self._status = "Mock 飞行已载入 · 按 Space 激活下一级"
                self._status_tone = "success"
                self.stateChanged.emit()
                return
            except Exception as exc:
                self._service_ready = False
                self._service_status = "Mock 飞行初始化失败"
                self._service_detail = str(exc)
                self.stateChanged.emit()
                return
        # ---- real core v4 path (EngineDriver); explicit degraded mode if not ready
        self._init_real()

    def _init_real(self) -> None:
        exe = None
        try:
            exe = cp_locate_exe()
        except Exception:
            exe = None
        if not exe:
            self._service_ready = False
            self._service_status = "真实飞行核心未就绪"
            self._service_detail = "未找到 target/release/pcw-headless；真实 v4 联调未完成（可用 --mock 运行 UI 演示）"
            self._status = "真实飞行核心未就绪"
            self._status_tone = "warning"
            self.stateChanged.emit()
            return
        if not self.craft_path or not Path(self.craft_path).is_file():
            self._service_ready = False
            self._service_status = "未找到飞行载具文件"
            self._service_detail = f"路径不存在：{self.craft_path}"
            self.stateChanged.emit()
            return
        try:
            raw = json.loads(Path(self.craft_path).read_text(encoding="utf-8"))
            craft = raw.get("craft") if isinstance(raw, dict) else None
            scenario = raw.get("scenario") if isinstance(raw, dict) else None
            if not isinstance(craft, dict) or not isinstance(craft.get("parts"), list):
                raise RuntimeError("原生包缺少 craft.parts")
            if not isinstance(scenario, dict):
                raise RuntimeError("原生包缺少 scenario，无法交给核心飞行")
            # Read-only CraftAnalysis from core craft-serve open (no local physics / no JSON edits).
            ana: Dict[str, Any] = {}
            try:
                from .craft_protocol import V4CraftServeClient
                cc = V4CraftServeClient(exe)
                try:
                    if cc.start(self.craft_path):
                        resp = cc.open(self.craft_path)
                        if isinstance(resp.get("analysis"), dict):
                            ana = copy.deepcopy(resp["analysis"])
                        if isinstance(resp.get("craft"), dict):
                            craft = copy.deepcopy(resp["craft"])
                finally:
                    cc.close()
            except Exception:
                ana = {}
            self._analysis = ana if isinstance(ana.get("parts"), list) else {"parts": [], "com_local_m": [0.0, 0.0, 0.0]}
            self._craft = copy.deepcopy(craft)
            dt = _scenario_dt_core(scenario)
            doc = _ScenarioSource(scenario, dt)
            drv = EngineDriver(
                exe, scenario_path=None, document=doc, entity_id=1,
                source="human:pcw_ui",
                on_frame=self.driverFrame.emit,
                on_error=lambda msg: self.driverError.emit(str(msg)),
                dt_core=dt,
            )
            drv.start()
            if not drv.wait_first_frame(timeout=8.0):
                try:
                    drv.stop()
                except Exception:
                    pass
                raise RuntimeError("pcw-headless serve 未在 8s 内返回首帧")
            self._driver = drv
            self._service_ready = True
            self._service_status = "真实核心飞行（v4 core）"
            self._service_detail = f"EngineDriver · {Path(exe).name} · {self.craft_path}"
            self._title = str(self._craft.get("name") or Path(self.craft_path).stem)
            self._build_scene_initial()
            self._query_craft_analysis_for_real()
            try:
                site_resp = drv.query_sync({"query": "world", "entity": 1}, timeout=1.0) or {}
                if isinstance(site_resp, dict) and isinstance(site_resp.get("launch_site"), dict):
                    self._launch_site = dict(site_resp["launch_site"])
                    self._update_launch_geometry(self._parts_static, self._com_cur)
                    self._scene.refresh_v4_parts(self._parts_static, self._com_cur, pad_top_y=self._pad_top_y, ground_y=self._ground_y)
            except Exception:
                pass
            # v5 real throttle: explicitly send initial 1.0 then read back from core Derived
            try:
                drv.set_throttle(1.0)
                self._throttle = 1.0
                self._throttle_sent = 1.0
            except Exception:
                pass
            self._status = "真实飞行已连接 · 已发送初始油门，等待核心回读"
            self._status_tone = "success"
        except Exception as exc:
            self._driver_error_text = str(exc)
            self._service_ready = False
            self._service_status = "真实飞行核心未就绪"
            self._service_detail = f"v4 真实飞行初始化失败：{exc}"
            self._status = "真实飞行核心未就绪（未联调）"
            self._status_tone = "warning"
        self.stateChanged.emit()

    def _update_launch_geometry(self, parts: List[Dict[str, Any]], com: Sequence[float]) -> None:
        """Derive visual pad/ground from core launch_site + parts/com; never a hard-coded PAD_TOP_Y."""
        # collect launch_site from derived / analysis / craft / mock runtime
        ls = {}
        if self.mock and self._mock_runtime is not None:
            ls = dict(getattr(self._mock_runtime, "launch_site", {}) or self._mock_runtime.LAUNCH_SITE)
        if not ls:
            for src in (self._derived, self._analysis, self._craft):
                if isinstance(src, dict) and isinstance(src.get("launch_site"), dict):
                    ls = dict(src["launch_site"]); break
        if ls:
            self._launch_site = ls
        cx, cy, cz = (float(com[0]), float(com[1]), float(com[2]))
        lows = []
        for p in parts:
            try:
                py = float((p.get("position_local_m") or [0, 0, 0])[1])
                hh = float(p.get("height_m", 1.0))
                lows.append(py - hh * 0.5 - cy)
            except Exception:
                continue
        min_rel = min(lows) if lows else -1.0
        # pad deck sits under the rocket's lowest point on the first frame.
        self._pad_top_y = round(float(min_rel), 4)
        pad_alt = _num(self._launch_site.get("pad_top_altitude_m"), 0.0)
        ground_alt = _num(self._launch_site.get("ground_altitude_m"), 0.0)
        drop = max(0.10, abs(pad_alt - ground_alt) + 0.25)
        self._ground_y = round(self._pad_top_y - drop, 4)

    def _build_free_parts_static(self) -> None:
        out: List[Dict[str, Any]] = []
        by_uid = {int(p.get("uid", -1)): p for p in (self._analysis.get("parts") or [])}
        for a in self._analysis.get("assemblies") or []:
            if a.get("primary"):
                continue
            fcom = _vec(a.get("com_local_m"))
            for u in a.get("part_uids") or []:
                p = by_uid.get(int(u))
                if p is None:
                    continue
                cp = copy.deepcopy(p)
                pl = _vec(p.get("position_local_m"))
                cp["_free_rel_local"] = [pl[0] - fcom[0], pl[1] - fcom[1], pl[2] - fcom[2]]
                cp["_free_assembly_id"] = int(a.get("id", 0))
                out.append(cp)
        self._free_parts_static = out

    def _scene_parts_with_free(self) -> List[Dict[str, Any]]:
        parts = copy.deepcopy(self._parts_static)
        if not self._free_parts_static:
            return parts
        com = _vec(self._com_cur)
        by_id = {int(a.get("id", -1)): a for a in self._free_assemblies if isinstance(a, dict)}
        for p in self._free_parts_static:
            aid = int(p.get("_free_assembly_id", -1))
            a = by_id.get(aid)
            if not a or not a.get("alive", True):
                continue
            fpos = _vec(a.get("position_frame_m"))
            ppos = _vec(self._position_frame)
            # environment translation for a body at fpos relative to primary at ppos (negated offset -> displacement)
            disp = fr.scene_offset_from_frames(fpos, ppos if fr.vec_len(ppos) > 1e5 or fr.vec_len(fpos) > 1e5 else None)
            rel = (-disp[0], -disp[1], -disp[2])
            if fr.vec_len(fpos) < 1e5 and fr.vec_len(ppos) < 1e5:
                rel = (fpos[0] - ppos[0], fpos[1] - ppos[1], fpos[2] - ppos[2])
            rl = p.get("_free_rel_local") or [0.0, 0.0, 0.0]
            cp = copy.deepcopy(p)
            cp["position_local_m"] = [com[0] + rel[0] + rl[0], com[1] + rel[1] + rl[1], com[2] + rel[2] + rl[2]]
            cp.pop("_free_rel_local", None)
            parts.append(cp)
        return parts

    def _analysis_from_pkg(self, pkg: Any) -> Dict[str, Any]:
        # prefer packaged analysis if present; otherwise derive a display-only parts list from documents (no physics)
        ana = getattr(pkg, "analysis", None)
        if isinstance(ana, dict) and isinstance(ana.get("parts"), list):
            return copy.deepcopy(ana)
        for attr in ("craft_analysis", "craft_json", "document"):
            obj = getattr(pkg, attr, None)
            if isinstance(obj, dict) and isinstance(obj.get("analysis"), dict):
                return copy.deepcopy(obj["analysis"])
        return {}

    def _query_craft_analysis_for_real(self) -> None:
        if self._driver is None:
            return
        try:
            resp = self._driver.query_sync({"query": "craft_analysis", "entity": 1}, timeout=2.0)
            if isinstance(resp, dict):
                ana = resp.get("analysis") if isinstance(resp.get("analysis"), dict) else resp
                if isinstance(ana, dict) and isinstance(ana.get("parts"), list):
                    self._analysis = copy.deepcopy(ana)
                    if self._scene is not None:
                        self._build_scene_initial()
        except Exception:
            pass

    def _build_scene_initial(self) -> None:
        parts = self._analysis.get("parts") if isinstance(self._analysis.get("parts"), list) else []
        self._parts_static = copy.deepcopy(parts)
        com = _vec(self._analysis.get("com_local_m"))
        self._com_cur = list(com)
        self._com_prev = list(com)
        self._com_render = list(com)
        self._last_scene_com = [999.0, 999.0, 999.0]
        self._hp_state = {}
        for p in parts:
            uid = int(p.get("uid", 0))
            self._hp_state[uid] = {"hp": _num(p.get("hp"), _num(p.get("max_hp"), 100.0)), "max_hp": _num(p.get("max_hp"), 100.0), "destroyed": False}
        self._rebuild_hp_model()
        self._build_free_parts_static()
        self._update_launch_geometry(parts, com)
        self._scene.load_v4_scene(parts, com, mode="flight", pad_top_y=self._pad_top_y, ground_y=self._ground_y)
        try:
            self._scene.camera.set_shake_enabled(False)
            self._scene._craft_fixed = True
        except Exception:
            pass
        self._last_scene_com = [999.0, 999.0, 999.0]
        self._position_frame = _vec(self._analysis.get("position_frame_m"), (0.0, 0.0, 0.0))
        self._telemetry = {}
        self._telemetry_rows = []
        self._update_telemetry()

    # ------------------------------------------------------------------ properties helpers
    def _toast(self, text: str, tone: str = "info") -> None:
        self._toast_text = str(text)
        self._toast_tone = str(tone)
        self._toast_serial += 1
        self.toastPosted.emit(self._toast_text, self._toast_tone)

    def _set_status(self, text: str, tone: str = "info") -> None:
        self._status = str(text)
        self._status_tone = str(tone)
        self.stateChanged.emit()

    # ---- properties (notify split: structural / HUD / planet)
    def _p_service_ready(self): return bool(self._service_ready)
    def _p_service_status(self): return self._service_status
    def _p_service_detail(self): return self._service_detail
    def _p_mock_mode(self): return bool(self.mock)
    def _p_title(self): return self._title
    def _p_from_design(self): return bool(self.from_design)
    def _p_view_mode(self): return self._view_mode
    def _p_is_ship_view(self): return self._view_mode == "ship"
    def _p_is_planet_view(self): return self._view_mode == "planet"
    def _p_paused(self): return bool(self._paused)
    def _p_time_scale(self): return float(self._time_scale)
    def _p_throttle(self): return float(self._throttle)
    def _p_stage_text(self): return f"第 {self._stage_index} 级 / 共 {max(1, len(self._analysis.get('stages') or []))} 级"
    def _p_stage_index(self): return int(self._stage_index)
    def _p_engine_active(self): return bool(self._engine_active)
    def _p_core_com_contract(self): return bool(self._core_com_contract)
    def _p_telemetry(self): return dict(self._telemetry)
    def _p_rows(self): return [dict(r) for r in self._telemetry_rows]
    def _p_engines_model(self): return copy.deepcopy(self._engines_model)
    def _g_hud_expanded(self): return bool(self._hud_expanded)
    def _g_throttle_core(self): return (None if self._throttle_core is None else float(self._throttle_core))
    def _g_launch_site(self): return dict(self._launch_site)
    def _g_free_assemblies(self): return [dict(a) for a in self._free_assemblies]
    hudExpanded = Property(bool, _g_hud_expanded, notify=hudChanged)
    throttleCore = Property("QVariant", _g_throttle_core, notify=hudChanged)
    launchSite = Property("QVariantMap", _g_launch_site, notify=hudChanged)
    freeAssemblies = Property("QVariantList", _g_free_assemblies, notify=hudChanged)

    def _p_ring_model(self): return copy.deepcopy(self._ring_model)
    def _p_hp_model(self): return copy.deepcopy(self._hp_model)
    def _p_events_model(self): return copy.deepcopy(self._events_model)
    def _p_status_text(self): return self._status
    def _p_status_tone(self): return self._status_tone
    def _p_toast_text(self): return self._toast_text
    def _p_toast_tone(self): return self._toast_tone
    def _p_toast_serial(self): return int(self._toast_serial)
    def _p_help_open(self): return bool(self._help_open)
    def _p_settings_open(self): return bool(self._settings_open)
    def _p_confirm_open(self): return bool(self._confirm_open)
    def _p_confirm_title(self): return self._confirm_title
    def _p_confirm_text(self): return self._confirm_text
    def _p_rebind_action(self): return self._rebind_action
    def _p_conflict_text(self): return self._conflict_text
    def _p_key_rows(self):
        return [dict(r) for r in self._input_map.help_rows()]
    def _p_help_rows(self): return self._input_map.help_rows()
    def _p_rings_visible(self): return bool(self._ring_visible)
    def _p_panel_items(self):
        out = []
        for pid, title in (("telemetry", "遥测"), ("data", "飞行数据"), ("hp", "部件 HP"), ("stage", "分级"), ("events", "事件流")):
            st = self._layout_store.state(pid)
            out.append({"id": pid, "title": title, "visible": bool(st.get("visible", True)), "collapsed": bool(st.get("collapsed", False))})
        return out
    def _p_panels_visible(self): return bool(self._panels_visible)
    def _p_input_editing(self): return bool(self._input_editing)
    def _p_trajectory_ready(self): return bool(self._trajectory_ready)
    def _p_trajectory_message(self): return self._trajectory_message
    def _p_trajectory_rows(self): return [dict(r) for r in self._trajectory_rows]
    def _p_planet_payload(self): return copy.deepcopy(self._planet_payload)
    def _p_planet_cam_pos(self): return list(self._planet_cam_pos)
    def _p_planet_cam_quat(self): return list(self._planet_cam_quat)
    def _p_earth_url(self): return self._earth_url
    def _p_planet_earth_radius(self): return float(self._planet_earth_radius)
    def _p_fps(self): return float(self._fps)
    def _p_anchor_max(self): return float(self._vanchor_max)

    def _g_scene_bridge(self):
        return self._scene.bridge if self._scene is not None else None

    serviceReady = Property(bool, _p_service_ready, notify=stateChanged)
    sceneBridge = Property("QVariant", _g_scene_bridge, notify=stateChanged)
    serviceStatus = Property(str, _p_service_status, notify=stateChanged)
    serviceDetail = Property(str, _p_service_detail, notify=stateChanged)
    mockMode = Property(bool, _p_mock_mode, notify=stateChanged)
    title = Property(str, _p_title, notify=stateChanged)
    fromDesign = Property(bool, _p_from_design, notify=stateChanged)
    viewMode = Property(str, _p_view_mode, notify=stateChanged)
    isShipView = Property(bool, _p_is_ship_view, notify=stateChanged)
    isPlanetView = Property(bool, _p_is_planet_view, notify=stateChanged)
    paused = Property(bool, _p_paused, notify=stateChanged)
    timeScale = Property(float, _p_time_scale, notify=hudChanged)
    throttle = Property(float, _p_throttle, notify=hudChanged)
    stageText = Property(str, _p_stage_text, notify=stateChanged)
    stageIndex = Property(int, _p_stage_index, notify=stateChanged)
    engineActive = Property(bool, _p_engine_active, notify=hudChanged)
    coreComContract = Property(bool, _p_core_com_contract, notify=hudChanged)
    telemetry = Property("QVariantMap", _p_telemetry, notify=hudChanged)
    telemetryRows = Property("QVariantList", _p_rows, notify=hudChanged)
    enginesModel = Property("QVariantList", _p_engines_model, notify=hudChanged)
    ringModel = Property("QVariantMap", _p_ring_model, notify=hudChanged)
    hpModel = Property("QVariantList", _p_hp_model, notify=stateChanged)
    eventsModel = Property("QVariantList", _p_events_model, notify=stateChanged)
    statusText = Property(str, _p_status_text, notify=stateChanged)
    statusTone = Property(str, _p_status_tone, notify=stateChanged)
    toastText = Property(str, _p_toast_text, notify=stateChanged)
    toastTone = Property(str, _p_toast_tone, notify=stateChanged)
    toastSerial = Property(int, _p_toast_serial, notify=stateChanged)
    helpOpen = Property(bool, _p_help_open, notify=stateChanged)
    settingsOpen = Property(bool, _p_settings_open, notify=stateChanged)
    confirmOpen = Property(bool, _p_confirm_open, notify=stateChanged)
    confirmTitle = Property(str, _p_confirm_title, notify=stateChanged)
    confirmText = Property(str, _p_confirm_text, notify=stateChanged)
    rebindAction = Property(str, _p_rebind_action, notify=stateChanged)
    conflictText = Property(str, _p_conflict_text, notify=stateChanged)
    keyRows = Property("QVariantList", _p_key_rows, notify=stateChanged)
    helpRows = Property("QVariantList", _p_help_rows, notify=stateChanged)
    ringsVisible = Property(bool, _p_rings_visible, notify=stateChanged)
    panelItems = Property("QVariantList", _p_panel_items, notify=stateChanged)
    panelsVisible = Property(bool, _p_panels_visible, notify=stateChanged)
    inputEditing = Property(bool, _p_input_editing, notify=stateChanged)
    trajectoryReady = Property(bool, _p_trajectory_ready, notify=planetChanged)
    trajectoryMessage = Property(str, _p_trajectory_message, notify=planetChanged)
    trajectoryRows = Property("QVariantList", _p_trajectory_rows, notify=planetChanged)
    planetPayload = Property("QVariantMap", _p_planet_payload, notify=planetChanged)
    planetCameraPos = Property("QVariantList", _p_planet_cam_pos, notify=planetChanged)
    planetCameraQuat = Property("QVariantList", _p_planet_cam_quat, notify=planetChanged)
    earthTextureUrl = Property(str, _p_earth_url, notify=stateChanged)
    planetEarthRadius = Property(float, _p_planet_earth_radius, notify=planetChanged)
    fps = Property(float, _p_fps, notify=hudChanged)
    anchorMaxErrorPx = Property(float, _p_anchor_max, notify=hudChanged)

    @Slot(int, int)
    def resizeScene(self, w: int, h: int) -> None:
        if self._scene is not None:
            try:
                self._scene.resize(int(w), int(h))
            except Exception:
                pass

    @property
    def layout_bridge(self):
        return self._layout

    @property
    def scene(self):
        return self._scene

    @property
    def input_state(self):
        return self._input_state

    @property
    def input_map(self):
        return self._input_map

    @property
    def settings(self):
        return self._settings

    @property
    def target_az_el_roll(self):
        return (self._target_az, self._target_el, self._target_roll)

    # ------------------------------------------------------------------ mock pull / real frame
    def _on_driver_frame(self, frame: Any) -> None:
        if frame is None:
            return
        try:
            derived = copy.deepcopy(getattr(frame, "derived", None) or {})
            events = [dict(e) if isinstance(e, dict) else e for e in (getattr(frame, "events", None) or [])]
            state = getattr(frame, "state", None)
            self._consume_derived(derived, events, state=state)
        except Exception as exc:
            self._driver_error_text = f"帧解析失败：{exc}"

    def _on_driver_error(self, msg: str) -> None:
        self._driver_error_text = str(msg)
        self._status = f"核心错误：{msg}"
        self._status_tone = "error"
        self.stateChanged.emit()

    def _pull_mock_state(self, first: bool = False) -> None:
        rt = self._mock_runtime
        if rt is None:
            return
        events = list(rt.events)
        rt.events = []
        derived = rt.derived()
        self._consume_derived(derived, events, state={"paused": rt.paused}, first=first)

    def _consume_derived(self, derived: Dict[str, Any], events: List[Any], *, state: Any = None, first: bool = False) -> None:
        self._derived = derived
        # com timeline
        new_com = _vec(derived.get("com_local_m"), (self._com_cur[0], self._com_cur[1], self._com_cur[2]))
        if first or not self._com_cur:
            self._com_prev = list(new_com)
            self._com_cur = list(new_com)
            self._com_render = list(new_com)
            self._com_alpha = 1.0
        else:
            if any(abs(new_com[i] - self._com_cur[i]) > 1e-7 for i in range(3)):
                self._com_prev = list(self._com_render) if self._com_alpha >= 0.999 else list(self._com_render)
                self._com_cur = list(new_com)
                self._com_alpha = 0.0
        if isinstance(derived.get("launch_site"), dict):
            self._launch_site = dict(derived["launch_site"])
        # v5: true throttle readback (only core value is authoritative for display)
        # v5 core contract: Derived.controls.throttle is the authoritative command/readback
        # (engines[].throttle is the runtime last-tick value and reads 0 before ignition).
        self._throttle_core = None
        engs0 = derived.get("engines") if isinstance(derived.get("engines"), list) else []
        if isinstance(derived.get("controls"), dict) and derived["controls"].get("throttle") is not None:
            try:
                self._throttle_core = max(0.0, min(1.0, float(derived["controls"]["throttle"])))
            except (TypeError, ValueError):
                self._throttle_core = None
        elif engs0 and isinstance(engs0[0], dict) and engs0[0].get("throttle") is not None:
            try:
                self._throttle_core = max(0.0, min(1.0, float(engs0[0]["throttle"])))
            except (TypeError, ValueError):
                self._throttle_core = None
        if self._throttle_core is not None:
            self._throttle = float(self._throttle_core)
        # v5 free assemblies from core Derived
        if isinstance(derived.get("assemblies"), list):
            self._free_assemblies = [copy.deepcopy(a) for a in derived["assemblies"] if isinstance(a, dict) and not a.get("primary")]
        self._position_frame = _vec(derived.get("position_frame_m"))
        if self._launch_position is None and fr.vec_len(self._position_frame) > 0.0:
            self._launch_position = list(self._position_frame)
        # Core attitude is craft-local -> ENU; convert exactly once here to render axes.
        self._quat_att = fr.attitude_render_from_core(derived)
        has_contract = ("com_local_m" in derived and "position_frame_m" in derived)
        self._core_com_contract = bool(derived.get("core_com_contract", has_contract) and has_contract)
        if not has_contract:
            self._v4_missing_fields = True
        self._sim_time = _num(derived.get("coordinate_time_s"), self._sim_time)
        # attitude target from core is authoritative when keys are not actively driving it
        tgt = derived.get("attitude_target") if isinstance(derived.get("attitude_target"), dict) else None
        if tgt is not None:
            att_keys = any(self._input_map.is_action_down(self._input_state, a) for a in ("pitch_down", "pitch_up", "yaw_left", "yaw_right", "roll_left", "roll_right"))
            if not att_keys:
                self._target_az = _num(tgt.get("azimuth_deg"), self._target_az)
                self._target_el = _num(tgt.get("elevation_deg"), self._target_el)
                self._target_roll = _num(tgt.get("roll_deg"), self._target_roll)
        # engines + active
        engs = derived.get("engines") if isinstance(derived.get("engines"), list) else []
        self._engine_active = any(bool(e.get("active")) for e in engs if isinstance(e, dict))
        # HP parts
        parts_ev = derived.get("parts") if isinstance(derived.get("parts"), list) else []
        changed = False
        if parts_ev:
            for row in parts_ev:
                if not isinstance(row, dict):
                    continue
                uid = int(row.get("uid", -1))
                rec = self._hp_state.setdefault(uid, {"hp": 100.0, "max_hp": 100.0, "destroyed": False})
                hp = _num(row.get("hp"), rec.get("hp", 100.0))
                max_hp = _num(row.get("max_hp"), rec.get("max_hp", 100.0))
                destroyed = bool(row.get("destroyed", hp <= 0.0))
                if abs(hp - _num(rec.get("hp"), -1.0)) > 1e-6 or destroyed != bool(rec.get("destroyed")) or abs(max_hp - _num(rec.get("max_hp"), -1.0)) > 1e-6:
                    changed = True
                rec.update({"hp": hp, "max_hp": max_hp, "destroyed": destroyed})
        if changed:
            self._rebuild_hp_model()
            self._hp_changed = True
        # events
        for ev in events or []:
            self._handle_event(ev, derived)
        self._update_telemetry()
        if changed:
            self.stateChanged.emit()

    def _rebuild_hp_model(self) -> None:
        names = {int(p.get("uid", 0)): str(p.get("name") or p.get("def")) for p in (self._analysis.get("parts") or [])}
        colors = {int(p.get("uid", 0)): str(p.get("color") or "#8A97A8") for p in (self._analysis.get("parts") or [])}
        out: List[Dict[str, Any]] = []
        for uid, rec in sorted(self._hp_state.items()):
            max_hp = max(1e-6, _num(rec.get("max_hp"), 100.0))
            hp = max(0.0, _num(rec.get("hp"), 0.0))
            frac = max(0.0, min(1.0, hp / max_hp))
            destroyed = bool(rec.get("destroyed", hp <= 0.0))
            if destroyed:
                status = "已损毁"
                bar = "#6B7280"
            elif frac < 0.35:
                status = "严重受损"
                bar = "#FF5D5D"
            elif frac < 0.7:
                status = "受损"
                bar = "#FFB347"
            else:
                status = "完好"
                bar = "#7CFFF2"
            out.append({
                "uid": uid, "name": names.get(uid, f"#{uid}"), "hp": round(hp, 1), "maxHp": round(max_hp, 1),
                "pct": round(frac * 100.0, 1), "destroyed": destroyed, "statusText": status, "barColor": bar,
                "color": "#5B626B" if destroyed else colors.get(uid, "#8A97A8"),
            })
        self._hp_model = out

    def _fx_now(self) -> float:
        return float(self._sim_time) if self.mock else time.monotonic()

    def _handle_event(self, ev: Any, derived: Dict[str, Any]) -> None:
        if isinstance(ev, dict):
            kind = str(ev.get("kind") or ev.get("event") or ev.get("type") or "")
            data = ev.get("data") if isinstance(ev.get("data"), dict) else ev
            eid = ev.get("id", ev.get("tick", 0))
        else:
            kind = str(getattr(ev, "kind", "") or getattr(ev, "type", ""))
            data = getattr(ev, "data", {}) if isinstance(getattr(ev, "data", {}), dict) else {}
            eid = getattr(ev, "id", 0)
        if not kind:
            return
        self._event_id += 1
        label, tone = EVENT_LABELS.get(kind, (kind, "#A8B3C1"))
        text = self._event_text(kind, data)
        row = {
            "id": self._event_id, "kind": kind, "label": label, "tone": tone,
            "text": text, "timeText": f"t={self._sim_time:6.2f}s",
        }
        self._events_model.insert(0, row)
        self._events_model = self._events_model[:48]
        # one-shot FX from real core events only
        if kind in ("GroundContact", "GroundImpact"):
            self._spawn_ground_fx(kind, data)
        elif kind == "Explosion":
            self._spawn_explosion_fx(data)
        elif kind == "PartDestroyed":
            uid = int(_num(data.get("uid"), -1))
            if uid in self._hp_state:
                self._hp_state[uid]["destroyed"] = True
                self._hp_state[uid]["hp"] = 0.0
            self._rebuild_hp_model()
        elif kind == "PartDamaged":
            uid = int(_num(data.get("uid"), -1))
            if uid in self._hp_state:
                self._hp_state[uid]["hp"] = _num(data.get("hp"), self._hp_state[uid]["hp"])
                self._hp_state[uid]["max_hp"] = _num(data.get("max_hp"), self._hp_state[uid]["max_hp"])
            self._rebuild_hp_model()
        elif kind in ("StageActivated", "StageActivate"):
            idx = int(_num(data.get("stage"), self._stage_index))
            self._stage_index = max(1, idx)
            self._stage_armed_ignited = True

    def _event_text(self, kind: str, data: Dict[str, Any]) -> str:
        def uid_name(uid: int) -> str:
            for p in self._analysis.get("parts") or []:
                if int(p.get("uid", -1)) == uid:
                    return f"#{uid} {p.get('name')}"
            return f"#{uid}"
        if kind == "PartDamaged":
            uid = int(_num(data.get("uid"), -1))
            return f"{uid_name(uid)} HP {_fmt(data.get('hp'), 1)}/{_fmt(data.get('max_hp'), 1)}（-{_fmt(data.get('damage'), 1)}，{data.get('cause', '')}）"
        if kind == "PartDestroyed":
            uid = int(_num(data.get("uid"), -1))
            return f"{uid_name(uid)} 损毁（{data.get('cause', '')}）"
        if kind == "Explosion":
            uid = int(_num(data.get("uid"), -1))
            return f"{uid_name(uid)} 爆炸 · 参考半径 {_fmt(data.get('radius_m'), 2)} m · 推进剂 {_fmt(data.get('propellant_mass_kg'), 1)} kg"
        if kind in ("GroundContact", "GroundImpact"):
            pts = data.get("points") if isinstance(data.get("points"), list) else []
            spd = data.get("impact_speed_m_s", data.get("normal_impact_speed_m_s"))
            aid = data.get("assembly_id")
            if data.get("free_assembly") or (aid is not None and int(_num(aid, 0)) != 0):
                return f"自由集合体 #{aid} 触地 · 速度 {_fmt(spd, 2)} m/s"
            return f"接触点 {len(pts)} · 速度 {_fmt(spd, 2)} m/s"
        if kind == "Landed":
            return f"落稳 · 倾角 {_fmt(data.get('tilt_deg'), 2)}°"
        if kind in ("StageActivated", "StageActivate"):
            return f"第 {data.get('stage', '?')} 级已激活"
        if kind == "EngineIgnited":
            return f"发动机 {data.get('uid', '')} 点火"
        if kind == "EngineShutdown":
            return f"发动机 {data.get('uid', '')} 关机"
        if kind == "StructuralBreakup":
            return str(data.get("reason") or data.get("cause") or "结构断裂")
        if kind == "ComponentSeparated":
            return f"部件 #{data.get('uid', '?')} 分离"
        keys = [k for k in ("reason", "cause", "message", "speed_m_s", "altitude_m") if k in data]
        if keys:
            return ", ".join(f"{k}={data[k]}" for k in keys)
        return ""

    # ------------------------------------------------------------------ one-shot FX
    def _spawn_ground_fx(self, kind: str, data: Dict[str, Any]) -> None:
        pts = data.get("points") if isinstance(data.get("points"), list) else []
        rng = random.Random(self._event_id * 7919 + len(pts))
        com = self._com_render if self._com_render else self._com_cur
        n = 0
        for pt in pts:
            if not isinstance(pt, dict):
                continue
            local = pt.get("position_local_m")
            if not (isinstance(local, (list, tuple)) and len(local) >= 3):
                local = pt.get("position_body_frame_m")
            if not (isinstance(local, (list, tuple)) and len(local) >= 3):
                continue
            base = (float(local[0]) - com[0], float(local[1]) - com[1], float(local[2]) - com[2])
            # dust puffs
            for j in range(4):
                ang = rng.uniform(0.0, 2.0 * math.pi)
                sp = rng.uniform(0.8, 2.6)
                self._fx.append({
                    "type": "dust", "t0": self._fx_now() + rng.uniform(0.0, 0.06), "life": rng.uniform(0.8, 1.5),
                    "pos": (base[0] + rng.uniform(-0.15, 0.15), base[1] + 0.08, base[2] + rng.uniform(-0.15, 0.15)),
                    "vel": (math.cos(ang) * sp, rng.uniform(0.5, 1.8), math.sin(ang) * sp),
                    "r0": rng.uniform(0.10, 0.2), "r1": rng.uniform(0.55, 1.0),
                    "color": rng.choice(["#B9AD98", "#9C917E", "#CFC5B5"]), "opacity": 0.42,
                })
            # sparks
            for j in range(5):
                ang = rng.uniform(0.0, 2.0 * math.pi)
                sp = rng.uniform(3.5, 9.0)
                self._fx.append({
                    "type": "spark", "t0": self._fx_now(), "life": rng.uniform(0.28, 0.55),
                    "pos": base, "vel": (math.cos(ang) * sp, rng.uniform(1.5, 5.0), math.sin(ang) * sp),
                    "r0": 0.045, "r1": 0.02, "color": rng.choice(["#FFE08A", "#FFB347", "#FF7A2E"]), "opacity": 0.95,
                })
            n += 1
        if n:
            self._fx_active = True

    def _spawn_explosion_fx(self, data: Dict[str, Any]) -> None:
        local = data.get("position_local_m")
        com = self._com_render if self._com_render else self._com_cur
        if isinstance(local, (list, tuple)) and len(local) >= 3:
            c = (float(local[0]) - com[0], float(local[1]) - com[1], float(local[2]) - com[2])
        else:
            pf = data.get("position_frame_m")
            rel = None
            if isinstance(pf, (list, tuple)) and len(pf) >= 3:
                disp = fr.scene_offset_from_frames(pf, self._position_frame)
                rel = (-disp[0], -disp[1], -disp[2])
                if fr.vec_len(_vec(pf)) < 1e5 and fr.vec_len(self._position_frame) < 1e5:
                    rel = (float(pf[0]) - self._position_frame[0], float(pf[1]) - self._position_frame[1], float(pf[2]) - self._position_frame[2])
            if rel is None:
                # Core v5 Explosion may omit position_frame_m; locate the exploding part
                # from the core analysis position_local_m (or fall back to craft COM local).
                uid = int(_num(data.get("uid"), -1))
                for p in self._analysis.get("parts") or []:
                    if int(_num(p.get("uid"), -1)) == uid:
                        lp = _vec(p.get("position_local_m"))
                        rel = (lp[0] - com[0], lp[1] - com[1], lp[2] - com[2])
                        break
            c = rel if rel is not None else (0.0, 0.0, 0.0)
        # radius_m is the core's blast/hazard reference radius (tens of metres for a
        # propellant tank); the local fireball visual is deliberately clamped so it
        # stays a localized effect around the craft instead of enclosing the camera.
        R_raw = max(0.8, _num(data.get("radius_m"), 2.0))
        R = max(0.8, min(R_raw, 2.6))
        rng = random.Random(self._event_id * 104729 + 17)
        t0 = self._fx_now()
        # fireball: expanding one-shot spheres
        for j in range(8):
            off = (rng.uniform(-0.25, 0.25) * R, rng.uniform(-0.15, 0.35) * R, rng.uniform(-0.25, 0.25) * R)
            self._fx.append({
                "type": "fireball", "t0": t0 + rng.uniform(0.0, 0.10), "life": rng.uniform(0.55, 0.95),
                "pos": (c[0] + off[0], c[1] + off[1], c[2] + off[2]),
                "vel": (off[0] * 0.8, 1.2 + off[1] * 0.5, off[2] * 0.8),
                "r0": 0.22 * R, "r1": rng.uniform(0.55, 0.95) * R,
                "color": rng.choice(["#FFF1B0", "#FFC04D", "#FF8A2B", "#F05A28"]), "opacity": 0.95,
            })
        # smoke column
        for j in range(10):
            off = (rng.uniform(-0.35, 0.35) * R, rng.uniform(0.1, 0.6) * R, rng.uniform(-0.35, 0.35) * R)
            self._fx.append({
                "type": "smoke", "t0": t0 + rng.uniform(0.08, 0.35), "life": rng.uniform(1.6, 2.8),
                "pos": (c[0] + off[0], c[1] + off[1], c[2] + off[2]),
                "vel": (off[0] * 0.9, rng.uniform(1.4, 2.8), off[2] * 0.9),
                "r0": 0.30 * R, "r1": rng.uniform(0.9, 1.5) * R,
                "color": rng.choice(["#555B63", "#6D747D", "#484E56"]), "opacity": 0.55,
            })
        # debris shards
        for j in range(14):
            th = rng.uniform(0.0, 2.0 * math.pi)
            elev = rng.uniform(0.25, 1.15)
            sp = rng.uniform(5.0, 15.0)
            v = (math.cos(th) * math.cos(elev) * sp, math.sin(elev) * sp, math.sin(th) * math.cos(elev) * sp)
            self._fx.append({
                "type": "debris", "t0": t0 + rng.uniform(0.0, 0.06), "life": rng.uniform(1.6, 2.6),
                "pos": (c[0] + rng.uniform(-0.15, 0.15), c[1] + rng.uniform(-0.1, 0.2), c[2] + rng.uniform(-0.15, 0.15)),
                "vel": v, "r0": rng.uniform(0.05, 0.11), "r1": rng.uniform(0.04, 0.08),
                "color": rng.choice(["#3A3F45", "#5A6068", "#8A4B2A", "#25282C"]), "opacity": 1.0,
            })
        self._fx_active = True

    def _update_fx_shapes(self, dt: float) -> None:
        if not self._fx:
            if self._fx_active:
                self._fx_active = False
                self._last_fx_sig = ""
                if self._scene is not None:
                    self._scene.set_markers([])
            return
        now = self._fx_now()
        alive: List[Dict[str, Any]] = []
        shapes: List[Dict[str, Any]] = []
        for p in self._fx:
            age = now - float(p["t0"])
            life = float(p["life"])
            if age < 0.0:
                alive.append(p)
                continue
            if age > life:
                continue
            alive.append(p)
            u = max(0.0, min(1.0, age / life))
            v = p["vel"]
            g = -4.5 if p["type"] in ("debris", "spark") else (0.0 if p["type"] != "smoke" else 0.0)
            px = p["pos"][0] + v[0] * age
            py = p["pos"][1] + v[1] * age + 0.5 * g * age * age
            pz = p["pos"][2] + v[2] * age
            r = p["r0"] + (p["r1"] - p["r0"]) * (u if p["type"] in ("fireball", "smoke", "dust") else 0.0)
            if p["type"] == "spark":
                r = p["r0"] * (1.0 - 0.6 * u)
            if p["type"] == "debris":
                r = p["r0"] * (1.0 - 0.3 * u)
            if p["type"] == "fireball":
                op = p["opacity"] * max(0.0, 1.0 - u) ** 0.8
            elif p["type"] == "smoke":
                op = p["opacity"] * (1.0 - u) ** 0.9
            elif p["type"] == "dust":
                op = p["opacity"] * (1.0 - u) ** 0.7
            else:
                op = p["opacity"] * max(0.0, 1.0 - u)
            if op <= 0.012:
                continue
            if p["type"] == "debris":
                ss = sa._shape_box((px, py, pz), (r * 2.0, r * 1.2, r * 2.0), p["color"], opacity=round(op, 3), unlit=True, euler=(age * 240.0, age * 170.0, 0.0))
            else:
                ss = sa._shape_sphere((px, py, pz), r * 2.0, p["color"], opacity=round(op, 3), unlit=True, e=0.35)
            shapes.append(ss)
        self._fx = alive
        sig = json.dumps(shapes, ensure_ascii=False, separators=(",", ":"))
        if sig != self._last_fx_sig and self._scene is not None:
            self._last_fx_sig = sig
            self._scene.set_markers(shapes)

    # ------------------------------------------------------------------ telemetry / scene update
    def _update_telemetry(self) -> None:
        d = self._derived or {}
        engs = d.get("engines") if isinstance(d.get("engines"), list) else []
        e0 = engs[0] if engs and isinstance(engs[0], dict) else {}
        throttle_core = self._throttle_core
        if throttle_core is None:
            throttle_core = _num(e0.get("throttle"), 0.0) if e0 else 0.0
        active = bool(e0.get("active", self._engine_active))
        alt = _num(d.get("altitude_m"), 0.0)
        spd = _num(d.get("speed_m_s"), 0.0)
        vs = _num(d.get("vertical_speed_m_s"), 0.0)
        mass = _num(d.get("total_mass_kg", d.get("mass_kg")), 0.0)
        prop_raw: Optional[float] = None
        if d.get("propellant_mass_kg") is not None:
            prop_raw = _num(d.get("propellant_mass_kg"), 0.0)
        elif isinstance(d.get("resources"), dict):
            vals = [r for r in d["resources"].values() if isinstance(r, dict) and r.get("amount") is not None]
            if vals:
                prop_raw = sum(_num(r.get("amount"), 0.0) for r in vals)
        prop = prop_raw
        att = fr.attitude_render_from_core(d)
        nose = _quat_rotate(att, (0.0, 1.0, 0.0))
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, nose[1]))))
        mods = ""
        engines_model: List[Dict[str, Any]] = []
        for e in engs:
            if not isinstance(e, dict):
                continue
            uid = int(_num(e.get("uid"), -1))
            pe = _num(e.get("exit_pressure_pa"), 0.0)
            pa = _num(e.get("ambient_pressure_pa"), 0.0)
            ratio = pe / max(1.0, pa) if pa > 0 else 0.0
            engines_model.append({
                "uid": uid, "active": bool(e.get("active")), "activeText": "燃烧中" if e.get("active") else "未点火",
                "throttle": round(_num(e.get("throttle"), 0.0), 3),
                "gimbal": round(math.hypot(_num(e.get("gimbal_pitch_deg"), 0.0), _num(e.get("gimbal_yaw_deg"), 0.0)), 3),
                "gimbalPitch": round(_num(e.get("gimbal_pitch_deg"), 0.0), 3),
                "gimbalYaw": round(_num(e.get("gimbal_yaw_deg"), 0.0), 3),
                "pressureRatio": round(ratio, 3), "exitPressure": round(pe, 1), "ambientPressure": round(pa, 1),
                "thrust": round(_num(e.get("thrust_n"), 0.0), 1),
                "color": "#FF9A3D" if e.get("active") else "#8A97A8",
            })
        self._engines_model = engines_model
        self._telemetry = {
            "altitude": alt, "altitudeText": f"{alt:,.1f} m",
            "speed": spd, "speedText": f"{spd:,.1f} m/s",
            "verticalSpeed": vs, "verticalSpeedText": f"{vs:+,.2f} m/s",
            "mass": mass, "massText": f"{mass:,.1f} kg",
            "propellant": prop, "propellantText": (f"{prop:,.1f} kg" if prop is not None else "—（核心未提供）"),
            "time": self._sim_time, "timeText": f"T+{self._sim_time:,.2f} s",
            "tilt": tilt, "tiltText": f"{tilt:,.2f}°",
            "throttle": (self._throttle_core if self._throttle_core is not None else self._throttle),
            "throttleText": (f"{self._throttle_core * 100.0:,.0f}%" if self._throttle_core is not None else ("待发/已设定" if active else "待发")),
            "throttleReadbackKnown": self._throttle_core is not None,
            "coreThrottle": (0.0 if throttle_core is None else throttle_core),
            "engineActive": active,
            "engineStatusText": ("发动机燃烧中" if active else ("已设定油门，待点火" if self._throttle_core is not None and self._throttle_core > 0.01 else "发动机关闭")),
            "surfaceSpeedText": f"{_num(d.get('surface_speed_m_s', spd), 0.0):,.1f} m/s",
            "orbitalSpeedText": ("—" if d.get("orbital_speed_m_s") is None else f"{_num(d.get('orbital_speed_m_s'), 0.0):,.1f} m/s"),
            "verticalSpeedSignedText": f"{vs:+,.2f} m/s",
            "headingText": f"{(math.degrees(math.atan2(nose[0], -nose[2])) % 360.0):.0f}°",
            "verticalSpeedValue": vs,
            "engineAccent": "#FF9A3D" if active else "#8A97A8",
            "controlAuthority": bool(d.get("control_authority", True)),
            "controlAuthorityText": "飞控可用" if d.get("control_authority", True) else "失去控制权限（控制舱损毁）",
            "coreComContract": self._core_com_contract,
            "coreComText": "com_local_m + position_frame_m 已由核心提供" if self._core_com_contract else "核心 v4 质心/位置字段缺失（core_com_contract=false）",
            "comLocalText": f"({self._com_cur[0]:.3f}, {self._com_cur[1]:.3f}, {self._com_cur[2]:.3f}) m",
            "positionText": f"({self._position_frame[0]:.2f}, {self._position_frame[1]:.2f}, {self._position_frame[2]:.2f}) m",
            "targetAz": round(self._target_az % 360.0, 1), "targetEl": round(self._target_el, 1), "targetRoll": round(self._target_roll, 1),
            "targetText": f"az {self._target_az % 360.0:.1f}° · el {self._target_el:.1f}° · roll {self._target_roll:.1f}°",
            "gimbalText": "—" if not engines_model else f"{engines_model[0]['gimbal']:.2f}°",
            "pressureText": "—" if not engines_model else f"Pe/Pa {engines_model[0]['pressureRatio']:.3f}",
            "fpsText": f"{self._fps:.0f} FPS",
        }
        rows: List[Dict[str, str]] = []
        for label, value in (
            ("高度", self._telemetry["altitudeText"]),
            ("速度", self._telemetry["speedText"]),
            ("垂直速度", self._telemetry["verticalSpeedText"]),
            ("倾角", self._telemetry["tiltText"]),
            ("油门", self._telemetry["throttleText"]),
            ("质量", self._telemetry["massText"]),
            ("推进剂", self._telemetry["propellantText"]),
            ("总时间", self._telemetry["timeText"]),
            ("姿态目标", self._telemetry["targetText"]),
            ("摆管角", self._telemetry["gimbalText"]),
            ("出口/环境压比", self._telemetry["pressureText"]),
            ("质心 com_local", self._telemetry["comLocalText"]),
            ("位置 position_frame", self._telemetry["positionText"]),
        ):
            rows.append({"label": label, "value": value})
        self._telemetry_rows = rows

    def _update_hp_colors_refresh(self) -> None:
        """Refresh scene parts with HP-tinted colors; destroyed parts are removed from 3D."""
        if self._scene is None:
            return
        parts = []
        for p in self._scene_parts_with_free():
            uid = int(p.get("uid", 0))
            rec = self._hp_state.get(uid)
            if rec and rec.get("destroyed"):
                # Destroyed parts are gone from the world: keep their HP row in the panel,
                # but never leave a grey corpse glued to the live rocket.
                continue
            if rec:
                max_hp = max(1e-6, _num(rec.get("max_hp"), 100.0))
                frac = _num(rec.get("hp"), max_hp) / max_hp
                if frac < 0.7:
                    p["color"] = "#C96A4A" if frac >= 0.35 else "#A8483F"
            parts.append(p)
        com = self._com_render
        self._scene.refresh_v4_parts(parts, com, pad_top_y=self._pad_top_y, ground_y=self._ground_y)
        self._last_scene_com = list(com)
        self._hp_changed = False

    def _update_scene_visuals(self, dt: float) -> None:
        sc = self._scene
        # Advance the COM RenderClock interpolation here so every visual update
        # (timer tick, evidence loop, or test harness) sees a time-consistent COM.
        if self._com_alpha < 1.0:
            self._com_alpha = min(1.0, self._com_alpha + max(0.0, dt) * 60.0)
            a = self._com_alpha
            self._com_render = [
                self._com_prev[i] + (self._com_cur[i] - self._com_prev[i]) * a for i in range(3)
            ]
        else:
            self._com_render = list(self._com_cur)
        if sc is None:
            return
        # Planet view: the ship Scene3D is hidden (its View3D is not rendered).
        # Do not mutate hidden 3D bindings (plumes / parts / pose / gizmo) while
        # the planet View3D is active — on Qt 6.12 an fxChanged re-entrancy during
        # grabWindow() with a hidden Scene3D crashed the render thread.  Simulation,
        # HP/telemetry and trajectory polling continue normally.
        if self._view_mode == "planet":
            if self._sim_time - self._trajectory_last_poll >= 0.5:
                self._refresh_trajectory(silent=True)
            return
        need_parts = self._hp_changed or any(abs(self._com_render[i] - self._last_scene_com[i]) > 2e-5 for i in range(3))
        f_sig = json.dumps([[a.get("id"), a.get("alive"), a.get("position_frame_m")] for a in self._free_assemblies], separators=(",", ":"))
        if f_sig != self._free_scene_sig:
            self._free_scene_sig = f_sig
            need_parts = True
        if need_parts and getattr(self, "_parts_static", None):
            self._update_hp_colors_refresh()
        # rocket pose: origin fixed at instantaneous COM; attitude from core; world offset = -position_frame
        world_off = fr.scene_offset_from_frames(self._position_frame, self._launch_position)
        pose_sig = (tuple(round(x, 6) for x in self._quat_att), tuple(round(x, 4) for x in world_off))
        if pose_sig != self._last_pose_sig:
            self._last_pose_sig = pose_sig
            sc.set_v4_rocket_pose(self._quat_att, world_off)
        # engines: strict core gimbal/dir use
        engs = self._derived.get("engines") if isinstance(self._derived.get("engines"), list) else []
        engine_visual: List[Dict[str, Any]] = []
        plume_payload: List[Dict[str, Any]] = []
        com = self._com_render
        for e in engs:
            if not isinstance(e, dict):
                continue
            uid = int(_num(e.get("uid"), -1))
            exhaust = _vec(e.get("exhaust_dir_local"), (0.0, -1.0, 0.0))
            if fr.vec_len(exhaust) < 1e-6:
                exhaust = (0.0, -1.0, 0.0)
            q_exh = fr.engine_exhaust_quat(exhaust)
            engine_visual.append({"uid": uid, "rot": [round(q_exh[0], 6), round(q_exh[1], 6), round(q_exh[2], 6), round(q_exh[3], 6)]})
            active = bool(e.get("active"))
            env_cur = self._dl.get(uid, {}).get("env", 0.0)
            env_new = plume_model.step_envelope(env_cur, 1.0 if active else 0.0, dt)
            self._dl[uid] = {"env": env_new}
            if env_new > 0.01:
                pv = plume_model.plume_from_engine(e, env_new)
                pv_dict = pv.to_dict()
                shapes = primitives.plume_shapes(pv_dict, exit_y=0.0, step=6)
                exit_local = _vec(e.get("nozzle_exit_local_m"), (0.0, -1.0, 0.0))
                pos = (exit_local[0] - com[0], exit_local[1] - com[1], exit_local[2] - com[2])
                plume_payload.append({
                    "uid": uid, "pos": [round(pos[0], 5), round(pos[1], 5), round(pos[2], 5)],
                    "rot": [round(q_exh[0], 6), round(q_exh[1], 6), round(q_exh[2], 6), round(q_exh[3], 6)],
                    "shapes": shapes, "regime": pv.regime, "smoke": round(float(pv.smoke), 3),
                    "pressureRatio": round(_num(pv_dict.get("pressureRatio"), 0.0), 3),
                })
        if engine_visual:
            sc.push_engines(engine_visual)
        plume_sig = json.dumps(plume_payload, ensure_ascii=False, separators=(",", ":"))
        if plume_sig != self._last_plume_sig:
            self._last_plume_sig = plume_sig
            sc.push_plumes(plume_payload)
            sc.set_smoke(max((_num(p.get("smoke"), 0.0) for p in plume_payload), default=0.0))
        # rings / gizmo
        self._rebuild_gizmo()
        # fx
        self._update_fx_shapes(dt)
        # planet refresh if in planet view
        if self._view_mode == "planet" and self._sim_time - self._trajectory_last_poll >= 0.5:
            self._refresh_trajectory(silent=True)

    def _rebuild_gizmo(self, force: bool = False) -> None:
        sc = self._scene
        if sc is None:
            return
        try:
            if not self._ring_visible:
                self._gizmo = None
                if self._ring_sig != "hidden":
                    self._ring_sig = "hidden"
                    sc.set_rings_json("{}")
                return
            cam = sc.gizmo_camera()
            corner = sc.bounds_corner_radius() if hasattr(sc, "bounds_corner_radius") else max(1.0, float(getattr(sc.camera, "scene_radius", 2.0)))
            radius = gizmo.ring_radius_for(corner, float(self._settings.option("ring_radius_scale")))
            az = self._target_az % 360.0
            el = max(-90.0, min(90.0, self._target_el))
            geom = gizmo.build_gizmo((0.0, 0.0, 0.0), radius, cam, az, el, segments=128)
            self._gizmo = geom
            flat = []
            for v in (cam.position, cam.forward, cam.right, cam.up, cam.fov_deg, cam.width, cam.height):
                if isinstance(v, (tuple, list)):
                    flat.extend(round(float(x), 4) for x in v)
                else:
                    flat.append(round(float(v), 4))
            sig = (round(az, 3), round(el, 3), round(radius, 4), tuple(flat))
            if force or sig != self._ring_sig:
                self._ring_sig = sig
                self._ring_model = geom.to_qml()
                sc.set_rings_json(json.dumps(self._ring_model, ensure_ascii=False, separators=(",", ":")))
        except Exception:
            self._gizmo = None

    # ------------------------------------------------------------------ tick
    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = max(0.001, min(0.05, now - self._last_t))
        self._last_t = now
        self._last_dt = dt
        self._frame_count += 1
        if now - self._fps_window_start >= 0.5:
            self._fps = self._frame_count / max(1e-6, now - self._fps_window_start)
            self._frame_count = 0
            self._fps_window_start = now
        if self._mock_runtime is not None and not self._paused:
            rt = self._mock_runtime
            try:
                self._apply_continuous_inputs(dt * self._time_scale)
                rt.advance(dt * self._time_scale)
                self._pull_mock_state()
            except Exception as exc:
                self._driver_error_text = f"mock 推进失败：{exc}"
        elif self._driver is not None and not self._paused:
            try:
                self._apply_continuous_inputs(dt)
            except Exception:
                pass
        if self._scene is not None:
            try:
                moved = self._scene.tick(dt)
            except Exception:
                moved = False
            if moved:
                self._rebuild_gizmo()
            self._update_scene_visuals(dt)
        if self._vanchor_active:
            self._sample_anchor_internal()
        self._update_telemetry()
        self.hudChanged.emit()

    # ------------------------------------------------------------------ slots / actions
    @Slot()
    def gotoHome(self) -> None:
        if self.shell is not None:
            self.shell.goto("home")

    @Slot()
    def backToDesign(self) -> None:
        if self.shell is not None:
            self.shell.goto("design", open_path=self.craft_path or None)

    @Slot()
    def toggleViewMode(self) -> None:
        self.setViewMode("planet" if self._view_mode == "ship" else "ship")

    @Slot(str)
    def setViewMode(self, mode: str) -> None:
        mode = "planet" if str(mode) == "planet" else "ship"
        if mode == self._view_mode:
            return
        self._view_mode = mode
        if mode == "planet":
            self._ensure_earth_texture()
            self._refresh_trajectory(silent=False)
            self._compute_planet_payload()
        else:
            # ship camera was never modified while in planet view
            if self._scene is not None:
                self._scene.camera.reset(snap=False)
                self._scene.reset_view(snap=False)
            self._rebuild_gizmo()
        self.stateChanged.emit()
        self.planetChanged.emit()

    def _ensure_earth_texture(self) -> None:
        if self._earth_url:
            return
        try:
            p = v4geo.ensure_earth_texture()
            self._earth_url = Path(p).resolve().as_uri()
            self.stateChanged.emit()
        except Exception:
            self._earth_url = ""

    def _refresh_trajectory(self, silent: bool = False) -> None:
        self._trajectory_last_poll = self._sim_time
        try:
            if self.mock and self._mock_runtime is not None:
                raw = self._mock_runtime.query_sync({"query": "trajectory", "entity": 1, "history_seconds": 600.0}) or {}
            elif self._driver is not None:
                raw = self._driver.query_sync({"query": "trajectory", "entity": 1, "history_seconds": 600.0}, timeout=2.0) or {}
            else:
                raw = {}
        except Exception:
            raw = {}
        if isinstance(raw, dict) and isinstance(raw.get("trajectory"), dict):
            raw = raw["trajectory"]
        self._trajectory_raw = raw if isinstance(raw, dict) else {}
        self._parse_trajectory()
        if self._view_mode == "planet":
            self._compute_planet_payload()
            self.planetChanged.emit()
        elif not silent:
            self.planetChanged.emit()

    def _parse_trajectory(self) -> None:
        raw = self._trajectory_raw or {}
        ok = bool(raw) and isinstance(raw.get("position_eci_m"), (list, tuple)) and bool(raw.get("earth_radius_m", None) is not None)
        self._trajectory_ready = ok
        if raw and raw.get("earth_radius_m") is not None:
            self._planet_earth_radius = max(1.0, _num(raw.get("earth_radius_m"), 6371000.0))
        if not ok:
            self._trajectory_message = "轨迹服务未就绪（核心未返回 trajectory 查询结果）"
            self._trajectory_rows = [{"label": "状态", "value": "轨迹服务未就绪"}]
            return
        self._trajectory_message = ""
        alt = _num(raw.get("altitude_m"), 0.0)
        spd = _num(raw.get("speed_m_s"), 0.0)
        apo = _num(raw.get("apoapsis_altitude_m", raw.get("apo_altitude_m", raw.get("apo"))), 0.0)
        peri = _num(raw.get("periapsis_altitude_m", raw.get("peri_altitude_m", raw.get("peri"))), 0.0)
        hist = raw.get("history") if isinstance(raw.get("history"), list) else []
        pred = raw.get("predicted") if isinstance(raw.get("predicted"), list) else []
        self._trajectory_rows = [
            {"label": "高度", "value": f"{alt:,.1f} m"},
            {"label": "速度", "value": f"{spd:,.1f} m/s"},
            {"label": "远地点高度", "value": f"{apo:,.1f} m"},
            {"label": "近地点高度", "value": f"{peri:,.1f} m"},
            {"label": "历史 / 预测采样", "value": f"{len(hist)} / {len(pred) if pred else '不可用'}"},
        ]

    def _planet_cam_basis(self, yaw: float, pitch: float, dist: float):
        y = math.radians(yaw)
        p = math.radians(pitch)
        cp = math.cos(p)
        back = (math.sin(y) * cp, math.sin(p), math.cos(y) * cp)
        pos = (back[0] * dist, back[1] * dist, back[2] * dist)
        fwd = (-back[0], -back[1], -back[2])
        # right = normalize(cross(fwd, +Y))
        rx = fwd[1] * 0.0 - fwd[2] * 1.0
        ry = fwd[2] * 0.0 - fwd[0] * 0.0
        rz = fwd[0] * 1.0 - fwd[1] * 0.0
        rn = math.sqrt(rx * rx + ry * ry + rz * rz)
        if rn < 1e-9:
            rx, ry, rz, rn = 1.0, 0.0, 0.0, 1.0
        right = (rx / rn, ry / rn, rz / rn)
        ux = right[1] * fwd[2] - right[2] * fwd[1]
        uy = right[2] * fwd[0] - right[0] * fwd[2]
        uz = right[0] * fwd[1] - right[1] * fwd[0]
        up = (ux, uy, uz)
        return pos, fwd, right, up

    def _compute_planet_payload(self) -> None:
        R = self._planet_earth_radius
        yaw, pitch, dist = self._planet_yaw, self._planet_pitch, self._planet_dist
        pos, fwd, right, up = self._planet_cam_basis(yaw, pitch, dist)
        self._planet_cam_pos = [round(v, 6) for v in pos]
        # Qt Quick 3D camera quat (looks down -Z): columns right, up, back(-fwd)
        back = (-fwd[0], -fwd[1], -fwd[2])
        mat = ((right[0], up[0], back[0]), (right[1], up[1], back[1]), (right[2], up[2], back[2]))
        q = _quat_from_mat(mat)
        self._planet_cam_quat = [round(v, 6) for v in q]
        w, h = float(self._width), float(self._height)
        f = 0.5 * h / math.tan(math.radians(self._planet_fov) * 0.5)

        def norm_eci(pt: Any) -> Optional[Tuple[float, float, float]]:
            v = _vec(pt, (0.0, 0.0, 0.0))
            return (v[0] / R, v[1] / R, v[2] / R)

        def project_disp(p: Tuple[float, float, float], offset=(0.0, 0.5, 0.0)) -> Optional[List[float]]:
            rel = (p[0] - pos[0], p[1] - pos[1], p[2] - pos[2])
            depth = rel[0] * fwd[0] + rel[1] * fwd[1] + rel[2] * fwd[2]
            if depth <= 0.02:
                return None
            x = rel[0] * right[0] + rel[1] * right[1] + rel[2] * right[2]
            y = rel[0] * up[0] + rel[1] * up[1] + rel[2] * up[2]
            return [round(0.5 * w + f * x / depth + offset[0] * 0.0, 2), round(0.5 * h - f * y / depth, 2)]

        def polyline(points: List[Any]) -> List[List[List[float]]]:
            lines: List[List[List[float]]] = []
            cur: List[List[float]] = []
            for it in points:
                if not isinstance(it, dict):
                    continue
                pe = norm_eci(it.get("position_eci_m"))
                if pe is None:
                    continue
                xy = project_disp(pe)
                if xy is None:
                    if len(cur) >= 2:
                        lines.append(cur)
                    cur = []
                    continue
                cur.append(xy)
            if len(cur) >= 2:
                lines.append(cur)
            return lines

        raw = self._trajectory_raw if self._trajectory_ready else {}
        hist = raw.get("history") if isinstance(raw.get("history"), list) else []
        pred = raw.get("predicted") if isinstance(raw.get("predicted"), list) else []
        alt_now = _num(raw.get("altitude_m"), _num((self._derived or {}).get("altitude_m"), 0.0)) if raw else _num((self._derived or {}).get("altitude_m"), 0.0)
        low_local = bool(self._trajectory_ready and alt_now < 50000.0 and (hist or pred))
        mode_name = "globe"
        exaggeration = 1
        inset: Dict[str, Any] = {}
        labels_override: Optional[List[Dict[str, Any]]] = None
        if low_local:
            # Low altitude: an ECI orbit ~metres above a 6371 km sphere is sub-pixel.  Instead of
            # faking a huge orbit, draw the core ECI history/predicted points in a local radial/
            # tangent basis inside an explicitly labelled magnified inset (height exaggerated).
            mode_name = "low_local"
            p0e = _vec((hist[0] if hist else (pred[0] if pred else {})).get("position_eci_m"), (R, 0.0, 0.0))
            p0n = fr.vec_norm(p0e) if fr.vec_len(p0e) > 1e-6 else (1.0, 0.0, 0.0)
            e_raw = (-p0n[2], 0.0, p0n[0])
            east = fr.vec_norm(e_raw) if fr.vec_len(e_raw) > 1e-6 else (0.0, 0.0, 1.0)
            def _local_xy(item: Any) -> Optional[Tuple[float, float]]:
                if not isinstance(item, dict):
                    return None
                pe = _vec(item.get("position_eci_m"), (0.0, 0.0, 0.0))
                d = (pe[0] - p0e[0], pe[1] - p0e[1], pe[2] - p0e[2])
                return (d[0] * east[0] + d[1] * east[1] + d[2] * east[2],
                        d[0] * p0n[0] + d[1] * p0n[1] + d[2] * p0n[2])
            loc_hist = [q for q in (_local_xy(it) for it in hist) if q is not None]
            loc_pred = [q for q in (_local_xy(it) for it in pred) if q is not None]
            loc_cur = _local_xy({"position_eci_m": raw.get("position_eci_m")})
            allq = loc_hist + loc_pred
            if allq:
                min_e = min(q[0] for q in allq); max_e = max(q[0] for q in allq)
                min_u = min(q[1] for q in allq); max_u = max(q[1] for q in allq)
            else:
                min_e = max_e = min_u = max_u = 0.0
            span_e = max(1.0, max_e - min_e)
            span_u = max(0.5, max_u - min_u)
            bw = min(360.0, max(220.0, w * 0.26)); bh = min(210.0, max(140.0, h * 0.24))
            bx = max(12.0, w - bw - 26.0); by = max(70.0, h * 0.24)
            pad_l, pad_b, pad_t = 14.0, 26.0, 30.0
            sx = (bw - 2.0 * pad_l) / span_e
            sy = (bh - pad_b - pad_t) / span_u
            exaggeration = max(1, int(round(sy / max(1e-9, sx))))
            def _mapq(q: Tuple[float, float]) -> List[float]:
                return [round(bx + pad_l + (q[0] - min_e) * sx, 2),
                        round(by + bh - pad_b - (q[1] - min_u) * sy, 2)]
            def _map_line(qs: List[Tuple[float, float]]) -> List[List[List[float]]]:
                return [[_mapq(q) for q in qs]] if len(qs) >= 2 else []
            inset = {"x": round(bx, 1), "y": round(by, 1), "w": round(bw, 1), "h": round(bh, 1),
                     "spanEastM": round(span_e, 2), "spanUpM": round(span_u, 2)}
            hist_lines = _map_line(loc_hist)
            pred_lines = _map_line(loc_pred)
            marker = _mapq(loc_cur) if loc_cur is not None else None
            launch = _mapq(loc_hist[0]) if loc_hist else None
            labels_override = [
                {"key": "launch", "text": f"发射点/历史起点 · 低空局部放大 · 高度夸张 ×{exaggeration}（非真实比例）", "anchor": launch or [bx + 12, by + 20]},
            ]
        else:
            hist_lines = polyline(hist)
            pred_lines = polyline(pred) if pred else []
            marker = None
            if self._trajectory_ready:
                cur_pt = norm_eci(raw.get("position_eci_m"))
                if cur_pt is not None:
                    marker = project_disp(cur_pt)
            launch = None
            if hist:
                first = norm_eci(hist[0].get("position_eci_m")) if isinstance(hist[0], dict) else None
                if first is not None:
                    launch = project_disp(first)
        self._planet_payload = {
            "ready": bool(self._trajectory_ready),
            "message": self._trajectory_message,
            "earthRadius": R,
            "width": self._width, "height": self._height,
            "yaw": round(yaw, 3), "pitch": round(pitch, 3), "dist": round(dist, 3),
            "historyLines": hist_lines, "predictedLines": pred_lines,
            "hasPredicted": bool(pred_lines),
            "marker": marker, "launch": launch,
            "markerAltitude": _num(raw.get("altitude_m"), 0.0) if raw else 0.0,
            "markerSpeed": _num(raw.get("speed_m_s"), 0.0) if raw else 0.0,
            "apoText": self._trajectory_rows[2]["value"] if len(self._trajectory_rows) > 2 else "—",
            "periText": self._trajectory_rows[3]["value"] if len(self._trajectory_rows) > 3 else "—",
            "normalizedBy": "position_eci_m / earth_radius_m（UI 不做轨道计算）",
            "trajectoryMode": mode_name,
            "heightExaggeration": exaggeration,
            "inset": inset,
            "trajectoryRows": copy.deepcopy(self._trajectory_rows),
            "lod": self._planet_lod(),
            "altitudeM": alt_now,
            "labels": [],
        }
        # simple label avoidance (deterministic, axis-aligned offsets; no overlap)
        p = self._planet_payload
        if labels_override is not None:
            p["labels"] = labels_override
            return
        cand = []
        if p.get("marker"):
            cand.append({"key": "marker", "text": f"载具 ALT {p.get('altitudeM', 0):,.0f} m · V {p.get('markerSpeed', 0):,.1f} m/s", "anchor": p["marker"]})
        if p.get("launch"):
            cand.append({"key": "launch", "text": "发射点 (history[0])", "anchor": p["launch"]})
        placed = []
        for c in cand:
            ax, ay = float(c["anchor"][0]), float(c["anchor"][1])
            bx = ax + 14.0; by = ay - 10.0
            for q in placed:
                if abs(bx - q["x"]) < 190 and abs(by - q["y"]) < 20:
                    by = q["y"] + 22.0
            placed.append({"key": c["key"], "text": c["text"], "x": round(bx, 1), "y": round(by, 1)})
        p["labels"] = placed

    def _planet_lod(self) -> str:
        # L0 ground / L1 low-alt horizon / L2 mid-high globe curvature / L3 space
        alt = _num((self._derived or {}).get("altitude_m"), 0.0)
        if alt < 50.0:
            return "l0"
        if alt < 5000.0:
            return "l1"
        if alt < 300000.0:
            return "l2"
        return "l3"

    # ------------------------------------------------------------------ keyboard
    def _attitude_keys_down(self) -> bool:
        st = self._input_state
        return any(self._input_map.is_action_down(st, a) for a in ("pitch_down", "pitch_up", "yaw_left", "yaw_right", "roll_left", "roll_right"))

    def _send_target_if_changed(self) -> None:
        az = self._target_az % 360.0
        el = max(-90.0, min(90.0, self._target_el))
        roll = self._target_roll
        self._target_az, self._target_el = az, el
        cur = (round(az, 4), round(el, 4), round(roll, 4))
        if cur == self._last_sent_target:
            return
        self._last_sent_target = cur
        if self._mock_runtime is not None:
            self._mock_runtime.set_attitude_target(az, el, roll)
        elif self._driver is not None:
            try:
                self._driver.set_attitude_target(az, el, roll)
            except Exception:
                pass
        self._rebuild_gizmo()

    def _send_throttle(self, force: bool = False) -> None:
        th = max(0.0, min(1.0, float(self._throttle)))
        if not force and self._throttle_sent is not None and abs(th - self._throttle_sent) < 1e-5:
            return
        self._throttle_sent = th
        if self._mock_runtime is not None:
            self._mock_runtime.set_throttle(th)
        elif self._driver is not None:
            try:
                self._driver.set_throttle(th)
            except Exception:
                pass

    @Slot(float)
    def setThrottle(self, value: float) -> None:
        try:
            th = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return
        self._throttle = th
        self._send_throttle(force=True)
        if self._mock_runtime is not None:
            self._pull_mock_state()
        self._update_telemetry()
        self.hudChanged.emit()
        self.stateChanged.emit()

    @Slot()
    def toggleHudDetails(self) -> None:
        self._hud_expanded = not self._hud_expanded
        self.hudChanged.emit()
        self.stateChanged.emit()

    @Slot(float)
    def nudgeThrottle(self, delta: float) -> None:
        base = self._throttle_core if self._throttle_core is not None else self._throttle
        self.setThrottle(base + float(delta))

    def _stage_activate(self) -> None:
        if self._mock_runtime is not None:
            self._mock_runtime.queue_stage_activate()
            self._pull_mock_state()
            self._status = "已发送：激活下一级（核心处理）"
            self._status_tone = "info"
            self.stateChanged.emit()
        elif self._driver is not None:
            try:
                self._driver.queue_stage_activate()
                self._status = "已发送：激活下一级（核心处理）"
                self._status_tone = "info"
                self.stateChanged.emit()
            except Exception as exc:
                self._toast(f"分级命令失败：{exc}", "error")

    def _apply_continuous_inputs(self, dt: float) -> None:
        if self._input_editing or self._help_open or self._settings_open or self._confirm_open:
            return
        st = self._input_state
        held = self._input_map.is_action_down
        changed_att = False
        pitch_rate = 46.0  # deg/s
        yaw_rate = 46.0
        roll_rate = 72.0
        if held(st, "pitch_down"):
            self._target_el -= pitch_rate * dt
            changed_att = True
        if held(st, "pitch_up"):
            self._target_el += pitch_rate * dt
            changed_att = True
        if held(st, "yaw_left"):
            self._target_az -= yaw_rate * dt
            changed_att = True
        if held(st, "yaw_right"):
            self._target_az += yaw_rate * dt
            changed_att = True
        if held(st, "roll_left"):
            self._target_roll -= roll_rate * dt
            changed_att = True
        if held(st, "roll_right"):
            self._target_roll += roll_rate * dt
            changed_att = True
        if changed_att:
            self._target_az %= 360.0
            self._target_el = max(-90.0, min(90.0, self._target_el))
            self._send_target_if_changed()
        # throttle: Shift/Ctrl continuous hold
        changed_th = False
        if held(st, "throttle_up"):
            base = self._throttle_core if self._throttle_core is not None else self._throttle
            self._throttle = min(1.0, base + 0.65 * dt)
            changed_th = True
        if held(st, "throttle_down"):
            base = self._throttle_core if self._throttle_core is not None else self._throttle
            self._throttle = max(0.0, base - 0.65 * dt)
            changed_th = True
        if changed_th:
            self._send_throttle()

    @Slot(int, int, bool)
    def handleKeyPressed(self, key: int, modifiers: int = 0, auto_repeat: bool = False) -> bool:
        if self._input_editing:
            return False
        try:
            mods_i = int(modifiers or 0)
        except Exception:
            mods_i = int(getattr(modifiers, "value", 0) or 0)
        K = Qt.Key
        # rebind capture: next key becomes binding; Escape cancels
        if self._rebind_action:
            if key == int(K.Key_Escape.value):
                self._rebind_action = ""
                self._conflict_text = ""
                self.stateChanged.emit()
                return True
            token = imap.token_from_qt_key(key, mods_i)
            if not token or imap.is_modifier_token(token):
                return True
            ok, msg = self._settings.rebind(self._rebind_action, token)
            if ok:
                self._toast(f"已改键：{self._rebind_action} → {imap._display_key(token)}（已保存）", "success")
                self._rebind_action = ""
                self._conflict_text = ""
                self._apply_settings_after_change()
            else:
                self._conflict_text = msg
                self._toast(f"改键冲突：{msg}", "error")
            self.stateChanged.emit()
            return True
        if auto_repeat:
            self._input_state.repeat_ignored += 1
            return True
        token = imap.token_from_qt_key(key, 0)
        if not token:
            return False
        # global / overlay shortcuts
        if key == int(K.Key_F1.value):
            if not auto_repeat:
                self.toggleHelp()
            return True
        if key == int(K.Key_V.value):
            self.toggleViewMode()
            return True
        if self._help_open or self._settings_open or self._confirm_open:
            if key == int(K.Key_Escape.value):
                if self._confirm_open:
                    self.confirmCancel()
                elif self._settings_open:
                    self._settings_open = False
                    self._rebind_action = ""
                    self.stateChanged.emit()
                else:
                    self._help_open = False
                    self.stateChanged.emit()
                return True
            return True
        if key == int(K.Key_Escape.value):
            return True
        # edge actions from keymap
        action = self._input_map.action_for_key(token)
        first_press = self._input_state.key_down(token)
        if first_press and action:
            self._trigger_edge_action(action)
        return True

    def _trigger_edge_action(self, action: str) -> None:
        if action == "next_stage":
            self._stage_activate()
        elif action == "throttle_max":
            self.setThrottle(1.0)
        elif action == "throttle_zero":
            self.setThrottle(0.0)
        elif action == "camera_reset":
            self.reset_camera()
        elif action == "toggle_panels":
            self.togglePanels()
        elif action == "pause":
            self.togglePause()
        elif action == "reset_flight":
            self._confirm_title = "确认重置飞行"
            self._confirm_text = "核心将收到重置飞行命令；相机与输入状态会复位。当前进度不会保留。"
            self._confirm_action = self._do_reset
            self._confirm_open = True
            self.stateChanged.emit()
        elif action == "help":
            self.toggleHelp()
        elif action == "escape":
            self.closeOverlays()

    @Slot(int, int)
    def handleKeyReleased(self, key: int, modifiers: int = 0) -> None:
        token = imap.token_from_qt_key(key, 0)
        if token:
            # modifier release should also clear keys that depended on it; InputState handles tokens directly
            self._input_state.key_up(token)
        # released chord key when modifier released first
        base_tokens = list(self._input_state.down)
        for t in base_tokens:
            if token and token in imap.split_chord(t):
                self._input_state.key_up(t)

    @Slot()
    def clearKeys(self) -> None:
        self._input_state.focus_lost()
        self._input_state.clear()
        self._drag["mode"] = None

    def _tick_input(self, dt: float) -> None:
        self._apply_continuous_inputs(dt)

    # ------------------------------------------------------------------ mouse / rings / cameras
    @Slot(float, float, str)
    def mousePress(self, x: float, y: float, button: str = "left") -> None:
        self._drag = {"mode": None, "lx": float(x), "ly": float(y), "dx": 0.0, "dy": 0.0, "az": self._target_az, "el": self._target_el, "button": button}
        if self._view_mode == "planet":
            if button in ("left", "right", "middle"):
                self._drag["mode"] = "planet_orbit"
            return
        if button == "left":
            if self._ring_visible and self._gizmo is not None:
                hit = gizmo.hit_test(self._gizmo, float(x), float(y))
                if hit == "orange":
                    self._drag["mode"] = "ring_orange"
                    self._drag["az"] = self._target_az % 360.0
                    self._drag["el"] = self._target_el
                    return
                if hit == "blue":
                    self._drag["mode"] = "ring_blue"
                    self._drag["az"] = self._target_az % 360.0
                    self._drag["el"] = self._target_el
                    return
            # left click outside rings: no pan / no focus lift (camera locked to COM)
            self._drag["mode"] = None
            return
        if button == "right":
            self._drag["mode"] = "orbit"
        elif button == "middle":
            # pan is explicitly forbidden in flight; middle button does nothing
            self._drag["mode"] = None

    @Slot(float, float)
    def mouseMove(self, x: float, y: float) -> None:
        mode = self._drag.get("mode")
        if mode is None:
            return
        dx = float(x) - float(self._drag.get("lx", x))
        dy = float(y) - float(self._drag.get("ly", y))
        self._drag["lx"], self._drag["ly"] = float(x), float(y)
        self._drag["dx"] = float(self._drag.get("dx", 0.0)) + dx
        self._drag["dy"] = float(self._drag.get("dy", 0.0)) + dy
        if mode == "orbit":
            self._drag_orbit(dx, dy)
        elif mode == "planet_orbit":
            self._drag_planet_orbit(dx, dy)
        elif mode in ("ring_orange", "ring_blue"):
            self._drag_ring(float(x), float(y), mode)

    def _drag_orbit(self, dx: float, dy: float) -> None:
        if self._scene is None:
            return
        # object follows mouse: camera orbits opposite horizontally, downward drag raises camera
        self._scene.orbit(-dx, dy)
        self._scene.camera.set_shake_enabled(False)
        self._rebuild_gizmo(force=True)

    def _drag_planet_orbit(self, dx: float, dy: float) -> None:
        self._planet_yaw -= dx * 0.30
        self._planet_pitch = max(-82.0, min(82.0, self._planet_pitch + dy * 0.22))
        self._compute_planet_payload()
        self.planetChanged.emit()

    def _drag_ring(self, x: float, y: float, mode: str) -> None:
        if self._gizmo is None:
            return
        if mode == "ring_orange":
            az = gizmo.drag_orange(self._gizmo, x, y, float(self._drag.get("az", self._target_az)))
            az = az % 360.0
            el = float(self._drag.get("el", self._target_el))
            self._drag["az"] = az
        else:
            az = float(self._drag.get("az", self._target_az)) % 360.0
            el = gizmo.drag_blue(self._gizmo, x, y, az, float(self._drag.get("el", self._target_el)))
            el = max(-90.0, min(90.0, el))
            self._drag["el"] = el
        self._target_az, self._target_el = az, el
        self._send_target_if_changed()
        self._update_telemetry()
        self.hudChanged.emit()

    @Slot(float, float, str)
    def mouseRelease(self, x: float, y: float, button: str = "left") -> None:
        self._drag["mode"] = None

    @Slot(float, float, float)
    def mouseWheel(self, x: float, y: float, steps: float = 0.0) -> None:
        if self._view_mode == "planet":
            self._planet_dist = max(1.35, min(12.0, self._planet_dist * (1.0 - 0.10 * float(steps))))
            self._compute_planet_payload()
            self.planetChanged.emit()
            return
        if self._scene is not None:
            self._scene.zoom(float(steps))
            self._scene.camera.set_shake_enabled(False)
            self._rebuild_gizmo(force=True)

    @Slot(float, float)
    def mouseDoubleClick(self, x: float, y: float) -> None:
        self.reset_camera()

    @Slot()
    def reset_camera(self) -> None:
        if self._view_mode == "planet":
            self._planet_yaw, self._planet_pitch, self._planet_dist = 35.0, 22.0, 4.8
            self._compute_planet_payload()
            self.planetChanged.emit()
            return
        if self._scene is not None:
            self._scene.reset_view(snap=False)
            self._scene.camera.set_shake_enabled(False)
            self._rebuild_gizmo(force=True)

    # ------------------------------------------------------------------ buttons / overlays / settings
    @Slot()
    def requestReset(self) -> None:
        self._confirm_title = "确认重置飞行"
        self._confirm_text = "核心将收到重置飞行命令；相机与输入状态会复位。当前进度不会保留。"
        self._confirm_action = self._do_reset
        self._confirm_open = True
        self.stateChanged.emit()

    @Slot()
    def togglePause(self) -> None:
        self._paused = not self._paused
        if self._mock_runtime is not None:
            self._mock_runtime.set_paused(self._paused)
        elif self._driver is not None:
            try:
                self._driver.set_paused(self._paused)
            except Exception:
                pass
        self._status = "已暂停（核心暂停）" if self._paused else "继续飞行"
        self._status_tone = "warning" if self._paused else "info"
        self.stateChanged.emit()

    @Slot()
    def stageActivate(self) -> None:
        self._stage_activate()

    @Slot()
    def toggleRingsVisible(self) -> None:
        self._ring_visible = not self._ring_visible
        self._settings.set_option("rings_visible", self._ring_visible)
        self._settings.save()
        self._apply_settings_after_change()
        self.stateChanged.emit()

    @Slot()
    def togglePanels(self) -> None:
        self._panels_visible = not self._panels_visible
        self.stateChanged.emit()

    @Slot()
    def showPanels(self) -> None:
        """Ensure the floating-panel master switch is on before opening an individual panel."""
        if not self._panels_visible:
            self._panels_visible = True
            self.stateChanged.emit()

    @Slot()
    def toggleHelp(self) -> None:
        self.clearKeys()
        self._help_open = not self._help_open
        self._settings_open = False
        self.stateChanged.emit()

    @Slot()
    def toggleSettings(self) -> None:
        self.clearKeys()
        self._settings_open = not self._settings_open
        self._help_open = False
        self._rebind_action = ""
        self._conflict_text = ""
        self.stateChanged.emit()

    @Slot()
    def closeOverlays(self) -> None:
        self.clearKeys()
        self._help_open = False
        self._settings_open = False
        self._rebind_action = ""
        self._conflict_text = ""
        self.stateChanged.emit()

    @Slot(str)
    def beginRebind(self, action: str) -> None:
        self.clearKeys()
        self._rebind_action = str(action)
        self._conflict_text = ""
        self.stateChanged.emit()

    @Slot()
    def cancelRebind(self) -> None:
        self._rebind_action = ""
        self._conflict_text = ""
        self.stateChanged.emit()

    @Slot()
    def resetKeyDefaults(self) -> None:
        self._settings.reset_bindings()
        self._apply_settings_after_change()
        self._toast("键位已恢复默认（已保存）", "success")
        self.stateChanged.emit()

    def _apply_settings_after_change(self) -> None:
        self._input_map = self._settings.input_map
        self._ring_visible = bool(self._settings.option("rings_visible"))
        self._rebuild_gizmo(force=True)

    @Slot(bool)
    def setInputEditing(self, editing: bool) -> None:
        self._input_editing = bool(editing)
        if self._input_editing:
            self.clearKeys()

    @Slot(bool)
    def setTimeScale(self, scale: float) -> None:
        try:
            self._time_scale = max(0.25, min(10.0, float(scale)))
        except (TypeError, ValueError):
            self._time_scale = 1.0
        self.hudChanged.emit()

    @Slot(float)
    def adjustThrottle(self, delta: float) -> None:
        self._throttle = max(0.0, min(1.0, self._throttle + float(delta)))
        self._send_throttle()
        self.hudChanged.emit()

    @Slot()
    def confirmYes(self) -> None:
        action = self._confirm_action
        self._confirm_open = False
        self._confirm_action = None
        self.stateChanged.emit()
        if callable(action):
            action()

    @Slot()
    def confirmCancel(self) -> None:
        self._confirm_open = False
        self._confirm_action = None
        self.stateChanged.emit()

    def _do_reset(self) -> None:
        if self._mock_runtime is not None:
            self._mock_runtime.request_reset()
            self._mock_runtime.set_throttle(self._throttle)
            self._pull_mock_state(first=True)
        elif self._driver is not None:
            try:
                self._driver.request_reset()
            except Exception:
                pass
        self._fx = []
        self._fx_active = False
        self._events_model = []
        self._last_pose_sig = None
        self._last_plume_sig = ""
        self._last_sent_target = None
        self._target_az, self._target_el, self._target_roll = 0.0, 90.0, 0.0
        self._stage_index = 1
        if self._scene is not None:
            self._scene.camera.reset(snap=False)
            self._scene.reset_view(snap=False)
        self._status = "飞行已重置（核心重置）"
        self._status_tone = "warning"
        self.stateChanged.emit()

    @Slot(int, int)
    def onPageResized(self, w: int, h: int) -> None:
        self._width, self._height = max(320, int(w)), max(240, int(h))
        if self._scene is not None:
            self._scene.resize(self._width, self._height)
        if self._view_mode == "planet":
            self._compute_planet_payload()
            self.planetChanged.emit()

    # ------------------------------------------------------------------ anchor trace (measurement)
    def startAnchorTrace(self) -> None:
        self._vanchor_active = True
        self._vanchor_samples = []
        self._vanchor_baseline = None
        self._vanchor_max = 0.0
        self._vanchor_com_range = 0.0
        self._vanchor_pos_range = 0.0
        self._vanchor_com0 = None
        self._vanchor_pos0 = None
        self._vanchor_stall_px = 0.0

    def _anchor_xy(self) -> Optional[Tuple[float, float]]:
        if self._scene is None:
            return None
        try:
            xy = self._scene.camera.project((0.0, 0.0, 0.0))
        except Exception:
            return None
        if xy is None:
            return None
        return (float(xy[0]), float(xy[1]))

    def _sample_anchor_internal(self, label: str = "") -> None:
        xy = self._anchor_xy()
        if xy is None:
            return
        if self._vanchor_baseline is None:
            self._vanchor_baseline = xy
            self._vanchor_com0 = list(self._com_local_now())
            self._vanchor_pos0 = list(self._position_frame)
        err = math.hypot(xy[0] - self._vanchor_baseline[0], xy[1] - self._vanchor_baseline[1])
        if err > self._vanchor_max:
            self._vanchor_max = err
        cur_com = self._com_local_now()
        if self._vanchor_com0 is not None:
            self._vanchor_com_range = max(self._vanchor_com_range, math.sqrt(sum((cur_com[i] - self._vanchor_com0[i]) ** 2 for i in range(3))))
        if self._vanchor_pos0 is not None:
            self._vanchor_pos_range = max(self._vanchor_pos_range, math.sqrt(sum((self._position_frame[i] - self._vanchor_pos0[i]) ** 2 for i in range(3))))
        if len(self._vanchor_samples) < 900:
            self._vanchor_samples.append({
                "frame": len(self._vanchor_samples), "x": round(xy[0], 6), "y": round(xy[1], 6), "err": round(err, 6),
                "label": label, "com_local": [round(v, 6) for v in cur_com],
                "position_frame": [round(v, 4) for v in self._position_frame],
                "camera_tgt": [round(v, 5) for v in self._scene.camera.cur_target] if self._scene is not None else [],
            })

    def _com_local_now(self) -> List[float]:
        return list(self._com_render) if self._com_render else [0.0, 0.0, 0.0]

    @Slot()
    def sampleAnchorNow(self) -> float:
        self._sample_anchor_internal()
        return float(self._vanchor_max)

    @Slot()
    def stopAnchorTrace(self) -> None:
        self._vanchor_active = False

    def anchorReport(self) -> Dict[str, Any]:
        samples = list(self._vanchor_samples)
        errs = [s["err"] for s in samples] or [0.0]
        mean = sum(errs) / len(errs)
        var = sum((e - mean) ** 2 for e in errs) / len(errs)
        baseline = list(self._vanchor_baseline) if self._vanchor_baseline else None
        cam = self._scene.camera.info() if self._scene is not None else {}
        return {
            "frames": len(samples),
            "baseline_px": baseline,
            "max_error_px": round(max(errs), 6),
            "mean_error_px": round(mean, 6),
            "std_error_px": round(math.sqrt(var), 6),
            "threshold_px": 0.05,
            "pass": bool(len(samples) >= 600 and max(errs) <= 0.05),
            "comparison": "distance from frame-0 anchor projection (locked camera target = craft instantaneous COM)",
            "com_moved_range_m": round(self._vanchor_com_range, 6),
            "position_moved_range_m": round(self._vanchor_pos_range, 4),
            "camera": cam,
            "com_local_initial": self._vanchor_com0,
            "stall_step_px": round(self._vanchor_stall_px, 6),
        }

    # ------------------------------------------------------------------ test/evidence helpers
    @Slot(float)
    def advanceSim(self, seconds: float) -> None:
        if self._mock_runtime is None:
            return
        rt = self._mock_runtime
        total = max(0.0, float(seconds))
        step = 1.0 / 60.0
        n = 0
        while total > 1e-9 and n < 20000:
            dt = min(step, total)
            rt.advance(dt)
            total -= dt
            n += 1
        self._pull_mock_state()
        self._com_render = list(self._com_cur)
        self._com_alpha = 1.0
        if self._scene is not None:
            self._scene.tick(1.0 / 60.0)
            self._update_scene_visuals(1.0 / 60.0)
        self._update_telemetry()
        self.hudChanged.emit()

    @Slot(float)
    def mockSetAltitude(self, altitude_m: float) -> None:
        if self._mock_runtime is None:
            return
        self._mock_runtime.mock_set_altitude(float(altitude_m))
        self._pull_mock_state()
        self._refresh_trajectory()
        self._update_telemetry()
        self.hudChanged.emit()

    @Slot(float, float, float)
    def mockSetVelocity(self, vx: float, vy: float, vz: float) -> None:
        if self._mock_runtime is None:
            return
        self._mock_runtime.mock_set_velocity(float(vx), float(vy), float(vz))
        self._pull_mock_state()
        self._refresh_trajectory()
        self.hudChanged.emit()

    @Slot(float)
    def mockForceDescent(self, speed: float = 22.0, altitude_m: float = 12.0) -> None:
        if self._mock_runtime is None:
            return
        self._mock_runtime.mock_force_descent(float(speed), float(altitude_m))
        self._pull_mock_state()
        self.hudChanged.emit()

    @Slot(float, float)
    def mockSetGimbal(self, pitch_deg: float, yaw_deg: float) -> None:
        if self._mock_runtime is None:
            return
        self._mock_runtime.set_gimbal(float(pitch_deg), float(yaw_deg), manual=True)
        self._pull_mock_state()
        self._update_telemetry()
        self.hudChanged.emit()

    @Slot()
    def mockTrajectoryUnavailable(self) -> None:
        if self._mock_runtime is None:
            return
        self._mock_runtime.trajectory_unavailable = True
        self._trajectory_raw = {}
        self._parse_trajectory()
        self._compute_planet_payload()
        self.planetChanged.emit()

    def _tick_input_now_for_test(self) -> None:
        self._apply_continuous_inputs(1.0 / 60.0)

    def stepInputTick(self, dt: float = 1.0 / 60.0) -> None:
        self._apply_continuous_inputs(float(dt))
        self._update_telemetry()
        self.hudChanged.emit()

