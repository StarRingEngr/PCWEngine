"""Floating-panel layout persistence (v3) — pure Python store + optional Qt bridge.

Each application (``design`` / ``flight``) keeps its own layout file in the user config
directory (``%APPDATA%/PCWEngine/layout_design.json`` / ``layout_flight.json`` on Windows,
``~/.config/pcwengine/...`` elsewhere):

```json
{
  "version": 1,
  "app": "flight",
  "panels": {
    "telemetry": {"x": 16, "y": 76, "w": 300, "h": 360, "collapsed": false, "visible": true, "z": 3, "snap": "left"}
  }
}
```

The store validates / clamps geometry on load (missing or corrupt entries fall back to the
defaults, never blocking startup).  Qt is optional: :class:`LayoutBridge` is only usable
when PySide6 is importable.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

try:  # optional dependency for tests running without Qt
    from PySide6.QtCore import Property, QObject, Signal, Slot
except Exception:  # pragma: no cover - non-Qt environments
    QObject = object  # type: ignore
    Property = None  # type: ignore
    Signal = None  # type: ignore
    Slot = lambda *a, **k: (lambda f: f)  # type: ignore


def default_layout_path(app: str) -> Path:
    name = f"layout_{app}.json"
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "PCWEngine" / name
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "pcwengine" / name


def _clean_panel(p: Dict[str, Any], default: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(default)
    if not isinstance(p, dict):
        return out
    for key in ("x", "y", "w", "h"):
        try:
            if key in p and p[key] is not None:
                out[key] = float(p[key])
        except (TypeError, ValueError):
            pass
    for key in ("collapsed", "visible"):
        if key in p:
            out[key] = bool(p[key])
    try:
        out["z"] = max(0, int(p.get("z", out.get("z", 0))))
    except (TypeError, ValueError):
        pass
    snap = p.get("snap", out.get("snap", ""))
    out["snap"] = snap if snap in ("", "left", "right", "top") else ""
    return out


class LayoutStore:
    def __init__(self, app: str, defaults: Dict[str, Dict[str, Any]], path: Optional[str | Path] = None) -> None:
        self.app = app
        self.defaults: Dict[str, Dict[str, Any]] = copy.deepcopy(defaults)
        self.path: Path = Path(path) if path is not None else default_layout_path(app)
        self.panels: Dict[str, Dict[str, Any]] = copy.deepcopy(defaults)
        self.dirty: bool = False

    # ---- persistence
    def load(self) -> None:
        try:
            if self.path.is_file():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("panels"), dict):
                    merged: Dict[str, Dict[str, Any]] = {}
                    saved = data["panels"]
                    for pid, dflt in self.defaults.items():
                        merged[pid] = _clean_panel(saved.get(pid, {}), dflt) if pid in saved else copy.deepcopy(dflt)
                    # keep unknown panels out (only known ids are persisted)
                    self.panels = merged
        except Exception:
            self.panels = copy.deepcopy(self.defaults)

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"version": 1, "app": self.app, "panels": self.panels}
            fd, tmp = tempfile.mkstemp(prefix=f"layout_{self.app}_", suffix=".json", dir=str(self.path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            self.dirty = False
            return True
        except Exception:
            return False

    # ---- panel state
    def state(self, pid: str) -> Dict[str, Any]:
        if pid not in self.panels:
            return {}
        return copy.deepcopy(self.panels[pid])

    def default_state(self, pid: str) -> Dict[str, Any]:
        return copy.deepcopy(self.defaults.get(pid, {}))

    def set(self, pid: str, patch: Dict[str, Any]) -> None:
        if pid not in self.defaults or not isinstance(patch, dict):
            return
        cur = self.panels.get(pid, copy.deepcopy(self.defaults[pid]))
        cur = _clean_panel({**cur, **patch}, self.defaults[pid])
        self.panels[pid] = cur
        self.dirty = True

    def reset(self) -> None:
        self.panels = copy.deepcopy(self.defaults)
        self.dirty = True

    def bring_to_front(self, pid: str) -> int:
        if pid not in self.panels:
            return 0
        top = max((int(v.get("z", 0)) for v in self.panels.values()), default=0)
        self.panels[pid]["z"] = top + 1
        self.dirty = True
        return top + 1

    def to_dict(self) -> Dict[str, Any]:
        return {"version": 1, "app": self.app, "panels": copy.deepcopy(self.panels)}


if Property is not None:

    class LayoutBridge(QObject):
        """QML-facing bridge around :class:`LayoutStore`."""

        stateChanged = Signal(str)
        resetRequested = Signal()
        saved = Signal()

        def __init__(self, store: LayoutStore, parent: Any = None) -> None:
            super().__init__(parent)
            self.store = store
            self.store.load()

        @Slot(str, result="QVariantMap")
        def panelState(self, pid: str) -> Dict[str, Any]:
            return self.store.state(pid)

        @Slot(str, result="QVariantMap")
        def defaultState(self, pid: str) -> Dict[str, Any]:
            return self.store.default_state(pid)

        @Slot(str, "QVariantMap")
        def setPanel(self, pid: str, patch: Any) -> None:
            self.store.set(pid, dict(patch))
            self.stateChanged.emit(pid)

        @Slot(str, result=int)
        def bringToFront(self, pid: str) -> int:
            z = self.store.bring_to_front(pid)
            self.stateChanged.emit(pid)
            return z

        @Slot()
        def save(self) -> None:
            self.store.save()
            self.saved.emit()

        @Slot()
        def resetLayout(self) -> None:
            self.store.reset()
            self.store.save()
            self.resetRequested.emit()

        def _get_path(self) -> str:
            return str(self.store.path)

        layoutPath = Property(str, _get_path, notify=saved)

else:  # pragma: no cover

    class LayoutBridge:  # type: ignore
        def __init__(self, *a: Any, **k: Any) -> None:
            raise RuntimeError("PySide6 is required for LayoutBridge")