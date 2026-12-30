"""v4 Design page controller (single-window page; core-driven CraftAnalysis only)."""

from __future__ import annotations

import copy
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Property, QObject, QTimer, Qt, Signal, Slot

from ..render import frames as fr
from ..render import qt_scene as qts
from ..ui.layout_store import LayoutBridge, LayoutStore
from . import craft_protocol as cp
from . import geometry as v4geo
from . import scene_adapter as sa

REPO_ROOT = Path(__file__).resolve().parents[2]
SIZE_STEP_M = 0.05
ARM_LENGTH_M = 0.55
ARM_RADIUS_M = 0.40
ARM_MEAN_M = 0.45


def _quantized_size(raw: float, *, start: Optional[float] = None, step: float = SIZE_STEP_M) -> float:
    """Snap a size drag to 0.05 m increments (relative to the drag start when given)."""
    v = float(raw)
    if start is None:
        return round(round(v / step) * step, 6)
    return round(float(start) + round((v - float(start)) / step) * step, 6)


def _is_fixture_path(path: Optional[str | Path]) -> bool:
    if not path:
        return False
    try:
        p = Path(path).resolve()
        return (REPO_ROOT / "fixtures").resolve() in p.parents or p == (REPO_ROOT / "fixtures").resolve()
    except Exception:
        return False


def _user_config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else (Path.home() / ".config")) / "pcwengine"


def _default_save_dir() -> Path:
    """User-visible save folder (Documents/PCWEngine/designs on Windows)."""
    docs = Path.home() / "Documents"
    return docs / "PCWEngine" / "designs"


def design_v4_panel_defaults(width: float = 1400.0, height: float = 860.0) -> Dict[str, Dict[str, Any]]:
    """Default floating panel layout for the design page (fits 1360x800 and resizes via drag).

    Mirrors the v5 QML fallback geometry so aliasing v5_* panel ids onto these canonical keys
    does not move panels: left column parts + inspector/properties, right column analysis + stage.
    """
    left_x = 12.0
    right_w = 268.0
    right_x = max(left_x + 292.0 + 12.0, float(width) - 290.0)
    return {
        "parts": {"x": left_x, "y": 54.0, "w": 246.0, "h": 286.0, "collapsed": False, "visible": True, "z": 12, "snap": "left"},
        "inspector": {"x": left_x, "y": 352.0, "w": 292.0, "h": 300.0, "collapsed": False, "visible": True, "z": 13, "snap": "left"},
        "summary": {"x": right_x, "y": 104.0, "w": right_w, "h": 362.0, "collapsed": False, "visible": True, "z": 14, "snap": "right"},
        "stage": {"x": right_x, "y": 472.0, "w": right_w, "h": 222.0, "collapsed": False, "visible": True, "z": 15, "snap": "right"},
    }


DESIGN_PANEL_ALIASES = {
    "v5_parts": "parts",
    "v5_props": "inspector",
    "v5_analysis": "summary",
    "v5_assemblies": "stage",
}


def _pv_frustum_volume(rb: float, rt: float, h: float) -> float:
    return math.pi * max(0.0, h) * (rb * rb + rb * rt + rt * rt) / 3.0


def _pv_slant(rb: float, rt: float, h: float) -> float:
    return math.sqrt(max(0.0, h * h + (rb - rt) * (rb - rt)))


def _pv_tank_masses(rb: float, rt: float, h: float) -> Tuple[float, float]:
    """Same formulas as core v4::tank_props (used only for live UI preview)."""
    rmax = max(rb, rt)
    wall_t = max(0.0025, 0.30e6 * rmax / 120.0e6)
    side = math.pi * (rb + rt) * _pv_slant(rb, rt, h)
    ends = math.pi * (rb * rb + rt * rt)
    dry = 7850.0 * (side * wall_t + ends * wall_t * 1.5) * 1.10
    rb_in = max(0.0, rb - wall_t)
    rt_in = max(0.0, rt - wall_t)
    h_in = max(0.0, h - 2.0 * wall_t * 1.5)
    cap = _pv_frustum_volume(rb_in, rt_in, h_in) * 1015.0
    return dry, cap


def _pv_ctrl_dry(rb: float, rt: float, h: float) -> float:
    """Same formula as core v4::ctrl_dry_mass."""
    side = math.pi * (rb + rt) * _pv_slant(rb, rt, h)
    ends = math.pi * (rb * rb + rt * rt)
    vol = side * 0.0020 + ends * 0.0030
    return 45.0 + 7850.0 * vol * 1.10


def _pv_engine_dry(part: Dict[str, Any]) -> float:
    """Same formula as core v4::engine_nozzle_mass + fixed base mass."""
    eg = part.get("engine_geometry") if isinstance(part.get("engine_geometry"), dict) else {}
    props = part.get("properties") if isinstance(part.get("properties"), dict) else {}
    h = float(part.get("height_m", 1.2) or 1.2)
    base_h = float(eg.get("base_height_m", 0.42) or 0.42)
    L = float(props.get("nozzle_length_m", eg.get("nozzle_length_m", max(0.1, h - base_h))) or max(0.1, h - base_h))
    re = float(eg.get("nozzle_exit_radius_m", part.get("r_bottom_m", 0.34)) or 0.34)
    return 280.0 + 180.0 * (re / 0.55) ** 2 * max(L / 0.78, 0.05)


def _pv_raw_masses(part: Dict[str, Any], cat: Optional[Dict[str, Any]] = None) -> Tuple[float, float]:
    kind = str(part.get("kind") or (cat or {}).get("kind") or "")
    if kind == "engine":
        return _pv_engine_dry(part), 0.0
    rb = float(part.get("r_bottom_m", 1.0) or 1.0)
    rt = float(part.get("r_top_m", rb) if part.get("r_top_m") is not None else rb)
    h = float(part.get("height_m", 1.0) or 1.0)
    if kind == "controller":
        return _pv_ctrl_dry(rb, rt, h), 0.0
    return _pv_tank_masses(rb, rt, h)


def _fmt(v: Any, decimals: int = 1) -> str:
    if isinstance(v, bool) or v is None:
        return "—"
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        f = float(v)
        return f"{f:,.{decimals}f}"
    return str(v)


def _num(v: Any, default: Optional[float] = None) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return default
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


