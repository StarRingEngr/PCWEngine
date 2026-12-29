"""DesignController v3 — view-model for the vehicle designer (``py -m pcw_ui.design [craft]``).

The designer is a **separate application** from the flight app:

* it never instantiates ``EngineDriver``, never runs a simulation loop and never consumes the
  real-time event stream;
* every edit (open / add / move / remove / set_property / set_stage_plan / undo / redo / save)
  goes through :class:`pcw_ui.design.craft_client.CraftServeClient` → core ``craft-serve``;
  the UI renders exactly the ``craft`` / ``analysis`` / ``validation`` payload the core returns
  and never edits JSON or computes mass / thrust / TWR / Δv / stages;
* JNO import is delegated to the ``tools.pcwformats`` CLI;
* when the service is unavailable the designer states “核心编辑服务未就绪” and disables every
  mutation control (no fake read-only-as-editable panels);
* “试飞” first saves (fixture / unsaved vehicles are saved to the user config dir, never over
  the repo fixture) and then launches ``py -m pcw_ui.flight <saved path>`` as a child process.
"""

from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Qt, Signal, Slot

from ..assets import part_geometry as pg
from ..model import visual
from ..model.catalog import PartCatalog
from ..model.package import CraftDocument, CraftPackage, PackageError, default_package_path
from ..render import coordinates as co
from ..render import qt_scene as qts
from ..render import scene_builder as scene_b
from ..ui.input_map import InputMap, InputState, UiSettings, token_from_qt_key
from ..ui.layout_store import LayoutBridge, LayoutStore
from . import craft_client as cc
from .craft_client import CraftServeClient, CraftServeError, fetch_catalog, locate_headless, run_pcwformats_import

SCHEMA_GROUP_ORDER = ["基础", "结构", "推进", "气动", "高级"]
# Only actions the v3 core implements and executes (crates/pcw-core/src/stage.rs) — no fake
# actions such as `jettison` (accepted by the core validator but skipped at runtime).
STAGE_ACTION_TYPES: List[Tuple[str, str]] = [
    ("ignite_engines", "点火发动机"),
    ("shutdown_engines", "关闭发动机"),
    ("deploy_parachute", "展开降落伞"),
]
STAGE_ACTION_NOTE = "核心实现的动作：ignite_engines / shutdown_engines / deploy_parachute；parts 为空表示不指定零件"
CATEGORY_LABELS: Dict[str, str] = {
    "command": "指令舱",
    "fuel": "燃料箱",
    "engine": "发动机",
    "parachute": "降落伞",
    "structure": "结构",
    "crew": "乘员",
    "power": "电源",
    "aero": "气动",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _user_config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else (Path.home() / ".config")) / "pcwengine"


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    return None


def _fmt_num(v: Any, decimals: int = 1) -> str:
    f = _num(v)
    return "—" if f is None else f"{f:,.{decimals}f}"


def _fmt_kg(v: Any) -> str:
    f = _num(v)
    if f is None:
        return "—"
    return f"{f:,.0f}" if abs(f) >= 100.0 else f"{f:,.1f}"


def _fmt_force(v: Any) -> str:
    f = _num(v)
    if f is None:
        return "—"
    if abs(f) >= 1000.0:
        return f"{f / 1000.0:,.1f} kN" if abs(f) >= 100000.0 else f"{f / 1000.0:,.2f} kN"
    return f"{f:,.0f} N"


def _vec3(v: Any) -> Tuple[float, float, float]:
    if isinstance(v, dict):
        try:
            return (float(v.get("x", 0.0)), float(v.get("y", 0.0)), float(v.get("z", 0.0)))
        except (TypeError, ValueError):
            return (0.0, 0.0, 0.0)
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        try:
            return (float(v[0]), float(v[1]), float(v[2]))
        except (TypeError, ValueError):
            return (0.0, 0.0, 0.0)
    return (0.0, 0.0, 0.0)


def _q_rot(v: Sequence[float], q: Sequence[float]) -> Tuple[float, float, float, float]:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    vx, vy, vz = float(v[0]), float(v[1]), float(v[2])
    # rotate vector v by quaternion q (w,x,y,z)
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def _mod_bits(modifiers: Any) -> int:
    try:
        return int(modifiers)
    except Exception:
        pass
    try:
        return int(getattr(modifiers, "value", 0) or 0)
    except Exception:
        return 0


def _minimal_scenario() -> Dict[str, Any]:
    return {"name": "design-preview", "dt_core": 0.05, "entities": [{"name": "craft"}]}


def design_panel_defaults(width: float, height: float) -> Dict[str, Dict[str, Any]]:
    m = qts.design_layout_metrics(width, height)
    gap = float(m.get("gap", 10.0))
    panel_y = float(m["panelY"])
    edge = float(m["edge"])
    body_h = max(240.0, height - panel_y - edge)
    parts_h = min(body_h, max(240.0, body_h * 0.56))
    stage_h = 150.0 if height < 800 else 168.0
    summary_h = 136.0 if height < 800 else 152.0
    insp_y = panel_y
    insp_h = max(220.0, body_h - summary_h - gap)
    summary_y = insp_y + insp_h + gap
    return {
        "parts": {"x": m["partsX"], "y": panel_y, "w": m["partsW"], "h": parts_h, "collapsed": False, "visible": True, "z": 3, "snap": ""},
        "stage": {"x": m["partsX"], "y": panel_y + parts_h + gap, "w": m["partsW"], "h": stage_h, "collapsed": False, "visible": True, "z": 2, "snap": ""},
        "inspector": {"x": m["inspX"], "y": insp_y, "w": m["inspW"], "h": insp_h, "collapsed": False, "visible": True, "z": 3, "snap": "right"},
        "summary": {"x": m["inspX"], "y": summary_y, "w": m["inspW"], "h": summary_h, "collapsed": False, "visible": True, "z": 2, "snap": "right"},
    }


DESIGN_PANELS: List[Tuple[str, str]] = [("parts", "零件库"), ("stage", "分级计划"), ("inspector", "属性与接口"), ("summary", "分析与校验")]


