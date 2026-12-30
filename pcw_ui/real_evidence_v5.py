"""Real-core v5 evidence: real pcw-headless craft-serve/serve + real desktop window.

Outputs (all labelled "real_core_v5"):
  real_design.png, node_lock_real.json, auto_resize_trace_real.json, properties_real.json,
  real_launch.png, launch_clearance.json, real_core_orientation_v5.json,
  throttle_sync_real.json, rings_geometry_real.json
Run:  D:\\app\\Python312\\python.exe pcw_ui\\real_evidence_v5.py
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
OUT = ROOT / "reports" / "ui_redesign" / "v5"
SHOTS = OUT / "screenshots"


def wj(name: str, data: Any) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class MsgCap:
    def __init__(self) -> None:
        self.warnings: List[str] = []; self.errors: List[str] = []; self.other: List[str] = []; self.pyexc: List[str] = []

    def install(self) -> None:
        from PySide6.QtCore import qInstallMessageHandler, QtMsgType
        cap = self
        def h(mode, ctx, msg):
            t = str(msg)
            (cap.warnings if mode == QtMsgType.QtWarningMsg else (cap.errors if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) else cap.other)).append(t)
            try: sys.stderr.write(t + "\n")
            except Exception: pass
        qInstallMessageHandler(h)
        def eh(et, ev, tb): cap.pyexc.append("".join(traceback.format_exception(et, ev, tb)))
        sys.excepthook = eh

    def summary(self) -> Dict[str, Any]:
        return {"warning_count": len(self.warnings), "error_count": len(self.errors), "python_exception_count": len(self.pyexc),
                "qml_typeerror_count": sum("TypeError" in s for s in self.warnings + self.errors), "warnings": self.warnings, "errors": self.errors, "python_exceptions": self.pyexc}


def settle(ms: int = 350) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop(); QTimer.singleShot(int(ms), loop.quit); loop.exec()


def snap(sh, name: str, ms: int = 420) -> Dict[str, Any]:
    SHOTS.mkdir(parents=True, exist_ok=True)
    settle(ms)
    p = SHOTS / f"{name}.png"
    img = sh.view.grabWindow()
    ok = bool(img is not None and not img.isNull() and img.save(str(p)))
    return {"name": name, "file": f"screenshots/{name}.png", "ok": ok, "width": int(img.width()) if img else 0, "height": int(img.height()) if img else 0}


def an(resp: Any) -> Dict[str, Any]:
    if not isinstance(resp, dict):
        return {}
    return resp.get("analysis") or (resp.get("result") or {}).get("analysis") or {}


class RealV5Suite:
    def __init__(self, sh, cap: MsgCap) -> None:
        self.sh = sh; self.cap = cap
        self.result: Dict[str, Any] = {"label": "real_core_v5: pcw-headless craft-serve/serve + real desktop window", "screenshots": {}}
        self.design_result: Dict[str, Any] = {"label": "real_core_v5, real window"}
        self.t0 = time.monotonic()
        self.throttle_rows: List[Dict[str, Any]] = []
        self.throttle_stage = 0
        self.real_craft = OUT / "v5_real_craft.pcwcraft.json"

    # ---------------------------------------------------------------- design
    def start_design(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("design", mock=False)
        except BaseException:
            self.design_result["error"] = traceback.format_exc(); self.fail()
            return
        QTimer.singleShot(600, self._poll_design)

    def _poll_design(self, n: int = 0) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.sh._controller
            ready = bool(getattr(c, "serviceReady", False)) if c is not None else False
            if not ready and n < 50:
                QTimer.singleShot(150, lambda: self._poll_design(n + 1)); return
            self.design_result["service_ready"] = ready
            self.design_result["service_status"] = str(getattr(c, "serviceStatus", ""))
            self.design_result["service_detail"] = str(getattr(c, "serviceDetail", ""))
            if not ready:
                self.design_result["error"] = "real craft-serve not ready"; self.fail(); return
            c.newCraft(); c.buildDemoCraft()
            c.saveAs(str(self.real_craft))
            self.design_result["parts_built"] = [{"uid": p["uid"], "def": p["def"], "assembly_id": p.get("assembly_id")} for p in c._analysis_parts()]
            self.design_result["catalog_visible"] = [p["id"] for p in c.mvpCatalogModel]
            self.design_result["revision_after_demo"] = c.revision
            self.c = c
            tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
            c.selectPart(tank); c._refresh_overlays()
            QTimer.singleShot(500, self._design_snap)
        except BaseException:
            self.design_result["error"] = traceback.format_exc(); self.fail()

    def _design_snap(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            c = self.c
            self.result["screenshots"]["real_design"] = snap(self.sh, "real_design")
            # real catalog properties
            cat = c.client.catalog().get("catalog", {})
            props = {p["id"]: p.get("properties") or [] for p in cat.get("parts", []) if p.get("mvp_visible")}
            self.design_result["catalog_properties_counts"] = {k: len(v) for k, v in props.items()}
            self.design_result["catalog_properties_keys"] = {k: [f.get("key") for f in v] for k, v in props.items()}
            # node occupancy / locks from real core on tank with both ends connected
            tank = next(p["uid"] for p in c._analysis_parts() if p["def"] == "tank_steel_kerolox")
            eng = next(p["uid"] for p in c._analysis_parts() if p["def"] == "engine_kerolox_liquid")
            self.tank = tank; self.eng = eng
            p1 = next(p for p in c._analysis_parts() if p["uid"] == tank)
            node_lock: Dict[str, Any] = {"label": "real_core_v5, real window + pcw-headless craft-serve", "tank_uid": tank, "engine_uid": eng}
            node_lock["attached_both"] = {
                "node_occupancy": p1.get("node_occupancy"), "geometry_locks": p1.get("geometry_locks"),
                "geometry_editability": p1.get("geometry_editability"), "selectedInfo": {k: c.selectedInfo.get(k) for k in ("r_top_locked", "r_bottom_locked", "height_locked", "extend_top", "extend_bottom", "lock_message")},
                "handles": [{"kind": h["kind"], "locked": h["locked"]} for h in c.shapeHandles],
                "inspector_groups": c.inspectorGroups,
            }
            rev0 = c.revision
            c.selectPart(tank); c._set_schema_property(tank, "height_m", "4.1")
            p1b = next(p for p in c._analysis_parts() if p["uid"] == tank)
            node_lock["height_edit_both_occupied"] = {"revision_before": rev0, "revision_after": c.revision, "height_after": p1b.get("height_m"),
                                                     "rejected": abs(float(p1b.get("height_m", 0)) - 3.5) < 1e-6 and c.revision == rev0,
                                                     "status": c.statusText, "tone": c.statusTone}
            # radius on occupied end MUST still work on real core
            c.selectPart(tank); c._submit_geometry(tank, 1.0, 0.95, float(p1b.get("height_m", 3.5)), auto_resize=False)
            p1c = next(p for p in c._analysis_parts() if p["uid"] == tank)
            node_lock["radius_occupied_top_editable"] = {"r_top_requested_m": 0.95, "r_top_after": p1c.get("r_top_m"), "revision": c.revision, "ok": abs(float(p1c.get("r_top_m", 0)) - 0.95) < 1e-6}
            # detach engine -> bottom free, top occupied -> height editable only extending bottom
            c.selectPart(eng); c.detachSelectedUid(eng)
            p2 = next(p for p in c._analysis_parts() if p["uid"] == tank)
            node_lock["after_detach_engine"] = {"node_occupancy": p2.get("node_occupancy"), "geometry_locks": p2.get("geometry_locks"),
                                                "geometry_editability": p2.get("geometry_editability"), "assemblies": c._analysis.get("assemblies"),
                                                "handles": [{"kind": h["kind"], "locked": h["locked"]} for h in c.shapeHandles]}
            h_before = float(p2.get("height_m", 3.5)); rev1 = c.revision
            c.selectPart(tank); c._set_schema_property(tank, "height_m", "4.0")
            p2b = next(p for p in c._analysis_parts() if p["uid"] == tank)
            node_lock["height_edit_one_end_free"] = {"height_before": h_before, "height_after": p2b.get("height_m"), "revision_before": rev1, "revision_after": c.revision,
                                                     "ok": abs(float(p2b.get("height_m", 0)) - 4.0) < 1e-6, "status": c.statusText}
            wj("node_lock_real.json", node_lock)
            # direct client negative/lock checks on a separate real craft-serve process (no controller mutation)
            self._real_core_geometry_probes()
            self.design_result["saved"] = str(self.real_craft.name)
            self.design_result["saved_before_lock_mutations"] = True
            self.design_result["qt_messages_at_design_end"] = self.cap.summary()
            wj("real_design.json", self.design_result)
            QTimer.singleShot(200, self._goto_flight)
        except BaseException:
            self.design_result["error"] = traceback.format_exc(); self.design_result["node_lock_partial"] = True
            wj("real_design.json", self.design_result); self.fail()

    def _real_core_geometry_probes(self) -> None:
        from pcw_ui.v4 import craft_protocol as cp
        from pcw_ui.design.craft_client import CraftServeError
        cl = cp.create_craft_client(mock=False, cwd=ROOT); cl.start()
        tr: Dict[str, Any] = {"label": "real_core_v5, separate pcw-headless craft-serve"}
        try:
            cl.new("ctrl_uncrewed")
            r = cl.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
            tk = next(p["uid"] for p in an(r)["parts"] if p["def"] == "tank_steel_kerolox")
            # auto_resize true: only direct neighbour ctrl changed
            r = cl.set_geometry(tk, r_top_m=1.15, auto_resize=True)
            a = an(r)
            c0 = next(p for p in a["parts"] if p["uid"] == 0)
            tr["auto_on"] = {"auto_resized_uids": r.get("auto_resized_uids") or (r.get("result") or {}).get("auto_resized_uids"),
                             "ctrl_r_bottom_m": c0.get("r_bottom_m"), "ctrl_r_top_m": c0.get("r_top_m"), "warnings": (r.get("validation") or {}).get("warnings") or r.get("warnings") or []}
            # auto_resize false warning only self changed
            r = cl.set_geometry(tk, r_top_m=1.05, auto_resize=False)
            a = an(r); tk1 = next(p for p in a["parts"] if p["uid"] == tk); c0b = next(p for p in a["parts"] if p["uid"] == 0)
            tr["auto_off"] = {"tank_r_top_m": tk1.get("r_top_m"), "ctrl_r_bottom_m": c0b.get("r_bottom_m"),
                              "warnings": (r.get("validation") or {}).get("warnings") or r.get("warnings") or []}
            # out of range atomic rollback
            rev_before = cl.revision
            err = None
            try:
                cl.set_geometry(tk, r_bottom_m=0.18, auto_resize=True)
            except CraftServeError as e:
                err = {"code": e.code, "message": e.message}
            tr["auto_out_of_range"] = {"error": err, "revision_before": rev_before, "revision_after": cl.revision}
            # single occupied top, extend bottom ok; extend top rejected node_occupied
            r_ok = cl.set_geometry(tk, height_m=4.0, extend_end="bottom")
            tr["extend_bottom_ok"] = {"height_after": next(p for p in an(r_ok)["parts"] if p["uid"] == tk).get("height_m")}
            rev_b = cl.revision; err2 = None
            try:
                cl.set_geometry(tk, height_m=4.2, extend_end="top")
            except CraftServeError as e:
                err2 = {"code": e.code, "message": e.message}
            tr["extend_top_rejected"] = {"error": err2, "revision_unchanged": cl.revision == rev_b}
            # two ends occupied -> height locked
            r = cl.add_part("engine_kerolox_liquid", attach_to={"uid": tk, "node": "bottom"})
            tkp = next(p for p in an(r)["parts"] if p["uid"] == tk)
            tr["both_occupied"] = {"node_occupancy": tkp.get("node_occupancy"), "geometry_locks": tkp.get("geometry_locks"), "geometry_editability": tkp.get("geometry_editability")}
            rev_c = cl.revision; err3 = None
            try:
                cl.set_geometry(tk, height_m=4.5)
            except CraftServeError as e:
                err3 = {"code": e.code, "message": e.message}
            tr["height_both_rejected"] = {"error": err3, "revision_unchanged": cl.revision == rev_c}
        finally:
            cl.close()
        wj("auto_resize_trace_real.json", tr)
        self.design_result["auto_resize_real"] = tr

    # ---------------------------------------------------------------- flight
    def _goto_flight(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self.sh._goto_now("flight", mock=False, craft_path=str(self.real_craft), from_design=False)
            self.flight_goto_t = time.monotonic()
            self.flight_attempts = 0
            QTimer.singleShot(250, self._poll_flight)
        except BaseException:
            self.result["error"] = traceback.format_exc(); self.fail()

    def _poll_flight(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            ctrl = self.sh._controller
            self.flight_attempts += 1
            ready = bool(getattr(ctrl, "serviceReady", False)) if ctrl is not None else False
            has_frame = bool(getattr(ctrl, "_derived", {}).get("attitude")) and bool(getattr(ctrl, "_derived", {}).get("position_frame_m"))
            if (ready and has_frame) or self.flight_attempts > 60:
                try:
                    if not getattr(ctrl, "_paused", False):
                        ctrl.togglePause()
                except Exception:
                    pass
                self.fc = ctrl
                QTimer.singleShot(350, self._capture_flight)
            else:
                QTimer.singleShot(120, self._poll_flight)
        except BaseException:
            self.result["error"] = traceback.format_exc(); self.fail()

    def _capture_flight(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            ctrl = self.fc
            d = getattr(ctrl, "_derived", {}) or {}
            sc = ctrl._scene; cam = sc.camera
            from pcw_ui.render import frames as fr
            raw_att = d.get("attitude")
            q_enu = tuple(float(v) for v in raw_att) if isinstance(raw_att, (list, tuple)) and len(raw_att) == 4 else None
            q_render = fr.attitude_render_from_core(d)
            rocket_q = tuple(float(v) for v in getattr(sc, "_rocket_quat", q_render))
            up_world = fr.quat_rotate((0.0, 1.0, 0.0), rocket_q)
            p0 = cam.project((0.0, 0.0, 0.0)); p1 = cam.project((up_world[0] * 2.0, up_world[1] * 2.0, up_world[2] * 2.0))
            tilt = None; anchor_err = None
            if p0 is not None and p1 is not None:
                dx = p1[0] - p0[0]; dy = p1[1] - p0[1]; ln = math.hypot(dx, dy)
                tilt = math.degrees(math.atan2(abs(dx), abs(dy))) if ln > 1e-9 else 0.0
                if dy < 0 and dx == 0: tilt = 0.0
            anchor = cam.project(tuple(getattr(sc, "_anchor", (0.0, 0.0, 0.0))))
            if anchor is not None:
                anchor_err = math.hypot(anchor[0] - cam.width * 0.5, anchor[1] - cam.height * 0.5)
            shot = snap(self.sh, "real_launch", 350)
            self.result["screenshots"]["real_launch"] = shot
            # launch clearance from real core data
            pos = [float(v) for v in (d.get("position_frame_m") or [0, 0, 0])]
            com = [float(v) for v in (d.get("com_local_m") or [0, 0, 0])]
            ls = d.get("launch_site") if isinstance(d.get("launch_site"), dict) else (getattr(ctrl, "_launch_site", {}) or {})
            R = float(ls.get("earth_radius_m", 6371000.0) or 6371000.0)
            pad_alt = float(ls.get("pad_top_altitude_m", 0.0) or 0.0)
            ground_alt = float(ls.get("ground_altitude_m", 0.0) or 0.0)
            r_mag = math.sqrt(sum(x * x for x in pos))
            parts = list((ctrl._analysis.get("parts") or []))
            lows = []
            for p in parts:
                pl = p.get("position_local_m") or [0, 0, 0]
                h = float(p.get("height_m", 0.0) or 0.0)
                low_local_y = float(pl[1]) - h * 0.5
                eg = p.get("engine_geometry") if isinstance(p.get("engine_geometry"), dict) else {}
                cands = [p.get("nozzle_exit_local_m"), eg.get("exit_local_m"), eg.get("nozzle_exit_local_m"), eg.get("exit_local"), eg.get("exit")]
                for egl in cands:
                    if isinstance(egl, (list, tuple)) and len(egl) >= 3:
                        low_local_y = min(low_local_y, float(egl[1])); break
                lows.append({"uid": p.get("uid"), "def": p.get("def"), "lowest_local_y": round(low_local_y, 5),
                             "height_m": h, "position_local_m": pl, "engine_geometry_keys": sorted(eg.keys()) if eg else []})
            # relative to COM along craft-local Y (rocket assumed upright at launch); ECI radial altitude of lowest
            lowest_rel_com = min((q["lowest_local_y"] for q in lows), default=0.0) - com[1]
            com_alt = r_mag - R
            lowest_alt = com_alt + lowest_rel_com
            clearance = lowest_alt - pad_alt
            self.result.update({
                "service_ready": bool(getattr(ctrl, "serviceReady", False)),
                "service_status": str(getattr(ctrl, "serviceStatus", "")),
                "service_detail": str(getattr(ctrl, "serviceDetail", "")),
                "first_frame_seen": bool(d.get("attitude")),
                "tick": d.get("tick"), "frame_name": d.get("frame_name"),
                "position_frame_m": pos, "com_local_m": com,
                "attitude_core_enu": raw_att,
                "attitude_render_quat": list(q_render), "rocket_scene_quat": list(rocket_q),
                "rocket_up_world": list(up_world),
                "projection": {"com_screen": list(p0) if p0 else None, "top_screen": list(p1) if p1 else None,
                               "tilt_from_screen_up_deg": None if tilt is None else round(tilt, 5), "upright": bool(tilt is not None and tilt < 2.0),
                               "anchor_screen": list(anchor) if anchor else None, "anchor_center_error_px": None if anchor_err is None else round(anchor_err, 4)},
                "camera": {"yaw": round(float(cam.yaw), 4), "pitch": round(float(cam.pitch), 4), "dist": round(float(cam.dist), 4),
                           "mode": getattr(cam, "mode", ""), "locked_target": [round(float(v), 4) for v in getattr(cam, "locked_target", (0, 0, 0))]},
                "paused_after_first_frame": bool(getattr(ctrl, "_paused", False)),
                "window": self.sh.sample_window_count("v5_real"),
                "qt_messages": self.cap.summary(),
                "engine_geometry": next((p.get("engine_geometry") for p in parts if p.get("def") == "engine_kerolox_liquid"), None),
            })
            launch_clearance = {
                "label": "real_core_v5, real window + pcw-headless serve",
                "launch_site": ls, "earth_radius_m": R, "com_altitude_m": round(com_alt, 5),
                "com_local_m": com, "position_frame_m": pos,
                "parts_lowest": lows, "lowest_part_relative_to_com_m": round(lowest_rel_com, 5),
                "lowest_point_altitude_m": round(lowest_alt, 5), "pad_top_altitude_m": pad_alt, "ground_altitude_m": ground_alt,
                "clearance_above_pad_m": round(clearance, 5), "clearance_above_ground_m": round(lowest_alt - ground_alt, 5),
                "above_pad": bool(clearance >= -0.02), "not_below_ground": bool(lowest_alt - ground_alt >= -0.02),
                "render_pad_top_y": getattr(ctrl, "_pad_top_y", None), "render_ground_y": getattr(ctrl, "_ground_y", None),
                "telemetry_altitude_m": (getattr(ctrl, "telemetry", {}) or {}).get("altitude"),
                "hardcoded_pad_5_used": bool(abs(float(getattr(ctrl, "_pad_top_y", 0.0)) - 5.0) < 1e-6),
                "method": "lowest altitude = |position_frame_m| - R_earth + (min part local lowest - com_local_m[1]); parts lowest = min(position_local_m.y - height/2, nozzle_exit_local_m.y)",
            }
            # also include mock clearance section if present
            mock_lc = None
            try:
                if (OUT / "launch_clearance_mock.json").is_file():
                    mock_lc = json.loads((OUT / "launch_clearance_mock.json").read_text(encoding="utf-8"))
            except Exception:
                mock_lc = None
            wj("launch_clearance.json", {"mock_adapter_v5": mock_lc, "real_core_v5": launch_clearance})
            self.result["launch_clearance"] = launch_clearance
            # rings model counts from real flight controller
            rm = ctrl.ringModel or {}
            cx = float(rm.get("cx", 0.0)); cy = float(rm.get("cy", 0.0))
            def _quads(arr):
                qs = [0, 0, 0, 0]; a = list(arr or [])
                for i in range(0, len(a) - 1, 2):
                    dx = float(a[i]) - cx; dy = float(a[i + 1]) - cy
                    if dx == 0 and dy == 0: continue
                    qs[(0 if dx >= 0 else 1) + (0 if dy < 0 else 2)] += 1
                return qs
            blue_all = list(rm.get("blue") or []) + list(rm.get("blueBack") or [])
            wj("rings_geometry_real.json", {
                "label": "real_core_v5, real window", "visible": bool(ctrl.ringsVisible),
                "orange_points": len(rm.get("orange") or []) // 2, "blue_front_points": len(rm.get("blue") or []) // 2,
                "blue_back_points": len(rm.get("blueBack") or []) // 2, "blue_total_points": len(blue_all) // 2,
                "blue_quadrant_counts": _quads(blue_all), "orange_quadrant_counts": _quads(rm.get("orange")),
                "blue_all_quadrants_populated": all(q > 0 for q in _quads(blue_all)),
                "orange_all_quadrants_populated": all(q > 0 for q in _quads(rm.get("orange"))),
                "orangeOk": rm.get("orangeOk"), "blueOk": rm.get("blueOk"), "heading": rm.get("heading"),
                "az": rm.get("az"), "el": rm.get("el"), "camera_dist": round(float(cam.dist), 4),
            })
            self.result["ok"] = bool(self.result["service_ready"] and self.result["first_frame_seen"]
                                     and self.result["projection"]["upright"] and shot.get("ok")
                                     and launch_clearance["above_pad"] and launch_clearance["not_below_ground"])
            wj("real_core_orientation_v5.json", self.result)
            # throttle true readback on real core
            try:
                if getattr(ctrl, "_paused", False):
                    ctrl.togglePause()
            except Exception:
                pass
            QTimer.singleShot(200, self._throttle_next)
        except BaseException:
            self.result["error"] = traceback.format_exc(); wj("real_core_orientation_v5.json", self.result); self.fail()

    def _throttle_next(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            ctrl = self.fc
            vals = [None, ("zero", 0.0), ("mid", 0.42), ("full", 1.0), ("zero_again", 0.0)]
            if self.throttle_stage >= len(vals):
                wj("throttle_sync_real.json", {"label": "real_core_v5, real window + pcw-headless serve + real desktop window",
                                               "rows": self.throttle_rows,
                                               "all_ui_equal_core": all(r.get("ui_throttleCore") is not None and r.get("core_controls_throttle") is not None
                                                                        and abs(float(r["ui_throttleCore"]) - float(r["core_controls_throttle"])) < 1e-6 for r in self.throttle_rows),
                                               "qt_messages": self.cap.summary()})
                self.finish()
                return
            v = vals[self.throttle_stage]
            if v is None:
                self.throttle_rows.append({"step": "initial_readback"})
                self.throttle_stage += 1
                self._read_throttle()
                QTimer.singleShot(250, self._throttle_next)
                return
            name, val = v
            ctrl.setThrottle(float(val))
            self.throttle_rows.append({"step": name, "sent": float(val)})
            self.throttle_stage += 1
            QTimer.singleShot(500, self._throttle_record_and_next)
        except BaseException:
            self.result["error"] = traceback.format_exc(); wj("real_core_orientation_v5.json", self.result); self.fail()

    def _throttle_record_and_next(self) -> None:
        from PySide6.QtCore import QTimer
        try:
            self._read_throttle()
            QTimer.singleShot(250, self._throttle_next)
        except BaseException:
            self.result["error"] = traceback.format_exc(); wj("real_core_orientation_v5.json", self.result); self.fail()

    def _read_throttle(self) -> None:
        ctrl = self.fc
        d = getattr(ctrl, "_derived", {}) or {}
        controls = d.get("controls") if isinstance(d.get("controls"), dict) else {}
        core = controls.get("throttle")
        if core is None and isinstance(d.get("control"), dict):
            core = d["control"].get("throttle")
        row = self.throttle_rows[-1]
        row["core_controls_throttle"] = core
        row["ui_throttleCore"] = getattr(ctrl, "throttleCore", None)
        tel = getattr(ctrl, "telemetry", {}) or {}
        row["ui_throttleText"] = tel.get("throttleText")
        row["engineActive"] = bool(getattr(ctrl, "engineActive", False))

    def fail(self) -> None:
        wj("real_core_error.json", {"error": self.result.get("error"), "design_result": self.design_result, "qt_messages": self.cap.summary()})
        self.finish()

    def finish(self) -> None:
        self.result["qt_messages_final"] = self.cap.summary()
        wj("real_evidence_summary.json", {**self.result, "design": self.design_result})
        try: self.sh.close()
        except Exception: pass
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from pcw_ui.v4.shell import AppShell
    OUT.mkdir(parents=True, exist_ok=True)
    cap = MsgCap(); cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=False, width=1320, height=800)
    suite = RealV5Suite(sh, cap)
    QTimer.singleShot(600, suite.start_design)
    rc = sh.start()
    print("[real v5 evidence] rc=", rc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())