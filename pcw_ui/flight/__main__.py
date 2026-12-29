"""Entry point for the PCWEngine v3 flight application: ``py -m pcw_ui.flight [craft]``.

Options
-------
``craft``            native ``pcw.craft/1`` package (default: fixtures/crafts/new.pcwcraft.json)
``--width/--height`` initial window size (default 1600x1000; e.g. 1280x720 / 1920x1080)
``--engine PATH``    explicit ``pcw-headless`` executable
``--settings PATH``  explicit keymap/settings file (default %APPDATA%/PCWEngine/ui_settings.json)
``--layout PATH``    explicit layout file (default %APPDATA%/PCWEngine/layout_flight.json)
``--smoke``          start, wait for the first core frame, exit 0/1 (no screenshot)
``--ui-smoke DIR``   start, render N frames, grab a screenshot into DIR, exit 0/1
``--frames N``       frames to render in ``--ui-smoke`` (default 45)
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
    ap = argparse.ArgumentParser(prog="pcw_ui.flight", description="PCWEngine Flight application (v3)")
    ap.add_argument("craft", nargs="?", default=None, help="pcw.craft/1 package path")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--size", type=_parse_size, default=None)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--settings", default=None)
    ap.add_argument("--layout", default=None)
    ap.add_argument("--title", default="PCWEngine Flight")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--ui-smoke", default=None)
    ap.add_argument("--frames", type=int, default=45)
    return ap


def _pump(app, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.004)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from .controller import FlightController

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("PCWEngine Flight")
    w, h = (args.size if args.size else (args.width, args.height))
    ctrl = FlightController(
        package_path=args.craft,
        exe_path=args.engine,
        width=w,
        height=h,
        auto_start=False,
        title=args.title,
        settings_path=args.settings,
        layout_path=args.layout,
        show=False,
    )
    ctrl.show()
    ok = False
    if args.craft is not None:
        ok = ctrl.load_package_path(args.craft)
    else:
        ok = ctrl.openDefault()
    if args.smoke or args.ui_smoke:
        frames = max(5, int(args.frames))
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and (not ok or ctrl.scene is None or ctrl.scene.frame_count < 5):
            app.processEvents()
            time.sleep(0.005)
        _pump(app, 0.4)
        report = {
            "ok": bool(ok and ctrl.engine_online and ctrl.scene is not None and ctrl.scene.frame_count >= 5),
            "craft": ctrl.diag_doc() if hasattr(ctrl, "diag_doc") else ctrl._doc_label,
            "load_error": ctrl.loadError,
            "engine_online": ctrl.engine_online,
            "frames": ctrl.scene.frame_count if ctrl.scene is not None else 0,
            "diagnostics": ctrl.diagnostics(),
        }
        if args.ui_smoke:
            out_dir = Path(args.ui_smoke)
            out_dir.mkdir(parents=True, exist_ok=True)
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline and ctrl.scene is not None and ctrl.scene.frame_count < frames:
                app.processEvents()
                time.sleep(0.005)
            _pump(app, 0.25)
            shot = out_dir / "flight_smoke.png"
            if ctrl.scene is not None:
                ctrl.scene.grab(shot)
            report["screenshot"] = str(shot)
            report["frames"] = ctrl.scene.frame_count if ctrl.scene is not None else 0
            (out_dir / "flight_smoke.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            print(json.dumps(report, ensure_ascii=False))
        ctrl.shutdown()
        return 0 if report["ok"] else 1
    rc = app.exec()
    ctrl.shutdown()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())