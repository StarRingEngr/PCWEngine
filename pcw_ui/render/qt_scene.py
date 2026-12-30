"""Qt Quick 3D implementation of :class:`SceneView` (v3).

The bridge exposes everything QML needs as read-only properties; QML never parses files or
computes flight/attitude math.  v3 highlights:

* **Craft-fixed flight render frame** — the rocket node stays at the constant ``anchor``
  (render origin); ``worldX/Y/Z`` carries the per-frame translation that shifts the whole
  environment so it follows the craft through the world.  The camera target is fixed to the
  anchor (see :mod:`pcw_ui.render.camera`), so the craft centre is pinned to the same pixel
  every frame (zero camera shake / drift).
* **Parameterised QML root** — ``app="flight"`` loads ``qml_flight/FlightRoot.qml`` and
  ``app="design"`` loads ``qml_design/DesignRoot.qml``.  Shared visual components live in
  ``pcw_ui/qml`` (imported relatively by both roots); the designer and the flight app keep
  separate controllers, keymaps, settings files and panel layouts.
* **Layered engine visuals** — fixed mount shapes live in the part payload; the swivelling
  nozzle group is a child node at the gimbal pivot whose quaternion comes from ``enginesJson``
  each frame; plumes carry their own rocket-local position + quaternion so they follow the
  nozzle exit and the core's ``exhaust_dir_body``.
* Frame pacing uses an off-screen 1 px tick rectangle to wake the on-demand QQuickView
  render loop (no QML ``Timer``, no opacity animations).
"""

from __future__ import annotations

import json
import math
import os
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QObject, QSize, Qt, QUrl, Signal, Slot
from PySide6.QtQuick import QQuickView

from ..assets import authored as authored_assets
from ..assets import factory as asset_factory
from . import attitude_gizmo as gizmo
from . import coordinates as co
from . import picking, primitives
from .camera import OrbitCamera
from .scene import RenderFrame, SceneDescription, ScenePart, SceneView

QML_DIR = Path(__file__).resolve().parents[1] / "qml"
QML_FLIGHT_DIR = Path(__file__).resolve().parents[1] / "qml_flight"
QML_DESIGN_DIR = Path(__file__).resolve().parents[1] / "qml_design"

APP_ROOTS: Dict[str, Tuple[Path, str]] = {
    "flight": (QML_FLIGHT_DIR, "FlightRoot.qml"),
    "design": (QML_DESIGN_DIR, "DesignRoot.qml"),
}

FLIGHT_APP = "flight"
DESIGN_APP = "design"


# ---------------------------------------------------------------------- layout metrics
def layout_metrics(width: float, height: float) -> Dict[str, float]:
    """Flight HUD layout metrics (logical px) — default anchor for floating panels."""
    w, h = float(width), float(height)
    narrow = w < 1400.0 or h < 800.0
    edge = 12.0 if narrow else 16.0
    top_h = 40.0 if narrow else 44.0
    telemetry_w = 276.0 if narrow else 300.0
    telemetry_h = 290.0 if narrow else 330.0
    stage_w = 330.0 if narrow else 356.0
    stage_h = 112.0 if narrow else 124.0
    events_w = 330.0 if narrow else 356.0
    events_h = 136.0 if narrow else 158.0
    gap = 10.0
    panel_y = edge + top_h + 8.0
    return {
        "edge": edge,
        "topH": top_h,
        "gap": gap,
        "panelY": panel_y,
        "telemetryW": telemetry_w,
        "telemetryH": telemetry_h,
        "telemetryX": w - edge - telemetry_w,
        "telemetryY": panel_y,
        "stageW": stage_w,
        "stageH": stage_h,
        "stageX": edge,
        "stageY": h - edge - stage_h,
        "eventsW": events_w,
        "eventsH": events_h,
        "eventsX": edge,
        "eventsY": h - edge - stage_h - gap - events_h,
        "insetLeft": edge,
        "insetRight": telemetry_w + edge * 2.0,
        "insetTop": panel_y,
        "insetBottom": stage_h + edge * 2.0,
        "width": w,
        "height": h,
    }


def design_layout_metrics(width: float, height: float) -> Dict[str, float]:
    """Designer default floating-panel layout (logical px)."""
    w, h = float(width), float(height)
    narrow = w < 1400.0 or h < 800.0
    edge = 12.0 if narrow else 16.0
    top_h = 40.0 if narrow else 44.0
    parts_w = 252.0 if narrow else 276.0
    insp_w = 288.0 if narrow else 320.0
    panel_y = edge + top_h + 8.0
    body_h = h - panel_y - edge
    parts_h = min(body_h, max(240.0, body_h * 0.58))
    insp_h = max(260.0, body_h)
    stage_h = 128.0 if narrow else 144.0
    summary_h = 148.0 if narrow else 164.0
    return {
        "edge": edge,
        "topH": top_h,
        "gap": 10.0,
        "panelY": panel_y,
        "partsX": edge,
        "partsY": panel_y,
        "partsW": parts_w,
        "partsH": parts_h,
        "stageX": edge,
        "stageY": panel_y + parts_h + 10.0,
        "stageW": parts_w,
        "stageH": stage_h,
        "inspX": w - edge - insp_w,
        "inspY": panel_y,
        "inspW": insp_w,
        "inspH": insp_h,
        "summaryW": insp_w,
        "summaryH": summary_h,
        "summaryX": w - edge - insp_w,
        "summaryY": h - edge - summary_h,
        "insetLeft": edge,
        "insetRight": edge,
        "insetTop": panel_y,
        "insetBottom": edge,
        "width": w,
        "height": h,
    }


