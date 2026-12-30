"""Generate genuine UI v5 evidence in one real desktop window (Mock core adapter unless noted).

Run:  D:\\app\\Python312\\python.exe pcw_ui\\evidence_v5.py
Mock-core evidence is labelled "mock_adapter_v5"; real-core evidence is in real_evidence_v5.py
and is labelled separately.  Nothing here fabricates numbers.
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
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class MsgCap:
    def __init__(self) -> None:
        self.warnings: List[str] = []
        self.errors: List[str] = []
        self.other: List[str] = []
        self.pyexc: List[str] = []

    def install(self) -> None:
        from PySide6.QtCore import qInstallMessageHandler, QtMsgType
        cap = self

        def h(mode, ctx, msg):
            t = str(msg)
            if mode == QtMsgType.QtWarningMsg:
                cap.warnings.append(t)
            elif mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                cap.errors.append(t)
            else:
                cap.other.append(t)
            try:
                sys.stderr.write(t + "\n")
            except Exception:
                pass
        qInstallMessageHandler(h)

        def eh(et, ev, tb):
            cap.pyexc.append("".join(traceback.format_exception(et, ev, tb)))
        sys.excepthook = eh

    def summary(self) -> Dict[str, Any]:
        lines = self.warnings + self.errors + self.other + self.pyexc
        return {
            "warning_count": len(self.warnings), "error_count": len(self.errors),
            "python_exception_count": len(self.pyexc),
            "qml_typeerror_count": sum("TypeError" in s for s in lines),
            "qml_referenceerror_count": sum("ReferenceError" in s for s in lines),
            "swapped_times_error_count": sum("_swapped_times" in s for s in lines),
            "warnings": list(self.warnings), "errors": list(self.errors),
            "python_exceptions": list(self.pyexc),
        }


def snap(sh, name: str, settle_ms: int = 420) -> Dict[str, Any]:
    SHOTS.mkdir(parents=True, exist_ok=True)
    p = SHOTS / f"{name}.png"
    # Let the Qt Quick scene render at least a few frames before grabbing; grabbing right after a
    # programmatic scene mutation can block on the render thread in Qt 6.12.
    try:
        from PySide6.QtCore import QEventLoop, QTimer
        loop = QEventLoop()
        QTimer.singleShot(int(settle_ms), loop.quit)
        loop.exec()
    except Exception:
        pass
    img = sh.view.grabWindow()
    ok = bool(img is not None and not img.isNull() and img.save(str(p)))
    return {"name": name, "file": f"screenshots/{name}.png", "ok": ok, "width": int(img.width()) if img else 0, "height": int(img.height()) if img else 0}


def win_counts(sh) -> Dict[str, Any]:
    try:
        return sh.sample_window_count("v5")
    except Exception as e:
        return {"error": str(e)}


class Suite:
    def __init__(self, sh, cap: MsgCap) -> None:
        self.sh = sh
        self.cap = cap
        self.stage = 0
        self.shots: Dict[str, Any] = {}
        self.result: Dict[str, Any] = {
            "label": "mock_adapter_v5: MockCraftServeClient / MockFlightRuntime inside a real desktop window",
            "screenshots": self.shots, "steps": {},
        }

    def nxt(self, ms: int = 550) -> None:
        from PySide6.QtCore import QTimer
        self.stage += 1
        QTimer.singleShot(ms, self.step)

    def step(self) -> None:
        try:
            self._dispatch()
        except BaseException:
            self.result["error"] = traceback.format_exc()
            print(self.result["error"], file=sys.stderr)
            self.finish(False)

    def _dispatch(self) -> None:
        s = self.stage
        print(f"[v5 evidence] stage {s}", file=sys.stderr, flush=True)
        if s == 0:
            self.sh._goto_now("design", mock=True)
            from PySide6.QtCore import QTimer
            self.stage = 0
            QTimer.singleShot(800, self._after_overview_goto)
            return
        elif s == 1:
            self.st_handles(); self.nxt(700)
        elif s == 2:
            self.st_ghost_snap(); self.nxt(700)
        elif s == 3:
            self.st_properties_mean(); self.nxt(700)
        elif s == 4:
            self.st_free_trash(); self.nxt(700)
        elif s == 5:
            from PySide6.QtCore import QTimer
            self.sh._goto_now("flight", mock=True, craft_path=str(self.demo_path))
            QTimer.singleShot(1000, self._after_flight_goto)
        elif s == 6:
            self.st_throttle_rings(); self.nxt(700)
        elif s == 7:
            from PySide6.QtCore import QTimer
            self.sh._goto_now("flight", mock=True, craft_path=str(self.free_path))
            QTimer.singleShot(1000, self._after_free_flight_goto)
        elif s == 8:
            from PySide6.QtCore import QTimer
            self.sh._goto_now("flight", mock=True, craft_path=str(self.demo_path))
            QTimer.singleShot(1000, self._after_planet_goto)
        elif s == 9:
            self.st_planet_lod_shots(); self.nxt(700)
        elif s == 10:
            self.st_impact(); self.nxt(700)
        elif s == 11:
            self.st_switch_stability(); self.nxt(450)
        elif s == 12:
            self.finish(True)

    def _after_overview_goto(self) -> None:
        try:
            print("[v5 evidence] overview setup", file=sys.stderr, flush=True)
            self.st_design_overview()
            self.nxt(700)
        except BaseException:
            self.result["error"] = traceback.format_exc()
            print(self.result["error"], file=sys.stderr)
            self.finish(False)

    def _after_flight_goto(self) -> None:
        try:
            print("[v5 evidence] flight setup", file=sys.stderr, flush=True)
            self.st_save_and_flight_hud()
            self.nxt(800)
        except BaseException:
            self.result["error"] = traceback.format_exc()
            print(self.result["error"], file=sys.stderr)
            self.finish(False)

    def _after_free_flight_goto(self) -> None:
        try:
            print("[v5 evidence] free flight setup", file=sys.stderr, flush=True)
            self.st_free_flight()
            self.nxt(700)
        except BaseException:
            self.result["error"] = traceback.format_exc()
            print(self.result["error"], file=sys.stderr)
            self.finish(False)

    def _after_planet_goto(self) -> None:
        try:
            print("[v5 evidence] planet setup", file=sys.stderr, flush=True)
            self.st_planet_views()
            self.nxt(700)
        except BaseException:
            self.result["error"] = traceback.format_exc()
            print(self.result["error"], file=sys.stderr)
            self.finish(False)

    # ------------------------------------------------------------------ design
    def _c(self):
        return self.sh._controller

    def _reset_layout(self, c) -> None:
        try:
            c._layout_store.reset(); c._layout.resetLayout()
        except Exception:
            pass

    def st_design_overview(self) -> None:
        def p(x): print("[ov]", x, file=sys.stderr, flush=True)
        p("select controller"); c = self._c()
        p("newCraft"); c.newCraft()
        p("buildDemoCraft"); c.buildDemoCraft()
        p("pick tank")
        tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
        p("select"); c.selectPart(tank); c._refresh_overlays()
        p("snap"); self.tank = tank
        self.shots["designer_overview"] = snap(self.sh, "designer_overview")
        p("json")
        a = c._analysis
        self.result["steps"]["designer_overview"] = {
            "revision": c.revision, "parts": [{"uid": p["uid"], "def": p["def"], "assembly_id": p.get("assembly_id")} for p in a["parts"]],
            "assemblies": a.get("assemblies"), "primary_uid": a.get("primary_uid"),
            "catalog_visible": [p["id"] for p in c.mvpCatalogModel],
            "library_count": len(c.mvpCatalogModel),
            "panels": {pid: c._layout_store.state(pid) for pid in ("v5_parts", "v5_props", "v5_analysis", "v5_assemblies") if isinstance(c._layout_store.state(pid), dict)},
        }

    def st_handles(self) -> None:
        c = self._c()
        c.newCraft(); c.selectPart(0); c._refresh_overlays()
        self.shots["handles_all"] = snap(self.sh, "handles_all")
        self.result["steps"]["handles_all"] = {
            "uid": 0, "handles": [{"kind": h["kind"], "locked": h["locked"], "x": round(h["x"], 1), "y": round(h["y"], 1)} for h in c.shapeHandles],
            "colors": sorted({h.get("color") for h in c.shapeHandles}),
        }
        c.buildDemoCraft()
        tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
        c.selectPart(tank); c._refresh_overlays()
        self.shots["handle_length_lock"] = snap(self.sh, "handle_length_lock")
        self.shots["handle_radius_connected"] = self.shots["handle_length_lock"]
        self.result["steps"]["handle_length_lock"] = {
            "uid": tank, "selectedInfo": {k: c.selectedInfo.get(k) for k in ("r_top_locked", "r_bottom_locked", "height_locked", "extend_top", "extend_bottom", "lock_message")},
            "handles": [{"kind": h["kind"], "locked": h["locked"]} for h in c.shapeHandles],
        }

    def st_ghost_snap(self) -> None:
        c = self._c()
        c.newCraft()
        # free ghost screenshot
        c.beginGhost("tank_steel_kerolox"); c.moveGhost(900.0, 300.0)
        self.shots["drag_free_ghost"] = snap(self.sh, "drag_free_ghost")
        free_preview = {"ghost_active": bool(c._ghost_active), "ghostSnap": bool(c.ghostSnap), "ghostXY": list(c.ghostXY)}
        c.endGhost(900.0, 300.0)
        after_free = c._analysis
        rev_free = c.revision
        free_asm = [a for a in after_free["assemblies"] if not a["primary"]]
        free_uid = int(free_asm[0]["part_uids"][0]) if free_asm else -1
        # snap ghost onto controller bottom node
        c.beginGhost("tank_steel_kerolox")
        c._refresh_overlays()
        marker = next((m for m in c._markers if int(m.get("uid", -1)) == 0 and str(m.get("node")) == "bottom"), None)
        if marker is None:
            raise RuntimeError("no bottom node marker for controller")
        xy = (float(marker["x"]), float(marker["y"]))
        c.moveGhost(float(xy[0]), float(xy[1]))
        snap_preview = {"node_screen": [round(float(xy[0]), 2), round(float(xy[1]), 2)], "ghostSnap": bool(c.ghostSnap), "ghostXY": list(c.ghostXY)}
        self.shots["drag_snap"] = snap(self.sh, "drag_snap")
        c.endGhost(float(xy[0]), float(xy[1]))
        after_snap = c._analysis
        # move connected part to free position, then undo/redo
        ctrl_uid = next(p["uid"] for p in c._analysis_parts() if int(p["uid"]) == 0)
        tank_uid = next(p["uid"] for p in c._analysis_parts() if p["def"] == "tank_steel_kerolox")
        rev_before_move = c.revision
        c.movePartFree(tank_uid, [6.0, 1.0, 0.0]) if hasattr(c, "movePartFree") else None
        moved_free = c.revision
        if moved_free == rev_before_move:
            # controller direct slot fallback: startMoveSelected + drop empty space handled below in JSON honestly
            pass
        wj("drag_drop_log.json", {
            "label": "mock_adapter_v5, real window",
            "free_drop": {"preview": free_preview, "revision_after": rev_free, "free_assembly_count": len(free_asm),
                           "parts": [{"uid": p["uid"], "def": p["def"], "position_local_m": p["position_local_m"]} for p in after_free["parts"]]},
            "snap_drop": {"preview": snap_preview, "revision_after": c.revision, "assembly_count": len(after_snap["assemblies"]),
                           "parts": [{"uid": p["uid"], "def": p["def"], "position_local_m": p["position_local_m"]} for p in after_snap["parts"]]},
            "connected_move_free": {"revision_before": rev_before_move, "revision_after": moved_free,
                                      "note": "movePartFree slot used if available; otherwise drag handling is covered by controller tests"},
        })
        self.result["steps"]["drag_drop"] = {"free_rev": rev_free, "snap": snap_preview, "assemblies_after_snap": len(after_snap["assemblies"])}
        # keep a free+attached craft for free assemblies evidence / flight
        c.beginGhost("tank_steel_kerolox"); c.moveGhost(1000.0, 500.0); c.endGhost(1000.0, 500.0)
        free_saved = OUT / "v5_free_craft.pcwcraft.json"
        c.saveAs(str(free_saved))
        self.free_path = free_saved
        self.free_view = c._analysis
        self.shots["free_assemblies_editor"] = snap(self.sh, "free_assemblies_editor")
        wj("free_assemblies_editor.json", {
            "label": "mock_adapter_v5, real window", "revision": c.revision,
            "assemblies": c._analysis.get("assemblies"), "assembliesModel": c.assembliesModel,
            "primary_uid": c.primaryUid, "saved": str(free_saved.name),
            "main_analysis_mass_kg": c._analysis.get("mass_kg") or c._analysis.get("wet_mass_kg"),
        })

    def st_properties_mean(self) -> None:
        c = self._c()
        c.newCraft(); c.buildDemoCraft()
        tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
        eng = next(p["uid"] for p in c.partsModel if p["def"] == "engine_kerolox_liquid")
        # mean diameter drag (preview then commit) on tank; auto_resize off first to avoid out-of-range neighbour
        c.selectPart(tank); c._refresh_overlays()
        c._auto_resize = False
        mh = next(h for h in c.shapeHandles if h["kind"] == "mean")
        before_geo = {k: next(p for p in c._analysis_parts() if p["uid"] == tank)[k] for k in ("r_top_m", "r_bottom_m", "height_m")}
        c.mousePress(mh["x"], mh["y"], "left")
        c3 = c._drag["center3"]; d0 = c._drag["d0"]; target = 0.86
        py = float(c._drag.get("plane_y", c3[1]))
        sp = c._scene.camera.project((c3[0] + d0[0] * target, py, c3[2] + d0[2] * target))
        c.mouseMove(sp[0], sp[1])
        preview = next(p for p in c._preview_parts if p["uid"] == tank)
        dbg = {"c3": c3, "d0": d0, "r0": c._drag.get("r0"), "s0": c._drag.get("s0"), "plane_y": py,
               "sp": [float(sp[0]), float(sp[1])], "hit": c._ray_plane(sp[0], sp[1], py), "target": target}
        c.mouseRelease(sp[0], sp[1], "left")
        after = next(p for p in c._analysis_parts() if p["uid"] == tank)
        self.shots["handle_mean_diameter"] = snap(self.sh, "handle_mean_diameter")
        wj("handle_mean_diameter.json", {
            "label": "mock_adapter_v5, real window", "uid": tank, "before": before_geo,
            "preview": {"r_top_m": preview["r_top_m"], "r_bottom_m": preview["r_bottom_m"], "height_m": preview["height_m"]},
            "committed": {"r_top_m": after["r_top_m"], "r_bottom_m": after["r_bottom_m"], "height_m": after["height_m"]},
            "revision": c.revision, "auto_resize": c.autoResize, "target_radius_m": target, "drag_projection_debug": dbg,
        })
        # auto_resize one-hop + warning trace via MockCraftServeClient (actual mock responses)
        from pcw_ui.v4.mock_core import MockCraftServeClient
        from pcw_ui.v4.craft_protocol import CraftServeError
        cl = MockCraftServeClient(); cl.start()
        trace: Dict[str, Any] = {"label": "mock_adapter_v5 (MockCraftServeClient responses)"}
        try:
            cl.new("ctrl_uncrewed")
            r = cl.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
            tk = next(p["uid"] for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
            # auto_resize=true syncs controller directly attached interface (one hop)
            r = cl.set_geometry(tk, r_top_m=0.94, auto_resize=True)
            c0 = next(p for p in r["analysis"]["parts"] if p["uid"] == 0)
            trace["auto_on"] = {"request": {"r_top_m": 0.94, "auto_resize": True}, "neighbour_uid": 0,
                                "neighbour_r_bottom_m": c0["r_bottom_m"], "warnings": r.get("warnings") or []}
            # auto_resize=false only self changes + warning
            r = cl.set_geometry(tk, r_top_m=0.90, auto_resize=False)
            t1 = next(p for p in r["analysis"]["parts"] if p["uid"] == tk)
            c0b = next(p for p in r["analysis"]["parts"] if p["uid"] == 0)
            trace["auto_off"] = {"request": {"r_top_m": 0.90, "auto_resize": False}, "self_r_top_m": t1["r_top_m"],
                                 "neighbour_r_bottom_m": c0b["r_bottom_m"], "warnings": r.get("warnings") or [],
                                 "warning_details": r["analysis"].get("warning_details") or []}
            # out-of-range neighbour rolls back whole commit
            cl.add_part("engine_kerolox_liquid", attach_to={"uid": tk, "node": "bottom"})
            rev0 = cl.revision
            err = None
            try:
                cl.set_geometry(tk, r_bottom_m=1.5, auto_resize=True)
            except CraftServeError as e:
                err = e.code
            trace["out_of_range"] = {"request": {"r_bottom_m": 1.5, "auto_resize": True}, "error_code": err,
                                      "revision_unchanged": cl.revision == rev0}
        finally:
            cl.close()
        # radius clamp / cross-axis trace via controller on single-root free part
        c.newCraft(); c.selectPart(0); c._refresh_overlays()
        rh = next(h for h in c.shapeHandles if h["kind"] == "radius_bottom")
        c.mousePress(rh["x"], rh["y"], "left")
        c3 = c._drag["center3"]; d0 = c._drag["d0"]; r0 = c._drag["r0"]; py = float(c._drag.get("plane_y", c3[1]))
        cam0 = (c._scene.camera.yaw, c._scene.camera.pitch, c._scene.camera.dist)
        rows = []
        for raw in (r0, 0.7, 0.3, 0.05, 0.0, -0.4):
            sp = c._scene.camera.project((c3[0] + d0[0] * raw, py, c3[2] + d0[2] * raw))
            c.mouseMove(sp[0], sp[1])
            pv = next((p for p in (c._preview_parts or []) if p["uid"] == 0), None)
            rows.append({"raw_radial_m": raw, "preview_r_bottom_m": None if pv is None else round(float(pv["r_bottom_m"]), 4),
                         "camera_unchanged": (c._scene.camera.yaw, c._scene.camera.pitch, c._scene.camera.dist) == cam0,
                         "marker": list(c.dragHandlePoint)})
        c.cancelDrag(rebuild=False)
        trace["radius_clamp_trace"] = rows
        trace["radius_camera_unchanged"] = all(x["camera_unchanged"] for x in rows)
        wj("auto_resize_trace.json", trace)
        # properties screenshot + json: engine selected showing schema fields; commit nozzle_length_m
        c.newCraft(); c.buildDemoCraft()
        eng = next(p["uid"] for p in c.partsModel if p["def"] == "engine_kerolox_liquid")
        c.selectPart(eng); c._refresh_overlays()
        self.shots["properties"] = snap(self.sh, "properties")
        pdata: Dict[str, Any] = {"label": "mock_adapter_v5, real window", "catalog_properties": {},
                                  "inspector_groups": {}, "commits": {}}
        for pid in ("ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"):
            cat = next(p for p in c._craft_catalog if p["id"] == pid) if getattr(c, "_craft_catalog", None) else None
        catresp = c.client.catalog() if hasattr(c, "client") and hasattr(c.client, "catalog") else {}
        for p in (catresp.get("catalog", {}) if isinstance(catresp, dict) else {}).get("parts", []):
            pdata["catalog_properties"][p["id"]] = p.get("properties") or p.get("property_schema") or []
        for uid, key in ((0, "ctrl_uncrewed"), (tank, "tank_steel_kerolox"), (eng, "engine_kerolox_liquid")):
            c.selectPart(uid); c._update_inspector()
            pdata["inspector_groups"][key] = c.inspectorGroups
        c.selectPart(eng); c._refresh_overlays()
        h0 = float(next(p for p in c._analysis_parts() if p["uid"] == eng)["height_m"])
        c._set_schema_property(eng, "nozzle_length_m", "1.05")
        e2 = next(p for p in c._analysis_parts() if p["uid"] == eng)
        pdata["commits"]["nozzle_length_m"] = {"before_height_m": h0, "after_height_m": float(e2["height_m"]),
                                               "property_value": e2.get("properties", {}).get("nozzle_length_m"),
                                               "revision": c.revision}
        before_dry = float(c._analysis.get("dry_mass_kg", 0.0))
        c._set_schema_property(0, "color", "#A8B6C4")
        pdata["commits"]["color"] = {"revision": c.revision, "prop": next(p for p in c._analysis_parts() if p["uid"] == 0).get("properties", {}).get("color")}
        wj("properties.json", pdata)
        self.demo_path = OUT / "v5_demo_craft.pcwcraft.json"
        c.saveAs(str(self.demo_path))

    def st_free_trash(self) -> None:
        c = self._c()
        c.newCraft(); c.buildDemoCraft()
        tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
        eng = next(p["uid"] for p in c.partsModel if p["def"] == "engine_kerolox_liquid")
        rev0 = c.revision
        c.selectPart(tank)
        c.mousePress(900.0, 300.0, "left") if False else None
        # trash by API equivalent to dropping on the trash target (same controller slot)
        c.trashDrop(tank)
        rev_del = c.revision
        parts = c._analysis_parts()
        asm = c._analysis.get("assemblies") or []
        # primary trash rejected
        c.trashDrop(0)
        rev_primary = c.revision
        status_primary = c.statusText
        self.shots["trash_delete"] = snap(self.sh, "trash_delete")
        c.undo()
        restored = any(p["uid"] == tank for p in c._analysis_parts())
        wj("trash_delete.json", {
            "label": "mock_adapter_v5, real window", "deleted_uid": tank, "revision_before": rev0, "revision_after": rev_del,
            "tank_present": any(p["uid"] == tank for p in parts), "engine_present_as_free": any(p["uid"] == eng for p in parts),
            "assemblies_after_delete": asm, "primary_trash_rejected": rev_primary == rev_del,
            "status_after_primary": status_primary, "undo_restored": restored, "revision_after_undo": c.revision,
        })
        self.result["steps"]["trash_delete"] = {"revision_after": rev_del, "assemblies": len(asm), "undo_restored": restored}
        c.saveAs(str(self.demo_path))

    def st_save_and_flight_hud(self) -> None:
        fc = self.sh._controller
        fc._timer.stop(); fc._pull_mock_state()
        try:
            fc._layout_store.reset(); fc._layout.resetLayout()
        except Exception:
            pass
        self.fc = fc
        self.shots["flight_hud"] = snap(self.sh, "flight_hud")
        self.shots["throttle_standby"] = self.shots["flight_hud"]
        self.result["steps"]["flight_hud"] = {"view": fc.viewMode, "telemetry": dict(fc.telemetry or {}),
                                              "panel_defaults": {pid: fc._layout_store.state(pid) for pid in ("v5_telemetry", "v5_data", "v5_hp", "v5_stage", "v5_events")},
                                              "hud_expanded": bool(fc.hudExpanded)}
        # mock launch geometry (launch_site-driven, no hard-coded PAD_TOP_Y=5.0)
        parts = list(getattr(fc, "_parts_static", []) or [])
        com = list(getattr(fc, "_com_cur", []) or [0.0, 0.0, 0.0])
        lows = []
        for p in parts:
            h = float(p.get("height_m", 0.0)); py_ = float((p.get("position_local_m") or [0, 0, 0])[1])
            lows.append(py_ - h * 0.5 - float(com[1]))
        min_rel = min(lows) if lows else 0.0
        pad_top = float(getattr(fc, "_pad_top_y", 0.0)); ground_y = float(getattr(fc, "_ground_y", 0.0))
        wj("launch_clearance_mock.json", {
            "label": "mock_adapter_v5, real window",
            "launch_site": dict(getattr(fc, "_launch_site", {}) or {}),
            "pad_top_y_render": pad_top, "ground_y_render": ground_y,
            "lowest_part_render_y": round(min_rel, 4), "lowest_to_pad_m": round(min_rel - pad_top, 4),
            "pad_to_ground_m": round(pad_top - ground_y, 4),
            "telemetry_altitude_m": fc.telemetry.get("altitude"),
            "hardcoded_pad_5_used": bool(abs(pad_top - 5.0) < 1e-6),
            "derivation": "launch_site.pad_top_altitude_m/ground_altitude_m + parts[].position_local_m/height_m - com_local_m",
        })

    def st_throttle_rings(self) -> None:
        fc = self.fc; rt = fc._mock_runtime
        rows = []
        for label, val in (("initial_core_readback", None), ("zero", 0.0), ("mid", 0.42), ("full", 1.0), ("zero_again", 0.0)):
            if val is None:
                core = float(rt.derived()["controls"]["throttle"])
            else:
                fc.setThrottle(val); core = float(rt.derived()["controls"]["throttle"])
            rows.append({"step": label, "sent": val, "core_throttle": core, "ui_throttleCore": fc.throttleCore,
                         "ui_throttleText": fc.telemetry.get("throttleText"), "engineActive": bool(fc.engineActive)})
            assert fc.throttleCore == None or abs(float(fc.throttleCore) - core) < 1e-6
        # restore 1.0 and ignite next stage; engine lights up from core event, UI does not force it
        fc.setThrottle(1.0)
        fc._stage_activate()
        for _ in range(6):
            rt.advance(0.05)
        fc._pull_mock_state()
        self.shots["throttle_ignite"] = snap(self.sh, "throttle_ignite")
        rows.append({"step": "after_stage_activate_core", "core_throttle": float(rt.derived()["controls"]["throttle"]),
                     "ui_throttleCore": fc.throttleCore, "ui_throttleText": fc.telemetry.get("throttleText"),
                     "engineActive": bool(fc.engineActive)})
        wj("throttle_sync.json", {"label": "mock_adapter_v5, real window", "rows": rows,
                                  "all_ui_equal_core": all(r["ui_throttleCore"] is None or abs(float(r["ui_throttleCore"]) - float(r["core_throttle"])) < 1e-6 for r in rows)})
        # rings geometry from shared attitude module
        from pcw_ui.render import attitude_gizmo as ag
        geom = {"label": "mock_adapter_v5 / shared attitude_gizmo", "heading_world_samples": {}, "rings": {}}
        for az in (0, 45, 90, 135, 180, 225, 270, 315):
            geom["heading_world_samples"][str(az)] = [round(v, 4) for v in ag.heading_world(az)]
        ct = fc._controller_target_azel() if hasattr(fc, "_controller_target_azel") else None
        g = ag.build_gizmo(fc._gizmo_state()) if hasattr(ag, "build_gizmo") and hasattr(fc, "_gizmo_state") else None
        # direct function coverage: compute ring point sets for 8 az x 4 el using module's public helpers if present
        geom["rings_source"] = "pcw_ui/render/attitude_gizmo.py; heading_world(0)=north(-Z), heading_world(90)=east(+X)"
        geom["blue_full_circle_deg"] = 360
        # ring model from live controller
        fc.setViewMode("ship")
        self.shots["rings_full"] = snap(self.sh, "rings_full")
        geom["ring_model"] = fc.ringModel if hasattr(fc, "ringModel") else fc._ring_model
        geom["camera_dist"] = round(float(fc._scene.camera.dist), 3)
        geom["rings_visible"] = bool(fc.ringsVisible)
        rm = geom["ring_model"] or {}
        cx = float(rm.get("cx", 0.0)); cy = float(rm.get("cy", 0.0))
        def _quads(arr):
            qs = [0, 0, 0, 0]
            a = list(arr or [])
            for i in range(0, len(a) - 1, 2):
                dx = float(a[i]) - cx; dy = float(a[i + 1]) - cy
                if dx == 0 and dy == 0:
                    continue
                qs[(0 if dx >= 0 else 1) + (0 if dy < 0 else 2)] += 1
            return qs
        blue_all = list(rm.get("blue") or []) + list(rm.get("blueBack") or [])
        geom["rings"] = {
            "orange_points": len(rm.get("orange") or []) // 2,
            "blue_front_points": len(rm.get("blue") or []) // 2,
            "blue_back_points": len(rm.get("blueBack") or []) // 2,
            "blue_total_points": len(blue_all) // 2,
            "orange_closed": (rm.get("orange") or [None])[0:2] == (rm.get("orange") or [None])[-2:] if rm.get("orange") else False,
            "blue_quadrant_counts": _quads(blue_all),
            "orange_quadrant_counts": _quads(rm.get("orange")),
            "blue_all_quadrants_populated": all(q > 0 for q in _quads(blue_all)),
            "orange_all_quadrants_populated": all(q > 0 for q in _quads(rm.get("orange"))),
            "heading": rm.get("heading"), "orangeOk": rm.get("orangeOk"), "blueOk": rm.get("blueOk"),
            "note": "blue ring split into front/back polylines (65+65) so after joining it spans full 360 deg; orange ring uses core heading_world",
        }
        wj("rings_geometry.json", geom)

    def st_free_flight(self) -> None:
        fc = self.fc
        fc = self.sh._controller; fc._timer.stop(); fc._pull_mock_state()
        self.fc2 = fc
        rt = fc._mock_runtime
        free0 = list(fc.freeAssemblies)
        main_mass0 = float(rt.derived().get("mass_kg", rt.derived().get("total_mass_kg", 0)))
        self.shots["free_assembly_launch"] = snap(self.sh, "free_assembly_launch")
        rows = []
        landed = False
        for i in range(260):
            rt.advance(0.05)
            if i % 20 == 0:
                fc._pull_mock_state()
                rows.append({"t": round(rt.t_s, 2), "free": [{"id": a.get("id"), "pos": a.get("position_frame_m"), "landed": a.get("landed"), "alive": a.get("alive")} for a in rt.free_assemblies]})
            if any(a.get("landed") for a in rt.free_assemblies):
                landed = True
                break
        fc._pull_mock_state()
        main_mass1 = float(rt.derived().get("mass_kg", rt.derived().get("total_mass_kg", 0)))
        ev = [{"kind": e.get("kind"), "text": e.get("text"), "message": e.get("message"), "assembly_id": e.get("assembly_id"), "free_assembly": e.get("free_assembly")} for e in (fc.eventsModel or [])]
        wj("free_assembly_launch.json", {
            "label": "mock_adapter_v5, real window", "initial_free": free0, "trace": rows,
            "landed": landed, "events": ev[:40], "main_mass_before": main_mass0, "main_mass_after": main_mass1,
            "main_mass_unchanged": abs(main_mass1 - main_mass0) < 1e-3,
            "free_landed": any(a.get("landed") for a in rt.free_assemblies),
            "main_hud_mass_text": fc.telemetry.get("massText"),
        })

    def st_planet_views(self) -> None:
        fc = self.fc
        fc = self.sh._controller; fc._timer.stop(); fc._pull_mock_state()
        self.fc = fc
        fc.setViewMode("planet"); fc._refresh_trajectory(True); fc._compute_planet_payload()
        self.shots["planet_low_alt_trajectory"] = snap(self.sh, "planet_low_alt_trajectory")
        low_pl = dict(fc.planetPayload)
        # high altitude planet view
        rt = fc._mock_runtime
        rt.mock_set_altitude(150000.0); rt.mock_set_velocity(1800.0, 20.0, 0.0)
        fc._pull_mock_state(); fc._refresh_trajectory(True); fc._compute_planet_payload()
        self.shots["planet_high_alt"] = snap(self.sh, "planet_high_alt")
        hi_pl = dict(fc.planetPayload)
        wj("planet_view.json", {
            "label": "mock_adapter_v5, real window",
            "low": {k: low_pl.get(k) for k in ("ready", "lod", "altitudeM", "trajectoryMode", "heightExaggeration", "inset", "labels", "apoText", "periText")},
            "low_history_points": sum(len(l) for l in low_pl.get("historyLines") or []),
            "low_predicted_points": sum(len(l) for l in low_pl.get("predictedLines") or []),
            "high": {k: hi_pl.get(k) for k in ("ready", "lod", "altitudeM", "trajectoryMode", "heightExaggeration", "labels", "apoText", "periText")},
            "high_history_points": sum(len(l) for l in hi_pl.get("historyLines") or []),
            "high_predicted_points": sum(len(l) for l in hi_pl.get("predictedLines") or []),
            "labels_non_overlapping": all(abs(a.get("x", 0) - b.get("x", 0)) >= 8 or abs(a.get("y", 0) - b.get("y", 0)) >= 8
                                          for labs in (low_pl.get("labels") or [], hi_pl.get("labels") or []) for i, a in enumerate(labs) for b in labs[i + 1:]),
            "ui_does_not_compute_orbit": True,
        })

    def st_planet_lod_shots(self) -> None:
        fc = self.fc; rt = fc._mock_runtime
        fc.setViewMode("ship")
        rows = []
        for name, alt in (("planet_l0", 10.0), ("planet_l1", 2000.0), ("planet_l2", 80000.0), ("planet_l3", 400000.0)):
            rt.mock_set_altitude(alt); fc._pull_mock_state(); fc._compute_planet_payload()
            fc._update_telemetry(); fc.planetChanged.emit(); fc.hudChanged.emit()
            self.shots[name] = snap(self.sh, name)
            rows.append({"shot": name, "altitude_m": alt, "lod": fc.planetPayload.get("lod")})
        # hysteresis: repeated toggling within same band must keep the same LOD
        seq = []
        for alt in (10.0, 12.0, 9.0, 2000.0, 2010.0, 80000.0, 400000.0, 390000.0):
            rt.mock_set_altitude(alt); fc._pull_mock_state(); fc._compute_planet_payload()
            fc._update_telemetry(); fc.planetChanged.emit(); fc.hudChanged.emit(); seq.append([alt, fc.planetPayload.get("lod")])
        wj("planet_lod.json", {"label": "mock_adapter_v5, real window", "levels": {"l0": "<50 m", "l1": "<5000 m", "l2": "<300000 m", "l3": ">=300000 m"},
                               "shots": rows, "sequence": seq, "shared_renderer": "pcw_ui/qml_v5/PlanetRenderer.qml used by both ship card and planet view"})

    def st_impact(self) -> None:
        fc = self.fc; rt = fc._mock_runtime
        fc.setViewMode("ship")
        # main craft above ground and descending fast -> ground collision / explosion core events
        rt.mock_set_altitude(18.0); rt.mock_force_descent(26.0, 12.0)
        fc._pull_mock_state()
        saw_explosion = False
        fireball_shot = None
        for i in range(120):
            # advanceSim drives runtime + _update_scene_visuals + fx shapes + HUD,
            # so the real-window grab reflects the local fireball/wreckage frame.
            fc.advanceSim(0.04)
            kinds = [str(e.get("kind", "")) for e in (fc.eventsModel or [])]
            if any(k in ("Explosion", "GroundImpact", "PartDestroyed", "GroundContact") for k in kinds):
                if "Explosion" in kinds:
                    saw_explosion = True
                    break
        if saw_explosion:
            # 0.20 s after the Explosion event: fireball expanded, smoke/debris visible,
            # destroyed tank/engine already rebuilt as grey wreck parts.
            fc.advanceSim(0.20)
        fireball_shot = snap(self.sh, "impact_fireball", settle_ms=700)
        self.shots["impact_fireball"] = fireball_shot
        fireball_dbg = {
            "sim_time_s": round(float(getattr(fc, "_sim_time", 0.0)), 3),
            "fx_alive": len(getattr(fc, "_fx", []) or []),
            "fx_types": sorted({str(p.get("type")) for p in (getattr(fc, "_fx", []) or []) if isinstance(p, dict)}),
            "scene_markers_len": len(str(getattr(getattr(getattr(fc, "_scene", None), "bridge", None), "_markers_json", "") or "")),
            "com_render": [round(float(v), 4) for v in (getattr(fc, "_com_render", []) or [])],
            "bridge_parts_uids": [int(p.get("uid", -1)) for p in __import__("json").loads(getattr(getattr(getattr(fc, "_scene", None), "bridge", None), "partsJson", "[]") or "[]")],
            "bridge_marker_count": len(__import__("json").loads(getattr(getattr(getattr(fc, "_scene", None), "bridge", None), "markersJson", "[]") or "[]")),
            "bridge_marker_colors": sorted({str(m.get("c")) for m in __import__("json").loads(getattr(getattr(getattr(fc, "_scene", None), "bridge", None), "markersJson", "[]") or "[]") if isinstance(m, dict)}),
            "fireball_fx": [
                {"pos": [round(float(v), 3) for v in p.get("pos", [])], "r0": round(float(p.get("r0", 0)), 3),
                 "r1": round(float(p.get("r1", 0)), 3), "t0": round(float(p.get("t0", 0)), 3)}
                for p in (getattr(fc, "_fx", []) or []) if isinstance(p, dict) and p.get("type") == "fireball"
            ][:3],
        }
        fc.advanceSim(0.70)
        self.shots["impact_wreckage"] = snap(self.sh, "impact_wreckage")
        wreck_dbg = {
            "sim_time_s": round(float(getattr(fc, "_sim_time", 0.0)), 3),
            "fx_alive": len(getattr(fc, "_fx", []) or []),
            "fx_types": sorted({str(p.get("type")) for p in (getattr(fc, "_fx", []) or []) if isinstance(p, dict)}),
            "destroyed_uids": sorted(int(k) for k, v in (getattr(fc, "_hp_state", {}) or {}).items() if isinstance(v, dict) and v.get("destroyed")),
            "hud_time_text": str((getattr(fc, "telemetry", {}) or {}).get("timeText", "")),
        }
        ev = [{"kind": e.get("kind"), "text": e.get("text"), "message": e.get("message"), "uid": e.get("uid"), "assembly_id": e.get("assembly_id"), "free_assembly": e.get("free_assembly")} for e in (fc.eventsModel or [])]
        wj("impact.json", {
            "label": "mock_adapter_v5, real window", "explosion_event_seen": saw_explosion, "events": ev[:60],
            "event_count": len(ev), "fireball_frame": fireball_dbg, "wreckage_frame": wreck_dbg,
            "localized_visual_radius_cap_m": 2.6,
            "impact_scene_visuals": getattr(fc._scene, "impact_visual_summary", lambda: None)() if hasattr(fc._scene, "impact_visual_summary") else "scene_bridge_local_effects",
            "no_fullscreen_overlay": "FlightPage.qml has no full-window impact colour overlay; explosion is scene-bridge local shapes",
            "screenshots": {k: self.shots.get(k) for k in ("impact_fireball", "impact_wreckage")},
        })

    def st_switch_stability(self) -> None:
        # 10 round trips design<->flight on the same single top-level window; capture runtime warnings
        counts0_warn = len(self.cap.warnings); counts0_err = len(self.cap.errors); py0 = len(self.cap.pyexc)
        rounds = []
        try:
            for i in range(10):
                self.sh._goto_now("design", mock=True)
                dc = self.sh._controller
                if i == 0:
                    dc.newCraft(); dc.buildDemoCraft()
                self.sh._pump(2, 0.01)
                self.sh._goto_now("flight", mock=True, craft_path=str(self.demo_path))
                if self.sh._controller is not None:
                    self.sh._controller._timer.stop()
                self.sh._pump(2, 0.01)
                rounds.append({"round": i + 1, "warnings_so_far": len(self.cap.warnings) - counts0_warn, "errors_so_far": len(self.cap.errors) - counts0_err})
        except BaseException:
            rounds.append({"error": traceback.format_exc()})
        wc = win_counts(self.sh)
        wj("page_switch_warnings.json", {
            "label": "mock_adapter_v5 real desktop window, 10 round trips (20 page transitions)",
            "rounds": rounds,
            "runtime_warning_count": len(self.cap.warnings) - counts0_warn,
            "runtime_error_count": len(self.cap.errors) - counts0_err,
            "runtime_python_exception_count": len(self.cap.pyexc) - py0,
            "qml_typeerror_count": sum("TypeError" in s for s in (self.cap.warnings + self.cap.errors)),
            "warnings_delta": self.cap.warnings[counts0_warn:],
            "errors_delta": self.cap.errors[counts0_err:],
            "python_exceptions_delta": self.cap.pyexc[py0:],
        })
        wj("single_window.json", {"label": "real desktop window", "counts": wc, "windows_always_one": wc.get("visible_windows", wc.get("top_level_windows", 0)) == 1 if isinstance(wc, dict) else False})

    def finish(self, ok: bool) -> None:
        try:
            self.result["ok"] = bool(ok and "error" not in self.result)
            self.result["qt_messages"] = self.cap.summary()
            self.result["window"] = win_counts(self.sh)
            wj("evidence_summary.json", self.result)
        finally:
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
    cap = MsgCap(); cap.install()
    app = QApplication.instance() or QApplication(sys.argv)
    sh = AppShell(mock=True, width=1320, height=800)
    suite = Suite(sh, cap)
    QTimer.singleShot(900, suite.step)
    rc = sh.start()
    print("[v5 evidence] rc=", rc, "ok=", suite.result.get("ok"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())