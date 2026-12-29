"""PCWEngine v3 Launcher — ``py -m pcw_ui`` home window (no args).

The launcher is a thin, independent entry point: it never instantiates the designer or the
flight controller and never touches the simulation.  It prepares an input package (a blank
``pcw.craft/1`` for “新建设计”, the chosen native package for “打开”, or the ``tools.pcwformats``
CLI output for “导入 JNO”) and starts one of the two independent applications as a **child
process**:

* ``py -m pcw_ui.design <craft>``  (designer — edits via core craft-serve)
* ``py -m pcw_ui.flight <craft>``  (flight — core simulation)

The designer and flight applications share no mode controller; selecting an entry here only
chooses which process to launch.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView

from .design.craft_client import run_pcwformats_import
from .model.package import default_package_path

REPO_ROOT = Path(__file__).resolve().parent.parent
QML_DIR = Path(__file__).resolve().parent / "qml_launcher"


def blank_craft_dict(label: str = "新载具", scenario: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """New-design seed package: one capsule_mk1 root + Earth-pad scenario template.

    The core craft-serve requires ``craft.parts`` to be non-empty, so a brand-new vehicle seeds
    a single command capsule at the origin (pure package structure; mass / analysis are still
    computed only by the core when the designer opens it).
    """
    scen = scenario
    return {
        "format": "pcw.craft/1",
        "craft": {
            "name": "New",
            "label": label,
            "source": {"kind": "pcw-native"},
            "parts": [{
                "uid": 0, "def": "capsule_mk1", "name": "Capsule Mk1", "category": "command",
                "role": "command", "stage": None, "pos": [0.0, 0.0, 0.0], "rot": [1.0, 0.0, 0.0, 0.0],
                "size": [2.5, 2.5, 3.0], "fill": 1.0, "render": True, "crew": 0,
                "parent": None, "parent_node": None, "attach_node": None,
            }],
            "connections": [],
            "stages": [],
            "stage_plan": [],
            "warnings": [],
        },
        "scenario": scen or {},
    }


def user_config_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home())
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    p = Path(base) / "PCWEngine"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    root = str(REPO_ROOT)
    if root not in env.get("PYTHONPATH", "").split(os.pathsep):
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


class LauncherController(QObject):
    """View-model + process launcher for ``LauncherRoot.qml``."""

    viewChanged = Signal()
    statusChanged = Signal()

    def __init__(self, *, width: int = 1280, height: int = 720, show: bool = True, repo_root: Optional[Path] = None) -> None:
        super().__init__()
        self.repo_root = Path(repo_root) if repo_root is not None else REPO_ROOT
        self._width = int(width)
        self._height = int(height)
        p, _ = default_package_path(self.repo_root)
        self._craft_path = str(p)
        self._jno_path = str(self.repo_root / "fixtures" / "jno" / "__new__.xml")
        self._status_text = "选择入口：新建设计 / 打开原生载具 / 导入 JNO，然后选择用设计器或飞行器打开。"
        self._status_tone = "info"
        self._last_launch: Dict[str, Any] = {}
        self.launches: List[Dict[str, Any]] = []
        # evidence / smoke hooks (default: interactive detached child process)
        self.extra_args: List[str] = []
        self.sync_wait: bool = False

        self._view: Optional[QQuickView] = None
        self._grab_view: Optional[QQuickView] = None
        if show or QGuiApplication.instance() is not None:
            self._view = QQuickView()
            self._view.setResizeMode(QQuickView.SizeRootObjectToView)
            self._view.setTitle("PCWEngine")
            self._view.resize(int(width), int(height))
            ctx = self._view.rootContext()
            ctx.setContextProperty("backend", self)
            url = QUrl.fromLocalFile(str((QML_DIR / "LauncherRoot.qml").resolve()))
            self._view.setSource(url)
            if self._view.status() == QQuickView.Error:
                errs = "; ".join(e.toString() for e in self._view.errors())
                raise RuntimeError(f"Launcher QML load error ({url}): {errs}")
            if show:
                self._view.show()

    # ------------------------------------------------------------------ properties
    @Property(str, notify=statusChanged)
    def craftPath(self) -> str:
        return self._craft_path

    @Property(str, notify=statusChanged)
    def jnoPath(self) -> str:
        return self._jno_path

    @Property(str, notify=statusChanged)
    def statusText(self) -> str:
        return self._status_text

    @Property(str, notify=statusChanged)
    def statusTone(self) -> str:
        return self._status_tone

    @Property(str, notify=statusChanged)
    def lastCommandText(self) -> str:
        if not self._last_launch:
            return "尚未启动任何应用"
        m = self._last_launch
        return f"{m.get('app')} · {m.get('path')} · rc={m.get('returncode', 'running')} · {m.get('detail', '')}"

    @Property(str, constant=True)
    def repoText(self) -> str:
        return str(self.repo_root)

    def _set_status(self, text: str, tone: str = "info") -> None:
        self._status_text = str(text)
        self._status_tone = str(tone)
        self.statusChanged.emit()

    # ------------------------------------------------------------------ slots
    @Slot(str)
    def setCraftPath(self, path: str) -> None:
        self._craft_path = str(path or "").strip()
        self.statusChanged.emit()

    @Slot(str)
    def setJnoPath(self, path: str) -> None:
        self._jno_path = str(path or "").strip()
        self.statusChanged.emit()

    def resolve_path(self, text: str) -> Path:
        p = Path(str(text or "").strip())
        if not p.is_absolute():
            p = (self.repo_root / p).resolve()
        return p

    def launch_app(self, app: str, path: Path, *, extra_args: Optional[List[str]] = None, wait: bool = False, timeout: float = 90.0) -> Dict[str, Any]:
        """Start ``py -m pcw_ui.<app> <path>`` as a separate child process (never shared state)."""
        args = [sys.executable, "-m", f"pcw_ui.{app}", str(path)] + list(self.extra_args) + list(extra_args or [])
        wait = bool(wait or self.sync_wait)
        rec: Dict[str, Any] = {"app": app, "path": str(path), "args": args[1:], "returncode": None, "detail": ""}
        try:
            if wait:
                cp = subprocess.run(args, cwd=str(self.repo_root), env=_child_env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
                rec["returncode"] = int(cp.returncode)
                tail = ((cp.stdout or "") + "\n" + (cp.stderr or "")).strip().splitlines()
                rec["detail"] = (tail[-1][:240] if tail else "")
                rec["stdout_tail"] = tail[-8:]
                ok = cp.returncode == 0
                self._set_status(f"已启动 {app} 子进程（等待完成） · {path.name} · rc={cp.returncode}", "success" if ok else "danger")
            else:
                flags = 0
                if os.name == "nt":
                    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                cp = subprocess.Popen(args, cwd=str(self.repo_root), env=_child_env(), creationflags=flags if os.name == "nt" else 0, start_new_session=(os.name != "nt"))
                rec["returncode"] = None
                rec["pid"] = int(cp.pid)
                rec["detail"] = f"pid={cp.pid}"
                self._set_status(f"已独立启动 {app} 子进程 pid={cp.pid} · {path}", "success")
        except Exception as exc:  # noqa: BLE001
            rec["detail"] = f"启动失败：{exc}"
            self._set_status(f"启动 {app} 失败：{exc}", "danger")
        self._last_launch = rec
        self.launches.append(rec)
        self.statusChanged.emit()
        return rec

    @Slot()
    def newDesign(self) -> Dict[str, Any]:
        """Create a blank native pcw.craft/1 in the user config dir and open it in the designer."""
        out = user_config_dir() / "launcher_new_craft.pcwcraft.json"
        scenario = None
        try:
            tpl_path, _ = default_package_path(self.repo_root)
            tpl = json.loads(Path(tpl_path).read_text(encoding="utf-8"))
            scenario = tpl.get("scenario") if isinstance(tpl, dict) else None
        except Exception:
            scenario = None
        if not isinstance(scenario, dict):
            self._set_status("找不到原生场景模板（默认 pcw.craft/1 包），无法新建载具", "danger")
            return {}
        try:
            out.write_text(json.dumps(blank_craft_dict(scenario=scenario), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"无法写入新载具文件：{exc}", "danger")
            return {}
        self._craft_path = str(out)
        self.statusChanged.emit()
        return self.launch_app("design", out)

    @Slot()
    def openInDesigner(self) -> Dict[str, Any]:
        p = self.resolve_path(self._craft_path)
        if not p.is_file():
            self._set_status(f"原生载具文件不存在：{p}", "danger")
            return {}
        return self.launch_app("design", p)

    @Slot()
    def openInFlight(self) -> Dict[str, Any]:
        p = self.resolve_path(self._craft_path)
        if not p.is_file():
            self._set_status(f"原生载具文件不存在：{p}", "danger")
            return {}
        return self.launch_app("flight", p)

    @Slot()
    def importJno(self) -> Dict[str, Any]:
        """Compile a JNO XML through ``tools.pcwformats`` (never parsed in the UI) → open in designer."""
        xml = self.resolve_path(self._jno_path)
        if not xml.is_file():
            self._set_status(f"JNO XML 文件不存在：{xml}", "danger")
            return {}
        out_dir = user_config_dir() / "launcher_jno_import"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / (xml.stem + ".pcwcraft.json")
        try:
            res = run_pcwformats_import(xml, out, self.repo_root)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"JNO 导入（pcwformats CLI）失败：{exc}", "danger")
            return {}
        if not out.is_file():
            self._set_status(f"pcwformats 未产出原生包：{out}", "danger")
            return {}
        self._craft_path = str(out)
        self.statusChanged.emit()
        warns = res.get("warnings") if isinstance(res, dict) else None
        rec = self.launch_app("design", out)
        if warns:
            self._set_status(f"已导入 JNO → {out.name}（{len(warns)} 条警告，设计器内可查看）并启动设计器", "warning")
        return rec

    # ------------------------------------------------------------------ evidence / smoke
    def grab(self, path: Optional[str | Path] = None) -> Any:
        if self._view is None:
            return None
        img = self._view.grabWindow()
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            img.save(str(path))
        return img

    def pump(self, seconds: float = 0.2) -> None:
        app = QGuiApplication.instance()
        if app is None:
            return
        end = time.monotonic() + float(seconds)
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.004)

    def close(self) -> None:
        if self._view is not None:
            try:
                self._view.close()
                self._view.setSource(QUrl())
            except Exception:
                pass

    def diagnostics(self) -> Dict[str, Any]:
        return {
            "craft_path": self._craft_path,
            "jno_path": self._jno_path,
            "status": self._status_text,
            "tone": self._status_tone,
            "launches": list(self.launches),
        }


def run_launcher(argv: Optional[List[str]] = None) -> int:
    """``py -m pcw_ui`` entry: launcher home window with optional smoke / screenshot modes."""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="pcw_ui", description="PCWEngine launcher home (new design / open craft / import JNO → design or flight)")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--smoke", action="store_true", help="start the launcher, render, print diagnostics JSON and exit")
    ap.add_argument("--ui-smoke", default=None, help="like --smoke and save launcher_smoke.png into this dir")
    ap.add_argument("--frames", type=int, default=12)
    args = ap.parse_args(argv)

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine")
    ctrl = LauncherController(width=args.width, height=args.height, show=True)
    if args.smoke or args.ui_smoke:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        ctrl.pump(0.3)
        rep: Dict[str, Any] = {"ok": True, "diagnostics": ctrl.diagnostics()}
        if args.ui_smoke:
            out_dir = Path(args.ui_smoke)
            out_dir.mkdir(parents=True, exist_ok=True)
            shot = out_dir / "launcher_smoke.png"
            img = ctrl.grab(shot)
            rep["screenshot"] = str(shot)
            rep["image_size"] = [int(img.width()), int(img.height())] if img is not None else None
            (out_dir / "launcher_smoke.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            print(json.dumps(rep, ensure_ascii=False))
        ctrl.close()
        return 0
    rc = app.exec()
    ctrl.close()
    return int(rc)