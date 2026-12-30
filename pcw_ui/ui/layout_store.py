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
        out["z"] = max(3, int(p.get("z", out.get("z", 3))))
    except (TypeError, ValueError):
        pass
    snap = p.get("snap", out.get("snap", ""))
    out["snap"] = snap if snap in ("", "left", "right", "top") else ""
    return out


class LayoutStore:
    #: QML's full-screen scene mouse layer sits at z=2; floating panels must never go below it.
    MIN_PANEL_Z = 3

    def __init__(
        self,
        app: str,
        defaults: Dict[str, Dict[str, Any]],
        path: Optional[str | Path] = None,
        aliases: Optional[Dict[str, str]] = None,
    ) -> None:
        self.app = app
        # Sanitise defaults the same way persisted panels are sanitised (all floating panels
        # live above the scene mouse layer at z>=MIN_PANEL_Z; defaults with z 1/2 get lifted).
        self.defaults: Dict[str, Dict[str, Any]] = {
            str(k): _clean_panel(v, v) if isinstance(v, dict) else copy.deepcopy(v)
            for k, v in copy.deepcopy(defaults).items()
        }
        self.path: Path = Path(path) if path is not None else default_layout_path(app)
        # QML panels use v5_* ids while persisted/default keys stay short and stable.
        # Resolve both sides so every QML setPanel()/bringToFront() hits the real panel.
        self.aliases: Dict[str, str] = {}
        self._aliases_by_canonical: Dict[str, list[str]] = {}
        for alias, canonical in (aliases or {}).items():
            if canonical in self.defaults:
                self.aliases[str(alias)] = str(canonical)
                self._aliases_by_canonical.setdefault(str(canonical), []).append(str(alias))
        self.panels: Dict[str, Dict[str, Any]] = copy.deepcopy(self.defaults)
        self.dirty: bool = False

    def _resolve(self, pid: str) -> str:
        pid = str(pid)
        if pid in self.defaults:
            return pid
        alias = self.aliases.get(pid)
        if alias and alias in self.defaults:
            return alias
        if pid.startswith("v5_"):
            short = pid[3:]
            return short if short in self.defaults else ""
        return ""

    # ---- persistence
    def load(self) -> None:
        try:
            if self.path.is_file():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("panels"), dict):
                    merged: Dict[str, Dict[str, Any]] = {}
                    saved = data["panels"]
                    for pid, dflt in self.defaults.items():
                        raw = saved.get(pid)
                        if raw is None:
                            # accept a previously saved QML alias (e.g. v5_hp) for this panel
                            for alias in self._aliases_by_canonical.get(pid, []):
                                if alias in saved:
                                    raw = saved.get(alias)
                                    break
                        merged[pid] = _clean_panel(raw or {}, dflt) if isinstance(raw, dict) else copy.deepcopy(dflt)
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
        key = self._resolve(pid)
        if not key or key not in self.panels:
            return {}
        return copy.deepcopy(self.panels[key])

    def default_state(self, pid: str) -> Dict[str, Any]:
        key = self._resolve(pid)
        return copy.deepcopy(self.defaults.get(key, {}))

    def set(self, pid: str, patch: Dict[str, Any]) -> None:
        key = self._resolve(pid)
        if not key or key not in self.defaults or not isinstance(patch, dict):
            return
        cur = self.panels.get(key, copy.deepcopy(self.defaults[key]))
        cur = _clean_panel({**cur, **patch}, self.defaults[key])
        # Never let a hover/drag write drop a floating panel behind the scene mouse layer.
        cur["z"] = max(LayoutStore.MIN_PANEL_Z, int(cur.get("z", LayoutStore.MIN_PANEL_Z)))
        self.panels[key] = cur
        self.dirty = True

    def reset(self) -> None:
        self.panels = copy.deepcopy(self.defaults)
        self.dirty = True

    def bring_to_front(self, pid: str) -> int:
        key = self._resolve(pid)
        top = max((int(v.get("z", 0)) for v in self.panels.values()), default=0)
        if not key or key not in self.panels:
            # Unknown ids must keep their current stacking: never return 0 or lower them.
            return max(LayoutStore.MIN_PANEL_Z, top + 1)
        new_z = max(LayoutStore.MIN_PANEL_Z, top + 1)
        self.panels[key]["z"] = new_z
        self.dirty = True
        return new_z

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