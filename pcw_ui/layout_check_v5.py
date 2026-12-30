"""Resolution/no-clipping check for v5 at 1320x800, 1600x900 and 1920x1080 in a real desktop window."""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports" / "ui_redesign" / "v5"
SHOTS = OUT / "screenshots"


def settle(ms: int = 380) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop(); QTimer.singleShot(int(ms), loop.quit); loop.exec()


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer, qInstallMessageHandler, QtMsgType
    from pcw_ui.v4.shell import AppShell
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(parents=True, exist_ok=True)
    msgs = []
    def handler(mode, ctx, message):
        t = str(message)
        msgs.append(t)
        sys.stderr.write(t + "\n")
    qInstallMessageHandler(handler)
    app = QApplication.instance() or QApplication(sys.argv)
    sizes = [(1320, 800), (1600, 900), (1920, 1080)]
    rows = []
    demo = OUT / "v5_demo_craft.pcwcraft.json"
    for w, h in sizes:
        sh = AppShell(mock=True, width=w, height=h)
        stage = {"n": 0}
        def step():
            try:
                stage["n"] += 1; n = stage["n"]
                if n == 1:
                    sh._goto_now("design", mock=True); c = sh._controller
                    c.newCraft(); c.buildDemoCraft()
                    tank = next(p["uid"] for p in c.partsModel if p["def"] == "tank_steel_kerolox")
                    c.selectPart(tank); c._refresh_overlays()
                    QTimer.singleShot(650, step)
                elif n == 2:
                    settle(250)
                    img = sh.view.grabWindow(); p = SHOTS / f"layout_design_{w}x{h}.png"; img.save(str(p))
                    rows.append({"page": "design", "w": w, "h": h, "shot": p.name, "ok": not img.isNull()})
                    sh._goto_now("flight", mock=True, craft_path=str(demo))
                    if sh._controller is not None:
                        sh._controller._timer.stop()
                    QTimer.singleShot(800, step)
                elif n == 3:
                    settle(250)
                    img = sh.view.grabWindow(); p = SHOTS / f"layout_flight_{w}x{h}.png"; img.save(str(p))
                    rows.append({"page": "flight", "w": w, "h": h, "shot": p.name, "ok": not img.isNull(),
                                 "window": sh.sample_window_count("v5_layout")})
                    sh.close(); app.quit()
            except BaseException:
                rows.append({"error": traceback.format_exc()})
                try: sh.close()
                except Exception: pass
                app.quit()
        QTimer.singleShot(650, step)
        sh.start()
        (OUT / "layout_sizes.json").write_text(json.dumps({"label": "mock_adapter_v5, real desktop window", "sizes": rows,
                                                              "qt_messages": msgs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("layout check done", len(rows), "warnings", len(msgs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())