"""Qt Quick 3D implementation of :class:`SceneView`.

QML owns the declarative scene (sky/IBL, lights, post-processing, launch site, rocket
nodes, flames, particles, highlight shells); Python owns camera math, damped animation,
picking, the data-driven part payload and per-frame updates.
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QObject, QSize, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQuick import QQuickView

from ..assets import factory as asset_factory
from . import coordinates as co
from . import primitives
from .camera import OrbitCamera
from .picking import PickPart, build_pick_parts, pick_part
from .scene import RenderFrame, SceneDescription, ScenePart, SceneView

QML_DIR = Path(__file__).resolve().parents[1] / "qml"

# Layout tokens mirrored from qml/Theme.qml (used for camera framing insets).
def layout_metrics(width: float, height: float) -> Dict[str, float]:
    narrow = width < 1400 or height < 800
    edge = 16.0 if narrow else 24.0
    panel_w = 280.0 if narrow else 300.0
    topbar_h = 52.0 if narrow else 56.0
    dock_h = 76.0 if narrow else 84.0
    dock_bottom = 16.0 if narrow else 22.0
    gap = 12.0
    left = edge + panel_w + gap
    right = left
    top = edge + topbar_h + gap
    bottom = dock_bottom + dock_h + 14.0
    return {
        "narrow": 1.0 if narrow else 0.0,
        "edge": edge,
        "panelW": panel_w,
        "topbarH": topbar_h,
        "panelY": edge + topbar_h + 10.0,
        "dockH": dock_h,
        "dockBottom": dock_bottom,
        "dockW": 560.0 if narrow else 620.0,
        "gap": gap,
        "insetLeft": left,
        "insetRight": right,
        "insetTop": top,
        "insetBottom": bottom,
    }


class RenderBridge(QObject):
    """QML-facing render state (rocket pose, camera, flame, scene payload, selection)."""

    rocketChanged = Signal()
    cameraChanged = Signal()
    flameChanged = Signal()
    sceneChanged = Signal()
    selectionChanged = Signal()
    calloutChanged = Signal()
    viewChanged = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._rx = self._ry = self._rz = 0.0
        self._rqw, self._rqx, self._rqy, self._rqz = 1.0, 0.0, 0.0, 0.0
        self._ex = self._ey = self._ez = 0.0
        self._cx, self._cy, self._cz = 0.0, 4.0, 20.0
        self._cqw, self._cqx, self._cqy, self._cqz = 1.0, 0.0, 0.0, 0.0
        self._fov = 42.0
        self._flame = 0.0
        self._engine_on = False
        self._throttle = 0.0
        self._parts_json = "[]"
        self._adapters_json = "[]"
        self._site_json = "{}"
        self._nozzle_y = -1.0
        self._rocket_height = 8.0
        self._center_y = 0.0
        self._pad_top_y = 0.0
        self._ground_y = -1.4
        self._tower_yaw = 0.0
        self._scene_ready = True
        self._scene_version = 0
        self._selected_uid = -1
        self._hovered_uid = -1
        self._hover_visible = False
        self._sel_visible = False
        self._hover_x = 0.0
        self._hover_y = 0.0
        self._sel_x = 0.0
        self._sel_y = 0.0
        self._sel_title = ""
        self._sel_sub = ""
        self._sel_color = "#4DA3FF"
        self._follow = True
        self._shake_enabled = True

    # ------------------------------------------------------------ rocket pose
    def _get_rx(self) -> float: return self._rx
    def _get_ry(self) -> float: return self._ry
    def _get_rz(self) -> float: return self._rz
    def _get_rqw(self) -> float: return self._rqw
    def _get_rqx(self) -> float: return self._rqx
    def _get_rqy(self) -> float: return self._rqy
    def _get_rqz(self) -> float: return self._rqz
    rocketX = Property(float, _get_rx, notify=rocketChanged)
    rocketY = Property(float, _get_ry, notify=rocketChanged)
    rocketZ = Property(float, _get_rz, notify=rocketChanged)
    rocketQW = Property(float, _get_rqw, notify=rocketChanged)
    rocketQX = Property(float, _get_rqx, notify=rocketChanged)
    rocketQY = Property(float, _get_rqy, notify=rocketChanged)
    rocketQZ = Property(float, _get_rqz, notify=rocketChanged)

    def _get_ex(self) -> float: return self._ex
    def _get_ey(self) -> float: return self._ey
    def _get_ez(self) -> float: return self._ez
    # World-space position of the engine exhaust plane (flame / smoke anchor).
    exhaustX = Property(float, _get_ex, notify=rocketChanged)
    exhaustY = Property(float, _get_ey, notify=rocketChanged)
    exhaustZ = Property(float, _get_ez, notify=rocketChanged)

    def _recompute_exhaust(self) -> None:
        local = (0.0, self._nozzle_y - 0.05, 0.0)
        off = co.quat_rotate_vec((self._rqw, self._rqx, self._rqy, self._rqz), local)
        self._ex = self._rx + off[0]
        self._ey = self._ry + off[1]
        self._ez = self._rz + off[2]

    # ------------------------------------------------------------ camera
    def _get_cx(self) -> float: return self._cx
    def _get_cy(self) -> float: return self._cy
    def _get_cz(self) -> float: return self._cz
    def _get_cqw(self) -> float: return self._cqw
    def _get_cqx(self) -> float: return self._cqx
    def _get_cqy(self) -> float: return self._cqy
    def _get_cqz(self) -> float: return self._cqz
    def _get_fov(self) -> float: return self._fov
    camX = Property(float, _get_cx, notify=cameraChanged)
    camY = Property(float, _get_cy, notify=cameraChanged)
    camZ = Property(float, _get_cz, notify=cameraChanged)
    camQW = Property(float, _get_cqw, notify=cameraChanged)
    camQX = Property(float, _get_cqx, notify=cameraChanged)
    camQY = Property(float, _get_cqy, notify=cameraChanged)
    camQZ = Property(float, _get_cqz, notify=cameraChanged)
    camFov = Property(float, _get_fov, notify=cameraChanged)

    # ------------------------------------------------------------ flame / scene payload
    def _get_flame(self) -> float: return self._flame
    def _get_engine_on(self) -> bool: return self._engine_on
    def _get_throttle(self) -> float: return self._throttle
    flameLevel = Property(float, _get_flame, notify=flameChanged)
    engineOn = Property(bool, _get_engine_on, notify=flameChanged)
    throttleLevel = Property(float, _get_throttle, notify=flameChanged)

    def _get_parts_json(self) -> str: return self._parts_json
    def _get_adapters_json(self) -> str: return self._adapters_json
    def _get_site_json(self) -> str: return self._site_json
    def _get_nozzle_y(self) -> float: return self._nozzle_y
    def _get_rocket_height(self) -> float: return self._rocket_height
    def _get_center_y(self) -> float: return self._center_y
    def _get_pad_top_y(self) -> float: return self._pad_top_y
    def _get_ground_y(self) -> float: return self._ground_y
    def _get_tower_yaw(self) -> float: return self._tower_yaw
    def _get_scene_ready(self) -> bool: return self._scene_ready
    def _get_scene_version(self) -> int: return self._scene_version
    partsJson = Property(str, _get_parts_json, notify=sceneChanged)
    adaptersJson = Property(str, _get_adapters_json, notify=sceneChanged)
    siteJson = Property(str, _get_site_json, notify=sceneChanged)
    nozzleY = Property(float, _get_nozzle_y, notify=sceneChanged)
    rocketHeight = Property(float, _get_rocket_height, notify=sceneChanged)
    centerY = Property(float, _get_center_y, notify=sceneChanged)
    padTopY = Property(float, _get_pad_top_y, notify=sceneChanged)
    groundY = Property(float, _get_ground_y, notify=sceneChanged)
    towerYawRad = Property(float, _get_tower_yaw, notify=sceneChanged)
    sceneReady = Property(bool, _get_scene_ready, notify=sceneChanged)
    sceneVersion = Property(int, _get_scene_version, notify=sceneChanged)

    # ------------------------------------------------------------ selection / callout / view flags
    def _get_selected(self) -> int: return self._selected_uid
    def _get_hovered(self) -> int: return self._hovered_uid
    def _get_hover_visible(self) -> bool: return self._hover_visible
    def _get_sel_visible(self) -> bool: return self._sel_visible
    def _get_hover_x(self) -> float: return self._hover_x
    def _get_hover_y(self) -> float: return self._hover_y
    def _get_sel_x(self) -> float: return self._sel_x
    def _get_sel_y(self) -> float: return self._sel_y
    def _get_sel_title(self) -> str: return self._sel_title
    def _get_sel_sub(self) -> str: return self._sel_sub
    def _get_sel_color(self) -> str: return self._sel_color
    def _get_follow(self) -> bool: return self._follow
    def _get_shake(self) -> bool: return self._shake_enabled
    selectedUid = Property(int, _get_selected, notify=selectionChanged)
    hoveredUid = Property(int, _get_hovered, notify=selectionChanged)
    hoverVisible = Property(bool, _get_hover_visible, notify=calloutChanged)
    selVisible = Property(bool, _get_sel_visible, notify=calloutChanged)
    hoverX = Property(float, _get_hover_x, notify=calloutChanged)
    hoverY = Property(float, _get_hover_y, notify=calloutChanged)
    selX = Property(float, _get_sel_x, notify=calloutChanged)
    selY = Property(float, _get_sel_y, notify=calloutChanged)
    selTitle = Property(str, _get_sel_title, notify=calloutChanged)
    selSub = Property(str, _get_sel_sub, notify=calloutChanged)
    selColor = Property(str, _get_sel_color, notify=calloutChanged)
    followEnabled = Property(bool, _get_follow, notify=viewChanged)
    shakeEnabled = Property(bool, _get_shake, notify=viewChanged)

    # ------------------------------------------------------------ setters (main thread)
    def set_rocket(self, pos: Sequence[float], quat: Sequence[float]) -> None:
        q = co.quat_normalize(quat)
        if (
            abs(pos[0] - self._rx) > 1e-6 or abs(pos[1] - self._ry) > 1e-6 or abs(pos[2] - self._rz) > 1e-6
            or abs(q[0] - self._rqw) + abs(q[1] - self._rqx) + abs(q[2] - self._rqy) + abs(q[3] - self._rqz) > 1e-7
        ):
            self._rx, self._ry, self._rz = float(pos[0]), float(pos[1]), float(pos[2])
            self._rqw, self._rqx, self._rqy, self._rqz = q
            self._recompute_exhaust()
            self.rocketChanged.emit()

    def set_camera(self, pos: Sequence[float], quat: Sequence[float], fov: float) -> None:
        self._cx, self._cy, self._cz = float(pos[0]), float(pos[1]), float(pos[2])
        self._cqw, self._cqx, self._cqy, self._cqz = co.quat_normalize(quat)
        self._fov = float(fov)
        self.cameraChanged.emit()

    def set_flame(self, level: float, engine_on: bool, throttle: float = 0.0) -> None:
        level = 0.0 if not engine_on else max(0.0, min(1.0, float(level)))
        throttle = max(0.0, min(1.0, float(throttle)))
        if abs(level - self._flame) > 1e-4 or engine_on != self._engine_on or abs(throttle - self._throttle) > 1e-4:
            self._flame = level
            self._engine_on = bool(engine_on)
            self._throttle = throttle
            self.flameChanged.emit()

    def set_scene(
        self,
        parts_json: str,
        adapters_json: str,
        nozzle_y: float,
        rocket_height: float,
        center_y: float,
        pad_top_y: float,
        ground_y: float,
        tower_yaw: float,
        ready: bool = True,
        site_json: str = "{}",
    ) -> None:
        self._parts_json = parts_json
        self._adapters_json = adapters_json
        self._site_json = site_json
        self._nozzle_y = float(nozzle_y)
        self._rocket_height = float(rocket_height)
        self._center_y = float(center_y)
        self._pad_top_y = float(pad_top_y)
        self._ground_y = float(ground_y)
        self._tower_yaw = float(tower_yaw)
        self._scene_ready = bool(ready)
        self._scene_version += 1
        self._recompute_exhaust()
        self.sceneChanged.emit()
        self.rocketChanged.emit()

    def set_selection(self, selected_uid: int, hovered_uid: int) -> None:
        if selected_uid != self._selected_uid or hovered_uid != self._hovered_uid:
            self._selected_uid = int(selected_uid)
            self._hovered_uid = int(hovered_uid)
            self.selectionChanged.emit()

    def set_callout(self, sel_visible: bool, sel_x: float, sel_y: float, hover_visible: bool, hover_x: float, hover_y: float) -> None:
        def _chg(a: float, b: float) -> bool:
            return abs(a - b) > 0.25
        if (
            sel_visible != self._sel_visible or hover_visible != self._hover_visible
            or _chg(sel_x, self._sel_x) or _chg(sel_y, self._sel_y) or _chg(hover_x, self._hover_x) or _chg(hover_y, self._hover_y)
        ):
            self._sel_visible = sel_visible
            self._sel_x, self._sel_y = sel_x, sel_y
            self._hover_visible = hover_visible
            self._hover_x, self._hover_y = hover_x, hover_y
            self.calloutChanged.emit()

    def set_sel_labels(self, title: str, sub: str, color: str) -> None:
        if title != self._sel_title or sub != self._sel_sub or color != self._sel_color:
            self._sel_title = title
            self._sel_sub = sub
            self._sel_color = color
            self.calloutChanged.emit()

    def set_view_flags(self, follow: bool, shake_enabled: bool) -> None:
        if follow != self._follow or shake_enabled != self._shake_enabled:
            self._follow = bool(follow)
            self._shake_enabled = bool(shake_enabled)
            self.viewChanged.emit()


class QtSceneView(SceneView):
    """SceneView backed by a QQuickView whose root is ``Main.qml``."""

    def __init__(self, backend: QObject, qml_dir: Path | str = QML_DIR, width: int = 1600, height: int = 1000, title: str = "PCWEngine") -> None:
        self.qml_dir = Path(qml_dir)
        self.bridge = RenderBridge()
        self.camera = OrbitCamera()
        self.scene: Optional[SceneDescription] = None
        self.frame = RenderFrame()
        self._margins_override: Optional[Tuple[float, float, float, float]] = None
        self._labels: Dict[int, Tuple[str, str, str]] = {}

        self.view = QQuickView()
        self.view.setResizeMode(QQuickView.SizeRootObjectToView)
        self.view.setTitle(title)
        self.view.setMinimumSize(QSize(1280, 720))
        self.view.setColor(QColor("#0b1420"))
        ctx = self.view.rootContext()
        ctx.setContextProperty("bridge", self.bridge)
        ctx.setContextProperty("backend", backend)
        ctx.setContextProperty("metrics", layout_metrics(width, height))
        ctx.setContextProperty("assetBase", asset_factory.file_url(asset_factory.ASSET_DIR) + "/")
        self._metrics = layout_metrics(width, height)

        # fps sampling
        self._fps_lock = threading.Lock()
        self._frame_times: Deque[float] = deque(maxlen=240)
        self._frames_total = 0
        self._sample_start = time.perf_counter()
        self._sample_frames_before = 0
        self._last_frame_cb = 0.0
        self._last_rocket_pos = (0.0, 0.0, 0.0)
        self._last_rocket_quat = (1.0, 0.0, 0.0, 0.0)
        self._sel_uid = -1
        self._hover_uid = -1
        self._ready = False

        url = QUrl.fromLocalFile(str(self.qml_dir / "Main.qml"))
        self.view.setSource(url)
        if self.view.status() == QQuickView.Error:
            errs = "; ".join(e.toString() for e in self.view.errors())
            raise RuntimeError(f"QML load failed: {errs}")
        self.view.frameSwapped.connect(self._on_frame_swapped, type=Qt.ConnectionType.QueuedConnection)
        self.view.widthChanged.connect(self._on_view_resized)
        self.view.heightChanged.connect(self._on_view_resized)
        self.view.setWidth(width)
        self.view.setHeight(height)
        self._ready = True

    # ------------------------------------------------------------ frames / fps
    def _on_frame_swapped(self) -> None:
        now = time.perf_counter()
        with self._fps_lock:
            self._frame_times.append(now)
            self._frames_total += 1

    def fps_current(self, window: float = 1.0) -> float:
        now = time.perf_counter()
        with self._fps_lock:
            times = [t for t in self._frame_times if t >= now - window]
        if len(times) < 2:
            return 0.0
        span = times[-1] - times[0]
        return (len(times) - 1) / span if span > 0 else 0.0

    def fps_summary(self) -> Dict[str, Any]:
        now = time.perf_counter()
        with self._fps_lock:
            times = list(self._frame_times)
        out: Dict[str, Any] = {"frames_total": self._frames_total, "instant_fps": round(self.fps_current(0.5), 1)}
        if len(times) >= 2:
            span = times[-1] - times[0]
            out["avg_fps_recent"] = round((len(times) - 1) / span, 1) if span > 0 else 0.0
            dts = [b - a for a, b in zip(times, times[1:]) if b > a]
            if dts:
                dts_sorted = sorted(dts)
                p95 = dts_sorted[min(len(dts_sorted) - 1, int(len(dts_sorted) * 0.95))]
                out["p95_frame_ms"] = round(p95 * 1000.0, 2)
        return out

    def reset_fps_window(self) -> None:
        now = time.perf_counter()
        with self._fps_lock:
            self._frame_times.clear()
            self._sample_start = now
            self._sample_frames_before = self._frames_total

    def window_fps(self) -> float:
        """Frames rendered since the last reset_fps_window divided by elapsed wall time."""
        now = time.perf_counter()
        with self._fps_lock:
            n = self._frames_total - self._sample_frames_before
            elapsed = max(1e-6, now - self._sample_start)
        return n / elapsed

    def window_frame_count(self) -> int:
        with self._fps_lock:
            return self._frames_total - self._sample_frames_before

    # ------------------------------------------------------------ viewport / margins
    def _compute_margins(self, w: float, h: float) -> Tuple[float, float, float, float]:
        if self._margins_override is not None:
            return self._margins_override
        m = layout_metrics(w, h)
        return (m["insetLeft"], m["insetRight"], m["insetTop"], m["insetBottom"])

    def _on_view_resized(self) -> None:
        w, h = self.view.width(), self.view.height()
        if w <= 0 or h <= 0:
            return
        self._metrics = layout_metrics(w, h)
        self.view.rootContext().setContextProperty("metrics", self._metrics)
        l, r, t, b = self._compute_margins(w, h)
        self.camera.set_viewport(w, h, (l, r, t, b))
        self._push_camera()

    def resize(self, width: int, height: int) -> None:
        self.view.resize(int(width), int(height))
        self._on_view_resized()
        app = QGuiApplication.instance()
        if app is not None:
            app.processEvents()

    def set_margins(self, left: float, right: float, top: float, bottom: float) -> None:
        self._margins_override = (float(left), float(right), float(top), float(bottom))
        self._on_view_resized()

    def screen_size(self) -> Tuple[int, int]:
        return (self.view.width(), self.view.height())

    # ------------------------------------------------------------ scene
    def set_part_labels(self, labels: Dict[int, Tuple[str, str, str]]) -> None:
        self._labels = dict(labels)
        self._apply_sel_labels()

    def load_scene(self, scene: SceneDescription) -> None:
        self.scene = scene
        parts_payload = []
        for p in scene.parts:
            parts_payload.append({
                "uid": p.uid,
                "def": p.def_id,
                "role": p.role,
                "url": p.asset_url,
                "px": round(p.position[0], 5),
                "py": round(p.position[1], 5),
                "pz": round(p.position[2], 5),
                "qw": round(p.rotation[0], 6),
                "qx": round(p.rotation[1], 6),
                "qy": round(p.rotation[2], 6),
                "qz": round(p.rotation[3], 6),
                "sx": round(p.size[0], 4),
                "sy": round(p.size[1], 4),
                "sz": round(p.size[2], 4),
                "color": p.color,
                "shapes": primitives.part_shapes(p),
            })
        adapters_payload = [{
            "url": a.asset_url,
            "px": round(a.position[0], 5),
            "py": round(a.position[1], 5),
            "pz": round(a.position[2], 5),
            "shapes": primitives.adapter_shapes(a),
        } for a in scene.adapters]
        site_json = json.dumps(primitives.site_payload(scene), ensure_ascii=False)
        w, h = self.screen_size()
        self.camera.configure(scene, w, h, self._compute_margins(w, h))
        self.frame = RenderFrame(
            rocket_pos=scene.initial_position,
            rocket_quat=scene.initial_rotation,
            nozzle_y=scene.nozzle_y,
        )
        self._sel_uid = -1
        self._hover_uid = -1
        self._last_rocket_pos = scene.initial_position
        self._last_rocket_quat = scene.initial_rotation
        self.bridge.set_scene(
            json.dumps(parts_payload, ensure_ascii=False),
            json.dumps(adapters_payload, ensure_ascii=False),
            scene.nozzle_y,
            scene.height,
            scene.center_y,
            scene.pad_top_y,
            scene.ground_y,
            scene.tower_yaw_rad,
            True,
            site_json,
        )
        self.bridge.set_selection(-1, -1)
        self.bridge.set_rocket(scene.initial_position, scene.initial_rotation)
        self.bridge.set_flame(0.0, False, 0.0)
        self.bridge.set_view_flags(True, self.camera.shake_enabled)
        self._push_camera()
        self._apply_sel_labels()

    def apply_frame(self, frame: RenderFrame) -> None:
        self.frame = frame
        self._last_rocket_pos = frame.rocket_pos
        self._last_rocket_quat = frame.rocket_quat
        self.bridge.set_rocket(frame.rocket_pos, frame.rocket_quat)
        self.bridge.set_flame(frame.flame_level, frame.engine_on, frame.throttle)
        if frame.selected_uid != self._sel_uid or frame.hovered_uid != self._hover_uid:
            self._sel_uid = frame.selected_uid
            self._hover_uid = frame.hovered_uid
            self.bridge.set_selection(self._sel_uid, self._hover_uid)
            self._apply_sel_labels()
        shake = 0.0
        if frame.engine_on and frame.flame_level > 0.01:
            shake = 0.30 + 0.70 * frame.flame_level
            # far away from the pad the perceived shaking fades out
            alt = max(0.0, frame.rocket_pos[1] - (self.scene.pad_top_y if self.scene else 0.0))
            shake *= max(0.25, min(1.0, 1.0 - alt / 160.0))
        self.camera.set_shake(shake)

    def tick(self, dt: float) -> bool:
        moved = self.camera.update(dt, self._last_rocket_pos, self._last_rocket_quat)
        if moved:
            self._push_camera()
        self._update_callouts()
        return moved

    def _push_camera(self) -> None:
        pose = self.camera.pose()
        self.bridge.set_camera(pose.position, pose.quat, pose.fov)

    def _local_to_world(self, local: Sequence[float]) -> Tuple[float, float, float]:
        return co.vec_add(self._last_rocket_pos, co.quat_rotate_vec(self._last_rocket_quat, local))

    def _update_callouts(self) -> None:
        pose = self.camera.pose(with_shake=False)
        w, h = self.camera.width, self.camera.height
        sel_vis, sel_x, sel_y = False, 0.0, 0.0
        if self.scene is not None and self._sel_uid >= 0:
            p = self.scene.part_by_uid(self._sel_uid)
            if p is not None:
                top_local = (p.position[0], p.position[1] + p.size[1] * 0.5 + 0.10, p.position[2])
                scr = self.camera.project(self._local_to_world(top_local), pose)
                if scr is not None and -40 <= scr[0] <= w + 40 and -40 <= scr[1] <= h + 40:
                    sel_vis, sel_x, sel_y = True, scr[0], scr[1]
        hov_vis, hov_x, hov_y = False, 0.0, 0.0
        if self.scene is not None and self._hover_uid >= 0:
            p = self.scene.part_by_uid(self._hover_uid)
            if p is not None:
                top_local = (p.position[0], p.position[1] + p.size[1] * 0.5 + 0.06, p.position[2])
                scr = self.camera.project(self._local_to_world(top_local), pose)
                if scr is not None and -20 <= scr[0] <= w + 20 and -20 <= scr[1] <= h + 20:
                    hov_vis, hov_x, hov_y = True, scr[0], scr[1]
        self.bridge.set_callout(sel_vis, sel_x, sel_y, hov_vis, hov_x, hov_y)

    def _apply_sel_labels(self) -> None:
        title, sub, color = self._labels.get(self._sel_uid, ("", "", "#4DA3FF"))
        self.bridge.set_sel_labels(title, sub, color)

    # ------------------------------------------------------------ camera ops
    def orbit(self, delta_yaw_deg: float, delta_pitch_deg: float) -> None:
        self.camera.orbit(delta_yaw_deg, delta_pitch_deg)

    def pan(self, dx_px: float, dy_px: float) -> None:
        self.camera.pan(dx_px, dy_px)

    def zoom(self, steps: float, cursor_x: Optional[float] = None, cursor_y: Optional[float] = None) -> None:
        self.camera.zoom(steps, cursor_x, cursor_y)

    def focus_part(self, uid: int) -> Optional[int]:
        if self.scene is None:
            return None
        p = self.scene.part_by_uid(uid)
        if p is None:
            return None
        extent = max(p.size[0], p.size[1], p.size[2])
        self.camera.focus(p.position, extent)
        return uid

    def focus_rocket(self) -> None:
        self.camera.focus_rocket()

    def reset_view(self, snap: bool = False) -> None:
        self.camera.reset(snap=snap)
        if snap:
            self._push_camera()
        self.bridge.set_view_flags(self.camera.follow, self.camera.shake_enabled)

    def toggle_follow(self) -> bool:
        f = self.camera.toggle_follow()
        self.bridge.set_view_flags(f, self.camera.shake_enabled)
        return f

    def set_follow(self, follow: bool) -> None:
        self.camera.set_follow(bool(follow))
        self.bridge.set_view_flags(self.camera.follow, self.camera.shake_enabled)

    def set_shake_enabled(self, enabled: bool) -> None:
        self.camera.shake_enabled = bool(enabled)
        self.bridge.set_view_flags(self.camera.follow, self.camera.shake_enabled)

    def snap_camera(self) -> None:
        """Force camera smoothing to settle immediately (used by tests/evidence)."""
        self.camera.snap()
        self._push_camera()
        self._update_callouts()

    # ------------------------------------------------------------ picking
    def pick(self, x: float, y: float) -> Optional[int]:
        if self.scene is None:
            return None
        pose = self.camera.pose(with_shake=False)
        origin, direction = self.camera.ray_from_screen(x, y, pose)
        parts = build_pick_parts(self.scene, self._last_rocket_pos, self._last_rocket_quat)
        hit = pick_part(parts, origin, direction)
        return None if hit is None else hit.uid

    def project_point(self, world_xyz: Sequence[float]) -> Optional[Tuple[float, float]]:
        return self.camera.project((world_xyz[0], world_xyz[1], world_xyz[2]), self.camera.pose(with_shake=False))

    def screen_position_of_uid(self, uid: int) -> Optional[Tuple[float, float]]:
        if self.scene is None:
            return None
        p = self.scene.part_by_uid(uid)
        if p is None:
            return None
        return self.project_point(self._local_to_world(p.position))

    def camera_info(self) -> Dict[str, Any]:
        info = self.camera.info()
        pose = self.camera.pose(with_shake=False)
        info.update({
            "position": [round(v, 3) for v in pose.position],
            "rocket_pos": [round(v, 3) for v in self._last_rocket_pos],
            "fps": self.fps_summary(),
        })
        return info

    # ------------------------------------------------------------ window
    def show(self) -> None:
        self.view.show()

    def close(self) -> None:
        try:
            self.view.close()
        except Exception:
            pass
        try:
            # Unload the QML tree while Python-owned context objects (bridge/backend) are
            # still alive, so no binding evaluates against a destroyed context property.
            self.view.setSource(QUrl())
        except Exception:
            pass

    def grab(self, path: Optional[str | Path] = None) -> QImage:
        img = self.view.grabWindow()
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            img.save(str(path), "PNG")
        return img