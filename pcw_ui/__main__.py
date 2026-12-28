"""Entry point for ``python -m pcw_ui`` — PCWEngine 3D 载具工作台.

Modes
-----
(default)          interactive 3D cockpit window (native ``pcw.craft/1`` craft loaded by default)
--ui-smoke         automated acceptance smoke: handshake, uid identity, scene nodes, selection,
                   summary, FPS, cold-start timing, optional screenshot → JSON summary on stdout
--evidence-dir D   scripted acceptance run writing screenshots, ``measurements.md/json`` to D
--screenshot P     with --ui-smoke: save the pre-launch frame to P

Automation modes force a 1.0 device-pixel-ratio surface (before Qt is imported) so captured
screenshots are deterministic; the interactive mode leaves Qt's native DPI handling alone.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

REQUIRED_SHOTS = [
    "01_prelaunch.png",
    "02_part_selected.png",
    "03_ignition.png",
    "04_liftoff.png",
    "05_flight_hud.png",
    "06_help.png",
    "07_layout_1280x720.png",
    "08_layout_1920x1080.png",
]


# ---------------------------------------------------------------------- arg parsing (no Qt yet)
def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m pcw_ui", description="PCWEngine 3D 载具工作台（Qt Quick 3D + 原生 pcw.craft/1）")
    p.add_argument("--package", "--scenario", dest="package", default=None, help="载具包 / 场景文件路径（默认 fixtures/crafts/new.pcwcraft.json，缺失回退 scenarios/rocket_first_flight.json）")
    p.add_argument("--exe", default=None, help="pcw-headless 可执行文件（默认自动定位 target/release 或 target/debug）")
    p.add_argument("--width", type=int, default=1600, help="初始窗口宽度（默认 1600，最小 1280）")
    p.add_argument("--height", type=int, default=1000, help="初始窗口高度（默认 1000，最小 720）")
    p.add_argument("--ui-smoke", action="store_true", help="运行自动化 UI 冒烟并输出 JSON 摘要")
    p.add_argument("--screenshot", default=None, help="--ui-smoke 时保存发射前截图的路径")
    p.add_argument("--evidence-dir", default=None, help="运行脚本化验收流程并把截图 / 测量结果写入该目录")
    return p


# ---------------------------------------------------------------------- Qt helpers (imported lazily)
def _make_app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine")
    app.setOrganizationName("PCWEngine")
    return app


def _install_message_capture() -> List[str]:
    from PySide6.QtCore import qInstallMessageHandler

    captured: List[str] = []

    def _handler(_mode: Any, _ctx: Any, message: str) -> None:
        captured.append(str(message))

    qInstallMessageHandler(_handler)
    return captured


def _pump(app: Any, condition: Callable[[], bool], timeout: float, on_poll: Optional[Callable[[], None]] = None) -> bool:
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        app.processEvents()
        if on_poll is not None:
            on_poll()
        if condition():
            return True
        time.sleep(0.006)
    app.processEvents()
    return bool(condition())


def _wait(app: Any, seconds: float) -> None:
    _pump(app, lambda: False, float(seconds))


def _grab(app: Any, ctrl: Any, path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = False
    try:
        img = ctrl.scene.grab(path) if ctrl is not None and getattr(ctrl, "scene", None) is not None else None
        ok = bool(img is not None and not img.isNull() and path.exists() and path.stat().st_size > 0)
    except Exception:
        ok = False
    if ok:
        _pump(app, lambda: False, 0.05)
    return ok


def _make_controller(args: argparse.Namespace) -> Any:
    from .ui.controller import UiController

    return UiController(
        package_path=args.package,
        exe_path=args.exe,
        width=args.width,
        height=args.height,
        auto_start=True,
        title="PCWEngine — 载具工作台",
    )


def _qml_errors(messages: List[str]) -> List[str]:
    bad: List[str] = []
    for m in messages:
        s = str(m)
        if any(tok in s for tok in ("TypeError", "ReferenceError", "SyntaxError", "file:///", "Failed to load mesh", "Cannot ")):
            bad.append(s)
    return bad


def _env_info(ctrl: Any) -> Dict[str, Any]:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion

    view = ctrl.scene.view if ctrl is not None and ctrl.scene is not None else None
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "pyside6": pyside_version,
        "qt": qVersion(),
        "qt_env_highdpi": os.environ.get("QT_ENABLE_HIGHDPI_SCALING", "(unset)"),
        "window_logical_size": [view.width(), view.height()] if view is not None else None,
        "device_pixel_ratio": view.devicePixelRatio() if view is not None and hasattr(view, "devicePixelRatio") else None,
        "exe": str(ctrl._driver.exe_path) if (ctrl is not None and getattr(ctrl, "_driver", None) is not None and hasattr(ctrl._driver, "exe_path")) else None,
    }


def _snapshot(ctrl: Any) -> Dict[str, Any]:
    diag = ctrl.diagnostics()
    return {
        "phase_kind": diag.get("phase_kind"),
        "phase_label": diag.get("phase_label"),
        "primary_action": diag.get("primary_action"),
        "selected_uid": diag.get("selected_uid"),
        "selected_title": diag.get("selected_title"),
        "summary": diag.get("summary"),
        "telemetry": diag.get("hud", {}).get("telemetry"),
        "events_count": len(diag.get("hud", {}).get("events", []) or []),
        "frame": ctrl.frame_metrics(),
        "fps": diag.get("fps"),
        "camera": {k: diag.get("camera", {}).get(k) for k in ("yaw_deg", "pitch_deg", "distance_m", "target")},
        "scene_parts": diag.get("scene_parts"),
        "engine_online": diag.get("engine_online"),
        "doc_label": diag.get("doc_label"),
        "doc_source_chip": diag.get("doc_source_chip"),
        "generation": (ctrl._driver.generation if getattr(ctrl, "_driver", None) is not None else None),
    }


# ---------------------------------------------------------------------- interactive mode
def run_interactive(args: argparse.Namespace) -> int:
    app = _make_app()
    try:
        ctrl = _make_controller(args)
    except Exception as exc:
        print(f"[pcw_ui] 启动失败: {exc}", file=sys.stderr)
        return 1
    if ctrl.startup_error:
        print(f"[pcw_ui] 载具载入失败: {ctrl.startup_error}", file=sys.stderr)
    app.aboutToQuit.connect(ctrl.shutdown)
    ctrl.show()
    return int(app.exec())


# ---------------------------------------------------------------------- UI smoke mode
def run_ui_smoke(args: argparse.Namespace) -> int:
    from .ui.controller import repo_root

    app = _make_app()
    messages = _install_message_capture()
    t0 = time.perf_counter()
    try:
        ctrl = _make_controller(args)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    ctrl_init_s = time.perf_counter() - t0
    try:
        ctrl.show()
        first_ok = _pump(app, lambda: ctrl.latest_frame is not None and ctrl.engine_online, 12.0)
        cold_start_s = time.perf_counter() - t0
        _wait(app, 0.9)  # let the QML scene build, shaders compile and the camera settle
        diag = ctrl.diagnostics()
        doc = ctrl.document
        default_path, _ = __import__("pcw_ui.ui.controller", fromlist=["default_package_path"]).default_package_path(repo_root())

        # ---- identity / scene checks
        parts_total = int(diag.get("parts_total") or 0)
        parts_rendered = int(diag.get("parts_rendered") or 0)
        scene_parts = int(diag.get("scene_parts") or 0)
        qml_nodes = int(diag.get("qml_part_nodes") or 0)
        uids = list(diag.get("uids") or [])
        uids_contiguous = bool(diag.get("uids_contiguous"))
        crew_uid = next((p.uid for p in (doc.parts if doc is not None else []) if not p.render), -1)
        crew_select_ok = True
        crew_title = ""
        if crew_uid >= 0:
            ctrl.selectPart(int(crew_uid))
            _wait(app, 0.12)
            d2 = ctrl.diagnostics()
            crew_title = str(d2.get("selected_title") or "")
            crew_select_ok = d2.get("selected_uid") == crew_uid and bool(crew_title)
            ctrl.clearSelection()
            _wait(app, 0.08)
        first_uid = int(uids[0]) if uids else 0
        ctrl.selectPart(first_uid)
        _wait(app, 0.12)
        sel = ctrl.diagnostics()
        select_ok = sel.get("selected_uid") == first_uid and bool(sel.get("selected_title"))
        selected_title = str(sel.get("selected_title") or "")
        ctrl.clearSelection()
        _wait(app, 0.08)

        # ---- summary values present
        summ = diag.get("summary") or {}
        summary_ok = str(summ.get("massText", "—")) not in ("—", "") and str(summ.get("thrustText", "—")) not in ("—", "")

        # ---- fps (window-based, 1.0 s)
        scene = ctrl.scene
        scene.reset_fps_window()
        _wait(app, 1.0)
        fps_window = round(float(scene.window_fps()), 1)
        fps_summary = scene.fps_summary()

        # ---- reset round trip
        prev_gen = ctrl._driver.generation if ctrl._driver is not None else 0
        ctrl.resetMission()
        reset_ok = _pump(
            app,
            lambda: ctrl._driver is not None and ctrl._driver.generation > prev_gen and ctrl.latest_frame is not None and ctrl.latest_frame.tick <= 1,
            8.0,
        )
        _wait(app, 0.35)
        after_reset = ctrl.diagnostics()

        # ---- screenshot
        screenshot_path = None
        screenshot_ok = True
        if args.screenshot:
            sp = Path(args.screenshot)
            screenshot_ok = _grab(app, ctrl, sp)
            screenshot_path = str(sp) if screenshot_ok else None

        qml_bad = _qml_errors(messages)
        checks = {
            "window_visible": bool(scene is not None and scene.view.isVisible()),
            "handshake": bool(first_ok and diag.get("engine_online") and diag.get("driver_generation") is not None),
            "parts_total_positive": parts_total > 0,
            "uids_contiguous": uids_contiguous,
            "scene_matches_doc": scene_parts == parts_rendered and qml_nodes == parts_rendered,
            "select_by_uid": bool(select_ok),
            "crew_list_selectable": bool(crew_select_ok),
            "summary_present": bool(summary_ok),
            "standby_at_start": diag.get("phase_kind") == "standby",
            "reset_ok": bool(reset_ok and after_reset.get("phase_kind") == "standby"),
            "fps_ok": bool(fps_window >= 30.0),
            "cold_start_ok": bool(first_ok and cold_start_s <= 6.0),
            "no_qml_errors": bool(not qml_bad and not diag.get("qml_error")),
            "screenshot_ok": bool(screenshot_ok),
        }
        summary = {
            "ok": all(checks.values()),
            "checks": checks,
            "window_visible": checks["window_visible"],
            "window_title": scene.view.title() if scene is not None else None,
            "handshake": checks["handshake"],
            "package_path": diag.get("package_path"),
            "default_package": str(default_path),
            "doc_format": diag.get("doc_format"),
            "doc_source_kind": diag.get("doc_source_kind"),
            "doc_source_chip": diag.get("doc_source_chip"),
            "parts_total": parts_total,
            "parts_rendered": parts_rendered,
            "uids": uids,
            "uids_contiguous": uids_contiguous,
            "scene_parts": scene_parts,
            "qml_part_nodes": qml_nodes,
            "scene_adapters": diag.get("scene_adapters"),
            "catalog_count": diag.get("catalog_count"),
            "analysis_from_core": diag.get("analysis_from_core"),
            "selected_uid_probe": first_uid,
            "selected_title_probe": selected_title,
            "crew_uid_probe": crew_uid,
            "crew_title_probe": crew_title,
            "summary_probe": {"massText": summ.get("massText"), "thrustText": summ.get("thrustText"), "sourceNote": summ.get("sourceNote")},
            "phase_kind_start": diag.get("phase_kind"),
            "phase_kind_after_reset": after_reset.get("phase_kind"),
            "fps": {"window_1s": fps_window, **fps_summary},
            "cold_start_s": round(cold_start_s, 3),
            "controller_init_s": round(ctrl_init_s, 3),
            "qml_error": diag.get("qml_error"),
            "qt_messages": len(messages),
            "qt_messages_bad": qml_bad[:10],
            "screenshot": screenshot_path,
            "screenshot_ok": checks["screenshot_ok"],
            "env": _env_info(ctrl),
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["ok"] else 1
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------------- evidence mode
def run_evidence(args: argparse.Namespace) -> int:
    from .ui.controller import repo_root

    out_dir = Path(args.evidence_dir)
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    app = _make_app()
    messages = _install_message_capture()
    t0 = time.perf_counter()
    try:
        ctrl = _make_controller(args)
    except Exception as exc:
        print(f"[pcw_ui] 证据采集启动失败: {exc}", file=sys.stderr)
        return 1
    ctrl_init_s = time.perf_counter() - t0
    ev: Dict[str, Any] = {
        "package": str(args.package) if args.package else None,
        "ui": "pcw_ui (Qt Quick 3D) — evidence run",
        "screenshots": {},
        "stages": {},
        "fps": {},
        "checks": {},
        "timings": {"controller_init_s": round(ctrl_init_s, 3)},
        "env": {},
        "errors": [],
    }
    shots: Dict[str, bool] = {}

    def grab(name: str) -> None:
        ok = _grab(app, ctrl, out_dir / name)
        shots[name] = ok
        ev["screenshots"][name] = {"ok": ok, "path": str(out_dir / name)}

    def shot_ok(name: str) -> bool:
        return bool(shots.get(name))

    try:
        ctrl.show()
        first_ok = _pump(app, lambda: ctrl.latest_frame is not None and ctrl.engine_online, 12.0)
        ev["timings"]["cold_start_s"] = round(time.perf_counter() - t0, 3)
        ev["timings"]["first_frame_ok"] = bool(first_ok)
        ev["checks"]["handshake_first_frame"] = bool(first_ok)
        if not first_ok:
            ev["errors"].append("engine handshake / first frame timeout")
        _wait(app, 1.0)
        ev["env"] = _env_info(ctrl)

        diag0 = ctrl.diagnostics()
        doc = ctrl.document
        ev["package_info"] = {
            "path": diag0.get("package_path"),
            "doc_label": diag0.get("doc_label"),
            "doc_format": diag0.get("doc_format"),
            "doc_source_chip": diag0.get("doc_source_chip"),
            "doc_source_kind": diag0.get("doc_source_kind"),
            "doc_spec_line": ctrl.docSpecLine,
            "parts_total": diag0.get("parts_total"),
            "parts_rendered": diag0.get("parts_rendered"),
            "uids": diag0.get("uids"),
            "uids_contiguous": diag0.get("uids_contiguous"),
            "scene_parts": diag0.get("scene_parts"),
            "scene_uids": diag0.get("scene_uids"),
            "qml_part_nodes": diag0.get("qml_part_nodes"),
            "scene_adapters": diag0.get("scene_adapters"),
            "analysis_from_core": diag0.get("analysis_from_core"),
            "summary": diag0.get("summary"),
            "warnings": diag0.get("warnings"),
            "parts": [
                {"uid": p.uid, "def_id": p.def_id, "role": p.role, "render": p.render, "size": [p.size.x, p.size.y, p.size.z]}
                for p in (doc.parts if doc is not None else [])
            ],
        }
        ev["checks"]["uids_contiguous"] = bool(diag0.get("uids_contiguous"))
        ev["checks"]["scene_nodes_match_doc"] = int(diag0.get("scene_parts") or 0) == int(diag0.get("parts_rendered") or 0) == int(diag0.get("qml_part_nodes") or 0)
        ev["checks"]["ui_chip_is_native_or_scenario"] = str(diag0.get("doc_source_chip")) in ("原生载具", "兼容场景")
        ev["checks"]["summary_has_values"] = str((diag0.get("summary") or {}).get("massText", "—")) not in ("—", "")

        # 1) pre-launch
        scene = ctrl.scene
        scene.reset_fps_window()
        _wait(app, 1.2)
        ev["fps"]["idle"] = {"window_1s": round(float(scene.window_fps()), 1), **scene.fps_summary()}
        ev["stages"]["prelaunch"] = _snapshot(ctrl)
        grab("01_prelaunch.png")

        # 2) select the propellant tank (3D highlight + callout + detail card)
        ctrl.selectPartByDef("fuel_tank_medium")
        if ctrl.selected_uid < 0:
            ctrl.selectPart(0)
        _wait(app, 0.55)
        ev["stages"]["part_selected"] = _snapshot(ctrl)
        ev["checks"]["tank_selected"] = ctrl.selected_uid >= 0 and bool(ctrl.selectedDetail.get("title"))
        grab("02_part_selected.png")

        # 3) ignition
        gen0 = ctrl._driver.generation if ctrl._driver is not None else 0
        ctrl.triggerPrimaryAction()
        ign_ok = _pump(
            app,
            lambda: ctrl.phaseKind in ("ignition", "ascent") and bool(ctrl.telemetry.get("engineOn")),
            6.0,
        )
        _wait(app, 0.45)  # plume + ground smoke build-up, and engine thrust settles
        f_ign = ctrl.frame_metrics()
        ev["stages"]["ignition"] = _snapshot(ctrl)
        ev["checks"]["ignition_ok"] = bool(ign_ok)
        ev["checks"]["ignition_thrust_positive"] = bool((f_ign.get("thrust_n") or 0.0) > 0.0 and f_ign.get("engine_active"))
        ev["checks"]["propellant_below_initial"] = bool(
            (f_ign.get("propellant_kg") is not None)
            and (ev["stages"]["prelaunch"]["frame"].get("propellant_kg") is not None)
            and float(f_ign["propellant_kg"]) < float(ev["stages"]["prelaunch"]["frame"]["propellant_kg"])
        )
        grab("03_ignition.png")

        # 4) liftoff (clearance > 0.25 m, climbing)
        liftoff_ok = _pump(
            app,
            lambda: (ctrl.frame_metrics().get("clearance_m") is not None and float(ctrl.frame_metrics()["clearance_m"]) > 0.25 and (ctrl.frame_metrics().get("vertical_speed_m_s") or 0.0) > 0.0),
            14.0,
        )
        _wait(app, 0.25)
        ev["stages"]["liftoff"] = _snapshot(ctrl)
        ev["checks"]["liftoff_ok"] = bool(liftoff_ok)

        # flight FPS sampling window (climbing, engine burning)
        scene.reset_fps_window()
        flight_samples: List[float] = []
        t_end = time.monotonic() + 2.4
        while time.monotonic() < t_end:
            _wait(app, 0.8)
            flight_samples.append(round(float(scene.window_fps()), 1))
        # accumulate frames: window_fps uses last reset, so use fps_summary for the span
        ev["fps"]["flight"] = {
            "samples": flight_samples,
            "avg": round(sum(flight_samples) / max(1, len(flight_samples)), 1),
            "max": max(flight_samples) if flight_samples else 0.0,
            **scene.fps_summary(),
        }
        ev["checks"]["flight_fps_ge_50"] = bool(flight_samples and (sum(flight_samples) / len(flight_samples)) >= 50.0)

        # 5) flight HUD (ascent, telemetry panel live)
        ev["stages"]["flight_hud"] = _snapshot(ctrl)
        grab("05_flight_hud.png")
        _wait(app, 0.3)
        grab("04_liftoff.png")

        # 6) help overlay
        ctrl.toggleHelp()
        _wait(app, 0.45)
        ev["checks"]["help_visible"] = bool(ctrl.helpOpen)
        grab("06_help.png")
        ctrl.toggleHelp()
        _wait(app, 0.25)

        # 7/8) responsive layouts
        def resize_to(w: int, h: int, frameless: bool = False) -> bool:
            view = ctrl._scene.view
            try:
                if frameless:
                    from PySide6.QtCore import Qt

                    view.setFlag(Qt.FramelessWindowHint, True)  # Windows clamps framed windows to the work area
                    _wait(app, 0.5)
                ctrl._scene.resize(w, h)
            except Exception as exc:  # pragma: no cover
                ev["errors"].append(f"resize {w}x{h}: {exc}")
                return False
            _pump(app, lambda: int(view.width()) == int(w) and int(view.height()) == int(h), 1.2)
            _wait(app, 0.8)
            try:
                ctrl._scene.snap_camera()
            except Exception:
                pass
            _wait(app, 0.25)
            return int(view.width()) == int(w) and int(view.height()) == int(h)

        ok_small = resize_to(1280, 720)
        ev["checks"]["layout_1280x720_applied"] = bool(ok_small)
        grab("07_layout_1280x720.png")

        ok_big = resize_to(1920, 1080, frameless=True)
        ev["checks"]["layout_1920x1080_applied"] = bool(ok_big)
        ev["screenshots_size_1920"] = [ctrl._scene.view.width(), ctrl._scene.view.height()]
        grab("08_layout_1920x1080.png")
        try:
            from PySide6.QtCore import Qt

            ctrl._scene.view.setFlag(Qt.FramelessWindowHint, False)
            _wait(app, 0.4)
        except Exception:
            pass
        resize_to(args.width, args.height)

        # 9) throttle zero / engine cutoff -> thrust 0, propellant stops decreasing
        ctrl.selectPartByDef("fuel_tank_medium")
        ctrl.setThrottle(0.0)
        cutoff_ok = _pump(
            app,
            lambda: (ctrl.frame_metrics().get("engine_active") is False and float(ctrl.frame_metrics().get("thrust_n") or 0.0) == 0.0 and bool(ctrl.frame_metrics().get("engine_active")) is False),
            6.0,
        )
        _wait(app, 0.35)
        f_cut0 = ctrl.frame_metrics()
        _wait(app, 0.9)
        f_cut1 = ctrl.frame_metrics()
        ev["stages"]["cutoff"] = _snapshot(ctrl)
        ev["checks"]["cutoff_ok"] = bool(cutoff_ok and f_cut0.get("engine_active") is False and float(f_cut0.get("thrust_n") or 0.0) == 0.0)
        ev["checks"]["propellant_stops_at_cutoff"] = bool(
            f_cut0.get("propellant_kg") is not None
            and f_cut1.get("propellant_kg") is not None
            and abs(float(f_cut0["propellant_kg"]) - float(f_cut1["propellant_kg"])) < 1e-3
        )
        ev["checks"]["propellant_dropped_after_ignition"] = bool(
            f_cut1.get("propellant_kg") is not None
            and ev["stages"]["prelaunch"]["frame"].get("propellant_kg") is not None
            and float(f_cut1["propellant_kg"]) < float(ev["stages"]["prelaunch"]["frame"]["propellant_kg"])
        )
        # HUD primary button now offers relight
        ev["checks"]["primary_action_after_cutoff"] = str((ctrl.primaryAction or {}).get("kind")) in ("relight", "disabled")
        grab("09_after_cutoff.png")

        # 10) reset -> new generation, tick<=1, initial state restored
        prev_gen = ctrl._driver.generation if ctrl._driver is not None else 0
        ctrl.resetMission()
        reset_probe = {"tick": None}

        def _reset_cond() -> bool:
            if ctrl._driver is not None and ctrl._driver.generation > prev_gen and ctrl.latest_frame is not None:
                reset_probe["tick"] = int(ctrl.latest_frame.tick)
                return True
            return False

        reset_ok = _pump(app, _reset_cond, 9.0)
        ev["reset_first_tick"] = reset_probe["tick"]
        _wait(app, 0.6)
        ev["stages"]["after_reset"] = _snapshot(ctrl)
        fr = ev["stages"]["after_reset"]["frame"]
        pre = ev["stages"]["prelaunch"]["frame"]
        ev["checks"]["reset_new_generation"] = bool(reset_ok and ctrl._driver is not None and ctrl._driver.generation > prev_gen)
        ev["checks"]["reset_tick_le_1"] = bool(reset_probe["tick"] is not None and reset_probe["tick"] <= 1)
        ev["checks"]["reset_phase_standby"] = ctrl.phaseKind == "standby"
        ev["checks"]["reset_engine_off"] = bool(fr.get("engine_active") is False and float(fr.get("thrust_n") or 0.0) == 0.0)
        ev["checks"]["reset_altitude_zero"] = bool(abs(float(fr.get("clearance_m") or fr.get("altitude_m") or 0.0)) < 0.05)
        ev["checks"]["reset_mass_restored"] = bool(
            pre.get("mass_kg") is not None and fr.get("mass_kg") is not None and abs(float(pre["mass_kg"]) - float(fr["mass_kg"])) < 1.0
        )
        grab("10_after_reset.png")

        # 11) legacy scenario regression
        legacy_path = repo_root() / "scenarios" / "rocket_first_flight.json"
        ev["legacy"] = {"scenario": str(legacy_path), "exists": legacy_path.exists()}
        if legacy_path.exists():
            ok_load = ctrl.load_package_path(legacy_path, announce=False)
            legacy_ready = bool(ok_load) and _pump(
                app,
                lambda: ctrl.engine_online and ctrl.latest_frame is not None and ctrl.document is not None and ctrl.document.format != "pcw.craft/1",
                12.0,
            )
            _wait(app, 1.1)
            ev["legacy"]["loaded"] = bool(legacy_ready)
            ev["legacy"]["snapshot"] = _snapshot(ctrl)
            ev["legacy"]["diagnostics_subset"] = {
                k: ctrl.diagnostics().get(k)
                for k in ("doc_format", "doc_source_kind", "doc_source_chip", "doc_label", "parts_total", "parts_rendered", "scene_parts", "qml_part_nodes", "uids", "phase_kind", "summary")
            }
            ev["checks"]["legacy_loaded"] = bool(legacy_ready and ctrl.document is not None and ctrl.document.source_kind == "scenario")
            ev["checks"]["legacy_scene_nodes_match"] = bool(ev["legacy"]["diagnostics_subset"].get("scene_parts") == ev["legacy"]["diagnostics_subset"].get("parts_rendered"))
            grab("legacy_first_flight.png")
            if legacy_ready:
                ctrl.triggerPrimaryAction()
                leg_ign = _pump(app, lambda: bool(ctrl.telemetry.get("engineOn")), 5.0)
                _wait(app, 0.7)
                ev["legacy"]["ignition_ok"] = bool(leg_ign)
                grab("legacy_ignition.png")
                ev["checks"]["legacy_ignition_ok"] = bool(leg_ign)

        # 12) screenshots present
        for name in REQUIRED_SHOTS:
            ev["checks"][f"shot:{name}"] = shot_ok(name)
        for name in ("legacy_first_flight.png",):
            ev["checks"][f"shot:{name}"] = shot_ok(name)
        qml_bad = _qml_errors(messages)
        ev["checks"]["no_qml_errors"] = bool(not qml_bad and not ctrl.diagnostics().get("qml_error"))
        ev["qt_messages_total"] = len(messages)
        ev["qt_messages_bad"] = qml_bad[:10]
        ev["ok"] = all(bool(v) for v in ev["checks"].values()) and not ev["errors"]

        _write_measurements(out_dir, ev)
        print(json.dumps({"ok": bool(ev["ok"]), "dir": str(out_dir), "failed_checks": [k for k, v in ev["checks"].items() if not v], "errors": ev["errors"]}, ensure_ascii=False))
        return 0 if ev["ok"] else 1
    except Exception as exc:  # pragma: no cover - keep evidence partial
        import traceback

        ev["errors"].append(f"{type(exc).__name__}: {exc}")
        ev["traceback"] = traceback.format_exc()
        try:
            _write_measurements(out_dir, ev)
        except Exception:
            pass
        print(f"[pcw_ui] 证据采集异常: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1
    finally:
        ctrl.shutdown()


def _fmt(v: Any, digits: int = 1) -> str:
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return f"{v:,.{digits}f}"
    return "—" if v is None else str(v)


def _write_measurements(out_dir: Path, ev: Dict[str, Any]) -> None:
    (out_dir / "measurements.json").write_text(json.dumps(ev, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    def frame_row(label: str, key: str, digits_alt: int = 2) -> str:
        st = ev.get("stages", {}).get(key, {})
        m = st.get("frame", {})
        thrust_kn = (m.get("thrust_n") or 0.0) / 1000.0 if isinstance(m.get("thrust_n"), (int, float)) else None
        thr = m.get("throttle")
        return "| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            label,
            m.get("tick", "—"),
            _fmt(m.get("coordinate_time_s"), 2),
            _fmt(m.get("clearance_m") if m.get("clearance_m") is not None else m.get("altitude_m"), digits_alt),
            _fmt(m.get("vertical_speed_m_s"), 2),
            _fmt(m.get("speed_m_s"), 2),
            _fmt(m.get("mass_kg"), 1),
            _fmt(m.get("propellant_kg"), 1),
            (_fmt(float(thr) * 100.0, 0) + "%") if isinstance(thr, (int, float)) else "—",
            _fmt(thrust_kn, 1),
            _fmt(m.get("thrust_to_weight"), 2),
            "工作中" if m.get("engine_active") else "关机",
            str(m.get("landed")),
            str(st.get("phase_label", "—")),
        )

    lines: List[str] = [
        "# PCWEngine UI 重做 · 实测数据（自动采集）",
        "",
        "所有数值来自真实 `pcw-headless` 引擎帧（`Derived / State / Events`）与 Qt 窗口计时；原始数据见 `measurements.json`。",
        "",
        "## 1. 载具包与身份",
        "",
        f"- 载具包：`{ev.get('package_info', {}).get('path')}`",
        f"- 文档：{ev.get('package_info', {}).get('doc_label')} · {ev.get('package_info', {}).get('doc_format')} · 来源标识「{ev.get('package_info', {}).get('doc_source_chip')}」",
        f"- 规格行：{ev.get('package_info', {}).get('doc_spec_line')}",
        f"- 部件总数 / 渲染数：{ev.get('package_info', {}).get('parts_total')} / {ev.get('package_info', {}).get('parts_rendered')}；uid 列表 {ev.get('package_info', {}).get('uids')}；连续 = {_fmt(ev.get('package_info', {}).get('uids_contiguous'))}",
        f"- 3D 场景部件节点 / QML 部件节点：{ev.get('package_info', {}).get('scene_parts')} / {ev.get('package_info', {}).get('qml_part_nodes')}",
        f"- 分析来源：{'核心 craft_analysis' if ev.get('package_info', {}).get('analysis_from_core') else '本地估算（核心未提供）'}",
        "",
        "| uid | def_id | 角色 | 渲染 | 尺寸 (m) |",
        "|---:|---|---|---|---|",
    ]
    for p in ev.get("package_info", {}).get("parts", []):
        lines.append(f"| {p.get('uid')} | {p.get('def_id')} | {p.get('role')} | {'是' if p.get('render') else '否（列表可选）'} | {p.get('size')} |")
    lines += [
        "",
        "## 2. 首飞阶段帧状态（真实引擎）",
        "",
        "| 阶段 | Tick | T+ (s) | 高度/间隙 (m) | 垂直速度 (m/s) | 总速度 (m/s) | 总质量 (kg) | 推进剂 (kg) | 节流 | 推力 (kN) | 推重比 | 引擎 | landed | HUD 阶段 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|",
        frame_row("发射前（待机）", "prelaunch"),
        frame_row("选中储罐（待机）", "part_selected"),
        frame_row("点火", "ignition"),
        frame_row("离台（clearance > 0.25 m）", "liftoff"),
        frame_row("飞行 HUD（上升）", "flight_hud"),
        frame_row("关机（节流归零后）", "cutoff"),
        frame_row("重置后", "after_reset"),
        "",
        "## 3. 性能与启动耗时",
        "",
        f"- 冷启动（UiController 创建 → 首帧到达）：**{_fmt(ev.get('timings', {}).get('cold_start_s'), 2)} s**（目标 ≤ 6.0 s）；其中控制器初始化 {_fmt(ev.get('timings', {}).get('controller_init_s'), 2)} s",
        f"- 空闲 FPS（1 s 窗口）：{ev.get('fps', {}).get('idle', {}).get('window_1s')}；帧统计 {ev.get('fps', {}).get('idle')}",
        f"- 飞行 FPS（上升段逐 0.8 s 窗口采样）：{ev.get('fps', {}).get('flight', {}).get('samples')}；均值 **{ev.get('fps', {}).get('flight', {}).get('avg')}**（目标 ≥ 50）",
        f"- 窗口环境：{ev.get('env', {}).get('window_logical_size')} @ DPR {ev.get('env', {}).get('device_pixel_ratio')}，PySide6 {ev.get('env', {}).get('pyside6')} / Qt {ev.get('env', {}).get('qt')}",
        "",
        "## 4. 验收检查项",
        "",
        "| 检查项 | 结果 |",
        "|---|---|",
    ]
    for k, v in ev.get("checks", {}).items():
        lines.append(f"| {k} | {'PASS' if v else 'FAIL'} |")
    lines += ["", f"总体结果：**{'PASS' if ev.get('ok') else 'FAIL'}**", ""]
    lines += [
        "## 5. 截图清单",
        "",
        "| 文件 | 结果 | 说明 |",
        "|---|---|---|",
        "| 01_prelaunch.png | " + ("PASS" if ev.get("screenshots", {}).get("01_prelaunch.png", {}).get("ok") else "FAIL") + " | 默认原生载具在台待命（概览 + 部件列表 + 3D 站点） |",
        "| 02_part_selected.png | " + ("PASS" if ev.get("screenshots", {}).get("02_part_selected.png", {}).get("ok") else "FAIL") + " | 选中储罐：3D 高亮 + 标注 + 详情卡 |",
        "| 03_ignition.png | " + ("PASS" if ev.get("screenshots", {}).get("03_ignition.png", {}).get("ok") else "FAIL") + " | 点火：尾焰、地烟、遥测切换 |",
        "| 04_liftoff.png | " + ("PASS" if ev.get("screenshots", {}).get("04_liftoff.png", {}).get("ok") else "FAIL") + " | 离台爬升 |",
        "| 05_flight_hud.png | " + ("PASS" if ev.get("screenshots", {}).get("05_flight_hud.png", {}).get("ok") else "FAIL") + " | 飞行 HUD（遥测 / 事件 / FPS） |",
        "| 06_help.png | " + ("PASS" if ev.get("screenshots", {}).get("06_help.png", {}).get("ok") else "FAIL") + " | 操作指南浮层 |",
        "| 07_layout_1280x720.png | " + ("PASS" if ev.get("screenshots", {}).get("07_layout_1280x720.png", {}).get("ok") else "FAIL") + " | 最小窗口 1280×720 响应式布局 |",
        "| 08_layout_1920x1080.png | " + ("PASS" if ev.get("screenshots", {}).get("08_layout_1920x1080.png", {}).get("ok") else "FAIL") + " | 1920×1080 响应式布局 |",
        "| 09_after_cutoff.png | " + ("PASS" if ev.get("screenshots", {}).get("09_after_cutoff.png", {}).get("ok") else "FAIL") + " | 节流归零 / 关机后滑行（附加证据） |",
        "| 10_after_reset.png | " + ("PASS" if ev.get("screenshots", {}).get("10_after_reset.png", {}).get("ok") else "FAIL") + " | 重置后回到待机待发（附加证据） |",
        "| legacy_first_flight.png | " + ("PASS" if ev.get("screenshots", {}).get("legacy_first_flight.png", {}).get("ok") else "FAIL") + " | 旧场景 scenarios/rocket_first_flight.json 回归 |",
        "| legacy_ignition.png | " + ("PASS" if ev.get("screenshots", {}).get("legacy_ignition.png", {}).get("ok") else "FAIL") + " | 旧场景点火回归（附加证据） |",
        "",
        "## 6. 事件与提示",
        "",
        f"- 本次运行 Qt 消息总数：{ev.get('qt_messages_total', 0)}；QML 错误：{ev.get('qt_messages_bad') or '无'}",
        f"- 载具提示（{len(ev.get('package_info', {}).get('warnings', []))} 条）：",
    ]
    for w in ev.get("package_info", {}).get("warnings", []):
        lines.append(f"  - {w}")
    if ev.get("errors"):
        lines += ["", "## 错误", ""] + [f"- {e}" for e in ev["errors"]]
    lines.append("")
    (out_dir / "measurements.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------- main
def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    args.width = max(1280, int(args.width))
    args.height = max(720, int(args.height))
    automation = bool(args.ui_smoke or args.evidence_dir or args.screenshot)
    if automation:
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
    if args.ui_smoke:
        return run_ui_smoke(args)
    if args.evidence_dir:
        return run_evidence(args)
    return run_interactive(args)


if __name__ == "__main__":
    raise SystemExit(main())