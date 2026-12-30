"""Real-core UI fix evidence: real desktop window + real QTest mouse drags.

Captures:
  1) flight page left floating panel (`v5_hp` -> canonical `hp`) dragged 3 times in a row
     via QTest mouse press/move/release on the real QQuickWindow; checks z stays >= 3,
     every drag changes x/y, and the layout file persists the last position.
  2) design page 3D radius handle dragged with the real mouse; while the button is still
     held, compares left inspector fields / right analysis summary / 3D handle label /
     selectedInfo against the live preview part, takes a screenshot; then releases and
     checks the final real-core values replace the preview.

Run:  D:\\app\\Python312\\python.exe pcw_ui\\real_evidence_ui_fix.py
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# Qt Quick threaded render loop deadlocks with synchronous QTest mouse moves on this host;
# the basic render loop still renders the real QQuickWindow but lets real drag events flow.
os.environ.setdefault("QSG_RENDER_LOOP", "basic")
OUT = ROOT / "reports" / "structural_v7"
SHOTS = OUT / "screenshots"
STATE = OUT / "ui_fix_state"


def wj(name: str, data: Any) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class MsgCap:
    def __init__(self) -> None:
        self.warnings: List[str] = []
        self.errors: List[str] = []
        self.pyexc: List[str] = []

    def install(self) -> None:
        from PySide6.QtCore import qInstallMessageHandler, QtMsgType
        cap = self

        def h(mode, ctx, msg):
            t = str(msg)
            (cap.warnings if mode == QtMsgType.QtWarningMsg else (cap.errors if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) else cap.warnings)).append(t)
            try:
                sys.stderr.write(t + "\n")
            except Exception:
                pass
        qInstallMessageHandler(h)

        def eh(et, ev, tb):
            cap.pyexc.append("".join(traceback.format_exception(et, ev, tb)))
        sys.excepthook = eh

    def summary(self) -> Dict[str, Any]:
        return {
            "warning_count": len(self.warnings), "error_count": len(self.errors),
            "python_exception_count": len(self.pyexc),
            "warnings": self.warnings[-40:], "errors": self.errors[-40:], "python_exceptions": self.pyexc[-5:],
        }


def settle(ms: int = 250) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()


def snap(sh, name: str, ms: int = 320) -> Dict[str, Any]:
    SHOTS.mkdir(parents=True, exist_ok=True)
    settle(ms)
    p = SHOTS / f"{name}.png"
    img = sh.view.grabWindow()
    ok = bool(img is not None and not img.isNull() and img.save(str(p)))
    return {"name": name, "file": f"screenshots/{name}.png", "ok": ok,
            "width": int(img.width()) if img else 0, "height": int(img.height()) if img else 0}


def _qt_press(app, view, x: float, y: float) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(round(x)), int(round(y))))
    app.processEvents()
    time.sleep(0.06)
    app.processEvents()


def _qt_move(app, view, p0: Tuple[float, float], p1: Tuple[float, float], steps: int = 10) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    for i in range(1, steps + 1):
        p = QPoint(int(round(p0[0] + (p1[0] - p0[0]) * i / steps)),
                   int(round(p0[1] + (p1[1] - p0[1]) * i / steps)))
        try:
            QTest.mouseMove(view, p)
        except Exception:
            QTest.mouseMove(view, p, 8)
        app.processEvents()
        time.sleep(0.018)


def _qt_release(app, view, x: float, y: float) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(x)), int(round(y))))
    app.processEvents()
    time.sleep(0.08)
    app.processEvents()


def _field_value(ctrl, key: str) -> Any:
    for g in ctrl.inspectorGroups or []:
        for f in list(g.get("fields") or []) + list(g.get("items") or []):
            if str(f.get("key")) == str(key):
                return f.get("value")
    return None


def _summary_rows(ctrl) -> Dict[str, str]:
    return {str(r.get("label")): str(r.get("value")) for r in (ctrl.summaryRows or []) if isinstance(r, dict)}


class UiFixSuite:
    def __init__(self, sh, cap: MsgCap, app) -> None:
        self.sh = sh
        self.cap = cap
        self.app = app
        self.res: Dict[str, Any] = {
            "label": "real_core_v7_ui_fix: real pcw-headless + real desktop window + QTest mouse drags",
            "real_core": True,
            "screenshots": {},
            "checks": {},
            "t0": time.time(),
        }
        self.craft = STATE / "ui_fix_design.pcwcraft.json"
        self.dctrl = None
        self.fctrl = None
        self.n = 0

    def dbg(self, msg: str) -> None:
        try:
            print(f"[ui fix evidence] {msg}", flush=True)
        except Exception:
            pass

    def fail(self, msg: str) -> None:
        self.res["ok"] = False
        self.res["error"] = msg
        self.res["qt_messages"] = self.cap.summary()
        wj("ui_fix_evidence.json", self.res)
        self.finish()

    def diag(self) -> Dict[str, Any]:
        d = getattr(self.fctrl, "_derived", {}) or {}
        return d

    # ------------------------------------------------------------ design page
    def start(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("design", mock=False)
            QTimer.singleShot(250, self._poll_design)
        except BaseException:
            self.fail(traceback.format_exc())

    def _poll_design(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.sh._controller
            self.n += 1
            ready = bool(getattr(c, "serviceReady", False)) if c is not None else False
            if (ready and getattr(c, "partsModel", None)) or self.n > 80:
                self.dctrl = c
                self.res["design_service_ready"] = ready
                self.dbg(f"design ready={ready}")
                if not ready:
                    self.fail("real craft-serve design service not ready")
                    return
                c.newCraft()
                self.dbg("newCraft ok")
                c.buildDemoCraft()
                self.dbg("buildDemoCraft ok")
                STATE.mkdir(parents=True, exist_ok=True)
                c.saveAs(str(self.craft))
                self.dbg("saveAs ok")
                tank_uid = next(int(p["uid"]) for p in c.partsModel if p.get("def") == "tank_steel_kerolox")
                self.tank_uid = tank_uid
                c.selectPart(tank_uid)
                c._refresh_overlays()
                self.dbg("handles=" + str([x.get("kind") for x in c._v5_handles]))
                settle(200)
                QTimer.singleShot(250, self._design_drag_start)
            else:
                QTimer.singleShot(120, self._poll_design)
        except BaseException:
            self.fail(traceback.format_exc())

    def _design_drag_start(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.dctrl
            h = next(x for x in c._v5_handles if str(x.get("kind")) == "radius_top" and not x.get("locked"))
            p0 = c._selected_part()
            self.drag_handle = dict(h)
            self.rt0 = float(p0.get("r_top_m", 0.0))
            self.base_summary = _summary_rows(c)
            self.base_left = {
                "r_top_m": _field_value(c, "r_top_m"),
                "mean_diameter_m": _field_value(c, "mean_diameter_m") if _field_value(c, "mean_diameter_m") is not None else _field_value(c, "mean_diameter"),
                "capacity_kg": _field_value(c, "capacity_kg"),
                "dry_mass_kg": _field_value(c, "dry_mass_kg"),
            }
            vx, vy = float(h["x"]) - float(h["x0"]), float(h["y"]) - float(h["y0"])
            n = max(1e-6, math.hypot(vx, vy))
            self.drag_from = (float(h["x"]), float(h["y"]))
            self.drag_to = (float(h["x"]) + vx / n * 34.0, float(h["y"]) + vy / n * 34.0)
            self.res["design_drag_before"] = {
                "tank_uid": self.tank_uid, "handle_kind": str(h.get("kind")),
                "handle_screen": [round(v, 2) for v in self.drag_from],
                "handle_label": str(h.get("label")), "r_top_m": self.rt0,
                "left": self.base_left, "right": self.base_summary,
            }
            _qt_press(self.app, self.sh.view, *self.drag_from)
            mode = c._drag.get("mode")
            self.dbg(f"pressed at {self.drag_from} mode={mode}")
            self.res["design_drag_pressed_mode"] = mode
            if mode != "handle":
                self.fail(f"real mouse press did not start a handle drag: mode={mode!r} at {self.drag_from}")
                return
            settle(150)
            self.app.processEvents()
            _qt_move(self.app, self.sh.view, self.drag_from, self.drag_to, steps=16)
            self.dbg(f"moved mid-drag preview_active={c._preview_parts is not None} r_top={c._selected_part().get('r_top_m')}")
            self.res["design_drag_method"] = "QTest.mousePress/Move/Release on real QQuickWindow"
            self.dbg("moved mid-drag")
            QTimer.singleShot(260, self._design_drag_mid)
        except BaseException:
            self.fail(traceback.format_exc())

    def _design_drag_mid(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.dctrl
            prev = c._selected_part() or {}
            rt1 = float(prev.get("r_top_m", 0.0))
            md = _field_value(c, "mean_diameter_m")
            if md is None:
                md = _field_value(c, "mean_diameter")
            left = {
                "r_top_m": _field_value(c, "r_top_m"),
                "mean_diameter_m": md,
                "capacity_kg": _field_value(c, "capacity_kg"),
                "dry_mass_kg": _field_value(c, "dry_mass_kg"),
            }
            right = _summary_rows(c)
            lh = next((x for x in c._v5_handles if str(x.get("kind")) == "radius_top"), {})
            selected_info = dict(c.selectedInfo or {})
            shot = snap(self.sh, "ui_fix_design_drag_sync", ms=180)
            self.res["screenshots"]["ui_fix_design_drag_sync"] = shot
            sync = {
                "preview_active": c._preview_parts is not None,
                "preview_part": {k: prev.get(k) for k in (
                    "uid", "r_bottom_m", "r_top_m", "height_m", "dry_mass_kg",
                    "propellant_capacity_kg", "propellant_mass_kg", "wet_mass_kg", "mass_kg")},
                "r_before": self.rt0, "r_during": rt1,
                "left_inspector": left,
                "right_summary_rows": right,
                "handle_label": str(lh.get("label")) if lh else "",
                "selected_info": {k: selected_info.get(k) for k in ("r_top_m", "r_bottom_m", "height_m")},
                "left_r_top_matches_preview": bool(left["r_top_m"] is not None and abs(float(left["r_top_m"]) - rt1) < 1e-3),
                "mean_diameter_matches_preview": bool(md is not None and abs(float(md) - (float(prev.get("r_bottom_m", 0.0)) + rt1)) < 1e-3),
                "selected_info_matches_preview": bool(selected_info.get("r_top_m") is not None and abs(float(selected_info.get("r_top_m")) - rt1) < 1e-3),
                "handle_label_matches_preview": bool(lh and f"{rt1:.2f}" in str(lh.get("label", ""))),
                "right_summary_changed": bool(right != self.base_summary),
                "right_dry": right.get("干重"), "right_wet": right.get("湿重"),
                "right_prop_capacity": right.get("推进剂质量/容量"),
                "left_capacity_positive": bool(left["capacity_kg"] is not None and float(left["capacity_kg"]) > 0.0),
                "left_dry_positive": bool(left["dry_mass_kg"] is not None and float(left["dry_mass_kg"]) > 0.0),
            }
            self.res["checks"]["design_drag_sync"] = sync
            self.mid_ok = bool(
                sync["preview_active"] and rt1 > self.rt0 + 0.01 and sync["left_r_top_matches_preview"]
                and sync["selected_info_matches_preview"] and sync["handle_label_matches_preview"]
                and sync["right_summary_changed"] and sync["left_capacity_positive"] and sync["left_dry_positive"]
                and (sync["mean_diameter_matches_preview"] if md is not None else True)
            )
            # release the real mouse button at the drag end; core recomputes final values
            _qt_release(self.app, self.sh.view, *self.drag_to)
            self.dbg("released design drag")
            QTimer.singleShot(420, self._design_after_release)
        except BaseException:
            self.fail(traceback.format_exc())

    def _design_after_release(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.dctrl
            final_part = next(p for p in c._analysis_parts() if int(p["uid"]) == self.tank_uid)
            final_dry = float(c._analysis.get("dry_mass_kg", 0.0))
            left_rt = _field_value(c, "r_top_m")
            right = _summary_rows(c)
            checks = self.res["checks"]["design_drag_sync"]
            after = {
                "preview_cleared": c._preview_parts is None and c._preview_com is None,
                "core_r_top_m": float(final_part.get("r_top_m", 0.0)),
                "left_r_top_m": left_rt,
                "left_matches_core": bool(left_rt is not None and abs(float(left_rt) - float(final_part.get("r_top_m", 0.0))) < 1e-3),
                "core_dry_mass_kg": final_dry,
                "right_dry": right.get("干重"),
                "right_prop_capacity": right.get("推进剂质量/容量"),
                "right_part_row": next((str(r.get("value")) for r in c.summaryRows if str(r.get("label", "")).startswith(f"#{self.tank_uid} ")), ""),
            }
            self.res["checks"]["design_after_release"] = after
            self.res["screenshots"]["ui_fix_design_after_release"] = snap(self.sh, "ui_fix_design_after_release", ms=150)
            self.after_ok = bool(checks and after["preview_cleared"] and after["left_matches_core"])
            self.dbg("design after release ok=" + str(self.after_ok))
            QTimer.singleShot(150, self._goto_flight)
        except BaseException:
            self.fail(traceback.format_exc())

    # ------------------------------------------------------------ flight page
    def _goto_flight(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("flight", mock=False, craft_path=str(self.craft), from_design=False)
            self.n = 0
            QTimer.singleShot(250, self._poll_flight)
        except BaseException:
            self.fail(traceback.format_exc())

    def _poll_flight(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.sh._controller
            self.n += 1
            ready = bool(getattr(c, "serviceReady", False)) if c is not None else False
            d = getattr(c, "_derived", {}) or {}
            if (ready and d.get("attitude") and d.get("position_frame_m")) or self.n > 80:
                self.fctrl = c
                self.res["flight_service_ready"] = ready
                self.dbg(f"flight ready={ready} tick={d.get('tick')}")
                if not ready:
                    self.fail("real pcw-headless flight service not ready")
                    return
                try:
                    if not getattr(c, "_paused", False):
                        c.togglePause()
                except Exception:
                    pass
                settle(180)
                QTimer.singleShot(220, lambda: self._flight_drag_round(0, []))
            else:
                QTimer.singleShot(100, self._poll_flight)
        except BaseException:
            self.fail(traceback.format_exc())

    def _flight_drag_round(self, idx: int, records: List[Dict[str, Any]]) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.fctrl
            before = dict(c._layout.store.state("hp"))
            x0 = float(before.get("x", 14.0)) + float(before.get("w", 292.0)) * 0.45
            y0 = float(before.get("y", 58.0)) + 14.0
            # Move right/down within the center window; avoid edge-snap thresholds.
            p0 = (x0, y0)
            p1 = (x0 + 150.0, y0 + 34.0)
            _qt_press(self.app, self.sh.view, *p0)
            _qt_move(self.app, self.sh.view, p0, p1, steps=12)
            settle(70)
            _qt_release(self.app, self.sh.view, *p1)
            settle(220)
            after = dict(c._layout.store.state("hp"))
            rec = {
                "round": idx + 1, "from": [round(p0[0], 1), round(p0[1], 1)], "to": [round(p1[0], 1), round(p1[1], 1)],
                "before": {k: before.get(k) for k in ("x", "y", "w", "h", "z", "snap")},
                "after": {k: after.get(k) for k in ("x", "y", "w", "h", "z", "snap")},
                "moved": bool(abs(float(after.get("x", 0)) - float(before.get("x", 0))) > 10.0),
                "z_ok": int(after.get("z", 0)) >= 3,
            }
            records.append(rec)
            self.dbg(f"flight drag {idx+1}: {rec['before']} -> {rec['after']}")
            self.res["checks"]["flight_panel_drags"] = records
            if idx + 1 < 3:
                QTimer.singleShot(160, lambda: self._flight_drag_round(idx + 1, records))
            else:
                QTimer.singleShot(220, self._flight_finish)
        except BaseException:
            self.fail(traceback.format_exc())

    def _flight_finish(self) -> None:
        try:
            c = self.fctrl
            recs = self.res["checks"]["flight_panel_drags"]
            self.res["screenshots"]["ui_fix_flight_panel_3drags"] = snap(self.sh, "ui_fix_flight_panel_3drags", ms=220)
            lp = c._layout.store.path
            saved = {}
            try:
                saved = json.loads(Path(lp).read_text(encoding="utf-8"))
            except Exception as exc:
                saved = {"error": str(exc)}
            saved_hp = ((saved.get("panels") or {}).get("hp") or {}) if isinstance(saved, dict) else {}
            last_state = dict(c._layout.store.state("hp"))
            self.res["checks"]["flight_layout_file"] = {
                "path": str(Path(lp).relative_to(ROOT)).replace("\\", "/") if str(lp).startswith(str(ROOT)) else str(lp),
                "saved_hp": saved_hp,
                "matches_live_state": bool(saved_hp and int(saved_hp.get("x", -1)) == int(last_state.get("x", -2))
                                              and int(saved_hp.get("y", -1)) == int(last_state.get("y", -2))
                                              and int(saved_hp.get("z", 0)) >= 3),
                "alias_keys_persisted": [k for k in (saved.get("panels") or {}) if str(k).startswith("v5_")],
                "canonical_panels": sorted((saved.get("panels") or {}).keys()),
            }
            ok_drag = bool(
                len(recs) == 3 and all(r["moved"] and r["z_ok"] for r in recs)
                and len({(r["after"]["x"], r["after"]["y"]) for r in recs}) == 3
                and self.res["checks"]["flight_layout_file"]["matches_live_state"]
            )
            ok = bool(ok_drag and getattr(self, "mid_ok", False) and getattr(self, "after_ok", False)
                      and all(v.get("ok") for v in self.res["screenshots"].values()))
            self.res["checks"]["flight_same_panel_3_drags_ok"] = ok_drag
            self.res["checks"]["design_sync_mid_ok"] = bool(getattr(self, "mid_ok", False))
            self.res["checks"]["design_after_release_ok"] = bool(getattr(self, "after_ok", False))
            self.res["ok"] = ok
            self.res["qt_messages"] = self.cap.summary()
            self.res["wall_seconds"] = round(time.time() - self.res["t0"], 2)
            self.dbg(f"done ok={ok}")
            wj("ui_fix_evidence.json", self.res)
            self.finish()
        except BaseException:
            self.fail(traceback.format_exc())

    def finish(self) -> None:
        try:
            if self.fctrl is not None:
                self.fctrl.shutdown()
        except Exception:
            pass
        try:
            if self.dctrl is not None:
                self.dctrl.shutdown()
        except Exception:
            pass
        try:
            self.sh.close()
        except Exception:
            pass
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from pcw_ui.v4.shell import AppShell
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    # isolate layout/settings files inside the evidence directory (do not touch user config)
    if STATE.exists():
        shutil.rmtree(STATE, ignore_errors=True)
    STATE.mkdir(parents=True, exist_ok=True)
    os.environ["APPDATA"] = str(STATE / "appdata")
    cap = MsgCap()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=False, width=1400, height=860)
    suite = UiFixSuite(sh, cap, app)
    QTimer.singleShot(500, suite.start)
    rc = sh.start()
    print("[ui fix evidence] rc=", rc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
