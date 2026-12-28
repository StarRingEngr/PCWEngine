"""End-to-end Qt Quick 3D UI smoke: native fixture by default, uid identity, scene nodes,
selection, summary, FPS, cold-start budget and screenshot output."""

from __future__ import annotations

import json
import os
import subprocess
import sys


def test_ui_smoke_native_fixture(engine_exe, native_package_path, repo_root, tmp_path):
    if not (sys.platform.startswith("win") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        import pytest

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
        timeout=120,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    assert lines, proc.stdout
    data = json.loads(lines[-1])
    assert data["ok"] is True, data
    assert all(data["checks"].values()), data["checks"]
    assert data["window_visible"] is True
    assert data["handshake"] is True
    assert data["doc_format"] == "pcw.craft/1"
    assert data["doc_source_kind"] == "native"
    assert data["doc_source_chip"] == "原生载具"
    assert data["parts_total"] == 5
    assert data["parts_rendered"] == 4
    assert data["uids"] == [0, 1, 2, 3, 4]
    assert data["uids_contiguous"] is True
    assert data["scene_parts"] == 4
    assert data["qml_part_nodes"] == 4
    assert data["analysis_from_core"] is True
    assert data["phase_kind_start"] == "standby"
    assert data["phase_kind_after_reset"] == "standby"
    assert data["selected_title_probe"]
    assert data["crew_uid_probe"] == 4
    assert data["crew_title_probe"]
    assert data["summary_probe"]["sourceNote"] == "核心 craft_analysis"
    assert data["fps"]["window_1s"] >= 30.0
    assert data["cold_start_s"] <= 6.0
    assert data["qml_error"] == ""
    assert data["qt_messages_bad"] == []
    assert data["screenshot_ok"] is True
    assert shot.exists() and shot.stat().st_size > 20_000
    # screenshot PNG header must be 1600x1000 (automation forces DPR 1.0)
    hdr = shot.read_bytes()[:24]
    assert hdr[:8] == b"\x89PNG\r\n\x1a\n"
    w = int.from_bytes(hdr[16:20], "big")
    h = int.from_bytes(hdr[20:24], "big")
    assert (w, h) == (1600, 1000)