# ---------------------------------------------------------------------- bridge
class RenderBridge(QObject):
    rocketChanged = Signal()
    cameraChanged = Signal()
    flameChanged = Signal()
    sceneChanged = Signal()
    selectionChanged = Signal()
    calloutChanged = Signal()
    viewChanged = Signal()
    fxChanged = Signal()
    modeChanged = Signal()
    frameTickChanged = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._rocket = [0.0, 0.0, 0.0]
        self._quat = [1.0, 0.0, 0.0, 0.0]
        self._world = [0.0, 0.0, 0.0]
        self._craft_fixed = True
        self._camera = [0.0, 0.0, 20.0]
        self._cam_quat = [1.0, 0.0, 0.0, 0.0]
        self._fov = 42.0
        self._near = 0.2
        self._far = 900.0
        self._flame = 0.0
        self._engine_on = False
        self._throttle = 0.0
        self._parts_json = "[]"
        self._adapters_json = "[]"
        self._site_json = "{}"
        self._studio_json = "{}"
        self._smoke_json = "[]"
        self._nozzle_y = -1.0
        self._rocket_height = 1.0
        self._center_y = 0.0
        self._pad_top_y = 0.0
        self._ground_y = -1.4
        self._tower_yaw = 0.0
        self._scene_ready = False
        self._scene_version = 0
        self._selected = -1
        self._hovered = -1
        self._hover_visible = False
        self._sel_visible = False
        self._hover_pos = [0.0, 0.0]
        self._sel_pos = [0.0, 0.0]
        self._sel_title = ""
        self._sel_sub = ""
        self._sel_color = "#4DA3FF"
        self._follow = True
        self._ring_json = ""
        self._engines_json = "[]"
        self._markers_json = "[]"
        self._plume_json = "[]"
        self._canopy_json = "[]"
        self._smoke = 0.0
        self._studio_mode = False
        self._frame_tick = 0
        # anti-flicker layer switches (A/B diagnostics): env PCW_LAYER_OFF=shadows,plume,...
        self._layers: Dict[str, bool] = {"shadows": True, "plume": True, "smoke": True, "highlight": True, "rings": True, "clip": True}
        for tok in str(os.environ.get("PCW_LAYER_OFF", "")).split(","):
            t = tok.strip().lower()
            if t in self._layers:
                self._layers[t] = False

    # ---- helpers
    def _set_vec(self, field: List[float], values: Sequence[float], eps: float = 1e-6) -> bool:
        changed = False
        for i in range(3):
            v = float(values[i])
            if abs(v - field[i]) > eps:
                field[i] = v
                changed = True
        return changed

    # rocket node (render frame position) + quaternion + world offset
    rocketX = Property(float, lambda s: s._rocket[0], notify=rocketChanged)
    rocketY = Property(float, lambda s: s._rocket[1], notify=rocketChanged)
    rocketZ = Property(float, lambda s: s._rocket[2], notify=rocketChanged)
    rocketQW = Property(float, lambda s: s._quat[0], notify=rocketChanged)
    rocketQX = Property(float, lambda s: s._quat[1], notify=rocketChanged)
    rocketQY = Property(float, lambda s: s._quat[2], notify=rocketChanged)
    rocketQZ = Property(float, lambda s: s._quat[3], notify=rocketChanged)
    worldX = Property(float, lambda s: s._world[0], notify=rocketChanged)
    worldY = Property(float, lambda s: s._world[1], notify=rocketChanged)
    worldZ = Property(float, lambda s: s._world[2], notify=rocketChanged)
    craftFixed = Property(bool, lambda s: s._craft_fixed, notify=modeChanged)

    # camera
    camX = Property(float, lambda s: s._camera[0], notify=cameraChanged)
    camY = Property(float, lambda s: s._camera[1], notify=cameraChanged)
    camZ = Property(float, lambda s: s._camera[2], notify=cameraChanged)
    camQW = Property(float, lambda s: s._cam_quat[0], notify=cameraChanged)
    camQX = Property(float, lambda s: s._cam_quat[1], notify=cameraChanged)
    camQY = Property(float, lambda s: s._cam_quat[2], notify=cameraChanged)
    camQZ = Property(float, lambda s: s._cam_quat[3], notify=cameraChanged)
    camFov = Property(float, lambda s: s._fov, notify=cameraChanged)
    camNear = Property(float, lambda s: s._near, notify=cameraChanged)
    camFar = Property(float, lambda s: s._far, notify=cameraChanged)

    flameLevel = Property(float, lambda s: s._flame, notify=flameChanged)
    engineOn = Property(bool, lambda s: s._engine_on, notify=flameChanged)
    throttleLevel = Property(float, lambda s: s._throttle, notify=flameChanged)

    partsJson = Property(str, lambda s: s._parts_json, notify=sceneChanged)
    adaptersJson = Property(str, lambda s: s._adapters_json, notify=sceneChanged)
    siteJson = Property(str, lambda s: s._site_json, notify=sceneChanged)
    studioJson = Property(str, lambda s: s._studio_json, notify=sceneChanged)
    smokeJson = Property(str, lambda s: s._smoke_json, notify=sceneChanged)
    nozzleY = Property(float, lambda s: s._nozzle_y, notify=sceneChanged)
    rocketHeight = Property(float, lambda s: s._rocket_height, notify=sceneChanged)
    centerY = Property(float, lambda s: s._center_y, notify=sceneChanged)
    padTopY = Property(float, lambda s: s._pad_top_y, notify=sceneChanged)
    groundY = Property(float, lambda s: s._ground_y, notify=sceneChanged)
    towerYawRad = Property(float, lambda s: s._tower_yaw, notify=sceneChanged)
    sceneReady = Property(bool, lambda s: s._scene_ready, notify=sceneChanged)
    sceneVersion = Property(int, lambda s: s._scene_version, notify=sceneChanged)

    selectedUid = Property(int, lambda s: s._selected, notify=selectionChanged)
    hoveredUid = Property(int, lambda s: s._hovered, notify=selectionChanged)
    hoverVisible = Property(bool, lambda s: s._hover_visible, notify=calloutChanged)
    selVisible = Property(bool, lambda s: s._sel_visible, notify=calloutChanged)
    hoverX = Property(float, lambda s: s._hover_pos[0], notify=calloutChanged)
    hoverY = Property(float, lambda s: s._hover_pos[1], notify=calloutChanged)
    selX = Property(float, lambda s: s._sel_pos[0], notify=calloutChanged)
    selY = Property(float, lambda s: s._sel_pos[1], notify=calloutChanged)
    selTitle = Property(str, lambda s: s._sel_title, notify=calloutChanged)
    selSub = Property(str, lambda s: s._sel_sub, notify=calloutChanged)
    selColor = Property(str, lambda s: s._sel_color, notify=calloutChanged)
    followEnabled = Property(bool, lambda s: s._follow, notify=viewChanged)

    ringJson = Property(str, lambda s: s._ring_json, notify=fxChanged)
    enginesJson = Property(str, lambda s: s._engines_json, notify=fxChanged)
    markersJson = Property(str, lambda s: s._markers_json, notify=fxChanged)
    plumeJson = Property(str, lambda s: s._plume_json, notify=fxChanged)
    canopyJson = Property(str, lambda s: s._canopy_json, notify=fxChanged)
    smokeOpacity = Property(float, lambda s: s._smoke, notify=fxChanged)
    studioMode = Property(bool, lambda s: s._studio_mode, notify=modeChanged)
    frameTick = Property(int, lambda s: s._frame_tick, notify=frameTickChanged)

    # anti-flicker layer switches (for per-layer A/B evidence; all default True)
    layerChanged = Signal()
    layerShadows = Property(bool, lambda s: s._layers["shadows"], notify=layerChanged)
    layerPlume = Property(bool, lambda s: s._layers["plume"], notify=layerChanged)
    layerSmoke = Property(bool, lambda s: s._layers["smoke"], notify=layerChanged)
    layerHighlight = Property(bool, lambda s: s._layers["highlight"], notify=layerChanged)
    layerRings = Property(bool, lambda s: s._layers["rings"], notify=layerChanged)
    layerClip = Property(bool, lambda s: s._layers["clip"], notify=layerChanged)

    @Slot(str, bool)
    def setLayer(self, name: str, enabled: bool) -> None:
        key = str(name or "").lower()
        if key in self._layers and bool(enabled) != self._layers[key]:
            self._layers[key] = bool(enabled)
            self.layerChanged.emit()

    @Slot(str, result=bool)
    def layerEnabled(self, name: str) -> bool:
        return bool(self._layers.get(str(name or "").lower(), True))

    def layer_states(self) -> Dict[str, bool]:
        return dict(self._layers)

    # ---- setters
    def set_rocket(self, pos: Sequence[float], quat: Sequence[float]) -> None:
        ch = self._set_vec(self._rocket, pos)
        q = [float(quat[0]), float(quat[1]), float(quat[2]), float(quat[3])]
        if any(abs(q[i] - self._quat[i]) > 1e-7 for i in range(4)):
            # keep the quaternion double-cover continuous (q and -q are the same rotation)
            if sum(self._quat[i] * q[i] for i in range(4)) < 0.0:
                q = [-v for v in q]
            self._quat = q
            ch = True
        if ch:
            self.rocketChanged.emit()

    def set_world_offset(self, offset: Sequence[float]) -> None:
        if self._set_vec(self._world, offset):
            self.rocketChanged.emit()

    def set_craft_fixed(self, fixed: bool) -> None:
        if bool(fixed) != self._craft_fixed:
            self._craft_fixed = bool(fixed)
            self.modeChanged.emit()

    def set_camera(self, pos: Sequence[float], quat: Sequence[float], fov: float, near: Optional[float] = None, far: Optional[float] = None) -> None:
        changed = False
        for i in range(3):
            v = float(pos[i])
            if abs(v - self._camera[i]) > 1e-5:
                self._camera[i] = v
                changed = True
        q = [float(quat[0]), float(quat[1]), float(quat[2]), float(quat[3])]
        if any(abs(q[i] - self._cam_quat[i]) > 1e-7 for i in range(4)):
            self._cam_quat = q
            changed = True
        if abs(float(fov) - self._fov) > 1e-6:
            self._fov = float(fov)
            changed = True
        if near is not None and abs(float(near) - self._near) > 1e-5:
            self._near = float(near)
            changed = True
        if far is not None and abs(float(far) - self._far) > max(0.5, 1e-4 * self._far):
            self._far = float(far)
            changed = True
        if changed:
            self.cameraChanged.emit()

    def set_flame(self, level: float, engine_on: bool, throttle: float = 0.0) -> None:
        lvl = float(level)
        ch = abs(lvl - self._flame) > 1e-4 or bool(engine_on) != self._engine_on or abs(float(throttle) - self._throttle) > 1e-4
        if ch:
            self._flame = lvl
            self._engine_on = bool(engine_on)
            self._throttle = float(throttle)
            self.flameChanged.emit()

    def set_scene(
        self,
        parts_json: str,
        adapters_json: str,
        site_json: str,
        studio_json: str,
        nozzle_y: float,
        rocket_height: float,
        center_y: float,
        pad_top_y: float,
        ground_y: float,
        tower_yaw: float,
    ) -> None:
        self._parts_json = parts_json
        self._adapters_json = adapters_json
        self._site_json = site_json
        self._studio_json = studio_json
        self._smoke_json = json.dumps(primitives.smoke_shapes(pad_top_y), ensure_ascii=False, separators=(",", ":"))
        self._nozzle_y = float(nozzle_y)
        self._rocket_height = float(rocket_height)
        self._center_y = float(center_y)
        self._pad_top_y = float(pad_top_y)
        self._ground_y = float(ground_y)
        self._tower_yaw = float(tower_yaw)
        self._scene_ready = True
        self._scene_version += 1
        self.sceneChanged.emit()

    def set_selection(self, selected_uid: int, hovered_uid: int) -> None:
        sel, hov = int(selected_uid), int(hovered_uid)
        if sel != self._selected or hov != self._hovered:
            self._selected = sel
            self._hovered = hov
            self.selectionChanged.emit()

    def set_callout(self, sel_visible: bool, sel_x: float, sel_y: float, hover_visible: bool, hover_x: float, hover_y: float) -> None:
        def _chg(a: float, b: float) -> bool:
            return abs(a - b) > 0.35

        ch = (
            bool(sel_visible) != self._sel_visible
            or bool(hover_visible) != self._hover_visible
            or _chg(sel_x, self._sel_pos[0])
            or _chg(sel_y, self._sel_pos[1])
            or _chg(hover_x, self._hover_pos[0])
            or _chg(hover_y, self._hover_pos[1])
        )
        if ch:
            self._sel_visible = bool(sel_visible)
            self._hover_visible = bool(hover_visible)
            self._sel_pos = [float(sel_x), float(sel_y)]
            self._hover_pos = [float(hover_x), float(hover_y)]
            self.calloutChanged.emit()

    def set_sel_labels(self, title: str, sub: str, color: str) -> None:
        if (title, sub, color) != (self._sel_title, self._sel_sub, self._sel_color):
            self._sel_title = title
            self._sel_sub = sub
            self._sel_color = color
            self.calloutChanged.emit()

    def set_view_flags(self, follow: bool, ripple_ignore: bool = False) -> None:
        if bool(follow) != self._follow:
            self._follow = bool(follow)
            self.viewChanged.emit()

    def set_rings(self, payload_json: str) -> None:
        if payload_json != self._ring_json:
            self._ring_json = payload_json
            self.fxChanged.emit()

    def set_engines(self, payload_json: str) -> None:
        if payload_json != self._engines_json:
            self._engines_json = payload_json
            self.fxChanged.emit()

    def set_markers(self, payload_json: str) -> None:
        if payload_json != self._markers_json:
            self._markers_json = payload_json
            self.fxChanged.emit()

    def set_plumes(self, payload_json: str) -> None:
        if payload_json != self._plume_json:
            self._plume_json = payload_json
            self.fxChanged.emit()

    def set_parts(self, parts_json: str) -> None:
        if parts_json != self._parts_json:
            self._parts_json = parts_json
            self._scene_version += 1
            self.sceneChanged.emit()

    def set_canopy(self, payload_json: str) -> None:
        if payload_json != self._canopy_json:
            self._canopy_json = payload_json
            self.fxChanged.emit()

    def set_smoke(self, v: float) -> None:
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._smoke) > 1e-4:
            self._smoke = v
            self.fxChanged.emit()

    def set_mode(self, design: bool) -> None:
        if bool(design) != self._studio_mode:
            self._studio_mode = bool(design)
            self.modeChanged.emit()

    def bump_frame_tick(self) -> None:
        self._frame_tick = (self._frame_tick + 1) & 0xFFFF
        self.frameTickChanged.emit()


