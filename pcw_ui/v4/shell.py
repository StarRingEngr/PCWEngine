"""v4 single-window application shell: one QApplication + one QQuickView with page stack
home / design / flight.  Each page owns its controller; there is no shared mode controller."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Property, QEvent, QObject, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtWidgets import QApplication

from ..assets import factory as asset_factory
from ..render import qt_scene as qts
from ..ui import input_map as imap
from . import craft_protocol as cp

REPO_ROOT = Path(__file__).resolve().parents[2]
QML_V4_DIR = Path(__file__).resolve().parents[1] / "qml_v4"


def _user_config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else (Path.home() / ".config")) / "pcwengine"


class HomeController(QObject):
    stateChanged = Signal()
    toastPosted = Signal(str, str)

    def __init__(self, shell: "AppShell") -> None:
        super().__init__()
        self.shell = shell
        self._mock = bool(shell.mock)
        self._input_editing = False
        self._help_open = False
        self._about_open = False
        self._settings_open = False
        self._toast_text = ""
        self._toast_tone = "info"
        self._toast_serial = 0
        self._status = ""
        self._status_tone = "info"
        self._recent: List[str] = []
        self._load_recent()
        self._jno_default = str(REPO_ROOT / "fixtures" / "jno" / "__new__.xml")
        trainer = REPO_ROOT / "fixtures" / "crafts" / "trainer_v5.pcwcraft.json"
        self._default_path = str(trainer if trainer.is_file() else (_user_config_dir() / "MVP_v4_craft.pcwcraft.json"))

    # ---- props
    def _p_mock(self): return self._mock
    def _p_recent(self): return list(self._recent)
    def _p_help(self): return self._help_open
    def _p_about(self): return self._about_open
    def _p_settings(self): return self._settings_open
    def _p_toast_text(self): return self._toast_text
    def _p_toast_tone(self): return self._toast_tone
    def _p_toast_serial(self): return self._toast_serial
    def _p_status(self): return self._status
    def _p_status_tone(self): return self._status_tone
    def _p_jno_default(self): return self._jno_default
    def _p_default_path(self): return self._default_path
    def _p_service_hint(self):
        if self._mock:
            return "Mock 模式：使用 v4 适配层 + 确定性 mock 核心（非物理，仅测试演示）"
        exe = None
        try:
            exe = cp.locate_headless(None, REPO_ROOT)
        except Exception:
            exe = None
        if exe is None:
            return "真实核心未找到 pcw-headless：进入设计/飞行页将明确提示未就绪并禁用核心操作（可用 --mock 演示）"
        return f"真实核心二进制：{Path(exe).name}（设计器启动时调用 craft-serve catalog op；若 v4 服务未就绪会明确禁用）"

    mockMode = Property(bool, _p_mock, notify=stateChanged)
    recentFiles = Property("QVariantList", _p_recent, notify=stateChanged)
    helpOpen = Property(bool, _p_help, notify=stateChanged)
    aboutOpen = Property(bool, _p_about, notify=stateChanged)
    settingsOpen = Property(bool, _p_settings, notify=stateChanged)
    toastText = Property(str, _p_toast_text, notify=stateChanged)
    toastTone = Property(str, _p_toast_tone, notify=stateChanged)
    toastSerial = Property(int, _p_toast_serial, notify=stateChanged)
    statusText = Property(str, _p_status, notify=stateChanged)
    statusTone = Property(str, _p_status_tone, notify=stateChanged)
    jnoDefaultPath = Property(str, _p_jno_default, notify=stateChanged)
    defaultCraftPath = Property(str, _p_default_path, notify=stateChanged)
    serviceHint = Property(str, _p_service_hint, notify=stateChanged)
    inputEditing = Property(bool, lambda s: s._input_editing, notify=stateChanged)

    def _toast(self, text: str, tone: str = "info") -> None:
        self._toast_text = str(text)
        self._toast_tone = str(tone)
        self._toast_serial += 1
        self.toastPosted.emit(self._toast_text, self._toast_tone)

    def _set_status(self, text: str, tone: str = "info") -> None:
        self._status = str(text)
        self._status_tone = str(tone)
        self.stateChanged.emit()

    def _recent_path(self) -> Path:
        return _user_config_dir() / "recent_v4.json"

    def _load_recent(self) -> None:
        try:
            p = self._recent_path()
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self._recent = [str(x) for x in data if isinstance(x, str) and Path(x).is_file()][:8]
        except Exception:
            self._recent = []

    def _remember(self, path: str) -> None:
        p = str(Path(path).resolve())
        self._recent = [p] + [x for x in self._recent if x != p]
        self._recent = self._recent[:8]
        try:
            self._recent_path().parent.mkdir(parents=True, exist_ok=True)
            self._recent_path().write_text(json.dumps(self._recent, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass
        self.stateChanged.emit()

    def resolve_path(self, text: str) -> str:
        s = str(text or "").strip().strip('"')
        if not s:
            return ""
        p = Path(s)
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        return str(p)

    # ---- slots
    @Slot(bool)
    def setInputEditing(self, editing: bool) -> None:
        self._input_editing = bool(editing)
        self.stateChanged.emit()

    @Slot()
    def newDesign(self) -> None:
        self._remember_lock = False
        self.shell.goto("design", mock=self.shell.mock, open_path=None)

    @Slot(str)
    def openDesign(self, path: str) -> None:
        p = self.resolve_path(path)
        if not p or not Path(p).is_file():
            self._set_status(f"文件不存在：{path}", "error")
            self._toast(f"文件不存在：{path}", "error")
            return
        self._remember(p)
        self.shell.goto("design", mock=self.shell.mock, open_path=p)

    @Slot(str)
    def openFlight(self, path: str) -> None:
        p = self.resolve_path(path)
        if not p or not Path(p).is_file():
            self._set_status(f"文件不存在：{path}", "error")
            self._toast(f"文件不存在：{path}", "error")
            return
        self._remember(p)
        self.shell.goto("flight", mock=self.shell.mock, craft_path=p, from_design=False)

    @Slot(str)
    def importJno(self, path: str) -> None:
        p = self.resolve_path(path)
        if not p or not Path(p).is_file():
            self._set_status(f"JNO 文件不存在：{path}", "error")
            self._toast(f"JNO 文件不存在：{path}", "error")
            return
        self._set_status("正在通过 tools.pcwformats CLI 转换（UI 不解析 XML）…", "info")
        out_dir = _user_config_dir() / "launcher_jno_import"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / (Path(p).stem + ".pcwcraft.json")
        try:
            from ..design.craft_client import run_pcwformats_import
            ok, summary = run_pcwformats_import(p, out, root=REPO_ROOT)
        except Exception as exc:
            ok, summary = False, str(exc)
        if not ok or not out.is_file():
            self._set_status(f"JNO 导入失败：{summary}", "error")
            self._toast(f"JNO 导入失败：{summary}", "error")
            return
        self._remember(str(out))
        self._set_status(f"JNO 已转换为原生包：{out.name} · {summary}", "success")
        self._toast("JNO 已由 tools.pcwformats 转为原生包，正在设计页打开", "success")
        self.shell.goto("design", mock=self.shell.mock, open_path=str(out))

    @Slot()
    def toggleHelp(self) -> None:
        self._help_open = not self._help_open
        self._about_open = False
        self._settings_open = False
        self.stateChanged.emit()

    @Slot()
    def toggleAbout(self) -> None:
        self._about_open = not self._about_open
        self._help_open = False
        self._settings_open = False
        self.stateChanged.emit()

    @Slot()
    def toggleSettings(self) -> None:
        self._settings_open = not self._settings_open
        self._help_open = False
        self._about_open = False
        self.stateChanged.emit()

    @Slot()
    def closeOverlays(self) -> None:
        self._help_open = False
        self._about_open = False
        self._settings_open = False
        self.stateChanged.emit()

    @Slot()
    def quitApp(self) -> None:
        self.shell.close()

    def handleKeyPress(self, key: int, modifiers: int = 0, auto_repeat: bool = False) -> bool:
        if self._input_editing:
            return False
        if auto_repeat:
            return True
        if key == int(Qt.Key.Key_Escape.value):
            self.closeOverlays()
            return True
        if key == int(Qt.Key.Key_F1.value):
            self.toggleHelp()
            return True
        return False

    def handleKeyReleased(self, key: int, modifiers: int = 0) -> None:
        return


class AppShell(QObject):
    pageChanged = Signal()
    drainingChanged = Signal()
    _frameSignal = Signal()

    def __init__(self, *, mock: bool = False, width: int = 1440, height: int = 900, smoke: bool = False, smoke_out: Optional[str] = None, open_path: Optional[str] = None) -> None:
        super().__init__()
        self.mock = bool(mock)
        self.smoke = bool(smoke)
        self.smoke_out = smoke_out
        self._open_path = open_path
        self._page = "home"
        self._controller: Any = None
        self._home: Optional[HomeController] = None
        self._view: Optional[QQuickView] = None
        # PySide6 returns a wrapper for QQuickView.rootContext(); if that wrapper is
        # garbage-collected the QML context properties can disappear intermittently
        # (manifesting as "app is not defined" / null bindings).  Keep it alive for
        # the lifetime of the shell.
        self._root_ctx: Any = None
        self._app: Optional[QApplication] = None
        self._width = int(width)
        self._height = int(height)
        self._window_count_samples: List[Dict[str, Any]] = []
        self._smoke_result: Optional[Dict[str, Any]] = None
        self._switching = False
        self._teardown_log: List[Dict[str, Any]] = []
        self._closed_scenes: List[Any] = []
        self._shutdown_done = False
        self._draining = False

    # ---- properties for QML root
    page = Property(str, lambda s: s._page, notify=pageChanged)
    mockMode = Property(bool, lambda s: s.mock, constant=True)
    draining = Property(bool, lambda s: s._draining, notify=drainingChanged)

    @property
    def current_controller(self):
        return self._controller

    @property
    def home(self):
        return self._home

    @property
    def view(self):
        return self._view

    def _context(self):
        if self._view is None:
            return None
        if self._root_ctx is None:
            self._root_ctx = self._view.rootContext()
        return self._root_ctx

    def _set_ctx(self, controller: Any) -> None:
        """Bind a single atomic page context.  The legacy global `bridge` is always cleared;
        v4 pages pass `backend.scene.bridge` explicitly to Scene3D/RingsOverlay."""
        ctx = self._context()
        if ctx is None:
            return
        try:
            from .mesh import get_mesh_library
            ctx.setContextProperty("meshLab", get_mesh_library())
        except Exception:
            ctx.setContextProperty("meshLab", None)
        ctx.setContextProperty("app", self)
        ctx.setContextProperty("backend", controller)
        ctx.setContextProperty("bridge", None)
        if controller is not None and hasattr(controller, "scene") and controller.scene is not None:
            lay = controller.layout_bridge if hasattr(controller, "layout_bridge") else None
            ctx.setContextProperty("layout", lay)
            ctx.setContextProperty("metrics", dict(controller.scene._metrics or {}))
        else:
            ctx.setContextProperty("layout", None)
            ctx.setContextProperty("metrics", {})
        ctx.setContextProperty("assetBase", asset_factory.file_url(asset_factory.ASSET_DIR) + "/")

    # ---- page switching helpers
    @staticmethod
    def _flush_events(rounds: int = 3) -> None:
        app = QApplication.instance()
        if app is not None:
            for _ in range(rounds):
                app.processEvents()

    @staticmethod
    def _pump(rounds: int = 3, delay: float = 0.02) -> None:
        """Process events with short sleeps so the render thread can present frames."""
        import time as _t
        app = QApplication.instance()
        for _ in range(max(1, rounds)):
            if app is not None:
                app.processEvents()
            _t.sleep(delay)

    def _page_loader(self):
        view = self._view
        if view is None:
            return None
        try:
            root = view.rootObject()
            if root is None:
                return None
            return root.findChild(QObject, "pageLoader")
        except Exception:
            return None

    def _loader_item_loaded(self) -> bool:
        try:
            loader = self._page_loader()
            if loader is None:
                return False
            return loader.property("item") is not None
        except Exception:
            return False

    def _wait_page_unloaded(self) -> bool:
        """C1: old page must be fully unloaded before controller teardown / ctx rebind."""
        for _ in range(8):
            self._flush_events(2)
            if not self._loader_item_loaded():
                return True
        return not self._loader_item_loaded()

    def _wait_page_loaded(self, timeout_ms: Optional[int] = None) -> bool:
        if timeout_ms is not None:
            import time
            deadline = time.monotonic() + float(timeout_ms) / 1000.0
            while time.monotonic() < deadline:
                self._flush_events(1)
                if self._loader_item_loaded():
                    return True
                time.sleep(0.005)
            return self._loader_item_loaded()
        self._flush_events(3)
        return self._loader_item_loaded()

    def _teardown_controller(self, ctrl: Any) -> None:
        if ctrl is None:
            return
        rec: Dict[str, Any] = {"controller": type(ctrl).__name__, "frame_disconnected": None, "had_scene": False}
        try:
            if hasattr(ctrl, "clearKeys"):
                ctrl.clearKeys()
        except Exception:
            pass
        try:
            if hasattr(ctrl, "cancelDrag"):
                ctrl.cancelDrag()
        except Exception:
            pass
        scene = getattr(ctrl, "scene", None)
        if ctrl is not self._home:
            try:
                ctrl.shutdown()
            except Exception:
                rec["shutdown_error"] = True
        if scene is not None:
            rec["had_scene"] = True
            rec["frame_disconnected"] = not bool(getattr(scene, "frame_callback_connected", False))
            self._closed_scenes.append(scene)
        self._teardown_log.append(rec)

    # ---- page switching
    def goto(self, page: str, *, mock: Optional[bool] = None, open_path: Optional[str] = None, craft_path: Optional[str] = None, from_design: bool = False) -> None:
        """Switch pages from user/QML callbacks; deferred one tick so the caller returns first."""
        use_mock = self.mock if mock is None else bool(mock)
        QTimer.singleShot(0, lambda: self._goto_now(page, mock=use_mock, open_path=open_path, craft_path=craft_path, from_design=from_design))

    def _goto_now(self, page: str, *, mock: Optional[bool] = None, open_path: Optional[str] = None, craft_path: Optional[str] = None, from_design: bool = False) -> None:
        if self._switching:
            return
        self._switching = True
        try:
            page = page if page in ("home", "design", "flight") else "home"
            use_mock = self.mock if mock is None else bool(mock)
            old = self._controller
            # C1: unload old page BEFORE touching controller / context properties.
            self._page = ""
            self.pageChanged.emit()
            unloaded = self._wait_page_unloaded()
            # C2: tear down old controller (timers, driver signals, scene, frameSwapped slot).
            if old is not None:
                if old is self._home:
                    try:
                        old.clearKeys()
                    except Exception:
                        pass
                else:
                    self._teardown_controller(old)
                    try:
                        old.deleteLater()
                    except Exception:
                        pass
                self._controller = None
            # C3: clear all bindings while the page stack is empty; flush deferred deletes.
            self._set_ctx(None)
            self._flush_events(4)
            # C4: build the new controller against the empty stack, bind context, then load.
            ctrl: Any = None
            if page == "home":
                if self._home is None:
                    self._home = HomeController(self)
                ctrl = self._home
            elif page == "design":
                from .design_page import DesignPageController
                ctrl = DesignPageController(self, view=self._view, mock=use_mock, open_path=open_path, width=self._width, height=self._height)
            elif page == "flight":
                from .flight_page import FlightPageController
                ctrl = FlightPageController(self, view=self._view, mock=use_mock, craft_path=craft_path, from_design=from_design, width=self._width, height=self._height)
            self._controller = ctrl
            self._set_ctx(ctrl)
            self._flush_events(2)
            # C5: load new page via Loader (app.page binding), then resize/notify.
            self._page = page
            self.pageChanged.emit()
            self._wait_page_loaded()
            if self._controller is not None and hasattr(self._controller, "scene") and self._controller.scene is not None:
                try:
                    self._controller.scene.resize(self._width, self._height)
                except Exception:
                    pass
            if page in ("design", "flight") and self._controller is not None and hasattr(self._controller, "onPageResized"):
                try:
                    self._controller.onPageResized(self._width, self._height)
                except Exception:
                    pass
            if not unloaded:
                self._teardown_log.append({"page": page, "old_page_unloaded": False})
        finally:
            self._switching = False

    def trialFlight_from_design(self, path: str) -> None:
        self.goto("flight", mock=self.mock, craft_path=path, from_design=True)

    def launch_flight(self, path: str, *, from_design: bool = True) -> None:
        self.goto("flight", mock=self.mock, craft_path=path, from_design=from_design)

    @Slot()
    def togglePanels(self) -> None:
        if self._controller is not None and hasattr(self._controller, "togglePanels"):
            self._controller.togglePanels()

    # ---- window
    def start(self) -> int:
        app = QApplication.instance()
        if app is None:
            app = QApplication(sys.argv)
        self._app = app
        app.installEventFilter(self)
        view = QQuickView()
        self._view = view
        self._root_ctx = view.rootContext()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.setTitle("PCWEngine · v4")
        view.resize(self._width, self._height)
        self._home = HomeController(self)
        self._controller = self._home
        self._page = "home"
        self._set_ctx(self._home)
        root_file = QML_V4_DIR / "AppRoot.qml"
        view.setSource(QUrl.fromLocalFile(str(root_file)))
        if view.status() == QQuickView.Status.Error:
            errs = "\n".join(e.toString() for e in view.errors())
            print(f"[pcw_ui v4] QML load error:\n{errs}", file=sys.stderr)
            return 2
        view.show()
        if self._open_path and not self.smoke:
            op = self._open_path
            QTimer.singleShot(0, lambda: self._goto_now("design", mock=self.mock, open_path=op))
        if self.smoke:
            QTimer.singleShot(350, self._run_smoke)
        return app.exec()

    def close(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        # Load a tiny live Quick 3D viewport before the pages (and their Scene3D/View3D
        # resources) are unloaded; closing the window with a live View3D gives the Qt
        # Quick 3D window attachment a render context to drain its cleanup queue.
        if self._view is not None:
            self._draining = True
            try:
                self.drainingChanged.emit()
            except Exception:
                pass
            self._flush_events(2)
            try:
                self._view.update()
            except Exception:
                pass
            self._pump(3)
            self._flush_events(2)
            self._pump(3)
        # Unload the active QML page before tearing down controller/context so no stale
        # bindings can observe a cleared context.  (Switching pages already follows this order.)
        self._page = ""
        self.pageChanged.emit()
        self._wait_page_unloaded()
        old = self._controller
        self._controller = None
        if old is not None:
            if old is self._home:
                try:
                    old.clearKeys()
                except Exception:
                    pass
            else:
                self._teardown_controller(old)
                try:
                    old.deleteLater()
                except Exception:
                    pass
        self._set_ctx(None)
        self._flush_events(4)
        if self._view is not None:
            try:
                self._view.close()
            except Exception:
                pass
            self._flush_events(3)
            # Destroy the Quick view before the QApplication is torn down; otherwise
            # its QML root outlives the context properties and Qt evaluates bindings
            # against a null `app` during engine teardown ("Cannot read property 'page' of null").
            try:
                self._view.deleteLater()
            except Exception:
                pass
            self._view = None
            self._root_ctx = None
            self._flush_events(5)

    # ---- event filter: single keyboard router into active page controller
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        et = event.type()
        ctrl = self._controller
        if et in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if ctrl is None:
                return False
            editing = bool(getattr(ctrl, "_input_editing", False))
            if editing:
                return False
            # double check QML text focus
            try:
                fo = self._app.focusObject() if self._app is not None else None
                if fo is not None:
                    cn = fo.metaObject().className()
                    if "TextInput" in cn or "TextEdit" in cn or "TextField" in cn:
                        return False
            except Exception:
                pass
            key = int(event.key())
            mods = int(event.modifiers().value) if hasattr(event.modifiers(), "value") else int(event.modifiers())
            if et == QEvent.Type.KeyPress:
                if hasattr(ctrl, "handleKeyPressed"):
                    return bool(ctrl.handleKeyPressed(key, mods, bool(event.isAutoRepeat())))
            else:
                if hasattr(ctrl, "handleKeyReleased"):
                    ctrl.handleKeyReleased(key, mods)
                    return True
            return False
        if et in (QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate):
            if ctrl is not None and hasattr(ctrl, "clearKeys"):
                try:
                    ctrl.clearKeys()
                except Exception:
                    pass
            if ctrl is not None and hasattr(ctrl, "cancelDrag"):
                try:
                    ctrl.cancelDrag(rebuild=True)
                except Exception:
                    pass
            return False
        return False

    # ---- window count / smoke
    def visible_window_info(self) -> Dict[str, Any]:
        wins = []
        try:
            for w in QGuiApplication.topLevelWindows():
                if w.isVisible():
                    wins.append({"type": w.metaObject().className(), "title": w.title(), "width": w.width(), "height": w.height()})
        except Exception:
            pass
        widgets = []
        try:
            for w in QApplication.topLevelWidgets():
                if w.isVisible():
                    widgets.append({"type": w.metaObject().className(), "title": w.windowTitle()})
        except Exception:
            pass
        return {"visible_windows": len(wins), "windows": wins, "visible_top_level_widgets": len(widgets), "widgets": widgets}

    def sample_window_count(self, label: str) -> Dict[str, Any]:
        info = self.visible_window_info()
        info["label"] = label
        info["page"] = self._page
        self._window_count_samples.append(info)
        return info

    def _run_smoke(self) -> None:
        """Automated single-window smoke: home -> design(mock) -> build -> save -> flight -> planet -> home."""
        res: Dict[str, Any] = {"ok": False, "steps": [], "windows": []}
        try:
            def record(label: str) -> None:
                w = self.sample_window_count(label)
                res["windows"].append(w)
                res["steps"].append(label)

            record("home_loaded")
            use_mock = self.mock
            self._goto_now("design", mock=use_mock)
            QTimer.singleShot(350, lambda: self._smoke_design(res, record, use_mock))
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_design(self, res: Dict[str, Any], record: Any, use_mock: bool) -> None:
        try:
            record("design_loaded")
            ctrl = self._controller
            res["design_service_ready"] = bool(getattr(ctrl, "serviceReady", False))
            res["design_service_status"] = str(getattr(ctrl, "serviceStatus", ""))
            if use_mock and ctrl is not None and getattr(ctrl, "serviceReady", False):
                ctrl.buildDemoCraft()
                QTimer.singleShot(200, lambda: self._smoke_save(res, record))
            else:
                self._finish_smoke(res)
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_save(self, res: Dict[str, Any], record: Any) -> None:
        try:
            ctrl = self._controller
            path = str(_user_config_dir() / "smoke_v4_craft.pcwcraft.json")
            ctrl.saveAs(path)
            res["design_parts"] = len(ctrl.partsModel)
            res["saved_path"] = ctrl.savedPath
            path = ctrl.savedPath
            self._goto_now("flight", mock=True, craft_path=path, from_design=True)
            QTimer.singleShot(450, lambda: self._smoke_flight(res, record))
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_flight(self, res: Dict[str, Any], record: Any) -> None:
        try:
            record("flight_loaded")
            ctrl = self._controller
            res["flight_service_ready"] = bool(getattr(ctrl, "serviceReady", False))
            res["flight_service_status"] = str(getattr(ctrl, "serviceStatus", ""))
            if ctrl is not None and getattr(ctrl, "serviceReady", False):
                ctrl.handleKeyPressed(int(Qt.Key.Key_Space.value), 0, False)
                ctrl.advanceSim(1.0)
                self._flight_ctrl = ctrl
                QTimer.singleShot(200, lambda: self._smoke_planet(res, record))
            else:
                self._finish_smoke(res)
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_planet(self, res: Dict[str, Any], record: Any) -> None:
        try:
            ctrl = self._controller
            ctrl.setViewMode("planet")
            QTimer.singleShot(250, lambda: self._smoke_home(res, record))
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_home(self, res: Dict[str, Any], record: Any) -> None:
        try:
            ctrl = self._controller
            res["planet_mode"] = str(getattr(ctrl, "viewMode", ""))
            res["trajectory_ready"] = bool(getattr(ctrl, "trajectoryReady", False))
            record("planet_view")
            self._goto_now("home")
            QTimer.singleShot(200, lambda: self._smoke_done(res, record))
        except Exception as exc:
            res["error"] = str(exc)
            self._finish_smoke(res)

    def _smoke_done(self, res: Dict[str, Any], record: Any) -> None:
        record("home_return")
        res["single_top_level_window"] = all(w.get("visible_windows", 0) <= 1 and w.get("visible_top_level_widgets", 0) == 0 for w in res["windows"])
        res["visible_window_counts"] = [w.get("visible_windows", 0) for w in res["windows"]]
        res["ok"] = bool(
            res.get("single_top_level_window")
            and res.get("design_service_ready")
            and (res.get("design_parts", 0) >= 3 if res.get("design_service_ready") else True)
            and res.get("flight_service_ready")
            and res.get("trajectory_ready")
        )
        self._finish_smoke(res)

    def _finish_smoke(self, res: Dict[str, Any]) -> None:
        self._smoke_result = res
        try:
            if self.smoke_out:
                Path(self.smoke_out).parent.mkdir(parents=True, exist_ok=True)
                Path(self.smoke_out).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(res, ensure_ascii=False))
        finally:
            self.close()
            if self._app is not None:
                self._app.quit()

    def smoke_result(self) -> Optional[Dict[str, Any]]:
        return self._smoke_result


def run_app(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    mock = cp.mock_mode_requested(argv) or "--mock" in argv
    smoke = "--smoke" in argv
    smoke_out = None
    width, height = 1440, 900
    if "--smoke-out" in argv:
        try:
            smoke_out = argv[argv.index("--smoke-out") + 1]
        except Exception:
            smoke_out = None
    if "--size" in argv:
        try:
            wh = argv[argv.index("--size") + 1]
            width, height = (int(x) for x in wh.lower().split("x"))
        except Exception:
            pass
    open_path = parse_open_arg(argv)
    app = QApplication.instance()
    if app is None:
        app = QApplication(argv)
    shell = AppShell(mock=mock, width=width, height=height, smoke=smoke, smoke_out=smoke_out, open_path=open_path)
    return shell.start()


def parse_open_arg(argv: List[str]) -> Optional[str]:
    """Optional positional craft path (``py -m pcw_ui [path]``) opens directly in design."""
    skip_next = False
    for a in argv[1:]:
        if skip_next:
            skip_next = False
            continue
        if a in ("--smoke-out", "--size"):
            skip_next = True
            continue
        if a.startswith("-"):
            continue
        return a
    return None