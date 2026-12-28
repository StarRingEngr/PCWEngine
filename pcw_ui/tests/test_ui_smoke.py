import json
import os
import subprocess
import sys

import pytest


def test_ui_smoke_creates_window_with_three_parts_and_screenshot(engine_exe, repo_root, tmp_path):
    if not (sys.platform.startswith("win") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("no GUI display available for QtQuick3D UI smoke")
    shot = tmp_path / "prelaunch.png"
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-m", "pcw_ui", "--ui-smoke", "--screenshot", str(shot)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=90,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    assert lines, proc.stdout
    data = json.loads(lines[-1])
    assert data["ok"] is True
    assert data["window_visible"] is True
    assert data["handshake"] is True
    assert data["scenario"] == "rocket_first_flight"
    assert data["engine_online"] is True
    assert data["part_count"] == 3
    assert data["qml_part_nodes"] == 3
    assert data["qml_real_part_entries"] == 3
    assert data["catalog_count"] == 13
    assert data["screenshot_ok"] is True
    assert shot.exists() and shot.stat().st_size > 20000