"""Entry point for ``py -m pcw_ui``.

Modes:
  (default)         launch the interactive 3D first-flight window
  --ui-smoke        create the window, verify handshake + 3 part nodes, save a pre-launch screenshot
  --evidence-dir D  run the scripted first-flight evidence capture into directory D
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtGui import QGuiApplication

from .ui.controller import UiController, repo_root


def _pump(app: QGuiApplication, condition: Callable[[], bool], timeout: float, on_poll: Optional[Callable[[], None]] = None) -> bool:
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        app.processEvents()
        if on_poll is not None:
            on_poll()
        if condition():
            return True
        time.sleep(0.008)
    app.processEvents()
    return bool(condition())


def _parse_fps(text: str) -> Optional[int]:
    try:
        return int(str(text).split()[-1])
    except Exception:
        return None


def _fps_tracker(samples: List[int]) -> Callable[[], None]:
    def poll() -> None:
        pass  # sampling happens in wait_fps
    return poll


def _sample_fps(app: QGuiApplication, ctrl: UiController, seconds: float) -> Dict[str, Any]:
    vals: List[int] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        v = _parse_fps(ctrl.fpsText)
        if v is not None and v > 0:
            vals.append(v)
        time.sleep(0.02)
    app.processEvents()
    if not vals:
        return {"min": None, "max": None, "avg": None}
    return {"min": min(vals), "max": max(vals), "avg": round(sum(vals) / len(vals), 1)}


def _metrics(ctrl: UiController) -> Dict[str, Any]:
    frame = ctrl._latest_frame
    if frame is None:
        return {}
    d = frame.derived or {}
    st = frame.state or {}
    control = d.get("control") or st.get("control") or {}
    resources = d.get("resources") or st.get("resources") or {}
    prop = resources.get("propellant") if isinstance(resources, dict) else None
    out: Dict[str, Any] = {
        "generation": frame.generation,
        "tick": frame.tick,
        "coordinate_time_s": frame.coord_time_s,
        "time_scale": frame.time_scale,
        "paused": frame.paused,
        "altitude_m": d.get("altitude_m"),
        "vertical_speed_m_s": d.get("vertical_speed_m_s"),
        "speed_m_s": d.get("speed_m_s"),
        "mass_kg": d.get("mass_kg"),
        "throttle": control.get("throttle"),
        "thrust_n": d.get("thrust_n"),
        "mass_flow_kg_s": d.get("mass_flow_kg_s"),
        "thrust_to_weight": d.get("thrust_to_weight"),
        "engine_active": d.get("engine_active"),
        "landed": d.get("landed"),
        "events": [e.get("kind") for e in frame.events],
    }
    if isinstance(prop, dict):
        out["propellant_kg"] = prop.get("amount")
        out["propellant_capacity_kg"] = prop.get("capacity")
    out["hud"] = {
        "missionTime": ctrl.missionTimeText,
        "altitude": ctrl.altitudeText,
        "verticalSpeed": ctrl.verticalSpeedText,
        "totalSpeed": ctrl.totalSpeedText,
        "mass": ctrl.massText,
        "propellant": ctrl.propellantText,
        "throttle": ctrl.throttleTelemetryText,
        "thrust": ctrl.thrustText,
        "twr": ctrl.twrText,
        "engineState": ctrl.engineStateText,
        "landed": ctrl.landedText,
        "selectedTitle": ctrl.selectedTitle,
        "selectedInfo": ctrl.selectedInfoText,
        "eventLog": ctrl.eventLogText,
        "fps": ctrl.fpsText,
    }
    return out


def _crop_screenshot(src: Path, dst: Path, x: float, y: float, w: float, h: float, logical_width: float) -> bool:
    from PySide6.QtGui import QImage

    image = QImage(str(src))
    if image.isNull():
        return False
    scale = image.width() / max(1.0, float(logical_width))
    ix, iy = max(0, int(x * scale)), max(0, int(y * scale))
    iw, ih = min(image.width() - ix, int(w * scale)), min(image.height() - iy, int(h * scale))
    if iw <= 0 or ih <= 0:
        return False
    return bool(image.copy(ix, iy, iw, ih).save(str(dst)))


# ---------------------------------------------------------------------- interactive mode
def run_interactive(args: argparse.Namespace) -> int:
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine First Flight")
    try:
        ctrl = UiController(scenario_path=args.scenario, exe_path=args.exe, width=args.width, height=args.height)
    except Exception as exc:
        print(f"[pcw_ui] 启动失败: {exc}", file=sys.stderr)
        return 1
    app.aboutToQuit.connect(ctrl.shutdown)
    ctrl.show()
    return int(app.exec())


# ---------------------------------------------------------------------- UI smoke mode
def run_ui_smoke(args: argparse.Namespace) -> int:
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine First Flight")
    try:
        ctrl = UiController(scenario_path=args.scenario, exe_path=args.exe, width=args.width, height=args.height)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    try:
        ctrl.show()
        ok_first = _pump(app, lambda: ctrl._latest_frame is not None and ctrl.engineOnline, 12.0)
        _pump(app, lambda: False, 0.7)  # let QML build the scene and render a few frames
        ctrl._on_render_timer()  # keep camera/projection fresh even if events were sparse

        part_count = ctrl.partCount
        qml_nodes = 0
        if ctrl.scene is not None and ctrl.scene.root_object is not None:
            try:
                qml_nodes = int(ctrl.scene.root_object.property("rocketNodeCount") or 0)
            except Exception:
                qml_nodes = 0
        try:
            parts_json = json.loads(ctrl.scene.bridge.partsJson) if ctrl.scene is not None else []
        except Exception:
            parts_json = []
        real_parts = [p for p in parts_json if p.get("shape") != "connector"]
        handshake = ctrl._driver is not None and bool(ctrl._driver.hello_result.get("scenario_loaded"))
        scenario_name = ctrl._driver.scenario_name if ctrl._driver is not None else None
        fps = _sample_fps(app, ctrl, 1.0)
        screenshot = None
        screenshot_ok = False
        if args.screenshot:
            shot_path = Path(args.screenshot)
            shot_path.parent.mkdir(parents=True, exist_ok=True)
            screenshot_ok = bool(ctrl.scene is not None and ctrl.scene.grab(shot_path))
            screenshot = str(shot_path) if screenshot_ok else None
        summary = {
            "ok": bool(ok_first and ctrl.scene is not None and ctrl.scene.view.isVisible() and handshake and part_count == 3 and qml_nodes == 3 and len(real_parts) == 3),
            "window_visible": bool(ctrl.scene is not None and ctrl.scene.view.isVisible()),
            "window_title": ctrl.scene.view.title() if ctrl.scene is not None else None,
            "handshake": handshake,
            "scenario": scenario_name,
            "engine_online": ctrl.engineOnline,
            "part_count": part_count,
            "qml_part_nodes": qml_nodes,
            "qml_real_part_entries": len(real_parts),
            "qml_all_nodes": len(parts_json),
            "catalog_count": len(ctrl.catalog) if ctrl.catalog is not None else 0,
            "first_frame_tick": ctrl._latest_frame.tick if ctrl._latest_frame is not None else None,
            "fps": fps,
            "screenshot": screenshot,
            "screenshot_ok": screenshot_ok,
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["ok"] else 1
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------------- evidence mode
def run_evidence(args: argparse.Namespace) -> int:
    out_dir = Path(args.evidence_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine First Flight")
    try:
        ctrl = UiController(scenario_path=args.scenario, exe_path=args.exe, width=args.width, height=args.height)
    except Exception as exc:
        print(f"[pcw_ui] 证据采集启动失败: {exc}", file=sys.stderr)
        return 1
    evidence: Dict[str, Any] = {
        "scenario": str(args.scenario or (repo_root() / "scenarios" / "rocket_first_flight.json")),
        "ui_source": "human:pcw_ui",
        "screenshots": {},
        "frames": {},
        "fps": {},
    }
    try:
        ctrl.show()
        if not _pump(app, lambda: ctrl._latest_frame is not None and ctrl.engineOnline, 12.0):
            evidence["error"] = "engine handshake / first frame timeout"
            (out_dir / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"ok": False, "error": evidence["error"]}, ensure_ascii=False))
            return 1
        _pump(app, lambda: False, 0.8)

        def grab(name: str) -> None:
            path = out_dir / name
            ok = bool(ctrl.scene is not None and ctrl.scene.grab(path))
            evidence["screenshots"][name] = {"path": str(path), "ok": ok}

        # 1) pre-launch
        evidence["frames"]["prelaunch"] = _metrics(ctrl)
        evidence["fps"]["idle"] = _sample_fps(app, ctrl, 1.5)
        grab("01_prelaunch.png")

        # 2) ignition + liftoff
        ctrl.ignite()
        flight_fps: List[int] = []
        reached = _pump(
            app,
            lambda: (ctrl._latest_frame is not None and float(ctrl._latest_frame.derived.get("altitude_m", 0.0) or 0.0) > 150.0),
            20.0,
            on_poll=lambda: flight_fps.append(_parse_fps(ctrl.fpsText) or 0),
        )
        flight_fps = [v for v in flight_fps if v > 0]
        _pump(app, lambda: False, 0.25)
        evidence["frames"]["liftoff"] = _metrics(ctrl)
        evidence["frames"]["liftoff"]["reached_150m"] = bool(reached)
        evidence["fps"]["flight"] = {
            "min": min(flight_fps) if flight_fps else None,
            "max": max(flight_fps) if flight_fps else None,
            "avg": round(sum(flight_fps) / len(flight_fps), 1) if flight_fps else None,
        }
        grab("02_liftoff.png")

        # 3) select a part -> info card visible; grab full HUD
        ctrl.selectPart("fuel_tank_small")
        _pump(app, lambda: False, 0.35)
        evidence["frames"]["selected_part"] = _metrics(ctrl)
        grab("03_hud_selected_part.png")

        # 4) throttle -> 0, engine cutoff
        ctrl.setThrottlePercent(0.0)
        cutoff_ok = _pump(
            app,
            lambda: (ctrl._latest_frame is not None and not bool(ctrl._latest_frame.derived.get("engine_active", False)) and float(ctrl._latest_frame.derived.get("thrust_n", 0.0) or 0.0) == 0.0),
            5.0,
        )
        _pump(app, lambda: False, 0.5)
        evidence["frames"]["cutoff"] = _metrics(ctrl)
        evidence["frames"]["cutoff"]["cutoff_confirmed"] = bool(cutoff_ok)
        grab("04_engine_cutoff.png")

        # 5) telemetry HUD close-up crop (logical root 1440 x 900 -> actual pixels depend on DPR)
        full_hud = out_dir / "03_hud_selected_part.png"
        crop_path = out_dir / "05_telemetry_closeup.png"
        evidence["screenshots"]["05_telemetry_closeup.png"] = {
            "path": str(crop_path),
            "ok": _crop_screenshot(full_hud, crop_path, 0, 0, 372, 760, 1440.0),
        }

        # 6) reset -> reproducible initial state
        prev_gen = ctrl._driver.generation if ctrl._driver is not None else 0
        ctrl.resetMission()
        reset_ok = _pump(
            app,
            lambda: (ctrl._latest_frame is not None and ctrl._driver is not None and ctrl._driver.generation > prev_gen and ctrl._latest_frame.tick <= 1),
            8.0,
        )
        _pump(app, lambda: False, 0.3)
        evidence["frames"]["after_reset"] = _metrics(ctrl)
        evidence["frames"]["after_reset"]["reset_ok"] = bool(reset_ok)

        # Save machine-readable + human-readable summary.
        (out_dir / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

        def fmt(v: Any, digits: int = 1) -> str:
            if isinstance(v, (int, float)):
                return f"{v:,.{digits}f}"
            return "—" if v is None else str(v)

        lines = [
            "# “第一次飞行” 实测数据表（自动采集，真实引擎状态）",
            "",
            "所有数值来自 `pcw-headless serve` 的 `Derived / State / Events`；截图见同目录。",
            "",
            "| 阶段 | Tick | T+ (s) | 高度 (m) | 垂直速度 (m/s) | 总速度 (m/s) | 总质量 (kg) | 推进剂 (kg) | 节流 | 推力 (kN) | 推重比 | 引擎 | landed |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
        ]
        for key, label in [
            ("prelaunch", "发射前（待命）"),
            ("liftoff", "点火后上升（>150 m）"),
            ("selected_part", "选中储罐（HUD）"),
            ("cutoff", "节流归零 / 熄火"),
            ("after_reset", "重置后"),
        ]:
            m = evidence["frames"].get(key, {})
            thrust_kn = (m.get("thrust_n") or 0.0) / 1000.0 if isinstance(m.get("thrust_n"), (int, float)) else None
            lines.append(
                "| {label} | {tick} | {t} | {alt} | {vs} | {spd} | {mass} | {prop} | {thr} | {thrust} | {twr} | {eng} | {landed} |".format(
                    label=label,
                    tick=m.get("tick", "—"),
                    t=fmt(m.get("coordinate_time_s"), 2),
                    alt=fmt(m.get("altitude_m"), 1),
                    vs=fmt(m.get("vertical_speed_m_s"), 2),
                    spd=fmt(m.get("speed_m_s"), 2),
                    mass=fmt(m.get("mass_kg"), 1),
                    prop=fmt(m.get("propellant_kg"), 1),
                    thr=fmt((m.get("throttle") or 0.0) * 100.0, 1) + "%" if isinstance(m.get("throttle"), (int, float)) else "—",
                    thrust=fmt(thrust_kn, 2),
                    twr=fmt(m.get("thrust_to_weight"), 2),
                    eng="工作中" if m.get("engine_active") else "关机",
                    landed=str(m.get("landed")),
                )
            )
        lines += [
            "",
            "## 其它实测",
            "",
            f"- 发射前 HUD 高度/速度/质量：{evidence['frames'].get('prelaunch', {}).get('hud', {}).get('altitude')} / {evidence['frames'].get('prelaunch', {}).get('hud', {}).get('verticalSpeed')} / {evidence['frames'].get('prelaunch', {}).get('hud', {}).get('mass')}",
            f"- 上升阶段 HUD：高度 {evidence['frames'].get('liftoff', {}).get('hud', {}).get('altitude')}，垂直速度 {evidence['frames'].get('liftoff', {}).get('hud', {}).get('verticalSpeed')}，推力 {evidence['frames'].get('liftoff', {}).get('hud', {}).get('thrust')}，推进剂 {evidence['frames'].get('liftoff', {}).get('hud', {}).get('propellant')}",
            f"- 熄火后 HUD：推力 {evidence['frames'].get('cutoff', {}).get('hud', {}).get('thrust')}，引擎状态 {evidence['frames'].get('cutoff', {}).get('hud', {}).get('engineState')}；速度 {fmt(evidence['frames'].get('liftoff', {}).get('speed_m_s'), 2)} → {fmt(evidence['frames'].get('cutoff', {}).get('speed_m_s'), 2)} m/s",
            f"- 重置后：generation {evidence['frames'].get('after_reset', {}).get('generation')}，tick {evidence['frames'].get('after_reset', {}).get('tick')}，高度 {fmt(evidence['frames'].get('after_reset', {}).get('altitude_m'), 1)} m，质量 {fmt(evidence['frames'].get('after_reset', {}).get('mass_kg'), 1)} kg，推进剂 {fmt(evidence['frames'].get('after_reset', {}).get('propellant_kg'), 1)} kg，引擎 {evidence['frames'].get('after_reset', {}).get('engine_active')}",
            f"- 帧率（窗口 1440×900，1× 实时）：空闲 {evidence['fps'].get('idle')}；点火上升阶段 {evidence['fps'].get('flight')}",
            "",
            "## 事件日志（发射前 → 熄火）",
            "",
            "```",
            evidence["frames"].get("cutoff", {}).get("hud", {}).get("eventLog", ""),
            "```",
            "",
        ]
        (out_dir / "measurements.md").write_text("\n".join(lines), encoding="utf-8")
        print(json.dumps({"ok": True, "dir": str(out_dir), "screenshots": evidence["screenshots"]}, ensure_ascii=False))
        return 0
    finally:
        ctrl.shutdown()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="py -m pcw_ui", description="PCWEngine 第一次飞行 3D 交互 Demo")
    p.add_argument("--scenario", default=None, help="场景 JSON（默认 scenarios/rocket_first_flight.json）")
    p.add_argument("--exe", default=None, help="pcw-headless 可执行文件（默认 target/release 或 target/debug）")
    p.add_argument("--width", type=int, default=1440, help="初始窗口宽度（最小 1280）")
    p.add_argument("--height", type=int, default=900, help="初始窗口高度（最小 800）")
    p.add_argument("--ui-smoke", action="store_true", help="运行 UI 冒烟测试并输出 JSON 摘要")
    p.add_argument("--screenshot", default=None, help="UI 冒烟时保存发射前截图的路径")
    p.add_argument("--evidence-dir", default=None, help="运行脚本化首飞流程并采集证据到该目录")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    args.width = max(1280, int(args.width))
    args.height = max(800, int(args.height))
    if args.ui_smoke:
        return run_ui_smoke(args)
    if args.evidence_dir:
        return run_evidence(args)
    return run_interactive(args)


if __name__ == "__main__":
    raise SystemExit(main())