class DesignPageController(QObject):
    """Page controller for the 3D parametric assembler (one instance per page visit)."""

    stateChanged = Signal()
    toastPosted = Signal(str, str)

    def __init__(self, shell: Any, *, view: Any = None, mock: bool = False, exe: Optional[str | Path] = None, open_path: Optional[str | Path] = None, width: int = 1400, height: int = 860, layout_path: Optional[str | Path] = None) -> None:
        super().__init__()
        self.shell = shell
        self.mock = bool(mock)
        self._width = int(width)
        self._height = int(height)
        self._exe_override = exe
        self._open_path_arg = open_path
        self.client: Any = None
        self._service_ready = False
        self._service_status = "正在连接核心编辑服务…"
        self._service_detail = ""
        self._revision = 0
        self._craft: Dict[str, Any] = {}
        self._analysis: Dict[str, Any] = {}
        self._validation: Dict[str, Any] = {"errors": [], "warnings": []}
        self._can_undo = False
        self._can_redo = False
        self._dirty = False
        self._saved_path: Optional[str] = None
        self._doc_label = "未打开载具"
        self._catalog_parts: List[Dict[str, Any]] = []
        self._catalog_by_id: Dict[str, Dict[str, Any]] = {}
        self._selected_uid = -1
        self._hover_uid = -1
        self._attach_parent = -1
        self._attach_node = ""
        self._ghost_active = False
        self._ghost_def = ""
        self._ghost_node: Optional[Tuple[int, str]] = None
        self._pending_move = False
        self._preview_parts: Optional[List[Dict[str, Any]]] = None
        self._preview_com: Optional[List[float]] = None
        self._preview_totals: Dict[str, float] = {}
        self._handles: List[Dict[str, Any]] = []
        self._handle_rings: List[Dict[str, Any]] = []
        self._draggable_rings: List[Dict[str, Any]] = []
        self._height_handle: Optional[Dict[str, Any]] = None
        self._markers: List[Dict[str, Any]] = []
        self._hover_handle_kind = ""
        self._hover_handle_point: List[float] = []
        self._drag_handle_kind = ""
        self._drag_handle_point: List[float] = []
        self._inspector_groups: List[Dict[str, Any]] = []
        self._summary: Dict[str, Any] = {}
        self._summary_rows: List[Dict[str, str]] = []
        self._validation_errors: List[str] = []
        self._validation_warnings: List[str] = []
        self._stage_draft: List[Dict[str, Any]] = []
        self._stage_dirty = False
        self._stages_model: List[Dict[str, Any]] = []
        self._group_open: Dict[str, bool] = {}
        self._advanced_open: Dict[str, bool] = {}
        self._status_text = "等待核心编辑服务"
        self._status_tone = "info"
        self._toast_text = ""
        self._toast_tone = "info"
        self._toast_serial = 0
        self._confirm_open = False
        self._confirm_title = ""
        self._confirm_text = ""
        self._confirm_action: Optional[Any] = None
        self._help_open = False
        self._settings_open = False
        self._input_editing = False
        self._drag: Dict[str, Any] = {
            "mode": None, "button": "", "lx": 0.0, "ly": 0.0, "moved": False,
            "handle": "", "start_val": 0.0, "start_handle_local": None,
            "last_commit": 0.0, "axis_scale": None, "uid": -1,
        }
        self._panels_visible = True
        self._timer: Optional[QTimer] = None
        self._last_camera_moved = False
        self._defer_core_response = False
        # ---- v5 state
        self._v5_handles: List[Dict[str, Any]] = []
        self._auto_resize = True
        self._show_nodes = True
        self._show_handles = True
        self._move_mode = False
        self._ghost_xy: List[float] = []
        self._ghost_local: Optional[List[float]] = None
        self._part_snap: Optional[Tuple[int, str]] = None
        self._trash_hover = False
        self._focus_override = ""
        try:
            import json as _json
            cfg = _user_config_dir() / "ui_v5.json"
            if cfg.is_file():
                d = _json.loads(cfg.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    self._auto_resize = bool(d.get("design_auto_resize", True))
                    self._show_nodes = bool(d.get("design_show_nodes", True))
                    self._show_handles = bool(d.get("design_show_handles", True))
        except Exception:
            pass

        self._layout_store = LayoutStore("design_v5", design_v4_panel_defaults(width, height), layout_path, aliases=DESIGN_PANEL_ALIASES)
        self._layout = LayoutBridge(self._layout_store, self)

        self._scene = sa.V4SceneView(self, app=qts.DESIGN_APP, external_view=view, width=width, height=height, layout=self._layout)
        self._start_service_and_document()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    # ------------------------------------------------------------------ lifecycle
    def shutdown(self) -> None:
        self.cancelDrag(rebuild=False)
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None
        if self._scene is not None:
            try:
                self._scene.close()
            except Exception:
                pass
            self._scene = None

    def _start_service_and_document(self) -> None:
        if self.mock:
            self.client = cp.create_craft_client(mock=True, cwd=REPO_ROOT)
            ok = self.client.start() if self.client is not None else False
        else:
            self.client = cp.create_craft_client(mock=False, exe=self._exe_override, cwd=REPO_ROOT)
            if self.client is None:
                self._service_ready = False
                self._service_status = "核心编辑服务未就绪"
                self._service_detail = "未找到 pcw-headless 可执行文件（请先构建 target/release/pcw-headless）"
                self._status_text = "核心编辑服务未就绪 · 已禁用修改"
                self.stateChanged.emit()
                return
            self.client.cwd = str(REPO_ROOT)
            ok = self.client.start()
        if not ok or self.client is None:
            self._service_ready = False
            self._service_status = "核心编辑服务未就绪"
            self._service_detail = str(getattr(self.client, "reason", "") or "pcw-headless craft-serve 无法启动")
            self._status_text = "核心编辑服务未就绪 · 已禁用修改"
            self.stateChanged.emit()
            return
        # v4: catalog comes from craft-serve catalog op, never serve --script
        try:
            cat_resp = self.client.catalog()
            parts = (cat_resp.get("catalog") or {}).get("parts") or []
            if not isinstance(parts, list):
                parts = []
            self._catalog_parts = [p for p in parts if isinstance(p, dict) and p.get("id") and bool(p.get("mvp_visible", False))]
            self._catalog_by_id = {str(p["id"]): p for p in self._catalog_parts}
            if not self._catalog_parts:
                raise RuntimeError("catalog 响应中没有 mvp_visible 零件（需要核心 v4 catalog op）")
        except Exception as exc:
            self._service_ready = False
            self._service_status = "核心编辑服务未就绪"
            self._service_detail = f"v4 catalog 不可用：{cp.friendly_v4(exc)}"
            self._status_text = "核心编辑服务未就绪 · 已禁用修改"
            try:
                self.client.close()
            except Exception:
                pass
            self.stateChanged.emit()
            return
        self._service_ready = True
        self._service_status = "核心编辑服务就绪 · craft-serve"
        self._service_detail = ("Mock craft-serve v4（仅测试/演示）" if self.mock else f"pcw-headless craft-serve · v4 catalog")
        try:
            if self._open_path_arg:
                resp = self.client.open_path(self._open_path_arg)
                # Repository fixtures are read-only examples: never show them as a save target.
                self._saved_path = None if _is_fixture_path(self._open_path_arg) else str(self._open_path_arg)
                self._dirty = False
            else:
                resp = self.client.new("ctrl_uncrewed")
                self._saved_path = None
                self._dirty = False
            self._absorb(resp)
            if self._open_path_arg and _is_fixture_path(self._open_path_arg):
                self._status_text = "已打开仓库示例载具（只读）· 点击「保存」将复制到文档目录"
            elif not self._open_path_arg:
                self._status_text = "核心就绪 · 新建设计"
            else:
                self._status_text = "已打开载具（核心返回）"
            self._status_tone = "success"
        except Exception as exc:
            self._service_ready = False
            self._service_status = "核心编辑服务未就绪"
            self._service_detail = f"v4 操作失败：{cp.friendly_v4(exc)}"
            self._status_text = "核心编辑服务未就绪 · 已禁用修改"
            self._toast(cp.friendly_v4(exc), "error")
        self.stateChanged.emit()

    # ------------------------------------------------------------------ properties (notify all stateChanged)
    def _p(self, name: str, fn: Any, typ: Any = None) -> None:
        t = typ if typ is not None else type(fn())
        setattr(self, name, Property(t, fn, notify=self.stateChanged))

    # explicitly defined for clarity / QML introspection
    def _g_service_ready(self): return bool(self._service_ready)
    def _g_service_status(self): return self._service_status
    def _g_service_detail(self): return self._service_detail
    def _g_doc_label(self): return self._doc_label
    def _g_revision(self): return int(self._revision)
    def _g_can_undo(self): return bool(self._can_undo and self._service_ready)
    def _g_can_redo(self): return bool(self._can_redo and self._service_ready)
    def _g_dirty(self): return bool(self._dirty)
    def _g_saved_path(self): return self._saved_path or ""
    def _g_catalog_model(self): return [self._catalog_item(p) for p in self._catalog_parts]
    def _g_parts_model(self): return self._parts_model()
    def _g_selected_uid(self): return int(self._selected_uid)
    def _g_selected_info(self): return self._selected_info()
    def _g_mock_mode(self): return bool(self.mock)
    def _g_selected_is_engine(self): return bool(self._selected_info().get("engine"))
    def _g_selected_can_shape(self): return bool(self._selected_info().get("shapeEditable"))
    def _g_handles(self): return [dict(h) for h in self._handles]
    def _g_handle_rings(self): return [{
        "kind": r["kind"], "color": r["color"], "points": r["points"],
        "locked": bool(r.get("locked", False)), "available": bool(r.get("available", not r.get("locked", False))),
    } for r in self._handle_rings]
    def _g_handle_hover_active(self): return bool(self._hover_handle_kind and self._hover_handle_point)
    def _g_handle_hover_kind(self): return self._hover_handle_kind
    def _g_handle_hover_point(self): return list(self._hover_handle_point)
    def _g_drag_handle_active(self): return bool(self._drag.get("mode") == "handle" and self._drag_handle_kind and self._drag_handle_point)
    def _g_drag_handle_kind(self): return self._drag_handle_kind if self._drag.get("mode") == "handle" else ""
    def _g_drag_handle_point(self): return list(self._drag_handle_point) if self._drag.get("mode") == "handle" else []
    def _g_markers(self): return [dict(m) for m in self._markers]
    def _g_inspector_groups(self): return copy.deepcopy(self._inspector_groups)
    def _g_summary(self): return dict(self._summary)
    def _g_summary_rows(self): return [dict(r) for r in self._summary_rows]
    def _g_validation_errors(self): return list(self._validation_errors)
    def _g_validation_warnings(self): return list(self._validation_warnings)
    def _g_stages_model(self): return copy.deepcopy(self._stages_model)
    def _g_stage_dirty(self): return bool(self._stage_dirty)
    def _g_attach_text(self): return self._attach_text()
    def _g_status_text(self): return self._status_text
    def _g_status_tone(self): return self._status_tone
    def _g_toast_text(self): return self._toast_text
    def _g_toast_tone(self): return self._toast_tone
    def _g_panels_visible(self): return bool(self._panels_visible)
    def _g_input_editing(self): return bool(self._input_editing)
    def _g_toast_serial(self): return int(self._toast_serial)
    def _g_confirm_open(self): return bool(self._confirm_open)
    def _g_confirm_title(self): return self._confirm_title
    def _g_confirm_text(self): return self._confirm_text
    def _g_help_open(self): return bool(self._help_open)
    def _g_settings_open(self): return bool(self._settings_open)
    def _g_ghost_active(self): return bool(self._ghost_active)
    def _g_ghost_def(self): return self._ghost_def
    def _g_pending_move(self): return bool(self._pending_move)
    def _g_panel_items(self):
        return [
            {"id": "parts", "title": "零件库", "visible": bool(self._layout_store.state("parts").get("visible", True)), "collapsed": bool(self._layout_store.state("parts").get("collapsed", False))},
            {"id": "stage", "title": "分级计划", "visible": bool(self._layout_store.state("stage").get("visible", True)), "collapsed": bool(self._layout_store.state("stage").get("collapsed", False))},
            {"id": "inspector", "title": "属性与参数", "visible": bool(self._layout_store.state("inspector").get("visible", True)), "collapsed": bool(self._layout_store.state("inspector").get("collapsed", False))},
            {"id": "summary", "title": "统计与校验", "visible": bool(self._layout_store.state("summary").get("visible", True)), "collapsed": bool(self._layout_store.state("summary").get("collapsed", False))},
        ]

    def _g_scene_bridge(self):
        return self._scene.bridge if self._scene is not None else None

    serviceReady = Property(bool, _g_service_ready, notify=stateChanged)
    sceneBridge = Property("QVariant", _g_scene_bridge, notify=stateChanged)
    mockMode = Property(bool, _g_mock_mode, constant=True)
    serviceStatus = Property(str, _g_service_status, notify=stateChanged)
    serviceDetail = Property(str, _g_service_detail, notify=stateChanged)
    docLabel = Property(str, _g_doc_label, notify=stateChanged)
    revision = Property(int, _g_revision, notify=stateChanged)
    canUndo = Property(bool, _g_can_undo, notify=stateChanged)
    canRedo = Property(bool, _g_can_redo, notify=stateChanged)
    dirty = Property(bool, _g_dirty, notify=stateChanged)
    savedPath = Property(str, _g_saved_path, notify=stateChanged)
    catalogModel = Property("QVariantList", _g_catalog_model, notify=stateChanged)
    partsModel = Property("QVariantList", _g_parts_model, notify=stateChanged)
    selectedUid = Property(int, _g_selected_uid, notify=stateChanged)
    selectedInfo = Property("QVariantMap", _g_selected_info, notify=stateChanged)
    selectedIsEngine = Property(bool, _g_selected_is_engine, notify=stateChanged)
    selectedCanShape = Property(bool, _g_selected_can_shape, notify=stateChanged)
    handlesModel = Property("QVariantList", _g_handles, notify=stateChanged)
    handleRings = Property("QVariantList", _g_handle_rings, notify=stateChanged)
    handleHoverActive = Property(bool, _g_handle_hover_active, notify=stateChanged)
    handleHoverKind = Property(str, _g_handle_hover_kind, notify=stateChanged)
    handleHoverPoint = Property("QVariantList", _g_handle_hover_point, notify=stateChanged)
    dragHandleActive = Property(bool, _g_drag_handle_active, notify=stateChanged)
    dragHandleKind = Property(str, _g_drag_handle_kind, notify=stateChanged)
    dragHandlePoint = Property("QVariantList", _g_drag_handle_point, notify=stateChanged)
    markersModel = Property("QVariantList", _g_markers, notify=stateChanged)
    inspectorGroups = Property("QVariantList", _g_inspector_groups, notify=stateChanged)
    summary = Property("QVariantMap", _g_summary, notify=stateChanged)
    summaryRows = Property("QVariantList", _g_summary_rows, notify=stateChanged)
    validationErrors = Property("QVariantList", _g_validation_errors, notify=stateChanged)
    validationWarnings = Property("QVariantList", _g_validation_warnings, notify=stateChanged)
    stagesModel = Property("QVariantList", _g_stages_model, notify=stateChanged)
    stageDirty = Property(bool, _g_stage_dirty, notify=stateChanged)
    attachText = Property(str, _g_attach_text, notify=stateChanged)
    statusText = Property(str, _g_status_text, notify=stateChanged)
    statusTone = Property(str, _g_status_tone, notify=stateChanged)
    toastText = Property(str, _g_toast_text, notify=stateChanged)
    toastTone = Property(str, _g_toast_tone, notify=stateChanged)
    toastSerial = Property(int, _g_toast_serial, notify=stateChanged)
    confirmOpen = Property(bool, _g_confirm_open, notify=stateChanged)
    confirmTitle = Property(str, _g_confirm_title, notify=stateChanged)
    confirmText = Property(str, _g_confirm_text, notify=stateChanged)
    helpOpen = Property(bool, _g_help_open, notify=stateChanged)
    settingsOpen = Property(bool, _g_settings_open, notify=stateChanged)
    ghostActive = Property(bool, _g_ghost_active, notify=stateChanged)
    ghostDef = Property(str, _g_ghost_def, notify=stateChanged)
    pendingMove = Property(bool, _g_pending_move, notify=stateChanged)
    panelItems = Property("QVariantList", _g_panel_items, notify=stateChanged)
    panelsVisible = Property(bool, _g_panels_visible, notify=stateChanged)
    inputEditing = Property(bool, _g_input_editing, notify=stateChanged)

    # ---- v5 properties
    def _g_shape_handles(self):
        return [dict(h) for h in self._v5_handles]
    def _g_auto_resize(self): return bool(self._auto_resize)
    def _g_show_nodes(self): return bool(self._show_nodes)
    def _g_show_handles(self): return bool(self._show_handles)
    def _g_move_mode(self): return bool(self._move_mode)
    def _g_ghost_xy(self): return list(self._ghost_xy)
    def _g_ghost_snap(self): return bool(self._part_snap is not None or self._ghost_node is not None)
    def _g_ghost_local(self): return list(self._ghost_local) if self._ghost_local is not None else []
    def _g_assemblies_model(self):
        out = []
        for a in (self._analysis.get("assemblies") or []):
            if not isinstance(a, dict):
                continue
            out.append({
                "id": int(a.get("id", 0)), "part_uids": [int(u) for u in a.get("part_uids") or []],
                "part_count": int(a.get("part_count", len(a.get("part_uids") or []))),
                "primary": bool(a.get("primary")), "controllable": bool(a.get("controllable")),
                "mass_kg": round(float(a.get("mass_kg", 0.0)), 2),
                "dry_mass_kg": round(float(a.get("dry_mass_kg", 0.0)), 2),
                "massText": f"{float(a.get('mass_kg', 0.0)):,.1f} kg",
                "com_local_m": list(a.get("com_local_m") or [0, 0, 0]),
                "label": ("主集合体 #%d" if a.get("primary") else "自由集合体 #%d") % int(a.get("id", 0)),
            })
        return out
    def _g_warning_details(self):
        val = self._validation or {}
        out = val.get("warning_details")
        if not isinstance(out, list):
            out = (self._analysis or {}).get("warning_details") or []
        return copy.deepcopy(out if isinstance(out, list) else [])
    def _g_stage_summaries(self):
        out: List[Dict[str, Any]] = []
        for i, s in enumerate((self._analysis or {}).get("stages") or []):
            if not isinstance(s, dict):
                continue
            out.append({
                "stage": int(s.get("stage", i + 1) or (i + 1)),
                "name": str(s.get("name") or f"第 {s.get('stage', i + 1)} 级"),
                "thrust_n": s.get("thrust_n", s.get("thrust_sl_n")),
                "isp_s": s.get("isp_s", s.get("isp_sl_s")),
                "twr": s.get("twr", s.get("twr_sea_level")),
                "delta_v_m_s": s.get("delta_v_m_s", s.get("delta_v_vac_m_s")),
                "mass_kg": s.get("mass_kg"),
            })
        return out
    stageSummaries = Property("QVariantList", _g_stage_summaries, notify=stateChanged)
    def _g_primary_uid(self):
        return int((self._analysis or {}).get("primary_uid", (self._craft or {}).get("primary_uid", (self._craft or {}).get("root_uid", 0))) or 0)
    def _g_selected_assembly_id(self):
        p = self._selected_part()
        return int(p.get("assembly_id", 0)) if p is not None else -1

    def _g_mvp_catalog(self):
        return [c for c in self._g_catalog_model() if c.get("mvp_visible") is not False]
    mvpCatalogModel = Property("QVariantList", _g_mvp_catalog, notify=stateChanged)
    shapeHandles = Property("QVariantList", _g_shape_handles, notify=stateChanged)
    autoResize = Property(bool, _g_auto_resize, notify=stateChanged)
    showNodes = Property(bool, _g_show_nodes, notify=stateChanged)
    showHandles = Property(bool, _g_show_handles, notify=stateChanged)
    moveMode = Property(bool, _g_move_mode, notify=stateChanged)
    ghostXY = Property("QVariantList", _g_ghost_xy, notify=stateChanged)
    ghostSnap = Property(bool, _g_ghost_snap, notify=stateChanged)
    ghostLocal = Property("QVariantList", _g_ghost_local, notify=stateChanged)
    assembliesModel = Property("QVariantList", _g_assemblies_model, notify=stateChanged)
    warningDetails = Property("QVariantList", _g_warning_details, notify=stateChanged)
    primaryUid = Property(int, _g_primary_uid, notify=stateChanged)
    selectedAssemblyId = Property(int, _g_selected_assembly_id, notify=stateChanged)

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

    # ------------------------------------------------------------------ helpers
    def _toast(self, text: str, tone: str = "info") -> None:
        self._toast_text = str(text)
        self._toast_tone = str(tone)
        self._toast_serial += 1
        self.toastPosted.emit(self._toast_text, self._toast_tone)

    def _status(self, text: str, tone: str = "info") -> None:
        self._status_text = str(text)
        self._status_tone = str(tone)

    def _selected_part(self) -> Optional[Dict[str, Any]]:
        for p in (self._preview_parts or self._analysis.get("parts") or []):
            if int(p.get("uid", -999)) == int(self._selected_uid):
                return p
        return None

    def _analysis_parts(self) -> List[Dict[str, Any]]:
        parts = self._analysis.get("parts")
        return parts if isinstance(parts, list) else []

    def _render_parts(self) -> List[Dict[str, Any]]:
        return self._preview_parts if self._preview_parts is not None else self._analysis_parts()

    def _analysis_com(self) -> List[float]:
        c = self._analysis.get("com_local_m")
        if isinstance(c, (list, tuple)) and len(c) >= 3:
            return [float(c[0]), float(c[1]), float(c[2])]
        return [0.0, 0.0, 0.0]

    def _com_local(self) -> List[float]:
        # Render frame stays anchored to the last core COM during drag so geometry/handles never jump;
        # the right analysis panel reads preview COM separately until core recomputes on release.
        return self._analysis_com()

    def _clear_preview(self) -> None:
        self._preview_parts = None
        self._preview_com = None

    def _rebuild_preview_metrics(self) -> None:
        """Live preview only: update geometry-derived fields (mass, capacity, COM) on _preview_parts.

        The final core response after mouse release always replaces these values via _absorb().
        Ratios are calibrated against the current core baseline so no value jumps at drag start
        even when the core's numerical integration differs slightly from the UI approximation.
        """
        if self._preview_parts is None:
            self._preview_com = None
            return
        base_by = {int(p.get("uid", -1)): p for p in self._analysis_parts()}
        base_dry_sum = 0.0
        base_wet_sum = 0.0
        base_wsum = [0.0, 0.0, 0.0]
        new_dry_sum = 0.0
        new_cap_sum = 0.0
        new_prop_sum = 0.0
        new_wet_sum = 0.0
        new_wsum = [0.0, 0.0, 0.0]
        for pp in self._preview_parts:
            uid = int(pp.get("uid", -1))
            bp = base_by.get(uid) or pp
            cat = self._catalog_for_part(pp)
            raw_new = _pv_raw_masses(pp, cat)
            raw_old = _pv_raw_masses(bp, cat)
            bprops = bp.get("properties") if isinstance(bp.get("properties"), dict) else {}
            base_dry = _num(bp.get("dry_mass_kg"), _num(bprops.get("dry_mass_kg"), 0.0)) or 0.0
            base_cap = _num(bp.get("propellant_capacity_kg"),
                            _num(bp.get("capacity_kg"), _num(bprops.get("capacity_kg"), 0.0))) or 0.0

            def _cal(new_f: float, old_f: float, base_v: float) -> float:
                if base_v > 1e-9 and old_f > 1e-9:
                    return base_v * (new_f / old_f)
                return new_f

            dry = max(0.0, _cal(raw_new[0], raw_old[0], base_dry))
            cap = max(0.0, _cal(raw_new[1], raw_old[1], base_cap))
            pprops = pp.get("properties") if isinstance(pp.get("properties"), dict) else {}
            pp["properties"] = pprops
            fill_raw = pprops.get("fill")
            if fill_raw is None:
                fill_raw = bprops.get("fill")
            if fill_raw is None:
                base_prop_v = _num(bp.get("propellant_mass_kg"), 0.0) or 0.0
                fill = (base_prop_v / base_cap) if base_cap > 1e-9 else 1.0
            else:
                fill = _num(fill_raw, 1.0) or 0.0
            fill = max(0.0, min(1.0, float(fill)))
            prop = cap * fill
            wet = dry + prop
            pp["dry_mass_kg"] = dry
            pp["propellant_capacity_kg"] = cap
            pp["propellant_mass_kg"] = prop
            pp["wet_mass_kg"] = wet
            pp["total_mass_kg"] = wet
            pp["mass_kg"] = wet
            pprops["dry_mass_kg"] = dry
            pprops["capacity_kg"] = cap
            pprops["r_top_m"] = float(pp.get("r_top_m", 0.0) or 0.0)
            pprops["r_bottom_m"] = float(pp.get("r_bottom_m", 0.0) or 0.0)
            pprops["height_m"] = float(pp.get("height_m", 0.0) or 0.0)
            for mk in ("mean_diameter_m", "mean_diameter", "diameter_m"):
                if mk in pprops or any(isinstance(sd, dict) and str(sd.get("key")) == mk
                                       for sd in (pp.get("property_schema") or cat.get("properties") or [])):
                    pprops[mk] = float(pp.get("r_bottom_m", 0.0) or 0.0) + float(pp.get("r_top_m", 0.0) or 0.0)
            new_dry_sum += dry
            new_cap_sum += cap
            new_prop_sum += prop
            new_wet_sum += wet
            try:
                pos = fr.vec_as_tuple(pp.get("position_local_m"))
            except Exception:
                pos = (0.0, 0.0, 0.0)
            for k in range(3):
                new_wsum[k] += pos[k] * wet
            b_wet = _num(bp.get("wet_mass_kg"), _num(bp.get("mass_kg"),
                        base_dry + max(0.0, _num(bp.get("propellant_mass_kg"), 0.0) or 0.0))) or 0.0
            try:
                bpos = fr.vec_as_tuple(bp.get("position_local_m"))
            except Exception:
                bpos = (0.0, 0.0, 0.0)
            base_dry_sum += base_dry
            base_wet_sum += b_wet
            for k in range(3):
                base_wsum[k] += bpos[k] * b_wet
        # COM shift relative to core baseline (cancels the analysis frame origin exactly at drag start)
        base_com = self._analysis_com()
        if base_wet_sum > 1e-9 and new_wet_sum > 1e-9:
            self._preview_com = [
                base_com[k] + (new_wsum[k] / new_wet_sum) - (base_wsum[k] / base_wet_sum)
                for k in range(3)
            ]
        else:
            self._preview_com = list(base_com)
        self._preview_totals = {
            "dry": new_dry_sum, "prop": new_prop_sum, "cap": new_cap_sum, "wet": new_wet_sum,
        }

    def _connections(self) -> List[Dict[str, Any]]:
        c = (self._craft or {}).get("connections")
        if isinstance(c, list):
            return c
        # fall back to attach fields if a core response omits the connections list
        out: List[Dict[str, Any]] = []
        for p in self._analysis_parts():
            pu = p.get("attach_parent")
            pn = p.get("attach_node")
            if pu is not None and pn:
                out.append({"parent_uid": int(pu), "parent_node": str(pn), "child_uid": int(p.get("uid", -1)), "child_node": "top" if str(pn) == "bottom" else "bottom"})
        return out

    @staticmethod
    def _child_node_of(conn: Dict[str, Any]) -> str:
        cn = conn.get("child_node")
        if cn in ("top", "bottom"):
            return str(cn)
        return "top" if str(conn.get("parent_node") or "bottom") == "bottom" else "bottom"

    def _attach_text(self) -> str:
        if self._attach_parent >= 0 and self._attach_node:
            return f"节点 #{self._attach_parent}:{self._attach_node}"
        if self._selected_uid >= 0:
            return "请选择节点"
        return "未选择连接节点"

    def _catalog_item(self, p: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(p.get("kind") or "")
        glyph = "▣" if kind == "controller" else ("▤" if kind == "tank" else "◈")
        return {"id": str(p.get("id")), "name": str(p.get("name") or p.get("id")), "kind": kind, "glyph": glyph, "color": str(p.get("color") or "#8A97A8")}

    def _parts_model(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for p in self._render_parts():
            uid = int(p.get("uid", 0))
            hp = p.get("hp")
            max_hp = p.get("max_hp")
            r_b = _num(p.get("r_bottom_m"), 0.0) or 0.0
            r_t = _num(p.get("r_top_m"), 0.0) or 0.0
            h = _num(p.get("height_m"), 0.0) or 0.0
            out.append({
                "uid": uid, "name": str(p.get("name") or p.get("def")),
                "def": str(p.get("def")), "kind": str(p.get("kind") or ""),
                "color": str(p.get("color") or "#8A97A8"),
                "selected": uid == self._selected_uid,
                "subtitle": f"r↓{r_b:.2f} r↑{r_t:.2f} h{h:.2f} m",
                "massText": f"干 {_fmt(p.get('dry_mass_kg'), 1)} kg",
                "hpText": f"HP {_fmt(hp, 0)}/{_fmt(max_hp, 0)}",
                "engine": str(p.get("kind") or "") == "engine",
                "children": [int(c.get("child_uid", -1)) for c in self._connections() if int(c.get("parent_uid", -1)) == uid],
            })
        return out

    def _selected_info(self) -> Dict[str, Any]:
        p = self._selected_part()
        if p is None:
            return {
                "uid": -1, "engine": False, "shapeEditable": False, "isShapePart": False,
                "top_occupied": False, "bottom_occupied": False,
                "r_bottom_locked": False, "r_top_locked": False, "height_locked": False,
                "geometry_locked": False, "occupancy_source": "none", "lock_message": "",
            }
        kind = str(p.get("kind") or "")
        is_shape = kind in ("controller", "tank")
        locks = self._part_node_locks(p) if is_shape else {
            "top": False, "bottom": False, "height": False, "geometry": False, "source": "none",
        }
        top_occ = bool(locks.get("top"))
        bot_occ = bool(locks.get("bottom"))
        geom_locked = bool(top_occ and bot_occ)
        height_locked = bool(locks.get("height")) or geom_locked
        edit = p.get("geometry_editability") if isinstance(p.get("geometry_editability"), dict) else {}
        extend_top = bool(edit.get("extend_top", not top_occ))
        extend_bottom = bool(edit.get("extend_bottom", not bot_occ))
        lock_message = ""
        if is_shape:
            if top_occ and bot_occ:
                lock_message = "两端均已连接，长度已锁定；拆下任一端后可调长度（两端半径仍可调）"
            elif top_occ:
                lock_message = "顶端已连接 · 长度只能从底端拉伸；顶端半径仍可调"
            elif bot_occ:
                lock_message = "底端已连接 · 长度只能从顶端拉伸；底端半径仍可调"
        rmin = _num((self._catalog_for_part(p).get("shape") or {}).get("r_min_m"), 0.05)
        rmax = _num((self._catalog_for_part(p).get("shape") or {}).get("r_max_m"), 20.0)
        return {
            "uid": int(p.get("uid", -1)), "def": str(p.get("def")), "name": str(p.get("name") or p.get("def")),
            "kind": kind, "engine": kind == "engine", "shapeEditable": is_shape, "isShapePart": is_shape,
            "r_bottom_m": _num(p.get("r_bottom_m"), 0.0), "r_top_m": _num(p.get("r_top_m"), 0.0), "height_m": _num(p.get("height_m"), 0.0),
            "mean_radius_m": round((float(_num(p.get("r_bottom_m"), 0.0) or 0.0) + float(_num(p.get("r_top_m"), 0.0) or 0.0)) * 0.5, 4),
            "top_occupied": top_occ, "bottom_occupied": bot_occ,
            "r_bottom_locked": False, "r_top_locked": False, "height_locked": height_locked,
            "extend_top": extend_top, "extend_bottom": extend_bottom,
            "r_min_m": rmin, "r_max_m": rmax,
            "geometry_locked": geom_locked, "occupancy_source": str(locks.get("source") or "connections"),
            "lock_message": lock_message, "assembly_id": int(p.get("assembly_id", 0)),
            "color": str(p.get("color") or "#8A97A8"), "hp": p.get("hp"), "max_hp": p.get("max_hp"),
            "children": [int(c.get("child_uid", -1)) for c in self._connections() if int(c.get("parent_uid", -1)) == int(p.get("uid", -1))],
            "hint": ("绿色箭头调长度（已连接端禁用）；黄色调平均直径；蓝色调端部半径（已连接端也可调）" if is_shape else "发动机无自由外形手柄，仅参数面板"),
        }

    def _catalog_for_part(self, p: Dict[str, Any]) -> Dict[str, Any]:
        return self._catalog_by_id.get(str(p.get("def"))) or {}

    def _node_defs_for_part(self, p: Dict[str, Any]) -> List[Dict[str, Any]]:
        cat = self._catalog_for_part(p)
        return [n for n in (cat.get("attachment_nodes") or []) if isinstance(n, dict) and n.get("id")]

    def _node_local(self, part: Dict[str, Any], node_def: Dict[str, Any]) -> Tuple[float, float, float]:
        pos = fr.vec_as_tuple(part.get("position_local_m"))
        h = float(part.get("height_m", 0.0))
        n = fr.vec_as_tuple(node_def.get("normal"), (0.0, 1.0, 0.0))
        # axial normal ±Y: node sits on the corresponding end face
        if abs(abs(n[1]) - 1.0) < 1e-6:
            return (pos[0], pos[1] + (1.0 if n[1] > 0 else -1.0) * h * 0.5, pos[2])
        return (pos[0] + n[0] * h * 0.5, pos[1] + n[1] * h * 0.5, pos[2] + n[2] * h * 0.5)

    def _occupied_nodes(self) -> set:
        """Both connection endpoints (parent node + child node) derived from connections/attach,
        merged with core-provided node_occupancy / geometry_locks when present."""
        out = set()
        for c in self._connections():
            pu = int(c.get("parent_uid", -1))
            pn = str(c.get("parent_node") or "")
            cu = int(c.get("child_uid", -1))
            cn = self._child_node_of(c)
            if pu >= 0 and pn:
                out.add((pu, pn))
            if cu >= 0 and cn:
                out.add((cu, cn))
        for p in self._analysis_parts():
            uid = int(p.get("uid", -1))
            occ = p.get("node_occupancy")
            if isinstance(occ, dict):
                for node in ("top", "bottom"):
                    v = occ.get(node)
                    if v in ("occupied", "locked", True) or (isinstance(v, str) and v.lower() in ("occupied", "locked", "true")):
                        out.add((uid, node))
        return out

    def _part_node_locks(self, p: Dict[str, Any]) -> Dict[str, Any]:
        """Per-part node occupancy + lock flags.  Core fields win; otherwise derive from
        connections/attach (parent endpoint + child endpoint)."""
        uid = int(p.get("uid", -1))
        conns = self._connections()
        d_top = any(int(c.get("child_uid", -1)) == uid and self._child_node_of(c) == "top" for c in conns) or \
                any(int(c.get("parent_uid", -1)) == uid and str(c.get("parent_node")) == "top" for c in conns)
        d_bottom = any(int(c.get("child_uid", -1)) == uid and self._child_node_of(c) == "bottom" for c in conns) or \
                   any(int(c.get("parent_uid", -1)) == uid and str(c.get("parent_node")) == "bottom" for c in conns)
        # also honour attach fields if connections list was omitted.  attach_node is the
        # PARENT's node, so the child's occupied node is the opposite end.
        if p.get("attach_parent") is not None and p.get("attach_node"):
            if str(p.get("attach_node")) == "top":
                d_bottom = True
            elif str(p.get("attach_node")) == "bottom":
                d_top = True
        top, bottom = d_top, d_bottom
        height = top and bottom
        geom = top and bottom
        source = "connections"
        occ = p.get("node_occupancy")
        gl = p.get("geometry_locks")
        if isinstance(occ, dict) and ("top" in occ or "bottom" in occ):
            def _is_occ(v: Any) -> bool:
                return v in ("occupied", "locked", True) or (isinstance(v, str) and v.lower() in ("occupied", "locked", "true"))
            top = _is_occ(occ.get("top")) if "top" in occ else top
            bottom = _is_occ(occ.get("bottom")) if "bottom" in occ else bottom
            source = "core"
        if isinstance(gl, dict) and gl:
            if "top" in gl:
                top = bool(gl.get("top"))
            if "bottom" in gl:
                bottom = bool(gl.get("bottom"))
            height = bool(gl.get("height", top and bottom))
            geom = top and bottom
            source = "core"
        else:
            height = top and bottom
            geom = top and bottom
        edit = p.get("geometry_editability") if isinstance(p.get("geometry_editability"), dict) else {}
        return {
            "top": bool(top), "bottom": bool(bottom), "height": bool(height), "geometry": bool(geom),
            "extend_top": bool(edit.get("extend_top", not (top or bottom))),
            "extend_bottom": bool(edit.get("extend_bottom", not (top or bottom))),
            "r_top": True, "r_bottom": True, "mean_diameter": True,
            "source": source,
        }

    def _absorb(self, resp: Dict[str, Any]) -> None:
        if isinstance(resp.get("craft"), dict):
            self._craft = resp["craft"]
        if isinstance(resp.get("analysis"), dict):
            self._analysis = resp["analysis"]
        if isinstance(resp.get("validation"), dict):
            self._validation = resp["validation"]
        elif isinstance(resp.get("analysis", {}).get("validation"), dict):
            self._validation = resp["analysis"]["validation"]
        if "revision" in resp:
            try:
                self._revision = int(resp["revision"])
            except (TypeError, ValueError):
                pass
        if "can_undo" in resp:
            self._can_undo = bool(resp["can_undo"])
        if "can_redo" in resp:
            self._can_redo = bool(resp["can_redo"])
        craft = self._craft or {}
        self._doc_label = str(craft.get("name") or craft.get("label") or "未命名载具")
        self._preview_parts = None
        self._preview_com = None
        # prune selection if part disappeared
        uids = {int(p.get("uid", -1)) for p in self._analysis_parts()}
        if self._selected_uid not in uids:
            self._selected_uid = -1
            self._attach_parent = -1
            self._attach_node = ""
        if self._attach_parent not in uids:
            self._attach_parent = -1
            self._attach_node = ""
        self._refresh_derived_ui()
        self._rebuild_summary()
        self._rebuild_validation()
        self._clone_stage_draft_from_core()
        self._rebuild_scene(preserve_camera=True)
        self._update_inspector()
        self._refresh_overlays()
        self.stateChanged.emit()

    def _refresh_derived_ui(self) -> None:
        self._rebuild_stages_model()

    def _clone_stage_draft_from_core(self) -> None:
        plan = (self._craft or {}).get("stage_plan")
        out: List[Dict[str, Any]] = []
        if isinstance(plan, list) and plan:
            for i, s in enumerate(plan):
                if not isinstance(s, dict):
                    continue
                acts = []
                for a in s.get("actions") or []:
                    if isinstance(a, dict):
                        acts.append({"type": str(a.get("type") or "ignite_engines"), "label": str(a.get("label") or ""), "parts": [int(x) for x in (a.get("parts") or [])]})
                out.append({"name": str(s.get("name") or f"第 {i + 1} 级"), "actions": acts})
        if not out:
            out = [{"name": "第一级", "actions": [{"type": "ignite_engines", "label": "点火发动机", "parts": []}]}]
        self._stage_draft = copy.deepcopy(out)
        self._stage_dirty = False

    def _rebuild_stages_model(self) -> None:
        engines = [p for p in self._render_parts() if str(p.get("kind")) == "engine"]
        out: List[Dict[str, Any]] = []
        for i, s in enumerate(self._stage_draft):
            acts = []
            for j, a in enumerate(s.get("actions") or []):
                t = str(a.get("type") or "ignite_engines")
                parts = [int(x) for x in (a.get("parts") or [])]
                engs = []
                for e in engines:
                    uid = int(e.get("uid", 0))
                    engs.append({"uid": uid, "name": f"#{uid} {e.get('name')}", "selected": (not parts) or (uid in parts)})
                acts.append({
                    "index": j, "type": t, "typeLabel": "点火发动机" if t == "ignite_engines" else ("关闭发动机" if t == "shutdown_engines" else t),
                    "partsText": "全部发动机" if not parts else ", ".join(f"#{u}" for u in parts),
                    "engines": engs,
                })
            out.append({"index": i, "title": f"第 {i + 1} 级", "name": str(s.get("name") or ""), "actions": acts})
        self._stages_model = out

    def _rebuild_validation(self) -> None:
        val = self._validation or {}
        def norm(items: Any) -> List[str]:
            out: List[str] = []
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict):
                        code = str(it.get("code") or "")
                        msg = str(it.get("message") or it.get("text") or code)
                        out.append(f"{msg}" if not code or code in msg else f"{code}: {msg}")
                    elif it is not None:
                        out.append(str(it))
            return out
        self._validation_errors = norm(val.get("errors"))
        self._validation_warnings = norm(val.get("warnings"))

    def _rebuild_summary(self) -> None:
        a = self._analysis or {}
        if self._preview_parts is not None:
            self._rebuild_preview_metrics()
            totals = getattr(self, "_preview_totals", {}) or {}
            com = list(self._preview_com) if self._preview_com is not None else self._analysis_com()
            dry_v = totals.get("dry", 0.0)
            wet_v = totals.get("wet", 0.0)
            prop_v = totals.get("prop", 0.0)
            cap_v = totals.get("cap", 0.0)
        else:
            com = a.get("com_local_m") if isinstance(a.get("com_local_m"), list) else [0, 0, 0]
            dry_v = a.get("dry_mass_kg")
            wet_v = a.get("wet_mass_kg")
            prop_v = a.get("propellant_mass_kg", a.get("propellant_kg"))
            cap_v = a.get("propellant_capacity_kg")
        stages = a.get("stages") if isinstance(a.get("stages"), list) else []
        self._summary = {
            "dry_mass": _fmt(dry_v, 1), "wet_mass": _fmt(wet_v, 1),
            "total_mass": _fmt(wet_v if self._preview_parts is not None else a.get("total_mass_kg", a.get("wet_mass_kg")), 1),
            # v4 frozen core names first, with mock/legacy aliases for the documented mock core.
            "prop_mass": _fmt(prop_v, 1), "prop_capacity": _fmt(cap_v, 1),
            "com_x": _fmt(com[0] if len(com) > 0 else None, 3), "com_y": _fmt(com[1] if len(com) > 1 else None, 3), "com_z": _fmt(com[2] if len(com) > 2 else None, 3),
            "thrust": _fmt(a.get("thrust_n", a.get("total_thrust_sl_n")), 0), "isp": _fmt(a.get("isp_s", a.get("isp_sl_s")), 2), "twr": _fmt(a.get("twr", a.get("twr_sea_level")), 2), "dv": _fmt(a.get("delta_v_m_s", a.get("delta_v_vac_m_s")), 1),
            "stages": stages,
        }
        self._summary_rows = [
            {"label": "干重", "value": f"{self._summary['dry_mass']} kg"},
            {"label": "湿重", "value": f"{self._summary['wet_mass']} kg"},
            {"label": "总重", "value": f"{self._summary['total_mass']} kg"},
            {"label": "推进剂质量/容量", "value": f"{self._summary['prop_mass']} / {self._summary['prop_capacity']} kg"},
            {"label": "质心（相对控制舱中心）", "value": f"({self._summary['com_x']}, {self._summary['com_y']}, {self._summary['com_z']}) m"},
            {"label": "推力", "value": f"{self._summary['thrust']} N"},
            {"label": "Isp", "value": f"{self._summary['isp']} s"},
            {"label": "TWR", "value": f"{self._summary['twr']}"},
            {"label": "Δv", "value": f"{self._summary['dv']} m/s"},
        ]
        # Stage rows are rendered by the dedicated Stage block (stageSummaries), avoiding long
        # single-line text overlap in the summary rows.
        for p in self._render_parts():
            self._summary_rows.append({"label": f"#{p.get('uid')} {p.get('name')}", "value": f"HP {_fmt(p.get('hp'), 0)}/{_fmt(p.get('max_hp'), 0)} · 干 {_fmt(p.get('dry_mass_kg'), 1)} kg · 湿 {_fmt(p.get('wet_mass_kg'), 1)} kg"})

    def _update_inspector(self) -> None:
        p = self._selected_part()
        if p is None:
            self._inspector_groups = []
            return
        cat = self._catalog_for_part(p)
        schema = p.get("property_schema") or cat.get("property_schema") or cat.get("properties") or []
        craft_part = next((q for q in (self._craft or {}).get("parts") or [] if int(q.get("uid", -1)) == int(p.get("uid", -1))), None)
        # Preview part values win over the stale craft document cache; never let cached
        # document properties overwrite the live preview fields during a drag.
        cvals = dict((craft_part or {}).get("properties") or {})
        cvals.update(p.get("properties") or {})
        if cvals.get("capacity_kg") in (None, 0, 0.0) and p.get("propellant_capacity_kg") is not None:
            cvals["capacity_kg"] = p.get("propellant_capacity_kg")
        if cvals.get("dry_mass_kg") in (None, 0, 0.0) and p.get("dry_mass_kg") is not None:
            cvals["dry_mass_kg"] = p.get("dry_mass_kg")
        if self._preview_parts is not None and self._selected_part() is p:
            for key in ("capacity_kg", "dry_mass_kg"):
                if key in cvals or p.get(key) is not None or key == "capacity_kg":
                    if key == "capacity_kg" and p.get("propellant_capacity_kg") is not None:
                        cvals[key] = p.get("propellant_capacity_kg")
                    elif key == "dry_mass_kg" and p.get("dry_mass_kg") is not None:
                        cvals[key] = p.get("dry_mass_kg")
        locks = self._part_node_locks(p)
        groups: Dict[str, List[Dict[str, Any]]] = {}
        order: List[str] = []
        for sd in schema:
            if not isinstance(sd, dict) or not sd.get("key"):
                continue
            key = str(sd["key"])
            grp = str(sd.get("group") or sd.get("group_name") or "基础")
            if grp not in groups:
                groups[grp] = []
                order.append(grp)
            val = cvals.get(key, sd.get("value"))
            if key == "r_top_m":
                val = p.get("r_top_m", val)
            elif key == "r_bottom_m":
                val = p.get("r_bottom_m", val)
            elif key == "height_m":
                val = p.get("height_m", val)
            elif key in ("mean_diameter_m", "mean_diameter", "diameter_m"):
                val = float(p.get("r_bottom_m", 0.0) or 0.0) + float(p.get("r_top_m", 0.0) or 0.0)
            elif key == "color" and (val is None or val == ""):
                val = cat.get("color") or p.get("color")
            if isinstance(val, float):
                val = round(val, 3)
            submit = str(sd.get("submit") or ("read_only" if not sd.get("editable") else "set_property"))
            editable = bool(sd.get("editable", False)) and submit != "read_only"
            if str(p.get("kind")) == "engine" and submit == "set_geometry":
                editable = False
            if key == "height_m":
                if str(p.get("kind")) == "engine" or locks.get("height") or (locks.get("top") and locks.get("bottom")):
                    editable = False
            if not editable:
                submit = "read_only"
            ptype = str(sd.get("type") or sd.get("kind") or "number")
            if key in ("color",):
                ptype = "color"
            groups[grp].append({
                "key": key, "label": str(sd.get("label") or key), "unit": str(sd.get("unit") or ""),
                "value": val, "kind": ptype, "type": ptype, "editable": editable,
                "submit": submit, "affects_physics": bool(sd.get("affects_physics", True)),
                "advanced": bool(sd.get("advanced", False)),
                "min": sd.get("min"), "max": sd.get("max"), "step": sd.get("step"),
                "group": grp, "locked": not editable,
            })
        # Derived geometry row: the schema has no explicit average-diameter field, but the
        # yellow mean handle + right-side rows use it; keep the left inspector in sync every drag.
        all_keys = {str(f.get("key")) for fl in groups.values() for f in fl}
        if p.get("r_top_m") is not None and p.get("r_bottom_m") is not None and not (
                all_keys & {"mean_diameter_m", "mean_diameter", "diameter_m"}):
            grp0 = order[0] if order else "基础"
            if grp0 not in groups:
                groups[grp0] = []
                order.append(grp0)
            mean_d = round(float(p.get("r_bottom_m", 0.0) or 0.0) + float(p.get("r_top_m", 0.0) or 0.0), 3)
            groups[grp0].append({
                "key": "mean_diameter_m", "label": "平均直径", "unit": "m", "value": mean_d,
                "kind": "number", "type": "number", "editable": False, "submit": "read_only",
                "affects_physics": False, "advanced": False, "min": None, "max": None,
                "step": None, "group": grp0, "locked": True,
            })
        out: List[Dict[str, Any]] = []
        for grp in order:
            fields = groups[grp]
            is_open = bool(self._group_open.get(grp, True))
            adv_fields = [f for f in fields if f["advanced"]]
            basic = [f for f in fields if not f["advanced"]]
            show_adv = bool(self._advanced_open.get(grp, False))
            out.append({
                "group": grp, "open": is_open, "fields": basic if is_open else [],
                "items": basic if is_open else [],
                "advancedOpen": show_adv, "advancedFields": adv_fields if (is_open and show_adv) else [],
                "hasAdvanced": bool(adv_fields),
            })
        self._inspector_groups = out

    # ------------------------------------------------------------------ geometry / scene
    def _rebuild_scene(self, *, preserve_camera: bool = True) -> None:
        sc = self._scene
        if sc is None:
            return
        parts = self._render_parts()
        sc.load_v4_scene(parts, self._com_local(), mode="design", selected_uid=self._selected_uid, hovered_uid=self._hover_uid, preserve_camera=preserve_camera)
        self._push_scene_markers()
        self._push_design_engines()

    def _push_scene_markers(self) -> None:
        sc = self._scene
        if sc is None:
            return
        parts = self._render_parts()
        com = self._com_local()
        shapes: List[Dict[str, Any]] = []
        markers_screen: List[Dict[str, Any]] = []
        occupied = self._occupied_nodes()
        show_all_nodes = bool(self._show_nodes and (self._ghost_active or self._pending_move or self._drag.get("mode") in ("part", "part_press"))) or bool(self._show_nodes and self._part_snap is not None)
        selected_part = self._selected_part()
        for p in parts:
            uid = int(p.get("uid", 0))
            if not show_all_nodes and (uid != self._selected_uid or selected_part is None):
                continue
            for nd in self._node_defs_for_part(p):
                node_id = str(nd.get("id"))
                loc = self._node_local(p, nd)
                hl = (self._ghost_node == (uid, node_id)) or (self._attach_parent == uid and self._attach_node == node_id)
                occ = (uid, node_id) in occupied
                rel = fr.part_render_position(loc, com)
                shapes.append(sa.build_node_marker_shape(rel, float(p.get("r_top_m", 1.0)), highlighted=hl or occ))
                xy = None
                try:
                    xy = sc.local_to_screen(rel)
                except Exception:
                    xy = None
                if xy is not None:
                    markers_screen.append({
                        "uid": uid, "node": node_id,
                        "x": round(xy[0], 2), "y": round(xy[1], 2),
                        "label": f"#{uid}:{node_id}", "occupied": occ, "highlighted": hl,
                    })
        # Legacy full-ring / height-grip handles are intentionally retired: v5 shape arrows are the
        # only resize targets, so touching a part silhouette or a screen edge never edits geometry.
        handles: List[Dict[str, Any]] = []
        rings: List[Dict[str, Any]] = []
        draggable: List[Dict[str, Any]] = []
        height_handle: Optional[Dict[str, Any]] = None
        # ---- v5 arrow handles: green length (2) + blue local radius (right) + orange mean (left)
        v5: List[Dict[str, Any]] = []
        if selected_part is not None and str(selected_part.get("kind")) in ("controller", "tank") and self._show_handles:
            sc_ = self._scene
            pos = fr.vec_as_tuple(selected_part.get("position_local_m"))
            h = float(selected_part.get("height_m", 1.0))
            rb = float(selected_part.get("r_bottom_m", 1.0))
            rt = float(selected_part.get("r_top_m", 1.0))
            cpos = fr.part_render_position(pos, com)
            locks = self._part_node_locks(selected_part)
            uid = int(selected_part.get("uid", -1))
            def proj(w):
                try:
                    xy = sc_.camera.project(w)
                    return [round(float(xy[0]), 2), round(float(xy[1]), 2)] if xy is not None else None
                except Exception:
                    return None
            # Screen-right horizontal direction, derived from the camera projection so the blue
            # handles always sit on the player's right and the orange mean handle on the left.
            d_right = (1.0, 0.0)
            try:
                cxy0 = sc_.camera.project((cpos[0], cpos[1], cpos[2]))
                cxy_x = sc_.camera.project((cpos[0] + 1.0, cpos[1], cpos[2]))
                cxy_z = sc_.camera.project((cpos[0], cpos[1], cpos[2] + 1.0))
                ax, ay = cxy_x[0] - cxy0[0], cxy_x[1] - cxy0[1]
                bx, by = cxy_z[0] - cxy0[0], cxy_z[1] - cxy0[1]
                det = ax * by - ay * bx
                if abs(det) > 1e-9:
                    ux, uz = by / det, -ay / det
                    n = math.hypot(ux, uz)
                    if n > 1e-9:
                        d_right = (ux / n, uz / n)
            except Exception:
                d_right = (1.0, 0.0)
            # green length arrows top/bottom (kept: these are the only height handles)
            for end, sign, locked in (("top", 1.0, bool(locks["top"]) or not bool(locks.get("extend_top", True))),
                                      ("bottom", -1.0, bool(locks["bottom"]) or not bool(locks.get("extend_bottom", True)))):
                y_face = cpos[1] + sign * h * 0.5
                a0 = proj((cpos[0], y_face, cpos[2]))
                a1 = proj((cpos[0], y_face + sign * ARM_LENGTH_M, cpos[2]))
                if a0 is not None and a1 is not None:
                    v5.append({
                        "kind": "length_" + end, "color": "#4FC36A" if not locked else "#6B7280",
                        "locked": locked, "x": a1[0], "y": a1[1], "x0": a0[0], "y0": a0[1],
                        "uid": uid, "movable": end, "sign": sign, "arm": ARM_LENGTH_M,
                        "center3": [cpos[0], cpos[1], cpos[2]],
                        "label": f"长度 {h:.2f} m",
                    })
            # blue local radius knobs: one on screen-right at top and one at bottom
            for end, yy, rr in (("top", cpos[1] + h * 0.5, rt), ("bottom", cpos[1] - h * 0.5, rb)):
                dx, dz = d_right
                w0 = (cpos[0] + dx * rr, yy, cpos[2] + dz * rr)
                w1 = (cpos[0] + dx * (rr + ARM_RADIUS_M), yy, cpos[2] + dz * (rr + ARM_RADIUS_M))
                p0 = proj(w0); p1 = proj(w1)
                if p0 is not None and p1 is not None:
                    v5.append({
                        "kind": "radius_" + end, "color": "#3B9EFF", "locked": False, "dir": 0, "side": "right",
                        "x": p1[0], "y": p1[1], "x0": p0[0], "y0": p0[1], "uid": uid,
                        "center3": [cpos[0], yy, cpos[2]], "plane_y": yy, "radius": rr,
                        "dir3": [dx, 0.0, dz], "end": end, "arm": ARM_RADIUS_M,
                        "label": f"{'顶' if end == 'top' else '底'}半径 {rr:.2f} m",
                    })
            # orange mean-diameter knob: one on screen-left, halfway up the part
            mid_y = cpos[1]
            mean_r = (rt + rb) * 0.5
            dx, dz = -d_right[0], -d_right[1]
            w0 = (cpos[0] + dx * mean_r, mid_y, cpos[2] + dz * mean_r)
            w1 = (cpos[0] + dx * (mean_r + ARM_MEAN_M), mid_y, cpos[2] + dz * (mean_r + ARM_MEAN_M))
            p0 = proj(w0); p1 = proj(w1)
            if p0 is not None and p1 is not None:
                v5.append({
                    "kind": "mean", "color": "#F2A23A", "locked": False, "dir": 0, "side": "left",
                    "x": p1[0], "y": p1[1], "x0": p0[0], "y0": p0[1], "uid": uid,
                    "center3": [cpos[0], mid_y, cpos[2]], "plane_y": mid_y, "radius": mean_r,
                    "dir3": [dx, 0.0, dz], "arm": ARM_MEAN_M, "label": f"平均直径 {mean_r * 2:.2f} m",
                })
        self._v5_handles = v5
        sc.set_markers(shapes)
        # cache projected overlays
        self._handles = handles
        self._handle_rings = rings
        self._draggable_rings = draggable
        self._height_handle = height_handle
        self._markers = markers_screen

    def _push_design_engines(self) -> None:
        sc = self._scene
        if sc is None:
            return
        # design preview: engine gimbal rotation is zero (no flight gimbal state)
        engs = [{"uid": int(p.get("uid", 0)), "rot": [1.0, 0.0, 0.0, 0.0]} for p in self._render_parts() if str(p.get("kind")) == "engine"]
        sc.push_engines(engs)

    def _refresh_overlays(self) -> None:
        if self._scene is None:
            return
        self._push_scene_markers()
        self.stateChanged.emit()

    # ------------------------------------------------------------------ core op wrapper
    def _run(self, fn: Any, ok_msg: str = "", *args: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        if not self._service_ready or self.client is None:
            self._toast("核心编辑服务未就绪", "error")
            self._status("核心编辑服务未就绪 · 操作已禁用", "error")
            self.stateChanged.emit()
            return None
        try:
            resp = fn(*args, **kwargs)
        except Exception as exc:
            msg = cp.friendly_v4(exc)
            self._toast(msg, "error")
            self._status(msg, "error")
            # failed ops never keep a local preview
            self._preview_parts = None
            self._preview_com = None
            if self._analysis_parts():
                self._rebuild_scene(preserve_camera=True)
                self._rebuild_summary()
                self._update_inspector()
                self._refresh_overlays()
            self.stateChanged.emit()
            return None
        self._dirty = True
        self._absorb(resp)
        if ok_msg:
            self._status(ok_msg, "success")
        return resp

    # ------------------------------------------------------------------ slots
    @Slot()
    def gotoHome(self) -> None:
        if self.shell is not None:
            self.shell.goto("home")

    @Slot()
    def retryService(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
        self._start_service_and_document()

    @Slot()
    def newCraft(self) -> None:
        if not self._service_ready:
            self._toast("核心编辑服务未就绪", "error")
            return
        self._selected_uid = -1
        self._attach_parent = -1
        self._attach_node = ""
        self._pending_move = False
        self._ghost_active = False
        try:
            resp = self.client.new("ctrl_uncrewed")
        except Exception as exc:
            self._toast(cp.friendly_v4(exc), "error")
            self._status(cp.friendly_v4(exc), "error")
            self.stateChanged.emit()
            return
        self._dirty = False
        self._saved_path = None
        self._absorb(resp)
        self._status("已由核心新建控制舱根", "success")

    @Slot()
    def buildDemoCraft(self) -> None:
        """UI choreography using only core ops: new(ctrl) -> add tank -> add engine."""
        if not self._service_ready:
            self._toast("核心编辑服务未就绪", "error")
            return
        self.newCraft()
        if not self._analysis_parts():
            return
        # add tank below controller
        r1 = self._run(self.client.add_part, "已添加储罐（核心返回）", "tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        if not r1:
            return
        # find tank and add engine below it
        tank_uid = next((int(p.get("uid")) for p in self._analysis_parts() if p.get("kind") == "tank"), None)
        if tank_uid is None:
            return
        self._run(self.client.add_part, "已添加发动机（核心返回）", "engine_kerolox_liquid", attach_to={"uid": tank_uid, "node": "bottom"})
        self._selected_uid = tank_uid
        self._status("已由核心拼装控制舱 + 储罐 + 发动机", "success")
        self._rebuild_scene(preserve_camera=False)
        self._update_inspector()
        self._refresh_overlays()

    @Slot(str)
    def openPath(self, path: str) -> None:
        if not self._service_ready:
            self._toast("核心编辑服务未就绪", "error")
            return
        self._selected_uid = -1
        self._attach_parent = -1
        self._attach_node = ""
        try:
            resp = self.client.open_path(path)
        except Exception as exc:
            self._toast(cp.friendly_v4(exc), "error")
            self.stateChanged.emit()
            return
        self._saved_path = None if _is_fixture_path(path) else str(path)
        self._dirty = False
        self._absorb(resp)
        self._status("已打开载具（核心返回）", "success")

    @Slot(int)
    def selectPart(self, uid: int) -> None:
        if int(uid) == int(self._selected_uid):
            return
        if self._drag.get("mode") == "handle":
            self.cancelDrag(rebuild=False)
        self._selected_uid = int(uid)
        self._pending_move = False
        self._clear_hover()
        if self._selected_uid >= 0:
            self._attach_parent = -1
            self._attach_node = ""
        self._rebuild_scene(preserve_camera=True)
        self._update_inspector()
        self._refresh_overlays()

    @Slot()
    def clearSelection(self) -> None:
        if self._drag.get("mode") == "handle":
            self.cancelDrag(rebuild=False)
        self._selected_uid = -1
        self._attach_parent = -1
        self._attach_node = ""
        self._pending_move = False
        self._clear_hover()
        self._rebuild_scene(preserve_camera=True)
        self._update_inspector()
        self._refresh_overlays()

    @Slot(float, float)
    def selectAt(self, x: float, y: float) -> None:
        if self._scene is None:
            return
        uid = self._scene.pick(float(x), float(y))
        if uid is None:
            self.clearSelection()
        else:
            self.selectPart(int(uid))

    @Slot(int, str)
    def selectNode(self, uid: int, node: str) -> None:
        if self._ghost_active and self._ghost_def:
            def_id = self._ghost_def
            self._ghost_active = False
            self._ghost_def = ""
            self._ghost_node = None
            self._add_to_node(def_id, int(uid), str(node))
            return
        if self._pending_move and self._selected_uid >= 0:
            self._run(self.client.move_part, "已移动零件到目标节点（核心返回）", int(self._selected_uid), {"uid": int(uid), "node": str(node)})
            self._pending_move = False
            self._rebuild_scene(preserve_camera=True)
            self._refresh_overlays()
            return
        self._attach_parent = int(uid)
        self._attach_node = str(node)
        self._status(f"已选择节点 #{uid}:{node}", "info")
        self._refresh_overlays()

    @Slot(str)
    def beginGhost(self, def_id: str) -> None:
        if def_id not in self._catalog_by_id:
            return
        self._ghost_active = True
        self._ghost_def = str(def_id)
        self._ghost_node = None
        self._status(f"正在拖放「{self._catalog_by_id[def_id].get('name')}」：移到可用节点上松开", "info")
        self._refresh_overlays()

    @Slot(float, float)
    def moveGhost(self, x: float, y: float) -> None:
        if not self._ghost_active:
            return
        best: Optional[Tuple[int, str]] = None
        best_d = 9999.0
        occupied = self._occupied_nodes()
        for m in self._markers:
            if m.get("occupied"):
                continue
            d = math.hypot(float(m.get("x", 0)) - float(x), float(m.get("y", 0)) - float(y))
            if d < best_d:
                best_d = d
                best = (int(m["uid"]), str(m["node"]))
        self._ghost_xy = [round(float(x), 2), round(float(y), 2)]
        nxt = best if best_d <= 26.0 else None
        if self._ghost_node != nxt:
            self._ghost_node = nxt
            self._refresh_overlays()
        else:
            self.stateChanged.emit()

    @Slot(float, float)
    def endGhost(self, x: float, y: float) -> None:
        if not self._ghost_active:
            return
        self.moveGhost(x, y)
        target = self._ghost_node
        def_id = self._ghost_def
        self._ghost_active = False
        self._ghost_def = ""
        self._ghost_node = None
        if target is not None:
            self._add_to_node(def_id, target[0], target[1])
        else:
            # v5: free-floating add (no attach) with a position derived from the view ray;
            # core replays/validates and is the sole source of the committed geometry.
            local = self._screen_to_craft_local(float(x), float(y))
            self._ghost_local = local
            cat = self._catalog_by_id.get(str(def_id)) or {}
            geometry = None
            if str(cat.get("kind")) in ("controller", "tank"):
                geom = cat.get("shape") or {}
                geometry = {"r_bottom_m": geom.get("r_bottom_m"), "r_top_m": geom.get("r_top_m"), "height_m": geom.get("height_m")}
            r = self._run(self.client.add_part, f"已添加自由零件「{cat.get('name', def_id)}」（核心返回）", str(def_id), None, geometry, None, False, local)
            if r:
                uids = [int(q.get("uid", -1)) for q in self._analysis_parts()]
                self._selected_uid = max(uids) if uids else -1
                self._rebuild_scene(preserve_camera=True)
                self._update_inspector()
            self._ghost_local = None
            self._refresh_overlays()

    @Slot(str)
    def libraryClick(self, def_id: str) -> None:
        if not self._service_ready:
            self._toast("核心编辑服务未就绪", "error")
            return
        if def_id not in self._catalog_by_id:
            return
        if self._attach_parent >= 0 and self._attach_node:
            self._add_to_node(def_id, self._attach_parent, self._attach_node)
            return
        self._status("已有根载具：请先点击目标零件上的连接节点，再添加零件", "warning")
        self._toast("请先选择连接节点", "info")
        # arm ghost so clicking a node marker in the view can confirm placement
        self._ghost_active = True
        self._ghost_def = str(def_id)
        self._ghost_node = None
        self._refresh_overlays()

    def _add_to_node(self, def_id: str, parent_uid: int, node: str) -> None:
        if not self._service_ready or parent_uid < 0 or not node:
            return
        cat = self._catalog_by_id.get(str(def_id)) or {}
        geometry = None
        if str(cat.get("kind")) in ("controller", "tank"):
            geom = cat.get("shape") or {}
            geometry = {"r_bottom_m": geom.get("r_bottom_m"), "r_top_m": geom.get("r_top_m"), "height_m": geom.get("height_m")}
        r = self._run(self.client.add_part, f"已添加「{cat.get('name', def_id)}」（核心返回）", str(def_id), attach_to={"uid": int(parent_uid), "node": str(node)}, geometry=geometry)
        if r:
            # select newly added part (largest uid)
            uids = [int(p.get("uid", -1)) for p in self._analysis_parts()]
            self._selected_uid = max(uids) if uids else -1
            self._attach_parent = -1
            self._attach_node = ""
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

    @Slot()
    def startMoveSelected(self) -> None:
        prim = int((self._analysis or {}).get("primary_uid", (self._craft or {}).get("primary_uid", (self._craft or {}).get("root_uid", 0))) or 0)
        if self._selected_uid < 0 or self._selected_uid == prim:
            self._toast("主指令舱不能移动为自由零件", "info")
            return
        self._pending_move = True
        self._ghost_active = False
        self._status("移动模式：点击目标零件上的可用连接节点", "info")
        self._refresh_overlays()

    @Slot()
    def cancelMove(self) -> None:
        self._pending_move = False
        self._refresh_overlays()

    @Slot()
    def removeSelected(self) -> None:
        p = self._selected_part()
        if p is None:
            return
        if int(p.get("uid", -1)) == int((self._craft or {}).get("root_uid", 0)):
            self._toast("不能删除根控制舱", "info")
            return
        prim = int((self._analysis or {}).get("primary_uid", (self._craft or {}).get("primary_uid", (self._craft or {}).get("root_uid", 0))) or 0)
        if int(p.get("uid", -1)) == prim:
            self._toast("主指令舱不可删除", "warning")
            return
        # v5 default delete removes only this part; children remain as free assembly roots.
        self._do_remove(int(p.get("uid", -1)), False)

    def _do_remove(self, uid: int, cascade: bool) -> None:
        r = self._run(self.client.remove_part, "已删除零件（核心返回）", int(uid), bool(cascade))
        if r:
            self._selected_uid = -1
            self._attach_parent = -1
            self._attach_node = ""
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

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

    @Slot()
    def undo(self) -> None:
        if self._run(self.client.undo, "已撤销（核心返回）"):
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

    @Slot()
    def redo(self) -> None:
        if self._run(self.client.redo, "已重做（核心返回）"):
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

    @Slot(int, str, str)
    def setProperty(self, uid: int, key: str, value: Any) -> None:
        if not self._service_ready:
            return
        if isinstance(value, str):
            s = value.strip()
            try:
                value = float(s) if s else value
            except ValueError:
                pass
        r = self._run(self.client.set_property, f"已提交属性 {key}（核心返回）", int(uid), str(key), value)
        if r:
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

    @Slot(int, str, float)
    def previewProperty(self, uid: int, key: str, value: float) -> None:
        """Cheap local visual preview only (no stats/physics); core response replaces it."""
        if self._preview_parts is None:
            self._preview_parts = copy.deepcopy(self._analysis_parts())
        p = next((q for q in self._preview_parts if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            return
        if key == "nozzle_length_m":
            cat = self._catalog_by_id.get("engine_kerolox_liquid") or {}
            base = float(cat.get("base_height_m", 0.42))
            L = max(0.30, min(2.0, float(value)))
            p["properties"]["nozzle_length_m"] = L
            p["height_m"] = base + L
            eg = sa._part_engine_geometry(p)
            eg["nozzle_length_m"] = L
            eg["height_m"] = base + L
            eg["pivot_local_m"] = [0.0, (base + L) * 0.5 - base, 0.0]
            eg["exit_local_m"] = [0.0, -(base + L) * 0.5, 0.0]
            p["engine_geometry"] = eg
        elif key == "max_gimbal_deg":
            p.setdefault("properties", {})["max_gimbal_deg"] = float(value)
        self._relayout_preview()
        self._rebuild_preview_metrics()
        self._rebuild_summary()
        self._rebuild_scene(preserve_camera=True)
        self._update_inspector()
        self._refresh_overlays()

    @Slot(int, str, str)
    def setGeometry(self, uid: int, r_bottom: str, r_top: str, h: str) -> None:
        self._submit_geometry(uid, r_bottom, r_top, h)

    def _submit_geometry(self, uid: int, r_bottom: Any, r_top: Any, h: Any, *, extend_end: Optional[str] = None,
                         auto_resize: Optional[bool] = None, mean: bool = False) -> bool:
        try:
            vals = {"r_bottom_m": float(r_bottom), "r_top_m": float(r_top), "height_m": float(h)}
        except (TypeError, ValueError):
            self._toast("几何参数需为数值", "error")
            return False
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            self._toast("找不到零件", "error")
            return False
        if not self._service_ready or self.client is None:
            self._toast("核心编辑服务未就绪", "error")
            return False
        if str(p.get("kind")) == "engine":
            self._toast("发动机几何由参数生成，不支持自由外形", "error")
            return False
        locks = self._part_node_locks(p)
        cur_rb = float(p.get("r_bottom_m", 0.0)); cur_rt = float(p.get("r_top_m", 0.0)); cur_h = float(p.get("height_m", 0.0))
        if mean:
            m = (float(vals["r_bottom_m"]) + float(vals["r_top_m"])) * 0.5
            vals["r_top_m"] = vals["r_bottom_m"] = round(m, 4)
        ch_rb = abs(vals["r_bottom_m"] - cur_rb) > 1e-9
        ch_rt = abs(vals["r_top_m"] - cur_rt) > 1e-9
        ch_h = abs(vals["height_m"] - cur_h) > 1e-9
        if not (ch_rb or ch_rt or ch_h):
            self._status("几何未变化", "info")
            return True
        # v5: radii always editable; occupancy only restricts length/extend direction
        if ch_h and (locks.get("top") and locks.get("bottom")):
            msg = "两端均已连接，拆下任一端后可调整长度（半径仍可调）"
            self._toast(msg, "warning"); self._status(msg, "warning"); self.stateChanged.emit()
            return False
        if ch_h:
            if extend_end is None:
                if locks.get("top") and not locks.get("bottom"):
                    extend_end = "bottom"
                elif locks.get("bottom") and not locks.get("top"):
                    extend_end = "top"
                else:
                    extend_end = "top"
            if (extend_end == "top" and locks.get("top")) or (extend_end == "bottom" and locks.get("bottom")):
                msg = f"端 {extend_end} 已连接，不能向该端延伸；请拖动另一端"
                self._toast(msg, "warning"); self._status(msg, "warning"); self.stateChanged.emit()
                return False
        auto = self._auto_resize if auto_resize is None else bool(auto_resize)
        kw: Dict[str, Any] = {}
        if ch_h and extend_end in ("top", "bottom") and not (ch_rb or ch_rt):
            kw["extend_end"] = extend_end
        if ch_rb or ch_rt:
            kw["auto_resize"] = bool(auto)
        r = self._run(self.client.set_geometry, "已提交几何（核心返回）", int(uid), **vals, **kw)
        if r:
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()
            return True
        return False

    # ---- v5 geometry / property helpers
    @Slot(int, str, str)
    def submitGeometryField(self, uid: int, key: str, value: str) -> None:
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            return
        try:
            fv = float(value)
        except (TypeError, ValueError):
            self._toast("需要数值", "error"); return
        rb, rt, h = float(p.get("r_bottom_m", 1.0)), float(p.get("r_top_m", 1.0)), float(p.get("height_m", 1.0))
        ext = None
        if key == "r_top_m":
            rt = fv
        elif key == "r_bottom_m":
            rb = fv
        elif key == "height_m":
            h = fv
            locks = self._part_node_locks(p)
            if locks.get("top") and not locks.get("bottom"):
                ext = "bottom"
            elif locks.get("bottom") and not locks.get("top"):
                ext = "top"
            elif not locks.get("top") and not locks.get("bottom"):
                ext = "top"
            else:
                ext = None
        else:
            return
        self._submit_geometry(uid, rb, rt, h, extend_end=ext)

    @Slot(int, str)
    def submitMeanDiameter(self, uid: int, value: str) -> None:
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            return
        try:
            r = float(value) * 0.5
        except (TypeError, ValueError):
            return
        self._submit_geometry(uid, r, r, float(p.get("height_m", 1.0)), mean=True)

    @Slot(int, str, str)
    def _set_schema_property(self, uid: int, key: str, value: str) -> None:
        # routed from QML property panel: set_geometry fields -> _submit_geometry, others -> setProperty
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            return
        cat = self._catalog_for_part(p)
        schema = p.get("property_schema") or cat.get("property_schema") or cat.get("properties") or []
        sd = next((x for x in schema if isinstance(x, dict) and str(x.get("key")) == str(key)), None)
        if sd is None:
            return
        submit = str(sd.get("submit") or ("set_property" if sd.get("editable") else "read_only"))
        if submit == "read_only" or not sd.get("editable"):
            return
        if submit == "set_geometry":
            self.submitGeometryField(int(uid), str(key), str(value))
        else:
            self.setProperty(int(uid), str(key), value)

    @Slot(str, str)
    def submitProperty(self, key: str, value: str) -> None:
        if self._selected_uid >= 0:
            self._set_schema_property(int(self._selected_uid), str(key), str(value))

    @Slot(str, str)
    def submitGeometry(self, key: str, value: str) -> None:
        if self._selected_uid >= 0:
            self._set_schema_property(int(self._selected_uid), str(key), str(value))

    @Slot()
    def toggleAutoResize(self) -> None:
        self._auto_resize = not self._auto_resize
        self._save_ui_cfg()
        self._status(f"自动调整尺寸：{'开' if self._auto_resize else '关'}", "info")
        self.stateChanged.emit()

    @Slot()
    def toggleShowNodes(self) -> None:
        self._show_nodes = not self._show_nodes
        self._save_ui_cfg()
        self._refresh_overlays()

    @Slot()
    def toggleShowHandles(self) -> None:
        self._show_handles = not self._show_handles
        self._save_ui_cfg()
        self._refresh_overlays()

    @Slot()
    def toggleMoveMode(self) -> None:
        self._move_mode = not self._move_mode
        self.stateChanged.emit()

    @Slot()
    def focusSelected(self) -> None:
        if self._scene is None:
            return
        if self._selected_uid >= 0:
            try:
                self._scene.focus_part(self._selected_uid)
            except Exception:
                self._scene.reset_view(snap=False)
        else:
            self._scene.reset_view(snap=False)
        self._refresh_overlays()

    def _save_ui_cfg(self) -> None:
        try:
            cfg = _user_config_dir() / "ui_v5.json"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            import json as _json
            data = {}
            if cfg.is_file():
                try:
                    data = _json.loads(cfg.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            if not isinstance(data, dict):
                data = {}
            data["design_auto_resize"] = bool(self._auto_resize)
            data["design_show_nodes"] = bool(self._show_nodes)
            data["design_show_handles"] = bool(self._show_handles)
            cfg.write_text(_json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    @Slot(int)
    def focusAssembly(self, assembly_id: int) -> None:
        for a in (self._analysis.get("assemblies") or []):
            if int(a.get("id", -1)) == int(assembly_id):
                uids = a.get("part_uids") or []
                if uids:
                    self.selectPart(int(uids[0]))
                    for p in self._analysis_parts():
                        if int(p.get("uid", -1)) == int(uids[0]):
                            # focus main/secondary assembly by selecting its root part
                            pass
                return

    @Slot(int)
    def detachSelectedUid(self, uid: int) -> None:
        if not self._service_ready or self.client is None:
            return
        if hasattr(self.client, "detach_part"):
            r = self._run(self.client.detach_part, "已断开连接，成为自由集合体（核心返回）", int(uid))
            if r:
                self._rebuild_scene(preserve_camera=True)
                self._update_inspector(); self._refresh_overlays()

    @Slot()
    def detachSelected(self) -> None:
        if self._selected_uid >= 0:
            self.detachSelectedUid(int(self._selected_uid))

    @Slot(int)
    def trashDrop(self, uid: int) -> None:
        # v5 default delete: only this part; children become free assemblies and stay in place.
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == int(uid)), None)
        if p is None:
            return
        prim = int((self._analysis or {}).get("primary_uid", (self._craft or {}).get("primary_uid", (self._craft or {}).get("root_uid", 0))) or 0)
        if int(uid) == prim:
            self._toast("主指令舱不可删除", "warning")
            self._status("主指令舱不可删除 · 已回弹", "warning")
            self.stateChanged.emit()
            return
        self._do_remove(int(uid), False)

    @Slot(int)
    def deletePart(self, uid: int) -> None:
        self.trashDrop(int(uid))

    def _screen_to_craft_local(self, x: float, y: float) -> List[float]:
        if self._scene is None:
            return [0.0, 0.0, 0.0]
        try:
            origin, direction = self._scene.camera.ray_from_screen(float(x), float(y))
        except Exception:
            return [0.0, 0.0, 0.0]
        # intersect horizontal plane through craft-local y=0 (render y = -com_y)
        com = self._com_local()
        plane_y = 0.0
        denom = float(direction[1])
        if abs(denom) > 1e-6:
            t = (plane_y - float(origin[1])) / denom
            if t > 0.01:
                rx = float(origin[0]) + float(direction[0]) * t
                ry = plane_y
                rz = float(origin[2]) + float(direction[2]) * t
                return [round(rx + com[0], 3), round(ry + com[1], 3), round(rz + com[2], 3)]
        return [round(-com[0], 3), round(-com[1], 3), round(-com[2], 3)]

    # ---- v5 handle hit / drag
    def _neighbor_radius_targets(self, uid: int, end: str) -> List[Tuple[int, str]]:
        """Direct one-hop neighbors sharing *end* of part *uid*: (neighbor_uid, radius_key)."""
        out: List[Tuple[int, str]] = []
        for c in self._connections():
            try:
                pu, cu = int(c.get("parent_uid", -1)), int(c.get("child_uid", -1))
            except (TypeError, ValueError):
                continue
            pn = str(c.get("parent_node") or "top")
            cn = self._child_node_of(c)
            if pu == int(uid) and pn == end:
                out.append((cu, "r_top_m" if cn == "top" else "r_bottom_m"))
            if cu == int(uid) and cn == end:
                out.append((pu, "r_top_m" if pn == "top" else "r_bottom_m"))
        return out

    def _effective_radius_bounds(self, uid: int, ends: Sequence[str], rmin: float, rmax: float) -> Tuple[float, float]:
        """Intersect own radius range with auto-resized direct neighbors so the live preview matches
        the core's atomic commit and never shows geometry that will be rejected on release."""
        lo, hi = float(rmin), float(rmax)
        if not self._auto_resize:
            return lo, hi
        parts = {int(p.get("uid", -1)): p for p in self._analysis_parts()}
        for end in ends:
            for nb_uid, _key in self._neighbor_radius_targets(int(uid), end):
                nb = parts.get(int(nb_uid))
                if nb is None:
                    continue
                sh = (self._catalog_for_part(nb).get("shape") or {})
                nb_lo = _num(sh.get("r_min_m"), lo)
                nb_hi = _num(sh.get("r_max_m"), hi)
                lo = max(lo, float(nb_lo))
                hi = min(hi, float(nb_hi))
        if lo > hi:
            return float(rmin), float(rmax)
        return lo, hi

    def _sync_preview_auto_resize(self, uid: int, ends: Sequence[str], rb: float, rt: float) -> None:
        if not self._auto_resize:
            return
        if self._preview_parts is None:
            self._preview_parts = copy.deepcopy(self._analysis_parts())
        by_uid = {int(p.get("uid", -1)): p for p in self._preview_parts}
        for end in ends:
            target = rt if end == "top" else rb
            for nb_uid, key in self._neighbor_radius_targets(int(uid), end):
                nb = by_uid.get(int(nb_uid))
                if nb is not None:
                    nb[key] = float(target)

    def _hit_v5_handle(self, x: float, y: float) -> Optional[Dict[str, Any]]:
        best = None; best_d = 12.0
        for h in self._v5_handles:
            d = math.hypot(float(h.get("x", 0.0)) - float(x), float(h.get("y", 0.0)) - float(y))
            if d >= 12.0:
                continue
            if best is None or d < best_d - 1e-6:
                best_d = d; best = h
            elif d <= best_d + 2.0:
                # radial/mean ring knobs take priority over length arrows when projected
                # on top of each other, so the full 360° circumference stays grabbable
                h_len = str(h.get("kind", "")).startswith("length_")
                b_len = str(best.get("kind", "")).startswith("length_")
                if b_len and not h_len:
                    best_d = d; best = h
        return best

    def _begin_v5_drag(self, h: Dict[str, Any], x: float, y: float) -> None:
        if h.get("locked"):
            self._toast("该端已连接，长度已锁定", "warning")
            return
        p = self._selected_part()
        if p is None:
            return
        kind = str(h.get("kind") or "")
        uid = int(p.get("uid", -1))
        start_rb = float(p.get("r_bottom_m", 1.0)); start_rt = float(p.get("r_top_m", 1.0)); start_h = float(p.get("height_m", 1.0))
        self._drag = {
            "mode": "handle", "v5": True, "button": "left", "lx": float(x), "ly": float(y),
            "lx0": float(x), "ly0": float(y), "moved": False, "handle": kind, "uid": uid,
            "start_rb": start_rb, "start_rt": start_rt, "start_h": start_h,
            "start_val": start_h if kind.startswith("length_") else ((start_rt + start_rb) * 0.5 if kind == "mean" else (start_rt if kind.endswith("_top") else start_rb)),
        }
        c3 = [float(v) for v in h.get("center3") or [0.0, 0.0, 0.0]]
        if kind.startswith("length_"):
            s_press = self._vertical_axis_s(float(x), float(y), c3) or 0.0
            self._drag.update({"center3": c3, "press_axis_s": float(s_press),
                               "movable": str(h.get("movable") or kind.split("_")[1]),
                               "anchor": "bottom" if kind.endswith("top") else "top",
                               "press_screen": [float(x), float(y)]})
        else:
            plane_y = float(h.get("plane_y", c3[1]))
            hit = self._ray_plane(float(x), float(y), plane_y)
            d3 = h.get("dir3") or [1.0, 0.0, 0.0]
            r0 = float(h.get("radius", 1.0))
            # Grip is canonical to the actual knob under the cursor so pressing the arrow does
            # not jump the radius by the arrow arm length.
            if hit is not None:
                s0 = (hit[0] - c3[0]) * float(d3[0]) + (hit[2] - c3[2]) * float(d3[2])
            else:
                s0 = r0 + 0.30
            self._drag.update({"center3": c3, "plane_y": plane_y, "d0": [float(d3[0]), 0.0, float(d3[2])],
                               "s0": float(s0), "r0": float(r0), "start_handle_screen": [float(x), float(y)],
                               "start_handle_local": float(h.get("x", x))})
        self._drag_handle_kind = kind
        self._drag_handle_point = [round(float(h["x"]), 2), round(float(h["y"]), 2)]
        self._hover_handle_kind = ""; self._hover_handle_point = []
        self.stateChanged.emit()

    def _apply_v5_drag(self, x: float, y: float, *, final: bool) -> None:
        p = self._selected_part()
        if p is None or self._scene is None:
            return
        kind = str(self._drag.get("handle") or "")
        uid = int(p.get("uid", -1))
        cat = self._catalog_for_part(p); sh = cat.get("shape") or {}
        rmin = _num(sh.get("r_min_m"), 0.15) or 0.15; rmax = _num(sh.get("r_max_m"), 5.0) or 5.0
        hmin = _num(sh.get("height_min_m"), 0.3) or 0.3; hmax = _num(sh.get("height_max_m"), 20.0) or 20.0
        start_rb = float(self._drag.get("start_rb", p.get("r_bottom_m", 1.0)))
        start_rt = float(self._drag.get("start_rt", p.get("r_top_m", 1.0)))
        start_h = float(self._drag.get("start_h", p.get("height_m", 1.0)))
        rb, rt, h = start_rb, start_rt, start_h
        ext: Optional[str] = None
        if kind.startswith("length_"):
            c3 = [float(v) for v in self._drag.get("center3") or [0.0, 0.0, 0.0]]
            movable = str(self._drag.get("movable") or kind.split("_")[1])
            anchor = str(self._drag.get("anchor") or ("bottom" if movable == "top" else "top"))
            s_now = self._vertical_axis_s(float(x), float(y), c3)
            if s_now is not None and self._drag.get("press_axis_s") is not None:
                ds = float(s_now) - float(self._drag.get("press_axis_s"))
            else:
                ds = 0.0
            delta_m = ds * (1.0 if movable == "top" else -1.0)
            raw = start_h + delta_m
            h = max(hmin, min(hmax, _quantized_size(raw, start=start_h)))
            if (raw < hmin - 1e-6 or raw > hmax + 1e-6) and not self._drag.get("clamp_notified"):
                self._drag["clamp_notified"] = True
                self._status(f"已到高度范围 [{hmin:.2f}, {hmax:.2f}] m", "warning")
            ext = movable
            if self._preview_parts is None:
                self._preview_parts = copy.deepcopy(self._analysis_parts())
            self._relayout_preview_anchored(uid, anchor, start_h, h)
            pp = next((q for q in self._preview_parts if int(q.get("uid", -1)) == uid), None)
            if pp is None:
                return
            pp["r_bottom_m"], pp["r_top_m"], pp["height_m"] = rb, rt, h
        else:
            plane_y = float(self._drag.get("plane_y", 0.0))
            c3 = [float(v) for v in self._drag.get("center3") or [0.0, plane_y, 0.0]]
            d0 = tuple(float(v) for v in (self._drag.get("d0") or (1.0, 0.0, 0.0)))
            s0 = float(self._drag.get("s0", 0.0)); r0 = float(self._drag.get("r0", 1.0))
            hit = self._ray_plane(float(x), float(y), plane_y)
            if hit is None:
                return
            proj = (hit[0] - c3[0]) * d0[0] + (hit[2] - c3[2]) * d0[2]
            start_val = float(self._drag.get("start_val", r0))
            raw = r0 + proj - s0
            ends = ["top", "bottom"] if kind == "mean" else (["top"] if kind == "radius_top" else ["bottom"])
            rlo, rhi = self._effective_radius_bounds(uid, ends, rmin, rmax)
            target = max(rlo, min(rhi, _quantized_size(raw, start=start_val)))
            # signed projection + clamp: cannot flip through axis or jump
            if (raw < rlo - 1e-6 or raw > rhi + 1e-6) and not self._drag.get("clamp_notified"):
                self._drag["clamp_notified"] = True
                self._status(f"已到半径范围 [{rlo:.2f}, {rhi:.2f}] m，已钳制", "warning")
            if kind == "mean":
                rt = rb = target
            elif kind == "radius_top":
                rt = target
            elif kind == "radius_bottom":
                rb = target
            if self._preview_parts is None:
                self._preview_parts = copy.deepcopy(self._analysis_parts())
            pp = next((q for q in self._preview_parts if int(q.get("uid", -1)) == uid), None)
            if pp is None:
                return
            pp["r_bottom_m"], pp["r_top_m"], pp["height_m"] = rb, rt, h
            # auto-resize: directly attached neighbours follow the drag immediately (live preview)
            self._sync_preview_auto_resize(uid, ends, rb, rt)
        self._drag["lx"] = float(x); self._drag["ly"] = float(y); self._drag["moved"] = True
        self._drag["last_rb"], self._drag["last_rt"], self._drag["last_h"] = rb, rt, h
        # Rebuild left property values + right analysis summary from the preview parts every
        # drag frame (no new core call, no full scene rebuild, no focus grab).
        self._rebuild_preview_metrics()
        self._rebuild_summary()
        self._update_inspector()
        # project handle marker
        if kind.startswith("length_"):
            c3 = self._drag.get("center3") or [0, 0, 0]
            sign = 1.0 if kind.endswith("top") else -1.0
            pp = next((q for q in (self._preview_parts or self._analysis_parts()) if int(q.get("uid", -1)) == uid), None)
            cpos = fr.part_render_position(fr.vec_as_tuple((pp or {}).get("position_local_m")), self._com_local())
            try:
                xy = self._scene.camera.project((cpos[0], cpos[1] + sign * (h * 0.5 + 0.55), cpos[2]))
                if xy is not None:
                    self._drag_handle_point = [round(float(xy[0]), 2), round(float(xy[1]), 2)]
            except Exception:
                pass
        else:
            # radial / mean grip marker rides the projected ring point; signed projection
            # + clamping keeps it on the grabbed side of the axis (never flips).
            c3 = self._drag.get("center3") or [0.0, 0.0, 0.0]
            d0 = self._drag.get("d0") or [1.0, 0.0, 0.0]
            tgt = (rt if kind == "radius_top" else rb) if kind != "mean" else (rt + rb) * 0.5
            try:
                xy = self._scene.camera.project((float(c3[0]) + float(d0[0]) * tgt, float(c3[1]), float(c3[2]) + float(d0[2]) * tgt))
                if xy is not None:
                    self._drag_handle_point = [round(float(xy[0]), 2), round(float(xy[1]), 2)]
            except Exception:
                pass
        # Fast live preview: rebuild only part nodes (no camera/site reload), then refresh handles.
        self._scene.refresh_v4_parts(
            self._render_parts(), self._com_local(),
            selected_uid=self._selected_uid, hovered_uid=self._hover_uid,
        )
        self._push_design_engines()
        self._refresh_overlays()
        if final:
            auto = self._auto_resize
            kw: Dict[str, Any] = {"auto_resize": bool(auto)} if not kind.startswith("length_") else {}
            if kind.startswith("length_") and ext:
                kw["extend_end"] = ext
            self._commit_geometry_drag(uid, rb, rt, h, final=True, **kw)

    # ------------------------------------------------------------------ handles / mouse
    @staticmethod
    def _point_polyline_distance(px: float, py: float, pts: Sequence[Any]) -> Tuple[float, Optional[List[float]]]:
        best_d = 1e18
        best_p: Optional[List[float]] = None
        for i in range(len(pts) - 1):
            a = pts[i]
            b = pts[i + 1]
            if not a or not b or len(a) < 2 or len(b) < 2:
                continue
            x0, y0 = float(a[0]), float(a[1])
            x1, y1 = float(b[0]), float(b[1])
            vx, vy = x1 - x0, y1 - y0
            l2 = vx * vx + vy * vy
            if l2 < 1e-9:
                qx, qy = x0, y0
            else:
                t = max(0.0, min(1.0, ((px - x0) * vx + (py - y0) * vy) / l2))
                qx, qy = x0 + vx * t, y0 + vy * t
            d = math.hypot(px - qx, py - qy)
            if d < best_d:
                best_d = d
                best_p = [qx, qy]
        return best_d, best_p

    def _hit_handle_detail(self, x: float, y: float) -> Optional[Dict[str, Any]]:
        """Hit test the full 360° projected top/bottom ring polylines (distance to the
        nearest segment) plus the free-end height grip.  Locked ends are not hit-testable."""
        cands: List[Dict[str, Any]] = []
        ring_thr = 12.0
        for ring in self._draggable_rings:
            d, pt = self._point_polyline_distance(float(x), float(y), ring.get("points") or [])
            if pt is not None and d <= ring_thr:
                cands.append({"kind": str(ring.get("kind")), "dist": d, "x": pt[0], "y": pt[1], "ring": ring})
        hd = self._height_handle
        if hd is not None:
            d = math.hypot(float(hd.get("x", 0.0)) - float(x), float(hd.get("y", 0.0)) - float(y))
            if d <= 14.0:
                cands.append({"kind": "height", "dist": d, "x": float(hd.get("x", 0.0)), "y": float(hd.get("y", 0.0)), "handle": hd})
        if not cands:
            return None
        return min(cands, key=lambda c: float(c["dist"]))

    def _hit_handle(self, x: float, y: float) -> Optional[str]:
        d = self._hit_handle_detail(x, y)
        return str(d["kind"]) if d is not None else None

    @Slot(float, float)
    def hoverMove(self, x: float, y: float) -> None:
        if self._scene is None or self._drag.get("mode") is not None:
            return
        detail: Optional[Dict[str, Any]] = None
        if float(x) > -9000.0 and float(y) > -9000.0:
            detail = self._hit_handle_detail(float(x), float(y))
        kind = str(detail["kind"]) if detail is not None else ""
        pt = [round(float(detail["x"]), 2), round(float(detail["y"]), 2)] if detail is not None else []
        if kind != self._hover_handle_kind or pt != self._hover_handle_point:
            self._hover_handle_kind = kind
            self._hover_handle_point = pt
            self.stateChanged.emit()

    def _clear_hover(self) -> None:
        if self._hover_handle_kind or self._hover_handle_point:
            self._hover_handle_kind = ""
            self._hover_handle_point = []
            self.stateChanged.emit()

    def _ray_plane(self, x: float, y: float, plane_y: float) -> Optional[Tuple[float, float, float]]:
        if self._scene is None:
            return None
        try:
            origin, direction = self._scene.camera.ray_from_screen(float(x), float(y))
        except Exception:
            return None
        denom = float(direction[1])
        if abs(denom) < 1e-7:
            return None
        t = (float(plane_y) - float(origin[1])) / denom
        if t <= 1e-5:
            return None
        return (float(origin[0]) + float(direction[0]) * t,
                float(plane_y),
                float(origin[2]) + float(direction[2]) * t)

    def _vertical_axis_s(self, x: float, y: float, center3: Sequence[float]) -> Optional[float]:
        """Signed offset (metres along render +Y) of the closest point between the mouse
        ray and the vertical axis through ``center3``.  Exact ray/line projection — not a
        pixel-scale heuristic."""
        if self._scene is None:
            return None
        try:
            origin, direction = self._scene.camera.ray_from_screen(float(x), float(y))
        except Exception:
            return None
        d = (float(direction[0]), float(direction[1]), float(direction[2]))
        w = (float(center3[0]) - float(origin[0]), float(center3[1]) - float(origin[1]), float(center3[2]) - float(origin[2]))
        c = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
        if c < 1e-12:
            return None
        b = d[1]  # axis (0,1,0)·D
        denom = c - b * b
        if abs(denom) < 1e-7 * c:
            return None
        d_dot_w = w[1]
        e = d[0] * w[0] + d[1] * w[1] + d[2] * w[2]
        return (b * e - d_dot_w * c) / denom

    def cancelDrag(self, rebuild: bool = True) -> None:
        """Cancel an in-flight handle drag (Esc / focus loss / page switch) and restore core state."""
        had = self._drag.get("mode") == "handle"
        self._drag = {
            "mode": None, "button": "", "lx": 0.0, "ly": 0.0, "moved": False,
            "handle": "", "start_val": 0.0, "start_handle_local": None,
            "last_commit": 0.0, "axis_scale": None, "uid": -1,
        }
        self._drag_handle_kind = ""
        self._drag_handle_point = []
        if had:
            self._preview_parts = None
            self._preview_com = None
            if rebuild and self._scene is not None and self._analysis_parts():
                self._rebuild_scene(preserve_camera=True)
                self._rebuild_summary()
                self._update_inspector()
                self._refresh_overlays()
            self._status("已取消拖动，恢复核心几何", "info")
            self.stateChanged.emit()

    @Slot(float, float, str)
    def mousePress(self, x: float, y: float, button: str = "left") -> None:
        if self._scene is None:
            return
        self._drag = {
            "mode": None, "button": button, "lx": float(x), "ly": float(y),
            "lx0": float(x), "press_y": float(y), "press_x": float(x), "moved": False,
            "handle": "", "start_val": 0.0, "start_handle_local": None,
            "last_commit": 0.0, "axis_scale": None, "uid": -1,
        }
        if button == "left":
            h5 = self._hit_v5_handle(float(x), float(y)) if self._show_handles else None
            if h5 is not None:
                self._begin_v5_drag(h5, float(x), float(y))
                return
            # Legacy 360° ring/height hit testing is retired: a click on the part silhouette or
            # near a screen edge must select/orbit, never silently start a shape edit.
            # click near node marker selects node (or completes pending move)
            best_m = None
            best_d = 20.0
            for m in self._markers:
                if m.get("occupied"):
                    continue
                d = math.hypot(float(m.get("x", 0)) - float(x), float(m.get("y", 0)) - float(y))
                if d < best_d:
                    best_d = d
                    best_m = m
            if best_m is not None:
                self.selectNode(int(best_m["uid"]), str(best_m["node"]))
                return
            uid = self._scene.pick(float(x), float(y))
            if uid is not None:
                self.selectPart(int(uid))
                if self._move_mode or True:
                    # v5: left-button drag on a part begins move (camera orbit remains on right button)
                    self._drag["mode"] = "part_press"
                    self._drag["uid"] = int(uid)
            else:
                self.clearSelection()
            return
        if button == "right":
            self._drag["mode"] = "orbit"
            return
        if button == "middle":
            self._drag["mode"] = "pan"
            return

    @Slot(float, float)
    def mouseMove(self, x: float, y: float) -> None:
        if self._scene is None:
            return
        mode = self._drag.get("mode")
        if mode is None:
            return
        dx = float(x) - float(self._drag.get("lx", x))
        dy = float(y) - float(self._drag.get("ly", y))
        if abs(dx) + abs(dy) > 0.01:
            self._drag["moved"] = True
        if mode == "orbit":
            # Camera orbit is only allowed when NO handle drag is active; handle drag keeps camera fixed.
            self._scene.orbit(-dx, -dy)
            self._drag["lx"] = float(x)
            self._drag["ly"] = float(y)
            self._refresh_overlays()
            self.hoverMove(float(x), float(y))
        elif mode == "pan":
            self._scene.pan(dx, dy)
            self._drag["lx"] = float(x)
            self._drag["ly"] = float(y)
            self._refresh_overlays()
        elif mode == "handle":
            if self._drag.get("v5"):
                self._apply_v5_drag(float(x), float(y), final=False)
            else:
                self._apply_handle_drag(float(x), float(y), final=False)
        elif mode == "part_press":
            if abs(float(x) - float(self._drag.get("lx0", x))) + abs(float(y) - float(self._drag.get("ly0", y))) > 3.0:
                self._begin_part_drag(float(x), float(y))
        elif mode == "part":
            self._apply_part_drag(float(x), float(y))

    def _apply_handle_drag(self, x: float, y: float, *, final: bool) -> None:
        p = self._selected_part()
        if p is None or self._scene is None or self._drag.get("mode") != "handle":
            return
        kind = str(self._drag.get("handle") or "")
        uid = int(p.get("uid", -1))
        locks = self._part_node_locks(p)
        if (kind == "top" and (locks["top"] or locks["geometry"])) or \
           (kind == "bottom" and (locks["bottom"] or locks["geometry"])) or \
           (kind == "height" and (locks["height"] or locks["geometry"])):
            self.cancelDrag(rebuild=True)
            return
        cat = self._catalog_for_part(p)
        sh = cat.get("shape") or {}
        rmin = _num(sh.get("r_min_m"), 0.15) or 0.15
        rmax = _num(sh.get("r_max_m"), 5.0) or 5.0
        hmin = _num(sh.get("height_min_m"), 0.3) or 0.3
        hmax = _num(sh.get("height_max_m"), 20.0) or 20.0
        start_rb = float(self._drag.get("start_rb", p.get("r_bottom_m", 1.0)))
        start_rt = float(self._drag.get("start_rt", p.get("r_top_m", 1.0)))
        start_h = float(self._drag.get("start_h", p.get("height_m", 1.0)))
        rb, rt, h = start_rb, start_rt, start_h
        if self._preview_parts is None:
            self._preview_parts = copy.deepcopy(self._analysis_parts())
        pp = next((q for q in self._preview_parts if int(q.get("uid", -1)) == uid), None)
        if pp is None:
            return
        marker_screen: Optional[List[float]] = None
        if kind in ("top", "bottom"):
            plane_y = float(self._drag.get("plane_y", 0.0))
            c3 = [float(v) for v in self._drag.get("center3") or [0.0, plane_y, 0.0]]
            d0 = tuple(float(v) for v in (self._drag.get("d0") or (1.0, 0.0, 0.0)))
            s0 = float(self._drag.get("s0", 0.0))
            r0 = float(self._drag.get("r0", 1.0))
            hit = self._ray_plane(float(x), float(y), plane_y)
            if hit is None:
                return
            # Signed radial projection onto the pressed radial direction d0 (never hypot / unsigned).
            proj = (hit[0] - c3[0]) * d0[0] + (hit[1] - c3[1]) * d0[1] + (hit[2] - c3[2]) * d0[2]
            r_raw = r0 + proj - s0
            clamped = max(rmin, min(rmax, r_raw))
            if kind == "top":
                rt = clamped
            else:
                rb = clamped
            if (r_raw < rmin - 1e-6 or r_raw > rmax + 1e-6) and not self._drag.get("radius_clamped_notified"):
                self._drag["radius_clamped_notified"] = True
                msg = f"已到半径范围 [{rmin:.2f}, {rmax:.2f}] m"
                self._toast(msg, "warning")
                self._status(msg, "warning")
            marker_w = (c3[0] + d0[0] * clamped, plane_y, c3[2] + d0[2] * clamped)
            try:
                mxy = self._scene.camera.project(marker_w)
                if mxy is not None:
                    marker_screen = [round(float(mxy[0]), 2), round(float(mxy[1]), 2)]
            except Exception:
                marker_screen = None
        elif kind == "height":
            c3 = [float(v) for v in self._drag.get("center3") or [0.0, 0.0, 0.0]]
            movable = str(self._drag.get("movable") or "top")
            movable_sign = float(self._drag.get("movable_sign", 1.0 if movable == "top" else -1.0))
            anchor = str(self._drag.get("anchor") or ("bottom" if movable == "top" else "top"))
            s_now = self._vertical_axis_s(float(x), float(y), c3)
            if s_now is not None and self._drag.get("press_axis_s") is not None:
                delta_s = float(s_now) - float(self._drag.get("press_axis_s"))
            else:
                # degenerate ray/axis parallel fallback: still signed along the movable end
                try:
                    p0 = self._scene.camera.project((c3[0], c3[1], c3[2]))
                    p1 = self._scene.camera.project((c3[0], c3[1] + 1.0, c3[2]))
                    if p0 is not None and p1 is not None and abs(p1[1] - p0[1]) > 1e-3:
                        meters_per_px = 1.0 / abs(p1[1] - p0[1])
                        press_y = float(self._drag.get("press_screen", [x, y])[1])
                        delta_s = (press_y - float(y)) * meters_per_px
                    else:
                        delta_s = 0.0
                except Exception:
                    delta_s = 0.0
            delta_m = delta_s * (1.0 if movable == "top" else -1.0)
            new_h_raw = start_h + delta_m
            new_h = max(hmin, min(hmax, new_h_raw))
            if abs(new_h_raw - new_h) > 1e-6 and not self._drag.get("height_clamped_notified"):
                self._drag["height_clamped_notified"] = True
                msg = f"已到高度范围 [{hmin:.2f}, {hmax:.2f}] m"
                self._toast(msg, "warning")
                self._status(msg, "warning")
            h = new_h
            self._relayout_preview_anchored(uid, anchor, start_h, new_h)
            pp_pos = fr.vec_as_tuple(pp.get("position_local_m"))
            pp_cpos = fr.part_render_position(pp_pos, self._com_local())
            knob = (pp_cpos[0], pp_cpos[1] + movable_sign * (new_h * 0.5 + 0.42), pp_cpos[2])
            try:
                kxy = self._scene.camera.project(knob)
                if kxy is not None:
                    marker_screen = [round(float(kxy[0]), 2), round(float(kxy[1]), 2)]
            except Exception:
                marker_screen = None
        else:
            return
        pp["r_bottom_m"], pp["r_top_m"], pp["height_m"] = rb, rt, h
        if marker_screen is not None:
            self._drag_handle_point = marker_screen
        self._drag["lx"] = float(x)
        self._drag["ly"] = float(y)
        self._drag["moved"] = True
        self._rebuild_scene(preserve_camera=True)
        self._refresh_overlays()
        if final:
            # legacy ring/height grip: pass the anchored end explicitly (core contract v5)
            anchor_g = str(self._drag.get("anchor") or "")
            ext_g = "top" if anchor_g == "bottom" else ("bottom" if anchor_g == "top" else None)
            self._commit_geometry_drag(uid, rb, rt, h, final=True, extend_end=ext_g)

    def _commit_geometry_drag(self, uid: int, rb: float, rt: float, h: float, *, final: bool,
                              extend_end: Optional[str] = None, auto_resize: Optional[bool] = None) -> None:
        if not self._service_ready or self.client is None:
            self._preview_parts = None
            self._preview_com = None
            self._toast("核心编辑服务未就绪，已恢复", "error")
            self._rebuild_scene(preserve_camera=True)
            self._rebuild_summary()
            self._update_inspector()
            self._refresh_overlays()
            return
        try:
            kw: Dict[str, Any] = {}
            if extend_end in ("top", "bottom"):
                kw["extend_end"] = extend_end
            if auto_resize is not None:
                kw["auto_resize"] = bool(auto_resize)
            resp = self.client.set_geometry(int(uid), r_bottom_m=round(rb, 4), r_top_m=round(rt, 4), height_m=round(h, 4), **kw)
        except Exception as exc:
            # Core rejected: immediately roll back preview and show the exact error.
            self._preview_parts = None
            self._preview_com = None
            msg = cp.friendly_v4(exc)
            self._toast(msg, "error")
            self._status(msg, "error")
            self._rebuild_scene(preserve_camera=True)
            self._rebuild_summary()
            self._update_inspector()
            self._refresh_overlays()
            return
        self._dirty = True
        self._absorb(resp)
        self._status("几何已由核心重算（质量/质心/校验已更新）", "success")
        self._update_inspector()
        self._refresh_overlays()

    @Slot(float, float, str)
    def mouseRelease(self, x: float, y: float, button: str = "left") -> None:
        mode = self._drag.get("mode")
        if mode == "handle":
            if self._drag.get("v5"):
                self._apply_v5_drag(float(x), float(y), final=True)
            else:
                self._apply_handle_drag(float(x), float(y), final=True)
            self._drag["mode"] = None
            self._drag_handle_kind = ""
            self._drag_handle_point = []
            self.hoverMove(float(x), float(y))
            self.stateChanged.emit()
        elif mode == "part":
            self._finish_part_drag(float(x), float(y))
        else:
            self._drag["mode"] = None
            if mode in ("orbit", "pan"):
                self.hoverMove(float(x), float(y))

    @Slot(float, float, float)
    def mouseWheel(self, x: float, y: float, steps: float = 0.0) -> None:
        if self._scene is not None:
            self._scene.zoom(float(steps))
            self._refresh_overlays()

    @Slot(float, float)
    def mouseDoubleClick(self, x: float, y: float) -> None:
        if self._scene is not None:
            self._scene.reset_view(snap=False)
            self._refresh_overlays()

    def _relayout_preview(self) -> None:
        if self._preview_parts is None:
            return
        parts = self._preview_parts
        root_uid = int((self._craft or {}).get("root_uid", 0))
        by_uid = {int(p.get("uid", -1)): p for p in parts}
        children: Dict[int, List[Dict[str, Any]]] = {}
        for c in self._connections():
            children.setdefault(int(c.get("parent_uid", -1)), []).append(c)
        for p in parts:
            p["position_local_m"] = [0.0, 0.0, 0.0]
        root = by_uid.get(root_uid)
        if root is None:
            return
        stack = [root_uid]
        seen = set()
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            par = by_uid.get(u)
            if par is None:
                continue
            for c in children.get(u, []):
                ch = by_uid.get(int(c.get("child_uid", -1)))
                if ch is None:
                    continue
                node = str(c.get("parent_node") or "top")
                pp = fr.vec_as_tuple(par.get("position_local_m"))
                hpar = float(par.get("height_m", 0.0))
                ny = 1.0 if node == "top" else -1.0
                node_y = pp[1] + ny * hpar * 0.5
                hc = float(ch.get("height_m", 0.0))
                ch["position_local_m"] = [pp[0], node_y + ny * hc * 0.5, pp[2]]
                stack.append(int(ch.get("uid", -1)))

    def _relayout_preview_anchored(self, uid: int, anchor: str, old_h: float, new_h: float) -> None:
        """Preview layout for a height stretch with one fixed end.

        anchor == "bottom": bottom plane fixed, top/movable end moves +delta (centre +delta/2)
        anchor == "top":    top plane fixed, bottom/movable end moves -delta (centre -delta/2)
        Descendants attached to the movable end follow; descendants on the occupied end and
        the model's other end remain fixed.
        """
        if self._preview_parts is None:
            return
        delta = float(new_h) - float(old_h)
        orig_by_uid = {int(q.get("uid", -1)): q for q in self._analysis_parts()}
        parts = self._preview_parts
        by_uid = {int(q.get("uid", -1)): q for q in parts}
        if uid not in by_uid or uid not in orig_by_uid:
            return
        # reset all preview parts to last core positions first
        for u, pp in by_uid.items():
            oq = orig_by_uid.get(u)
            if oq is not None:
                pp["position_local_m"] = list(fr.vec_as_tuple(oq.get("position_local_m")))
        root = by_uid[uid]
        opos = fr.vec_as_tuple(orig_by_uid[uid].get("position_local_m"))
        if anchor == "bottom":
            shift_sel = +0.5 * delta
            movable = "top"
            child_shift = +delta
        else:
            shift_sel = -0.5 * delta
            movable = "bottom"
            child_shift = -delta
        root["position_local_m"] = [opos[0], opos[1] + shift_sel, opos[2]]
        # collect descendants attached through the movable end node (BFS)
        conns = self._connections()
        stack: List[Tuple[int, str]] = []
        for c in conns:
            if int(c.get("parent_uid", -1)) == uid and str(c.get("parent_node")) == movable:
                stack.append((int(c.get("child_uid", -1)), movable))
        seen = set()
        while stack:
            cu, node = stack.pop()
            cu = int(cu)
            if cu in seen or cu not in by_uid or cu not in orig_by_uid:
                continue
            seen.add(cu)
            cp = by_uid[cu]
            co = fr.vec_as_tuple(orig_by_uid[cu].get("position_local_m"))
            cp["position_local_m"] = [co[0], co[1] + child_shift, co[2]]
            for c in conns:
                if int(c.get("parent_uid", -1)) == cu:
                    stack.append((int(c.get("child_uid", -1)), str(c.get("parent_node"))))

    # ------------------------------------------------------------------ keyboard / inspector
    @Slot(str)
    def toggleGroup(self, group: str) -> None:
        self._group_open[str(group)] = not bool(self._group_open.get(str(group), True))
        self._update_inspector()
        self.stateChanged.emit()

    @Slot(str)
    def toggleAdvanced(self, group: str) -> None:
        self._advanced_open[str(group)] = not bool(self._advanced_open.get(str(group), False))
        self._update_inspector()
        self.stateChanged.emit()

    @Slot(int, int)
    def stageAddAction(self, stage: int, action_type_idx: int = 0) -> None:
        i = int(stage)
        if 0 <= i < len(self._stage_draft):
            self._stage_draft[i].setdefault("actions", []).append({"type": "ignite_engines" if int(action_type_idx) == 0 else "shutdown_engines", "label": "", "parts": []})
            self._stage_dirty = True
            self._rebuild_stages_model()
            self.stateChanged.emit()

    @Slot(int, int)
    def stageRemoveAction(self, stage: int, action: int) -> None:
        i, j = int(stage), int(action)
        if 0 <= i < len(self._stage_draft) and 0 <= j < len(self._stage_draft[i].get("actions", [])):
            del self._stage_draft[i]["actions"][j]
            self._stage_dirty = True
            self._rebuild_stages_model()
            self.stateChanged.emit()

    @Slot(int, int)
    def stageToggleActionType(self, stage: int, action: int) -> None:
        i, j = int(stage), int(action)
        if 0 <= i < len(self._stage_draft) and 0 <= j < len(self._stage_draft[i].get("actions", [])):
            a = self._stage_draft[i]["actions"][j]
            a["type"] = "shutdown_engines" if a.get("type") == "ignite_engines" else "ignite_engines"
            a["label"] = "点火发动机" if a["type"] == "ignite_engines" else "关闭发动机"
            self._stage_dirty = True
            self._rebuild_stages_model()
            self.stateChanged.emit()

    @Slot(int, int, int)
    def stageToggleEngine(self, stage: int, action: int, uid: int) -> None:
        i, j = int(stage), int(action)
        engines = [int(p.get("uid", -1)) for p in self._analysis_parts() if str(p.get("kind")) == "engine"]
        if not (0 <= i < len(self._stage_draft) and 0 <= j < len(self._stage_draft[i].get("actions", []))):
            return
        a = self._stage_draft[i]["actions"][j]
        parts = list(a.get("parts") or [])
        if not parts:
            parts = list(engines)
        if int(uid) in parts:
            parts = [x for x in parts if int(x) != int(uid)]
        else:
            parts.append(int(uid))
        parts = sorted(set(int(x) for x in parts))
        if parts == sorted(engines):
            parts = []
        a["parts"] = parts
        self._stage_dirty = True
        self._rebuild_stages_model()
        self.stateChanged.emit()

    @Slot()
    def stageCommit(self) -> None:
        if not self._stage_dirty:
            return
        plan = copy.deepcopy(self._stage_draft)
        r = self._run(self.client.set_stage_plan, "分级计划已提交核心", plan)
        if r:
            self._rebuild_scene(preserve_camera=True)
            self._update_inspector()
            self._refresh_overlays()

    @Slot()
    def stageDiscard(self) -> None:
        self._clone_stage_draft_from_core()
        self._rebuild_stages_model()
        self.stateChanged.emit()

    @Slot(str)
    def setInputEditing(self, editing: bool) -> None:
        self._input_editing = bool(editing)
        if self._input_editing and self._drag.get("mode") == "handle":
            self.cancelDrag(rebuild=True)
        if self._input_editing:
            self._clear_hover()

    def handleKeyPress(self, key: int, modifiers: Any = 0, auto_repeat: bool = False) -> bool:
        if self._input_editing:
            return False
        try:
            mods_i = int(modifiers or 0)
        except Exception:
            try:
                mods_i = int(getattr(modifiers, "value", 0) or 0)
            except Exception:
                mods_i = 0
        ctrl = bool(mods_i & int(Qt.KeyboardModifier.ControlModifier.value))
        shift = bool(mods_i & int(Qt.KeyboardModifier.ShiftModifier.value))
        K = Qt.Key
        if ctrl and key == int(K.Key_Z.value):
            if auto_repeat:
                return True
            (self.redo if shift else self.undo)()
            return True
        if ctrl and key == int(K.Key_Y.value):
            if not auto_repeat:
                self.redo()
            return True
        if ctrl and key == int(K.Key_S.value):
            if not auto_repeat:
                self.save()
            return True
        if ctrl and key == int(K.Key_T.value):
            if not auto_repeat:
                self.trialFlight()
            return True
        if auto_repeat:
            return key in (int(K.Key_Delete.value), int(K.Key_Tab.value), int(K.Key_F.value))
        if key == int(K.Key_Tab.value):
            if self.shell is not None:
                self.shell.togglePanels()
            return True
        if key == int(K.Key_F.value):
            if self._scene is not None:
                if self._selected_uid >= 0:
                    self._scene.focus_part(self._selected_uid)
                else:
                    self._scene.reset_view(snap=False)
                self._refresh_overlays()
            return True
        if key == int(K.Key_Delete.value) or key == int(K.Key_Backspace.value):
            self.removeSelected()
            return True
        if key == int(K.Key_Escape.value):
            if self._drag.get("mode") == "handle":
                self.cancelDrag(rebuild=True)
                return True
            if self._confirm_open:
                self.confirmCancel()
            elif self._ghost_active or self._pending_move:
                self._ghost_active = False
                self._pending_move = False
                self._refresh_overlays()
            elif self._help_open or self._settings_open:
                self._help_open = False
                self._settings_open = False
                self.stateChanged.emit()
            return True
        if key == int(K.Key_F1.value):
            self.toggleHelp()
            return True
        return False

    # ------------------------------------------------------------------ save / flight / panels
    @Slot()
    def toggleHelp(self) -> None:
        self._help_open = not self._help_open
        self._settings_open = False
        self.stateChanged.emit()

    @Slot()
    def toggleSettings(self) -> None:
        self._settings_open = not self._settings_open
        self._help_open = False
        self.stateChanged.emit()

    @Slot()
    def togglePanels(self) -> None:
        self._panels_visible = not self._panels_visible
        self.stateChanged.emit()

    @Slot()
    def closeOverlays(self) -> None:
        self._help_open = False
        self._settings_open = False
        self.stateChanged.emit()

    def _default_save_path(self) -> Path:
        raw = str((self._craft or {}).get("name") or "my_craft").strip() or "my_craft"
        safe = "".join(ch if (ch.isalnum() or ch in ("-", "_", " ")) else "_" for ch in raw)[:48].strip() or "my_craft"
        return _default_save_dir() / f"{safe}.pcwcraft.json"

    @Slot()
    def save(self) -> None:
        if not self._service_ready or self.client is None:
            self._toast("核心编辑服务未就绪，无法保存", "error")
            return
        writable = self._saved_path if (self._saved_path and not _is_fixture_path(self._saved_path)) else None
        target = Path(writable) if writable else self._default_save_path()
        try:
            if writable:
                resp = self.client.save()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                resp = self.client.save_as(str(target))
        except Exception as exc:
            msg = cp.friendly_v4(exc)
            self._toast(msg, "error")
            self._status(msg, "error")
            self.stateChanged.emit()
            return
        saved = str((resp or {}).get("path") or getattr(self.client, "saved_path", None) or target)
        self._saved_path = saved
        self._dirty = False
        self._status(f"已保存：{saved}", "success")
        self._toast(f"已保存到 {saved}", "success")
        self._update_inspector()
        self.stateChanged.emit()

    @Slot(str)
    def saveAs(self, path: str) -> None:
        if not self._service_ready or self.client is None:
            self._toast("核心编辑服务未就绪，无法保存", "error")
            return
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        if p.suffix.lower() != ".json":
            p = p.with_name(p.name + ".pcwcraft.json")
        if _is_fixture_path(p):
            self._toast("仓库 fixtures 目录是只读示例，请保存到文档或项目其他位置", "error")
            self._status("仓库示例目录只读 · 请另选保存位置", "error")
            self.stateChanged.emit()
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            resp = self.client.save_as(str(p))
        except Exception as exc:
            msg = cp.friendly_v4(exc)
            self._toast(msg, "error")
            self._status(msg, "error")
            self.stateChanged.emit()
            return
        self._saved_path = str((resp or {}).get("path") or getattr(self.client, "saved_path", None) or p)
        self._dirty = False
        self._status(f"已另存为：{self._saved_path}", "success")
        self._toast(f"已另存为 {self._saved_path}", "success")
        self.stateChanged.emit()

    @Slot()
    def saveAsDialog(self) -> None:
        try:
            from PySide6.QtWidgets import QFileDialog
            cur = Path(self._saved_path) if (self._saved_path and not _is_fixture_path(self._saved_path)) else self._default_save_path()
            cur.parent.mkdir(parents=True, exist_ok=True)
            picked, _ = QFileDialog.getSaveFileName(
                None, "另存为载具", str(cur), "PCW 载具 (*.pcwcraft.json);;所有文件 (*)",
            )
        except Exception as exc:
            self._toast(f"无法打开保存对话框：{exc}", "error")
            return
        if picked:
            self.saveAs(picked)

    @Slot()
    def openSaveFolder(self) -> None:
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            if self._saved_path and not _is_fixture_path(self._saved_path):
                folder = Path(self._saved_path).parent
            else:
                folder = _default_save_dir()
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except Exception as exc:
            self._toast(f"无法打开保存文件夹：{exc}", "error")

    @Slot()
    def trialFlight(self) -> None:
        if not self._service_ready or self.client is None:
            self._toast("核心编辑服务未就绪，无法试飞", "error")
            return
        # save first (never launch a second window)
        writable = self._saved_path if (self._saved_path and not _is_fixture_path(self._saved_path)) else None
        if writable:
            try:
                self.client.save()
                self._dirty = False
            except Exception as exc:
                self._toast(cp.friendly_v4(exc), "error")
                return
            path = self._saved_path
        else:
            target = self._default_save_path()
            path = str(target)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                resp = self.client.save_as(path)
                self._saved_path = str((resp or {}).get("path") or getattr(self.client, "saved_path", path))
                self._dirty = False
            except Exception as exc:
                self._toast(cp.friendly_v4(exc), "error")
                return
        if self.shell is not None:
            self.shell.launch_flight(self._saved_path, from_design=True)

    @Slot(int, int)
    def onPageResized(self, w: int, h: int) -> None:
        self._width, self._height = max(320, int(w)), max(240, int(h))
        if self._scene is not None:
            self._scene.resize(self._width, self._height)
            self._refresh_overlays()

    # ------------------------------------------------------------------ timer
    def _on_tick(self) -> None:
        if self._scene is None:
            return
        try:
            moved = self._scene.tick(1.0 / 60.0)
        except Exception:
            moved = False
        if moved or self._handles or self._markers:
            # camera smoothing only changes overlays while moving; avoid idle churn
            if moved:
                self._refresh_overlays()

    # ---- v5 part drag & assembly helpers ----------------------------------
    def _subtree_uids(self, uid: int) -> List[int]:
        conns = self._connections()
        out = [int(uid)]; stack = [int(uid)]
        while stack:
            cur = stack.pop()
            for c in conns:
                if int(c.get("parent_uid", -1)) == cur:
                    cu = int(c.get("child_uid", -1))
                    if cu not in out:
                        out.append(cu); stack.append(cu)
        return out

    def _begin_part_drag(self, x: float, y: float) -> None:
        uid = int(self._drag.get("uid", self._selected_uid))
        p = next((q for q in self._analysis_parts() if int(q.get("uid", -1)) == uid), None)
        if p is None or self._scene is None:
            self._drag["mode"] = None; return
        prim = int((self._analysis or {}).get("primary_uid", (self._craft or {}).get("primary_uid", 0)) or 0)
        if uid == prim:
            self._toast("主指令舱不能拖动为自由零件（可拖动它的子件）", "info")
            self._drag["mode"] = None
            return
        try:
            pose = self._scene.camera.pose()
            origin, direction = self._scene.camera.ray_from_screen(float(x), float(y))
        except Exception:
            self._drag["mode"] = None; return
        pos = fr.vec_as_tuple(p.get("position_local_m"))
        com = self._com_local()
        ren = fr.part_render_position(pos, com)
        n = pose.forward
        denom = float(direction[0]) * n[0] + float(direction[1]) * n[1] + float(direction[2]) * n[2]
        if abs(denom) < 1e-6:
            self._drag["mode"] = None; return
        w = (ren[0] - origin[0], ren[1] - origin[1], ren[2] - origin[2])
        t = (w[0] * n[0] + w[1] * n[1] + w[2] * n[2]) / denom
        hit = [origin[i] + direction[i] * t for i in range(3)]
        self._preview_parts = copy.deepcopy(self._analysis_parts())
        orig_by_uid = {int(q.get("uid", -1)): q for q in self._analysis_parts()}
        subtree = self._subtree_uids(uid)
        orig_pos = {u: list(fr.vec_as_tuple(orig_by_uid[u].get("position_local_m"))) for u in subtree if u in orig_by_uid}
        self._drag.update({
            "mode": "part", "uid": uid, "hit0": hit, "plane_n": list(n),
            "subtree": subtree, "orig_pos": orig_pos, "start_local": list(pos),
            "last_local": [float(pos[0]), float(pos[1]), float(pos[2])], "moved": False,
        })
        self._part_snap = None
        self._ghost_xy = [round(float(x), 2), round(float(y), 2)]
        self._refresh_overlays()

    def _apply_part_drag(self, x: float, y: float) -> None:
        if self._scene is None or self._preview_parts is None:
            return
        try:
            origin, direction = self._scene.camera.ray_from_screen(float(x), float(y))
        except Exception:
            return
        hit0 = self._drag.get("hit0") or [0.0, 0.0, 0.0]
        n = self._drag.get("plane_n") or [0.0, 0.0, 1.0]
        denom = float(direction[0]) * n[0] + float(direction[1]) * n[1] + float(direction[2]) * n[2]
        if abs(denom) < 1e-6:
            return
        w = (hit0[0] - origin[0], hit0[1] - origin[1], hit0[2] - origin[2])
        t = (w[0] * n[0] + w[1] * n[1] + w[2] * n[2]) / denom
        hit = [origin[i] + direction[i] * t for i in range(3)]
        delta = [hit[i] - hit0[i] for i in range(3)]
        orig_pos = self._drag.get("orig_pos") or {}
        by_uid = {int(q.get("uid", -1)): q for q in self._preview_parts}
        for u, op in orig_pos.items():
            pp = by_uid.get(int(u))
            if pp is not None:
                pp["position_local_m"] = [round(op[0] + delta[0], 4), round(op[1] + delta[1], 4), round(op[2] + delta[2], 4)]
        start = self._drag.get("start_local") or [0.0, 0.0, 0.0]
        self._drag["last_local"] = [round(start[0] + delta[0], 4), round(start[1] + delta[1], 4), round(start[2] + delta[2], 4)]
        self._drag["moved"] = True
        self._ghost_xy = [round(float(x), 2), round(float(y), 2)]
        self._ghost_local = list(self._drag["last_local"])
        self._rebuild_scene(preserve_camera=True)
        # snap detection against compatible free nodes (24 px, screen-space)
        best = None; best_d = 26.0
        subtree = set(int(u) for u in self._drag.get("subtree") or [])
        for m in self._markers:
            if int(m.get("uid", -1)) in subtree:
                continue
            if m.get("occupied"):
                continue
            d = math.hypot(float(m.get("x", 0.0)) - float(x), float(m.get("y", 0.0)) - float(y))
            if d < best_d:
                best_d = d; best = (int(m["uid"]), str(m["node"]))
        self._part_snap = best
        self._ghost_xy = [round(float(x), 2), round(float(y), 2)]
        self.stateChanged.emit()

    def _finish_part_drag(self, x: float, y: float) -> None:
        moved = bool(self._drag.get("moved"))
        uid = int(self._drag.get("uid", -1))
        snap = self._part_snap
        local = list(self._drag.get("last_local") or [0.0, 0.0, 0.0])
        self._part_snap = None
        self._ghost_local = None
        self._drag["mode"] = None
        if not moved:
            self._preview_parts = None
            self._preview_com = None
            self._refresh_overlays(); return
        # Drop on top-right trash region -> delete
        if float(x) >= float(self._width) - 110.0 and float(y) <= 110.0:
            self._preview_parts = None
            self._preview_com = None
            self.trashDrop(uid)
            return
        if self._service_ready and self.client is not None:
            if snap is not None:
                r = self._run(self.client.move_part, "已吸附到节点（核心返回）", uid, {"uid": snap[0], "node": snap[1]})
            else:
                r = self._run(self.client.move_part, "已移动为自由零件/集合体（核心返回）", uid, None, local)
            if r:
                self._selected_uid = uid
                self._update_inspector()
        self._refresh_overlays()
