"""End-to-end v3 application smokes (subprocess, real native core, real Qt windows).

Three independent entry points are covered:

* ``py -m pcw_ui.design --smoke``  — designer + ``craft-serve`` (no EngineDriver)
* ``py -m pcw_ui.flight --smoke``  — flight app + ``pcw-headless serve`` (no editing panels)
* ``py -m pcw_ui.design --exercise DIR`` — real craft-serve edit chain (add / set_property /
  stage plan / undo / redo / save_as) on a temp copy, never touching ``fixtures/``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


def _run_json(repo_root: Path, cmd: list[str], timeout: float = 180.0):
    proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    out = proc.stdout.strip()
    start = out.find("{")
    payload = None
    if start >= 0:
        try:
            payload = json.loads(out[start:])
        except Exception:
            payload = None
    return proc, payload


@pytest.fixture(scope="module")
def flight_smoke(repo_root, engine_exe, tmp_path_factory):
    d = tmp_path_factory.mktemp("flight_smoke")
    proc, payload = _run_json(
        repo_root,
        [sys.executable, "-m", "pcw_ui.flight", "--smoke", "--engine", str(engine_exe), "--settings", str(d / "s.json"), "--layout", str(d / "l.json"), "--frames", "12"],
        timeout=150.0,
    )
    return proc, payload


@pytest.fixture(scope="module")
def design_smoke(repo_root, engine_exe, tmp_path_factory):
    d = tmp_path_factory.mktemp("design_smoke")
    proc, payload = _run_json(
        repo_root,
        [sys.executable, "-m", "pcw_ui.design", "--smoke", "--engine", str(engine_exe), "--settings", str(d / "s.json"), "--layout", str(d / "l.json"), "--frames", "12"],
        timeout=150.0,
    )
    return proc, payload


@pytest.fixture(scope="module")
def design_exercise(repo_root, engine_exe, tmp_path_factory):
    d = tmp_path_factory.mktemp("design_exercise")
    proc, _payload = _run_json(
        repo_root,
        [sys.executable, "-m", "pcw_ui.design", "--exercise", str(d), "--engine", str(engine_exe), "--settings", str(d / "s.json"), "--layout", str(d / "l.json"), "--frames", "8"],
        timeout=240.0,
    )
    rep_path = d / "design_exercise.json"
    rep = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.is_file() else None
    return proc, rep, d / "design_smoke.png"


# ---------------------------------------------------------------------- flight app
def test_flight_smoke_runs_real_core_and_exits_zero(flight_smoke):
    proc, payload = flight_smoke
    assert proc.returncode == 0, (proc.stdout[-1500:], proc.stderr[-1500:])
    assert payload is not None and payload["ok"] is True
    assert payload["engine_online"] is True
    assert payload["frames"] >= 5
    d = payload["diagnostics"]
    assert d.get("load_error") in ("", None)
    assert d.get("qml_error") in ("", None)
    assert d.get("mode", "flight") == "flight"


# ---------------------------------------------------------------------- designer app
def test_design_smoke_uses_craft_serve_and_exits_zero(design_smoke):
    proc, payload = design_smoke
    assert proc.returncode == 0, (proc.stdout[-1500:], proc.stderr[-1500:])
    assert payload is not None and payload["ok"] is True
    assert payload["service_ready"] is True
    assert payload["parts"] == 5  # default fixture opens read-only through craft-serve
    assert payload["frames"] >= 5
    d = payload.get("diagnostics") or {}
    for key in ("service_ready", "service_status", "doc", "path", "revision", "parts", "selected_uid", "analysis", "validation", "camera"):
        assert key in d, key
    assert d["selected_uid"] >= 0 and d["analysis"]["wet"] > 0 and d["validation"]["errors"] == 0
    assert d.get("qml_error") in ("", None)


def test_designer_never_instantiates_engine_driver_and_flight_has_no_editor():
    root = Path(__file__).resolve().parents[1]
    for py in (root / "design").glob("*.py"):
        src = py.read_text(encoding="utf-8")
        # parse-level: no import of the engine driver in the designer application
        assert "engine.driver import" not in src and "from ..engine.driver" not in src, py.name
        assert "engine.driver.EngineDriver(" not in src, py.name
    for py in (root / "flight").glob("*.py"):
        src = py.read_text(encoding="utf-8")
        assert "CraftServeClient" not in src and "design.craft_client import" not in src, py.name
    # the legacy dual-mode controller / Main.qml are gone
    assert not (root / "ui" / "controller.py").exists()
    assert not (root / "qml" / "Main.qml").exists()
    # separate QML roots exist
    assert (root / "qml_design" / "DesignRoot.qml").is_file()
    assert (root / "qml_flight" / "FlightRoot.qml").is_file()


def test_launcher_help_lists_both_apps(repo_root):
    proc = subprocess.run([sys.executable, "-m", "pcw_ui", "--help"], cwd=str(repo_root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60.0)
    assert proc.returncode == 0
    text = proc.stdout + proc.stderr
    assert "design" in text and "flight" in text


# ---------------------------------------------------------------------- real craft-serve edit chain
def test_designer_exercise_real_craft_serve_edit_chain(design_exercise):
    proc, rep, shot = design_exercise
    assert rep is not None, (proc.stdout[-1500:], proc.stderr[-1500:])
    assert proc.returncode == 0 and rep["ok"] is True, rep
    ex = rep.get("exercise") or {}
    assert ex.get("ok") is True, ex
    steps = {s["step"]: s for s in ex["steps"]}
    for name in ("save_as_copy", "is_fixture_false", "add_part", "set_property_fill", "remove_part", "stage_draft_apply", "undo", "redo", "save_final"):
        assert name in steps and steps[name]["ok"] is True, (name, steps.get(name))
    add = steps["add_part"]
    assert add["parts"] == 6 and add["revision"] >= 1
    assert add["delta"] and ("WET_MASS" in add["delta"] or "+1" in add["delta"])
    prop = steps["set_property_fill"]
    assert prop["value"] == 0.5 and prop["status"]
    assert steps["remove_part"]["parts"] == 5
    assert steps["stage_draft_apply"]["stages"] == 3
    assert steps["undo"]["can_redo"] is True
    assert shot.is_file() and shot.stat().st_size > 20_000