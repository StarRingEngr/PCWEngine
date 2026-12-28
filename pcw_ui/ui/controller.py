"""Qt-facing controller / view-model for the first-flight demo.

This is the only place that wires the engine clock, the pure-Python model objects and the
3D SceneView together.  HUD values are formatted from engine snapshots (Derived / State /
Events) and never from locally simulated physics.  The engine worker's callback is turned
into a queued Qt signal so rendering stays entirely on the main thread.
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Qt, Signal, Slot

from ..engine.client import EngineError
from ..engine.driver import EngineDriver
from ..engine.types import EngineFrame
from ..model.assembly import AssemblyDocument, PlacedPart
from ..model.catalog import PartCatalog, Vec3
from ..model.visual import category_label, style_for
from ..render.coordinates import LaunchSiteFrame
from ..render.picking import PickPart
from ..render.qt_scene import QtSceneView
from ..render.scene import RenderFrame, SceneDescription, ScenePart

DEFAULT_SCENARIO = Path("scenarios") / "rocket_first_flight.json"
ALLOWED_SCALES = (1.0, 2.0, 5.0, 10.0, 50.0)
SOURCE_NAME = "human:pcw_ui"

EVENT_ZH = {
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


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def locate_engine_exe(override: Optional[str | Path] = None, root: Optional[Path] = None) -> Path:
    root = root or repo_root()
    if override:
        path = Path(override)
        if not path.exists():
            raise FileNotFoundError(f"指定的 pcw-headless 不存在: {path}")
        return path
    suffix = ".exe" if sys.platform.startswith("win") else ""
    candidates = [
        root / "target" / "release" / f"pcw-headless{suffix}",
        root / "target" / "debug" / f"pcw-headless{suffix}",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(
        "未找到 pcw-headless，请先执行: cargo build --release -p pcw-headless （或使用 scripts/run_ui.ps1）"
    )


def _fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds >= 3600.0:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = seconds % 60
        return f"T+{h:02d}:{m:02d}:{s:04.1f}"
    m = int(seconds // 60)
    s = seconds % 60
    return f"T+{m:02d}:{s:04.1f}"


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


class UiController(QObject):
    frameReady = Signal(object)
    errorReady = Signal(str)
    hudChanged = Signal()

    def __init__(
        self,
        scenario_path: Optional[str | Path] = None,
        exe_path: Optional[str | Path] = None,
        width: int = 1440,
        height: int = 900,
        auto_start: bool = True,
    ):
        super().__init__()
        self.repo_root = repo_root()
        if scenario_path is None:
            scenario_path = self.repo_root / DEFAULT_SCENARIO
        self.scenario_path = Path(scenario_path)
        if not self.scenario_path.is_absolute():
            self.scenario_path = (self.repo_root / self.scenario_path).resolve()
        self._width = int(width)
        self._height = int(height)
        self.startup_error: Optional[str] = None

        self._doc = AssemblyDocument.from_scenario_file(self.scenario_path, entity_index=0)
        self._frame_math = LaunchSiteFrame.from_scenario(self._doc.template, self._doc.entity_index)
        self._exe = locate_engine_exe(exe_path, self.repo_root)
        self._catalog: Optional[PartCatalog] = None
        self._resolved: List[PlacedPart] = []
        self._engine_max_thrust = 60_000.0
        self._scene: Optional[QtSceneView] = None
        self._timer: Optional[QTimer] = None
        self._driver: Optional[EngineDriver] = None
        self._latest_frame: Optional[EngineFrame] = None
        self._generation: Optional[int] = None

        # HUD state
        self._mission_time_text = "T+00:00.0"
        self._tick_text = "0"
        self._time_scale = 1.0
        self._paused = False
        self._desired_throttle = 0.0
        self._throttle_telemetry_text = "0.0%"
        self._altitude_text = "—"
        self._vertical_speed_text = "—"
        self._total_speed_text = "—"
        self._mass_text = "—"
        self._propellant_text = "—"
        self._propellant_percent = 0.0
        self._thrust_text = "—"
        self._twr_text = "—"
        self._engine_state_text = "—"
        self._landed_text = "—"
        self._rtt_text = "—"
        self._fps_text = "FPS —"
        self._engine_online = False
        self._status_text = "连接引擎…"
        self._error_text = ""
        self._event_log_text = "等待事件…"
        self._selected_def = ""
        self._highlighted_def = ""
        self._selected_title = "未选择零件"
        self._selected_info_text = (
            "点击火箭上的零件查看信息\n\n"
            "悬停：高亮零件\n"
            "单击：选中零件　点空白：取消\n"
            "双击 / F：聚焦并跟随火箭\n"
            "右键拖动：环绕　中键拖动：平移\n"
            "滚轮：朝光标缩放　H：重置视角"
        )
        self._follow_enabled = True
        self._events_log: List[str] = []
        self._dt_core = self._doc.dt_core
        self._part_count = 0

        # last rendered pose (for re-applying selection/highlight without a new engine frame)
        self._last_rocket_pos: Tuple[float, float, float] = (0.0, 2.0, 0.0)
        self._last_rocket_quat: Tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
        self._last_flame = 0.0
        self._last_engine_on = False

        # FPS accounting
        self._timer_last = time.monotonic()
        self._fps_samples: List[float] = []
        self._fps_last_display = 0

        self.frameReady.connect(self._on_frame_ui, Qt.QueuedConnection)
        self.errorReady.connect(self._on_error_ui, Qt.QueuedConnection)

        self._driver = EngineDriver(
            self._exe,
            document=self._doc,
            entity_id=1,
            source=SOURCE_NAME,
            on_frame=self._on_driver_frame,
            on_error=self._on_driver_error,
            dt_core=self._doc.dt_core,
        )
        if auto_start:
            self.start()

    # ------------------------------------------------------------------ startup / shutdown
    def start(self) -> None:
        try:
            self._driver.start()
            self._catalog = PartCatalog.from_query_result(self._driver.catalog_result)
        except Exception as exc:
            self.startup_error = str(exc)
            self._engine_online = False
            self._status_text = "引擎启动失败"
            self._error_text = str(exc)
            self.hudChanged.emit()
            raise
        self._resolved = self._doc.resolve(self._catalog)
        self._engine_max_thrust = max(
            [p.part.engine.thrust_vac for p in self._resolved if p.part.engine is not None] or [60_000.0]
        )
        desc = self._build_scene_description()
        self._scene = QtSceneView(self, width=self._width, height=self._height)
        self._part_count = len(self._resolved)
        self._scene.load_scene(desc)
        self._scene.set_part_callbacks(on_click=self._handle_part_clicked, on_hover=self._handle_part_hovered)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_render_timer)
        self._timer.start()
        self._engine_online = bool(self._driver.hello_result.get("scenario_loaded"))
        if self._engine_online:
            self._status_text = f"引擎在线 · {self._driver.scenario_name or 'pcw/1'}"
        self._rtt_text = "—"
        self._scene.tick(0.0)
        self.hudChanged.emit()

    def shutdown(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._driver is not None:
            self._driver.stop()
            self._driver = None
        if self._scene is not None:
            self._scene.close()
            self._scene = None

    @property
    def scene(self) -> Optional[QtSceneView]:
        return self._scene

    @property
    def catalog(self) -> Optional[PartCatalog]:
        return self._catalog

    def show(self) -> None:
        if self._scene is not None:
            self._scene.show()

    # ------------------------------------------------------------------ scene description
    def _build_scene_description(self) -> SceneDescription:
        assert self._catalog is not None
        parts: List[ScenePart] = []
        picks: List[PickPart] = []
        for pl in self._resolved:
            style = style_for(pl.placement.def_id, pl.part)
            center = self._frame_math.part_offset_render_local(pl)
            size = self._frame_math.part_size_render_local(pl)
            parts.append(
                ScenePart(
                    index=pl.index,
                    def_id=pl.placement.def_id,
                    shape=style.shape,
                    center_local=center,
                    size_local=size,
                    primary=style.primary,
                    accent=style.accent,
                    secondary=style.secondary,
                    metallic=style.metallic,
                    roughness=style.roughness,
                    label_zh=style.label_zh,
                    pickable=True,
                )
            )
            picks.append(
                PickPart(
                    def_id=pl.placement.def_id,
                    index=pl.index,
                    center_local=center,
                    radius=max(size[0], size[2]) * 0.5,
                    half_height=size[1] * 0.5,
                )
            )

        # Generic connector geometry derived from parent/child placement gaps (data-driven).
        by_index = {p.index: p for p in parts}
        connector_serial = len(parts)
        for pl in self._resolved:
            if pl.parent is None or pl.parent not in by_index:
                continue
            parent_part = by_index[pl.parent]
            child_part = by_index[pl.index]
            parent_bottom = parent_part.center_local[1] - parent_part.size_local[1] * 0.5
            child_top = child_part.center_local[1] + child_part.size_local[1] * 0.5
            gap = parent_bottom - child_top
            if gap <= 0.02:
                continue
            radius = min(parent_part.size_local[0], child_part.size_local[0]) * 0.5 * 0.82
            diameter = max(0.25, radius * 2.0)
            parts.append(
                ScenePart(
                    index=connector_serial,
                    def_id="visual_adapter",
                    shape="connector",
                    center_local=(child_part.center_local[0], (parent_bottom + child_top) * 0.5, child_part.center_local[2]),
                    size_local=(diameter, gap, diameter),
                    primary="#46535f",
                    accent="#d1843a",
                    secondary="#1c232b",
                    metallic=0.5,
                    roughness=0.42,
                    label_zh="转接环",
                    pickable=False,
                )
            )
            connector_serial += 1

        nozzle_y = -3.26
        pickable_parts = [p for p in parts if p.pickable]
        if pickable_parts:
            nozzle_y = min(p.center_local[1] - p.size_local[1] * 0.5 for p in pickable_parts)
        return SceneDescription(
            parts=parts,
            pick_parts=picks,
            nozzle_y=nozzle_y,
            max_engine_thrust_n=self._engine_max_thrust,
            environment={"name": self._doc.scenario_name},
        )

    # ------------------------------------------------------------------ worker-thread callbacks
    def _on_driver_frame(self, frame: EngineFrame) -> None:
        # Called from the engine worker thread; the queued signal hands it to the GUI thread.
        self.frameReady.emit(frame)

    def _on_driver_error(self, message: str) -> None:
        self.errorReady.emit(str(message))

    # ------------------------------------------------------------------ main-thread slots
    @Slot(str)
    def _on_error_ui(self, message: str) -> None:
        self._error_text = message
        self._status_text = "引擎通信异常（可重置任务重试）"
        self._engine_online = False
        self.hudChanged.emit()

    @Slot(object)
    def _on_frame_ui(self, frame: EngineFrame) -> None:
        if self._generation is None or frame.generation != self._generation:
            self._generation = frame.generation
            self._events_log.clear()
            self._event_log_text = "等待事件…"
            self._desired_throttle = float((frame.state.get("control") or {}).get("throttle", 0.0) or 0.0)
            self._time_scale = frame.time_scale
            self._paused = frame.paused
            self._latest_frame = None
        self._latest_frame = frame
        self._engine_online = True
        self._status_text = f"引擎在线 · {self._driver.scenario_name if self._driver else 'pcw/1'}"
        self._error_text = ""
        self._paused = frame.paused
        self._time_scale = frame.time_scale
        self._dt_core = frame.dt_core
        self._tick_text = str(frame.tick)
        self._mission_time_text = _fmt_time(frame.coord_time_s)
        self._rtt_text = f"{frame.rtt_ms:.1f} ms"

        for ev in frame.events:
            self._append_event(ev)
        if frame.events:
            self._event_log_text = "\n".join(self._events_log[-11:])

        self._update_telemetry(frame)
        self._apply_render_frame_from_latest()
        self.hudChanged.emit()

    def _append_event(self, ev: Dict[str, Any]) -> None:
        kind = str(ev.get("kind", ""))
        zh = EVENT_ZH.get(kind, "")
        if not zh:
            zh = str(ev.get("message") or kind or "事件")
        data = ev.get("data") or {}
        detail = ""
        if isinstance(data, dict) and data.get("engine"):
            detail = f" · {data['engine']}"
        try:
            tick = int(ev.get("tick", 0) or 0)
        except (TypeError, ValueError):
            tick = 0
        t = tick * self._dt_core
        line = f"{_fmt_time(t)}  {zh}{detail}"
        self._events_log.append(line)
        if len(self._events_log) > 40:
            del self._events_log[:-40]

    def _update_telemetry(self, frame: EngineFrame) -> None:
        d = frame.derived or {}
        state = frame.state or {}
        control = d.get("control") or state.get("control") or {}

        altitude = d.get("altitude_m")
        self._altitude_text = f"{float(altitude):,.1f} m" if isinstance(altitude, (int, float)) else "—"
        vs = d.get("vertical_speed_m_s")
        self._vertical_speed_text = f"{float(vs):+.2f} m/s" if isinstance(vs, (int, float)) else "—"
        speed = d.get("speed_m_s")
        self._total_speed_text = f"{float(speed):,.2f} m/s" if isinstance(speed, (int, float)) else "—"
        mass = d.get("mass_kg")
        self._mass_text = f"{float(mass):,.1f} kg" if isinstance(mass, (int, float)) else "—"

        resources = d.get("resources") or state.get("resources") or {}
        prop = resources.get("propellant") if isinstance(resources, dict) else None
        if isinstance(prop, dict):
            amount = float(prop.get("amount", 0.0) or 0.0)
            cap = float(prop.get("capacity", 0.0) or 0.0)
            pct = (amount / cap * 100.0) if cap > 0.0 else 0.0
            self._propellant_percent = max(0.0, min(100.0, pct))
            self._propellant_text = f"{amount:,.1f} kg ({self._propellant_percent:.1f}%)"
        else:
            self._propellant_percent = 0.0
            self._propellant_text = "—"

        throttle = float(control.get("throttle", 0.0) or 0.0)
        self._throttle_telemetry_text = f"{throttle * 100.0:.1f}%"

        # Thrust / TWR / engine activity are read-only facts computed by the Rust core.
        thrust_n = d.get("thrust_n")
        if isinstance(thrust_n, (int, float)):
            thrust_val = float(thrust_n)
            self._thrust_text = f"{thrust_val / 1000.0:,.2f} kN" if thrust_val >= 0.0 else "—"
        else:
            thrust_val = 0.0
            self._thrust_text = "—"
        twr = d.get("thrust_to_weight")
        self._twr_text = f"{float(twr):.2f}" if isinstance(twr, (int, float)) else "—"

        engine_active = bool(d.get("engine_active", False))
        prop_amount = float(prop.get("amount", 0.0) or 0.0) if isinstance(prop, dict) else 0.0
        if engine_active and thrust_val > 0.0:
            self._engine_state_text = "工作中"
        elif throttle > 0.0 and prop_amount <= 0.0:
            self._engine_state_text = "推进剂耗尽"
        else:
            self._engine_state_text = "关机"

        landed = bool(d.get("landed", state.get("landed", False)))
        if landed:
            self._landed_text = "已着陆（在台）"
        elif frame.tick > 0 and (altitude is not None and float(altitude) > 2.1):
            self._landed_text = "飞行中"
        elif frame.tick > 0:
            self._landed_text = "未着陆"
        else:
            self._landed_text = "待命"
        self._selected_info_text = self._build_selected_info() if self._selected_def else self._default_info_text()

    def _default_info_text(self) -> str:
        return (
            "点击火箭上的零件查看信息\n\n"
            "悬停：高亮零件\n"
            "单击：选中零件　点空白：取消\n"
            "双击 / F：聚焦并跟随火箭\n"
            "右键拖动：环绕　中键拖动：平移\n"
            "滚轮：朝光标缩放　H：重置视角"
        )

    def _build_selected_info(self) -> str:
        if not self._selected_def or self._catalog is None:
            return self._default_info_text()
        part = self._catalog.get(self._selected_def)
        style = style_for(self._selected_def, part)
        lines: List[str] = []
        lines.append(f"类别：{category_label(part.category)}（{part.category or 'unknown'}）")
        lines.append(f"干质量：{part.dry_mass:,.1f} kg")
        current_mass: Optional[float] = None
        part_resources: Dict[str, Any] = {}
        if self._latest_frame is not None:
            asm = (self._latest_frame.state or {}).get("assembly") or {}
            for ap in asm.get("parts") or []:
                if isinstance(ap, dict) and ap.get("def") == self._selected_def:
                    # State assembly `mass` is the initial wet mass; current part mass is
                    # the core-reported dry mass plus its core-reported resource masses
                    # (amount * density, e.g. propellant remaining in this tank/capsule).
                    part_resources = ap.get("resources") or {}
                    try:
                        dry = float(ap.get("dry_mass", part.dry_mass))
                    except (TypeError, ValueError):
                        dry = float(part.dry_mass)
                    total = dry
                    for res in part_resources.values():
                        if isinstance(res, dict):
                            try:
                                total += float(res.get("amount", 0.0) or 0.0) * float(res.get("density", 0.0) or 0.0)
                            except (TypeError, ValueError):
                                pass
                    current_mass = total
                    break
        if current_mass is None:
            placement = next((p.placement for p in self._resolved if p.placement.def_id == self._selected_def), None)
            fill = placement.fill if placement is not None else 1.0
            current_mass = part.wet_mass(fill)
        lines.append(f"当前质量：{current_mass:,.1f} kg")

        if "propellant" in part.resources or "propellant" in part_resources:
            pr = part_resources.get("propellant") or {}
            amount = pr.get("amount")
            cap = pr.get("capacity", part.resources.get("propellant").capacity if "propellant" in part.resources else 0.0)
            if amount is None:
                placement = next((p.placement for p in self._resolved if p.placement.def_id == self._selected_def), None)
                fill = placement.fill if placement is not None else 1.0
                amount = float(cap) * fill
            pct = (float(amount) / float(cap) * 100.0) if float(cap) > 0.0 else 0.0
            lines.append(f"推进剂：{float(amount):,.1f} / {float(cap):,.1f} kg（{pct:.1f}%）")
        else:
            lines.append("推进剂：—（无储罐）")

        if part.engine is not None:
            eng = part.engine
            lines.append(f"发动机：{eng.name or eng.kind}（{eng.kind}）")
            lines.append(f"推力 / Isp：{eng.thrust_vac / 1000.0:,.1f} kN / {eng.isp_vac:.1f} s")
            lines.append(f"推进剂类型：{eng.propellant}")
        else:
            lines.append("发动机：—（非发动机部件）")
        return "\n".join(lines)

    def _apply_render_frame_from_latest(self) -> None:
        if self._scene is None or self._latest_frame is None:
            return
        frame = self._latest_frame
        d = frame.derived or {}
        state = frame.state or {}
        pos_raw = d.get("position_frame_m")
        pos = _vec3_from(pos_raw)
        if pos is None:
            body = state.get("body") or {}
            pos = _vec3_from(body.get("pos")) or (self._frame_math.central_radius_m + 2.0, 0.0, 0.0)
        render_pos = self._frame_math.physical_position_to_render(pos)
        vel_raw = _vec3_from(d.get("velocity_frame_m_s"))
        if vel_raw is not None and not frame.paused:
            extra = max(0.0, min(1.0, frame.interp_fraction)) * frame.dt_core
            vel_r = self._frame_math.physical_velocity_to_render(vel_raw)
            render_pos = (
                render_pos[0] + vel_r[0] * extra,
                render_pos[1] + vel_r[1] * extra,
                render_pos[2] + vel_r[2] * extra,
            )

        attitude = ((state.get("body") or {}).get("attitude")) or {}
        if isinstance(attitude, dict):
            att = (
                float(attitude.get("w", 1.0)),
                float(attitude.get("x", 0.0)),
                float(attitude.get("y", 0.0)),
                float(attitude.get("z", 0.0)),
            )
        else:
            att = (1.0, 0.0, 0.0, 0.0)
        rocket_quat = self._frame_math.rocket_quat_from_attitude(att)

        thrust_val = float(d.get("thrust_n", 0.0) or 0.0)
        engine_active = bool(d.get("engine_active", False))
        engine_on = engine_active and thrust_val > 0.0
        flame = 0.0
        if engine_on and self._engine_max_thrust > 0.0:
            flame = max(0.0, min(1.0, thrust_val / self._engine_max_thrust))

        self._last_rocket_pos = render_pos
        self._last_rocket_quat = rocket_quat
        self._last_flame = flame
        self._last_engine_on = engine_on
        self._scene.apply_frame(
            RenderFrame(
                rocket_pos=render_pos,
                rocket_quat=rocket_quat,
                flame_level=flame,
                engine_on=engine_on,
                highlighted_def=self._highlighted_def,
                selected_def=self._selected_def,
                throttle=float((d.get("control") or state.get("control") or {}).get("throttle", 0.0) or 0.0),
            )
        )

    # ------------------------------------------------------------------ viewport callbacks
    def _handle_part_clicked(self, def_id: str) -> None:
        self.selectPart(def_id)

    def _handle_part_hovered(self, def_id: str) -> None:
        if def_id == self._highlighted_def:
            return
        self._highlighted_def = def_id
        self._apply_render_frame_from_latest()

    @Slot(str)
    def selectPart(self, def_id: str) -> None:
        if def_id == self._selected_def:
            return
        self._selected_def = def_id
        if def_id and self._catalog is not None:
            part = self._catalog.get(def_id)
            style = style_for(def_id, part)
            self._selected_title = f"{style.label_zh} · {part.name}"
        else:
            self._selected_def = ""
            self._selected_title = "未选择零件"
        self._selected_info_text = self._build_selected_info() if self._selected_def else self._default_info_text()
        self._apply_render_frame_from_latest()
        self.hudChanged.emit()

    # ------------------------------------------------------------------ UI actions
    @Slot()
    def ignite(self) -> None:
        if self._driver is None:
            return
        if self._driver.snapshot_state().get("paused"):
            self._driver.set_paused(False)
            self._paused = False
        self._desired_throttle = 1.0
        self._driver.set_throttle(1.0)
        self.hudChanged.emit()

    @Slot()
    def togglePause(self) -> None:
        if self._driver is None:
            return
        self._paused = bool(self._driver.toggle_pause())
        self.hudChanged.emit()

    @Slot(bool)
    def setPaused(self, paused: bool) -> None:
        if self._driver is None:
            return
        self._driver.set_paused(bool(paused))
        self._paused = bool(paused)
        self.hudChanged.emit()

    @Slot(float)
    def setTimeScale(self, scale: float) -> None:
        if self._driver is None:
            return
        try:
            self._driver.set_time_scale(float(scale))
        except ValueError:
            return
        self._time_scale = float(scale)
        self.hudChanged.emit()

    @Slot(float)
    def setThrottlePercent(self, percent: float) -> None:
        if self._driver is None:
            return
        p = max(0.0, min(100.0, float(percent)))
        self._desired_throttle = p / 100.0
        self._driver.set_throttle(self._desired_throttle)
        self.hudChanged.emit()

    @Slot(float)
    def nudgeThrottle(self, delta: float) -> None:
        if self._driver is None:
            return
        new_val = max(0.0, min(1.0, round(self._desired_throttle + float(delta), 4)))
        self._desired_throttle = new_val
        self._driver.set_throttle(new_val)
        self.hudChanged.emit()

    @Slot()
    def resetMission(self) -> None:
        if self._driver is None:
            return
        self._events_log.clear()
        self._event_log_text = "等待事件…"
        self._desired_throttle = 0.0
        self._selected_def = ""
        self._highlighted_def = ""
        self._selected_title = "未选择零件"
        self._selected_info_text = self._default_info_text()
        self._status_text = "正在重置任务…"
        self._driver.request_reset()
        self._apply_render_frame_from_latest()
        self.hudChanged.emit()

    @Slot()
    def focusView(self) -> None:
        if self._scene is not None:
            self._scene.focus_rocket()
            self._follow_enabled = True
            self.hudChanged.emit()

    @Slot()
    def resetView(self) -> None:
        if self._scene is not None:
            self._scene.reset_view()
            self._follow_enabled = True
            self.hudChanged.emit()

    @Slot()
    def toggleFollow(self) -> None:
        if self._scene is not None:
            self._follow_enabled = bool(self._scene.toggle_follow())
            self.hudChanged.emit()

    @Slot(int, int)
    def handleKey(self, key: int, modifiers: int) -> None:
        # Qt key codes (portable across Qt versions)
        KEY_X, KEY_Z, KEY_SPACE, KEY_P, KEY_F, KEY_H, KEY_R = 88, 90, 32, 80, 70, 72, 82
        KEY_SHIFT, KEY_CONTROL = 0x01000020, 0x01000021
        KEY_1, KEY_2, KEY_3, KEY_4, KEY_5 = 49, 50, 51, 52, 53
        if key == KEY_X or key == KEY_SHIFT:
            self.nudgeThrottle(0.10)
        elif key == KEY_Z or key == KEY_CONTROL:
            self.nudgeThrottle(-0.10)
        elif key == KEY_SPACE:
            self.ignite()
        elif key == KEY_P:
            self.togglePause()
        elif key == KEY_F:
            self.focusView()
        elif key == KEY_H:
            self.resetView()
        elif key == KEY_R:
            self.resetMission()
        elif key == KEY_1:
            self.setTimeScale(1.0)
        elif key == KEY_2:
            self.setTimeScale(2.0)
        elif key == KEY_3:
            self.setTimeScale(5.0)
        elif key == KEY_4:
            self.setTimeScale(10.0)
        elif key == KEY_5:
            self.setTimeScale(50.0)

    # ------------------------------------------------------------------ render timer / FPS
    def _on_render_timer(self) -> None:
        now = time.monotonic()
        dt = now - self._timer_last
        self._timer_last = now
        if self._scene is not None:
            self._scene.tick(dt)
        self._fps_samples.append(now)
        while self._fps_samples and now - self._fps_samples[0] > 1.0:
            self._fps_samples.pop(0)
        fps = len(self._fps_samples)
        if fps != self._fps_last_display and now - getattr(self, "_fps_last_update", 0.0) >= 0.4:
            self._fps_last_display = fps
            self._fps_last_update = now
            self._fps_text = f"FPS {fps}"
            self.hudChanged.emit()

    # ------------------------------------------------------------------ Qt properties
    def _get_mission_time_text(self) -> str: return self._mission_time_text
    def _get_tick_text(self) -> str: return self._tick_text
    def _get_time_scale(self) -> float: return float(self._time_scale)
    def _get_paused(self) -> bool: return bool(self._paused)
    def _get_throttle_percent(self) -> float: return float(self._desired_throttle * 100.0)
    def _get_throttle_telemetry_text(self) -> str: return self._throttle_telemetry_text
    def _get_altitude_text(self) -> str: return self._altitude_text
    def _get_vertical_speed_text(self) -> str: return self._vertical_speed_text
    def _get_total_speed_text(self) -> str: return self._total_speed_text
    def _get_mass_text(self) -> str: return self._mass_text
    def _get_propellant_text(self) -> str: return self._propellant_text
    def _get_propellant_percent(self) -> float: return float(self._propellant_percent)
    def _get_thrust_text(self) -> str: return self._thrust_text
    def _get_twr_text(self) -> str: return self._twr_text
    def _get_engine_state_text(self) -> str: return self._engine_state_text
    def _get_landed_text(self) -> str: return self._landed_text
    def _get_rtt_text(self) -> str: return self._rtt_text
    def _get_fps_text(self) -> str: return self._fps_text
    def _get_engine_online(self) -> bool: return bool(self._engine_online)
    def _get_status_text(self) -> str: return self._status_text
    def _get_error_text(self) -> str: return self._error_text
    def _get_event_log_text(self) -> str: return self._event_log_text
    def _get_selected_title(self) -> str: return self._selected_title
    def _get_selected_info_text(self) -> str: return self._selected_info_text
    def _get_selected_visible(self) -> bool: return bool(self._selected_def)
    def _get_follow_enabled(self) -> bool: return bool(self._follow_enabled)
    def _get_part_count(self) -> int: return int(self._part_count)

    missionTimeText = Property(str, _get_mission_time_text, notify=hudChanged)
    tickText = Property(str, _get_tick_text, notify=hudChanged)
    timeScale = Property(float, _get_time_scale, notify=hudChanged)
    paused = Property(bool, _get_paused, notify=hudChanged)
    throttlePercent = Property(float, _get_throttle_percent, notify=hudChanged)
    throttleTelemetryText = Property(str, _get_throttle_telemetry_text, notify=hudChanged)
    altitudeText = Property(str, _get_altitude_text, notify=hudChanged)
    verticalSpeedText = Property(str, _get_vertical_speed_text, notify=hudChanged)
    totalSpeedText = Property(str, _get_total_speed_text, notify=hudChanged)
    massText = Property(str, _get_mass_text, notify=hudChanged)
    propellantText = Property(str, _get_propellant_text, notify=hudChanged)
    propellantPercent = Property(float, _get_propellant_percent, notify=hudChanged)
    thrustText = Property(str, _get_thrust_text, notify=hudChanged)
    twrText = Property(str, _get_twr_text, notify=hudChanged)
    engineStateText = Property(str, _get_engine_state_text, notify=hudChanged)
    landedText = Property(str, _get_landed_text, notify=hudChanged)
    rttText = Property(str, _get_rtt_text, notify=hudChanged)
    fpsText = Property(str, _get_fps_text, notify=hudChanged)
    engineOnline = Property(bool, _get_engine_online, notify=hudChanged)
    statusText = Property(str, _get_status_text, notify=hudChanged)
    errorText = Property(str, _get_error_text, notify=hudChanged)
    eventLogText = Property(str, _get_event_log_text, notify=hudChanged)
    selectedTitle = Property(str, _get_selected_title, notify=hudChanged)
    selectedInfoText = Property(str, _get_selected_info_text, notify=hudChanged)
    selectedVisible = Property(bool, _get_selected_visible, notify=hudChanged)
    followEnabled = Property(bool, _get_follow_enabled, notify=hudChanged)
    partCount = Property(int, _get_part_count, notify=hudChanged)