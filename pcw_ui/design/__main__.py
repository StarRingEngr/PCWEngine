"""Entry point for the PCWEngine v3 Design application: ``py -m pcw_ui.design [craft]``.

Options
-------
``craft``            native ``pcw.craft/1`` package (default: fixtures/crafts/new.pcwcraft.json)
``--width/--height`` initial window size (default 1600x1000)
``--engine PATH``    explicit ``pcw-headless`` executable
``--settings PATH``  explicit keymap/settings file (default %APPDATA%/PCWEngine/ui_settings_design.json)
``--layout PATH``    explicit layout file (default %APPDATA%/PCWEngine/layout_design.json)
``--smoke``          start, open the vehicle through craft-serve, render frames, exit 0/1
``--ui-smoke DIR``   like --smoke and grab a screenshot into DIR (``design_smoke.png``/``.json``)
``--exercise DIR``   like --smoke and run real craft-serve edits (add / set_property / stage draft /
                     undo / redo / save_as into DIR) writing ``design_exercise.json``
``--frames N``       frames to render before the grab (default 45)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional


def _parse_size(text: str) -> tuple[int, int]:
    try:
        w, h = text.lower().split("x")
        return max(960, int(w)), max(600, int(h))
    except Exception:
        raise argparse.ArgumentTypeError("size must look like 1600x1000")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pcw_ui.design", description="PCWEngine Design application (v3)")
    ap.add_argument("craft", nargs="?", default=None, help="pcw.craft/1 package path")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--size", type=_parse_size, default=None)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--settings", default=None)
    ap.add_argument("--layout", default=None)
    ap.add_argument("--title", default="PCWEngine Designer")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--ui-smoke", default=None)
    ap.add_argument("--exercise", default=None)
    ap.add_argument("--frames", type=int, default=45)
    return ap


def _pump(app, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.004)


def _exercise(ctrl, app, out_dir: Path) -> dict:
    """Run real designer operations through craft-serve in a temp copy (never touching fixtures)."""
    rep: dict = {"steps": []}

    def step(name: str, ok: bool, **extra) -> bool:
        d = {"step": name, "ok": bool(ok)}
        d.update(extra)
        rep["steps"].append(d)
        app.processEvents()
        return bool(ok)

    # retarget onto a writable copy first: open → save_as into DIR → continue on that copy
    copy_path = out_dir / "design_exercise_work.pcwcraft.json"
    ok = step("save_as_copy", ctrl.saveAs(str(copy_path)), path=str(copy_path), revision=ctrl._revision)
    if not ok:
        rep["ok"] = False
        return rep
    step("is_fixture_false", not ctrl.isFixture, is_fixture=ctrl.isFixture)
    # select tank (uid 2) via the parts tree and add a fuel tank onto its top
    tank = next((r for r in ctrl._parts_tree if r["defId"] == "fuel_tank_medium"), None)
    if tank is not None:
        ctrl.selectPart(tank["uid"])
        before_parts = len(ctrl._craft.get("parts", []))
        before_wet = ctrl._analysis.get("wet_mass_kg")
        ok_add = ctrl.addPart("fuel_tank_medium")
        rep["analysis_after_add"] = {"wet_before": before_wet, "wet_after": (ctrl._analysis or {}).get("wet_mass_kg"), "parts_after": len((ctrl._craft or {}).get("parts", []))}
        step("add_part", ok_add and len((ctrl._craft or {}).get("parts", [])) == before_parts + 1, def_id="fuel_tank_medium", parts=len((ctrl._craft or {}).get("parts", [])), revision=ctrl._revision, delta=ctrl._analysis_delta, status=ctrl.statusText)
        # property edit on the new tank (fill 1.0 → 0.5); record what the core returns verbatim
        new_uid = ctrl._selected_uid
        if new_uid >= 0:
            ok_prop = ctrl._commit_property(new_uid, "fill", 0.5)
            step("set_property_fill", ok_prop, uid=new_uid, value=0.5, prop_kg=(ctrl._analysis or {}).get("propellant_kg"), wet_kg=(ctrl._analysis or {}).get("wet_mass_kg"), stages_prop=[s.get("propellant_kg") for s in (ctrl._analysis or {}).get("stages", [])], revision=ctrl._revision, status=ctrl.statusText)
        # remove the added tank again (single part → no cascade)
        ok_rm = ctrl.removeSelected()
        step("remove_part", ok_rm and len((ctrl._craft or {}).get("parts", [])) == before_parts, parts=len((ctrl._craft or {}).get("parts", [])), revision=ctrl._revision)
    # stage draft edit: add a stage + ignite action (core-implemented types only), apply to core
    ctrl.stageBeginEdit()
    ctrl.stageAdd()
    ctrl.stageAddAction(len(ctrl._ensure_draft()) - 1, "ignite_engines")
    ctrl.stageSetName(len(ctrl._ensure_draft()) - 1, "第三级（测试）")
    draft_ok = ctrl.stageDirty
    ok_st = ctrl.stageApply()
    rep["stage_plan_after"] = (ctrl._craft or {}).get("stage_plan")
    step("stage_draft_apply", bool(draft_ok and ok_st and len((ctrl._craft or {}).get("stage_plan") or []) == 3), revision=ctrl._revision, status=ctrl.statusText, stages=len((ctrl._craft or {}).get("stage_plan") or []))
    # undo/redo through core
    rev = ctrl._revision
    ok_u = ctrl.undo()
    step("undo", ok_u and ctrl._revision != rev, revision=ctrl._revision, can_redo=ctrl._can_redo)
    ok_r = ctrl.redo()
    step("redo", ok_r, revision=ctrl._revision, can_undo=ctrl._can_undo)
    # move: move new... (optional) skip if no free target; keep report honest
    if not ctrl.saveAs(str(out_dir / "design_exercise_saved.pcwcraft.json")):
        step("save_final", False)
    else:
        step("save_final", True, saved=str(out_dir / "design_exercise_saved.pcwcraft.json"), revision=ctrl._revision)
    rep["ok"] = all(s["ok"] for s in rep["steps"])
    rep["diagnostics"] = ctrl.diagnostics()
    return rep


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from PySide6.QtGui import QGuiApplication

    from .controller import DesignController

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine Designer")
    w, h = (args.size if args.size else (args.width, args.height))
    ctrl = DesignController(
        craft_path=args.craft,
        exe_path=args.engine,
        width=w,
        height=h,
        title=args.title,
        settings_path=args.settings,
        layout_path=args.layout,
        show=True,
        auto_open=True,
    )
    interactive = not (args.smoke or args.ui_smoke or args.exercise)
    report: dict = {}
    if not interactive:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and (ctrl._scene is None or ctrl._scene.rendered_frames < 5):
            app.processEvents()
            time.sleep(0.005)
        _pump(app, 0.5)
        report = {
            "ok": bool(ctrl.serviceReady and ctrl._craft is not None and ctrl._scene is not None and ctrl._scene.rendered_frames >= 5),
            "service_ready": ctrl.serviceReady,
            "service_detail": ctrl.serviceDetail,
            "doc": ctrl.docLabel,
            "path": ctrl.docPathText,
            "parts": len((ctrl._craft or {}).get("parts", [])),
            "frames": ctrl._scene.rendered_frames if ctrl._scene is not None else 0,
            "diagnostics": ctrl.diagnostics(),
        }
        if args.ui_smoke or args.exercise:
            out_dir = Path(args.ui_smoke or args.exercise)
            out_dir.mkdir(parents=True, exist_ok=True)
            frames = max(5, int(args.frames))
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline and ctrl._scene is not None and ctrl._scene.rendered_frames < frames:
                app.processEvents()
                time.sleep(0.005)
            _pump(app, 0.3)
            shot = out_dir / "design_smoke.png"
            if ctrl._scene is not None:
                ctrl._scene.grab(shot)
            report["screenshot"] = str(shot)
            report["frames"] = ctrl._scene.rendered_frames if ctrl._scene is not None else 0
            if args.exercise:
                ex = _exercise(ctrl, app, out_dir)
                report["exercise"] = ex
                report["ok"] = bool(report["ok"] and ex.get("ok"))
            (out_dir / ("design_exercise.json" if args.exercise else "design_smoke.json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            print(json.dumps(report, ensure_ascii=False))
        ctrl.shutdown()
        return 0 if report.get("ok") else 1
    rc = app.exec()
    ctrl.shutdown()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())