"""Qt Quick 3D implementation of :class:`SceneView`.

The 3D scene is a View3D inside QQuickView.  QML owns the declarative environment, lights,
launch pad, rocket node and HUD; Python owns camera math, picking, data-driven part mesh
construction (via a JSON payload consumed by QML's generic shape builder) and frame updates.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QObject, QSize, QUrl, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickView

from .camera import OrbitCamera
from .coordinates import quat_normalize, vec_normalize, vec_sub
from .picking import PickHit, PickPart, pick_part
from .scene import RenderFrame, SceneDescription, ScenePart, SceneView


def _mix_hex(base: str, tint: str, amount: float) -> str:
    try:
        a = QColor(base)
        b = QColor(tint)
        if not a.isValid() or not b.isValid():
            return base
        t = max(0.0, min(1.0, amount))
        return QColor(
            int(round(a.red() + (b.red() - a.red()) * t)),
            int(round(a.green() + (b.green() - a.green()) * t)),
            int(round(a.blue() + (b.blue() - a.blue()) * t)),
        ).name()
    except Exception:
        return base


class RenderBridge(QObject):
    """QML-facing render-state properties (rocket pose, camera pose, flame intensity)."""

    rocketChanged = Signal()
    cameraChanged = Signal()
    flameChanged = Signal()
    partsChanged = Signal()

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._rx = self._ry = self._rz = 0.0
        self._rqw, self._rqx, self._rqy, self._rqz = 1.0, 0.0, 0.0, 0.0
        self._cx, self._cy, self._cz = 0.0, 3.0, 16.0
        self._cqw, self._cqx, self._cqy, self._cqz = 1.0, 0.0, 0.0, 0.0
        self._fov = 50.0
        self._flame_level = 0.0
        self._engine_on = False
        self._parts_json = "[]"
        self._nozzle_y = -3.26

    # rocket pose -------------------------------------------------------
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

    # camera pose -------------------------------------------------------
    def _get_cx(self) -> float: return self._cx
    def _get_cy(self) -> float: return self._cy
    def _get_cz(self) -> float: return self._cz
    def _get_cqw(self) -> float: return self._cqw
    def _get_cqx(self) -> float: return self._cqx
    def _get_cqy(self) -> float: return self._cqy
    def _get_cqz(self) -> float: return self._cqz
    def _get_fov(self) -> float: return self._fov
    cameraX = Property(float, _get_cx, notify=cameraChanged)
    cameraY = Property(float, _get_cy, notify=cameraChanged)
    cameraZ = Property(float, _get_cz, notify=cameraChanged)
    cameraQW = Property(float, _get_cqw, notify=cameraChanged)
    cameraQX = Property(float, _get_cqx, notify=cameraChanged)
    cameraQY = Property(float, _get_cqy, notify=cameraChanged)
    cameraQZ = Property(float, _get_cqz, notify=cameraChanged)
    cameraFov = Property(float, _get_fov, notify=cameraChanged)

    # flame / parts -----------------------------------------------------
    def _get_flame_level(self) -> float: return self._flame_level
    def _get_engine_on(self) -> bool: return self._engine_on
    def _get_parts_json(self) -> str: return self._parts_json
    def _get_nozzle_y(self) -> float: return self._nozzle_y
    flameLevel = Property(float, _get_flame_level, notify=flameChanged)
    engineOn = Property(bool, _get_engine_on, notify=flameChanged)
    partsJson = Property(str, _get_parts_json, notify=partsChanged)
    nozzleY = Property(float, _get_nozzle_y, notify=partsChanged)

    def set_rocket(self, pos: Tuple[float, float, float], quat: Tuple[float, float, float, float]) -> None:
        self._rx, self._ry, self._rz = pos
        self._rqw, self._rqx, self._rqy, self._rqz = quat_normalize(quat)
        self.rocketChanged.emit()

    def set_camera(self, pos: Tuple[float, float, float], quat: Tuple[float, float, float, float], fov: float) -> None:
        self._cx, self._cy, self._cz = pos
        self._cqw, self._cqx, self._cqy, self._cqz = quat_normalize(quat)
        self._fov = float(fov)
        self.cameraChanged.emit()

    def set_flame(self, level: float, engine_on: bool) -> None:
        level = 0.0 if not engine_on else max(0.0, min(1.0, float(level)))
        if abs(level - self._flame_level) > 1e-4 or engine_on != self._engine_on:
            self._flame_level = level
            self._engine_on = bool(engine_on)
            self.flameChanged.emit()

    def set_parts(self, parts_json: str, nozzle_y: float) -> None:
        self._parts_json = parts_json
        self._nozzle_y = float(nozzle_y)
        self.partsChanged.emit()


class ViewportBridge(QObject):
    """QML MouseArea -> camera orbit/pan/zoom -> ray picking."""

    partClicked = Signal(str)
    partHovered = Signal(str)

    def __init__(self, camera: OrbitCamera, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.camera = camera
        self._rocket_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._rocket_quat: Tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
        self._pick_parts: List[PickPart] = []
        self._hover_def = ""
        self._button = 0
        self._press = (0.0, 0.0)
        self._last = (0.0, 0.0)
        self._dragging = False

    def update_rocket(
        self,
        pos: Tuple[float, float, float],
        quat: Tuple[float, float, float, float],
        pick_parts: Sequence[PickPart],
    ) -> None:
        self._rocket_pos = pos
        self._rocket_quat = quat_normalize(quat)
        self._pick_parts = list(pick_parts)

    def _pick(self, x: float, y: float, w: float, h: float) -> Optional[PickHit]:
        origin, direction = self.camera.ray_from_screen(x, y, w, h, self._rocket_pos)
        return pick_part(origin, direction, self._rocket_pos, self._rocket_quat, self._pick_parts)

    @Slot(float, float, float, float, int)
    def mousePress(self, x: float, y: float, w: float, h: float, button: int) -> None:
        self._press = (float(x), float(y))
        self._last = (float(x), float(y))
        self._button = int(button)
        self._dragging = False

    @Slot(float, float, float, float, int)
    def mouseMove(self, x: float, y: float, w: float, h: float, buttons: int) -> None:
        x = float(x)
        y = float(y)
        dx = x - self._last[0]
        dy = y - self._last[1]
        if buttons & 2:  # right button: orbit
            self.camera.orbit(dx, dy)
            self._last = (x, y)
            self._dragging = True
        elif buttons & 4:  # middle button: pan
            self.camera.pan(dx, dy, h, self._rocket_pos)
            self._last = (x, y)
            self._dragging = True
        elif buttons & 1:  # left: click candidate, no camera motion
            self._last = (x, y)
            if abs(x - self._press[0]) + abs(y - self._press[1]) > 5.0:
                self._dragging = True
        else:
            hit = self._pick(x, y, w, h)
            def_id = hit.def_id if hit is not None else ""
            if def_id != self._hover_def:
                self._hover_def = def_id
                self.partHovered.emit(def_id)

    @Slot(float, float, float, float, int)
    def mouseRelease(self, x: float, y: float, w: float, h: float, button: int) -> None:
        x = float(x)
        y = float(y)
        moved = abs(x - self._press[0]) + abs(y - self._press[1])
        if button == 1 and moved <= 5.0:
            hit = self._pick(x, y, w, h)
            def_id = hit.def_id if hit is not None else ""
            self.partClicked.emit(def_id)
        self._button = 0
        self._dragging = False

    @Slot(int, float, float, float, float)
    def wheel(self, delta: int, x: float, y: float, w: float, h: float) -> None:
        steps = float(delta) / 120.0
        ray = self.camera.ray_from_screen(x, y, w, h, self._rocket_pos)
        self.camera.zoom(steps, ray, self._rocket_pos)

    @Slot(float, float, float, float)
    def doubleClick(self, x: float, y: float, w: float, h: float) -> None:
        self.camera.focus(self._rocket_pos)

    @Slot()
    def hoverCleared(self) -> None:
        if self._hover_def:
            self._hover_def = ""
            self.partHovered.emit("")


class QtSceneView(SceneView):
    """Qt Quick 3D SceneView implementation backed by QQuickView."""

    def __init__(
        self,
        backend: QObject,
        qml_path: Optional[str | Path] = None,
        width: int = 1440,
        height: int = 900,
    ):
        if qml_path is None:
            qml_path = Path(__file__).resolve().parent.parent / "qml" / "Main.qml"
        self.qml_path = Path(qml_path)
        self._scene: Optional[SceneDescription] = None
        self._frame: Optional[RenderFrame] = None
        self._on_click: Optional[Callable[[str], None]] = None
        self._on_hover: Optional[Callable[[str], None]] = None
        self._selected_def = ""
        self._highlighted_def = ""
        self.part_count = 0
        self._parts_json = "[]"

        self.view = QQuickView()
        self.view.setResizeMode(QQuickView.SizeRootObjectToView)
        self.view.setMinimumSize(QSize(1280, 800))
        self.view.resize(int(width), int(height))
        self.view.setTitle("PCWEngine · 第一次飞行")

        self.bridge = RenderBridge()
        self.camera = OrbitCamera(fov_deg=50.0)
        self.viewport = ViewportBridge(self.camera)
        ctx = self.view.rootContext()
        ctx.setContextProperty("bridge", self.bridge)
        ctx.setContextProperty("viewport", self.viewport)
        ctx.setContextProperty("backend", backend)

        self.viewport.partClicked.connect(self._handle_part_clicked)
        self.viewport.partHovered.connect(self._handle_part_hovered)

        self.view.setSource(QUrl.fromLocalFile(str(self.qml_path)))
        errors = list(self.view.errors())
        if errors:
            raise RuntimeError("QML load failed: " + "; ".join(e.toString() for e in errors))
        if self.view.rootObject() is None:
            raise RuntimeError("QML root object missing")

    @property
    def root_object(self):
        return self.view.rootObject()

    def _handle_part_clicked(self, def_id: str) -> None:
        if self._on_click is not None:
            self._on_click(def_id)

    def _handle_part_hovered(self, def_id: str) -> None:
        if self._on_hover is not None:
            self._on_hover(def_id)

    def set_part_callbacks(
        self,
        on_click: Optional[Callable[[str], None]] = None,
        on_hover: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_click = on_click
        self._on_hover = on_hover

    # ------------------------------------------------------------------ SceneView API
    def load_scene(self, scene: SceneDescription) -> None:
        self._scene = scene
        self.part_count = len(scene.parts)
        if self._frame is None:
            self._frame = RenderFrame(
                rocket_pos=(0.0, 2.0, 0.0),
                rocket_quat=(1.0, 0.0, 0.0, 0.0),
            )
        self._push_parts_json()
        self.bridge.set_parts(self._parts_json, scene.nozzle_y)

    def _push_parts_json(self) -> None:
        if self._scene is None:
            return
        items = []
        for p in self._scene.parts:
            primary = p.primary
            accent = p.accent
            if p.pickable and p.def_id == self._selected_def:
                primary = _mix_hex(primary, "#ffd166", 0.48)
                accent = _mix_hex(accent, "#ffb347", 0.55)
            elif p.pickable and p.def_id == self._highlighted_def:
                primary = _mix_hex(primary, "#8ee7ff", 0.32)
                accent = _mix_hex(accent, "#5bc0eb", 0.35)
            items.append(
                {
                    "index": p.index,
                    "defId": p.def_id,
                    "shape": p.shape,
                    "x": p.center_local[0],
                    "y": p.center_local[1],
                    "z": p.center_local[2],
                    "sx": p.size_local[0],
                    "sy": p.size_local[1],
                    "sz": p.size_local[2],
                    "primary": primary,
                    "accent": accent,
                    "secondary": p.secondary,
                    "metallic": p.metallic,
                    "roughness": p.roughness,
                }
            )
        import json

        self._parts_json = json.dumps(items, ensure_ascii=False)

    def apply_frame(self, frame: RenderFrame) -> None:
        changed = (
            frame.selected_def != self._selected_def
            or frame.highlighted_def != self._highlighted_def
        )
        self._frame = frame
        self._selected_def = frame.selected_def
        self._highlighted_def = frame.highlighted_def
        if changed:
            self._push_parts_json()
            self.bridge.set_parts(self._parts_json, self._scene.nozzle_y if self._scene else -3.26)
        self.bridge.set_rocket(frame.rocket_pos, frame.rocket_quat)
        self.bridge.set_flame(frame.flame_level, frame.engine_on)
        if self._scene is not None:
            self.viewport.update_rocket(frame.rocket_pos, frame.rocket_quat, self._scene.pick_parts)

    def tick(self, dt: float) -> None:
        self.camera.update(dt)
        rock = self._frame.rocket_pos if self._frame is not None else (0.0, 2.0, 0.0)
        pose = self.camera.pose(rock)
        self.bridge.set_camera(pose.position, pose.quaternion, pose.fov_deg)

    def focus_rocket(self) -> None:
        rock = self._frame.rocket_pos if self._frame is not None else (0.0, 2.0, 0.0)
        self.camera.focus(rock)

    def reset_view(self) -> None:
        rock = self._frame.rocket_pos if self._frame is not None else (0.0, 2.0, 0.0)
        self.camera.reset(rock)
        self.camera.snap()

    def toggle_follow(self) -> bool:
        rock = self._frame.rocket_pos if self._frame is not None else (0.0, 2.0, 0.0)
        return self.camera.toggle_follow(rock)

    def show(self) -> None:
        self.view.show()

    def close(self) -> None:
        self.view.close()

    def grab(self, path: str | Path) -> bool:
        image = self.view.grabWindow()
        if image.isNull():
            return False
        return bool(image.save(str(path)))