class DesignController(QObject):
    docChanged = Signal()
    selectionChanged = Signal()
    catalogChanged = Signal()
    partsChanged = Signal()
    inspectorChanged = Signal()
    stageChanged = Signal()
    summaryChanged = Signal()
    validationChanged = Signal()
    viewChanged = Signal()
    settingsChanged = Signal()
    toastPosted = Signal(str, str)
    statusChanged = Signal()

    def __init__(
        self,
        craft_path: Optional[str | Path] = None,
        exe_path: Optional[str | Path] = None,
        width: int = 1600,
        height: int = 1000,
        title: str = "PCWEngine Designer",
        settings_path: Optional[str | Path] = None,
        layout_path: Optional[str | Path] = None,
        show: bool = False,
        auto_open: bool = True,
        write_root: Optional[str | Path] = None,
    ) -> None:
        super().__init__()
        self.repo_root = repo_root()
        self.write_root = Path(write_root) if write_root is not None else _user_config_dir()
        self._width = int(width)
        self._height = int(height)
        self._exe_override = exe_path
        self._show_requested = bool(show)
        self.settings = UiSettings.load(settings_path, app="design")
        self.input_map: InputMap = self.settings.input_map
        self.input_state = InputState()
        self.layout_store = LayoutStore("design", design_panel_defaults(width, height), layout_path)
        try:
            self._fresh_layout = not self.layout_store.path.is_file()
        except Exception:
            self._fresh_layout = True
        self._fitted_window = False
        self._last_window = (int(width), int(height))
        self.layout = LayoutBridge(self.layout_store, self)

        # ---- service / core state (only ever taken from core responses)
        self.client: Optional[CraftServeClient] = None
        self._service_ready = False
        self._service_status = "正在连接核心编辑服务…"
        self._service_detail = ""
        self._headless = locate_headless(self._exe_override, self.repo_root)
        self._catalog_result: Dict[str, Any] = {}
        self._catalog: PartCatalog = PartCatalog([])
        self._defs_raw: Dict[str, Dict[str, Any]] = {}
        self._doc_path: Optional[Path] = None
        self._saved_revision = 0
        self._saved_path: Optional[str] = None
        self._busy = False
        self._status_text = ""
        self._analysis_delta = ""
        self._prev_analysis: Optional[Dict[str, Any]] = None

        # ---- document / scene
        self._craft: Optional[Dict[str, Any]] = None
        self._analysis: Optional[Dict[str, Any]] = None
        self._validation: Dict[str, Any] = {"errors": [], "warnings": []}
        self._document: Optional[CraftDocument] = None
        self._scene: Optional[qts.QtSceneView] = None
        self._scene_ready = False

        # ---- selection / editing state
        self._selected_uid = -1
        self._hover_uid = -1
        self._attach_parent_uid = -1
        self._attach_node_id = ""
        self._attach_child_def = ""
        self._pending_move = False
        self._move_source_uid = -1
        self._move_target_uid = -1
        self._delete_armed_until = 0.0
        self._delete_armed_uid = -1
        self._delete_prompt_uid = -1
        self._schema_open: Dict[str, bool] = {"基础": True, "结构": True, "推进": True, "气动": True, "高级": False}
        self._stage_editor_open: Optional[int] = None
        self._stage_draft: Optional[List[Dict[str, Any]]] = None
        self._stage_dirty = False
        self._text_capture = False
        self._down_map: Dict[int, str] = {}
        self._drag: Dict[str, Any] = {"mode": None, "button": "", "lx": 0.0, "ly": 0.0, "sx": 0.0, "sy": 0.0, "moved": False, "travel": 0.0}
        self._last_tick = time.monotonic()
        self._last_fps_text = ""

        # ---- cached QML models
        self._doc_label = "未打开载具"
        self._doc_path_text = "—"
        self._is_fixture = False
        self._revision = 0
        self._can_undo = False
        self._can_redo = False
        self._dirty = False
        self._catalog_items: List[Dict[str, Any]] = []
        self._library_filter = "all"
        self._library_cats: List[Dict[str, str]] = []
        self._parts_tree: List[Dict[str, Any]] = []
        self._selected: Dict[str, Any] = {}
        self._selected_nodes: List[Dict[str, Any]] = []
        self._attach_text = "未选择插入位置"
        self._prop_groups: List[Dict[str, Any]] = []
        self._stages_model: List[Dict[str, Any]] = []
        self._stage_draft_model: List[Dict[str, Any]] = []
        self._stage_dirty_flag = False
        self._summary: Dict[str, Any] = {}
        self._stages_summary: List[Dict[str, Any]] = []
        self._validation_errors: List[str] = []
        self._validation_warnings: List[str] = []
        self._import_note = ""
        self._help_open = False
        self._settings_open = False
        self._rebind_action = ""
        self._rebind_msg = ""
        self._panels_visible = True
        self._saved_panel_visibility: List[bool] = []
        self._flight_note = ""
        self._startup_error = ""

        self._scene = qts.QtSceneView(self, app=qts.DESIGN_APP, width=self._width, height=self._height, title=title, layout=self.layout)
        self._scene.view.installEventFilter(self)
        if self._show_requested:
            self._scene.show()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

        self._startup(auto_open=auto_open, craft_path=craft_path)

    # ================================================================== startup
    def _startup(self, auto_open: bool, craft_path: Optional[str | Path]) -> None:
        self._load_catalog()
        self._start_service()
        if auto_open and self._service_ready:
            if craft_path is None:
                p, _ = default_package_path(self.repo_root)
                craft_path = p
            self.openPath(str(craft_path), initial=True)

    def _load_catalog(self) -> None:
        if self._headless is None:
            self._service_detail = "未找到 pcw-headless（请先 cargo build --release -p pcw-headless）"
            return
        try:
            res = fetch_catalog(self._headless, cwd=self.repo_root)
            self._catalog_result = res
            self._catalog = PartCatalog.from_query_result(res)
            self._defs_raw = {}
            for d in res.get("parts", []) or []:
                if isinstance(d, dict) and d.get("id"):
                    self._defs_raw[str(d["id"])] = d
            self._rebuild_catalog_items()
        except Exception as exc:
            self._catalog_result = {}
            self._catalog = PartCatalog([])
            self._defs_raw = {}
            self._service_detail = f"零件目录不可用：{exc}"

    def _start_service(self) -> None:
        if self._headless is None:
            self._service_ready = False
            self._service_status = "核心编辑服务未就绪"
            self._service_detail = self._service_detail or "未找到 pcw-headless 可执行文件"
            self.viewChanged.emit()
            return
        client = CraftServeClient(self._headless, cwd=self.repo_root)
        ok = client.start()
        self.client = client
        self._service_ready = bool(ok)
        if ok:
            self._service_status = "核心编辑服务就绪 · craft-serve"
            self._service_detail = f"pcw-headless craft-serve · {self._headless.name}"
        else:
            self._service_status = "核心编辑服务未就绪"
            self._service_detail = client.reason or "craft-serve 不可用"
            self.toastPosted.emit("error", self._service_detail)
        self.viewChanged.emit()

    def retryService(self) -> None:
        if self.client is not None:
            self.client.close()
        if not self._defs_raw:
            self._load_catalog()
        self._start_service()
        if self._service_ready and self._doc_path is not None:
            self.openPath(str(self._doc_path))
        elif self._service_ready:
            p, _ = default_package_path(self.repo_root)
            self.openPath(str(p))
        self.statusChanged.emit()

    def show(self) -> None:
        if self._scene is not None:
            self._scene.show()

    def shutdown(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
        if self._scene is not None:
            try:
                self._scene.close()
            except Exception:
                pass
            self._scene = None

    # ================================================================== QML properties
    def _get_service_ready(self) -> bool: return self._service_ready
    def _get_service_status(self) -> str: return self._service_status
    def _get_service_detail(self) -> str: return self._service_detail
    def _get_doc_label(self) -> str: return self._doc_label
    def _get_doc_path_text(self) -> str: return self._doc_path_text
    def _get_is_fixture(self) -> bool: return self._is_fixture
    def _get_revision(self) -> int: return self._revision
    def _get_can_undo(self) -> bool: return self._can_undo and self._service_ready
    def _get_can_redo(self) -> bool: return self._can_redo and self._service_ready
    def _get_dirty(self) -> bool: return self._dirty
    def _get_selected_uid(self) -> int: return self._selected_uid
    def _get_attach_text(self) -> str: return self._attach_text
    def _get_pending_move(self) -> bool: return self._pending_move
    def _get_analysis_delta(self) -> str: return self._analysis_delta
    def _get_status_text(self) -> str: return self._status_text
    def _get_busy(self) -> bool: return self._busy
    def _get_flight_note(self) -> str: return self._flight_note
    def _get_import_note(self) -> str: return self._import_note

    serviceReady = Property(bool, _get_service_ready, notify=viewChanged)
    serviceStatus = Property(str, _get_service_status, notify=viewChanged)
    serviceDetail = Property(str, _get_service_detail, notify=viewChanged)
    docLabel = Property(str, _get_doc_label, notify=docChanged)
    docPathText = Property(str, _get_doc_path_text, notify=docChanged)
    isFixture = Property(bool, _get_is_fixture, notify=docChanged)
    revision = Property(int, _get_revision, notify=docChanged)
    canUndo = Property(bool, _get_can_undo, notify=docChanged)
    canRedo = Property(bool, _get_can_redo, notify=docChanged)
    dirty = Property(bool, _get_dirty, notify=docChanged)
    selectedUid = Property(int, _get_selected_uid, notify=selectionChanged)
    attachText = Property(str, _get_attach_text, notify=selectionChanged)
    attachDef = Property(str, lambda self: self._attach_child_def, notify=selectionChanged)
    pendingMove = Property(bool, _get_pending_move, notify=selectionChanged)
    moveHint = Property(str, lambda self: self._move_hint_text(), notify=selectionChanged)
    deletePrompt = Property("QVariantMap", lambda self: self._get_delete_prompt(), notify=selectionChanged)
    analysisDelta = Property(str, _get_analysis_delta, notify=summaryChanged)
    statusText = Property(str, _get_status_text, notify=statusChanged)
    busy = Property(bool, _get_busy, notify=viewChanged)
    flightNote = Property(str, _get_flight_note, notify=statusChanged)
    importNote = Property(str, _get_import_note, notify=docChanged)

    def _get_catalog_filtered(self) -> List[Dict[str, Any]]:
        if self._library_filter == "all":
            return self._catalog_items
        return [c for c in self._catalog_items if c.get("category") == self._library_filter]
    def _get_library_cats(self) -> List[Dict[str, str]]: return self._library_cats
    def _get_library_filter(self) -> str: return self._library_filter
    def _get_parts_tree(self) -> List[Dict[str, Any]]: return self._parts_tree
    def _get_selected(self) -> Dict[str, Any]: return self._selected
    def _get_selected_nodes(self) -> List[Dict[str, Any]]: return self._selected_nodes
    def _get_prop_groups(self) -> List[Dict[str, Any]]: return self._prop_groups
    def _get_stages_model(self) -> List[Dict[str, Any]]: return self._stage_draft_model if self._stage_draft is not None else self._stages_model
    def _get_stage_dirty(self) -> bool: return bool(self._stage_dirty_flag)
    def _get_action_types(self) -> List[Dict[str, str]]: return [{"type": t, "label": l} for t, l in STAGE_ACTION_TYPES]
    def _get_summary(self) -> Dict[str, Any]: return self._summary
    def _get_stages_summary(self) -> List[Dict[str, Any]]: return self._stages_summary
    def _get_validation_errors(self) -> List[str]: return self._validation_errors
    def _get_validation_warnings(self) -> List[str]: return self._validation_warnings
    def _get_action_types_text(self) -> str: return " / ".join(l for _, l in STAGE_ACTION_TYPES)

    catalogFiltered = Property("QVariantList", _get_catalog_filtered, notify=catalogChanged)
    libraryCats = Property("QVariantList", _get_library_cats, notify=catalogChanged)
    libraryFilter = Property(str, _get_library_filter, notify=catalogChanged)
    partsTree = Property("QVariantList", _get_parts_tree, notify=partsChanged)
    selected = Property("QVariantMap", _get_selected, notify=inspectorChanged)
    selectedNodes = Property("QVariantList", _get_selected_nodes, notify=inspectorChanged)
    propGroups = Property("QVariantList", _get_prop_groups, notify=inspectorChanged)
    stagesModel = Property("QVariantList", _get_stages_model, notify=stageChanged)
    stageDirty = Property(bool, _get_stage_dirty, notify=stageChanged)
    actionTypes = Property("QVariantList", _get_action_types, notify=stageChanged)
    summary = Property("QVariantMap", _get_summary, notify=summaryChanged)
    stagesSummary = Property("QVariantList", _get_stages_summary, notify=summaryChanged)
    validationErrors = Property("QVariantList", _get_validation_errors, notify=validationChanged)
    validationWarnings = Property("QVariantList", _get_validation_warnings, notify=validationChanged)

    # overlays / settings
    def _get_help_open(self) -> bool: return self._help_open
    def _get_settings_open(self) -> bool: return self._settings_open
    def _get_rebind_action(self) -> str: return self._rebind_action
    def _get_rebind_msg(self) -> str: return self._rebind_msg
    def _get_help_rows(self) -> List[Dict[str, Any]]: return self.input_map.help_rows()
    def _get_bindings_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for action, label, _desc, _keys, reb in self.input_map.table:
            if not reb:
                continue
            rows.append({"action": action, "label": label, "key": self.input_map.key_text(action)})
        return rows
    def _get_settings_path_text(self) -> str: return str(self.settings.path)
    def _get_mouse_note(self) -> str:
        return "鼠标：左键点击 = 选择零件 / 点选接口节点（选中库行后点击视图不改相机）；右键拖动 = 环绕相机；中键拖动 = 平移；滚轮 = 缩放；F 聚焦选中件/整箭；双击零件 = 聚焦该零件；Delete 删除选中件（有子件时弹出确认，默认不级联）；Esc 取消插入/移动模式或清除选择。"

    def _get_rings_visible(self) -> bool: return False
    def _get_suggested_save_path(self) -> str: return self._suggest_save_path()
    def _get_default_open_path(self) -> str:
        p, _ = default_package_path(self.repo_root)
        return str(p)
    def _get_default_jno_path(self) -> str:
        return str(self.repo_root / "fixtures" / "jno" / "__new__.xml")
    def _get_stage_editing(self) -> bool: return self._stage_draft is not None
    def _get_part_uids(self) -> List[Dict[str, Any]]:
        return [{"uid": r["uid"], "title": r["title"], "color": r["color"], "role": r.get("role", "")} for r in self._parts_tree]

    def _move_hint_text(self) -> str:
        if not self._pending_move:
            return ""
        src = self._move_source_uid if self._move_source_uid >= 0 else self._selected_uid
        if self._move_target_uid >= 0:
            return f"移动 #{src} → 目标 #{self._move_target_uid}：点击绿色兼容节点完成；橙色为当前默认节点（Esc 取消）"
        return f"移动 #{src}：点击目标零件以查看其兼容/不兼容接口节点（Esc 取消）"

    def _get_delete_prompt(self) -> Dict[str, Any]:
        uid = int(self._delete_prompt_uid)
        if uid < 0 or self._part_by_uid(uid) is None:
            return {}
        kids = self._children_of(uid)
        if not kids:
            return {}
        p = self._part_by_uid(uid) or {}
        return {
            "uid": uid,
            "childCount": len(kids),
            "message": f"#{uid} {p.get('name') or p.get('def') or ''} 有 {len(kids)} 个子零件。默认不级联：仅删除本件会被核心拒绝；如需删除整棵子树请选择「级联删除」。",
        }

    def _get_panel_defaults(self) -> Dict[str, Any]:
        return design_panel_defaults(self._width, self._height)
    panelDefaults = Property("QVariantMap", _get_panel_defaults, notify=viewChanged)
    ringsVisible = Property(bool, _get_rings_visible, notify=viewChanged)
    suggestedSavePath = Property(str, _get_suggested_save_path, notify=docChanged)
    defaultOpenPath = Property(str, _get_default_open_path, constant=True)
    defaultJnoPath = Property(str, _get_default_jno_path, constant=True)
    stageEditing = Property(bool, _get_stage_editing, notify=stageChanged)
    partUids = Property("QVariantList", _get_part_uids, notify=partsChanged)
    fpsText = Property(str, lambda self: getattr(self, "_fps_text", "FPS —"), notify=viewChanged)

    helpOpen = Property(bool, _get_help_open, notify=viewChanged)
    settingsOpen = Property(bool, _get_settings_open, notify=viewChanged)
    rebindAction = Property(str, _get_rebind_action, notify=settingsChanged)
    rebindMessage = Property(str, _get_rebind_msg, notify=settingsChanged)
    helpRows = Property("QVariantList", _get_help_rows, notify=settingsChanged)
    bindingsRows = Property("QVariantList", _get_bindings_rows, notify=settingsChanged)
    settingsPathText = Property(str, _get_settings_path_text, notify=settingsChanged)
    mouseHelpNote = Property(str, _get_mouse_note, notify=settingsChanged)

    def _get_panel_items(self) -> List[Dict[str, Any]]:
        out = []
        for pid, title in DESIGN_PANELS:
            st = self.layout_store.state(pid)
            out.append({"id": pid, "title": title, "visible": bool(st.get("visible", True)), "collapsed": bool(st.get("collapsed", False))})
        return out
    def _get_panels_visible(self) -> bool: return self._panels_visible
    panelItems = Property("QVariantList", _get_panel_items, notify=viewChanged)
    panelsVisible = Property(bool, _get_panels_visible, notify=viewChanged)

    # ================================================================== catalog model
    def _role_of_def(self, def_id: str, category: str = "") -> str:
        from ..model.package import derive_role
        return derive_role(def_id, category)

    def _rebuild_catalog_items(self) -> None:
        items: List[Dict[str, Any]] = []
        cats: Dict[str, int] = {}
        for d in self._defs_raw.values():
            did = str(d.get("id"))
            cat = str(d.get("category") or "")
            role = self._role_of_def(did, cat)
            sz = _vec3(d.get("size"))
            nodes = d.get("attachment_nodes") if isinstance(d.get("attachment_nodes"), list) else []
            items.append({
                "id": did,
                "name": str(d.get("name") or did),
                "category": cat,
                "categoryLabel": CATEGORY_LABELS.get(cat, cat or "其他"),
                "roleLabel": visual.role_label(role),
                "color": visual.role_color(role),
                "sizeText": f"{sz[0]:.1f}×{sz[1]:.1f}×{sz[2]:.1f} m",
                "dryText": f"{_fmt_kg(d.get('dry_mass'))} kg",
                "desc": str(d.get("metadata", {}).get("description", "") if isinstance(d.get("metadata"), dict) else ""),
                "nodeCount": len(nodes),
                "nodeText": " / ".join(str(n.get("id")) for n in nodes if isinstance(n, dict)),
                "engine": role == "engine",
            })
            cats[cat] = cats.get(cat, 0) + 1
        order = ["command", "fuel", "engine", "parachute", "structure", "crew", "power"]
        items.sort(key=lambda it: (order.index(it["category"]) if it["category"] in order else 99, it["name"]))
        self._catalog_items = items
        self._library_cats = [{"key": "all", "label": f"全部 ({len(items)})"}] + [
            {"key": c, "label": f"{CATEGORY_LABELS.get(c, c)} ({cats[c]})"} for c in order if c in cats
        ] + [{"key": c, "label": f"{CATEGORY_LABELS.get(c, c)} ({cats[c]})"} for c in sorted(cats) if c not in order]
        self.catalogChanged.emit()

    @Slot(str)
    def setLibraryFilter(self, key: str) -> None:
        self._library_filter = str(key or "all")
        self.catalogChanged.emit()

    def _def_nodes(self, def_id: str) -> List[Dict[str, Any]]:
        d = self._defs_raw.get(def_id) or {}
        nodes = d.get("attachment_nodes")
        return [n for n in nodes if isinstance(n, dict)] if isinstance(nodes, list) else []

    def _def_schema(self, def_id: str) -> List[Dict[str, Any]]:
        d = self._defs_raw.get(def_id) or {}
        schema = d.get("property_schema")
        return [s for s in schema if isinstance(s, dict)] if isinstance(schema, list) else []

    def _definitions(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for did, d in self._defs_raw.items():
            r = _num(d.get("nozzle_exit_radius_m"))
            if r is None and isinstance(d.get("engine"), dict):
                r = _num(d["engine"].get("nozzle_exit_radius_m"))
            out[did] = {"nozzle_exit_radius_m": float(r or 0.0)}
        return out

    # ================================================================== core state → UI
    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.viewChanged.emit()
        app = QCoreApplication.instance()
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass

    def _set_status(self, text: str, tone: str = "info") -> None:
        self._status_text = text
        self.statusChanged.emit()
        if text and tone in ("info", "success", "warning", "error"):
            self.toastPosted.emit(tone, text)

    def _apply_state(self, resp: Dict[str, Any], *, toast: str = "", tone: str = "success", update_delta: bool = True) -> None:
        """Adopt a core response as the single source of truth and refresh everything."""
        prev = self._analysis if update_delta else None
        craft = resp.get("craft")
        if isinstance(craft, dict):
            self._craft = craft
        analysis = resp.get("analysis")
        if isinstance(analysis, dict):
            self._analysis = analysis
        val = resp.get("validation")
        if isinstance(val, dict):
            self._validation = val
        self._revision = int(resp.get("revision", self._revision) or 0)
        self._can_undo = bool(resp.get("can_undo", self._can_undo))
        self._can_redo = bool(resp.get("can_redo", self._can_redo))
        self._dirty = self._revision != self._saved_revision
        self._delete_prompt_uid = -1
        if prev is not None and self._analysis is not None and update_delta:
            self._analysis_delta = self._delta_text(prev, self._analysis)
        elif update_delta and self._analysis is not None and self._analysis_delta == "":
            self._analysis_delta = ""
        self._refresh_all()
        if toast:
            self._set_status(toast, tone)

    def _delta_text(self, a: Dict[str, Any], b: Dict[str, Any]) -> str:
        def d(key: str, unit: str, dec: int = 0) -> str:
            fa, fb = _num(a.get(key)), _num(b.get(key))
            if fa is None or fb is None:
                return ""
            diff = fb - fa
            if abs(diff) < 0.5 * (10 ** (-dec)):
                return ""
            return f"{key.replace('_kg', '').replace('_vac_m_s', '').replace('_sea_level', '').upper()} {diff:+,.{dec}f}{unit}"
        bits = [x for x in (d("wet_mass_kg", " kg"), d("dry_mass_kg", " kg"), d("propellant_kg", " kg"), d("delta_v_vac_m_s", " m/s"), d("twr_sea_level", "", 2)) if x]
        pa, pb = _num(a.get("part_count")), _num(b.get("part_count"))
        if pa is not None and pb is not None and int(pb - pa) != 0:
            bits.insert(0, f"零件 {int(pb - pa):+d}")
        return " · ".join(bits)

    def _refresh_all(self) -> None:
        self._rebuild_parts_tree()
        self._rebuild_selection()
        self._rebuild_prop_groups()
        self._rebuild_stages()
        self._rebuild_summary()
        self._rebuild_validation()
        self._rebuild_doc_header()
        self._rebuild_scene()
        self.docChanged.emit()
        self.partsChanged.emit()
        self.selectionChanged.emit()
        self.inspectorChanged.emit()
        self.stageChanged.emit()
        self.summaryChanged.emit()
        self.validationChanged.emit()

    def _rebuild_doc_header(self) -> None:
        craft = self._craft or {}
        self._doc_label = str(craft.get("label") or craft.get("name") or "未命名载具")
        if self._doc_path is None:
            self._doc_path_text = "尚未保存（新载具）"
            self._is_fixture = False
        else:
            try:
                rel = self._doc_path.resolve().relative_to(self.repo_root.resolve())
                self._doc_path_text = str(rel).replace("\\", "/")
            except Exception:
                self._doc_path_text = str(self._doc_path)
            self._is_fixture = "fixtures" in [p.lower() for p in self._doc_path.resolve().parts] and self.repo_root.resolve() in self._doc_path.resolve().parents

    # ------------------------------------------------------------------ parts tree
    def _children_of(self, uid: int) -> List[int]:
        craft = self._craft or {}
        out: List[int] = []
        for c in craft.get("connections") or []:
            if isinstance(c, dict) and c.get("parent_uid") is not None and int(c["parent_uid"]) == int(uid):
                out.append(int(c.get("child_uid", -1)))
        return out

    def _analysis_part(self, uid: int) -> Dict[str, Any]:
        ana = self._analysis or {}
        for p in ana.get("parts") or []:
            if isinstance(p, dict) and int(p.get("uid", -1)) == int(uid):
                return p
        return {}

    def _part_by_uid(self, uid: int) -> Optional[Dict[str, Any]]:
        for p in (self._craft or {}).get("parts", []) or []:
            if isinstance(p, dict) and int(p.get("uid", -1)) == int(uid):
                return p
        return None

    def _rebuild_parts_tree(self) -> None:
        craft = self._craft
        if not isinstance(craft, dict):
            self._parts_tree = []
            return
        parts = {int(p.get("uid", i)): p for i, p in enumerate(craft.get("parts") or []) if isinstance(p, dict)}
        children: Dict[int, List[int]] = {}
        roots: List[int] = []
        for uid, p in parts.items():
            par = p.get("parent")
            if par is None and p.get("attach_node") is None:
                roots.append(uid)
            elif par is None or int(par) not in parts:
                roots.append(uid)
            else:
                children.setdefault(int(par), []).append(uid)
        for k in children:
            children[k].sort()
        roots.sort()
        rows: List[Dict[str, Any]] = []

        def walk(uid: int, depth: int) -> None:
            p = parts[uid]
            a = self._analysis_part(uid)
            role = str(p.get("role") or self._role_of_def(str(p.get("def")), str(p.get("category") or "")))
            rows.append({
                "uid": uid,
                "depth": depth,
                "indent": depth * 14,
                "title": str(p.get("name") or p.get("def") or f"#{uid}"),
                "defId": str(p.get("def") or ""),
                "roleLabel": visual.role_label(role),
                "color": visual.role_color(role),
                "role": role,
                "stageText": f"第 {int(p['stage']) + 1} 级" if p.get("stage") is not None else "—",
                "dryText": _fmt_kg(a.get("dry_mass_kg")) if a else "—",
                "wetText": _fmt_kg(a.get("wet_mass_kg")) if a else "—",
                "propText": _fmt_kg(a.get("propellant_mass_kg")) if a and (_num(a.get("propellant_mass_kg")) or 0) > 0 else "",
                "parentText": (f"#{p.get('parent')} · {p.get('attach_node') or p.get('parent_node') or '?'}" if p.get("parent") is not None else "根零件"),
                "childCount": len(children.get(uid, [])),
                "hasChildren": bool(children.get(uid)),
                "selected": uid == self._selected_uid,
                "rendered": bool(p.get("render", True)),
            })
            for c in children.get(uid, []):
                walk(c, depth + 1)

        for r in roots:
            walk(r, 0)
        seen = {r["uid"] for r in rows}
        for uid in sorted(parts):
            if uid not in seen:
                walk(uid, 0)
        self._parts_tree = rows

    # ------------------------------------------------------------------ selection / nodes
    def _is_in_subtree(self, candidate_uid: int, ancestor_uid: int) -> bool:
        """True if candidate is *ancestor* or one of its descendants (cycle protection)."""
        cur = int(candidate_uid)
        anc = int(ancestor_uid)
        seen: Set[int] = set()
        while cur >= 0 and cur not in seen:
            if cur == anc:
                return True
            seen.add(cur)
            p = self._part_by_uid(cur)
            par = p.get("parent") if isinstance(p, dict) else None
            if par is None:
                return False
            try:
                cur = int(par)
            except (TypeError, ValueError):
                return False
        return False

    def _def_interface_types(self, def_id: str) -> List[str]:
        types = sorted({str(n.get("interface_type") or "stack") for n in self._def_nodes(def_id)})
        return types or ["stack"]

    def _node_compat(self, node: Mapping[str, Any], target_uid: int, child_def: str) -> Tuple[bool, str]:
        """UI-side interface-type hint from catalog metadata; the core stays the final authority."""
        if self._pending_move and self._move_source_uid >= 0 and self._is_in_subtree(target_uid, self._move_source_uid):
            return (False, f"不能移动到 #{self._move_source_uid} 自身或其子件（会形成环）")
        if not child_def:
            return (True, "")
        accepts = [str(x) for x in (node.get("accepts") or [node.get("interface_type") or "stack"])]
        child_types = self._def_interface_types(child_def)
        if set(child_types) & set(accepts):
            return (True, "")
        return (False, f"接口不兼容：{child_def} 提供 {'/'.join(child_types)}，该节点只接受 {'/'.join(accepts)}")

    def _node_states(self, uid: int, child_def: Optional[str] = None) -> List[Dict[str, Any]]:
        p = self._part_by_uid(uid)
        if p is None:
            return []
        nodes = self._def_nodes(str(p.get("def") or ""))
        craft = self._craft or {}
        if child_def is None:
            if self._pending_move and self._move_source_uid >= 0 and int(uid) == self._move_target_uid:
                sp = self._part_by_uid(self._move_source_uid)
                child_def = str(sp.get("def") or "") if sp else ""
            elif not self._pending_move:
                child_def = str(self._attach_child_def or "")
            else:
                child_def = ""
        occupied: Dict[str, int] = {}
        for c in craft.get("connections") or []:
            if isinstance(c, dict) and c.get("parent_uid") is not None and int(c["parent_uid"]) == int(uid) and c.get("parent_node"):
                occupied[str(c["parent_node"])] = int(c.get("child_uid", -1))
        out: List[Dict[str, Any]] = []
        for n in nodes:
            nid = str(n.get("id") or "")
            pos = _vec3(n.get("position_m"))
            nrm = _vec3(n.get("normal"))
            occ_uid = occupied.get(nid)
            compatible, reason = self._node_compat(n, int(uid), str(child_def or ""))
            if occ_uid is not None:
                state, state_label = "occupied", ("已占用 · #%d" % occ_uid)
            elif not compatible:
                state, state_label = "incompatible", "不兼容 · 不可点击"
            elif self._attach_parent_uid == int(uid) and self._attach_node_id == nid:
                state, state_label = "chosen", "已选插入点"
            else:
                state, state_label = "free", "空闲"
            out.append({
                "id": nid,
                "label": {"top": "顶部接口 (top)", "bottom": "底部接口 (bottom)"}.get(nid, f"接口 {nid}"),
                "uid": int(uid),
                "pos": pos,
                "normal": nrm,
                "posText": f"({pos[0]:.2f}, {pos[1]:.2f}, {pos[2]:.2f}) m",
                "normalText": f"({nrm[0]:+.0f}, {nrm[1]:+.0f}, {nrm[2]:+.0f})",
                "radiusText": f"r {_fmt_num(n.get('radius_m'), 2)} m",
                "typeText": f"{n.get('interface_type') or 'stack'} · 接受 {','.join(str(x) for x in (n.get('accepts') or ['stack']))}",
                "compatible": bool(compatible),
                "reason": reason,
                "state": state,
                "occupied": occ_uid is not None,
                "childUid": occ_uid,
                "childTitle": (str(self._part_by_uid(occ_uid).get("name")) if occ_uid is not None and self._part_by_uid(occ_uid) else ""),
                "stateLabel": state_label,
            })
        return out

    def _pick_default_attach(self, uid: int) -> None:
        """After a selection, make the first compatible free 'bottom/top' node the insertion target."""
        states = self._node_states(uid)
        for st in states:
            if st["compatible"] and st["state"] == "free" and st["id"] in ("bottom", "top"):
                self._attach_parent_uid = int(uid)
                self._attach_node_id = st["id"]
                break
        else:
            for st in states:
                if st["compatible"] and st["state"] == "free":
                    self._attach_parent_uid = int(uid)
                    self._attach_node_id = st["id"]
                    break
            else:
                self._attach_parent_uid = int(uid)
                self._attach_node_id = ""
        self._refresh_attach_text()

    def _refresh_attach_text(self) -> None:
        if self._pending_move:
            self._attach_text = self._move_hint_text()
            return
        if self._attach_parent_uid < 0:
            self._attach_text = "未选择插入位置（先选中一个父零件并点选接口节点）"
            return
        p = self._part_by_uid(self._attach_parent_uid)
        title = str(p.get("name")) if p else f"#{self._attach_parent_uid}"
        states = self._node_states(self._attach_parent_uid)
        if self._attach_node_id:
            st = next((s for s in states if s["id"] == self._attach_node_id), None)
            if st is not None and not st["compatible"]:
                self._attach_text = f"#{self._attach_parent_uid} {title} 的节点 {self._attach_node_id} {st['reason']}"
            else:
                self._attach_text = f"插入到 #{self._attach_parent_uid} {title} · {self._attach_node_id}"
        else:
            free = [s for s in states if not s["occupied"]]
            if free:
                self._attach_text = f"#{self._attach_parent_uid} 没有兼容的空闲接口 · {free[0].get('reason') or '节点不兼容'}"
            else:
                self._attach_text = f"#{self._attach_parent_uid} {title} 没有空闲接口"

    @Slot(str)
    def setAttachDef(self, def_id: str) -> None:
        """Choose the library part shown as the pending child: node compatibility preview updates."""
        did = str(def_id or "")
        if did not in self._defs_raw:
            return
        self._attach_child_def = did
        if self._selected_uid >= 0 and not self._pending_move:
            self._pick_default_attach(self._selected_uid)
            self._rebuild_selection()
            self._rebuild_markers()
        self.selectionChanged.emit()
        self.inspectorChanged.emit()

    def _rebuild_selection(self) -> None:
        uid = self._selected_uid
        if uid >= 0 and self._part_by_uid(uid) is None:
            self._selected_uid = uid = -1
        if uid < 0:
            self._selected = {}
            self._selected_nodes = []
            self._refresh_attach_text()
            return
        p = self._part_by_uid(uid) or {}
        a = self._analysis_part(uid)
        role = str(p.get("role") or self._role_of_def(str(p.get("def")), str(p.get("category") or "")))
        sz = _vec3(p.get("size"))
        st = _num(a.get("stage"))
        parent = p.get("parent")
        parent_title = ""
        if parent is not None:
            pp = self._part_by_uid(int(parent))
            parent_title = str(pp.get("name")) if pp else f"#{int(parent)}"
        prop = _num(a.get("propellant_mass_kg")) or 0.0
        node = str(p.get("attach_node") or p.get("parent_node") or "")
        self._selected = {
            "uid": uid,
            "title": str(p.get("name") or p.get("def") or f"#{uid}"),
            "defId": str(p.get("def") or ""),
            "roleLabel": visual.role_label(role),
            "color": visual.role_color(role),
            "stageText": (f"第 {int(st) + 1} 级" if st is not None else "—"),
            "dryText": _fmt_kg(a.get("dry_mass_kg")) + " kg",
            "wetText": _fmt_kg(a.get("wet_mass_kg")) + " kg",
            "propText": (_fmt_kg(prop) + " kg" if prop > 1e-6 else "无推进剂"),
            "propCapText": _fmt_kg(a.get("propellant_capacity_kg")) + " kg",
            "sizeText": f"{sz[0]:.2f} × {sz[1]:.2f} × {sz[2]:.2f} m",
            "parentText": (f"{parent_title}（#{int(parent)} · 接口 {node or p.get('parent_node') or '?'}）" if parent is not None else "根零件（无父件）"),
            "posText": "(" + ", ".join(f"{v:.2f}" for v in _vec3(p.get("pos"))) + ") m",
            "rendered": bool(p.get("render", True)),
            "hasChildren": bool(self._children_of(uid)),
            "portalEmpty": not bool(self._def_nodes(str(p.get("def") or ""))),
        }
        self._selected_nodes = self._node_states(uid)
        self._refresh_attach_text()
        self._rebuild_markers()

    def _rebuild_markers(self) -> None:
        """Attachment-node markers in rocket-local render coordinates (unlit boxes + normal pins)."""
        scene = self._scene
        craft = self._craft
        if scene is None or not isinstance(craft, dict) or getattr(scene, "scene", None) is None:
            return
        com = _vec3(craft.get("com"))
        parts = {int(p.get("uid", i)): p for i, p in enumerate(craft.get("parts") or []) if isinstance(p, dict)}
        focus_uid = self._attach_parent_uid if self._attach_parent_uid >= 0 else self._selected_uid
        uids: List[int] = []
        if self._selected_uid >= 0:
            uids.append(self._selected_uid)
        if focus_uid >= 0 and focus_uid not in uids:
            uids.append(focus_uid)
        shapes: List[Dict[str, Any]] = []
        for uid in uids:
            p = parts.get(uid)
            if p is None:
                continue
            center = co.craft_part_center_local(_vec3(p.get("pos")), com)
            q = co.craft_part_quat_local(p.get("rot") or (1.0, 0.0, 0.0, 0.0))
            for st in self._node_states(uid):
                pos_b = st["pos"]
                nrm_b = st["normal"]
                # core body (x right, y in-plane up, z down the stack) → rocket-local (x, -z, y)
                local = (pos_b[0], -pos_b[2], pos_b[1])
                nrm = (nrm_b[0], -nrm_b[2], nrm_b[1])
                off = _q_rot(local, q)
                wp = (center[0] + off[0], center[1] + off[1], center[2] + off[2])
                nw = _q_rot(nrm, q)
                is_chosen = st["state"] == "chosen"
                is_occ = st["occupied"]
                is_sel = uid == self._selected_uid
                color = "#FF9A3D" if is_chosen else ("#FFC65C" if (is_occ and is_sel) else ("#38B6FF" if (not is_occ and st.get("compatible", True)) else ("#5C738F" if is_occ else "#55606D")))
                # socket: small cube sitting 4 cm outside the interface plane + normal pin
                cpos = (wp[0] + nw[0] * 0.05, wp[1] + nw[1] * 0.05, wp[2] + nw[2] * 0.05)
                size = 0.20 if is_chosen else 0.14
                shapes.append({"k": "box", "p": [round(v, 4) for v in cpos], "r": [0.0, 0.0, 0.0], "s": [round(size * (1.6 if is_chosen else 1.0), 4), round(size, 4), round(size, 4)], "c": color, "m": 0.0, "ro": 0.6, "e": 0.55, "a": 0.92 if is_chosen else 0.8, "u": 1, "ns": 1})
                pin_c = (wp[0] + nw[0] * 0.26, wp[1] + nw[1] * 0.26, wp[2] + nw[2] * 0.26)
                shapes.append({"k": "box", "p": [round(v, 4) for v in pin_c], "r": [0.0, 0.0, 0.0], "s": [0.035, 0.035, 0.30], "c": color, "m": 0.0, "ro": 0.6, "e": 0.4, "a": 0.85, "u": 1, "ns": 1})
        scene.set_markers(shapes)
        # part labels for the callout
        if self._document is not None:
            labels: Dict[int, Tuple[str, str, str]] = {}
            for p in self._document.parts:
                a = self._analysis_part(p.uid)
                labels[int(p.uid)] = (str(p.name), f"{visual.role_label(p.role)} · {p.def_id}" + (f" · {_fmt_kg(a.get('wet_mass_kg'))} kg" if a else ""), visual.role_color(p.role))
            scene.set_part_labels(labels)

    # ------------------------------------------------------------------ property inspector (data-driven)
    def _prop_value(self, p: Dict[str, Any], a: Dict[str, Any], key: str) -> Any:
        if key in p and p[key] is not None:
            return p[key]
        # live values from analysis (dry mass etc. may be updated by core)
        mapped = {"dry_mass_kg": "dry_mass_kg", "propellant_mass_kg": "propellant_mass_kg", "propellant_capacity_kg": "propellant_capacity_kg", "wet_mass_kg": "wet_mass_kg"}
        if key in mapped and _num(a.get(mapped[key])) is not None:
            return a.get(mapped[key])
        return None

    def _rebuild_prop_groups(self) -> None:
        uid = self._selected_uid
        p = self._part_by_uid(uid) if uid >= 0 else None
        if p is None:
            self._prop_groups = []
            return
        a = self._analysis_part(uid)
        schema = self._def_schema(str(p.get("def") or ""))
        if not schema:
            self._prop_groups = [{"key": "none", "title": "属性", "open": True, "note": "核心目录未提供该零件的 property_schema", "rows": []}]
            return
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for f in schema:
            key = str(f.get("key") or "")
            group = str(f.get("group") or "基础")
            kind = str(f.get("kind") or "number")
            val = self._prop_value(p, a, key)
            editable = bool(f.get("editable", False)) and self._service_ready
            row: Dict[str, Any] = {
                "key": key,
                "label": str(f.get("label") or key),
                "group": group,
                "unit": str(f.get("unit") or ""),
                "kind": kind,
                "editable": editable,
                "coreEditable": bool(f.get("editable", False)),
                "advanced": bool(f.get("advanced", False)),
                "min": f.get("min"),
                "max": f.get("max"),
                "step": _num(f.get("step")) or (0.05 if kind == "number" else 1.0),
                "options": list(f.get("options") or []) if isinstance(f.get("options"), (list, tuple)) else [],
                "value": val,
                "display": self._format_prop(val, f),
                "level": 0.0,
                "text": str(val) if val is not None else "",
            }
            if kind == "number" and isinstance(val, (int, float)) and not isinstance(val, bool):
                lo, hi = _num(f.get("min")), _num(f.get("max"))
                if lo is not None and hi is not None and hi > lo:
                    row["level"] = max(0.0, min(1.0, (float(val) - lo) / (hi - lo)))
                row["hint"] = (f"范围 {lo:g}–{hi:g}" if lo is not None and hi is not None else "") + (f" · 步进 {row['step']:g}" if row["step"] else "")
            elif kind == "bool":
                row["hint"] = "开 / 关"
            elif kind == "enum":
                row["hint"] = "选项：" + " / ".join(str(o) for o in row["options"])
            else:
                row["hint"] = ""
            groups.setdefault(group, []).append(row)
        ordered: List[Dict[str, Any]] = []
        keys = [g for g in SCHEMA_GROUP_ORDER if g in groups] + [g for g in groups if g not in SCHEMA_GROUP_ORDER]
        for g in keys:
            rows = groups[g]
            adv_only = all(r["advanced"] for r in rows)
            open_default = not adv_only
            is_open = self._schema_open.get(g, open_default)
            ordered.append({"key": g, "title": g, "open": bool(is_open), "advanced": adv_only, "note": "高级属性默认折叠" if adv_only else "", "rows": rows})
        self._prop_groups = ordered

    def _format_prop(self, val: Any, f: Dict[str, Any]) -> str:
        if isinstance(val, bool):
            return "开" if val else "关"
        if isinstance(val, (int, float)):
            step = _num(f.get("step")) or 0.01
            dec = 0 if abs(step - round(step)) < 1e-9 and abs(float(val) - round(float(val))) < 1e-9 else (2 if step < 0.1 else (1 if step < 1 else 0))
            unit = str(f.get("unit") or "")
            return f"{float(val):,.{dec}f}{(' ' + unit) if unit else ''}"
        if val is None:
            return "—"
        return str(val)

    @Slot(str)
    def toggleSchemaGroup(self, group: str) -> None:
        cur = next((g for g in self._prop_groups if g["key"] == group), None)
        if cur is None:
            return
        self._schema_open[group] = not bool(cur["open"])
        self._rebuild_prop_groups()
        self.inspectorChanged.emit()

    # ------------------------------------------------------------------ stage plan (draft + core apply)
    def _clone_stage_plan(self) -> List[Dict[str, Any]]:
        craft = self._craft or {}
        plan = craft.get("stage_plan")
        out: List[Dict[str, Any]] = []
        if isinstance(plan, list) and plan:
            for i, s in enumerate(plan):
                if not isinstance(s, dict):
                    continue
                acts = []
                for a in s.get("actions") or []:
                    if isinstance(a, dict):
                        acts.append({"type": str(a.get("type") or "custom"), "label": str(a.get("label") or ""), "parts": [int(x) for x in (a.get("parts") or [])]})
                out.append({"name": str(s.get("name") or f"第 {i + 1} 级"), "actions": acts})
        if not out:
            out = [{"name": "第一级", "actions": []}]
        return out

    def _rebuild_stages(self) -> None:
        if self._stage_draft is None or not self._stage_dirty:
            self._stage_draft = None if self._stage_draft is None else self._stage_draft
        plan = self._stage_draft if self._stage_draft is not None else self._clone_stage_plan()
        self._stages_model = self._stage_plan_to_model(plan)
        self._stage_draft_model = self._stage_plan_to_model(plan) if self._stage_draft is not None else []
        self._stage_dirty_flag = bool(self._stage_dirty)

    def _stage_target_candidates(self, atype: str) -> List[Dict[str, Any]]:
        """Eligible target parts for a stage action, derived from core catalog roles (not physics)."""
        want = ""
        if atype in ("ignite_engines", "shutdown_engines"):
            want = "engine"
        elif atype == "deploy_parachute":
            want = "parachute"
        out: List[Dict[str, Any]] = []
        for r in self._parts_tree:
            role = str(r.get("role") or "")
            did = str(r.get("defId") or "")
            if want == "engine" and not (role == "engine" or did.startswith("engine")):
                continue
            if want == "parachute" and not (role == "parachute" or did.startswith("parachute")):
                continue
            out.append({"uid": int(r["uid"]), "title": str(r.get("title") or f"#{r['uid']}"), "color": str(r.get("color") or "#4DA3FF")})
        return out

    def _stage_plan_to_model(self, plan: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for i, s in enumerate(plan):
            acts_out = []
            for j, a in enumerate(s.get("actions") or []):
                atype = str(a.get("type") or "custom")
                label = str(a.get("label") or "")
                tl = dict(STAGE_ACTION_TYPES).get(atype, atype)
                parts = [int(x) for x in (a.get("parts") or [])]
                ptitles = []
                for u in parts:
                    pp = self._part_by_uid(u)
                    ptitles.append(f"#{u} {pp.get('name') if pp else '?'}")
                cands = self._stage_target_candidates(atype)
                targets = [{"uid": c["uid"], "title": c["title"], "color": c["color"], "selected": int(c["uid"]) in parts} for c in cands]
                acts_out.append({
                    "index": j,
                    "stage": i,
                    "type": atype,
                    "label": label or tl,
                    "typeLabel": tl,
                    "partsText": ", ".join(ptitles) if ptitles else "全部适用零件",
                    "partUids": parts,
                    "targets": targets,
                    "targetsHint": ("" if targets else f"没有适用于 {atype} 的零件"),
                })
            out.append({"index": i, "title": f"第 {i + 1} 级", "name": str(s.get("name") or ""), "actions": acts_out, "actionCount": len(acts_out), "expanded": self._stage_editor_open == i or self._stage_editor_open is None})
        return out

    def _ensure_draft(self) -> List[Dict[str, Any]]:
        if self._stage_draft is None:
            self._stage_draft = self._clone_stage_plan()
        return self._stage_draft

    def _changed_draft(self, msg: str = "") -> None:
        self._stage_dirty = True
        self._stage_dirty_flag = True
        self._stage_draft_model = self._stage_plan_to_model(self._ensure_draft())
        self.stageChanged.emit()
        if msg:
            self._set_status(msg, "info")

    @Slot()
    def stageBeginEdit(self) -> None:
        if not self._service_ready or self._craft is None:
            return
        self._stage_draft = self._clone_stage_plan()
        self._stage_dirty = False
        self._stage_dirty_flag = False
        self._stage_draft_model = self._stage_plan_to_model(self._stage_draft)
        self.stageChanged.emit()

    @Slot()
    def stageDiscard(self) -> None:
        self._stage_draft = None
        self._stage_dirty = False
        self._stage_dirty_flag = False
        self._stages_model = self._stage_plan_to_model(self._clone_stage_plan())
        self._stage_draft_model = []
        self.stageChanged.emit()
        self._set_status("已放弃分级草稿", "info")

    @Slot()
    def stageAdd(self) -> None:
        if not self._service_ready or self._craft is None:
            return
        d = self._ensure_draft()
        d.append({"name": f"第 {len(d) + 1} 级", "actions": []})
        self._changed_draft("新增分级（草稿，应用后提交核心）")

    @Slot(int)
    def stageRemove(self, idx: int) -> None:
        d = self._ensure_draft()
        if 0 <= idx < len(d) and len(d) > 1:
            d.pop(idx)
            self._changed_draft("已删除分级（草稿）")
        else:
            self._set_status("至少保留一级", "warning")

    @Slot(int, int)
    def stageMove(self, idx: int, delta: int) -> None:
        d = self._ensure_draft()
        j = idx + int(delta)
        if 0 <= idx < len(d) and 0 <= j < len(d):
            d[idx], d[j] = d[j], d[idx]
            self._changed_draft("已调整分级顺序（草稿）")

    @Slot(int, str)
    def stageSetName(self, idx: int, name: str) -> None:
        d = self._ensure_draft()
        if 0 <= idx < len(d):
            d[idx]["name"] = str(name)[:40]
            self._changed_draft()

    @Slot(int, str)
    def stageAddAction(self, stage_idx: int, atype: str) -> None:
        d = self._ensure_draft()
        if not (0 <= stage_idx < len(d)):
            return
        atype = str(atype or "ignite_engines")
        tl = dict(STAGE_ACTION_TYPES).get(atype, atype)
        d[stage_idx]["actions"].append({"type": atype, "label": tl, "parts": []})
        self._changed_draft(f"已添加动作「{tl}」（草稿）")

    @Slot(int, int)
    def stageRemoveAction(self, stage_idx: int, action_idx: int) -> None:
        d = self._ensure_draft()
        if 0 <= stage_idx < len(d) and 0 <= action_idx < len(d[stage_idx]["actions"]):
            d[stage_idx]["actions"].pop(action_idx)
            self._changed_draft("已删除动作（草稿）")

    @Slot(int, int, str)
    def stageSetActionType(self, stage_idx: int, action_idx: int, atype: str) -> None:
        d = self._ensure_draft()
        if 0 <= stage_idx < len(d) and 0 <= action_idx < len(d[stage_idx]["actions"]):
            a = d[stage_idx]["actions"][action_idx]
            a["type"] = str(atype)
            a["label"] = dict(STAGE_ACTION_TYPES).get(str(atype), str(atype))
            self._changed_draft("已修改动作类型（草稿）")

    @Slot(int, int, int)
    def stageToggleActionPart(self, stage_idx: int, action_idx: int, uid: int) -> None:
        d = self._ensure_draft()
        if 0 <= stage_idx < len(d) and 0 <= action_idx < len(d[stage_idx]["actions"]):
            a = d[stage_idx]["actions"][action_idx]
            atype = str(a.get("type") or "")
            cand_uids = {int(c["uid"]) for c in self._stage_target_candidates(atype)}
            if int(uid) not in cand_uids:
                self._set_status(f"零件 #{uid} 不适用于动作 {atype}（仅可选适用目标零件）", "warning")
                return
            parts = [int(x) for x in a.get("parts") or []]
            if int(uid) in parts:
                parts.remove(int(uid))
            else:
                parts.append(int(uid))
            a["parts"] = parts
            self._changed_draft()

    @Slot(int, int, str)
    def stageSetActionLabel(self, stage_idx: int, action_idx: int, label: str) -> None:
        d = self._ensure_draft()
        if 0 <= stage_idx < len(d) and 0 <= action_idx < len(d[stage_idx]["actions"]):
            d[stage_idx]["actions"][action_idx]["label"] = str(label)[:60]
            self._changed_draft()

    @Slot()
    def stageApply(self) -> bool:
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法提交分级计划", "error")
            return False
        draft = self._ensure_draft()
        plan: List[Dict[str, Any]] = []
        for i, s in enumerate(draft):
            acts: List[Dict[str, Any]] = []
            for a in s.get("actions") or []:
                item: Dict[str, Any] = {"type": str(a.get("type") or "custom"), "label": str(a.get("label") or dict(STAGE_ACTION_TYPES).get(str(a.get("type")), "")), "parts": [int(x) for x in (a.get("parts") or [])]}
                acts.append(item)
            plan.append({"index": i, "name": str(s.get("name") or f"第 {i + 1} 级"), "actions": acts})
        prev = self._analysis
        ok = self._run(lambda: self.client.set_stage_plan(plan), "分级计划已提交核心")
        if ok:
            self._stage_draft = None
            self._stage_dirty = False
            self._stage_dirty_flag = False
            self._stage_draft_model = []
            self._rebuild_stages()
            self.stageChanged.emit()
            self.summaryChanged.emit()
        return ok

    # ------------------------------------------------------------------ summary / validation
    def _rebuild_summary(self) -> None:
        ana = self._analysis or {}
        if not ana:
            self._summary = {"wetText": "—", "dryText": "—", "propText": "—", "dvText": "—", "twrText": "—", "thrustText": "—", "ispText": "—", "partCount": "—", "facts": "等待核心 craft_analysis"}
            self._stages_summary = []
            return
        prop = _num(ana.get("propellant_kg"))
        self._summary = {
            "wetText": _fmt_kg(ana.get("wet_mass_kg")),
            "dryText": _fmt_kg(ana.get("dry_mass_kg")),
            "propText": _fmt_kg(prop) if prop is not None else "—",
            "noProp": bool(prop is None or prop <= 1e-6),
            "dvText": _fmt_num(ana.get("delta_v_vac_m_s"), 0),
            "twrText": _fmt_num(ana.get("twr_sea_level"), 2),
            "thrustText": _fmt_force(ana.get("total_thrust_sl_n")),
            "thrustVacText": _fmt_force(ana.get("total_thrust_vac_n")),
            "ispText": _fmt_num(ana.get("isp_vac_s"), 1) + " / " + _fmt_num(ana.get("isp_sl_s"), 1) + " s",
            "partCount": str(ana.get("part_count", len((self._craft or {}).get("parts", [])))),
            "engineCount": str(ana.get("engine_count", "—")),
            "facts": "核心 CraftAnalysis（服务端返回，UI 不本地重算）",
            "revision": int(self._revision),
        }
        stages = []
        for s in ana.get("stages") or []:
            if not isinstance(s, dict):
                continue
            sp = _num(s.get("propellant_kg")) or 0.0
            stages.append({
                "name": str(s.get("name") or f"第 {int(s.get('index', len(stages))) + 1} 级"),
                "wetText": _fmt_kg(s.get("wet_mass_kg")) + " kg",
                "dryText": _fmt_kg(s.get("dry_mass_kg")) + " kg",
                "propText": (_fmt_kg(sp) + " kg") if sp > 1e-6 else "无推进剂",
                "noProp": sp <= 1e-6,
                "dvText": _fmt_num(s.get("delta_v_vac_m_s"), 0) + " m/s",
                "twrText": _fmt_num(s.get("twr_sl"), 2),
                "thrustText": _fmt_force(s.get("thrust_sl_n")),
                "burnText": _fmt_num(s.get("burn_time_s"), 0) + " s",
                "engineCount": str(s.get("engine_count", 0)),
                "partCount": str(s.get("part_count", 0)),
            })
        self._stages_summary = stages

    def _rebuild_validation(self) -> None:
        val = self._validation or {}
        errs = [str(e) for e in (val.get("errors") or [])]
        warns = [str(w) for w in (val.get("warnings") or [])]
        self._validation_errors = errs
        self._validation_warnings = warns

    # ------------------------------------------------------------------ scene
    def _build_document(self) -> Optional[CraftDocument]:
        craft = self._craft
        if not isinstance(craft, dict) or not craft.get("parts"):
            return None
        try:
            pkg = CraftPackage.from_dict({"format": "pcw.craft/1", "craft": craft, "scenario": _minimal_scenario()})
            return pkg.to_document(self._catalog, entity_id=int(craft.get("entity_id") or 1))
        except Exception:
            return None

    def _rebuild_scene(self) -> None:
        scene = self._scene
        if scene is None:
            return
        doc = self._build_document()
        self._document = doc
        if doc is None:
            return
        try:
            desc = scene_b.build_scene_description(doc, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), definitions=self._definitions())
        except Exception as exc:
            self._set_status(f"场景生成失败：{exc}", "error")
            return
        if not self._scene_ready:
            scene.load_scene(desc, mode="design", definitions=self._definitions())
            scene.set_rings_json("{}")
            self._scene_ready = True
        else:
            scene.update_scene(desc, definitions=self._definitions())
        # designer: no flight effects (no plumes, canopy, smoke, rings); engine nozzle rest pose (empty engines)
        scene.bridge.set_plumes("[]")
        scene.bridge.set_canopy("[]")
        scene.bridge.set_engines("[]")
        scene.bridge.set_smoke(0.0)
        scene.bridge.set_flame(0.0, False, 0.0)
        if self._selected_uid >= 0:
            scene.set_highlight(self._selected_uid, -1)
        self._rebuild_markers()

    # ================================================================== operations (all via craft-serve)
    def _run(self, fn: Any, ok_toast: str = "", ok_tone: str = "success", *, update_delta: bool = True) -> bool:
        if not self._service_ready or self.client is None or self.client.proc is None:
            self._service_ready = False
            self._service_status = "核心编辑服务未就绪"
            self._set_status("核心编辑服务未就绪：编辑控件已禁用，无法执行该操作", "error")
            self.viewChanged.emit()
            return False
        self._set_busy(True)
        try:
            resp = fn()
        except CraftServeError as exc:
            self._set_busy(False)
            self._set_status(exc.friendly(), "error")
            return False
        except Exception as exc:
            self._set_busy(False)
            self._set_status(f"操作失败：{exc}", "error")
            return False
        self._set_busy(False)
        if isinstance(resp, dict):
            self._apply_state(resp, toast=ok_toast, tone=ok_tone, update_delta=update_delta)
        return True

    def openPath(self, path: str | Path, *, initial: bool = False) -> bool:
        if not self._service_ready or self.client is None:
            if not initial:
                self._set_status("核心编辑服务未就绪：无法打开载具", "error")
            return False
        p = Path(path)
        if not p.is_absolute():
            p = (self.repo_root / p).resolve()
        self._set_busy(True)
        try:
            resp = self.client.open(p)
        except CraftServeError as exc:
            self._set_busy(False)
            msg = exc.friendly()
            if not initial:
                self._set_status(msg, "error")
            else:
                self._startup_error = msg
                self.statusChanged.emit()
            return False
        self._set_busy(False)
        self._doc_path = p
        self._saved_path = str(p)
        self._saved_revision = int(resp.get("revision", 0) or 0)
        self._selected_uid = -1
        self._attach_parent_uid = -1
        self._attach_node_id = ""
        self._pending_move = False
        self._move_source_uid = -1
        self._move_target_uid = -1
        self._delete_prompt_uid = -1
        self._stage_draft = None
        self._stage_dirty = False
        self._stage_dirty_flag = False
        self._stage_editor_open = None
        self._analysis_delta = ""
        self._import_note = ""
        self._prev_analysis = None
        self._apply_state(resp, update_delta=False)
        # default selection / insertion point: prefer a part that still has a free interface node
        pick = -1
        fallback_pick = self._parts_tree[0]["uid"] if self._parts_tree else -1
        for row in self._parts_tree:
            if any(st["state"] == "free" for st in self._node_states(int(row["uid"]))):
                pick = int(row["uid"])
                break
        if pick < 0:
            pick = fallback_pick
        if pick >= 0:
            self._selected_uid = pick
            if self._scene is not None:
                self._scene.set_highlight(pick, -1)
            self._pick_default_attach(pick)
            self._rebuild_selection()
            self._rebuild_prop_groups()
            self.inspectorChanged.emit()
        self.docChanged.emit()
        self.selectionChanged.emit()
        if not initial:
            suffix = "（仓库夹具默认只读，保存请用「另存为」）" if self._is_fixture else ""
            self._set_status(f"已打开「{self._doc_label}」{suffix}", "success")
        return True

    def openDefault(self) -> bool:
        p, _ = default_package_path(self.repo_root)
        return self.openPath(p)

    def openFromInput(self, text: str) -> bool:
        t = str(text or "").strip().strip('"')
        if not t:
            self._set_status("请输入载具包路径", "warning")
            return False
        return self.openPath(t)

    # ---- selection
    def _select_internal(self, uid: int, pick_attach: bool = True) -> None:
        self._selected_uid = int(uid)
        if self._scene is not None:
            self._scene.set_highlight(self._selected_uid, -1)
        self._rebuild_selection()
        if pick_attach and uid >= 0:
            self._pick_default_attach(int(uid))
            self._rebuild_selection()
        self._rebuild_prop_groups()
        self._rebuild_scene_markers_only()
        self.selectionChanged.emit()
        self.inspectorChanged.emit()

    def _rebuild_scene_markers_only(self) -> None:
        self._rebuild_markers()

    @Slot(int)
    def selectPart(self, uid: int) -> None:
        uid = int(uid)
        if uid < 0 or self._part_by_uid(uid) is None:
            if not self._pending_move:
                self.clearSelection()
            return
        if self._pending_move:
            # choose a move target: show its nodes with compatibility preview; a compatible
            # node click (or a second explicit target pick) completes the move.
            if uid == self._move_source_uid:
                self._move_target_uid = -1
                self._attach_parent_uid = uid
                self._attach_node_id = ""
                self._refresh_attach_text()
                self.selectionChanged.emit()
                self._set_status("移动模式：请点击源零件之外的另一个目标零件", "warning")
                return
            self._move_target_uid = uid
            self._delete_prompt_uid = -1
            self._select_internal(uid, pick_attach=False)
            self._pick_default_attach(uid)
            self._selected_nodes = self._node_states(uid)
            self._rebuild_selection()
            self._rebuild_markers()
            self.selectionChanged.emit()
            self.inspectorChanged.emit()
            self._set_status(self._move_hint_text(), "info")
            return
        self._delete_prompt_uid = -1
        self._select_internal(uid, True)

    @Slot()
    def clearSelection(self) -> None:
        self._selected_uid = -1
        if self._scene is not None:
            self._scene.set_highlight(-1, -1)
        self._rebuild_selection()
        self._rebuild_prop_groups()
        self.selectionChanged.emit()
        self.inspectorChanged.emit()

    @Slot(int, str)
    def clickNode(self, uid: int, node_id: str) -> None:
        """Click an attachment node (node list in inspector or 3-D marker target)."""
        uid = int(uid)
        node_id = str(node_id or "")
        if self._pending_move:
            if self._move_target_uid != uid:
                if uid == self._move_source_uid:
                    self._set_status("不能把零件移动到自身", "warning")
                    return
                self.selectPart(uid)
            st = next((s for s in self._node_states(uid) if s["id"] == node_id), None)
            if st is None:
                return
            if not st.get("compatible", True):
                self._set_status(st.get("reason") or "该接口节点不兼容，不可点击", "warning")
                return
            if st.get("occupied"):
                self._set_status(f"接口 #{uid}.{node_id} 已被占用", "warning")
                return
            self._finish_move_to(uid, node_id)
            return
        st = next((s for s in self._node_states(uid) if s["id"] == node_id), None)
        if st is None:
            return
        if not st.get("compatible", True):
            self._set_status(st.get("reason") or "该接口节点不兼容，不可点击", "warning")
            return
        if st["occupied"]:
            child = st.get("childUid")
            if child is not None:
                self._select_internal(int(child), True)
                self._set_status(f"接口 #{uid}.{node_id} 已被占用：已选中子零件 #{child}", "info")
            return
        self._attach_parent_uid = uid
        self._attach_node_id = node_id
        self._refresh_attach_text()
        self._rebuild_selection()
        self.selectionChanged.emit()
        self.inspectorChanged.emit()

    # ---- add / remove / move
    @Slot(str)
    def addPart(self, def_id: str) -> bool:
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法添加零件", "error")
            return False
        def_id = str(def_id or "")
        if not def_id:
            return False
        self._attach_child_def = def_id
        attach = None
        if self._attach_parent_uid >= 0 and self._attach_node_id:
            # UI-side compatibility hint (catalog interface types); the core stays final authority
            st = next((s for s in self._node_states(self._attach_parent_uid) if s["id"] == self._attach_node_id), None)
            if st is not None and not st.get("compatible", True):
                self._set_status(st.get("reason") or "所选接口节点与零件不兼容（不可点击）", "warning")
                self.selectionChanged.emit()
                return False
            attach = {"uid": int(self._attach_parent_uid), "node": str(self._attach_node_id)}
        elif self._craft is not None and not (self._craft.get("parts") or []):
            attach = None  # first root part
        else:
            st_free = self._node_states(self._attach_parent_uid) if self._attach_parent_uid >= 0 else []
            free_any = [s for s in st_free if not s["occupied"]]
            if free_any:
                self._attach_text = f"#{self._attach_parent_uid} 没有兼容的空闲接口 · {free_any[0].get('reason') or '节点不兼容'}"
                self._set_status(self._attach_text, "warning")
                self.selectionChanged.emit()
                return False
            self._set_status("请先选中父零件并选择一个兼容的空闲接口节点（3D 标记或检查器接口列表）", "warning")
            return False
        before = {int(p.get("uid", -1)) for p in (self._craft or {}).get("parts", [])}
        self._set_busy(True)
        try:
            resp = self.client.add_part(def_id, attach_to=attach)
        except CraftServeError as exc:
            self._set_busy(False)
            self._set_status(exc.friendly(), "error")
            return False
        except Exception as exc:
            self._set_busy(False)
            self._set_status(f"添加失败：{exc}", "error")
            return False
        self._set_busy(False)
        after = resp.get("craft", {}).get("parts", []) if isinstance(resp.get("craft"), dict) else []
        new_uid = next((int(p.get("uid", -1)) for p in after if int(p.get("uid", -1)) not in before), -1)
        self._apply_state(resp, toast="")
        if new_uid >= 0:
            self._select_internal(new_uid, False)
            self._pick_default_attach(new_uid)
            self._rebuild_selection()
            self._rebuild_prop_groups()
            self.inspectorChanged.emit()
        nm = (self._part_by_uid(new_uid) or {}).get("name", def_id) if new_uid >= 0 else def_id
        self._set_status(f"已添加 {nm}（#{new_uid}）· 核心 rev {self._revision} · {self._analysis_delta or '分析未变化'}", "success")
        return True

    @Slot()
    def removeSelected(self) -> bool:
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法删除零件", "error")
            return False
        uid = self._selected_uid
        if uid < 0 or self._part_by_uid(uid) is None:
            self._set_status("请先选中要删除的零件", "warning")
            return False
        kids = self._children_of(uid)
        if kids:
            # explicit confirmation prompt; the default is NON-cascading (core rejects
            # remove_part(cascade=false) with `has_children`, so nothing is deleted by accident)
            self._delete_prompt_uid = uid
            self._set_status(f"#{uid} 有 {len(kids)} 个子零件：请选择「仅删除本件（不级联，默认）」或「级联删除子树」，或取消", "warning")
            self.selectionChanged.emit()
            return False
        return self._do_remove(uid, False)

    def _do_remove(self, uid: int, cascade: bool) -> bool:
        self._delete_prompt_uid = -1
        parent_uid = None
        p = self._part_by_uid(uid)
        if p is not None and p.get("parent") is not None:
            parent_uid = int(p["parent"])
        ok = self._run(lambda: self.client.remove_part(uid, cascade=bool(cascade)), f"已删除零件 #{uid}" + ("（含子树）" if cascade else ""))
        if ok:
            self._selected_uid = -1
            if parent_uid is not None and self._part_by_uid(parent_uid) is not None:
                self._select_internal(parent_uid, True)
            else:
                first = self._parts_tree[0]["uid"] if self._parts_tree else -1
                if first >= 0:
                    self._select_internal(first, True)
                else:
                    self.clearSelection()
                    self._attach_parent_uid = -1
                    self._attach_node_id = ""
        else:
            self.selectionChanged.emit()
        return ok

    @Slot()
    def confirmDeleteNoCascade(self) -> bool:
        """Default confirm: remove only this part (core rejects if it still has children)."""
        uid = self._selected_uid if self._delete_prompt_uid < 0 else self._delete_prompt_uid
        if uid < 0:
            return False
        return self._do_remove(int(uid), False)

    @Slot()
    def confirmDeleteCascade(self) -> bool:
        uid = self._selected_uid if self._delete_prompt_uid < 0 else self._delete_prompt_uid
        if uid < 0 or not self._service_ready or self.client is None:
            return False
        return self._do_remove(int(uid), True)

    @Slot()
    def cancelDeletePrompt(self) -> None:
        self._delete_prompt_uid = -1
        self.selectionChanged.emit()
        self._set_status("已取消删除", "info")

    @Slot()
    def beginMoveSelected(self) -> None:
        if not self._service_ready:
            return
        uid = self._selected_uid
        if uid < 0:
            self._set_status("请先选中要移动的零件", "warning")
            return
        if self._part_by_uid(uid) is None:
            return
        p = self._part_by_uid(uid) or {}
        if p.get("parent") is None:
            self._set_status("根零件没有父连接，核心拒绝 move_part(cannot_move_root)", "warning")
            return
        self._delete_prompt_uid = -1
        self._pending_move = True
        self._move_source_uid = uid
        self._move_target_uid = -1
        self._attach_parent_uid = -1
        self._attach_node_id = ""
        self._refresh_attach_text()
        self.selectionChanged.emit()
        self._set_status(self._move_hint_text(), "info")

    @Slot()
    def cancelMove(self) -> None:
        if self._pending_move:
            src = self._move_source_uid
            self._pending_move = False
            self._move_source_uid = -1
            self._move_target_uid = -1
            self._refresh_attach_text()
            if src >= 0 and self._part_by_uid(src) is not None:
                self._select_internal(src, True)
            self.selectionChanged.emit()
            self.inspectorChanged.emit()
            self._set_status("已取消移动", "info")

    @Slot(int, str)
    def moveToNode(self, target_uid: int, node_id: str) -> bool:
        """Explicit move API (also used by tests/evidence): move selected part to target node."""
        if not self._pending_move:
            self.beginMoveSelected()
            if not self._pending_move:
                return False
        return self._finish_move_to(int(target_uid), str(node_id or ""))

    def _finish_move_to(self, target_uid: int, node_id: str = "") -> bool:
        uid = self._move_source_uid if self._move_source_uid >= 0 else self._selected_uid
        if self.client is None or uid < 0 or self._part_by_uid(uid) is None:
            self._pending_move = False
            self._move_source_uid = -1
            self._move_target_uid = -1
            return False
        if uid == target_uid:
            self._set_status("不能把零件移动到自身", "warning")
            return False
        src_part = self._part_by_uid(uid) or {}
        if self._is_in_subtree(int(target_uid), uid):
            self._set_status(f"不能把 #{uid} 移动到它自身或子件 #{target_uid}（会形成环）", "warning")
            return False
        nodes = self._node_states(target_uid, child_def=str(src_part.get("def") or ""))
        compatible_free = [s for s in nodes if s.get("compatible", True) and not s.get("occupied")]
        if node_id:
            st = next((s for s in nodes if s["id"] == node_id), None)
            if st is None:
                self._set_status(f"目标 #{target_uid} 没有接口节点 {node_id}", "warning")
                return False
            if not st.get("compatible", True):
                self._set_status(st.get("reason") or "该接口节点不兼容，不可点击", "warning")
                return False
            if st.get("occupied"):
                self._set_status(f"接口 #{target_uid}.{node_id} 已被占用，请选择空闲节点", "warning")
                return False
            candidates = [node_id]
        else:
            candidates = []
            for pref in ("bottom", "top"):
                st = next((s for s in compatible_free if s["id"] == pref), None)
                if st is not None:
                    candidates.append(pref)
            for st in compatible_free:
                if st["id"] not in candidates:
                    candidates.append(st["id"])
        if not candidates:
            if node_id and nodes:
                self._set_status(f"目标 #{target_uid} 的节点 {node_id} 不兼容：" + (next((s.get("reason") for s in nodes if s["id"] == node_id), "") or "接口类型不匹配"), "warning")
            elif nodes:
                reason = next((s.get("reason") for s in nodes if s.get("reason")), "接口类型不匹配")
                self._set_status(f"目标 #{target_uid} 没有兼容的空闲接口 · {reason}", "warning")
            else:
                self._set_status(f"目标 #{target_uid} 没有接口节点", "warning")
            return False
        last_err: Optional[CraftServeError] = None
        for nid in candidates:
            try:
                resp = self.client.move_part(uid, {"uid": int(target_uid), "node": str(nid)})
            except CraftServeError as exc:
                last_err = exc
                continue
            # only now (after core success) do we leave move mode and adopt the core state
            self._pending_move = False
            self._move_source_uid = -1
            self._move_target_uid = -1
            self._attach_parent_uid = int(target_uid)
            self._attach_node_id = str(nid)
            self._refresh_attach_text()
            self._apply_state(resp, toast="")
            if self._part_by_uid(uid) is not None:
                self._select_internal(uid, True)
                self._rebuild_prop_groups()
                self.inspectorChanged.emit()
            self._set_status(f"已移动 #{uid} → #{target_uid}.{nid} · 核心 rev {self._revision} · {self._analysis_delta or '分析未变化'}", "success")
            return True
        # core rejected every candidate: keep the document untouched and show its reason
        if last_err is not None:
            self._set_status(last_err.friendly(), "error")
        self.selectionChanged.emit()
        return False

    # ---- property editing
    def _commit_property(self, uid: int, key: str, value: Any) -> bool:
        if self.client is None or not self._service_ready:
            self._set_status("核心编辑服务未就绪：无法修改属性", "error")
            return False
        ok = self._run(lambda: self.client.set_property(uid, key, value), "")
        if ok:
            self._set_status(f"已设置 #{uid}.{key} = {value} · 核心 rev {self._revision} · {self._analysis_delta or '分析未变化'}", "success")
            self._rebuild_prop_groups()
            self.inspectorChanged.emit()
        return ok

    @Slot(int, str, float)
    def stepProperty(self, uid: int, key: str, direction: float) -> None:
        row = next((r for g in self._prop_groups for r in g["rows"] if r["key"] == key), None)
        if row is None or not row["editable"]:
            return
        cur = _num(row["value"]) or 0.0
        step = float(row["step"] or 0.05)
        val = cur + (step * (1.0 if float(direction) >= 0 else -1.0))
        lo, hi = _num(row["min"]), _num(row["max"])
        if lo is not None:
            val = max(lo, val)
        if hi is not None:
            val = min(hi, val)
        val = round(val, 6)
        if abs(val - cur) < 1e-9:
            return
        self._commit_property(uid, key, val)

    @Slot(int, str, float)
    def setPropertyFraction(self, uid: int, key: str, frac: float) -> None:
        """Set a bounded numeric property from a 0..1 bar click (uses schema min/max/step)."""
        row = next((r for g in self._prop_groups for r in g["rows"] if r["key"] == key), None)
        if row is None or not row["editable"]:
            return
        lo, hi = _num(row["min"]), _num(row["max"])
        if lo is None or hi is None or hi <= lo:
            return
        step = float(row["step"] or 0.05)
        raw = lo + (hi - lo) * max(0.0, min(1.0, float(frac)))
        val = lo + round((raw - lo) / step) * step
        val = max(lo, min(hi, round(val, 6)))
        self._commit_property(uid, key, val)

    @Slot(int, str)
    def togglePropertyBool(self, uid: int, key: str) -> None:
        row = next((r for g in self._prop_groups for r in g["rows"] if r["key"] == key), None)
        if row is None or not row["editable"]:
            return
        self._commit_property(uid, key, not bool(row["value"]))

    @Slot(int, str)
    def cyclePropertyOption(self, uid: int, key: str) -> None:
        row = next((r for g in self._prop_groups for r in g["rows"] if r["key"] == key), None)
        if row is None or not row["editable"] or not row["options"]:
            return
        opts = list(row["options"])
        cur = row["value"]
        try:
            idx = opts.index(cur)
        except ValueError:
            idx = -1
        self._commit_property(uid, key, opts[(idx + 1) % len(opts)])

    @Slot(int, str, str)
    def setPropertyText(self, uid: int, key: str, text: str) -> None:
        row = next((r for g in self._prop_groups for r in g["rows"] if r["key"] == key), None)
        if row is None or not row["editable"]:
            return
        kind = row["kind"]
        raw = str(text).strip()
        val: Any = raw
        if kind == "number":
            try:
                fval = float(raw)
            except ValueError:
                self._set_status(f"「{row['label']}」需要数值输入", "warning")
                return
            if not math.isfinite(fval):
                self._set_status(f"「{row['label']}」需要有限数值", "warning")
                return
            lo, hi = _num(row["min"]), _num(row["max"])
            step = _num(row["step"])
            if lo is not None and fval < lo - 1e-9:
                self._set_status(f"「{row['label']}」不能小于 {lo:g}（按 schema min 限制输入）", "warning")
                return
            if hi is not None and fval > hi + 1e-9:
                self._set_status(f"「{row['label']}」不能大于 {hi:g}（按 schema max 限制输入）", "warning")
                return
            base = lo if lo is not None else 0.0
            if step and step > 0:
                fval = base + round((fval - base) / step) * step
                fval = round(fval, 6)
                if lo is not None:
                    fval = max(lo, fval)
                if hi is not None:
                    fval = min(hi, fval)
            if step and abs(step - round(step)) < 1e-9 and float(fval).is_integer():
                val = int(fval)
            else:
                val = fval
        elif kind == "bool":
            val = raw.lower() in ("1", "true", "on", "开", "yes", "✓")
        elif kind == "enum":
            opts = row.get("options") or []
            if opts and raw not in opts:
                self._set_status(f"「{row['label']}」只能取：{' / '.join(str(o) for o in opts)}", "warning")
                return
            val = raw
        elif kind == "text":
            val = raw[:120]
        self._commit_property(uid, key, val)

    # ---- undo / redo / save / test flight / import
    @Slot()
    def undo(self) -> bool:
        return self._run(lambda: self.client.undo(), "已撤销（核心）") if self.client is not None else False

    @Slot()
    def redo(self) -> bool:
        return self._run(lambda: self.client.redo(), "已重做（核心）") if self.client is not None else False

    @Slot()
    def save(self) -> bool:
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法保存", "error")
            return False
        if self._doc_path is None or self._is_fixture:
            suggested = self._suggest_save_path()
            self._set_status(f"仓库夹具只读 / 新载具尚未保存：请使用「另存为」（建议路径 {suggested}）", "warning")
            return False
        ok = self._run(lambda: self.client.save(), "")
        if ok:
            self._saved_revision = self._revision
            self._dirty = False
            self.docChanged.emit()
            self._set_status(f"已保存原生包 {self._doc_path_text} · rev {self._revision}", "success")
        return ok

    def _suggest_save_path(self) -> str:
        name = (self._doc_label or "craft").strip().replace(" ", "_")
        out_dir = self.write_root / "crafts"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return str(out_dir / f"{name}.pcwcraft.json")

    @Slot(str)
    def saveAs(self, path: str) -> bool:
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法保存", "error")
            return False
        p = Path(str(path or "").strip().strip('"'))
        if not str(p):
            self._set_status("请输入另存为路径", "warning")
            return False
        if not p.is_absolute():
            p = (self.write_root / p).resolve()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self._set_busy(True)
        try:
            resp = self.client.save_as(p)
        except CraftServeError as exc:
            self._set_busy(False)
            self._set_status(exc.friendly(), "error")
            return False
        self._set_busy(False)
        self._doc_path = p
        self._saved_path = str(p)
        self._saved_revision = int(resp.get("revision", self._revision) or self._revision)
        self._apply_state(resp, update_delta=False)
        self.docChanged.emit()
        self._set_status(f"已另存为 {self._doc_path_text} · rev {self._revision}", "success")
        return True

    @Slot()
    def saveAsSuggested(self) -> bool:
        return self.saveAs(self._suggest_save_path())

    @Slot()
    def testFlight(self) -> bool:
        """Save first (never overwriting the repo fixture), then launch ``py -m pcw_ui.flight <path>``."""
        if not self._service_ready or self.client is None:
            self._set_status("核心编辑服务未就绪：无法试飞", "error")
            return False
        if self._validation_errors:
            self._set_status(f"核心校验有 {len(self._validation_errors)} 条错误：已阻止试飞（请先修正校验错误）", "error")
            return False
        target: Optional[Path] = None
        if self._doc_path is not None and not self._is_fixture:
            if self._dirty:
                if not self._run(lambda: self.client.save(), ""):
                    self._set_status("试飞前保存失败，已取消试飞", "error")
                    return False
                self._saved_revision = self._revision
                self._dirty = False
                self.docChanged.emit()
            target = self._doc_path
        else:
            # fixture / unsaved: save a copy into the user config dir (the fixture stays untouched)
            name = (self._doc_label or "craft").strip().replace(" ", "_") or "craft"
            target = self.write_root / "testflight" / f"{name}_testflight.pcwcraft.json"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            self._set_busy(True)
            try:
                resp = self.client.save_as(target)
            except CraftServeError as exc:
                self._set_busy(False)
                self._set_status(f"试飞前保存失败：{exc.friendly()}", "error")
                return False
            self._set_busy(False)
            self._saved_path = str(target)
            self._saved_revision = int(resp.get("revision", self._revision) or self._revision)
            self._apply_state(resp, update_delta=False)
            self.docChanged.emit()
        if target is None or not target.is_file():
            self._set_status("试飞前保存失败：未生成载具文件", "error")
            return False
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.repo_root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        args = ["-m", "pcw_ui.flight", str(target)]
        try:
            proc = subprocess.Popen([sys.executable] + args, cwd=str(self.repo_root), env=env)
            self._flight_proc = proc
        except Exception as exc:
            self._set_status(f"启动飞行器失败：{exc}", "error")
            return False
        self._flight_note = f"已启动飞行器：py -m pcw_ui.flight {target.name}（PID {getattr(proc, 'pid', '?')}）· 设计器保持运行"
        self.statusChanged.emit()
        self._set_status(f"已保存并启动试飞：{target.name}", "success")
        return True

    @Slot(str)
    def importJno(self, xml_path: str) -> bool:
        """JNO XML → native package via tools/pcwformats CLI → craft-serve open (UI never parses XML)."""
        if not self._service_ready:
            self._set_status("核心编辑服务未就绪：无法导入", "error")
            return False
        src = Path(str(xml_path or "").strip().strip('"'))
        if not src.is_absolute():
            src = (self.repo_root / src).resolve()
        if not src.is_file():
            self._set_status(f"找不到 JNO 文件：{src}", "error")
            return False
        out_dir = self.write_root / "imported"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        out = out_dir / (src.stem + ".pcwcraft.json")
        self._set_busy(True)
        ok, summary = run_pcwformats_import(src, out, root=self.repo_root)
        self._set_busy(False)
        if not ok:
            self._import_note = summary
            self._set_status(summary, "error")
            return False
        opened = self.openPath(out)
        if opened:
            self._import_note = f"JNO 导入（tools.pcwformats compile）→ {out.name} · {summary}"
            self._set_status(f"已导入 {src.name} 并由核心打开（{out.name}）", "success")
        return opened

    def _user_dir(self) -> Path:
        return self.write_root

    # ================================================================== gizmo/markers tick
    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = max(0.0, min(0.1, now - self._last_tick))
        self._last_tick = now
        if self._fresh_layout and not self._fitted_window and self._scene is not None:
            w, h = self._scene.screen_size()
            if w > 100 and h > 100 and (abs(w - self._width) > 24 or abs(h - self._height) > 24):
                self._fitted_window = True
                self._last_window = (int(w), int(h))
                new_defaults = design_panel_defaults(w, h)
                self.layout_store.defaults = copy.deepcopy(new_defaults)
                self.layout_store.panels = copy.deepcopy(new_defaults)
                self.layout.resetRequested.emit()
                self.viewChanged.emit()
        if self._scene is not None:
            self._scene.tick(dt)
            if now - getattr(self, "_last_fps_t", 0.0) > 0.5:
                self._last_fps_t = now
                try:
                    fps = self._scene.fps_current(1.0)
                except Exception:
                    fps = 0.0
                if fps > 0:
                    self._fps_text = f"FPS {fps:.0f}"
        if self._delete_armed_uid >= 0 and now > self._delete_armed_until:
            self._delete_armed_uid = -1

    def _get_fps_text(self) -> str:
        return getattr(self, "_fps_text", "FPS —")

    # ================================================================== input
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
                self._drag["mode"] = None
        except Exception:
            pass
        return False

    def qt_key_token(self, key: int, modifiers: Any = 0) -> str:
        return token_from_qt_key(int(key), _mod_bits(modifiers))

    @Slot()
    def beginTextEdit(self) -> None:
        self._text_capture = True
        self.input_state.clear()
        self._down_map.clear()

    @Slot()
    def endTextEdit(self) -> None:
        self._text_capture = False
        self.input_state.clear()
        self._down_map.clear()

    def _apply_rebind(self, token: str) -> None:
        action = self._rebind_action
        self._rebind_action = ""
        if token == "ESC":
            self._rebind_msg = "已取消改键"
            self.settingsChanged.emit()
            return
        ok, msg = self.settings.rebind(action, token)
        self._rebind_msg = (f"已绑定「{self.input_map.labels.get(action, action)}」→ {self.input_map.key_text(action)}" if ok else msg)
        self.settingsChanged.emit()
        self._set_status(self._rebind_msg, "success" if ok else "warning")

    def handleKeyPressed(self, key: int, modifiers: Any = 0, auto_repeat: bool = False) -> bool:
        token = self.qt_key_token(key, modifiers)
        if auto_repeat:
            self.input_state.repeat_ignored += 1
            return True
        if self._text_capture:
            return False  # let the QML TextInput receive the key; keys of the designer are paused
        if self._settings_open:
            if self._rebind_action and token:
                self._apply_rebind(token)
            elif token == "ESC":
                self.closeSettings()
            return True
        if self._help_open:
            if token in ("ESC", "H", "?"):
                self.closeHelp()
            return True
        if not token:
            return False
        if not self.input_state.key_down(token):
            return True
        self._down_map[int(key)] = token
        actions = self.input_map.pressed_actions([token], held=self.input_state.down)
        for action in sorted(actions):
            if action == "undo":
                self.undo()
            elif action in ("redo", "redo_alt"):
                self.redo()
            elif action == "save":
                self.save()
            elif action == "test_flight":
                self.testFlight()
            elif action == "focus":
                self.focusSelected()
            elif action == "reset_view":
                self.resetView()
            elif action == "delete_part":
                self.removeSelected()
            elif action == "toggle_panels":
                self.togglePanels()
            elif action == "escape":
                self.handleEscape()
        return True

    def handleKeyReleased(self, key: int, modifiers: Any = 0) -> bool:
        token = self._down_map.pop(int(key), None) or self.qt_key_token(key, modifiers)
        if token:
            self.input_state.key_up(token)
        return True

    @Slot()
    def handleEscape(self) -> None:
        if self._delete_prompt_uid >= 0:
            self.cancelDeletePrompt()
        elif self._pending_move:
            self.cancelMove()
        elif self._settings_open:
            self.closeSettings()
        elif self._help_open:
            self.closeHelp()
        elif self._stage_dirty:
            self.stageDiscard()
        elif self._selected_uid >= 0:
            self.clearSelection()

    # ---- mouse
    def _hud_hit(self, x: float, y: float) -> bool:
        if self._scene is None:
            return False
        w, h = self._scene.screen_size()
        m = qts.design_layout_metrics(w, h)
        rects = [(0.0, 0.0, float(w), float(m["topH"]))]
        for pid, _ in DESIGN_PANELS:
            st = self.layout_store.state(pid)
            if not st.get("visible", True):
                continue
            hh = 28.0 if st.get("collapsed", False) else float(st.get("h", 100))
            rects.append((float(st.get("x", 0)), float(st.get("y", 0)), float(st.get("w", 100)), hh))
        for rx, ry, rw, rh in rects:
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return True
        return False

    @Slot(float, float, str)
    def mousePress(self, x: float, y: float, button: str = "left") -> None:
        x, y = float(x), float(y)
        btn = str(button).lower()
        self.input_state.mouse_move(x, y)
        self.input_state.mouse_press(btn)
        if btn == "left":
            # left button = selection only (never orbits: task book v3 §9)
            self._drag.update({"mode": "pick", "button": btn, "sx": x, "sy": y, "lx": x, "ly": y, "moved": False, "travel": 0.0})
        elif btn == "right":
            self._drag.update({"mode": "orbit", "button": btn, "sx": x, "sy": y, "lx": x, "ly": y, "moved": False, "travel": 0.0})
        elif btn == "middle":
            self._drag.update({"mode": "pan", "button": btn, "sx": x, "sy": y, "lx": x, "ly": y, "moved": False, "travel": 0.0})

    @Slot(float, float)
    def mouseMove(self, x: float, y: float) -> None:
        x, y = float(x), float(y)
        self.input_state.mouse_move(x, y)
        mode = self._drag.get("mode")
        if mode is None or self._scene is None:
            return
        lx, ly = self._drag["lx"], self._drag["ly"]
        dx, dy = x - lx, y - ly
        self._drag["travel"] = self._drag.get("travel", 0.0) + math.hypot(dx, dy)
        if self._drag.get("travel", 0.0) > 4.0:
            self._drag["moved"] = True
        if mode == "orbit":
            self._scene.orbit(-dx * 0.25, dy * 0.18)
        elif mode == "pan":
            self._scene.pan(dx, dy)
        self._drag["lx"], self._drag["ly"] = x, y

    @Slot(float, float, str)
    def mouseRelease(self, x: float, y: float, button: str = "left") -> None:
        x, y = float(x), float(y)
        btn = str(button).lower()
        self.input_state.mouse_release(btn)
        mode = self._drag.get("mode")
        moved = bool(self._drag.get("moved", False))
        self._drag["mode"] = None
        if btn == "left" and mode == "pick" and not moved and not self._hud_hit(x, y) and self._scene is not None:
            uid = self._scene.pick(x, y)
            if uid is None:
                if self._pending_move:
                    self._set_status("未命中零件：请点击目标零件或接口节点（Esc 取消移动）", "warning")
                else:
                    self.clearSelection()
                return
            uid = int(uid)
            if self._pending_move:
                # first click on a target picks it as the move target and shows its
                # compatible / incompatible nodes; clicking a compatible node completes it
                self.selectPart(uid)
            else:
                self.selectPart(uid)

    @Slot(float, float, float)
    def mouseWheel(self, x: float, y: float, steps: float = 0.0) -> None:
        if self._scene is not None and not self._hud_hit(float(x), float(y)):
            self._scene.zoom(float(steps), float(x), float(y))

    @Slot(float, float)
    def mouseDoubleClick(self, x: float, y: float) -> None:
        if self._scene is None or self._hud_hit(float(x), float(y)):
            return
        uid = self._scene.pick(float(x), float(y))
        if uid is not None:
            self._select_internal(int(uid), False)
            self._scene.focus_part(int(uid))
            self.selectionChanged.emit()
            self.inspectorChanged.emit()
        else:
            self.resetView()

    # ---- camera / panels / overlays
    @Slot()
    def focusSelected(self) -> None:
        if self._scene is None:
            return
        if self._selected_uid >= 0 and self._scene.focus_part(self._selected_uid) is not None:
            self._set_status(f"已聚焦零件 #{self._selected_uid}", "info")
        else:
            self._scene.focus_rocket()
            self._set_status("已聚焦整箭", "info")

    @Slot()
    def resetView(self) -> None:
        if self._scene is not None:
            self._scene.reset_view(snap=False)

    @Slot(str)
    def setLibraryAndAdd(self, def_id: str) -> None:
        self.addPart(def_id)

    @Slot()
    def togglePanels(self) -> None:
        if self._panels_visible:
            self._saved_panel_visibility = [bool(self.layout_store.state(pid).get("visible", True)) for pid, _ in DESIGN_PANELS]
            for pid, _ in DESIGN_PANELS:
                self.layout_store.set(pid, {"visible": False})
            self._panels_visible = False
        else:
            for i, (pid, _) in enumerate(DESIGN_PANELS):
                self.layout_store.set(pid, {"visible": self._saved_panel_visibility[i] if i < len(self._saved_panel_visibility) else True})
            self._panels_visible = True
        self.layout_store.save()
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    @Slot(str)
    def togglePanel(self, pid: str) -> None:
        if pid not in [p for p, _ in DESIGN_PANELS]:
            return
        cur = bool(self.layout_store.state(pid).get("visible", True))
        self.layout_store.set(pid, {"visible": not cur})
        self.layout_store.save()
        self._panels_visible = any(bool(self.layout_store.state(p).get("visible", True)) for p, _ in DESIGN_PANELS)
        self.layout.resetRequested.emit()
        self.viewChanged.emit()

    @Slot()
    def showAllPanels(self) -> None:
        for pid, _ in DESIGN_PANELS:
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
        self._set_status("已恢复默认键位", "info")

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
    def toggleRings(self) -> None:
        """Designer has no flight rings; kept for the shared SettingsOverlay contract."""
        self._set_status("姿态双环仅在飞行器中使用；设计器视口不显示双环", "info")

    # ================================================================== introspection
    def diagnostics(self) -> Dict[str, Any]:
        cam = self._scene.camera_info() if (self._scene is not None and self._scene_ready) else {}
        return {
            "app": "design",
            "service_ready": self._service_ready,
            "service_status": self._service_status,
            "doc": self._doc_label,
            "path": self._doc_path_text,
            "revision": self._revision,
            "can_undo": self._can_undo,
            "can_redo": self._can_redo,
            "selected_uid": self._selected_uid,
            "attach": self._attach_text,
            "parts": len((self._craft or {}).get("parts", [])),
            "analysis": {"wet": (self._analysis or {}).get("wet_mass_kg"), "dry": (self._analysis or {}).get("dry_mass_kg"), "prop": (self._analysis or {}).get("propellant_kg"), "dv": (self._analysis or {}).get("delta_v_vac_m_s")},
            "validation": {"errors": len(self._validation_errors), "warnings": len(self._validation_warnings)},
            "camera": cam,
            "frames": self._scene.rendered_frames if self._scene is not None else 0,
            "fps": round(self._scene.fps_current(1.0), 2) if self._scene is not None else 0.0,
            "panels": {pid: self.layout_store.state(pid) for pid, _ in DESIGN_PANELS},
        }