# ---------------------------------------------------------------------- view
class QtSceneView(SceneView):
    """SceneView backed by a QQuickView whose root depends on the app (flight / design)."""

    def __init__(
        self,
        backend: Optional[QObject] = None,
        *,
        app: str = FLIGHT_APP,
        width: int = 1600,
        height: int = 1000,
        title: str = "PCWEngine",
        layout: Optional[QObject] = None,
        qml_dir: Optional[Path | str] = None,
        external_view: Any = None,
        load_root: bool = True,
        set_context: bool = True,
    ) -> None:
        self.app = app if app in APP_ROOTS else FLIGHT_APP
        self._owns_view = external_view is None
        self._external_view = external_view
        self.bridge = RenderBridge()
        self.camera = OrbitCamera(width=int(width), height=int(height))
        self.scene: Optional[SceneDescription] = None
        self.frame_count: int = 0
        self._last_frame: Optional[RenderFrame] = None
        self._rocket_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._rocket_quat: Tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
        self._craft_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._anchor: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._craft_fixed: bool = self.app == FLIGHT_APP
        self._part_labels: Dict[int, Tuple[str, str, str]] = {}
        self._highlight: Tuple[int, int] = (-1, -1)
        self._last_camera_sig: Optional[Tuple[float, ...]] = None
        self._frame_times: Deque[float] = deque(maxlen=240)
        self._swapped_times: Deque[float] = deque(maxlen=240)
        self._metrics: Dict[str, float] = {}
        # Keep the exact bound slot used for connect so disconnect() always matches it.
        self._frame_slot = self._on_frame_swapped
        self._frame_connected = False

        if external_view is not None:
            # v4 single-window host: reuse the host QQuickView without creating a window.
            self.view = external_view
            try:
                self.view.frameSwapped.connect(self._frame_slot)
                self._frame_connected = True
            except Exception:
                pass
        else:
            self.view = QQuickView()
            self.view.setResizeMode(QQuickView.SizeRootObjectToView)
            self.view.setTitle(title)
            self.view.resize(int(width), int(height))
            self.view.setMinimumSize(QSize(960, 600))
            try:
                self.view.statusChanged.connect(self._on_status)
            except Exception:
                pass
            try:
                self.view.frameSwapped.connect(self._frame_slot)
                self._frame_connected = True
            except Exception:
                pass

        ctx = self.view.rootContext()
        if set_context:
            ctx.setContextProperty("bridge", self.bridge)
            if backend is not None:
                ctx.setContextProperty("backend", backend)
            if layout is not None:
                ctx.setContextProperty("layout", layout)
        self._metrics = self._compute_metrics(max(1, int(self.view.width())), max(1, int(self.view.height())))
        self.camera.margins = {
            "insetLeft": self._metrics.get("insetLeft", 0.0),
            "insetRight": self._metrics.get("insetRight", 0.0),
            "insetTop": self._metrics.get("insetTop", 0.0),
            "insetBottom": self._metrics.get("insetBottom", 0.0),
        }
        if set_context:
            ctx.setContextProperty("metrics", self._metrics)
            ctx.setContextProperty("assetBase", asset_factory.file_url(asset_factory.ASSET_DIR) + "/")

        if load_root and external_view is None:
            qdir = Path(qml_dir) if qml_dir is not None else APP_ROOTS[self.app][0]
            root_file = APP_ROOTS[self.app][1]
            url = QUrl.fromLocalFile(str((qdir / root_file).resolve()))
            self.view.setSource(url)
            if self.view.status() == QQuickView.Error:
                errs = "; ".join(str(e.toString()) for e in self.view.errors())
                raise RuntimeError(f"QML load error ({url}): {errs}")

    # ------------------------------------------------------------------ QML / window plumbing
    def _on_status(self, status: Any) -> None:
        if status == QQuickView.Error:
            try:
                errs = "; ".join(e.toString() for e in self.view.errors())
                print(f"[pcw_ui] QML error: {errs}", flush=True)
            except Exception:
                pass

    def _on_frame_swapped(self) -> None:
        # A late frameSwapped delivered after page teardown/destruction must be a harmless no-op.
        times = getattr(self, "_swapped_times", None)
        if times is None:
            return
        times.append(time.monotonic())
        self._rendered_frames = getattr(self, "_rendered_frames", 0) + 1

    @property
    def frame_callback_connected(self) -> bool:
        return bool(getattr(self, "_frame_connected", False))

    @property
    def rendered_frames(self) -> int:
        """Number of frames actually presented by Qt (both apps; design never calls apply_frame)."""
        return int(getattr(self, "_rendered_frames", 0))

    def _on_view_resize_request(self) -> None:
        pass

    def _on_view_resized(self) -> None:
        w, h = self.view.width(), self.view.height()
        if w <= 0 or h <= 0:
            return
        self._metrics = self._compute_metrics(w, h)
        self.view.rootContext().setContextProperty("metrics", self._metrics)
        self.resize(w, h)

    # ------------------------------------------------------------------ fps
    def fps_current(self, window: float = 1.0) -> float:
        now = time.monotonic()
        while self._swapped_times and now - self._swapped_times[0] > window:
            self._swapped_times.popleft()
        if len(self._swapped_times) < 2:
            return 0.0
        span = max(1e-3, self._swapped_times[-1] - self._swapped_times[0])
        return (len(self._swapped_times) - 1) / span

    def fps_summary(self) -> Dict[str, Any]:
        ts = list(self._swapped_times)
        if len(ts) < 2:
            return {"samples": len(ts), "avg": 0.0, "min": 0.0, "p95": 0.0, "window_s": 0.0}
        deltas = sorted(max(1e-4, ts[i + 1] - ts[i]) for i in range(len(ts) - 1))
        avg = (len(ts) - 1) / max(1e-3, ts[-1] - ts[0])
        p95_idx = min(len(deltas) - 1, int(round(0.95 * (len(deltas) - 1))))
        return {
            "samples": len(ts),
            "avg": round(avg, 2),
            "min": round(1.0 / deltas[-1], 2),
            "p95": round(1.0 / deltas[p95_idx], 2),
            "window_s": round(ts[-1] - ts[0], 3),
        }

    def reset_fps_window(self) -> None:
        self._swapped_times.clear()

    def window_fps(self) -> float:
        return self.fps_current(1.0)

    def window_frame_count(self) -> int:
        return len(self._swapped_times)

    # ------------------------------------------------------------------ geometry / margins
    def _compute_metrics(self, w: float, h: float) -> Dict[str, float]:
        return layout_metrics(w, h) if self.app == FLIGHT_APP else design_layout_metrics(w, h)

    def _compute_margins(self, w: float, h: float) -> Tuple[float, float, float, float]:
        m = self._metrics or self._compute_metrics(w, h)
        return (m.get("insetLeft", 0.0), m.get("insetRight", 0.0), m.get("insetTop", 0.0), m.get("insetBottom", 0.0))

    def resize(self, width: int, height: int) -> None:
        self.camera.width = int(width)
        self.camera.height = int(height)
        l, r, t, b = self._compute_margins(width, height)
        self.camera.margins = {"insetLeft": l, "insetRight": r, "insetTop": t, "insetBottom": b}
        self._push_camera(force=True)

    def set_margins(self, left: float, right: float, top: float, bottom: float) -> None:
        self.camera.margins = {"insetLeft": float(left), "insetRight": float(right), "insetTop": float(top), "insetBottom": float(bottom)}

    def screen_size(self) -> Tuple[int, int]:
        return (int(self.view.width()), int(self.view.height()))

    def set_highlight(self, selected_uid: int, hovered_uid: int) -> None:
        """Update material-level highlight (selected / hovered part) without adding shells."""
        sel, hov = int(selected_uid), int(hovered_uid)
        self.bridge.set_selection(sel, hov)
        new_hl = (sel, hov if hov != sel else -1)
        if self.scene is not None and new_hl != self._highlight:
            self._highlight = new_hl
            self.bridge.set_parts(self._parts_payload(self.scene))
            self._apply_sel_labels()

    def set_part_labels(self, labels: Dict[int, Tuple[str, str, str]]) -> None:
        self._part_labels = dict(labels or {})
        self._apply_sel_labels()

    # ------------------------------------------------------------------ scene
    def _parts_payload(self, scene: SceneDescription, definitions: Optional[dict] = None) -> str:
        items: List[Dict[str, Any]] = []
        sel_uid, hov_uid = self._highlight
        for p in scene.parts:
            exit_r = float(p.exit_radius_m) if p.exit_radius_m > 0 else None
            mark = int(p.uid) == sel_uid or int(p.uid) == hov_uid
            authored_url = ""
            try:
                apath = authored_assets.resolve(p.def_id, (float(p.size[0]), float(p.size[1]), float(p.size[2]))) if not p.engine else None
                if apath is not None:
                    authored_url = asset_factory.file_url(Path(apath))
            except Exception:
                authored_url = ""
            layers: Dict[str, Any] = {
                "uid": int(p.uid),
                "authored": bool(authored_url != ""),
                "url": authored_url,
                "def": p.def_id,
                "role": p.role,
                "px": round(float(p.position[0]), 4),
                "py": round(float(p.position[1]), 4),
                "pz": round(float(p.position[2]), 4),
                "qw": float(p.rotation[0]),
                "qx": float(p.rotation[1]),
                "qy": float(p.rotation[2]),
                "qz": float(p.rotation[3]),
                "sx": round(float(p.size[0]), 4),
                "sy": round(float(p.size[1]), 4),
                "sz": round(float(p.size[2]), 4),
                "color": p.color,
                "engine": bool(p.engine),
                "pivotY": round(-0.5 * float(p.size[1]) + float(p.pivot_from_top_frac) * float(p.size[1]), 4),
                "exitRadius": round(float(p.exit_radius_m), 4),
                "highlighted": bool(mark),
                "shapes": primitives.part_shapes(p, exit_r, highlighted=mark, layer="fixed" if p.engine else "all"),
            }
            if p.engine:
                layers["gimbal"] = primitives.part_shapes(p, exit_r, highlighted=mark, layer="gimbal")
            items.append(layers)
        return json.dumps(items, ensure_ascii=False, separators=(",", ":"))

    def load_scene(
        self,
        scene: SceneDescription,
        *,
        mode: Optional[str] = None,
        anchor: Optional[Sequence[float]] = None,
        definitions: Optional[dict] = None,
        preserve_camera: bool = False,
    ) -> None:
        mode = mode or ("flight" if self.app == FLIGHT_APP else "design")
        self.scene = scene
        self._craft_fixed = mode == "flight"
        a = anchor if anchor is not None else (0.0, 0.0, 0.0)
        self._anchor = (float(a[0]), float(a[1]), float(a[2]))
        self.camera.mode = "locked" if self._craft_fixed else "free"
        self.camera.locked_target = self._anchor
        self.camera.tgt_local_offset = self._anchor

        keep = None
        if preserve_camera and not self._craft_fixed:
            c = self.camera
            keep = {k: getattr(c, k) for k in (
                "yaw", "pitch", "dist", "tgt_yaw", "tgt_pitch", "tgt_dist",
                "focus_lift", "tgt_focus_lift", "tgt_local_offset", "tgt_pan_world",
                "world_frozen_target", "cur_target", "follow", "ground_y",
            )}
            if isinstance(keep.get("tgt_local_offset"), list):
                keep["tgt_local_offset"] = tuple(keep["tgt_local_offset"])
            if isinstance(keep.get("tgt_pan_world"), list):
                keep["tgt_pan_world"] = tuple(keep["tgt_pan_world"])
            if isinstance(keep.get("world_frozen_target"), list):
                keep["world_frozen_target"] = tuple(keep["world_frozen_target"])
            if isinstance(keep.get("cur_target"), list):
                keep["cur_target"] = tuple(keep["cur_target"])
        w, h = max(1, self.view.width()), max(1, self.view.height())
        self.camera.configure(scene, w, h, self.camera.margins, mode="locked" if self._craft_fixed else "free", anchor=self._anchor)
        if keep is not None:
            # v4.1 U4: an in-progress handle drag must not move the design camera at all
            # (not even re-centering on a newly stretched vehicle bounds).
            for k, v in keep.items():
                setattr(self.camera, k, v)
        self.bridge.set_mode(not self._craft_fixed)
        self.bridge.set_craft_fixed(self._craft_fixed)
        self.bridge.set_scene(
            self._parts_payload(scene, definitions),
            json.dumps([{"shapes": primitives.adapter_shapes(a2)} for a2 in scene.adapters], ensure_ascii=False, separators=(",", ":")),
            json.dumps(primitives.site_payload(scene), ensure_ascii=False, separators=(",", ":")),
            json.dumps(primitives.studio_shapes(), ensure_ascii=False, separators=(",", ":")),
            scene.nozzle_y,
            scene.height,
            scene.center_y,
            scene.pad_top_y,
            scene.ground_y,
            scene.tower_yaw_rad,
        )
        self._rocket_pos = (0.0, 0.0, 0.0) if self._craft_fixed else (0.0, 0.0, 0.0)
        self._rocket_quat = scene.initial_rotation
        self._apply_sel_labels()
        self._push_camera(force=True)
        self.bridge.set_rocket(self._rocket_pos, self._rocket_quat)
        self.bridge.set_world_offset((0.0, 0.0, 0.0))

    def update_scene(self, scene: SceneDescription, *, anchor: Optional[Sequence[float]] = None, definitions: Optional[dict] = None) -> None:
        """Designer helper: refresh geometry after an edit while keeping the user's orbit."""
        self.load_scene(scene, mode="design" if self.app == DESIGN_APP else "flight", anchor=anchor, definitions=definitions, preserve_camera=True)
        # the camera looks at the vehicle centre — re-target the studio offset after edits
        self.camera.tgt_local_offset = (0.5 * (scene.bounds_min[0] + scene.bounds_max[0]), scene.center_y, 0.5 * (scene.bounds_min[2] + scene.bounds_max[2]))
        self.camera.tgt_pan_world = (0.0, 0.0, 0.0)
        self.camera.update(0.0, (0.0, 0.0, 0.0), None, immediate=True)
        self._push_camera(force=True)

    # ------------------------------------------------------------------ frame
    def apply_frame(self, frame: RenderFrame) -> None:
        self._last_frame = frame
        self.frame_count += 1
        self._craft_pos = frame.craft_pos if frame.craft_pos != (0.0, 0.0, 0.0) or not self._craft_fixed else frame.craft_pos
        if self._craft_fixed:
            # craft pinned at anchor; environment follows via -craft_pos world offset
            self._rocket_pos = self._anchor
            self._rocket_quat = frame.rocket_quat
            self.bridge.set_rocket(self._rocket_pos, self._rocket_quat)
            self.bridge.set_world_offset(frame.world_offset)
        else:
            self._rocket_pos = (0.0, 0.0, 0.0)
            self._rocket_quat = frame.rocket_quat
            self.bridge.set_rocket(self._rocket_pos, self._rocket_quat)
            self.bridge.set_world_offset((0.0, 0.0, 0.0))
        self.bridge.set_flame(frame.flame_level, frame.engine_on, frame.throttle)
        if frame.engines is not None:
            self.bridge.set_engines(json.dumps(frame.engines, ensure_ascii=False, separators=(",", ":")))
        self.bridge.set_plumes(json.dumps(frame.plumes, ensure_ascii=False, separators=(",", ":")))
        self.bridge.set_canopy(json.dumps(frame.canopy, ensure_ascii=False, separators=(",", ":")))
        self.bridge.set_smoke(frame.smoke)
        self.bridge.set_selection(frame.selected_uid, frame.hovered_uid)
        if frame.gizmo is not None:
            self.set_rings_json(json.dumps(frame.gizmo, ensure_ascii=False, separators=(",", ":")))

    def tick(self, dt: float) -> bool:
        moved = self.camera.update(dt, None if self._craft_fixed else self._rocket_pos, self._rocket_quat)
        if moved:
            self._push_camera()
        self._update_callouts()
        self.bridge.bump_frame_tick()
        return moved

    def _push_camera(self, force: bool = False) -> None:
        pose = self.camera.pose(with_shake=False)
        # Qt Quick 3D camera looks along -Z: columns = right, up, back(-forward)
        f = pose.forward
        r = pose.right
        u = pose.up
        back = (-f[0], -f[1], -f[2])
        mat = (
            (r[0], u[0], back[0]),
            (r[1], u[1], back[1]),
            (r[2], u[2], back[2]),
        )
        q = co.quat_from_mat(mat)
        near, far = pose.near, pose.far
        if not self.bridge.layerEnabled("clip"):
            # fixed wide clip range (A/B: isolates dynamic near/far switching)
            near, far = 0.5, 900.0
        self.bridge.set_camera(pose.position, q, pose.fov_deg, near, far)
        self.bridge.set_view_flags(self.camera.follow)

    # ---- callouts
    def _local_to_world(self, local: Sequence[float]) -> Tuple[float, float, float]:
        off = co.quat_rotate_vec(self._rocket_quat, local)
        return (self._rocket_pos[0] + off[0], self._rocket_pos[1] + off[1], self._rocket_pos[2] + off[2])

    def _update_callouts(self) -> None:
        sc = self.scene
        if sc is None:
            return
        sel = self.bridge._selected
        hov = self.bridge._hovered
        sel_vis, sel_x, sel_y = False, 0.0, 0.0
        hov_vis, hov_x, hov_y = False, 0.0, 0.0
        if sel >= 0 and sel != hov:
            p = sc.part_by_uid(sel)
            if p is not None:
                top = (p.position[0], p.position[1] + p.size[1] * 0.5, p.position[2])
                xy = self.camera.project(self._local_to_world(top))
                if xy is not None and 0 <= xy[0] <= self.camera.width and 0 <= xy[1] <= self.camera.height:
                    sel_vis, sel_x, sel_y = True, xy[0], xy[1] - 10.0
        if hov >= 0:
            p = sc.part_by_uid(hov)
            if p is not None:
                top = (p.position[0], p.position[1] + p.size[1] * 0.5, p.position[2])
                xy = self.camera.project(self._local_to_world(top))
                if xy is not None:
                    hov_vis, hov_x, hov_y = True, xy[0], xy[1] - 10.0
        self.bridge.set_callout(sel_vis, sel_x, sel_y, hov_vis, hov_x, hov_y)

    def _apply_sel_labels(self) -> None:
        uid = self.bridge._selected
        lbl = self._part_labels.get(uid)
        if lbl:
            self.bridge.set_sel_labels(lbl[0], lbl[1], lbl[2])

    # ------------------------------------------------------------------ camera ops
    def orbit(self, delta_yaw_deg: float, delta_pitch_deg: float) -> None:
        self.camera.orbit(delta_yaw_deg / 0.32, delta_pitch_deg / 0.26)
        self._push_camera()

    def pan(self, dx_px: float, dy_px: float) -> None:
        self.camera.pan(dx_px, dy_px)
        self._push_camera()

    def zoom(self, steps: float, cursor_x: Optional[float] = None, cursor_y: Optional[float] = None) -> None:
        self.camera.zoom(steps)
        self._push_camera()

    def focus_part(self, uid: int) -> Optional[int]:
        if self.camera.mode == "locked":
            self.camera.reset(snap=False)
            return None
        sc = self.scene
        if sc is None:
            return None
        p = sc.part_by_uid(uid)
        if p is None:
            return None
        self.camera.follow = False
        self.camera.tgt_pan_world = (p.position[0] - self.camera.tgt_local_offset[0], p.position[1] - self.camera.tgt_local_offset[1], p.position[2] - self.camera.tgt_local_offset[2])
        self.camera.world_frozen_target = p.position
        self.camera.tgt_dist = max(4.0, min(self.camera.tgt_dist, max(8.0, p.size[1] * 3.2)))
        return uid

    def focus_rocket(self) -> None:
        self.camera.focus_rocket()
        self.camera.reset(snap=False)
        self._push_camera()

    def reset_view(self, snap: bool = False) -> None:
        self.camera.reset(snap=snap)
        self.camera.update(0.0, None if self._craft_fixed else self._rocket_pos, self._rocket_quat, immediate=snap)
        self._push_camera(force=True)

    def toggle_follow(self) -> bool:
        self.camera.set_follow(not self.camera.follow)
        self.bridge.set_view_flags(self.camera.follow)
        return self.camera.follow

    def set_follow(self, follow: bool) -> None:
        self.camera.set_follow(follow)
        self.bridge.set_view_flags(self.camera.follow)

    def set_shake_enabled(self, enabled: bool) -> None:
        self.camera.set_shake_enabled(enabled)

    def snap_camera(self) -> None:
        self.camera.snap()
        self._push_camera(force=True)

    def set_mode(self, mode: str) -> None:
        self.bridge.set_mode(mode == "design")

    def set_rings_json(self, payload_json: str) -> None:
        self.bridge.set_rings(payload_json)

    def set_markers(self, shapes: Sequence[Dict[str, Any]]) -> None:
        """Designer helper: rocket-local attachment-node marker shapes (unlit, no shadows)."""
        self.bridge.set_markers(json.dumps(list(shapes), ensure_ascii=False, separators=(",", ":")))

    def bounds_corner_radius(self) -> float:
        if self.scene is None:
            return 1.0
        return max(0.3, self.scene.radius)

    def gizmo_camera(self) -> gizmo.GizmoCamera:
        pose = self.camera.pose(with_shake=False)
        return gizmo.GizmoCamera(
            position=pose.position,
            forward=pose.forward,
            right=pose.right,
            up=pose.up,
            fov_deg=pose.fov_deg,
            width=int(self.camera.width),
            height=int(self.camera.height),
        )

    def pick(self, x: float, y: float) -> Optional[int]:
        sc = self.scene
        if sc is None:
            return None
        origin, direction = self.camera.ray_from_screen(x, y)
        parts = picking.build_pick_parts(sc, self._rocket_pos, self._rocket_quat)
        hit = picking.pick_part(parts, origin, direction)
        return int(hit.uid) if hit is not None else None

    def project_point(self, world_xyz: Sequence[float]) -> Optional[Tuple[float, float]]:
        return self.camera.project(world_xyz)

    def project_local(self, local_xyz: Sequence[float]) -> Optional[Tuple[float, float]]:
        """Project a rocket-local point through the craft-fixed / free camera."""
        return self.camera.project(self._local_to_world(local_xyz))

    def screen_position_of_uid(self, uid: int) -> Optional[Tuple[float, float]]:
        if self.scene is None:
            return None
        for p in self.scene.parts:
            if p.uid == uid:
                return self.local_to_screen(p.position)
        return None

    def local_to_screen(self, local: Sequence[float]) -> Optional[Tuple[float, float]]:
        return self.camera.project(self._local_to_world(local))

    def camera_info(self) -> Dict[str, Any]:
        info = self.camera.info()
        info["camera_pos"] = info.get("position")
        info["rocket_pos"] = list(self._rocket_pos)
        info["craft_pos"] = list(self._craft_pos)
        info["anchor"] = list(self._anchor)
        info["anchor_screen"] = list(self.camera.project(self._anchor) or (0.0, 0.0))
        info["craft_fixed"] = bool(self._craft_fixed)
        info["fps"] = round(self.fps_current(0.5), 2)
        info["frames"] = int(self.frame_count)
        info["app"] = self.app
        return info

    # ------------------------------------------------------------------ window
    def show(self) -> None:
        self.view.show()

    def close(self) -> None:
        if getattr(self, "_frame_connected", False):
            try:
                self.view.frameSwapped.disconnect(self._frame_slot)
            except Exception:
                pass
            self._frame_connected = False
        if self._owns_view:
            try:
                self.view.close()
            except Exception:
                pass
            try:
                self.view.setSource(QUrl())
            except Exception:
                pass

    def grab(self, path: Optional[str | Path] = None) -> Any:
        img = self.view.grabWindow()
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            img.save(str(path))
        return img