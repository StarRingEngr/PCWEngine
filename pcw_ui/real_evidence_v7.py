"""Real-core v7 UI evidence: real pcw-headless serve + real QWindow screenshots.

Fixture: fixtures/crafts/structural_v7.pcwcraft.json (wide-tank horizontal drop → real core
Plan-A breakup via ground impact).  All labels in outputs: real_core=true (NOT mock).

Run:  D:\\app\\Python312\\python.exe pcw_ui\\real_evidence_v7.py
"""
from __future__ import annotations

import json
import math
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports" / "structural_v7"
SHOTS = OUT / "screenshots"
FIXTURE = ROOT / "fixtures" / "crafts" / "structural_v7.pcwcraft.json"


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


def settle(ms: int = 300) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()


def snap(sh, name: str, ms: int = 350) -> Dict[str, Any]:
    SHOTS.mkdir(parents=True, exist_ok=True)
    settle(ms)
    p = SHOTS / f"{name}.png"
    img = sh.view.grabWindow()
    ok = bool(img is not None and not img.isNull() and img.save(str(p)))
    return {"name": name, "file": f"screenshots/{name}.png", "ok": ok,
            "width": int(img.width()) if img else 0, "height": int(img.height()) if img else 0}


class RealV7Suite:
    def __init__(self, sh, cap: MsgCap) -> None:
        self.sh = sh
        self.cap = cap
        self.res: Dict[str, Any] = {
            "label": "real_core_v7: pcw-headless serve (real core) + real desktop window",
            "real_core": True,
            "fixture": "fixtures/crafts/structural_v7.pcwcraft.json",
            "screenshots": {},
            "checks": {},
            "events_v7": [],
            "t0": time.time(),
        }
        self.attempts = 0
        self.ctrl = None

    def fail(self, msg: str) -> None:
        self.res["ok"] = False
        self.res["error"] = msg
        self.res["qt_messages"] = self.cap.summary()
        wj("structural_v7_ui_evidence.json", self.res)
        self.finish()

    def start(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("flight", mock=False, craft_path=str(FIXTURE), from_design=False)
            QTimer.singleShot(200, self._poll_ready)
        except BaseException:
            self.fail(traceback.format_exc())

    def _poll_ready(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            ctrl = self.sh._controller
            self.attempts += 1
            ready = bool(getattr(ctrl, "serviceReady", False)) if ctrl is not None else False
            d = getattr(ctrl, "_derived", {}) or {}
            if (ready and d.get("attitude") and d.get("position_frame_m")) or self.attempts > 80:
                self.ctrl = ctrl
                self.res["service_ready"] = ready
                self.res["service_status"] = str(getattr(ctrl, "serviceStatus", ""))
                self.res["service_detail"] = str(getattr(ctrl, "serviceDetail", ""))
                self.res["tick_first_frame"] = d.get("tick")
                self.res["has_control_at_start"] = bool(getattr(ctrl, "hasControl", False))
                self.res["assemblies_at_start"] = len(getattr(ctrl, "assemblies", []) or [])
                QTimer.singleShot(120, self._pre_breakup_actions)
            else:
                QTimer.singleShot(100, self._poll_ready)
        except BaseException:
            self.fail(traceback.format_exc())

    def _pre_breakup_actions(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.ctrl
            c._timer.stop()
            # pause real stepping while taking deterministic pre-break screenshots
            if not getattr(c, "_paused", False):
                c.togglePause()
            settle(120)
            # 1) damage overlay OFF default + ON via F6 (real core derived HP)
            base_overlay = bool(c.damageOverlay)
            c.toggleDamageOverlay()
            settle(150)
            c._update_hp_colors_refresh()
            self.res["screenshots"]["real_v7_damage_overlay"] = snap(self.sh, "real_v7_damage_overlay")
            self.res["checks"]["damage_overlay"] = {
                "default_off": base_overlay is False,
                "on_after_toggle": bool(c.damageOverlay) is True,
                "labels_count": len(c.overlayLabels or []),
                "sample_labels": (c.overlayLabels or [])[:6],
            }
            # 2) part detail: left-click path via projected tank screen position
            tank_uid = next(int(p["uid"]) for p in (getattr(c, "_analysis", {}) or {}).get("parts", []) if p.get("def") == "tank_steel_kerolox")
            xy = c._scene.screen_position_of_uid(tank_uid)
            if xy is not None:
                c.mousePress(xy[0], xy[1], "left")
                c.mouseRelease(xy[0], xy[1], "left")
            else:
                c.selectPartByUid(tank_uid)
            settle(150)
            self.res["screenshots"]["real_v7_part_detail"] = snap(self.sh, "real_v7_part_detail")
            pd = c.partDetail or {}
            self.res["checks"]["part_detail"] = {
                "tank_uid": tank_uid, "click_xy": list(xy) if xy else None,
                "selected_uid": pd.get("uid"), "assembly_id": pd.get("assembly_id"),
                "hp": pd.get("hp"), "max_hp": pd.get("max_hp"),
                "lines": pd.get("lines"), "edges": pd.get("edges"),
                "camera_locked_target": [round(float(v), 4) for v in getattr(c._scene.camera, "locked_target", (0, 0, 0))] if hasattr(c._scene.camera, "locked_target") else None,
            }
            # 3) 360° blue ring drag across zenith (front -> back half, az flips +180)
            c.selectPartByUid(-1)
            c._rebuild_gizmo(force=True)
            g = c._gizmo
            ring_before = {"az": c._target_az, "el": c._target_el, "model": dict(c.ringModel or {})}
            drag_info: Dict[str, Any] = {"available": g is not None and getattr(g, "blue_handle", None) is not None}
            if drag_info["available"]:
                bh = g.blue_handle
                c.mousePress(bh[0], bh[1], "left")
                mode = c._drag.get("mode")
                h = __import__("pcw_ui.render.attitude_gizmo", fromlist=["heading_world"]).heading_world(ring_before["az"])
                ctr = tuple(getattr(g, "center", (0, 0, 0)))
                rad = float(getattr(g, "radius_m", 1.0))
                # projected point 25° past zenith along the same vertical circle (back half)
                th = math.radians(float(ring_before["el"]) + 25.0)
                pt = (ctr[0] + rad * h[0] * math.cos(th), ctr[1] + rad * math.sin(th), ctr[2] + rad * h[2] * math.cos(th))
                xy2 = g.camera.project(pt)
                if xy2 is not None:
                    c.mouseMove(xy2[0], xy2[1])
                c.mouseRelease(xy2[0], xy2[1], "left") if xy2 is not None else c.mouseRelease(bh[0], bh[1], "left")
                settle(120)
                c._rebuild_gizmo(force=True)
                drag_info.update({
                    "mode": mode, "theta_deg": c._blue_theta,
                    "target_after": {"az": c._target_az, "el": c._target_el},
                    "ring_model_after": {"az": (c.ringModel or {}).get("az"), "el": (c.ringModel or {}).get("el"),
                                         "heading": (c.ringModel or {}).get("heading"),
                                         "blueOk": (c.ringModel or {}).get("blueOk"), "orangeOk": (c.ringModel or {}).get("orangeOk")},
                    "selected_uid_after_drag": c._selected_uid,
                })
            self.res["screenshots"]["real_v7_blue_ring_360"] = snap(self.sh, "real_v7_blue_ring_360")
            self.res["checks"]["blue_ring"] = {"before": ring_before, "drag": drag_info}
            # 4) resume real stepping and wait for real core StructuralBreakup
            self.res["tick_before_resume"] = (c._derived or {}).get("tick")
            if getattr(c, "_paused", False):
                c.togglePause()
            self._breakup_attempts = 0
            self.resume_t = time.monotonic()
            QTimer.singleShot(120, self._poll_breakup)
        except BaseException:
            self.fail(traceback.format_exc())

    def _poll_breakup(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.ctrl
            self._breakup_attempts += 1
            d = getattr(c, "_derived", {}) or {}
            asm = d.get("assemblies") or []
            evs = [e for e in (getattr(c, "eventsModel", []) or [])]
            kinds = [str(e.get("kind") or "") for e in evs]
            has_break = ("StructuralBreakup" in kinds) or (len(asm) >= 2)
            if has_break or self._breakup_attempts > 350:
                if not getattr(c, "_paused", False):
                    c.togglePause()
                settle(150)
                # make sure overlay is ON to show post-breakup multi-assembly + labels
                if not c.damageOverlay:
                    c.toggleDamageOverlay()
                c._update_hp_colors_refresh()
                settle(150)
                self.res["screenshots"]["real_v7_breakup"] = snap(self.sh, "real_v7_breakup")
                d2 = getattr(c, "_derived", {}) or {}
                all_ev = []
                try:
                    all_ev = list(getattr(c, "eventsModel", []) or [])
                except Exception:
                    all_ev = []
                v7_kinds = {"PartDamaged", "PartDestroyed", "Explosion", "StructuralBreakup",
                            "ComponentSeparated", "AssemblyCollision", "GroundContact"}
                self.res["events_v7"] = [
                    {"kind": e.get("kind"), "tick": e.get("tick"), "text": e.get("text"), "detail": e.get("detail")}
                    for e in all_ev if str(e.get("kind")) in v7_kinds
                ][:60]
                asm_list = []
                for a in (d2.get("assemblies") or []):
                    asm_list.append({
                        "id": a.get("id"), "primary": a.get("primary"), "controlled": a.get("controlled"),
                        "control_capable": a.get("control_capable"), "alive": a.get("alive"),
                        "part_uids": a.get("part_uids"), "mass_kg": a.get("mass_kg"),
                        "position_frame_m": a.get("position_frame_m"), "velocity_frame_m_s": a.get("velocity_frame_m_s"),
                        "attitude": a.get("attitude"), "on_ground": a.get("on_ground"),
                        "min_altitude_m": a.get("min_altitude_m"), "reference_area_m2": a.get("reference_area_m2"),
                    })
                parts = []
                for p in (d2.get("parts") or []):
                    parts.append({k: p.get(k) for k in ("uid", "name", "kind", "hp", "max_hp", "destroyed", "assembly_id", "assembly_id_from", "cause", "destroyed_tick")})
                conns = d2.get("connections") or []
                scene_uids = sorted({int(p.uid) for p in c._scene.scene.parts}) if c._scene is not None else []
                self.res["checks"]["breakup"] = {
                    "tick_at_capture": d2.get("tick"),
                    "saw_structural_breakup": "StructuralBreakup" in kinds,
                    "saw_component_separated": "ComponentSeparated" in kinds,
                    "saw_part_destroyed": "PartDestroyed" in kinds,
                    "saw_ground_contact": "GroundContact" in kinds,
                    "event_kinds": kinds,
                    "assemblies_after": asm_list,
                    "parts_after": parts,
                    "connections_after": conns,
                    "controlled_assembly_id": d2.get("controlled_assembly_id"),
                    "control_authority": d2.get("control_authority"),
                    "scene_part_uids": scene_uids,
                    "overlay_labels_count": len(c.overlayLabels or []),
                    "event_model_texts_v7": [e["text"] for e in self.res["events_v7"][:20]],
                }
                self.res["checks"]["damage_overlay"]["labels_count_after_breakup"] = len(c.overlayLabels or [])
                ok = bool(self.res.get("service_ready")
                          and self.res["checks"].get("breakup", {}).get("saw_structural_breakup")
                          and len(asm_list) >= 2
                          and all(self.res["screenshots"][k]["ok"] for k in ("real_v7_damage_overlay", "real_v7_part_detail", "real_v7_breakup")))
                self.res["ok"] = ok
                self.res["qt_messages"] = self.cap.summary()
                self.res["wall_seconds"] = round(time.time() - self.res["t0"], 2)
                wj("structural_v7_ui_evidence.json", self.res)
                self.finish()
            else:
                QTimer.singleShot(100, self._poll_breakup)
        except BaseException:
            self.fail(traceback.format_exc())

    def finish(self) -> None:
        try:
            if self.ctrl is not None:
                self.ctrl.shutdown()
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
    cap = MsgCap()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=False, width=1400, height=860)
    suite = RealV7Suite(sh, cap)
    QTimer.singleShot(500, suite.start)
    rc = sh.start()
    print("[real v7 evidence] rc=", rc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
