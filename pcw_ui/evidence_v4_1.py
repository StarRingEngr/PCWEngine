"""Generate genuine v4.1 (07 fix U6) evidence in a real desktop window.

Run one or more suites (never set QT_QPA_PLATFORM; real desktop window required):
    D:\\app\\Python312\\python.exe pcw_ui\\evidence_v4_1.py --suite design
    D:\\app\\Python312\\python.exe pcw_ui\\evidence_v4_1.py --suite switches
    D:\\app\\Python312\\python.exe pcw_ui\\evidence_v4_1.py --suite real_flight
    D:\\app\\Python312\\python.exe pcw_ui\\evidence_v4_1.py --suite chain

Mock-core results and real-core results are labelled explicitly in every output file.
No numbers are fabricated: every value is measured from the code path in this repo.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXTURE = ROOT / "fixtures" / "crafts" / "mvp_v4.pcwcraft.json"
OUT = ROOT / "reports" / "ui_redesign" / "v4_1"
SHOTS = OUT / "screenshots"


def write_json(name: str, data: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _poly_dist(pt, pts):
    px, py = pt
    best = 1e18
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy
        t = 0.0 if L2 <= 1e-12 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
        qx, qy = ax + vx * t, ay + vy * t
        d = math.hypot(px - qx, py - qy)
        if d < best:
            best = d
    return best


def _cam_state(cam):
    return {
        "yaw": float(cam.yaw), "pitch": float(cam.pitch), "dist": float(cam.dist),
        "tgt_yaw": float(cam.tgt_yaw), "tgt_pitch": float(cam.tgt_pitch), "tgt_dist": float(cam.tgt_dist),
        "focus_lift": float(cam.focus_lift), "cur_target": [float(v) for v in cam.cur_target],
        "tgt_local_offset": [float(v) for v in cam.tgt_local_offset],
        "tgt_pan_world": [float(v) for v in cam.tgt_pan_world],
    }


def _ring(ctrl, kind: str):
    ring = next(r for r in ctrl.handleRings if r["kind"] == kind)
    pts = [p for p in ring["points"] if p]
    center3 = next(r for r in ctrl._handle_rings if r["kind"] == kind)["center3"]
    return ring, pts, tuple(float(v) for v in center3)


# --------------------------------------------------------------------------- Qt message capture
class MsgCapture:
    def __init__(self) -> None:
        self.warnings: List[str] = []
        self.errors: List[str] = []
        self.other: List[str] = []
        self.python_exceptions: List[str] = []

    def install(self) -> None:
        from PySide6.QtCore import qInstallMessageHandler, QtMsgType
        import threading

        cap = self

        def handler(mode, ctx, message):
            txt = str(message)
            if mode == QtMsgType.QtWarningMsg:
                cap.warnings.append(txt)
            elif mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                cap.errors.append(txt)
            else:
                cap.other.append(txt)
            # Forward to stderr too (never silence Qt logging).
            try:
                sys.stderr.write(txt + "\n")
            except Exception:
                pass

        qInstallMessageHandler(handler)

        def excepthook(et, ev, tb):
            cap.python_exceptions.append("".join(traceback.format_exception(et, ev, tb)))

        sys.excepthook = excepthook

        def thread_hook(args):
            cap.python_exceptions.append("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

        threading.excepthook = thread_hook

    def summary(self) -> Dict[str, Any]:
        all_lines = self.warnings + self.errors + self.other + self.python_exceptions
        return {
            "warning_count": len(self.warnings),
            "error_count": len(self.errors),
            "python_exception_count": len(self.python_exceptions),
            "qml_typeerror_count": sum(1 for s in all_lines if "TypeError" in s),
            "qml_referenceerror_count": sum(1 for s in all_lines if "ReferenceError" in s),
            "swapped_times_error_count": sum(1 for s in all_lines if "_swapped_times" in s),
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "other": list(self.other),
            "python_exceptions": list(self.python_exceptions),
        }


def _win_counts(sh) -> Dict[str, Any]:
    try:
        w = sh.sample_window_count("sample")
    except Exception as exc:
        return {"error": str(exc)}
    return w


def _grab(sh, name: str) -> Dict[str, Any]:
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"{name}.png"
    img = sh.view.grabWindow()
    ok = bool(img is not None and not img.isNull() and img.save(str(path)))
    return {"name": name, "path": str(path.relative_to(OUT)), "ok": ok,
            "width": int(img.width()) if img is not None else 0,
            "height": int(img.height()) if img is not None else 0}


# --------------------------------------------------------------------------- suite: design (mock core, real window)
class DesignSuite:
    def __init__(self, sh, cap: MsgCapture) -> None:
        self.sh = sh
        self.cap = cap
        self.result: Dict[str, Any] = {
            "label": "mock core craft-serve inside a real desktop QQuickView window (non-physics)",
            "screenshots": [],
            "handle_ring_full": {},
            "handle_clamp_trace": {},
            "node_lock": {},
            "frustum_payload": {},
        }
        self.stage = 0

    def fail(self, exc: BaseException) -> None:
        self.result["error"] = "".join(traceback.format_exc())
        try:
            write_json("design_evidence.json", self.result)
        except Exception:
            pass
        try:
            self.sh.close()
        except Exception:
            traceback.print_exc()
        finally:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.quit()

    def next(self) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(60, self.step)

    def start(self) -> None:
        from PySide6.QtCore import QTimer
        print("[design suite] start", file=sys.stderr, flush=True)
        QTimer.singleShot(450, self.step)

    def step(self) -> None:
        print(f"[design suite] step stage={self.stage}", file=sys.stderr, flush=True)
        try:
            if self.stage == 0:
                self.stage_ring_and_clamp()
                self.next()
            elif self.stage == 1:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(180, self.stage_hover_shot)
            elif self.stage == 2:
                self.stage_node_lock()
            elif self.stage == 3:
                self.stage_real_core_probe()
            elif self.stage == 4:
                self.stage_frustum_setup()
                self.next()
            elif self.stage == 5:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(350, self.stage_frustum_shot)
            elif self.stage == 6:
                self.stage_finish()
        except BaseException as exc:
            self.fail(exc)

    # ---- U4 full ring hit + radial/height clamp traces on a fresh single-root controller
    def stage_ring_and_clamp(self) -> None:
        self.sh._goto_now("design", mock=True)
        ctrl = self.sh._controller
        ctrl.newCraft()
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        self.ctrl = ctrl
        hits: Dict[str, Any] = {}
        for kind in ("top", "bottom"):
            ring, pts, c3 = _ring(ctrl, kind)
            entries = []
            for ang in range(0, 360, 45):
                i = int(round(ang / 360.0 * 96)) % 96
                px, py = pts[i]
                dist = _poly_dist((px, py), pts)
                ctrl.mousePress(px, py, "left")
                drag_mode = ctrl._drag.get("mode")
                drag_handle = ctrl._drag.get("handle")
                entered = bool(drag_mode == "handle" and drag_handle == kind)
                ctrl.cancelDrag(rebuild=False)
                ctrl._refresh_overlays()
                ring2, pts2, _ = _ring(ctrl, kind)
                px2, py2 = pts2[i]
                cxy = ctrl._scene.camera.project(c3)
                dx, dy = px2 - cxy[0], py2 - cxy[1]
                # Local outward normal of the projected ring polyline (a radial vector
                # from the ellipse centre is not perpendicular to a foreshortened ring,
                # so its distance to the ring would be smaller than the offset).
                pvpt = pts2[(i - 1) % 96]
                nvpt = pts2[(i + 1) % 96]
                tx, ty = nvpt[0] - pvpt[0], nvpt[1] - pvpt[1]
                nx, ny = -ty, tx
                nl = math.hypot(nx, ny) or 1.0
                nx, ny = nx / nl, ny / nl
                if nx * dx + ny * dy < 0.0:
                    nx, ny = -nx, -ny
                ox, oy = px2 + 8.0 * nx, py2 + 8.0 * ny
                ctrl.mousePress(ox, oy, "left")
                outer8 = bool(ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == kind)
                ctrl.cancelDrag(rebuild=False)
                ctrl._refresh_overlays()
                ctrl.mousePress(px2 + 20.0 * nx, py2 + 20.0 * ny, "left")
                outer20_hit_kind = ctrl._drag.get("handle")
                outer20_hit = bool(outer20_hit_kind)
                ctrl.mouseRelease(px2 + 20.0 * nx, py2 + 20.0 * ny, "left")
                ctrl.selectPart(0)
                ctrl._refresh_overlays()
                entries.append({"azimuth_deg": ang, "sample_index": i, "screen": [round(px, 2), round(py, 2)],
                                "polyline_distance_px": round(dist, 4), "entered_handle_mode": entered,
                                "hit_kind": drag_handle if entered else None, "drag_mode": drag_mode,
                                "outer_8px_still_hits": outer8,
                                "outer_20px_hit_kind": outer20_hit_kind,
                                "outer_20px_misses": not (outer20_hit_kind == kind),
                                "outer_20px_hits_other_handle": bool(outer20_hit and outer20_hit_kind != kind)})
            hits[kind] = {
                "available": bool(ring["available"]), "locked": bool(ring["locked"]),
                "sample_points": len(ring["points"]), "segments": 96,
                "azimuth_8_hits": entries,
                "all_8_azimuths_hit": all(e["entered_handle_mode"] and e["hit_kind"] == kind for e in entries),
                "all_8px_outer_hit": all(e["outer_8px_still_hits"] for e in entries),
                "all_20px_outer_miss": all(e["outer_20px_misses"] for e in entries),
            }
        self.result["handle_ring_full"] = {
            "label": "mock core controller (single root, both ends free) in real window",
            "ring_hit_threshold_px": 12.0,
            "rings": hits,
        }
        # ---- radial drag across axis
        print("[design suite] radial drag", file=sys.stderr, flush=True)
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        ring, pts, c3 = _ring(ctrl, "bottom")
        ring_cxy0 = ctrl._scene.camera.project(c3)
        before_px = max(math.hypot(p[0] - ring_cxy0[0], p[1] - ring_cxy0[1]) for p in pts)
        start = max(pts, key=lambda q: q[0])
        ctrl.mousePress(start[0], start[1], "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == "bottom"
        C3 = tuple(ctrl._drag["center3"])
        d0 = tuple(ctrl._drag["d0"])
        r0 = float(ctrl._drag["r0"])
        cam = ctrl._scene.camera
        cam0 = _cam_state(cam)
        axis0 = list(ctrl._scene.camera.project(C3))
        r_min, r_max = 0.15, 5.0
        raw_samples = [r0, 0.8, 0.5, 0.3, 0.1, 0.0, -0.2, -0.5, -1.0]
        side_dir = (start[0] - axis0[0], start[1] - axis0[1])
        rad_trace = []
        cam_unchanged = True
        sp = None
        for raw in raw_samples:
            w = (C3[0] + d0[0] * raw, C3[1] + d0[1] * raw, C3[2] + d0[2] * raw)
            sp = ctrl._scene.camera.project(w)
            ctrl.mouseMove(sp[0], sp[1])
            pv = next(p for p in (ctrl._preview_parts or []) if int(p["uid"]) == 0)
            mk = list(ctrl.dragHandlePoint)
            axis_now = list(ctrl._scene.camera.project(C3))
            signed_side = (mk[0] - axis_now[0]) * side_dir[0] + (mk[1] - axis_now[1]) * side_dir[1]
            cs = _cam_state(cam)
            same_cam = cs == cam0
            cam_unchanged = cam_unchanged and same_cam
            rad_trace.append({
                "raw_radial_m": round(raw, 4), "preview_r_bottom_m": round(float(pv["r_bottom_m"]), 5),
                "marker_screen": [round(mk[0], 3), round(mk[1], 3)],
                "axis_screen": [round(axis_now[0], 3), round(axis_now[1], 3)],
                "signed_side_px": round(signed_side, 4), "camera_unchanged": same_cam,
            })
        self.rad_trace = rad_trace
        self.rad_meta = {
            "r0": round(r0, 4), "r_min": r_min, "r_max": r_max,
            "axis0_screen": [round(axis0[0], 3), round(axis0[1], 3)],
            "max_axis_drift_px": round(max(math.hypot(t["axis_screen"][0] - axis0[0], t["axis_screen"][1] - axis0[1]) for t in rad_trace), 6),
            "min_signed_side_px": round(min(t["signed_side_px"] for t in rad_trace), 4),
            "camera_unchanged_all_samples": cam_unchanged,
            "monotonic_decreasing_to_r_min": all(rad_trace[i + 1]["preview_r_bottom_m"] <= rad_trace[i]["preview_r_bottom_m"] + 1e-4 for i in range(len(rad_trace) - 1)),
            "clamped_at_r_min_after_crossing_axis": all(abs(t["preview_r_bottom_m"] - r_min) < 1e-4 for t in rad_trace if t["raw_radial_m"] <= 0.1),
        }
        self.rad_before_px = before_px
        self.rad_end_sp = sp
        ctrl.mouseRelease(sp[0], sp[1], "left")
        core_part = next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == 0)
        self.rad_meta["core_r_bottom_after_release"] = round(float(core_part["r_bottom_m"]), 5)
        self.rad_meta["preview_cleared_after_release"] = ctrl._preview_parts is None
        # ---- height drag signed clamp
        print("[design suite] height drag", file=sys.stderr, flush=True)
        ctrl._refresh_overlays()
        hs = ctrl.handlesModel
        assert len(hs) == 1 and hs[0]["kind"] == "height"
        h0 = float(core_part["height_m"])
        ctr = tuple(float(v) for v in core_part["position_local_m"])
        bottom_plane = ctr[1] - h0 * 0.5
        hx, hy = float(hs[0]["x"]), float(hs[0]["y"])
        HC3 = tuple(hs[0]["center3"])
        knob_y = HC3[1] + h0 * 0.5 + 0.42
        cam0h = _cam_state(cam)
        ctrl.mousePress(hx, hy, "left")
        assert ctrl._drag.get("mode") == "handle" and ctrl._drag.get("handle") == "height"
        h_min, h_max = 0.3, 12.0
        deltas = [1.0, 0.4, -0.8, -6.0, 0.0, 12.0, 30.0]
        h_trace = []
        cam_h_same = True
        hsp = None
        for d in deltas:
            w = (HC3[0], knob_y + d, HC3[2])
            hsp = ctrl._scene.camera.project(w)
            ctrl.mouseMove(hsp[0], hsp[1])
            pv = next(p for p in (ctrl._preview_parts or []) if int(p["uid"]) == 0)
            h = float(pv["height_m"])
            cy = float(pv["position_local_m"][1])
            cs = _cam_state(cam)
            same = cs == cam0h
            cam_h_same = cam_h_same and same
            h_trace.append({"delta_m": d, "preview_height_m": round(h, 4),
                            "center_y_m": round(cy, 4), "bottom_plane_y_m": round(cy - h * 0.5, 4),
                            "bottom_plane_fixed": abs((cy - h * 0.5) - bottom_plane) < 1e-3,
                            "clamped": h_min - 1e-3 <= h <= h_max + 1e-3, "camera_unchanged": same})
        ctrl.mouseRelease(hsp[0], hsp[1], "left")
        pc = next(p for p in ctrl._analysis["parts"] if int(p["uid"]) == 0)
        h_result = {
            "h0": round(h0, 4), "h_min": h_min, "h_max": h_max,
            "bottom_plane_initial_m": round(bottom_plane, 4),
            "trace": h_trace,
            "camera_unchanged_all_samples": cam_h_same,
            "all_samples_clamped": all(t["clamped"] for t in h_trace),
            "bottom_plane_fixed_all_samples": all(t["bottom_plane_fixed"] for t in h_trace),
            "core_height_after_release": round(float(pc["height_m"]), 4),
            "core_bottom_plane_after_release": round(float(pc["position_local_m"][1]) - float(pc["height_m"]) * 0.5, 4),
        }
        self.result["handle_clamp_trace"] = {
            "label": "mock core inside real window; signed radial/vertical projection",
            "radial": self.rad_meta,
            "radial_trace": rad_trace,
            "height": h_result,
        }
        self.stage = 1

    def stage_hover_shot(self) -> None:
        ctrl = self.ctrl
        # Fresh single-part craft so the handle evidence screenshot is not taken after
        # the clamp stress test left the part at h=12 m / r_bottom=0.15 m.
        ctrl.newCraft()
        ctrl._toast("")
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        ring, pts, c3 = _ring(ctrl, "bottom")
        idx = int(round(45 / 360.0 * 96)) % 96
        px, py = pts[idx]
        ctrl.hoverMove(px, py)
        self.hover_info = {
            "hover_active": bool(ctrl.handleHoverActive), "hover_kind": ctrl.handleHoverKind,
            "hover_point": [round(float(v), 2) for v in ctrl.handleHoverPoint],
            "ring_point_screen": [round(px, 2), round(py, 2)],
            "cursor_near_ring": bool(ctrl.handleHoverActive and ctrl.handleHoverKind == "bottom"),
        }
        self.result["handle_ring_full"]["hover_45deg"] = self.hover_info
        from PySide6.QtCore import QTimer
        QTimer.singleShot(120, self._take_hover_shot)

    def _take_hover_shot(self) -> None:
        self.result["screenshots"].append(_grab(self.sh, "handle_ring_full"))
        self.result["handle_ring_full"]["screenshot_hover_highlighted"] = self.hover_info["cursor_near_ring"]
        self.stage = 2
        self.next()

    # ---- U5 occupancy locks UI + mock core rejection + detach recovery
    def stage_node_lock(self) -> None:
        ctrl = self.ctrl
        ctrl.buildDemoCraft()
        parts = {p["def"]: p["uid"] for p in ctrl.partsModel}
        tank = parts["tank_steel_kerolox"]
        eng = parts["engine_kerolox_liquid"]
        ctrl.selectPart(tank)
        ctrl._refresh_overlays()
        ana_tank = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        info_locked = dict(ctrl.selectedInfo)
        rings_locked = {r["kind"]: {"locked": bool(r["locked"]), "available": bool(r["available"])} for r in ctrl.handleRings}
        handles_locked = len(ctrl.handlesModel)
        ring, pts, _ = _ring(ctrl, "bottom")
        rev0 = int(ctrl.revision)
        ctrl.mousePress(pts[0][0], pts[0][1], "left")
        press_entered = bool(ctrl._drag.get("handle"))
        ctrl.mouseRelease(pts[0][0] + 40.0, pts[0][1], "left")
        rev_after_press = int(ctrl.revision)
        # UI precheck rejects locked setGeometry without calling core
        ctrl.setGeometry(tank, "1.2", "0.6", "3.5")
        rev_after_ui_precheck = int(ctrl.revision)
        toast_text = str(ctrl.toastText or "")
        # mock core also rejects occupied end with node_occupied and does not bump revision
        mock_core_reject: Dict[str, Any] = {}
        try:
            ctrl.client.set_geometry(tank, r_top_m=1.4)
            mock_core_reject = {"rejected": False}
        except Exception as exc:
            mock_core_reject = {"rejected": True, "code": getattr(exc, "code", ""), "message": str(exc)}
        revision_after_core_reject = int(ctrl.client.revision)
        # detach engine -> tank bottom free, top occupied
        ctrl.selectPart(eng)
        ctrl.removeSelected()
        ctrl.selectPart(tank)
        ctrl._refresh_overlays()
        info_unlocked = dict(ctrl.selectedInfo)
        rings_unlocked = {r["kind"]: {"locked": bool(r["locked"]), "available": bool(r["available"])} for r in ctrl.handleRings}
        handles_unlocked = ctrl.handlesModel
        # free bottom can be edited via core-dispatched UI geometry; top stays locked
        pre_free_rev = int(ctrl.revision)
        ctrl.setGeometry(tank, "1.2", "1.0", "3.5")
        rev_after_free_edit = int(ctrl.revision)
        tank_after = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        # changing the still-occupied top must be refused by the UI precheck without core call
        pre_locked_top_rev = int(ctrl.revision)
        ctrl.setGeometry(tank, "1.2", "0.6", "3.5")
        rev_after_locked_top_refusal = int(ctrl.revision)
        tank_after_refusal = next(p for p in ctrl._analysis["parts"] if p["uid"] == tank)
        locked_top_toast = str(ctrl.toastText or "")
        self.result["node_lock"] = {
            "label": "UI locks + mock core enforcement (mock core only; real core probed separately)",
            "mock_analysis_tank_fields": {
                "node_occupancy": ana_tank.get("node_occupancy"),
                "geometry_locks": ana_tank.get("geometry_locks"),
            },
            "locked_state": {
                "selected_uid": tank,
                "selectedInfo": {k: info_locked.get(k) for k in (
                    "r_top_locked", "r_bottom_locked", "height_locked", "geometry_locked",
                    "top_occupied", "bottom_occupied", "occupancy_source", "lock_message")},
                "handle_rings": rings_locked, "height_handles_shown": handles_locked,
                "pressing_locked_ring_enters_handle_mode": press_entered,
                "revision_before": rev0, "revision_after_locked_press": rev_after_press,
                "revision_after_ui_set_geometry_precheck": rev_after_ui_precheck,
                "ui_toast": toast_text,
                "mock_core_set_geometry_locked_end": mock_core_reject,
                "revision_after_mock_core_reject": revision_after_core_reject,
                "mock_core_revision_unchanged": revision_after_core_reject == rev_after_ui_precheck,
            },
            "after_detach_engine": {
                "selectedInfo": {k: info_unlocked.get(k) for k in (
                    "r_top_locked", "r_bottom_locked", "height_locked", "geometry_locked",
                    "top_occupied", "bottom_occupied", "occupancy_source", "lock_message")},
                "handle_rings": rings_unlocked,
                "height_handles": [{k: h.get(k) for k in ("kind", "anchor", "movable", "locked")} for h in handles_unlocked],
                "free_edit_bottom_1_2_with_top_kept_1_0": {
                    "revision_before": pre_free_rev,
                    "revision_after": rev_after_free_edit,
                    "core_r_bottom_m": tank_after.get("r_bottom_m"),
                    "core_r_top_m": tank_after.get("r_top_m"),
                    "core_height_m": tank_after.get("height_m"),
                    "free_bottom_updated": abs(float(tank_after.get("r_bottom_m", 0.0)) - 1.2) < 1e-6,
                    "locked_top_kept": abs(float(tank_after.get("r_top_m", 0.0)) - 1.0) < 1e-6,
                },
                "locked_top_change_refused": {
                    "revision_before": pre_locked_top_rev,
                    "revision_after": rev_after_locked_top_refusal,
                    "revision_unchanged": rev_after_locked_top_refusal == pre_locked_top_rev,
                    "core_r_top_m": tank_after_refusal.get("r_top_m"),
                    "toast": locked_top_toast,
                },
            },
        }
        self.stage = 3
        self.next()

    def stage_real_core_probe(self) -> None:
        from pcw_ui.v4.craft_protocol import V4CraftServeClient, locate_headless
        exe = locate_headless()
        probe: Dict[str, Any] = {"label": "real core pcw-headless craft-serve probe", "exe": str(exe or ""), "available": bool(exe)}
        if exe:
            cc = V4CraftServeClient(exe)
            started = False
            try:
                started = bool(cc.start())
                probe["started"] = started
                if started:
                    resp = cc.open(str(FIXTURE))
                    ana = resp.get("analysis") or {}
                    parts = ana.get("parts") or []
                    tank = next((p for p in parts if p.get("def") == "tank_steel_kerolox"), None)
                    probe["open_fixture_parts"] = len(parts)
                    probe["has_connections"] = bool((resp.get("craft") or {}).get("connections"))
                    if tank is not None:
                        probe["tank_uid"] = int(tank.get("uid", -1))
                        probe["tank_analysis_fields"] = {
                            "node_occupancy": tank.get("node_occupancy"),
                            "geometry_locks": tank.get("geometry_locks"),
                            "attach_parent": tank.get("attach_parent"),
                            "attach_node": tank.get("attach_node"),
                        }
                        rev0 = int(resp.get("revision", 0))
                        try:
                            r2 = cc.set_geometry(int(tank["uid"]), r_top_m=1.4)
                            t2 = next((p for p in (r2.get("analysis") or {}).get("parts") or []
                                       if int(p.get("uid", -1)) == int(tank["uid"])), {})
                            probe["set_geometry_occupied_top"] = {
                                "accepted": True,
                                "revision_before": rev0,
                                "revision_after": int(r2.get("revision", rev0)),
                                "r_top_after": t2.get("r_top_m"),
                            }
                        except Exception as exc:
                            probe["set_geometry_occupied_top"] = {
                                "accepted": False, "code": getattr(exc, "code", ""), "message": str(exc),
                                "revision_after": int(getattr(cc, "revision", rev0)),
                            }
                    probe["core_node_occupancy_implemented"] = bool(tank and tank.get("node_occupancy") is not None)
                    probe["core_rejects_occupied_radius"] = bool(
                        isinstance(probe.get("set_geometry_occupied_top"), dict)
                        and probe["set_geometry_occupied_top"].get("accepted") is False
                        and probe["set_geometry_occupied_top"].get("code") == "node_occupied")
                    probe["core_enforcement_pending"] = not bool(
                        probe["core_node_occupancy_implemented"] and probe["core_rejects_occupied_radius"])
            except Exception as exc:
                probe["error"] = str(exc)
            finally:
                try:
                    cc.close()
                except Exception:
                    pass
        self.result["node_lock"]["real_core_probe"] = probe
        write_json("node_lock.json", self.result["node_lock"])
        self.stage = 4
        self.next()

    # ---- U3 non-equal radius frustum close-up screenshot + payload assertions
    def stage_frustum_setup(self) -> None:
        from pcw_ui.v4 import mock_core as mc
        from pcw_ui.v4 import scene_adapter as sa
        tmp = Path(tempfile.gettempdir()) / "pcw_v41_tank_frustum.pcwcraft.json"
        m = mc.MockCraftServeClient()
        m.start()
        try:
            m.new()
            # Empty the mock default craft and place the tank as the single root part.
            empty_doc = m._need()
            empty_doc["craft"]["parts"] = []
            empty_doc["craft"]["connections"] = []
            empty_doc["craft"]["root_uid"] = 0
            m._commit(empty_doc)
            m.add_part("tank_steel_kerolox", as_root=True)
            m.set_geometry(0, r_bottom_m=1.2, r_top_m=0.6, height_m=3.5)
            m.save_as(tmp)
            ana = json.loads(json.dumps(m.analysis))
            doc = json.loads(json.dumps(m.document))
        finally:
            m.close()
        tank = ana["parts"][0]
        rp = sa.build_part_render(tank, ana.get("com_local_m") or [0, 0, 0])
        shapes = list(rp.v4_shapes)
        from pcw_ui.v4 import mesh as vmesh
        gid, raw, stats = vmesh.get_frustum_mesh(1.2, 0.6, 3.5)
        self.result["frustum_payload"] = {
            "label": "mock core package opened by DesignPageController in real window (not real core)",
            "saved_package": str(tmp),
            "part": {"def": tank.get("def"), "r_bottom_m": tank.get("r_bottom_m"), "r_top_m": tank.get("r_top_m"),
                     "height_m": tank.get("height_m"), "position_local_m": tank.get("position_local_m")},
            "shape_count": len(shapes),
            "shapes": shapes,
            "no_cyl_stacked_shapes": all(s.get("k") != "cyl" for s in shapes),
            "single_mesh": bool(len(shapes) == 1 and shapes[0].get("k") == "mesh"),
            "mesh_gid": gid,
            "mesh_stats": stats,
            "mesh_geometry_assertions": {
                "slices_64": stats.get("slices") == 64,
                "rings_2": stats.get("rings") == 2,
                "shared_ring_vertices": bool(stats.get("shared_ring_vertices")),
                "analytic_normals": bool(stats.get("analytic_normals")),
                "overlap_bands_zero": stats.get("overlap_bands") == 0,
                "stacked_cylinders_false": stats.get("stacked_cylinders") is False,
                "index_count": len(raw["indices"]),
                "vertex_count": len(raw["vertices"]),
                "side_vertices": stats.get("side_vertices"),
                "cap_independent_normals": bool(stats.get("independent_cap_normals")),
            },
        }
        # open in design controller & frame close-up
        ctrl = self.ctrl
        ctrl.openPath(str(tmp))
        ctrl._toast("")
        ctrl.selectPart(0)
        ctrl._refresh_overlays()
        ctrl.clearSelection()
        ctrl._refresh_overlays()
        sc = ctrl._scene
        cam = sc.camera
        # frame the 3.5 m tall, 2.4 m base tank tightly from a low three-quarter view
        cam.tgt_yaw = 32.0
        cam.yaw = 32.0
        cam.tgt_pitch = -8.0
        cam.pitch = -8.0
        cam.tgt_dist = 5.6
        cam.dist = 5.6
        cam.focus_lift = 0.0
        cam.tgt_pan_world = (0.0, 0.0, 0.0)
        try:
            sc.reset_view(snap=True)
        except Exception:
            pass
        cam.tgt_yaw = 32.0
        cam.yaw = 32.0
        cam.tgt_pitch = -8.0
        cam.pitch = -8.0
        cam.tgt_dist = 5.6
        cam.dist = 5.6
        cam.update(0.0, None, None, immediate=True)
        try:
            sc.tick(0.016)
        except Exception:
            pass
        self.stage = 5

    def stage_frustum_shot(self) -> None:
        from PySide6.QtCore import QTimer
        self.result["screenshots"].append(_grab(self.sh, "frustum_continuous"))
        self.result["frustum_payload"]["screenshot"] = self.result["screenshots"][-1]
        write_json("frustum_payload.json", self.result["frustum_payload"])
        write_json("handle_ring_full.json", self.result["handle_ring_full"])
        write_json("handle_clamp_trace.json", self.result["handle_clamp_trace"])
        self.stage = 6
        QTimer.singleShot(60, self.step)

    def stage_finish(self) -> None:
        self.result["qt_messages"] = self.cap.summary()
        write_json("design_evidence.json", self.result)
        self.sh.close()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()


def run_design() -> None:
    from PySide6.QtWidgets import QApplication
    from pcw_ui.v4.shell import AppShell
    cap = MsgCapture()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=True, width=1320, height=800)
    suite = DesignSuite(sh, cap)
    from PySide6.QtCore import QTimer
    print("[design suite] scheduling", file=sys.stderr, flush=True)
    QTimer.singleShot(600, suite.start)
    def _watchdog():
        print(f"[design suite] WATCHDOG stage={suite.stage}", file=sys.stderr, flush=True)
        suite.fail(RuntimeError("design suite watchdog timeout"))
    QTimer.singleShot(90000, _watchdog)
    rc = sh.start()
    print("[design suite] rc=", rc)


# --------------------------------------------------------------------------- suite: 10-round page switch (real window)
class SwitchSuite:
    PAGES = ["design", "flight", "design", "flight", "home"]

    def __init__(self, sh, cap: MsgCapture) -> None:
        self.sh = sh
        self.cap = cap
        self.queue: List[str] = self.PAGES * 10
        self.idx = 0
        self.records: List[Dict[str, Any]] = []
        self.samples: List[Dict[str, Any]] = []
        self.result: Dict[str, Any] = {}

    def start(self) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(400, self.step)

    def step(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            if self.idx < len(self.queue):
                page = self.queue[self.idx]
                t0 = time.monotonic()
                self.sh._goto_now(page, mock=True, craft_path=None)
                dt = time.monotonic() - t0
                w = _win_counts(self.sh)
                ctrl_cls = type(self.sh._controller).__name__
                loader_ok = bool(self.sh._loader_item_loaded())
                self.records.append({"step": self.idx, "round": self.idx // len(self.PAGES) + 1,
                                     "page": page, "controller": ctrl_cls, "elapsed_ms": round(dt * 1000.0, 2),
                                     "page_loaded": loader_ok, "window": w})
                self.idx += 1
                QTimer.singleShot(25, self.step)
            else:
                self.finish()
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self._write_and_quit()
            QTimer.singleShot(80, lambda: self._write_and_quit())

    def finish(self) -> None:
        self.sh.close()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()

    def _write_and_quit(self) -> None:
        try:
            self.sh.close()
        except Exception:
            pass
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()

    def collect(self) -> Dict[str, Any]:
        self.result.update({
            "label": "real desktop window, mock page controllers, 10 rounds x (home->design->flight->design->flight->home)",
            "rounds": 10,
            "switches": len(self.records),
            "records": self.records,
            "max_visible_windows": max((r["window"].get("visible_windows", 0) for r in self.records), default=0),
            "min_visible_windows": min((r["window"].get("visible_windows", 0) for r in self.records), default=0),
            "max_visible_top_level_widgets": max((r["window"].get("visible_top_level_widgets", 0) for r in self.records), default=0),
            "always_one_visible_window": all(r["window"].get("visible_windows", 0) == 1 and r["window"].get("visible_top_level_widgets", 0) == 0 for r in self.records),
            "teardown_log": list(getattr(self.sh, "_teardown_log", [])),
            "closed_scenes": len(getattr(self.sh, "_closed_scenes", [])),
            "all_frame_callbacks_disconnected": all(
                rec.get("frame_disconnected") is True for rec in getattr(self.sh, "_teardown_log", []) if rec.get("had_scene")),
            "qt_messages": self.cap.summary(),
        })
        self.result["all_pages_loaded"] = all(r["page_loaded"] for r in self.records)
        self.result["ok"] = bool(
            self.result["always_one_visible_window"] and self.result["all_pages_loaded"]
            and self.result["qt_messages"]["warning_count"] == 0
            and self.result["qt_messages"]["error_count"] == 0
            and self.result["qt_messages"]["python_exception_count"] == 0
            and "error" not in self.result
        )
        write_json("regression_window.json", self.result)
        lines = []
        lines.append("PCWEngine UI v4.1 real-window 10-round page switch log")
        lines.append("sequence per round: home -> design -> flight -> design -> flight -> home")
        lines.append(f"switches={len(self.records)} max_visible_windows={self.result['max_visible_windows']} "
                     f"always_one_visible_window={self.result['always_one_visible_window']}")
        lines.append(f"qt_warning_count={self.result['qt_messages']['warning_count']} "
                     f"qt_error_count={self.result['qt_messages']['error_count']} "
                     f"python_exception_count={self.result['qt_messages']['python_exception_count']}")
        lines.append(f"typeerror_count={self.result['qt_messages']['qml_typeerror_count']} "
                     f"referenceerror_count={self.result['qt_messages']['qml_referenceerror_count']} "
                     f"swapped_times_error_count={self.result['qt_messages']['swapped_times_error_count']}")
        lines.append(f"teardown_entries={len(self.result['teardown_log'])} "
                     f"all_frame_callbacks_disconnected={self.result['all_frame_callbacks_disconnected']}")
        for r in self.records:
            w = r["window"]
            lines.append(f"round {r['round']:02d} step {r['step']:02d} -> {r['page']:6s} ctrl={r['controller']} "
                         f"loaded={r['page_loaded']} windows={w.get('visible_windows')} widgets={w.get('visible_top_level_widgets')} "
                         f"ms={r['elapsed_ms']}")
        for s in self.result["qt_messages"]["warnings"]:
            lines.append("QT_WARNING: " + s)
        for s in self.result["qt_messages"]["errors"]:
            lines.append("QT_ERROR: " + s)
        for s in self.result["qt_messages"]["python_exceptions"]:
            lines.append("PY_EXCEPTION: " + s)
        if self.result.get("error"):
            lines.append("PY_EXCEPTION: " + self.result["error"])
        (OUT / "page_switch_warnings.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        write_json("page_switch_warnings.json", {
            "label": self.result["label"], "rounds": 10, "switches": len(self.records),
            "max_visible_windows": self.result["max_visible_windows"],
            "always_one_visible_window": self.result["always_one_visible_window"],
            "qt_messages": self.result["qt_messages"],
            "all_frame_callbacks_disconnected": self.result["all_frame_callbacks_disconnected"],
            "ok": self.result["ok"],
        })


def run_switches() -> None:
    from PySide6.QtWidgets import QApplication
    from pcw_ui.v4.shell import AppShell
    cap = MsgCapture()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=True, width=1280, height=760)
    suite = SwitchSuite(sh, cap)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(800, suite.start)
    rc = sh.start()
    try:
        suite.collect()
    except Exception:
        traceback.print_exc()
    print("[switch suite] rc=", rc)


# --------------------------------------------------------------------------- suite: real core first frame
class RealFlightSuite:
    def __init__(self, sh, cap: MsgCapture) -> None:
        self.sh = sh
        self.cap = cap
        self.attempts = 0
        self.result: Dict[str, Any] = {"label": "real core pcw-headless + real desktop window", "screenshots": []}

    def start(self) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(500, self._go)

    def _go(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("flight", mock=False, craft_path=str(FIXTURE), from_design=False)
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self._finish()
            return
        self.t0 = time.monotonic()
        QTimer.singleShot(350, self._poll)

    def _poll(self) -> None:
        from PySide6.QtCore import QTimer
        ctrl = self.sh._controller
        try:
            ready = bool(getattr(ctrl, "serviceReady", False))
            has_frame = bool(getattr(ctrl, "_derived", {}).get("attitude")) and bool(getattr(ctrl, "_derived", {}).get("position_frame_m"))
            self.attempts += 1
            if (ready and has_frame) or self.attempts > 40:
                QTimer.singleShot(500, self._capture)
            else:
                QTimer.singleShot(150, self._poll)
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self._finish()

    def _capture(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            ctrl = self.sh._controller
            d = getattr(ctrl, "_derived", {}) or {}
            sc = ctrl._scene
            cam = sc.camera
            from pcw_ui.render import frames as fr
            raw_att = d.get("attitude")
            q_enu = tuple(float(v) for v in raw_att) if isinstance(raw_att, (list, tuple)) and len(raw_att) == 4 else None
            q_render = fr.attitude_render_from_core(d)
            rocket_q = tuple(float(v) for v in getattr(sc, "_rocket_quat", q_render))
            # project local +Y rocket axis through the actual rocket scene quaternion & flight camera
            up_local = (0.0, 1.0, 0.0)
            up_world = fr.quat_rotate(up_local, rocket_q)
            p0 = cam.project((0.0, 0.0, 0.0))
            p1 = cam.project((up_world[0] * 2.0, up_world[1] * 2.0, up_world[2] * 2.0))
            tilt_deg = None
            anchor_err = None
            axis_dx = None
            axis_len = None
            if p0 is not None and p1 is not None:
                dx = p1[0] - p0[0]
                dy = p1[1] - p0[1]
                axis_len = math.hypot(dx, dy)
                axis_dx = abs(dx)
                # angle from screen-up (0,-1)
                tilt_deg = math.degrees(math.atan2(abs(dx), abs(dy))) if axis_len > 1e-9 else 0.0
                if dy < 0 and dx == 0:
                    tilt_deg = 0.0
            anchor = cam.project(tuple(getattr(sc, "_anchor", (0.0, 0.0, 0.0))))
            if anchor is not None:
                cx = cam.width * 0.5
                cy = cam.height * 0.5
                anchor_err = math.hypot(anchor[0] - cx, anchor[1] - cy)
            shot = _grab(self.sh, "real_core_first_frame")
            self.result["screenshots"].append(shot)
            self.result.update({
                "service_ready": bool(getattr(ctrl, "serviceReady", False)),
                "service_status": str(getattr(ctrl, "serviceStatus", "")),
                "service_detail": str(getattr(ctrl, "serviceDetail", "")),
                "first_frame_seen": bool(d.get("attitude")),
                "tick": d.get("tick"), "frame_name": d.get("frame_name"),
                "position_frame_m": d.get("position_frame_m"),
                "com_local_m": d.get("com_local_m"),
                "altitude_m": d.get("altitude_m"),
                "attitude_core_enu": raw_att,
                "attitude_render_quat": list(q_render),
                "rocket_scene_quat": list(rocket_q),
                "rocket_up_world": list(up_world),
                "projection": {
                    "com_screen": list(p0) if p0 else None,
                    "top_screen": list(p1) if p1 else None,
                    "axis_screen_dx_px": None if axis_dx is None else round(axis_dx, 5),
                    "axis_screen_length_px": None if axis_len is None else round(axis_len, 4),
                    "tilt_from_screen_up_deg": None if tilt_deg is None else round(tilt_deg, 5),
                    "upright_tolerance_deg": 2.0,
                    "upright": bool(tilt_deg is not None and tilt_deg < 2.0),
                    "anchor_screen": list(anchor) if anchor else None,
                    "anchor_center_error_px": None if anchor_err is None else round(anchor_err, 4),
                },
                "camera": {
                    "yaw": round(float(cam.yaw), 4), "pitch": round(float(cam.pitch), 4),
                    "dist": round(float(cam.dist), 4), "mode": getattr(cam, "mode", ""),
                    "locked_target": [round(float(v), 4) for v in getattr(cam, "locked_target", (0, 0, 0))],
                },
                "screenshot": shot,
                "window": _win_counts(self.sh),
                "qt_messages": self.cap.summary(),
                "engine_geometry": next((p.get("engine_geometry") for p in (ctrl._analysis.get("parts") or [])
                                         if p.get("def") == "engine_kerolox_liquid"), None),
            })
            self.result["ok"] = bool(
                self.result.get("service_ready") and self.result.get("first_frame_seen")
                and self.result["projection"]["upright"] and shot.get("ok")
                and self.result["window"].get("visible_windows", 0) == 1)
            write_json("real_core_orientation.json", self.result)
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
        self._finish()

    def _finish(self) -> None:
        if "qt_messages" not in self.result:
            self.result["qt_messages"] = self.cap.summary()
        if "error" in self.result:
            write_json("real_core_orientation.json", self.result)
        self.sh.close()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()


def run_real_flight() -> None:
    from PySide6.QtWidgets import QApplication
    from pcw_ui.v4.shell import AppShell
    cap = MsgCapture()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=False, width=1320, height=800)
    suite = RealFlightSuite(sh, cap)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(500, suite.start)
    rc = sh.start()
    print("[real_flight suite] rc=", rc)


# --------------------------------------------------------------------------- suite: full mock chain in one window
class ChainSuite:
    def __init__(self, sh, cap: MsgCapture) -> None:
        self.sh = sh
        self.cap = cap
        self.stage = 0
        self.result: Dict[str, Any] = {
            "label": "mock core deterministic chain in one real desktop window; physics is non-physical mock",
            "screenshots": [], "windows": [], "steps": {},
        }

    def start(self) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(500, self.step)

    def next(self, delay=120) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(delay, self.step)

    def rec_win(self, label: str) -> None:
        self.result["windows"].append({"label": label, "at": _win_counts(self.sh), "controller": type(self.sh._controller).__name__})

    def step(self) -> None:
        try:
            if self.stage == 0:
                self.s_design()
            elif self.stage == 1:
                self.s_flight()
            elif self.stage == 2:
                self.s_space()
            elif self.stage == 3:
                self.s_planet()
            elif self.stage == 4:
                self.s_impact()
            elif self.stage == 5:
                self.s_home()
            elif self.stage == 6:
                self.finish()
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self.finish()

    def s_design(self) -> None:
        self.sh._goto_now("design", mock=True)
        ctrl = self.sh._controller
        ctrl.buildDemoCraft()
        save_path = OUT / "chain_saved_v4_1.pcwcraft.json"
        save_path.parent.mkdir(parents=True, exist_ok=True)
        ctrl.saveAs(str(save_path))
        self.saved_path = ctrl.savedPath
        self.rec_win("design_after_save")
        self.result["steps"]["design_save"] = {
            "service_ready": bool(ctrl.serviceReady), "parts": len(ctrl.partsModel),
            "save_called": True, "saved_path": self.saved_path,
            "saved_file_exists": Path(self.saved_path).is_file() if self.saved_path else False,
            "saved_file": str(save_path),
        }
        self.stage = 1
        # Let the freshly switched design page render at least once before
        # grabWindow(); grabbing a never-exposed QQuickView blocks on Qt 6.12.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(350, self._design_shot)

    def _design_shot(self) -> None:
        try:
            self.result["screenshots"].append(_grab(self.sh, "full_chain_design"))
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self.finish()
            return
        self.next()

    def s_flight(self) -> None:
        ctrl = self.sh._controller
        ctrl.trialFlight()  # schedules shell.launch_flight in the SAME QQuickView
        self.stage = 2
        self.next(600)

    def _in_flight(self, callback) -> None:
        # triggered after trial flight switch has completed
        pass

    def s_space(self) -> None:
        ctrl = self.sh._controller
        if type(ctrl).__name__ != "FlightPageController":
            # trialFlight scheduled goto; wait one more tick
            self.next(150)
            return
        self.flight = ctrl
        self.rec_win("flight_loaded")
        ready = bool(ctrl.serviceReady)
        self.result["steps"]["flight_same_window"] = {
            "controller": type(ctrl).__name__, "service_ready": ready,
            "from_design": bool(ctrl.fromDesign) if hasattr(ctrl, "fromDesign") else bool(getattr(ctrl, "from_design", False)),
            "same_shell_controller": ctrl is self.sh._controller,
            "craft_path": getattr(ctrl, "craft_path", ""),
            "initial_view_mode": str(ctrl.viewMode),
        }
        self.result["screenshots"].append(_grab(self.sh, "full_chain_flight"))
        # press Space once for next stage, simulate a short powered ascent
        from PySide6.QtCore import Qt
        accepted = ctrl.handleKeyPressed(int(Qt.Key.Key_Space.value), 0, False)
        ctrl.advanceSim(0.6)
        self.result["steps"]["space_stage_activate"] = {
            "space_key_returned": bool(accepted), "stage_index": int(ctrl.stageIndex),
            "engine_active": bool(ctrl.engineActive), "mock_time_s": round(float(ctrl._sim_time), 3),
        }
        self.stage = 3
        self.next(250)

    def s_planet(self) -> None:
        ctrl = self.flight
        ctrl.setViewMode("planet")
        self.rec_win("planet_view")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(750, self._planet_shot)

    def _planet_shot(self) -> None:
        ctrl = self.flight
        self.result["steps"]["planet_view"] = {
            "view_mode": str(ctrl.viewMode),
            "trajectory_ready": bool(ctrl.trajectoryReady),
            "trajectory_message": str(ctrl.trajectoryMessage),
            "trajectory_rows": [dict(r) for r in ctrl.trajectoryRows],
            "planet_payload_keys": sorted((ctrl.planetPayload or {}).keys()) if isinstance(ctrl.planetPayload, dict) else [],
            "has_earth_url": bool(ctrl.earthTextureUrl),
        }
        self.result["screenshots"].append(_grab(self.sh, "full_chain_planet"))
        self.stage = 4
        self.next(120)

    def s_impact(self) -> None:
        ctrl = self.flight
        ctrl.setViewMode("ship")
        ctrl.mockForceDescent(24.0, 10.0)
        ctrl.advanceSim(1.0)
        ctrl.advanceSim(0.06)
        self.rec_win("after_ground_impact")
        events = [dict(e) for e in ctrl.eventsModel]
        self.result["steps"]["ground_impact_explosion"] = {
            "events_model_count": len(events),
            "events": events[-12:],
            "has_ground_contact_event": any("GroundContact" in str(e) for e in events),
            "has_ground_impact_event": any("GroundImpact" in str(e) for e in events),
            "has_explosion_event": any("Explosion" in str(e) or "PartDestroyed" in str(e) for e in events),
            "fx_active": bool(ctrl._fx_active),
            "fx_shape_count": len(ctrl._fx),
            "hp_model": [dict(h) for h in ctrl.hpModel],
            "telemetry": {k: ctrl.telemetry.get(k) for k in ("altitude_m", "speed_m_s", "hp", "status")} if isinstance(ctrl.telemetry, dict) else {},
        }
        self.stage = 5
        # Let the ship Scene3D render again after leaving planet view before
        # grabbing the impact frame (same Qt 6.12 never-exposed grab guard).
        from PySide6.QtCore import QTimer
        QTimer.singleShot(350, self._impact_shot)

    def _impact_shot(self) -> None:
        try:
            self.result["screenshots"].append(_grab(self.sh, "full_chain_impact"))
        except BaseException as exc:
            self.result["error"] = traceback.format_exc()
            self.finish()
            return
        self.next()

    def s_home(self) -> None:
        self.sh._goto_now("home", mock=True)
        self.rec_win("home_return")
        self.result["steps"]["single_window"] = {
            "always_one_window": all(w["at"].get("visible_windows", 0) == 1 and w["at"].get("visible_top_level_widgets", 0) == 0 for w in self.result["windows"]),
            "counts": [w["at"].get("visible_windows", 0) for w in self.result["windows"]],
            "controllers": [w["controller"] for w in self.result["windows"]],
        }
        self.stage = 6
        self.next(100)

    def finish(self) -> None:
        self.result["qt_messages"] = self.cap.summary()
        self.result["ok"] = bool(
            "error" not in self.result
            and self.result.get("steps", {}).get("design_save", {}).get("saved_file_exists")
            and self.result.get("steps", {}).get("flight_same_window", {}).get("service_ready")
            and self.result.get("steps", {}).get("space_stage_activate", {}).get("engine_active")
            and self.result.get("steps", {}).get("planet_view", {}).get("trajectory_ready")
            and self.result.get("steps", {}).get("ground_impact_explosion", {}).get("has_ground_impact_event")
            and self.result.get("steps", {}).get("single_window", {}).get("always_one_window")
        )
        write_json("full_chain.json", self.result)
        lines = ["PCWEngine UI v4.1 full chain (mock core, one real window)",
                 f"ok={self.result['ok']} single_window={self.result.get('steps', {}).get('single_window')}",
                 f"design_save={self.result.get('steps', {}).get('design_save')}",
                 f"flight_same_window={self.result.get('steps', {}).get('flight_same_window')}",
                 f"space_stage_activate={self.result.get('steps', {}).get('space_stage_activate')}",
                 f"planet_view={self.result.get('steps', {}).get('planet_view')}",
                 f"ground_impact={self.result.get('steps', {}).get('ground_impact_explosion')}",
                 f"qt_warnings={self.result['qt_messages']['warning_count']} qt_errors={self.result['qt_messages']['error_count']} py_exceptions={self.result['qt_messages']['python_exception_count']}"]
        (OUT / "full_chain.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.sh.close()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()


def run_chain() -> None:
    from PySide6.QtWidgets import QApplication
    from pcw_ui.v4.shell import AppShell
    cap = MsgCapture()
    cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=True, width=1320, height=800)
    suite = ChainSuite(sh, cap)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(500, suite.start)
    rc = sh.start()
    print("[chain suite] rc=", rc)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", choices=["design", "switches", "real_flight", "chain"], required=True)
    args = ap.parse_args()
    {"design": run_design, "switches": run_switches, "real_flight": run_real_flight, "chain": run_chain}[args.suite]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())